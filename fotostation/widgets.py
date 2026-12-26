"""Bausteine der Oberfläche: Stil, Auswahlknöpfe, Bildflächen, Hintergrundaufgaben."""
from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QFont, QColor, QImage, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QLabel, QMessageBox, QListWidget,
                               QListWidgetItem, QPushButton, QScrollArea, QScroller, QSizePolicy,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from .core import Crop, crop_window

INK, ACCENT, GROUND = "#17181c", "#c90064", "#f1f1f4"

STYLE = f"""
* {{ font-family: "Onest", "Segoe UI", "DejaVu Sans"; font-size: 14px; color: {INK}; }}
QMainWindow, QWidget#page {{ background: {GROUND}; }}
QFrame#header, QFrame#panel, QDialog {{ background: white; }}
QFrame#panel {{ border-radius: 20px; }}
QFrame#panel QWidget#inner, QDialog QWidget#inner {{ background: white; }}
QScrollArea {{ border: none; background: transparent; }}
QLabel#title {{ font-size: 26px; font-weight: 700; }}
QLabel#heading {{ font-weight: 600; }}
QLabel#note {{ color: #4b4d57; }}
QLabel#warn {{ color: #8a0045; }}
QLabel#testmode {{ background: #fff3d1; color: #5a3d00; border-radius: 10px; padding: 8px 10px;
  font-weight: 600; }}
QPushButton {{ background: #ececf0; border: 2px solid transparent; border-radius: 12px;
  padding: 0 14px; min-height: 36px; }}
QPushButton:hover {{ background: #e0e0e6; }}
QPushButton:focus {{ border-color: #0089b3; }}
QPushButton:checked {{ background: {INK}; color: white; }}
QPushButton:disabled {{ color: #8b8d97; }}
QPushButton#step {{ background: transparent; border-radius: 20px; font-weight: 600; }}
QPushButton#step:checked {{ background: {INK}; color: white; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border-radius: 26px;
  min-height: 50px; font-size: 17px; font-weight: 700; }}
QPushButton#primary:disabled {{ background: #dcdce2; color: #4b4d57; }}
QPushButton#outline {{ background: white; border: 2px solid {INK}; border-radius: 22px; min-height: 40px; }}
QLineEdit, QComboBox, QPlainTextEdit {{ background: white;
  border: 1px solid #858793; border-radius: 10px; padding: 4px 10px; min-height: 30px; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 2px solid #0089b3; }}
QComboBox QAbstractItemView {{ background: white; selection-background-color: {ACCENT}; selection-color: white; }}
QSlider::groove:horizontal {{ height: 6px; background: #dcdce2; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 18px; margin: -7px 0; border-radius: 9px; }}
QCheckBox {{ spacing: 8px; }}
QListWidget {{ background: white; border: none; border-radius: 20px; padding: 8px; }}
QListWidget::item {{ border: 3px solid transparent; border-radius: 12px; padding: 4px; }}
QListWidget::item:selected {{ border-color: {ACCENT}; background: #fbe6f0; color: {INK}; }}
"""


def message_box(parent, title: str, text: str, buttons=("OK",), icon=QMessageBox.Icon.Warning) -> int:
    """Meldung, die nur dieses Fenster sperrt, nicht den Gästebildschirm. Ergebnis: Nummer des Knopfs."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(icon)
    box.setText(text)
    made = [box.addButton(t, QMessageBox.ButtonRole.RejectRole if t in ("Abbrechen", "Nein", "Schließen")
                          else QMessageBox.ButtonRole.ActionRole) for t in buttons]
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.exec()
    clicked = box.clickedButton()
    return made.index(clicked) if clicked in made else -1


def use_light_theme(app) -> None:
    """Immer hell: im Windows-Dunkelmodus wären sonst Felder schwarz mit schwarzer Schrift."""
    if hasattr(app.styleHints(), "setColorScheme"):  # ab Qt 6.8, auch für die Titelleiste
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, color in ((roles.Window, "#ffffff"), (roles.WindowText, INK), (roles.Base, "#ffffff"),
                        (roles.AlternateBase, GROUND), (roles.Text, INK), (roles.Button, "#ececf0"),
                        (roles.ButtonText, INK), (roles.ToolTipBase, "#ffffff"), (roles.ToolTipText, INK),
                        (roles.PlaceholderText, "#6b6d78"), (roles.Highlight, ACCENT),
                        (roles.HighlightedText, "#ffffff"), (roles.BrightText, "#ffffff"),
                        (roles.Light, "#ffffff"), (roles.Midlight, "#ececf0"), (roles.Mid, "#b9bbc4"),
                        (roles.Dark, "#858793"), (roles.Shadow, "#4b4d57"), (roles.Link, ACCENT)):
        palette.setColor(role, QColor(color))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#8b8d97"))
    app.setPalette(palette)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn, self.signals = fn, _Signals()

    def run(self):
        try:
            result = self.fn()
        except Exception as e:  # Fehler immer an die Oberfläche melden
            self.signals.failed.emit(str(e) or type(e).__name__)  # nie ein leerer Text
        else:
            self.signals.done.emit(result)


_running: set = set()


_slow = None


def slow_pool() -> QThreadPool:
    """Für E-Mail und WhatsApp, damit schwacher Empfang das Drucken nicht aufhält."""
    global _slow
    if _slow is None:
        _slow = QThreadPool()
        _slow.setMaxThreadCount(2)
    return _slow


def run_bg(fn, done=None, failed=None, pool=None):
    """fn im Hintergrund ausführen; done/failed laufen im Oberflächen-Thread."""
    task = _Task(fn)
    _running.add(task.signals)
    holder = task.signals

    def finish(callback, value):
        _running.discard(holder)
        if callback:
            callback(value)

    relay = _Relay(holder, lambda v: finish(done, v), lambda e: finish(failed, e))
    holder.relay = relay
    (pool or QThreadPool.globalInstance()).start(task)


class _Relay(QObject):
    def __init__(self, signals, done, failed):
        super().__init__()
        self._done, self._failed = done, failed
        signals.done.connect(self.on_done, Qt.ConnectionType.QueuedConnection)
        signals.failed.connect(self.on_failed, Qt.ConnectionType.QueuedConnection)

    def on_done(self, value):
        self._done(value)

    def on_failed(self, message):
        self._failed(message)


def label(text="", name="", wrap=True) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def button(text, clicked=None, name="") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if clicked:
        b.clicked.connect(lambda _=False: clicked())
    return b


class Choice(QWidget):
    """Überschrift mit Auswahlknöpfen, von denen genau einer aktiv ist."""
    changed = Signal(object)

    def __init__(self, title: str, options: list, current=None, columns=4):
        super().__init__()
        self.setObjectName("inner")
        self.columns = columns
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(label(title, "heading"))
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        box.addLayout(self.grid)
        self.group = QButtonGroup(self)
        self.values: list = []
        self.set_options(options, current)

    def set_options(self, options, current=None):
        for b in self.group.buttons():
            self.group.removeButton(b)
            b.hide()
            b.deleteLater()
        self.values = [v for v, _ in options]
        for i, (value, text) in enumerate(options):
            b = button(text)
            b.setCheckable(True)
            b.setChecked(value == current)
            b.clicked.connect(lambda _=False, v=value: self.changed.emit(v))
            self.group.addButton(b, i)
            self.grid.addWidget(b, i // self.columns, i % self.columns)

    def value(self):
        i = self.group.checkedId()
        return self.values[i] if i >= 0 else None

    def set_value(self, value):
        if value in self.values:
            self.group.button(self.values.index(value)).setChecked(True)


def panel(width=None, footer: list | None = None) -> tuple[QFrame, QVBoxLayout]:
    """Weiße, abgerundete, scrollbare Fläche."""
    frame = QFrame()
    frame.setObjectName("panel")
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(6, 12, 6, 12)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inner = QWidget()
    inner.setObjectName("inner")
    box = QVBoxLayout(inner)
    box.setContentsMargins(14, 8, 14, 8)
    box.setSpacing(14)
    scroll.setWidget(inner)
    outer.addWidget(scroll)
    for widget in footer or []:  # bleibt immer sichtbar, scrollt nicht mit
        row = QVBoxLayout()
        row.setContentsMargins(14, 0, 14, 0)
        row.addWidget(widget)
        outer.addLayout(row)
    if width:
        frame.setFixedWidth(width)
    return frame, box


class Picture(QWidget):
    """Zeigt ein Bild eingepasst; optional mit Hilfslinien, Spiegelung und Text."""

    def __init__(self, background=INK):
        super().__init__()
        self.image: QImage | None = None
        self.background = background
        self.grid = False
        self.mirror = False
        self.overlay = ""
        self.big_overlay = False  # Countdown für Gäste: sehr groß und durchscheinend
        self.overlay_family = ""
        self.radius = 20
        self.message = ""
        self.setMinimumSize(360, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_image(self, image: QImage | None):
        self.image = image
        self.update()

    def target(self, margin=0) -> QRectF:
        if not self.image or self.image.isNull():
            return QRectF()
        aw, ah = self.width() - 2 * margin, self.height() - 2 * margin
        k = min(aw / self.image.width(), ah / self.image.height())
        w, h = self.image.width() * k, self.image.height() * k
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self.radius, self.radius)
        p.fillPath(path, QColor(self.background))
        p.setClipPath(path)
        r = self.target(24 if self.background != INK else 0)
        if not r.isNull():
            p.save()
            if self.mirror:
                p.translate(self.width(), 0)
                p.scale(-1, 1)
            p.drawImage(r, self.image)
            p.restore()
            if self.grid:
                p.setPen(QPen(QColor(255, 255, 255, 150), 1.5))
                for i in (1, 2):
                    x, y = r.left() + r.width() * i / 3, r.top() + r.height() * i / 3
                    p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                    p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        if self.message:
            p.setPen(QColor("white" if self.background == INK else INK))
            p.drawText(QRectF(self.rect()).adjusted(30, 30, -30, -30),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
        if self.overlay:
            f = p.font()
            f.setPixelSize(max(1, int(self.height() * 0.75)) if self.big_overlay
                           else min(220, self.height() // 2))
            f.setBold(True)
            if self.big_overlay:  # dünne große Ziffern für Gäste
                f.setWeight(QFont.Weight.ExtraLight)
                if self.overlay_family:
                    f.setFamily(self.overlay_family)
            p.setFont(f)
            p.setPen(QColor(0, 0, 0, 60 if self.big_overlay else 140))
            p.drawText(self.rect().adjusted(4, 4, 4, 4), Qt.AlignmentFlag.AlignCenter, self.overlay)
            p.setPen(QColor(255, 255, 255, 170 if self.big_overlay else 255))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.overlay)
        p.end()


class CropView(Picture):
    """Bild mit verschiebbarem Ausschnittrahmen (Maus oder Pfeiltasten)."""

    def __init__(self):
        super().__init__()
        self.crop = Crop()
        self._drag = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setAccessibleName("Ausschnitt verschieben, mit der Maus oder den Pfeiltasten")

    def frame(self) -> QRectF:
        r = self.target()
        x, y, w, h = crop_window(self.crop, self.image.width(), self.image.height())
        k = r.width() / self.image.width()
        return QRectF(r.left() + x * k, r.top() + y * k, w * k, h * k)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.image:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self.frame()
        shade = QPainterPath()
        shade.addRect(self.target())
        hole = QPainterPath()
        hole.addRect(f)
        p.fillPath(shade.subtracted(hole), QColor(23, 24, 28, 165))
        p.setPen(QPen(QColor(255, 255, 255, 140), 1))
        for i in (1, 2):
            x, y = f.left() + f.width() * i / 3, f.top() + f.height() * i / 3
            p.drawLine(QPointF(x, f.top()), QPointF(x, f.bottom()))
            p.drawLine(QPointF(f.left(), y), QPointF(f.right(), y))
        p.setPen(QPen(QColor("white"), 3))
        p.drawRect(f)
        p.end()

    def move_by(self, dx: float, dy: float):
        """Verschiebt den Ausschnitt um Bildpunkte des Vorschaubilds."""
        if not self.image:
            return
        iw, ih = self.image.width(), self.image.height()
        x, y, w, h = crop_window(self.crop, iw, ih)
        self.crop.cx = min(max(x + w / 2 + dx, w / 2), iw - w / 2) / iw
        self.crop.cy = min(max(y + h / 2 + dy, h / 2), ih - h / 2) / ih
        self.update()

    def mousePressEvent(self, e):
        self._drag = e.position()
        self.setFocus()

    def mouseMoveEvent(self, e):
        if self._drag is not None and self.image:
            k = self.image.width() / self.target().width()
            d = e.position() - self._drag
            self._drag = e.position()
            self.move_by(d.x() * k, d.y() * k)

    def mouseReleaseEvent(self, _):
        self._drag = None

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}.get(e.key())
        if step and self.image:
            s = self.image.width() / 80
            self.move_by(step[0] * s, step[1] * s)
        else:
            super().keyPressEvent(e)


class StripPainter(QStyledItemDelegate):
    """Vorschaubild mit Haken; Rahmen um das Foto, das gerade groß zu sehen ist."""

    def paint(self, p, option, index):
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(option.rect).adjusted(5, 4, -5, -4)
        path = QPainterPath()
        path.addRoundedRect(area, 10, 10)
        p.setClipPath(path)
        p.fillRect(area, QColor("#e6e6ea"))
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon:
            size = icon.actualSize(QSize(360, 360))
            if not size.isEmpty():  # flächenfüllend
                k = max(area.width() / size.width(), area.height() / size.height())
                w, h = area.width() / k, area.height() / k
                p.drawPixmap(area, icon.pixmap(size),
                             QRectF((size.width() - w) / 2, (size.height() - h) / 2, w, h))
        p.setClipping(False)
        if index.data(PhotoStrip.CURRENT):
            p.setPen(QPen(QColor(ACCENT), 4))
            p.drawPath(path)
        checked = bool(index.data(PhotoStrip.CHECKED))
        dot = PhotoStrip.dot(area)
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(QColor(ACCENT) if checked else QColor(0, 0, 0, 90))
        p.drawEllipse(dot)
        if checked:
            p.setPen(QPen(QColor("white"), 3))
            c = dot.center()
            p.drawLine(c + QPointF(-6, 0), c + QPointF(-2, 5))
            p.drawLine(c + QPointF(-2, 5), c + QPointF(7, -5))
        p.restore()


class PhotoStrip(QListWidget):
    """Alle Fotos klein untereinander: antippen = groß ansehen, Haken = für den Auftrag."""

    CURRENT = Qt.ItemDataRole.UserRole + 1
    CHECKED = Qt.ItemDataRole.UserRole + 2
    opened = Signal(object)
    toggled = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFixedWidth(150)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setItemDelegate(StripPainter(self))
        self.setStyleSheet("QListWidget { padding: 4px; }")
        QScroller.grabGesture(self.viewport(), QScroller.ScrollerGestureType.TouchGesture)

    @staticmethod
    def dot(area: QRectF) -> QRectF:
        return QRectF(area.right() - 32, area.top() + 6, 26, 26)

    def show_photos(self, entries: list):
        """entries: (Foto, Bild, gewählt, gerade groß)."""
        position = self.verticalScrollBar().value()
        self.clear()
        for photo, icon, checked, current in entries:
            item = QListWidgetItem(icon, "")
            item.setData(Qt.ItemDataRole.UserRole, photo)
            item.setData(self.CHECKED, checked)
            item.setData(self.CURRENT, current)
            item.setSizeHint(QSize(128, 92))
            self.addItem(item)
        self.doItemsLayout()
        self.verticalScrollBar().setValue(position)
        for i in range(self.count()):
            if self.item(i).data(self.CURRENT):
                self.scrollToItem(self.item(i))

    def mouseReleaseEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        super().mouseReleaseEvent(event)
        if item is None or event.button() != Qt.MouseButton.LeftButton:
            return
        area = QRectF(self.visualItemRect(item)).adjusted(5, 4, -5, -4)
        hit = self.dot(area).adjusted(-10, -8, 8, 10)  # auch mit dem Finger gut zu treffen
        signal = self.toggled if hit.contains(event.position()) else self.opened
        signal.emit(item.data(Qt.ItemDataRole.UserRole))
