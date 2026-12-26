"""Bildquellen: Testmodus, EOS direkt (eos.py), überwachter Ordner, digiCamControl."""
from __future__ import annotations

import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .core import data_dir, make_test_photo

PICTURES = (".jpg", ".jpeg", ".png")


class CameraError(Exception):
    pass


class TestCamera:
    name = "Testkamera"
    has_shutter = True
    has_controls = False

    def __init__(self):
        self.count = 0
        self._preview = make_test_photo(data_dir() / "vorschau.jpg", 0).read_bytes()

    def status(self) -> str:
        return "Testkamera bereit"

    def live_frame(self) -> bytes | None:
        return self._preview

    def capture(self) -> Path:
        self.count += 1
        folder = data_dir() / "eingang"
        folder.mkdir(exist_ok=True)
        return make_test_photo(folder / f"test{self.count}.jpg", self.count)


class FolderCamera:
    """Übernimmt neue Bilder, die z. B. EOS Utility in einen Ordner speichert."""
    name = "Ordner"
    has_shutter = False
    has_controls = False

    def __init__(self, folder: str, exclude=()):
        self.folder = Path(folder) if folder else None
        self.exclude = [Path(e).resolve() for e in exclude]
        self._seen = set(self._files())
        self._sizes: dict[Path, tuple[int, float]] = {}

    def _files(self) -> list[Path]:
        if not self.folder or not self.folder.is_dir():
            return []
        return [p for p in self.folder.rglob("*")
                if p.suffix.lower() in PICTURES and not self._own(p)]

    def _own(self, path: Path) -> bool:
        full = path.resolve()
        return any(full.is_relative_to(e) for e in self.exclude)

    def status(self) -> str:
        if self.folder and self._own(self.folder):
            return "Ordner liegt im Speicherordner: bitte anderen wählen"
        if self.folder and self.folder.is_dir():
            return "Ordner wird überwacht"
        return "Ordner fehlt (Einstellungen)"

    def live_frame(self) -> bytes | None:
        return None

    def poll(self) -> Path | None:
        """Neues, fertig geschriebenes Bild (Größe eine Weile unverändert)."""
        for path in self._files():
            if path in self._seen:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            old_size, since = self._sizes.get(path, (None, 0.0))
            if size != old_size:
                self._sizes[path] = (size, time.monotonic())
            elif size and time.monotonic() - since >= 0.8:
                self._seen.add(path)
                return path
        return None


class DigiCamControl:
    """Steuerung über den Webserver von digiCamControl (Port 5513)."""
    name = "EOS über digiCamControl"
    has_shutter = True
    has_controls = True

    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.folder = data_dir() / "eingang"
        self.folder.mkdir(exist_ok=True)
        self._live = False
        self._lock = threading.RLock()
        self._watch: FolderCamera | None = None
        self.problem = ""

    def _get(self, path: str, timeout: float = 5) -> bytes:
        try:
            with urllib.request.urlopen(self.url + path, timeout=timeout) as r:
                return r.read()
        except OSError as e:
            raise CameraError(f"digiCamControl ist nicht erreichbar ({e})") from e

    def slc(self, cmd: str, p1: str = "", p2: str = "", timeout: float = 5) -> str:
        q = urllib.parse.urlencode({"slc": cmd, "param1": p1, "param2": p2},
                                   quote_via=urllib.parse.quote)
        return self._get("/?" + q, timeout).decode("utf-8", "replace").strip()

    def _ok(self, cmd: str, p1: str, p2: str = "", timeout: float = 5) -> None:
        answer = self.slc(cmd, p1, p2, timeout)
        if answer != "OK":
            raise CameraError(f"digiCamControl meldet: {answer[:200]}")

    def status(self) -> str:
        try:
            answer = self.slc("list", "cameras", timeout=2)
        except CameraError:
            return "digiCamControl nicht erreichbar"
        return "Keine Kamera gefunden" if answer in ("", "OK", "[]") else "EOS verbunden"

    def live_frame(self) -> bytes | None:
        with self._lock:
            try:
                if not self._live:
                    self._live = True
                    self._get("/?CMD=LiveViewWnd_Show")
                    time.sleep(0.5)
                    self._get("/?CMD=All_Minimize")
                data = self._get("/liveview.jpg", 2)
            except CameraError:
                self._live = False
                return None
        return data if data[:2] == b"\xff\xd8" else None

    def stop_live(self) -> None:
        if not self._lock.acquire(timeout=3):  # beim Beenden nicht hängen bleiben
            return
        try:
            if self._live:
                self._live = False
                try:
                    self._get("/?CMD=LiveViewWnd_Hide")
                except CameraError:
                    pass
        finally:
            self._lock.release()

    def tether(self) -> None:
        """Sucher-Modus: digiCamControl speichert Bilder der Kamera in unseren Ordner."""
        self.stop_live()
        if self._watch is None:
            try:
                self._ok("set", "session.folder", str(self.folder))
            except CameraError as e:
                self.problem = str(e)
                return
            self._watch = FolderCamera(str(self.folder))
            self.problem = ""

    def poll(self) -> Path | None:
        return self._watch.poll() if self._watch else None

    def options(self, what: str) -> list[str]:
        """Erlaubte Werte für 'iso' oder 'exposurecompensation'."""
        import json
        answer = self.slc("list", what)
        try:
            values = json.loads(answer)
        except ValueError:
            values = answer.splitlines()
        if not isinstance(values, list):
            return []
        return [str(v).strip() for v in values if str(v).strip() not in ("", "OK")]

    def set_value(self, what: str, value: str) -> None:
        self._ok("set", what, value)

    def capture(self) -> Path:
        with self._lock:
            return self._capture()

    def _capture(self) -> Path:
        self._ok("set", "session.folder", str(self.folder))
        before = {p for p in self.folder.rglob("*") if p.is_file()}
        self.stop_live()
        time.sleep(0.5)
        self._ok("capture", "", timeout=45)
        sizes: dict[Path, int] = {}
        deadline = time.time() + 30
        while time.time() < deadline:
            new = [p for p in self.folder.rglob("*") if p.is_file() and p not in before]
            for p in new:
                if p.suffix.lower() in PICTURES:
                    size = p.stat().st_size
                    if size and sizes.get(p) == size:
                        return p
                    sizes[p] = size
            time.sleep(0.4)
        if any(p.suffix.lower() in (".cr2", ".cr3") for p in self.folder.rglob("*") if p not in before):
            raise CameraError("Bitte die Kamera auf JPEG stellen (es kam nur eine RAW-Datei).")
        raise CameraError("Nach dem Auslösen ist kein Bild angekommen.")


def parse_ev(text: str) -> float | None:
    """'+1 1/3' -> 1.33"""
    try:
        t = text.strip().replace(",", ".")
        sign = -1 if t.startswith("-") else 1
        total = 0.0
        for part in t.lstrip("+-").split():
            if "/" in part:
                a, b = part.split("/")
                total += float(a) / float(b)
            else:
                total += float(part)
        return sign * total
    except (ValueError, ZeroDivisionError):
        return None


def create_camera(settings):
    if settings.camera == "eos":
        from .eos import EosCamera
        return EosCamera()
    if settings.camera == "ordner":
        return FolderCamera(settings.watch_folder, [settings.archive_path(), data_dir()])
    if settings.camera == "digicam":
        return DigiCamControl(settings.digicam_url)
    return TestCamera()
