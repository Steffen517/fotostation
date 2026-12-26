"""Gästebildschirm auf dem zweiten Monitor: die Fotobox.

Startbild → Serie oder Porträt → Countdown → Ergebnis → Drucken oder E-Mail.
Die Auswahl des Bedieners bleibt unberührt, und es öffnen sich hier nie Dialoge.
"""
from __future__ import annotations

import logging
import tempfile
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from . import core, gallery, mail, printing
from . import guest_ui as ui
from . import poster as posters
from .widgets import Picture, button, label, run_bg

PER_PAGE = 6
PRINT_SECONDS = 45  # je Blatt, laut Handbuch gut 40 s
IDLE_MS = 60_000
LOOK_MS = 12_000  # so lange bleibt ein Foto des Bedieners stehen
COUNT_FROM = 3
READY_MS = 2_000  # „Stellt euch auf“ vor der ersten Aufnahme
SHOW_MS = 1_000  # so lange ist das frische Foto zu sehen
SERIES = 3
CACHE = 24  # so viele Vorschaubilder bleiben im Speicher
GUARD_S = 0.5  # so lange nach dem Start zählt noch keine Wahl (Doppeltippen)
START, FORMAT, CAPTURE, RESULT, EMAIL, STATUS, PHOTOS, PIN = range(8)


def minutes(sheets: int) -> str:
    n = max(1, round(sheets * PRINT_SECONDS / 60))
    return f"{n} Minute{'n' if n != 1 else ''}"


def big(text, clicked=None, name="", icon="") -> QPushButton:
    b = button(text, clicked, name)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if icon:
        b.setProperty("symbol", icon)
        b.setIcon(ui.icon(icon, ui.BG if name == "primary" else "white"))
    return b


class CaptureScreen(QWidget):
    """Live-Bild bildschirmfüllend, darüber Fortschritt und „Abbrechen“."""
    tapped = Signal()

    def mouseReleaseEvent(self, event):
        self.tapped.emit()

    def __init__(self, abort):
        super().__init__()
        self.setObjectName("page")
        self.view = Picture(ui.BG)
        self.view.setParent(self)
        self.view.setMinimumSize(0, 0)
        self.view.radius = 0
        self.view.overlay_family = ui.family()
        self.segments = [QFrame(self) for _ in range(SERIES)]
        self.caption = ui.Caption()
        self.caption.on_photo = True
        self.caption.setParent(self)
        self.abort = big("Abbrechen", abort, "abort")
        self.abort.setParent(self)
        self.k = 1.0

    def progress(self, taken: int, total: int):
        for i, bar in enumerate(self.segments):
            bar.setVisible(total > 1)
            bar.setStyleSheet(f"background: {'white' if i <= taken else 'rgba(255,255,255,70)'};")

    def arrange(self):
        w, h, k = self.width(), self.height(), self.k
        self.view.setGeometry(0, 0, w, h)
        seg, gap = round(64 * k), round(12 * k)
        x = (w - SERIES * seg - (SERIES - 1) * gap) // 2
        for i, bar in enumerate(self.segments):
            bar.setGeometry(x + i * (seg + gap), round(34 * k), seg, max(2, round(3 * k)))
        self.caption.k = k
        self.caption.setGeometry(0, round(48 * k), w, round(34 * k))
        self.abort.adjustSize()
        self.abort.setGeometry(round(40 * k), h - round(92 * k), max(150, round(170 * k)), round(54 * k))

    def resizeEvent(self, event):
        self.arrange()
        super().resizeEvent(event)


class GuestWindow(QWidget):
    def __init__(self, host):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.host = host  # das Hauptfenster
        self.setObjectName("guest")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Fotostation: Gäste")
        self.setMinimumSize(320, 240)  # sonst hält die große Schrift das Fenster groß
        self.allow_close = False
        self.busy = False  # Druck oder E-Mail wird vorbereitet
        self.shooting = False  # Gast hat ausgelöst: Countdown, Aufnahme, Anzeige
        self.showing = False  # das frische Foto steht gerade auf dem Bildschirm
        self.order: dict = {}  # gewähltes Foto -> Abzüge
        self.singles: dict = {}  # Collage -> ihre drei Einzelfotos (für die E-Mail)
        self.handed: dict = {}  # schon gedruckt, falls ein Auftrag abgebrochen ist
        self.shots: list = []
        self.total_shots = 1
        self.count = 0
        self.page = 0
        self.thumbs: dict = {}
        self.shown: dict = {}  # Foto -> Zuschnitt, so wie ihn die Gäste sehen
        self.loading: set = set()
        self.pending: list = []  # Ordner der eigenen E-Mails im Postausgang
        self.pin_typed = ""
        self.poster_path = None
        self.format_since = 0.0
        self.k = 0.0
        self.badges: list = []
        self.closers: list = []
        self.captions: list = []
        self.margins: list = []

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        box.addWidget(self.stack)
        for build in (self._start_page, self._format_page, self._capture_page, self._result_page,
                      self._mail_page, self._status_page, self._photo_page, self._pin_page):
            self.stack.addWidget(build())
        self.idle = QTimer(self, interval=IDLE_MS, singleShot=True, timeout=self._idle)
        self.later = QTimer(self, interval=15_000, singleShot=True, timeout=self._mail_later)
        self.look = QTimer(self, interval=LOOK_MS, singleShot=True, timeout=self._rest)
        self.counter = QTimer(self, interval=1000, timeout=self._count_tick)
        self.ready = QTimer(self, interval=READY_MS, singleShot=True, timeout=self._begin_count)
        self.shown_timer = QTimer(self, interval=SHOW_MS, singleShot=True, timeout=self._after_shot)
        self._scale(1.0)
        self.apply()

    # ---------- Aufbau ----------
    def _page(self, margins=(56, 36, 56, 40)):
        page = QWidget()
        page.setObjectName("page")
        box = QVBoxLayout(page)
        box.setContentsMargins(*margins)
        self.margins.append((box, margins))
        return page, box

    def _head(self, box, title: str, back=None):
        """Zurück links, gesperrte Überschrift in der Mitte, Beenden rechts."""
        row = QHBoxLayout()
        left = big("", back, "round", "back") if back else None
        if left:
            left.setAccessibleName("Zurück")
            row.addWidget(left)
        else:
            row.addSpacing(56)
        caption = ui.Caption(title)
        self.captions.append(caption)
        row.addWidget(caption, 1)
        badge = label("Testmodus", "badge", wrap=False)
        self.badges.append(badge)
        row.addWidget(badge)
        close = big("", self.ask_pin, "round", "close")
        close.setAccessibleName("Gästebildschirm beenden")
        self.closers.append(close)
        row.addWidget(close)
        box.addLayout(row)
        return caption

    def _start_page(self):
        self.start_screen = ui.StartScreen()
        self.start_screen.tapped.connect(self.start)
        corner = QHBoxLayout(self.start_screen)
        corner.setContentsMargins(20, 20, 20, 20)
        corner.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        badge = label("Testmodus", "badge", wrap=False)
        self.badges.append(badge)
        corner.addWidget(badge)
        close = big("", self.ask_pin, "round", "close")
        close.setAccessibleName("Gästebildschirm beenden")
        self.closers.append(close)
        corner.addWidget(close)
        return self.start_screen

    def _format_page(self):
        page, box = self._page()
        self.format_title = self._head(box, "Wie möchtet ihr es?", self.reset)
        images = [QPixmap(str(ui.ASSETS / f"p{i}.jpg")) for i in (1, 2, 3)]
        self.series_choice = ui.Choice("Serie", "Drei Aufnahmen auf einer Karte", images)
        self.single_choice = ui.Choice("Porträt", "Eine Aufnahme, ganzflächig", images[:1])
        self.series_choice.tapped.connect(lambda: self._choose(SERIES))
        self.single_choice.tapped.connect(lambda: self._choose(1))
        self.choices = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.choices.setSpacing(36)
        self.choices.setContentsMargins(24, 32, 24, 20)
        self.choices.addWidget(self.series_choice)
        self.choices.addWidget(self.single_choice)
        box.addLayout(self.choices, 1)
        self.browse_button = big("", self.show_photos, "quiet")
        box.addWidget(self.browse_button, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    def _capture_page(self):
        self.capture_screen = CaptureScreen(self.abort)
        self.live_view = self.capture_screen.view
        self.capture_screen.tapped.connect(self._tap_capture)
        return self.capture_screen

    def _result_page(self):
        page, box = self._page()
        self.result_title = self._head(box, "Euer Bild")
        row = self.result_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        row.setSpacing(48)
        box.addLayout(row, 1)
        self.preview = ui.Preview()
        row.addWidget(self.preview, 1)
        side = self.side = QWidget()
        side.setObjectName("page")
        row.addWidget(side)
        column = self.column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(14)
        column.addStretch()
        self.print_button = big("Drucken", self.print_order, "primary", "print")
        column.addWidget(self.print_button)
        self.stepper = QFrame()
        self.stepper.setObjectName("stepper")
        steps = QHBoxLayout(self.stepper)
        steps.setContentsMargins(4, 0, 4, 0)
        self.minus = big("−", lambda: self.change(-1), "step")
        self.plus = big("+", lambda: self.change(1), "step")
        self.amount = label("", "amount", wrap=False)
        self.amount.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for widget, stretch in ((self.minus, 0), (self.amount, 1), (self.plus, 0)):
            steps.addWidget(widget, stretch)
        column.addWidget(self.stepper)
        self.info = label("", "dim")
        self.info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.info)
        self.mail_button = big("Per E-Mail", self.open_mail, "", "mail")
        column.addWidget(self.mail_button)
        self.again_button = big("Neue Aufnahme", self.again, "", "camera")
        column.addWidget(self.again_button)
        self.done_button = big("Fertig", self.reset, "quiet")
        column.addWidget(self.done_button)
        column.addStretch()
        self.other_button = big("Alle Bilder ansehen", self.show_photos, "quiet")
        box.addWidget(self.other_button, 0, Qt.AlignmentFlag.AlignLeft)
        return page

    def _mail_page(self):
        page, box = self._page((56, 30, 56, 30))
        self._head(box, "Per E-Mail", lambda: self.stack.setCurrentIndex(RESULT))
        line = QHBoxLayout()
        line.setSpacing(30)
        self.address = QLineEdit()
        self.address.setReadOnly(True)  # Eingabe nur über die Tasten unten
        self.address.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.address.setPlaceholderText("E-Mail-Adresse")
        self.address.textChanged.connect(lambda _: self._check_mail())
        line.addWidget(self.address, 1)
        self.send_button = big("Senden", self.send_order, "primary")
        line.addWidget(self.send_button)
        box.addLayout(line)
        self.consent = QCheckBox("Alle auf dem Bild sind einverstanden.")
        self.consent.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.consent.toggled.connect(lambda _: self._check_mail())
        box.addWidget(self.consent)
        self.mail_hint = label("", "dim")
        box.addWidget(self.mail_hint)
        for keys in ("1234567890", "qwertzuiopü", "asdfghjklöä",
                     list("yxcvbnm.-_+") + ["⌫"],
                     ["@", "@gmail.com", "@gmx.de", "@web.de", ".de", ".com"]):
            row = QHBoxLayout()
            row.setSpacing(8)
            for key in keys:
                domain = len(key) > 1
                b = big(key, lambda key=key: self.type_key(key), "domain" if domain else "key")
                b.setMinimumWidth(len(key) * 9 + 6 if domain else 24)
                row.addWidget(b, len(key) + 4 if domain else 3 if key == "@" else 1)  # lange Endungen brauchen mehr Platz
            box.addLayout(row, 1)
        return page

    def _status_page(self):
        page, box = self._page()
        box.addStretch()
        self.message = label("", "headline")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.message)
        box.addStretch()
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addStretch()
        self.to_picture = big("Zurück zum Bild", self.show_result)
        self.also_mail = big("Auch per E-Mail", self.open_mail, "", "mail")
        self.finished = big("Fertig", self.reset, "primary")
        for widget in (self.to_picture, self.also_mail, self.finished):
            widget.setMinimumWidth(220)
            row.addWidget(widget)
        row.addStretch()
        box.addLayout(row)
        return page

    def _photo_page(self):
        page, box = self._page()
        self._head(box, "Eure Bilder", self._leave_photos)
        self.empty = label("Noch keine Bilder.", "headline")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.empty, 1)
        self.grid_widget = QWidget()
        self.grid_widget.setObjectName("page")
        grid = self.grid = QGridLayout(self.grid_widget)
        grid.setContentsMargins(0, 12, 0, 12)
        grid.setSpacing(12)
        self.tiles = [ui.Thumb() for _ in range(PER_PAGE)]
        for i, tile in enumerate(self.tiles):
            tile.pressed.connect(lambda tile=tile: setattr(tile, "aimed", tile.photo))
            tile.clicked.connect(lambda _=False, i=i: self.tap(i))
            grid.addWidget(tile, i // 3, i % 3)
        box.addWidget(self.grid_widget, 1)
        nav = QHBoxLayout()
        self.back = big("Neuere", lambda: self.turn(-1), "", "back")
        self.page_info = label("", "dim", wrap=False)
        self.forward = big("Ältere", lambda: self.turn(1))
        self.next_button = big("Weiter", self.show_result, "primary")
        self.next_button.setMinimumWidth(240)
        for widget in (self.back, self.page_info, self.forward):
            nav.addWidget(widget)
        nav.addStretch()
        nav.addWidget(self.next_button)
        box.addLayout(nav)
        return page

    def _pin_page(self):
        page, box = self._page()
        box.addStretch()
        self.pin_label = label("PIN eingeben", "headline")
        self.pin_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.pin_label)
        pad = QGridLayout()
        for i, key in enumerate(["1", "2", "3", "4", "5", "6", "7", "8", "9", "Zurück", "0", "⌫"]):
            b = big(key, lambda key=key: self.type_pin(key))
            b.setMinimumWidth(110)
            pad.addWidget(b, i // 3, i % 3)
        row = QHBoxLayout()
        row.addStretch()
        row.addLayout(pad)
        row.addStretch()
        box.addLayout(row)
        box.addStretch()
        return page

    # ---------- Ablauf ----------
    def photos(self) -> list:
        return list(reversed(self.host.guest_photos))  # das neueste zuerst

    def live_possible(self) -> bool:
        s = self.host.settings
        return (s.guest_live or s.guest_shoot) and not self.host.camera_mode()

    def can_take(self) -> bool:
        return self.host.settings.guest_shoot and self.live_possible()

    def wants_live(self) -> bool:
        # schon bei der Auswahl, damit das Bild beim Countdown bereit ist
        return self.isVisible() and self.live_possible() and self.stack.currentIndex() in (FORMAT, CAPTURE)

    def _free(self) -> bool:
        """Kein Gast ist gerade mit etwas beschäftigt."""
        return (not self.busy and not self.shooting and not self.order
                and self.stack.currentIndex() in (START, FORMAT, CAPTURE, PHOTOS))

    def start(self):
        """Bildschirm berührt."""
        self.touched()
        if self.can_take():
            self.again()
        else:
            self.show_photos()

    def again(self):
        if self.busy or self.shooting:
            return
        self._forget_choice()
        if not self.can_take():
            self.show_photos()
            return
        self.format_title.set("Wie möchtet ihr es?")
        count = len(self.host.guest_photos)
        self.browse_button.setText(f"Eure Bilder ansehen ({count})")
        self.browse_button.setVisible(bool(count))
        if self.stack.currentIndex() != FORMAT:
            self.format_since = time.monotonic()
        self.stack.setCurrentIndex(FORMAT)

    def _choose(self, total: int):
        if time.monotonic() - self.format_since >= GUARD_S:
            self.shoot(total)

    def _tap_capture(self):
        """Countdown des Bedieners ohne Foto: eine Berührung führt weiter."""
        if not self.shooting and not self.counter.isActive():
            self.start()

    def _forget_choice(self):
        self.order.clear()
        self.handed.clear()
        self.pending = []
        self.later.stop()
        self.look.stop()
        self.address.clear()
        self.consent.setChecked(False)

    def show_photos(self):
        if self.busy or self.shooting:
            return
        self.look.stop()
        self.page = 0
        self.stack.setCurrentIndex(PHOTOS)
        self.refresh()

    def _leave_photos(self):
        self._forget_choice()
        if self.can_take():
            self.again()
        else:
            self.reset()

    def _rest(self):
        """Niemand hat getippt: zurück zum Startbild."""
        if not self.busy and not self.shooting:
            self.reset()

    # ---------- Aufnehmen ----------
    def shoot(self, total: int = 1):
        if self.shooting or self.busy or not self.can_take():
            return
        if not self.host.guest_can_shoot():
            self.format_title.set("Die Kamera ist beschäftigt, bitte gleich noch einmal")
            return
        self._forget_choice()
        self.shooting = True
        self.total_shots = total
        self.shots = []
        self.touched()
        self.stack.setCurrentIndex(CAPTURE)
        self.capture_screen.abort.show()
        self._progress("Stellt euch auf")
        self.ready.start()

    def _progress(self, text=""):
        taken = len(self.shots)
        self.capture_screen.progress(taken, self.total_shots)
        self.capture_screen.caption.set(text or (f"Aufnahme {taken + 1} von {self.total_shots}"
                                                 if self.total_shots > 1 else "Lächeln"))

    def _begin_count(self):
        self.count = COUNT_FROM
        self._progress()
        self.capture_screen.abort.show()
        self._big_number(str(self.count))
        self.counter.start()

    def _big_number(self, text: str):
        self.live_view.big_overlay = True
        self.live_view.overlay = text
        self.live_view.update()

    def _count_tick(self):
        self.count -= 1
        if self.count > 0:
            self._big_number(str(self.count))
            return
        self.counter.stop()
        self._big_number("")
        if not self.isVisible() or not self.host.guest_can_shoot():
            self._shot_failed()
            return
        self.capture_screen.abort.hide()
        self.capture_screen.caption.set("Einen Moment")
        self.host.guest_capture(self._shot_taken, self._shot_failed)

    def _shot_taken(self, photo):
        self.shots.append(photo)
        try:
            image = printing.to_qimage(gallery.preview(photo.original, 1600))
        except Exception:
            logging.exception("Gastfoto nicht angezeigt")
            self._after_shot()
            return
        self.showing = True
        self.live_view.mirror = False  # das Foto so, wie es gedruckt wird
        self.live_view.message = ""
        self.live_view.set_image(image)
        self.shown_timer.start()

    def _after_shot(self):
        self.showing = False
        self.live_view.set_image(None)
        self.touched()
        if len(self.shots) < self.total_shots:
            self._begin_count()
        elif self.total_shots > 1:
            self._make_collage()
        else:
            self.shooting = False
            self.show_result(self.shots)

    def _make_collage(self):
        self.capture_screen.caption.set("Euer Bild entsteht")
        shots = [(p, replace(p.crop)) for p in self.shots]
        title = self.host.settings.guest_title.strip()
        folder = core.data_dir() / "eingang"

        def work():
            images = [core.cut(core.load_image(p.original), crop) for p, crop in shots]
            folder.mkdir(exist_ok=True)
            path = folder / f"collage-{datetime.now():%H%M%S%f}.jpg"
            core.make_collage(images, title, f"{datetime.now():%d.%m.}").save(path, quality=95, dpi=(300, 300))
            return path

        def done(path):
            photo = self.host.add_photo(path, quiet=True)  # während shooting: löst hier nichts aus
            self.shooting = False
            if photo is None:
                self.show_result(self.shots)
                return
            self.singles[photo] = list(self.shots)
            self.host._gallery_info()
            self.show_result([photo])

        def failed(message):
            logging.warning("Collage nicht erstellt: %s", message)
            self.shooting = False
            self.show_result(self.shots)  # dann eben die einzelnen Fotos

        run_bg(work, done, failed)

    def abort(self):
        if not self.shooting or not (self.ready.isActive() or self.counter.isActive()):
            return
        self._stop_shot()
        self.again()

    def _stop_shot(self):
        self.ready.stop()
        self.counter.stop()
        self.shown_timer.stop()
        self._big_number("")
        self.showing = False
        self.shooting = False

    def _shot_failed(self):
        self._stop_shot()
        self.again()
        self.format_title.set("Das hat nicht geklappt, bitte noch einmal")
        self.touched()

    # ---------- Ergebnis ----------
    def _limit(self) -> int:
        """Höchste Zahl Abzüge je gewähltem Bild; 0, wenn zu viele Bilder gewählt sind."""
        s = self.host.settings
        limit = s.guest_max_photo or 99
        if s.guest_max_order and self.order:
            limit = min(limit, s.guest_max_order // len(self.order))
        return limit

    def show_result(self, chosen=None):
        if self.busy:
            return
        if chosen:
            self.order = {p: 1 for p in chosen}
            self.handed.clear()
        if not self.order:
            return
        copies = min(max(1, next(iter(self.order.values()))), self._limit())
        for photo in self.order:
            self.order[photo] = copies
        self.look.stop()
        self.stack.setCurrentIndex(RESULT)
        self._update_result()
        self.touched()

    def change(self, step: int):
        if self.busy or not self.order:
            return
        copies = max(1, min(next(iter(self.order.values())) + step, self._limit()))
        for photo in self.order:
            self.order[photo] = copies if self._limit() else 0
        self.touched()
        self._update_result()

    def _pixmap(self, photo):
        key = self._key(photo)
        pixmap = self.thumbs.get(key)
        if pixmap:
            self.thumbs[key] = self.thumbs.pop(key)  # zuletzt gebraucht ans Ende
            self.shown[photo] = replace(photo.crop)
        else:
            self._load_thumb(photo)
        return pixmap

    def _update_result(self):
        s = self.host.settings
        chosen = list(self.order)
        self.preview.show_images([self._pixmap(p) for p in chosen[:3]], max(0, len(chosen) - 3))
        self.result_title.set("Euer Bild" if len(chosen) == 1 else f"Eure {len(chosen)} Bilder")
        copies = next(iter(self.order.values()), 0)
        sheets = sum(self.order.values())
        mailing = s.guest_mail and not mail.sender_problem(s)
        self.print_button.setVisible(s.guest_print)
        self.stepper.setVisible(s.guest_print)
        left = sum(max(0, n - self.handed.get(p, 0)) for p, n in self.order.items())
        self.print_button.setEnabled(bool(left) and not self.busy)
        each = " je Bild" if len(chosen) > 1 else ""
        self.amount.setText(f"{copies} {'Abzug' if copies == 1 else 'Abzüge'}{each}")
        self.minus.setEnabled(copies > 1)
        self.plus.setEnabled(copies < self._limit())
        if s.guest_print and not self._limit():
            text = f"Höchstens {s.guest_max_order} Abzüge. Bitte weniger Bilder wählen."
        elif not s.guest_print and not mailing:
            text = "Bitte wendet euch an das Team."
        else:
            text = ""
            if s.guest_print:
                text = f"Dauert etwa {minutes(left)}" if left else "Diese Abzüge wurden schon gedruckt."
        self.info.setText(text)
        self.mail_button.setVisible(mailing)
        self.again_button.setVisible(self.can_take())
        self.other_button.setVisible(len(self.host.guest_photos) > 1 or not self.can_take())

    # ---------- Übersicht ----------
    def _key(self, photo):
        c = photo.crop
        return photo, c.format, c.zoom, c.angle, c.cx, c.cy, c.style

    def _load_thumb(self, photo):
        key, crop = self._key(photo), replace(photo.crop)
        if key in self.thumbs or key in self.loading:
            return
        self.loading.add(key)

        def work():
            im = core.cut(gallery.preview(photo.original, 1400), crop)
            im.thumbnail((1100, 1100))
            return printing.to_qimage(im)

        def done(image):
            self.loading.discard(key)
            self.thumbs[key] = QPixmap.fromImage(image)
            while len(self.thumbs) > CACHE:  # sonst wächst der Speicher den ganzen Abend
                del self.thumbs[next(iter(self.thumbs))]
            self.refresh()

        def failed(message):
            self.loading.discard(key)
            logging.warning("Gastbild nicht geladen: %s", message)

        run_bg(work, done, failed)

    def refresh(self):
        photos = self.photos()
        known = set(photos)
        had = bool(self.order)
        for photo in [p for p in self.order if p not in known]:
            del self.order[photo]
        for key in [k for k in self.thumbs if k[0] not in known]:
            del self.thumbs[key]
        self.shown = {p: c for p, c in self.shown.items() if p in known}
        self.singles = {p: [x for x in v if x in known] for p, v in self.singles.items() if p in known}
        page = self.stack.currentIndex()
        if page == RESULT:
            if self.order:
                self._update_result()
            elif had:
                self.reset()
        if page != PHOTOS:
            return
        pages = max(1, (len(photos) + PER_PAGE - 1) // PER_PAGE)
        self.page = min(self.page, pages - 1)
        shown = photos[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]
        self.empty.setVisible(not photos)
        self.grid_widget.setVisible(bool(photos))
        for i, tile in enumerate(self.tiles):
            photo = shown[i] if i < len(shown) else None
            tile.photo = photo
            tile.setEnabled(photo is not None)
            tile.setChecked(photo in self.order)
            if photo is not None:
                tile.setAccessibleName(f"Foto {self.page * PER_PAGE + i + 1}")
            tile.set_pixmap(self._pixmap(photo) if photo is not None else None)
        self.back.setVisible(pages > 1)
        self.forward.setVisible(pages > 1)
        self.back.setEnabled(self.page > 0)
        self.forward.setEnabled(self.page < pages - 1)
        self.page_info.setText(f"{self.page + 1} / {pages}" if pages > 1 else "")
        self.next_button.setEnabled(bool(self.order))
        self.next_button.setText(f"Weiter ({len(self.order)})" if self.order else "Bild antippen")

    def turn(self, step):
        self.page = max(0, self.page + step)
        self.refresh()

    def tap(self, index):
        tile = self.tiles[index]
        photo = tile.aimed or tile.photo
        tile.aimed = None
        if self.busy or photo not in self.host.guest_photos:
            return
        if photo in self.order:
            del self.order[photo]
        else:
            self.order[photo] = 1
        self.handed.pop(photo, None)  # neu gewählt zählt neu
        self.touched()
        self.refresh()

    # ---------- Drucken ----------
    def _status(self, text, mail_offer=False, done=True):
        self.message.setText(text)
        self.also_mail.setVisible(mail_offer)
        self.to_picture.setVisible(done and bool(self.order))
        self.finished.setVisible(done)
        self.stack.setCurrentIndex(STATUS)

    def print_order(self):
        s = self.host.settings
        jobs = [(p, replace(self.shown.get(p, p.crop)), n - self.handed.get(p, 0))
                for p, n in self.order.items() if n - self.handed.get(p, 0) > 0]
        if self.busy or not s.guest_print or not jobs:
            return
        self.busy = True
        self.later.stop()
        self.pending = []
        total = sum(n for _, _, n in jobs)
        offer = s.guest_mail and not mail.sender_problem(s)
        self._status("Eure Bilder werden vorbereitet …", done=False)

        def finish(problem=""):
            self.busy = False
            self.touched()
            self.host.guest_print_finished(problem)
            if problem:
                self._status("Das Drucken hat nicht geklappt.\nBitte wendet euch an das Team.")
            else:
                self.handed.clear()
                what = "Euer Bild wird" if total == 1 else "Eure Bilder werden"
                self._status(f"{what} gedruckt.\nDas dauert etwa {minutes(total)}.", offer)

        def next_job(index):
            if index >= len(jobs):
                finish()
                return
            photo, crop, copies = jobs[index]

            def render():  # im Hintergrund: laden und zuschneiden
                result = core.cut(core.load_image(photo.original), crop)
                return core.make_sheet(result, crop.format, "voll", "", True)

            def send(rendered):
                sheet, fmt, borderless = rendered
                try:
                    note = printing.print_sheet(s, sheet, fmt, copies, borderless)
                    self.handed[photo] = self.handed.get(photo, 0) + copies  # nicht doppelt drucken
                    self.host.printed(photo, copies, s.test_mode)
                    if not s.test_mode:
                        self.host.watch_printer(copies)
                        if printing.NOT_BORDERLESS in (note or ""):
                            self.host.show_warning(printing.NOT_BORDERLESS)
                    next_job(index + 1)
                except Exception as e:  # sonst bliebe der Bildschirm hängen
                    logging.exception("Gastdruck")
                    handed = getattr(e, "handed", 0)
                    if handed:
                        self.handed[photo] = self.handed.get(photo, 0) + handed
                        self.host.printed(photo, handed, s.test_mode)
                        self.host.watch_printer(handed)
                    finish(str(e) or type(e).__name__)

            run_bg(render, send, finish)

        next_job(0)

    # ---------- E-Mail ----------
    def _mail_photos(self) -> list:
        """Die gewählten Bilder; bei einer Serie auch die Einzelfotos."""
        out = []
        for photo in self.order:
            out += [p for p in [photo, *self.singles.get(photo, [])] if p not in out]
        return out

    def open_mail(self):
        if not self.order:
            return
        self.address.clear()
        self.consent.setChecked(False)
        self.stack.setCurrentIndex(EMAIL)
        self._check_mail()

    def type_key(self, key):
        self.touched()
        text = self.address.text()
        if key == "⌫":
            text = text[:-1]
        elif len(key) > 1 and key.startswith("@"):
            text = text.split("@")[0] + key
        elif len(text) < 100:
            text += key
        self.address.setText(text)

    def _check_mail(self):
        recipients = mail.parse_recipients(self.address.text())
        ok = len(recipients) == 1
        self.send_button.setEnabled(ok and self.consent.isChecked() and not self.busy)
        self.mail_hint.setText("Bei schwachem Empfang kommt die E-Mail etwas später.")

    def send_order(self):
        s = self.host.settings
        to = mail.parse_recipients(self.address.text())
        photos = [(p, replace(self.shown.get(p, p.crop))) for p in self._mail_photos()]
        if (self.busy or len(to) != 1 or not photos or not self.consent.isChecked()
                or not s.guest_mail or mail.sender_problem(s)):
            return
        self.busy = True
        outbox = self.host.outbox
        self._status("Eure E-Mail wird vorbereitet …", done=False)

        def work():
            with tempfile.TemporaryDirectory() as folder:
                files = []
                for i, (photo, crop) in enumerate(photos):
                    result = core.cut(core.load_image(photo.original), crop)
                    files.append(Path(folder) / f"{i}.jpg")
                    core.mail_image(result, "mittel").save(files[-1], quality=90)
                batches = gallery.mail_batches(files)
                folders = []
                for number, images in enumerate(batches, 1):
                    part = f" (Teil {number} von {len(batches)})" if len(batches) > 1 else ""
                    folders.append(outbox.add(to[0], s.subject + part, s.mail_text, images, s.test_mode))
                return folders

        def done(folders):
            self.busy = False
            self.pending = folders
            self.address.clear()  # die nächsten Gäste sehen die Adresse nicht
            self.touched()
            self.refresh()
            self._status("Eure Bilder werden gesendet …")
            self.later.start()
            self.host.send_outbox()

        def failed(message):
            self.busy = False
            logging.warning("Gast-E-Mail nicht vorbereitet: %s", message)
            self._status("Das Senden hat nicht geklappt.\nBitte wende dich an das Team.")
            self.host.show_warning(f"E-Mail eines Gastes nicht vorbereitet: {message}")

        run_bg(work, done, failed)

    def mail_result(self):
        """Nach jedem Versandlauf: sind die eigenen E-Mails weg?"""
        if not self.pending or self.busy:
            return
        waiting = {folder: data for folder, data in self.host.outbox.items() if folder in self.pending}
        if not waiting:
            text = "Eure Bilder wurden gesendet."
            if self.host.settings.test_mode:
                text = "Testmodus: Die E-Mail wurde nur gespeichert."
            self.pending = []
        elif any(d["stopped"] for d in waiting.values()):
            text = "Die E-Mail konnte nicht gesendet werden.\nBitte wende dich an das Team."
            self.pending = []
        elif any(d["tries"] for d in waiting.values()):
            self._mail_later()
            return
        else:
            return  # noch nicht an der Reihe
        self.later.stop()
        if self.stack.currentIndex() == STATUS:
            self.message.setText(text)

    def mails_dropped(self):
        if self.pending:
            self.pending = []
            self.later.stop()
            if self.stack.currentIndex() == STATUS:
                self.message.setText("Die E-Mail wurde nicht gesendet.\nBitte wende dich an das Team.")

    def _mail_later(self):
        self.later.stop()
        if self.pending and not any(f in self.pending for f, _ in self.host.outbox.items()):
            self.mail_result()  # doch schon weg
            return
        if self.pending and self.stack.currentIndex() == STATUS:
            self.message.setText("Der Empfang ist gerade schwach.\n"
                                 "Eure Bilder sind gespeichert und kommen später an.")

    # ---------- Beenden und Zurücksetzen ----------
    def ask_pin(self):
        self.pin_typed = ""
        self.pin_label.setText("PIN eingeben")
        self.stack.setCurrentIndex(PIN)

    def type_pin(self, key):
        self.touched()
        if key == "Zurück":
            self.reset()
            return
        self.pin_typed = self.pin_typed[:-1] if key == "⌫" else self.pin_typed + key
        pin = self.host.settings.guest_pin
        self.pin_label.setText("●" * len(self.pin_typed) or "PIN eingeben")
        if pin and self.pin_typed == pin:
            self.reset()
            self.host.close_guest_screen()
        elif len(self.pin_typed) >= max(len(pin), 1):
            self.pin_typed = ""
            self.pin_label.setText("Falsche PIN")

    def reset(self):
        """Nichts vom letzten Gast bleibt stehen."""
        if self.busy or self.shooting:
            return
        self._forget_choice()
        self.page = 0
        self.stack.setCurrentIndex(START)

    # ---------- Rückmeldungen vom Hauptfenster ----------
    def live_changed(self):
        if not self.can_take():
            if self.shooting and (self.ready.isActive() or self.counter.isActive()):
                self._stop_shot()
                self.reset()
            if self.stack.currentIndex() == FORMAT:
                self.reset()
        if not self.live_possible() and not self.shooting:
            self.live_view.set_image(None)
            if self.stack.currentIndex() == CAPTURE:
                self.reset()

    def live_frame(self, image):
        if self.showing:
            return
        self.live_view.mirror = self.host.settings.guest_live_mirror
        self.live_view.message = "" if image else "Die Kamera ist gleich bereit."
        self.live_view.set_image(image)

    def countdown(self, text: str):
        """Countdown des Bedieners."""
        if self.shooting:
            return
        # look läuft: das Foto steht noch unberührt da und darf ersetzt werden
        if text and self.live_possible() and (self.look.isActive() or self._free()):
            if self.look.isActive():
                self.look.stop()
                self._forget_choice()
            if self.stack.currentIndex() != CAPTURE:
                self.capture_screen.progress(0, 1)
                self.capture_screen.caption.set("Lächeln")
                self.capture_screen.abort.hide()
                self.stack.setCurrentIndex(CAPTURE)
        if self.stack.currentIndex() != CAPTURE:
            return
        self._big_number(text)
        if text:
            self.look.stop()
        else:  # abgebrochen oder ausgelöst
            self.look.start()

    def new_photo(self):
        """Der Bediener hat fotografiert: das Foto zeigen, später zurück zum Startbild."""
        if self.shooting or self.stack.currentIndex() != CAPTURE:
            return
        self.show_result(self.photos()[:1])
        self.look.start()

    def _scale(self, k: float):
        """Schrift und Knöpfe an die Bildschirmgröße anpassen."""
        if abs(k - self.k) < 0.02:
            return
        self.k = k
        self.setStyleSheet(ui.style(k))
        for caption in self.captions:
            caption.k = k
            caption.setFixedHeight(round(34 * k))
        for box, margins in self.margins:
            box.setContentsMargins(*(round(m * k) for m in margins))
        self.column.setSpacing(max(6, round(14 * k)))
        self.capture_screen.k = k
        self.capture_screen.arrange()
        for b in self.findChildren(QPushButton):
            if b.property("symbol"):
                b.setIconSize(QSize(round(28 * k), round(28 * k)))
        self.side.setFixedWidth(max(250, round(360 * k)))

    def resizeEvent(self, event):
        width, height = event.size().width(), event.size().height()
        upright = height > width
        self._scale(max(0.55, min(width / 800, height / 1150) if upright
                        else min(width / 1280, height / 720)))
        direction = QBoxLayout.Direction.TopToBottom if upright else QBoxLayout.Direction.LeftToRight
        self.choices.setDirection(direction)
        self.result_row.setDirection(direction)
        if upright:
            self.side.setFixedWidth(width - 2 * 56)
        else:
            self.side.setFixedWidth(max(250, round(360 * self.k)))
        columns = 2 if upright else 3
        for tile in self.tiles:
            self.grid.removeWidget(tile)
        for i, tile in enumerate(self.tiles):
            self.grid.addWidget(tile, i // columns, i % columns)
        super().resizeEvent(event)

    def apply(self):
        """Einstellungen haben sich geändert."""
        s = self.host.settings
        for badge in self.badges:
            badge.setVisible(s.test_mode)
        for close in self.closers:  # ohne PIN nur am Bediener-Bildschirm
            close.setVisible(bool(s.guest_pin))
        screen = self.start_screen
        screen.title = s.guest_title.strip()
        if s.guest_poster != self.poster_path:
            self.poster_path = s.guest_poster
            own = posters.load(s.guest_poster)
            screen.own_image = own is not None
            screen.image = own or posters.load(str(ui.ASSETS / "p1.jpg"))
        screen.update()
        if not self.busy and self.stack.currentIndex() == EMAIL and (not s.guest_mail or mail.sender_problem(s)):
            self.stack.setCurrentIndex(RESULT)
        if not self.busy and self.order:
            copies = min(next(iter(self.order.values())), self._limit())
            for photo in self.order:
                self.order[photo] = copies
        self.refresh()
        self.live_changed()

    def touched(self):
        self.look.stop()  # wer tippt, bleibt
        self.idle.start()

    def _idle(self):
        if self.busy or self.shooting:
            self.idle.start()
        else:
            self.reset()

    def closeEvent(self, event):
        if self.allow_close:
            event.accept()
        else:
            event.ignore()  # Alt+F4 beendet den Gästebildschirm nicht
