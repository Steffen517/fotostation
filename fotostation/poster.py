"""Startbild des Gästebildschirms: eigenes Bild oder ein mitgeliefertes."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader


def load(path: str) -> QImage | None:
    """Gedreht nach EXIF und höchstens 2560 Pixel groß; None, wenn nicht lesbar."""
    if not path:
        return None
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > 2560:
        reader.setScaledSize(size.scaled(QSize(2560, 2560), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return None if image.isNull() else image
