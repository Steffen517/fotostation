"""Die Fotos der letzten zwei Tage mit Zuschnitt und Anzahl (ohne Oberfläche).

Neben jedem Original liegt eine foto.json, damit nach einem Neustart nichts fehlt.
Im Speicher bleiben nur Pfade; große Bilder werden erst bei Bedarf geladen.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageOps

from . import core

MAIL_LIMIT = 14 * 1024 * 1024  # Anhänge je E-Mail (verschickt etwa ein Drittel größer)


@dataclass(eq=False)
class Photo:
    original: Path
    crop: core.Crop = field(default_factory=core.Crop)
    copies: int = 1
    printed: int = 0
    selected: bool = False  # wird nicht gespeichert

    def save(self) -> None:
        try:
            core.write_json(self.original.parent / "foto.json",
                            {"crop": asdict(self.crop), "copies": self.copies, "printed": self.printed})
        except OSError:  # z. B. von der Cloud-Synchronisation gesperrt
            logging.warning("foto.json nicht gespeichert", exc_info=True)


def preview(path: Path, size: int) -> Image.Image:
    """Schnell verkleinert laden, nach EXIF gedreht."""
    with Image.open(path) as im:
        icc = im.info.get("icc_profile")
        im.draft("RGB", (size, size))  # JPEG gleich verkleinert dekodieren
        small = ImageOps.exif_transpose(im).convert("RGB")
    if icc:
        try:
            import io
            from PIL import ImageCms
            small = ImageCms.profileToProfile(small, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                              ImageCms.createProfile("sRGB"), outputMode="RGB")
        except Exception:
            pass
    small.thumbnail((size, size))
    return small


def add(settings: core.Settings, source: Path) -> Photo:
    """Foto ins Archiv übernehmen. Dateien aus dem Eingang werden danach gelöscht."""
    small = preview(source, 200)  # schlägt bei kaputten Dateien fehl, bevor kopiert wird
    photo = Photo(core.archive_original(settings, source))
    photo.crop.format = "hoch" if small.height > small.width else "quer"
    photo.save()
    if source.parent == core.data_dir() / "eingang":
        try:
            source.unlink(missing_ok=True)
        except OSError:
            logging.warning("Eingang nicht gelöscht", exc_info=True)
    return photo


def delete(settings: core.Settings, photo: Photo) -> None:
    """Den Ordner des Fotos in den Papierkorb im Speicherordner verschieben (rückholbar)."""
    folder = photo.original.parent
    base = settings.archive_path() / "Papierkorb"
    target, n = base / f"{folder.parent.name}_{folder.name}", 2
    while target.exists():
        target, n = base / f"{folder.parent.name}_{folder.name}_{n}", n + 1
    base.mkdir(parents=True, exist_ok=True)
    folder.rename(target)


def _read(original: Path) -> Photo:
    photo = Photo(original)
    try:
        data = json.loads((original.parent / "foto.json").read_text(encoding="utf-8"))
        crop = core.Crop(**data["crop"])
        if crop.format in core.FORMATS and crop.style in core.STYLES:
            photo.crop = crop
        photo.copies = int(data["copies"])
        photo.printed = int(data["printed"])
    except (OSError, ValueError, TypeError, KeyError):
        pass  # ältere Ordner ohne Angaben
    return photo


def load_recent(settings: core.Settings) -> list[Photo]:
    """Fotos von gestern und heute, das älteste zuerst."""
    photos = []
    for back in (1, 0):
        day = settings.archive_path() / f"{datetime.now() - timedelta(days=back):%Y-%m-%d}"
        if not day.is_dir():
            continue
        for folder in sorted(day.iterdir()):
            originals = [p for p in folder.glob("original.*")
                         if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
            if originals:
                photos.append(_read(originals[0]))
    return photos


def mail_batches(files: list[Path], limit: int = MAIL_LIMIT) -> list[list[Path]]:
    """Anhänge so auf E-Mails verteilen, dass keine zu groß wird."""
    batches: list[list[Path]] = []
    used = 0
    for path in files:
        size = path.stat().st_size
        if not batches or used + size > limit:
            batches.append([])
            used = 0
        batches[-1].append(path)
        used += size
    return batches
