"""E-Mail-Versand mit Warteschlange. Passwörter liegen im Windows-Anmeldespeicher."""
from __future__ import annotations

import json
import re
import shutil
import smtplib
import ssl
import threading
import time
import uuid
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from .core import Settings, data_dir, write_json

# Name: (Server, Port, Verschlüsselung, Hinweis)
PROVIDERS = {
    "GMX": ("mail.gmx.net", 587, "starttls",
            "Bei GMX im Postfach den Zugriff über POP3/IMAP erlauben. Bei Zwei-Faktor-Anmeldung ein anwendungsspezifisches Passwort verwenden."),
    "WEB.DE": ("smtp.web.de", 587, "starttls",
               "Bei WEB.DE im Postfach den Zugriff über POP3/IMAP erlauben."),
    "Gmail": ("smtp.gmail.com", 587, "starttls",
              "Gmail braucht die Bestätigung in zwei Schritten und ein App-Passwort."),
    "T-Online": ("securesmtp.t-online.de", 465, "ssl",
                 "T-Online verlangt ein eigenes E-Mail-Passwort."),
    "IONOS": ("smtp.ionos.de", 465, "ssl", "Benutzername ist die vollständige E-Mail-Adresse."),
    "Anderer Anbieter": ("", 587, "starttls",
                         "Serverdaten beim Anbieter nachsehen. Private Outlook.com-Konten werden voraussichtlich nicht funktionieren."),
}

ADDRESS = re.compile(r"^[^\s@<>,;\"]+@[^\s@<>,;\"]+\.[^\s@<>,;\"]+$")
_SERVICE = "Fotostation-SMTP"
_memory_password: dict[str, str] = {}


def parse_recipients(text: str) -> list[str]:
    """Liste gültiger Adressen; leer, wenn eine Adresse falsch ist."""
    parts = [p.strip() for p in re.split(r"[,;]", text) if p.strip()]
    if not parts or not all(ADDRESS.match(p) for p in parts):
        return []
    return list(dict.fromkeys(parts))


def save_password(user: str, password: str) -> bool:
    """True, wenn dauerhaft gespeichert; sonst nur bis zum Programmende."""
    _memory_password[user] = password
    try:
        import keyring
        keyring.set_password(_SERVICE, user, password)
        return True
    except Exception:
        return False


def load_password(user: str) -> str:
    if user in _memory_password:
        return _memory_password[user]
    try:
        import keyring
        return keyring.get_password(_SERVICE, user) or ""
    except Exception:
        return ""


def sender_problem(s: Settings) -> str:
    if not ADDRESS.match(s.sender_email):
        return "In den Einstellungen fehlt die Absender-E-Mail."
    if not s.test_mode:
        if not s.smtp_host:
            return "In den Einstellungen fehlt der E-Mail-Server."
        if not load_password(s.smtp_user or s.sender_email):
            return "In den Einstellungen fehlt das E-Mail-Passwort."
    return ""


def build_message(s: Settings, to: str, subject: str, text: str, images: list[Path]) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((s.sender_name, s.sender_email))
    msg["To"] = to
    msg["Subject"] = " ".join(subject.split())
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=s.sender_email.split("@")[-1])
    msg.set_content(text)
    for i, path in enumerate(images, 1):
        msg.add_attachment(path.read_bytes(), maintype="image", subtype="jpeg",
                           filename=f"Foto_{i}.jpg")
    return msg


def connect(s: Settings, password: str) -> smtplib.SMTP:
    context = ssl.create_default_context()  # Zertifikate werden immer geprüft
    if s.smtp_security == "ssl":
        server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30, context=context)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)
    try:
        if s.smtp_security != "ssl":
            server.starttls(context=context)
        server.login(s.smtp_user or s.sender_email, password)
        server.sock.settimeout(600)  # große Anhänge brauchen Zeit
    except Exception:
        server.close()
        raise
    return server


def is_unclear(error: Exception) -> bool:
    """Abbruch während des Sendens: die Mail kann trotzdem angekommen sein."""
    return isinstance(error, smtplib.SMTPServerDisconnected) or (
        isinstance(error, OSError) and not isinstance(error, smtplib.SMTPException))


def explain(error: Exception) -> str:
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return "Anmeldung abgelehnt. Benutzername und (App-)Passwort prüfen."
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return "Der Server lehnt die Empfängeradresse ab."
    if isinstance(error, ssl.SSLError):
        return f"Verschlüsselung fehlgeschlagen. Port und Verschlüsselung prüfen. ({error})"
    if isinstance(error, smtplib.SMTPException):
        return f"Der Server meldet einen Fehler: {error}"
    return f"Keine Verbindung zum Server: {error}"


def is_temporary(error: Exception) -> bool:
    if isinstance(error, smtplib.SMTPResponseException):
        return 400 <= error.smtp_code < 500
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return all(400 <= code < 500 for code, _ in error.recipients.values())
    if isinstance(error, (ssl.SSLError, smtplib.SMTPNotSupportedError)):
        return False
    return isinstance(error, (OSError, smtplib.SMTPServerDisconnected))


class Outbox:
    """Jede Nachricht liegt in einem eigenen Ordner, bis sie verschickt ist."""

    def __init__(self, root: Path | None = None):
        self.root = root or data_dir() / "postausgang"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def add(self, to: str, subject: str, text: str, images: list[Path], test: bool) -> Path:
        final = self.root / f"{int(time.time())}-{uuid.uuid4().hex[:8]}"
        tmp = final.with_suffix(".neu")
        tmp.mkdir()
        names = []
        for i, src in enumerate(images):
            names.append(f"bild{i}.jpg")
            shutil.copyfile(src, tmp / names[-1])
        write_json(tmp / "mail.json", {"to": to, "subject": subject, "text": text,
                                       "images": names, "error": "", "test": test, "stopped": False,
                                       "tries": 0, "not_before": 0})
        tmp.rename(final)
        return final

    def items(self) -> list[tuple[Path, dict]]:
        out = []
        for folder in sorted(self.root.iterdir()):
            if folder.is_dir() and folder.suffix != ".neu":
                try:
                    data = json.loads((folder / "mail.json").read_text(encoding="utf-8"))
                    if data.get("sent"):  # verschickt, aber noch nicht gelöscht
                        shutil.rmtree(folder, ignore_errors=True)
                        continue
                    out.append((folder, data))
                except (OSError, ValueError):
                    continue
        return out

    def retry_all(self) -> None:
        with self._lock:
            for folder, data in self.items():
                data.update(stopped=False, not_before=0, tries=0)
                write_json(folder / "mail.json", data)

    def clear(self) -> None:
        with self._lock:
            for folder, _ in self.items():
                shutil.rmtree(folder, ignore_errors=True)

    def process(self, s: Settings) -> tuple[int, int, str]:
        """Sendet fällige Nachrichten. Ergebnis: (gesendet, wartend, letzter Fehler)."""
        sent, last_error = 0, ""
        with self._lock:
            for folder, data in self.items():
                if data.get("test", False) != s.test_mode:
                    continue  # Test- und echte Mails nie vermischen
                if data["stopped"] or data["not_before"] > time.time():
                    last_error = data["error"] or last_error
                    continue
                sending = False
                try:
                    images = [folder / n for n in data["images"]]
                    msg = build_message(s, data["to"], data["subject"], data["text"], images)
                    if s.test_mode:
                        target = data_dir() / "testmails"
                        target.mkdir(exist_ok=True)
                        (target / f"{folder.name}.eml").write_bytes(bytes(msg))
                    else:
                        server = connect(s, load_password(s.smtp_user or s.sender_email))
                        try:
                            sending = True
                            server.send_message(msg)
                        finally:
                            server.close()
                    sent += 1
                    data["sent"] = True
                    try:
                        write_json(folder / "mail.json", data)
                    finally:
                        shutil.rmtree(folder, ignore_errors=True)
                except Exception as error:
                    if data.get("sent"):
                        continue  # verschickt; nur das Aufräumen schlug fehl
                    unclear = sending and is_unclear(error)
                    last_error = explain(error)
                    if unclear:
                        last_error = ("Verbindung beim Senden abgebrochen. Die E-Mail ist vielleicht "
                                      "trotzdem angekommen, bitte vor dem Wiederholen prüfen.")
                    wait = (60, 300, 900, 3600)[min(data["tries"], 3)]
                    data.update(error=last_error, tries=data["tries"] + 1,
                                stopped=unclear or not is_temporary(error), not_before=time.time() + wait)
                    write_json(folder / "mail.json", data)
            waiting = sum(d.get("test", False) == s.test_mode for _, d in self.items())
        return sent, waiting, last_error
