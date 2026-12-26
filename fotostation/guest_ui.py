"""Aussehen des Gästebildschirms („Noir“): Farben, Schrift, Symbole und gezeichnete Flächen."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

ASSETS = Path(__file__).parent / "assets"
BG = "#0b0b0d"
LINE = "#2e2e33"
DIM = "#98989e"
_family = ""


def family() -> str:
    """Manrope aus dem Programm laden; fehlt sie, die Windows-Schrift."""
    global _family
    if not _family:
        for path in sorted(ASSETS.glob("Manrope-*.ttf")):
            index = QFontDatabase.addApplicationFont(str(path))
            names = QFontDatabase.applicationFontFamilies(index) if index >= 0 else []
            if names and (not _family or len(names[0]) < len(_family)):
                _family = names[0]
        _family = _family or "Segoe UI"
    return _family


def font(size: float, weight: int = 400, spacing: float = 0.0) -> QFont:
    f = QFont(family())
    f.setPixelSize(max(8, round(size)))
    f.setWeight(QFont.Weight(weight))
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, size * spacing)
    return f


def style(k: float) -> str:
    """Stylesheet, mit k an die Bildschirmgröße angepasst."""
    def n(value):
        return max(1, round(value * k))
    return f"""
QWidget#guest, QWidget#guest QWidget#page {{ background: {BG}; }}
QWidget#guest QWidget {{ font-family: "{family()}"; color: white; }}
QWidget#guest QLabel {{ background: transparent; font-size: {n(18)}px; }}
QWidget#guest QLabel#dim {{ color: {DIM}; font-size: {n(17)}px; }}
QWidget#guest QLabel#headline {{ font-size: {n(54)}px; font-weight: 200; }}
QWidget#guest QLabel#badge {{ color: #e0a13c; font-size: {n(14)}px; }}
QWidget#guest QLabel#amount {{ font-size: {n(21)}px; }}
QWidget#guest QPushButton {{ background: transparent; border: 1px solid {LINE}; border-radius: {n(16)}px;
  color: white; font-size: {n(22)}px; font-weight: 600; min-height: {n(62)}px; padding: 0 {n(18)}px; }}
QWidget#guest QPushButton:pressed {{ background: #222227; }}
QWidget#guest QPushButton:disabled {{ color: #5d5d63; }}
QWidget#guest QPushButton#primary {{ background: white; border-color: white; color: {BG};
  min-height: {n(74)}px; }}
QWidget#guest QPushButton#primary:pressed {{ background: #d8d8da; }}
QWidget#guest QPushButton#primary:disabled {{ background: #33333a; border-color: #33333a; color: #85858b; }}
QWidget#guest QPushButton#quiet {{ border: none; color: {DIM}; font-weight: 400; font-size: {n(18)}px;
  min-height: {n(48)}px; }}
QWidget#guest QPushButton#round {{ min-width: {n(54)}px; max-width: {n(54)}px; min-height: {n(54)}px;
  max-height: {n(54)}px; border-radius: {n(27)}px; padding: 0; }}
QWidget#guest QPushButton#step {{ border: none; font-weight: 200; font-size: {n(38)}px; min-width: {n(60)}px; }}
QWidget#guest QPushButton#key {{ background: #17171b; border: none; border-radius: {n(12)}px;
  font-weight: 400; font-size: {n(25)}px; padding: 0; min-height: {n(56)}px; }}
QWidget#guest QPushButton#domain {{ background: #17171b; border: none; border-radius: {n(12)}px;
  font-weight: 400; font-size: {n(19)}px; padding: 0; min-height: {n(56)}px; }}
QWidget#guest QPushButton#domain:pressed {{ background: #34343b; }}
QWidget#guest QPushButton#key:pressed {{ background: #34343b; }}
QWidget#guest QPushButton#abort {{ background: rgba(10,10,12,150); border: none; font-size: {n(17)}px;
  min-height: {n(52)}px; border-radius: {n(26)}px; }}
QWidget#guest QLineEdit {{ background: transparent; border: none; border-bottom: 1px solid white;
  border-radius: 0; font-size: {n(48)}px; font-weight: 200; min-height: {n(72)}px; color: white; }}
QWidget#guest QCheckBox {{ font-size: {n(17)}px; spacing: {n(14)}px; color: {DIM}; }}
QWidget#guest QCheckBox::indicator {{ width: {n(26)}px; height: {n(26)}px; border: 1px solid #77777d;
  border-radius: {n(6)}px; }}
QWidget#guest QCheckBox::indicator:checked {{ background: white; border-color: white;
  image: url("{(ASSETS / 'check.png').as_posix()}"); }}
QWidget#guest QFrame#stepper {{ border: 1px solid {LINE}; border-radius: {n(16)}px; }}
"""


def icon(kind: str, color: str = "white") -> QIcon:
    pm = QPixmap(96, 96)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(4, 4)  # gezeichnet auf 24 × 24
    pen = QPen(QColor(color), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    def line(*xy):
        path = QPainterPath(QPointF(*xy[0]))
        for point in xy[1:]:
            path.lineTo(QPointF(*point))
        p.drawPath(path)

    if kind == "print":
        line((7, 9), (7, 3), (17, 3), (17, 9))
        line((7, 17), (4, 17), (4, 10), (20, 10), (20, 17), (17, 17))
        line((7, 14), (17, 14), (17, 21), (7, 21), (7, 14))
    elif kind == "mail":
        line((3, 5), (21, 5), (21, 19), (3, 19), (3, 5))
        line((3, 6), (12, 13), (21, 6))
    elif kind == "camera":
        line((4, 8), (7, 8), (9, 5), (15, 5), (17, 8), (20, 8), (20, 19), (4, 19), (4, 8))
        p.drawEllipse(QPointF(12, 13), 3.5, 3.5)
    elif kind == "back":
        line((15, 5), (8, 12), (15, 19))
    elif kind == "close":
        line((7, 7), (17, 17))
        line((17, 7), (7, 17))
    p.end()
    return QIcon(pm)


def cover(p: QPainter, area: QRectF, image) -> None:
    """Bild (QImage oder QPixmap) flächenfüllend in area zeichnen."""
    if image is None or image.isNull():
        return
    k = max(area.width() / image.width(), area.height() / image.height())
    w, h = area.width() / k, area.height() / k
    source = QRectF((image.width() - w) / 2, (image.height() - h) / 2, w, h)
    if isinstance(image, QPixmap):
        p.drawPixmap(area, image, source)
    else:
        p.drawImage(area, image, source)


def painter(widget) -> QPainter:
    p = QPainter(widget)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return p


class Caption(QWidget):
    """Gesperrte Kopfzeile in Großbuchstaben."""

    def __init__(self, text=""):
        super().__init__()
        self.text = text
        self.k = 1.0
        self.on_photo = False  # über dem Live-Bild: weiß auf dunklem Feld
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, text: str):
        self.text = text
        self.update()

    def sizeHint(self):
        return QSize(100, round(30 * self.k))

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = painter(self)
        text = self.text.upper()
        size = 15 * self.k
        f = font(size, 600, 0.32)
        while size > 8 and QFontMetricsF(f).horizontalAdvance(text) > self.width():
            size -= 1
            f = font(size, 600, 0.32)
        p.setFont(f)
        if self.on_photo and text:
            width = QFontMetricsF(f).horizontalAdvance(text) + 40 * self.k
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(10, 10, 12, 150))
            p.drawRoundedRect(QRectF((self.width() - width) / 2, 0, width, self.height()),
                              self.height() / 2, self.height() / 2)
        p.setPen(QColor("white" if self.on_photo else DIM))
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class Tappable(QWidget):
    tapped = Signal()

    def mouseReleaseEvent(self, event):  # beim Loslassen: nichts darunter wird mitgetippt
        if self.rect().contains(event.position().toPoint()):
            self.tapped.emit()


class StartScreen(Tappable):
    """Startbild: eine Berührung irgendwo genügt."""

    def __init__(self):
        super().__init__()
        self.image: QImage | None = None
        self.own_image = False  # ein eigenes Bild bringt seine Überschrift meist selbst mit
        self.title = ""
        self.hint = "Zum Starten den Bildschirm berühren"
        self.setAccessibleName(self.hint)

    def paintEvent(self, _):
        p = painter(self)
        area = QRectF(self.rect())
        w, h = area.width(), area.height()
        k = min(w / 1280, h / 720) if w >= h else w / 800
        p.fillRect(area, QColor(BG))
        cover(p, area, self.image)
        shade = QLinearGradient(0, h, 0, h * 0.38)
        shade.setColorAt(0, QColor(5, 5, 7, 235))
        shade.setColorAt(1, QColor(5, 5, 7, 0))
        p.fillRect(area, shade)
        left = 72 * k
        p.setPen(QColor(255, 255, 255, 170))
        p.setFont(font(15 * k, 600, 0.38))
        p.drawText(QPointF(left, 72 * k), self.title.upper())
        if not self.own_image:
            p.setPen(QColor("white"))
            p.setFont(font(132 * k, 200, -0.03))
            p.drawText(QPointF(left - 5 * k, h - 112 * k), "Fotobox")
            p.setPen(QColor(255, 255, 255, 150))
            p.setFont(font(22 * k, 300))
            p.drawText(QPointF(left, h - 58 * k), "Ein Moment, den ihr mitnehmt.")
        p.setFont(font(max(13, 16 * k), 300, 0.06))
        p.setPen(QColor(255, 255, 255, 140))
        where = QRectF(left, h - 40 * k - 10, w - 2 * left, 30 * k + 10)
        if w < h:  # hochkant steht der Hinweis unter dem Text
            where.moveBottom(h - 8 * k)
        else:
            where.moveBottom(h - 52 * k)
        p.drawText(where, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.hint)
        p.end()


class Choice(Tappable):
    """Große Kachel „Serie“ oder „Porträt“."""

    def __init__(self, title: str, text: str, images: list):
        super().__init__()
        self.title, self.text, self.images = title, text, images
        self.setAccessibleName(title)
        self.setMinimumSize(220, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, _):
        p = painter(self)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        w, h = area.width(), area.height()
        path = QPainterPath()
        path.addRoundedRect(area, 20, 20)
        p.setClipPath(path)
        p.fillRect(area, QColor("#17171b"))
        if len(self.images) == 3:
            split = area.left() + w * 0.62
            cover(p, QRectF(area.left(), area.top(), split - area.left() - 2, h), self.images[0])
            cover(p, QRectF(split + 2, area.top(), area.right() - split - 2, h / 2 - 2), self.images[1])
            cover(p, QRectF(split + 2, area.top() + h / 2 + 2, area.right() - split - 2, h / 2 - 2), self.images[2])
        else:
            cover(p, area, self.images[0])
        shade = QLinearGradient(0, area.bottom(), 0, area.top() + h * 0.45)
        shade.setColorAt(0, QColor(0, 0, 0, 225))
        shade.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(area, shade)
        k = max(0.6, min(w / 540, h / 450))
        p.setPen(QColor("white"))
        p.setFont(font(46 * k, 300))
        p.drawText(QPointF(area.left() + 30 * k, area.bottom() - 62 * k), self.title)
        p.setPen(QColor(DIM))
        p.setFont(font(18 * k, 400))
        p.drawText(QPointF(area.left() + 32 * k, area.bottom() - 28 * k), self.text)
        p.setClipping(False)
        p.setPen(QPen(QColor(LINE), 1))
        p.drawPath(path)
        p.end()


class Preview(QWidget):
    """Die gewählten Bilder wie Abzüge auf dem Tisch (höchstens drei nebeneinander)."""

    def __init__(self):
        super().__init__()
        self.images: list = []
        self.more = 0
        self.setMinimumSize(200, 140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def show_images(self, images: list, more: int = 0):
        self.images, self.more = images, more
        self.update()

    def paintEvent(self, _):
        p = painter(self)
        ready = [i for i in self.images if i is not None]
        if ready:
            gap = 18
            slot = (self.width() - gap * (len(ready) - 1)) / len(ready)
            for n, image in enumerate(ready):
                k = min((slot - 24) / image.width(), (self.height() - 24) / image.height())
                w, h = image.width() * k, image.height() * k
                r = QRectF(n * (slot + gap) + (slot - w) / 2, (self.height() - h) / 2, w, h)
                for i in range(10, 0, -2):  # weicher Schatten
                    p.fillRect(r.adjusted(-i, -i + 8, i, i + 8), QColor(0, 0, 0, 26))
                p.drawPixmap(r, image, QRectF(image.rect()))
        if self.more:
            p.setPen(QColor(DIM))
            p.setFont(font(16))
            p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                       f"und {self.more} weitere")
        p.end()


class Thumb(QPushButton):
    """Vorschaubild in der Übersicht, weißer Rahmen wenn gewählt."""

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumSize(110, 70)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.pixmap = None
        self.photo = None  # was gerade zu sehen ist
        self.aimed = None  # was beim Antippen zu sehen war

    def set_pixmap(self, pixmap):
        self.pixmap = pixmap
        self.update()

    def paintEvent(self, _):
        if self.photo is None:
            return
        p = painter(self)
        area = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        path = QPainterPath()
        path.addRoundedRect(area, 14, 14)
        p.setClipPath(path)
        p.fillRect(area, QColor("#17171b"))
        cover(p, area, self.pixmap)
        p.setClipping(False)
        if self.isChecked():
            p.setPen(QPen(QColor("white"), 4))
            p.drawPath(path)
            dot = QRectF(area.right() - 46, area.top() + 12, 34, 34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("white"))
            p.drawEllipse(dot)
            p.setPen(QPen(QColor(BG), 3))
            p.drawLine(dot.center() + QPointF(-8, 0), dot.center() + QPointF(-2, 6))
            p.drawLine(dot.center() + QPointF(-2, 6), dot.center() + QPointF(8, -6))
        p.end()
