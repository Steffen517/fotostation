"""Updates aus den GitHub-Releases: suchen, laden, Prüfsumme vergleichen, Setup starten."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from ._build import REPO
from .version import __version__


class UpdateError(Exception):
    pass


@dataclass
class Release:
    version: str
    url: str
    sha256: str


def can_update() -> bool:
    """Nur das installierte Windows-Programm aktualisiert sich selbst."""
    return bool(REPO) and sys.platform == "win32" and getattr(sys, "frozen", False)


def as_tuple(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in version.strip().lstrip("v").split("."))
    except ValueError:
        return ()


def pick(data: dict, current: str = __version__, repo: str = REPO) -> Release | None:
    """Neuere Version aus der GitHub-Antwort, sonst None."""
    tag = str(data.get("tag_name", ""))
    if not as_tuple(tag) or as_tuple(tag) <= as_tuple(current):
        return None
    version = tag.lstrip("v")
    for asset in data.get("assets", []):
        if asset.get("name") != f"Fotostation-Setup-{version}.exe":
            continue
        url = str(asset.get("browser_download_url", ""))
        digest = str(asset.get("digest") or "")
        if not url.startswith(f"https://github.com/{repo}/releases/download/"):
            raise UpdateError("Unerwartete Download-Adresse, Update abgebrochen.")
        if not digest.startswith("sha256:"):
            raise UpdateError("Zum Update fehlt die Prüfsumme.")
        return Release(version, url, digest[7:].lower())
    return None


def check() -> Release | None:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Fotostation"})
    try:
        with urllib.request.urlopen(request, timeout=15) as r:
            return pick(json.load(r))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("Noch keine Version veröffentlicht, oder das Repository ist privat.") from e
        raise UpdateError(f"GitHub antwortet mit Fehler {e.code}.") from e
    except (OSError, ValueError) as e:
        raise UpdateError(f"Keine Verbindung zu GitHub: {e}") from e


def download(release: Release) -> Path:
    folder = Path(tempfile.mkdtemp(prefix="fotostation-update-"))
    target = folder / f"Fotostation-Setup-{release.version}.exe"
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(release.url, timeout=60) as r, open(target, "wb") as f:
            while chunk := r.read(1 << 20):
                digest.update(chunk)
                f.write(chunk)
    except OSError as e:
        raise UpdateError(f"Download fehlgeschlagen: {e}") from e
    if digest.hexdigest() != release.sha256:
        target.unlink()
        raise UpdateError("Die Datei ist beschädigt (Prüfsumme falsch).")
    return target


def install(setup: Path) -> None:
    """Startet das Setup; das Programm muss sich danach sofort beenden."""
    subprocess.Popen([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                      "/FORCECLOSEAPPLICATIONS"], close_fds=True)
