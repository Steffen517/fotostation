"""Startbild des Gästebildschirms: eigenes Bild oder ein mitgeliefertes."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QImageReader, QLinearGradient, QPainter, QPen)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .widgets import ACCENT, INK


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


class Poster(QWidget):
    """Ist immer zu sehen, bis jemand den Bildschirm antippt."""
    touched = Signal()

    def __init__(self):
        super().__init__()
        self.image: QImage | None = None
        self.hint = "Zum Starten antippen"
        self.setMinimumSize(240, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(self.hint)

    def mouseReleaseEvent(self, event):  # beim Loslassen: nichts darunter wird mitgetippt
        if self.rect().contains(event.position().toPoint()):
            self.touched.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect())
        w, h = area.width(), area.height()
        font = p.font()
        font.setBold(True)
        if self.image:
            p.fillRect(area, QColor(INK))
            k = min(w / self.image.width(), h / self.image.height())
            iw, ih = self.image.width() * k, self.image.height() * k
            p.drawImage(QRectF((w - iw) / 2, (h - ih) / 2, iw, ih), self.image)
        else:
            shade = QLinearGradient(0, 0, w, h)
            shade.setColorAt(0, QColor(ACCENT))
            shade.setColorAt(1, QColor("#3b0a45"))
            p.fillRect(area, shade)
            side = min(w, h) * 0.3  # eine gezeichnete Kamera
            cx, cy = w / 2, h * 0.38
            p.setPen(QPen(QColor("white"), max(3, side / 22)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(cx - side * 0.75, cy - side * 0.42, side * 1.5, side), 18, 18)
            p.drawRoundedRect(QRectF(cx - side * 0.25, cy - side * 0.62, side * 0.5, side * 0.2), 6, 6)
            p.drawEllipse(QRectF(cx - side * 0.3, cy - side * 0.22, side * 0.6, side * 0.6))
            font.setPixelSize(max(20, int(min(w / 14, h / 9))))
            p.setFont(font)
            p.drawText(QRectF(0, h * 0.62, w, h * 0.16), Qt.AlignmentFlag.AlignCenter, "Fotostation")
        font.setPixelSize(max(16, int(min(w / 30, h / 20))))
        p.setFont(font)
        pill = QRectF(p.fontMetrics().boundingRect(self.hint)).adjusted(-28, -14, 28, 14)
        pill.moveCenter(area.center())
        pill.moveBottom(h - max(16, h * 0.06))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 225))
        p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        p.setPen(QColor(INK))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, self.hint)
        p.end()
