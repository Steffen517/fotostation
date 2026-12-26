"""Meldung an den Betreiber: WhatsApp über den fremden Dienst CallMeBot, wahlweise E-Mail.

Es werden nie Angaben über Gäste verschickt.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request

from .core import Settings

URL = "https://api.callmebot.com/whatsapp.php"
_SERVICE = "Fotostation-CallMeBot"
_memory_key: dict[str, str] = {}


def phone_number(text: str) -> str:
    """Internationale Schreibweise (+49…); leer, wenn unbrauchbar."""
    number = re.sub(r"[\s()/.-]", "", text)
    if number.startswith("00"):
        number = "+" + number[2:]
    return number if re.fullmatch(r"\+[1-9]\d{7,14}", number) else ""


def save_key(key: str) -> bool:
    _memory_key["key"] = key
    try:
        import keyring
        keyring.set_password(_SERVICE, "apikey", key)
        return True
    except Exception:
        return False


def load_key() -> str:
    if "key" in _memory_key:
        return _memory_key["key"]
    try:
        import keyring
        return keyring.get_password(_SERVICE, "apikey") or ""
    except Exception:
        return ""


def send_whatsapp(phone: str, key: str, text: str, timeout: float = 20) -> None:
    number = phone_number(phone)
    if not number:
        raise RuntimeError("Handynummer bitte mit Ländervorwahl angeben, z. B. +49 …")
    if not key:
        raise RuntimeError("Der CallMeBot-Schlüssel fehlt.")
    query = urllib.parse.urlencode({"phone": number, "text": text, "apikey": key})
    try:
        with urllib.request.urlopen(f"{URL}?{query}", timeout=timeout) as answer:
            body = answer.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:  # die Adresse mit dem Schlüssel nie weitergeben
        raise RuntimeError(f"CallMeBot lehnt ab (Fehler {e.code}). Nummer und Schlüssel prüfen.") from None
    except (OSError, ValueError):
        raise RuntimeError("CallMeBot ist nicht erreichbar. Internetverbindung prüfen.") from None
    # Die Antwort ist nicht beschrieben; nur eindeutige Ablehnungen erkennen
    if re.search(r"apikey is invalid|invalid apikey|not registered|error:", body, re.I):
        raise RuntimeError("CallMeBot meldet einen Fehler. Nummer und Schlüssel prüfen.")


def configured(s: Settings) -> bool:
    return bool(s.whatsapp_on and phone_number(s.whatsapp_phone) and load_key())
