"""Gästebildschirm auf dem zweiten Monitor: Bilder wählen, drucken, per E-Mail senden.

Eigene Auswahl und eigene Anzahl; die Auswahl des Bedieners bleibt unberührt.
Es öffnen sich hier nie Dialoge.
"""
from __future__ import annotations

import logging
import tempfile
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
                               QPushButton, QScrollArea, QScroller, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

from . import core, gallery, mail, printing
from .poster import Poster
from . import poster as posters
from .widgets import Picture, ACCENT, GROUND, INK, button, label, run_bg

PER_PAGE = 6
PRINT_SECONDS = 45  # je Blatt, laut Handbuch gut 40 s
IDLE_MS = 60_000
PHOTOS, EMAIL, STATUS, PIN, LIVE, POSTER = range(6)
LOOK_MS = 12_000  # so lange bleibt nach einer Aufnahme die Auswahl stehen
COUNT_FROM = 3
SHOW_MS = 1_000  # so lange ist das frische Foto zu sehen

STYLE = f"""
QWidget#guest, QWidget#guest QWidget#page {{ background: {GROUND}; }}
QWidget#guest QLabel {{ font-size: 18px; }}
QWidget#guest QLabel#title {{ font-size: 32px; font-weight: 700; }}
QWidget#guest QLabel#warn {{ color: #8a0045; }}
QWidget#guest QPushButton {{ background: white; border: 2px solid #d9dae0; border-radius: 14px;
  min-height: 48px; padding: 0 12px; font-size: 20px; font-weight: 600; }}
QWidget#guest QPushButton:disabled {{ color: #8b8d97; }}
QWidget#guest QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white;
  min-height: 68px; font-size: 22px; }}
QWidget#guest QPushButton#shutter {{ background: {ACCENT}; border: none; color: white; border-radius: 24px;
  min-height: 110px; font-size: 34px; font-weight: 800; }}
QWidget#guest QPushButton#shutter:disabled {{ background: #dcdce2; color: #4b4d57; }}
QWidget#guest QPushButton#primary:disabled {{ background: #dcdce2; border-color: #dcdce2; color: #4b4d57; }}
QWidget#guest QPushButton#key {{ padding: 0 2px; font-size: 18px; min-height: 40px; }}
QWidget#guest QPushButton#tile {{ padding: 0; border: 5px solid white; }}
QWidget#guest QPushButton#tile:checked {{ border-color: {ACCENT}; background: #fbe6f0; }}
QWidget#guest QLineEdit {{ font-size: 28px; min-height: 56px; border: 2px solid {ACCENT}; color: {INK}; }}
QWidget#guest QCheckBox {{ font-size: 18px; spacing: 12px; }}
QWidget#guest QCheckBox::indicator {{ width: 28px; height: 28px; }}
QWidget#guest QFrame#card {{ background: white; border-radius: 14px; }}
"""


SHORT = """
QWidget#guest QLabel {{ font-size: 15px; }}
QWidget#guest QLabel#title {{ font-size: 24px; }}
QWidget#guest QPushButton {{ min-height: 34px; font-size: 17px; }}
QWidget#guest QPushButton#primary {{ min-height: 40px; font-size: 18px; }}
QWidget#guest QPushButton#shutter {{ min-height: 70px; font-size: 26px; }}
QWidget#guest QPushButton#key {{ min-height: 30px; font-size: 16px; }}
QWidget#guest QLineEdit {{ min-height: 36px; font-size: 22px; }}
""".replace("{{", "{").replace("}}", "}")


def minutes(sheets: int) -> str:
    n = max(1, round(sheets * PRINT_SECONDS / 60))
    return f"{n} Minute{'n' if n != 1 else ''}"


def big(text, clicked=None, name="") -> QPushButton:
    b = button(text, clicked, name)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return b


class Tile(QPushButton):
    """Vorschaubild, das die Kachel ausfüllt."""

    def __init__(self):
        super().__init__()
        self.setObjectName("tile")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumSize(150, 110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.pixmap = None
        self.photo = None  # was gerade zu sehen ist
        self.aimed = None  # was beim Antippen zu sehen war

    def set_pixmap(self, pixmap):
        if pixmap is self.pixmap:
            return
        self.pixmap = pixmap
        self.setIcon(QIcon(pixmap) if pixmap else QIcon())
        self._fit()

    def _fit(self):
        self.setIconSize(QSize(max(1, self.width() - 16), max(1, self.height() - 16)))

    def resizeEvent(self, event):
        self._fit()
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
        self.setStyleSheet(STYLE)
        self.setWindowTitle("Fotostation: Gäste")
        self.allow_close = False
        self.busy = False  # Druck oder E-Mail wird vorbereitet
        self.order: dict = {}  # Foto -> Abzüge
        self.page = 0
        self.thumbs: dict = {}
        self.shown: dict = {}  # Foto -> Zuschnitt, so wie ihn die Gäste sehen
        self.cards: dict = {}  # Foto -> (Bild, Zahl) in der Bestellung
        self.compact = False
        self.short = False
        self.loading: set = set()
        self.showing = False  # das frische Foto steht gerade auf dem Bildschirm
        self.pending: list = []  # Ordner der eigenen E-Mails im Postausgang
        self.pin_typed = ""

        box = QVBoxLayout(self)
        box.setContentsMargins(24, 18, 24, 24)
        self.stack = QStackedWidget()
        box.addWidget(self.stack)
        self.shooting = False  # Gast hat ausgelöst: Countdown, Aufnahme, Anzeige
        self.count = 0
        self.taken = False  # schon ein Foto in dieser Runde
        self.poster_path = None
        for build in (self._photo_page, self._mail_page, self._status_page, self._pin_page,
                      self._live_page, self._poster_page):
            self.stack.addWidget(build())
        self.idle = QTimer(self, interval=IDLE_MS, singleShot=True, timeout=self._idle)
        self.later = QTimer(self, interval=15_000, singleShot=True, timeout=self._mail_later)
        self.look = QTimer(self, interval=LOOK_MS, singleShot=True, timeout=self._rest)
        self.counter = QTimer(self, interval=1000, timeout=self._count_tick)
        self.shown_timer = QTimer(self, interval=SHOW_MS, singleShot=True, timeout=self._after_shot)
        self.apply()
        self.stack.setCurrentIndex(POSTER)

    # ---------- Aufbau ----------
    def _plain_page(self):
        page = QWidget()
        page.setObjectName("page")
        return page

    def _photo_page(self):
        page = self._plain_page()
        outer = QVBoxLayout(page)
        head = QHBoxLayout()
        head.addWidget(label("Tippe auf deine Lieblingsbilder", "title"), 1)
        self.badge = label("Testmodus", "warn", wrap=False)
        head.addWidget(self.badge)
        self.live_button = big("Neues Foto", self.show_live)
        head.addWidget(self.live_button)
        self.close_button = big("✕", self.ask_pin)
        self.close_button.setAccessibleName("Gästebildschirm beenden")
        head.addWidget(self.close_button)
        outer.addLayout(head)

        row = self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        outer.addLayout(row, 1)
        left = QVBoxLayout()
        row.addLayout(left, 1)
        self.empty = label("Gleich erscheinen hier eure Bilder.", "title")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.empty, 1)
        self.grid_widget = QWidget()
        self.grid_widget.setObjectName("page")
        grid = self.grid = QGridLayout(self.grid_widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(14)
        self.tiles = [Tile() for _ in range(PER_PAGE)]
        for i, tile in enumerate(self.tiles):
            tile.pressed.connect(lambda tile=tile: setattr(tile, "aimed", tile.photo))
            tile.clicked.connect(lambda _=False, i=i: self.tap(i))
            grid.addWidget(tile, i // 3, i % 3)
        left.addWidget(self.grid_widget, 1)
        nav = QHBoxLayout()
        self.back = big("◀ Neuere", lambda: self.turn(-1))
        self.page_info = label("", "note", wrap=False)
        self.forward = big("Ältere ▶", lambda: self.turn(1))
        nav.addWidget(self.back)
        nav.addWidget(self.page_info, 1, Qt.AlignmentFlag.AlignCenter)
        nav.addWidget(self.forward)
        left.addLayout(nav)

        side = self.side = QWidget()
        side.setObjectName("page")
        side.setMinimumWidth(360)
        side.setMaximumWidth(360)
        row.addWidget(side)
        column = QVBoxLayout(side)
        column.setContentsMargins(10, 0, 0, 0)
        self.side_title = label("", "heading")
        column.addWidget(self.side_title)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        holder = QWidget()
        holder.setObjectName("page")
        self.steppers = QVBoxLayout(holder)
        self.steppers.setContentsMargins(0, 0, 0, 0)
        self.steppers.addStretch()
        scroll.setWidget(holder)
        QScroller.grabGesture(scroll.viewport(), QScroller.ScrollerGestureType.TouchGesture)
        column.addWidget(scroll, 1)
        self.info = label("", "note")
        column.addWidget(self.info)
        self.print_button = big("Drucken", self.print_order, "primary")
        self.mail_button = big("Per E-Mail senden", self.open_mail, "primary")
        self.done_button = big("Auswahl löschen", self.reset)
        for widget in (self.print_button, self.mail_button, self.done_button):
            column.addWidget(widget)
        return page

    def _mail_page(self):
        page = self._plain_page()
        box = QVBoxLayout(page)
        head = QHBoxLayout()
        head.addWidget(label("Wohin sollen die Bilder?", "title"), 1)
        head.addWidget(big("Zurück", lambda: self.stack.setCurrentIndex(PHOTOS)))
        box.addLayout(head)
        self.address = QLineEdit()
        self.address.setReadOnly(True)  # Eingabe nur über die Tasten unten
        self.address.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.address.setPlaceholderText("E-Mail-Adresse")
        self.address.textChanged.connect(lambda _: self._check_mail())
        box.addWidget(self.address)
        agree = QHBoxLayout()
        self.consent = QCheckBox("Einverstanden")
        self.consent.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.consent.toggled.connect(lambda _: self._check_mail())
        agree.addWidget(self.consent)
        agree.addWidget(label("Alle auf den Bildern sind damit einverstanden. Die Adresse wird nur "
                              "für diesen Versand genutzt."), 1)
        box.addLayout(agree)
        for keys in ("1234567890", "qwertzuiopü", "asdfghjklöä",
                     list("yxcvbnm.-_+") + ["⌫"],
                     ["@", "@gmail.com", "@gmx.de", "@web.de", ".de", ".com"]):
            row = QHBoxLayout()
            for key in keys:
                b = big(key, lambda key=key: self.type_key(key), "key")
                b.setMinimumWidth(len(key) * 11 + 6 if len(key) > 1 else 28)
                row.addWidget(b, 1)
            box.addLayout(row, 1)
        bottom = QHBoxLayout()
        self.mail_hint = label("", "warn")
        bottom.addWidget(self.mail_hint, 1)
        self.send_button = big("Senden", self.send_order, "primary")
        self.send_button.setMinimumWidth(200)
        bottom.addWidget(self.send_button)
        box.addLayout(bottom)
        return page

    def _status_page(self):
        page = self._plain_page()
        box = QVBoxLayout(page)
        box.addStretch()
        self.message = label("", "title")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.message)
        box.addStretch()
        row = QHBoxLayout()
        row.addStretch()
        self.also_mail = big("Auch per E-Mail senden", self.open_mail)
        self.finished = big("Fertig", self.reset, "primary")
        self.finished.setMinimumWidth(280)
        row.addWidget(self.also_mail)
        row.addWidget(self.finished)
        row.addStretch()
        box.addLayout(row)
        return page

    def _pin_page(self):
        page = self._plain_page()
        box = QVBoxLayout(page)
        box.addStretch()
        self.pin_label = label("PIN eingeben", "title")
        self.pin_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.pin_label)
        pad = QGridLayout()
        for i, key in enumerate(["1", "2", "3", "4", "5", "6", "7", "8", "9", "Zurück", "0", "⌫"]):
            b = big(key, lambda key=key: self.type_pin(key))
            b.setMinimumSize(100, 70)
            pad.addWidget(b, i // 3, i % 3)
        row = QHBoxLayout()
        row.addStretch()
        row.addLayout(pad)
        row.addStretch()
        box.addLayout(row)
        box.addStretch()
        return page

    # ---------- Fotos ----------
    def photos(self) -> list:
        return list(reversed(self.host.guest_photos))  # das neueste zuerst

    def _key(self, photo):
        c = photo.crop
        return photo, c.format, c.zoom, c.angle, c.cx, c.cy, c.style

    def _load_thumb(self, photo):
        key, crop = self._key(photo), replace(photo.crop)
        if key in self.thumbs or key in self.loading:
            return
        self.loading.add(key)

        def work():
            im = core.cut(gallery.preview(photo.original, 900), crop)
            im.thumbnail((640, 640))
            return printing.to_qimage(im)

        def done(image):
            self.loading.discard(key)
            self.thumbs[key] = QPixmap.fromImage(image)
            self.refresh()


        def failed(message):
            self.loading.discard(key)
            logging.warning("Gastbild nicht geladen: %s", message)

        run_bg(work, done, failed)

    def refresh(self):
        photos = self.photos()
        for photo in [p for p in self.order if p not in photos]:
            del self.order[photo]
        known = set(photos)
        for key in [k for k in self.thumbs if k[0] not in known]:
            del self.thumbs[key]
        self.shown = {p: c for p, c in self.shown.items() if p in known}
        pages = max(1, (len(photos) + PER_PAGE - 1) // PER_PAGE)
        self.page = min(self.page, pages - 1)
        shown = photos[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]
        self.empty.setVisible(not photos)
        self.grid_widget.setVisible(bool(photos))
        for i, tile in enumerate(self.tiles):
            photo = shown[i] if i < len(shown) else None
            tile.photo = photo
            tile.setEnabled(photo is not None)
            style = "" if photo else "background: transparent; border-color: transparent;"
            if tile.styleSheet() != style:
                tile.setStyleSheet(style)
            tile.setChecked(photo in self.order)
            if photo is None:
                tile.set_pixmap(None)
            else:
                tile.setAccessibleName(f"Foto {self.page * PER_PAGE + i + 1}")
                pixmap = self.thumbs.get(self._key(photo))
                tile.set_pixmap(pixmap)
                if pixmap:
                    self.shown[photo] = replace(photo.crop)
                else:
                    self._load_thumb(photo)
        self.back.setVisible(pages > 1)
        self.forward.setVisible(pages > 1)
        self.back.setEnabled(self.page > 0)
        self.forward.setEnabled(self.page < pages - 1)
        self.page_info.setText(f"Seite {self.page + 1} von {pages}" if pages > 1 else "")
        self._build_order()

    def turn(self, step):
        self.page = max(0, self.page + step)
        self.refresh()

    def tap(self, index):
        tile = self.tiles[index]
        photo, tile.aimed = tile.aimed or tile.photo, None
        if self.busy or photo not in self.host.guest_photos:
            self.refresh()
            return
        if photo in self.order:
            del self.order[photo]
        else:
            limit = self.host.settings.guest_max_order
            full = limit and sum(self.order.values()) >= limit
            self.order[photo] = 0 if full else 1  # 0: nur für die E-Mail
        self.refresh()

    # ---------- Anzahl ----------
    def change(self, photo, step):
        s = self.host.settings
        if self.busy or photo not in self.order:
            return
        value = max(0, self.order[photo] + step)
        if step > 0:
            others = sum(self.order.values()) - self.order[photo]
            if s.guest_max_photo:
                value = min(value, s.guest_max_photo)
            if s.guest_max_order:
                value = min(value, max(0, s.guest_max_order - others))
        self.order[photo] = value
        self._build_order()

    def _build_order(self):
        s = self.host.settings
        wanted = list(self.order) if s.guest_print else []
        if wanted != list(self.cards):
            self._build_cards(wanted)
        for photo, (picture, amount) in self.cards.items():
            amount.setText(str(self.order[photo]))
            pixmap = self.thumbs.get(self._key(photo))
            if pixmap:
                picture.setPixmap(pixmap.scaled(72, 52, Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))
        self._order_summary()

    def _build_cards(self, wanted):
        while self.steppers.count() > 1:
            widget = self.steppers.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.cards = {}
        for number, photo in enumerate(wanted):
            card = QFrame()
            card.setObjectName("card")
            row = QHBoxLayout(card)
            picture = label("", wrap=False)
            picture.setFixedWidth(76)
            row.addWidget(picture)
            row.addStretch()
            minus = big("−", lambda photo=photo: self.change(photo, -1))
            plus = big("+", lambda photo=photo: self.change(photo, 1))
            for b in (minus, plus):
                b.setFixedWidth(52)
            amount = label("", "title", wrap=False)
            amount.setFixedWidth(40)
            amount.setAlignment(Qt.AlignmentFlag.AlignCenter)
            for widget in (minus, amount, plus):
                row.addWidget(widget)
            self.steppers.insertWidget(number, card)
            self.cards[photo] = picture, amount

    def _order_summary(self):
        s = self.host.settings
        sheets = sum(self.order.values())
        over = s.guest_max_order and sheets > s.guest_max_order
        self.side_title.setText(("Wie viele Abzüge?" if s.guest_print else "Deine Auswahl")
                                if self.order else "Noch nichts gewählt")
        text = f"{len(self.order)} Bild{'er' if len(self.order) != 1 else ''} gewählt"
        if s.guest_print and self.order:
            text = f"{sheets} Abzug" if sheets == 1 else f"{sheets} Abzüge"
            if s.guest_max_order:
                text += f" von höchstens {s.guest_max_order}"
            if sheets:
                text += f" · dauert etwa {minutes(sheets)}"
            if over:
                text = f"Höchstens {s.guest_max_order} Abzüge pro Bestellung."
        mailing = s.guest_mail and not mail.sender_problem(s)
        if not s.guest_print and not mailing:
            text = "Bitte wende dich an das Team."
        self.info.setText(text)
        self.print_button.setVisible(s.guest_print)
        self.print_button.setText(f"{sheets} Abzüge drucken" if sheets != 1 else "1 Abzug drucken")
        self.print_button.setEnabled(bool(sheets) and not over and not self.busy)
        self.mail_button.setVisible(mailing)
        self.mail_button.setEnabled(bool(self.order) and not self.busy)
        self.done_button.setEnabled(bool(self.order) and not self.busy)

    # ---------- Drucken ----------
    def _status(self, text, mail_offer=False, done=True):
        self.message.setText(text)
        self.also_mail.setVisible(mail_offer)
        self.finished.setVisible(done)
        self.stack.setCurrentIndex(STATUS)

    def print_order(self):
        s = self.host.settings
        jobs = [(p, replace(self.shown.get(p, p.crop)), n) for p, n in self.order.items() if n]
        if self.busy or not s.guest_print or not jobs:
            return
        self.busy = True
        self.later.stop()
        self.pending = []
        total = sum(n for _, _, n in jobs)
        offer = s.guest_mail and not mail.sender_problem(s)
        self._status("Deine Bilder werden vorbereitet …", done=False)

        def finish(problem=""):
            self.busy = False
            self.touched()
            self.host.guest_print_finished(problem)
            self.refresh()
            if problem:
                self._status("Das Drucken hat nicht geklappt.\nBitte wende dich an das Team.")
            else:
                self._status(f"Deine Bilder werden gedruckt.\nDas dauert etwa {minutes(total)}.", offer)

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
                    if self.order.get(photo):
                        self.order[photo] = 0  # beim Wiederholen nicht doppelt drucken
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
                        self.order[photo] = max(0, self.order.get(photo, 0) - handed)
                        self.host.printed(photo, handed, s.test_mode)
                        self.host.watch_printer(handed)
                    finish(str(e) or type(e).__name__)

            run_bg(render, send, finish)

        next_job(0)

    # ---------- E-Mail ----------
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
        self.mail_hint.setText("" if ok and self.consent.isChecked()
                               else "Bitte Adresse eingeben und das Häkchen setzen.")

    def send_order(self):
        s = self.host.settings
        to = mail.parse_recipients(self.address.text())
        photos = [(p, replace(self.shown.get(p, p.crop))) for p in self.order]
        if (self.busy or len(to) != 1 or not photos or not self.consent.isChecked()
                or not s.guest_mail or mail.sender_problem(s)):
            return
        self.busy = True
        outbox = self.host.outbox
        self._status("Deine E-Mail wird vorbereitet …", done=False)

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
            self._status("Deine Bilder werden gesendet …")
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
            text = "Deine Bilder wurden gesendet."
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
                                 "Deine Bilder sind gespeichert und kommen später an.")

    # ---------- Beenden und Zurücksetzen ----------
    def ask_pin(self):
        self.pin_typed = ""
        self.pin_label.setText("PIN eingeben")
        self.stack.setCurrentIndex(PIN)

    def type_pin(self, key):
        self.touched()
        if key == "Zurück":
            self.stack.setCurrentIndex(PHOTOS)
            return
        self.pin_typed = self.pin_typed[:-1] if key == "⌫" else self.pin_typed + key
        pin = self.host.settings.guest_pin
        self.pin_label.setText("●" * len(self.pin_typed) or "PIN eingeben")
        if pin and self.pin_typed == pin:
            self.stack.setCurrentIndex(PHOTOS)
            self.host.close_guest_screen()
        elif len(self.pin_typed) >= max(len(pin), 1):
            self.pin_typed = ""
            self.pin_label.setText("Falsche PIN")

    # ---------- Startbild, Live-Bild, Auslösen ----------
    def _poster_page(self):
        page = self._plain_page()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        self.poster = Poster()
        self.poster.touched.connect(self.start)
        box.addWidget(self.poster)
        self.poster_close = big("✕", self.ask_pin)
        self.poster_close.setAccessibleName("Gästebildschirm beenden")
        corner = QHBoxLayout(self.poster)
        corner.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        corner.addWidget(self.poster_close)
        return page

    def _live_page(self):
        page = self._plain_page()
        box = QVBoxLayout(page)
        head = QHBoxLayout()
        self.live_title = label("Lächeln!", "title")
        head.addWidget(self.live_title, 1)
        self.live_badge = label("Testmodus", "warn", wrap=False)
        head.addWidget(self.live_badge)
        self.live_close = big("✕", self.ask_pin)
        self.live_close.setAccessibleName("Gästebildschirm beenden")
        head.addWidget(self.live_close)
        box.addLayout(head)
        self.live_view = Picture()
        self.live_view.setMinimumSize(240, 160)
        box.addWidget(self.live_view, 1)
        self.shoot_button = big("Foto machen", self.shoot, "primary")
        self.shoot_button.setObjectName("shutter")
        box.addWidget(self.shoot_button)
        self.photos_button = big("Bilder ansehen", self.show_photos)
        box.addWidget(self.photos_button)
        return page

    def live_possible(self) -> bool:
        s = self.host.settings
        return (s.guest_live or s.guest_shoot) and not self.host.camera_mode()

    def wants_live(self) -> bool:
        return self.isVisible() and self.stack.currentIndex() == LIVE

    def _free(self) -> bool:
        """Kein Gast ist gerade mit Auswahl, E-Mail, Druck oder Aufnahme beschäftigt."""
        return (not self.busy and not self.shooting and not self.order
                and self.stack.currentIndex() in (PHOTOS, LIVE, POSTER))

    def start(self):
        """Bildschirm angetippt."""
        self.taken = False
        self.touched()
        if self.live_possible():
            self.show_live()
        else:
            self.show_photos()

    def show_live(self):
        if self.live_possible() and not self.busy and not self.shooting:
            self.look.stop()
            self._live_texts()
            self.stack.setCurrentIndex(LIVE)

    def show_photos(self):
        if self.shooting:
            return
        self.look.stop()
        self.page = 0
        self.stack.setCurrentIndex(PHOTOS)
        self.refresh()

    def _rest(self):
        """Niemand hat getippt: zurück zum Startbild."""
        if self._free():
            self.taken = False
            self.stack.setCurrentIndex(POSTER)

    def _live_texts(self):
        self.shoot_button.setText("Noch ein Foto" if self.taken else "Foto machen")
        self.shoot_button.setVisible(self.host.settings.guest_shoot)
        self.live_title.setText("Lächeln!")

    def shoot(self):
        if self.shooting or self.busy or self.stack.currentIndex() != LIVE:
            return
        if not self.host.guest_can_shoot():
            self.live_title.setText("Die Kamera ist gerade beschäftigt. Bitte gleich nochmal.")
            return
        self.shooting = True
        self._live_texts()
        self.shoot_button.setEnabled(False)
        self.photos_button.setEnabled(False)
        self.count = COUNT_FROM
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
        self.host.guest_capture(self._shot_taken, self._shot_failed)

    def _shot_taken(self, photo):
        try:
            image = printing.to_qimage(gallery.preview(photo.original, 1600))
        except Exception:
            logging.exception("Gastfoto nicht angezeigt")
            self._after_shot()
            return
        self.live_view.mirror = False  # das Foto so, wie es gedruckt wird
        self.live_view.message = ""
        self.live_view.set_image(image)
        self.showing = True
        self.shown_timer.start()

    def _after_shot(self):
        self.showing = False
        self.shooting = False
        self.taken = True
        self.live_view.message = "Die Kamera ist gleich bereit."  # bis das Live-Bild wieder kommt
        self.live_view.set_image(None)
        self._unlock()
        self.touched()
        if self.live_possible():
            self.show_live()
        else:
            self.show_photos()

    def _shot_failed(self):
        self.shooting = False
        self._unlock()
        self._live_texts()
        self.live_title.setText("Das hat nicht geklappt. Bitte noch einmal.")
        self.touched()

    def _unlock(self):
        self.shoot_button.setEnabled(True)
        self.photos_button.setEnabled(True)

    def live_changed(self):
        possible = self.live_possible()
        self.live_button.setVisible(possible)
        if not possible:
            self.look.stop()
            if self.counter.isActive():
                self.counter.stop()
                self._big_number("")
                self._shot_failed()
            if not self.shooting:
                self.live_view.set_image(None)
                if self.stack.currentIndex() == LIVE:
                    self.stack.setCurrentIndex(PHOTOS)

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
        if text and self._free():
            self.show_live()
        self.live_view.big_overlay = True
        self.live_view.overlay = text
        self.live_view.update()

    def new_photo(self):
        """Der Bediener hat fotografiert: die Bilder zeigen, später zurück zum Startbild."""
        if self.shooting:
            return
        self.live_view.overlay = ""
        if self.stack.currentIndex() == LIVE:
            self.show_photos()
            self.look.start()

    def reset(self):
        """Nichts vom letzten Gast bleibt stehen."""
        if self.busy or self.shooting:
            return
        self.order.clear()
        self.pending = []
        self.later.stop()
        self.address.clear()
        self.consent.setChecked(False)
        self.page = 0
        self.look.stop()
        self.taken = False
        self.refresh()
        self.stack.setCurrentIndex(POSTER)

    def resizeEvent(self, event):
        """Hochkant: Bestellung unter die Bilder. Kleine Monitore: alles etwas enger."""
        width, height = event.size().width(), event.size().height()
        compact, short = height > width, height < 640
        if compact != self.compact:
            self.compact = compact
            columns = 2 if compact else 3
            for tile in self.tiles:
                self.grid.removeWidget(tile)
            for i, tile in enumerate(self.tiles):
                self.grid.addWidget(tile, i // columns, i % columns)
            self.body.setDirection(QBoxLayout.Direction.TopToBottom if compact
                                   else QBoxLayout.Direction.LeftToRight)
        side = 360 if width >= 1100 else 320
        self.body.setStretch(0, 3)
        self.body.setStretch(1, 2 if compact else 0)
        self.side.setMinimumWidth(0 if compact else side)
        self.side.setMaximumWidth(16777215 if compact else side)
        for tile in self.tiles:
            tile.setMinimumSize(*((110, 70) if short or compact else (150, 110)))
        if short != self.short:
            self.short = short
            self.setStyleSheet(STYLE + (SHORT if short else ""))
            self.layout().setContentsMargins(*((12, 8, 12, 8) if short else (24, 18, 24, 24)))
        super().resizeEvent(event)

    def apply(self):
        """Einstellungen haben sich geändert."""
        s = self.host.settings
        self.badge.setVisible(s.test_mode)
        self.close_button.setVisible(bool(s.guest_pin))  # ohne PIN nur am Bediener-Bildschirm
        self.live_close.setVisible(bool(s.guest_pin))
        self.live_badge.setVisible(s.test_mode)
        self.poster_close.setVisible(bool(s.guest_pin))
        if s.guest_poster != self.poster_path:
            self.poster_path = s.guest_poster
            self.poster.image = posters.load(s.guest_poster)
            self.poster.update()
        if not self.busy:
            for photo, copies in self.order.items():
                if s.guest_max_photo:
                    self.order[photo] = min(copies, s.guest_max_photo)
            if self.stack.currentIndex() == EMAIL and (not s.guest_mail or mail.sender_problem(s)):
                self.stack.setCurrentIndex(PHOTOS)
        self.refresh()
        self.live_changed()

    def touched(self):
        self.look.stop()  # wer tippt, bleibt auf der Auswahl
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
