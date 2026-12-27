"""Hauptfenster mit den Schritten Aufnehmen, Zuschneiden, Ausgeben, Fertig."""
from __future__ import annotations

import logging
import sys
import time
import traceback
from dataclasses import fields, replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QEventLoop, QLockFile, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPlainTextEdit, QSlider, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from . import camera, core, gallery, mail, notify, printing, spool, supplies, update
from .guest import GuestWindow
from .settings_dialog import SettingsDialog, SupplyDialog
from .version import __version__
from .widgets import (PhotoStrip, STYLE, Choice, CropView, Picture, button, label, message_box, panel,
                      run_bg, slow_pool, use_light_theme)

STEPS = ["Aufnehmen", "Zuschneiden", "Ausgeben", "Fertig"]


def slider(minimum, maximum, value) -> QSlider:
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(minimum, maximum)
    s.setValue(value)
    return s


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = core.load_settings()
        self.camera = camera.create_camera(self.settings)
        self.outbox = mail.Outbox()
        self.photos = gallery.load_recent(self.settings)
        self.current: gallery.Photo | None = None  # Foto beim Zuschneiden und in der Vorschau
        self.proxy = None  # verkleinert für die Vorschau
        self.printed_now: set = set()  # in diesem Auftrag schon gedruckt
        self.order_done = False
        self.show_gallery = False
        self.tether_busy = False
        self.fresh = 0  # neue Fotos von der Kamera, noch nicht angesehen
        self.busy = False
        self.sending = False
        self.send_again = False
        self.supplies = supplies.load(self.settings)
        self.guest_photos: list = []  # nur die aktuell aufgenommenen, für den Gästebildschirm
        self.guest = None
        self.warning = ""
        self.alerts: list = []  # [Text, Versuche] für WhatsApp
        self.alerting = False
        self.job = None  # Druck, dessen Warteschlange beobachtet wird
        self.count = 0
        self.timer_seconds = 3
        self.setWindowTitle(f"Fotostation {__version__}")
        self.release = None  # verfügbares Update
        self.updating = False
        self.resize(1280, 800)

        root = QWidget()
        root.setObjectName("page")
        self.setCentralWidget(root)
        box = QVBoxLayout(root)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._header())
        box.addWidget(self._banner())
        self.stack = QStackedWidget()
        box.addWidget(self.stack, 1)
        for build in (self._capture_page, self._crop_page, self._output_page, self._done_page):
            self.stack.addWidget(build())

        self.countdown = QTimer(self, interval=1000, timeout=self._tick)
        self.live = QTimer(self, interval=100, timeout=self._live_tick)
        self.watch = QTimer(self, interval=1000, timeout=self._watch_tick)
        self.retry = QTimer(self, interval=60_000, timeout=self._minute_tick)
        self.tether = QTimer(self, interval=400, timeout=self._tether_tick)
        self.spool_timer = QTimer(self, interval=15_000, timeout=self._check_queue)
        self.live_busy = False
        self.shown_problem = ""
        self.idle = QTimer(self, interval=10_000, timeout=self._idle_tick)
        for t in (self.live, self.watch, self.retry, self.idle, self.tether):
            t.start()
        QApplication.instance().installEventFilter(self)
        for photo in list(self.photos):
            self._add_item(photo)
        self._apply_settings()
        self.go(0)
        self._recover()
        self.send_outbox()
        self._show_supplies()
        screens = QApplication.instance()
        screens.screenAdded.connect(self._screens_changed)
        screens.screenRemoved.connect(self._screen_removed)
        screens.primaryScreenChanged.connect(self._screens_changed)
        QTimer.singleShot(0, self._place_guest)
        if update.can_update():
            run_bg(update.check, self._update_found, lambda _: None)  # still, ohne Internet egal

    # ---------- Aufbau ----------
    def _header(self):
        head = QFrame()
        head.setObjectName("header")
        row = QHBoxLayout(head)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(4)
        title = label("Fotostation", "heading", wrap=False)
        title.setStyleSheet("font-size: 20px; font-weight: 700; margin-right: 4px")
        row.addWidget(title)
        self.title = title
        self.step_buttons = []
        for i, name in enumerate(STEPS):
            b = button(name, lambda i=i: self.go(i), "step")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.step_buttons.append(b)
            row.addWidget(b)
        row.addStretch()
        self.mode_badge = label("", "warn", wrap=False)
        self.status = label("", "note")
        self.status.setFixedWidth(150)
        self.update_button = button("", self.install_update)
        self.update_button.hide()
        row.addWidget(self.update_button)
        self.mail_badge = button("", self.show_outbox)
        self.mail_badge.hide()
        row.addWidget(self.mail_badge)
        row.addWidget(self.mode_badge)
        row.addSpacing(8)
        row.addWidget(self.status)
        row.addSpacing(8)
        row.addWidget(button("Einstellungen", self.open_settings, "outline"))
        return head

    def _banner(self):
        self.banner = QFrame()
        self.banner.setObjectName("header")
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(16, 0, 16, 8)
        self.banner_text = label("", "warn")
        row.addWidget(self.banner_text, 1)
        row.addWidget(button("Vorrat", self.open_supplies))
        self.banner.hide()
        return self.banner

    def _page(self):
        page = QWidget()
        page.setObjectName("page")
        row = QHBoxLayout(page)
        row.setContentsMargins(16, 14, 16, 16)
        row.setSpacing(14)
        return page, row

    def _capture_page(self):
        page, row = self._page()
        self.view = Picture()
        self.view.grid = True
        self.grid_list = QListWidget()
        self.grid_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid_list.setMovement(QListWidget.Movement.Static)
        self.grid_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)  # Klick wählt an/ab
        self.grid_list.setIconSize(QSize(180, 135))
        self.grid_list.setSpacing(6)
        self.grid_list.itemSelectionChanged.connect(self._selection_changed)
        self.grid_list.currentItemChanged.connect(lambda *_: self._gallery_info())
        self.grid_list.itemClicked.connect(lambda _: self._gallery_info())
        self.grid_list.itemDoubleClicked.connect(self._edit_item)
        self.source_stack = QStackedWidget()
        self.source_stack.addWidget(self.view)
        self.source_stack.addWidget(self.grid_list)
        row.addWidget(self.source_stack, 1)

        self.shoot_button = button("Auslösen (Leertaste)", self.shoot, "primary")
        self.next_button = button("Weiter", lambda: self.go(2), "primary")
        side, box = panel(340, [self.shoot_button, self.next_button])
        row.addWidget(side)
        self.mode = Choice("Fotografieren", [("pc", "Am PC"), ("kamera", "An der Kamera")], "pc", 2)
        self.mode.setToolTip("Am PC: mit Live-Bild. An der Kamera: durch den Sucher, "
                             "die Fotos kommen über das Kabel an.")
        self.mode.changed.connect(self.set_mode)
        box.addWidget(self.mode)
        self.guest_controls = QWidget()
        self.guest_controls.setObjectName("inner")
        guests = QVBoxLayout(self.guest_controls)
        guests.setContentsMargins(0, 0, 0, 0)
        self.guest_info = label("", "note")
        guests.addWidget(self.guest_info)
        guests.addWidget(button("Neue Gäste", self.new_guests, "outline"))
        box.addWidget(self.guest_controls)
        self.guest_controls.hide()
        self.gallery_button = button("", self.toggle_gallery, "outline")
        box.addWidget(self.gallery_button)

        self.pc_controls = QWidget()
        self.pc_controls.setObjectName("inner")
        pc = QVBoxLayout(self.pc_controls)
        pc.setContentsMargins(0, 0, 0, 0)
        pc.setSpacing(10)
        box.addWidget(self.pc_controls)
        timer = Choice("Selbstauslöser", [(0, "Aus"), (3, "3 s"), (5, "5 s"), (10, "10 s")], 3)
        timer.changed.connect(lambda v: setattr(self, "timer_seconds", v))
        pc.addWidget(timer)
        self.iso = Choice("ISO", [(v, v) for v in ("Auto", "400", "800", "1600")])
        self.iso.changed.connect(lambda v: self._set_camera("iso", v))
        pc.addWidget(self.iso)
        self.ev_label = label("Belichtung 0", "heading")
        pc.addWidget(self.ev_label)
        self.ev = slider(-6, 6, 0)  # Drittelstufen
        self.ev.setAccessibleName("Belichtungskorrektur")
        self.ev.valueChanged.connect(lambda v: self.ev_label.setText(f"Belichtung {v / 3:+.1f}".replace(".", ",")))
        self.ev.sliderReleased.connect(self._set_ev)
        pc.addWidget(self.ev)
        grid = Choice("Hilfslinien", [(True, "An"), (False, "Aus")], True, 2)
        grid.changed.connect(lambda v: (setattr(self.view, "grid", v), self.view.update()))
        pc.addWidget(grid)
        mirror = Choice("Vorschau spiegeln", [(True, "An"), (False, "Aus")], False, 2)
        mirror.changed.connect(lambda v: (setattr(self.view, "mirror", v), self.view.update()))
        pc.addWidget(mirror)

        self.gallery_controls = QWidget()
        self.gallery_controls.setObjectName("inner")
        side_box = QVBoxLayout(self.gallery_controls)
        side_box.setContentsMargins(0, 0, 0, 0)
        side_box.setSpacing(10)
        box.addWidget(self.gallery_controls)
        self.camera_hint = label("", "note")
        side_box.addWidget(self.camera_hint)
        self.test_shot = button("Testfoto auslösen", self._capture_test)
        side_box.addWidget(self.test_shot)
        both = QHBoxLayout()
        both.addWidget(button("Alle wählen", lambda: self.grid_list.selectAll()))
        both.addWidget(button("Keine", lambda: self.grid_list.clearSelection()))
        side_box.addLayout(both)
        self.delete_button = button("Gewählte löschen", self.delete_selected)
        side_box.addWidget(self.delete_button)
        side_box.addWidget(label("Abzüge vom angeklickten Foto", "heading"))
        self.item_copies = QSpinBox()
        self.item_copies.setRange(0, 18)
        self.item_copies.valueChanged.connect(self._set_item_copies)
        side_box.addWidget(self.item_copies)
        self.edit_button = button("Foto bearbeiten", lambda: self._edit_item(self.grid_list.currentItem()),
                                  "outline")
        side_box.addWidget(self.edit_button)
        QShortcut(QKeySequence.StandardKey.Delete, self.grid_list, self.delete_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)

        box.addWidget(button("Vorhandene Fotos öffnen", self.open_photo, "outline"))
        box.addWidget(button("Vorrat ansehen", self.open_supplies))
        box.addStretch()
        return page

    def _crop_page(self):
        page, row = self._page()
        left = QVBoxLayout()
        self.strip_count = label("", "note", wrap=False)
        self.strip_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.strip_count)
        self.strip = PhotoStrip()
        self.strip.opened.connect(self.show_in_crop)
        self.strip.toggled.connect(self.toggle_in_crop)
        left.addWidget(self.strip, 1)
        row.addLayout(left)
        self.crop_view = CropView()
        row.addWidget(self.crop_view, 1)
        self.accept_button = button("Übernehmen", self.accept_crop, "primary")
        side, box = panel(340, [self.accept_button])
        row.addWidget(side)
        box.addWidget(label("Zuschneiden", "title"))
        self.fmt = Choice("Format", [(k, v[0]) for k, v in core.FORMATS.items()], "quer", 2)
        self.fmt.changed.connect(lambda v: self._crop_set("format", v))
        box.addWidget(self.fmt)
        self.style = Choice("Bildstil", list(core.STYLES.items()), "orig", 2)
        self.style.changed.connect(lambda v: self._crop_set("style", v))
        box.addWidget(self.style)
        self.zoom_label = label("Zoom 1,0-fach", "heading")
        box.addWidget(self.zoom_label)
        self.zoom = slider(100, 300, 100)
        self.zoom.valueChanged.connect(lambda v: self._crop_set("zoom", v / 100))
        box.addWidget(self.zoom)
        self.angle_label = label("Gerade richten 0°", "heading")
        box.addWidget(self.angle_label)
        self.angle = slider(-20, 20, 0)  # halbe Grad
        self.angle.valueChanged.connect(lambda v: self._crop_set("angle", v / 2))
        box.addWidget(self.angle)
        box.addWidget(button("Zurück zur Auswahl", self.back_to_gallery, "outline"))
        box.addStretch()
        return page

    def _output_page(self):
        page, row = self._page()
        left = QVBoxLayout()
        self.preview = Picture("#dcdce2")
        self.preview.setMinimumSize(260, 200)
        left.addWidget(self.preview, 1)
        nav = QHBoxLayout()
        nav.addWidget(button("◀", lambda: self.step_photo(-1)))
        self.sheet_info = label("", "note")
        nav.addWidget(self.sheet_info, 1)
        nav.addWidget(button("▶", lambda: self.step_photo(1)))
        left.addLayout(nav)
        row.addLayout(left, 1)

        self.hint = label("", "warn")
        self.test_note = label("", "testmode")
        self.go_button = button("Drucken", self.output, "primary")
        self.stick_button = button("Für den Drucker auf USB-Stick speichern", self.save_to_stick)
        self.stick_state = label("", "note")
        side, box = panel(360, [self.test_note, self.hint, self.go_button, self.stick_button,
                                self.stick_state])
        row.addWidget(side)
        self.do_print = QCheckBox("Fotos drucken")
        self.do_print.setChecked(True)
        box.addWidget(self.do_print)
        self.do_mail = QCheckBox("Fotos per E-Mail senden")
        box.addWidget(self.do_mail)
        self.tab = Choice("Optionen", [(0, "Druck"), (1, "E-Mail")], 0, 2)
        box.addWidget(self.tab)
        options = [QWidget(), QWidget()]
        boxes = []
        for widget in options:
            widget.setObjectName("inner")
            inner = QVBoxLayout(widget)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.setSpacing(10)
            boxes.append(inner)
            box.addWidget(widget)
        options[1].hide()
        self.tab.changed.connect(lambda v: [w.setVisible(i == v) for i, w in enumerate(options)])
        self.do_mail.clicked.connect(lambda on: self._open_tab(1) if on else None)

        box = boxes[0]
        box.addWidget(label("Abzüge vom gezeigten Foto", "heading"))
        self.copies = QSpinBox()
        self.copies.setRange(0, 18)
        self.copies.valueChanged.connect(self._set_copies)
        box.addWidget(self.copies)
        self.paper_label = label("", "note")
        box.addWidget(self.paper_label)
        self.layout_choice = Choice("Gestaltung", list(core.LAYOUTS.items()), "voll", 1)
        self.layout_choice.changed.connect(lambda _: self._update_preview())
        box.addWidget(self.layout_choice)
        self.caption = QLineEdit(self.settings.caption)
        self.caption.setPlaceholderText("Schriftzug, z. B. Sommerfest 2026")
        self.caption.setMaxLength(40)
        self.caption.textChanged.connect(lambda _: self._update_preview())
        box.addWidget(self.caption)
        self.marks = QCheckBox("Scheckkarte auf Postkarte mit Schnittmarken")
        self.marks.toggled.connect(lambda _: self._update_preview())
        box.addWidget(self.marks)

        box = boxes[1]
        box.addWidget(label("Empfänger (mehrere mit Komma)", "heading"))
        self.recipients = QLineEdit()
        self.recipients.setPlaceholderText("name@beispiel.de")
        box.addWidget(self.recipients)
        self.consent = QCheckBox("Einverständnis liegt vor")
        self.consent.setToolTip("Die fotografierten Personen sind mit dem Versand einverstanden.")
        box.addWidget(self.consent)
        box.addWidget(label("Die fotografierten Personen sind mit dem Versand einverstanden.", "note"))
        box.addWidget(label("Betreff", "heading"))
        self.subject = QLineEdit()
        box.addWidget(self.subject)
        box.addWidget(label("Text", "heading"))
        self.body = QPlainTextEdit()
        self.body.setFixedHeight(90)
        box.addWidget(self.body)
        self.mail_size = Choice("Bildgröße", [("klein", "Klein"), ("mittel", "Mittel"), ("orig", "Original")], "mittel", 3)
        box.addWidget(self.mail_size)
        self.attach = Choice("Anhang", [("cut", "Zugeschnitten"), ("orig", "Original"), ("both", "Beides")], "cut", 1)
        box.addWidget(self.attach)
        side.layout().itemAt(0).widget().widget().layout().addStretch()
        for signal in (self.do_print.toggled, self.do_mail.toggled, self.consent.toggled,
                       self.recipients.textChanged):
            signal.connect(lambda _=None: self._check_output())
        return page

    def _done_page(self):
        page, row = self._page()
        self.done_view = Picture("#dcdce2")
        row.addWidget(self.done_view, 1)
        side, box = panel(360)
        row.addWidget(side)
        self.done_title = label("Fertig", "title")
        box.addWidget(self.done_title)
        self.done_test_note = label("", "testmode")
        box.addWidget(self.done_test_note)
        self.print_state = label("", "note")
        self.mail_state = label("", "note")
        box.addWidget(self.print_state)
        box.addWidget(self.mail_state)
        self.retry_button = button("Wartende E-Mails jetzt senden", self.retry_now)
        box.addWidget(self.retry_button)
        self.drop_button = button("Wartende E-Mails verwerfen", self.drop_mails)
        box.addWidget(self.drop_button)
        box.addStretch()
        box.addWidget(button("Nochmal drucken oder senden", lambda: self.go(2), "outline"))
        box.addWidget(button("Fertig, nächste Fotos", self.next_photo, "primary"))
        return page

    # ---------- Ablauf ----------
    def selected(self) -> list:
        return [p for p in self.photos if p.selected]

    def camera_mode(self) -> bool:
        """Fotografiert wird an der Kamera (beim Ordner geht es nicht anders)."""
        return self.settings.capture_mode == "kamera" or not self.camera.has_shutter

    def go(self, index):
        if index == 1 and self.current is None:
            index = 0
        if index == 2 and not self.selected():
            index = 0
        if index == 3 and self.stack.currentIndex() != 3:
            index = self.stack.currentIndex()
        if self.stack.currentIndex() == 1 and self.current:
            self.current.save()
            if index != 1 and self.guest:
                self.guest.refresh()
        self.countdown.stop() if hasattr(self, "countdown") else None
        self._guest_countdown("")
        if index == 0 and self.order_done:  # Auswahl und Empfänger gehören zum alten Auftrag
            self._reset_order()
        self.view.overlay = ""
        self.shoot_button.setEnabled(self.camera.has_shutter and not self.busy)
        if (index != 0 and hasattr(self.camera, "stop_live") and not self.busy
                and not self._guest_wants_live()):
            run_bg(self.camera.stop_live)
        if index == 0:
            self._capture_layout()
        if index == 1:
            self._load_crop()
        if index == 2:
            chosen = self.selected()
            if self.current not in chosen:
                self.current = chosen[0]
            self.marks.setVisible(any(p.crop.format == "karte" for p in chosen))
            self._load_output()
        self._show(index)

    def _show(self, index):
        self.stack.setCurrentIndex(index)
        for i, b in enumerate(self.step_buttons):
            b.setChecked(i == index)
            b.setEnabled(i == index or i == 0 or (i == 1 and self.current is not None)
                         or (i == 2 and bool(self.selected())))

    def set_mode(self, value):
        self._remember(capture_mode=value)
        self._stop_countdown()
        self.show_gallery = False
        if value == "kamera" and hasattr(self.camera, "stop_live"):
            run_bg(self.camera.stop_live)
        self._capture_layout()

    def _stop_countdown(self):
        self.countdown.stop()
        self.view.overlay = ""
        self.shoot_button.setEnabled(self.camera.has_shutter and not self.busy)
        self._guest_countdown("")

    def toggle_gallery(self):
        self._stop_countdown()
        self.show_gallery = not self.show_gallery
        self._capture_layout()

    def back_to_gallery(self):
        self.show_gallery = True
        self.go(0)

    def _capture_layout(self):
        by_camera = self.camera_mode()
        listing = by_camera or self.show_gallery
        self.mode.set_value("kamera" if by_camera else "pc")
        self.mode.group.button(0).setEnabled(self.camera.has_shutter)
        self.source_stack.setCurrentIndex(1 if listing else 0)
        self.pc_controls.setVisible(not listing)
        self.gallery_controls.setVisible(listing)
        self.gallery_button.setVisible(not by_camera)
        self.shoot_button.setVisible(not listing)
        self.next_button.setVisible(listing)
        self.test_shot.setVisible(by_camera and isinstance(self.camera, camera.TestCamera))
        if listing:
            self.fresh = 0
        self._gallery_info()
        if self.guest:
            self.guest.live_changed()

    def _gallery_info(self):
        count = len(self.photos)
        if self.show_gallery and not self.camera_mode():
            self.gallery_button.setText("Zurück zum Live-Bild")
        else:
            self.gallery_button.setText(f"Fotoauswahl ({count})" + (f", {self.fresh} neu" if self.fresh else ""))
        chosen = self.selected()
        sheets = sum(p.copies for p in chosen)
        self.next_button.setText(f"Weiter ({len(chosen)} Foto{'s' if len(chosen) != 1 else ''})"
                                 if chosen else "Fotos antippen")
        self.next_button.setEnabled(bool(chosen))
        self.delete_button.setEnabled(bool(chosen))
        item = self.grid_list.currentItem()
        self.item_copies.setEnabled(item is not None)
        self.edit_button.setEnabled(item is not None)
        if item:
            self.item_copies.blockSignals(True)
            self.item_copies.setValue(item.data(Qt.ItemDataRole.UserRole).copies)
            self.item_copies.blockSignals(False)
        if self.camera_mode():
            problem = getattr(self.camera, "problem", "")
            if problem:
                text = problem
            elif not self.camera.has_shutter:
                text = "An der Kamera auslösen. Neue Bilder im überwachten Ordner erscheinen hier."
            else:
                text = "An der Kamera auslösen, die Fotos erscheinen hier. Kabel angeschlossen lassen."
        else:
            text = ""
        if chosen:
            text = f"{text}\n{len(chosen)} gewählt, {sheets} Abzüge.".strip()
        self.camera_hint.setText(text)

    # ---------- Fotoauswahl ----------
    def _caption_for(self, photo):
        mark = f"✓ {photo.copies}×" if photo.selected else ""
        done = " · gedruckt" if photo.printed else ""
        return f"{mark}{done}".strip(" ·") or " "

    def _add_item(self, photo):
        try:
            small = gallery.preview(photo.original, 360)
        except Exception:
            self.photos.remove(photo)
            return None
        item = QListWidgetItem(QIcon(QPixmap.fromImage(printing.to_qimage(small))), self._caption_for(photo))
        item.setData(Qt.ItemDataRole.UserRole, photo)
        item.setSizeHint(QSize(196, 172))
        self.grid_list.insertItem(0, item)  # das neueste zuerst
        return item

    def _items(self):
        return [self.grid_list.item(i) for i in range(self.grid_list.count())]

    def _refresh_items(self):
        for item in self._items():
            item.setText(self._caption_for(item.data(Qt.ItemDataRole.UserRole)))

    def _selection_changed(self):
        changed = False
        for item in self._items():
            photo = item.data(Qt.ItemDataRole.UserRole)
            changed |= photo.selected != item.isSelected()
            photo.selected = item.isSelected()
        if changed:  # anderer Auftrag: Einverständnis neu bestätigen
            self.consent.setChecked(False)
            self.do_print.setChecked(True)
        self._refresh_items()
        self._gallery_info()

    def _select_only(self, photo):
        self.grid_list.blockSignals(True)
        for item in self._items():
            item.setSelected(item.data(Qt.ItemDataRole.UserRole) is photo)
        self.grid_list.blockSignals(False)
        self._selection_changed()

    def _set_item_copies(self, value):
        item = self.grid_list.currentItem()
        if item:
            photo = item.data(Qt.ItemDataRole.UserRole)
            photo.copies = value
            photo.save()
            self.printed_now.discard(photo)
            self._refresh_items()
            self._gallery_info()

    def delete_selected(self):
        chosen = self.selected()
        if not chosen or self.busy:
            return
        if self.guest and (self.guest.busy or self.guest.shooting):
            self.show_error("Gerade wird für Gäste gedruckt oder gesendet. Bitte kurz warten.")
            return
        what = "dieses Foto" if len(chosen) == 1 else f"diese {len(chosen)} Fotos"
        if message_box(self, "Fotos löschen", f"Wirklich {what} löschen?\n\nSie werden in den Ordner "
                       "„Papierkorb“ im Speicherordner verschoben.", ("Löschen", "Abbrechen"),
                       QMessageBox.Icon.Question) != 0:
            return
        if self.guest and (self.guest.busy or self.guest.shooting):  # während der Frage kann ein Gast begonnen haben
            self.show_error("Gerade wird für Gäste gedruckt oder gesendet. Bitte kurz warten.")
            return
        failed = 0
        self.grid_list.blockSignals(True)
        for item in self._items():
            photo = item.data(Qt.ItemDataRole.UserRole)
            if photo not in chosen:
                continue
            try:
                gallery.delete(self.settings, photo)
            except OSError:  # z. B. von der Cloud-Synchronisation gesperrt
                logging.exception("Foto nicht gelöscht")
                failed += 1
                continue
            self.grid_list.takeItem(self.grid_list.row(item))
            self.photos.remove(photo)
            if photo in self.guest_photos:
                self.guest_photos.remove(photo)
            self.printed_now.discard(photo)
            if self.current is photo:
                self.current = self.proxy = None
        self.grid_list.blockSignals(False)
        self.consent.setChecked(False)
        self._guests_changed()
        self._gallery_info()
        if failed:
            self.show_error(f"{failed} Foto(s) konnten nicht gelöscht werden. Ist eine Datei noch geöffnet?")

    def _edit_item(self, item):
        if item is None:
            return
        item.setSelected(True)  # was bearbeitet wird, gehört zur Auswahl
        self.current = item.data(Qt.ItemDataRole.UserRole)
        self.go(1)

    def step_photo(self, step):
        chosen = self.selected()
        if not chosen:
            return
        if self.stack.currentIndex() == 1:
            self.current.save()
        index = chosen.index(self.current) if self.current in chosen else 0
        self.current = chosen[(index + step) % len(chosen)]
        if self.stack.currentIndex() == 1:
            self._load_crop()
        else:
            self._load_output()

    def accept_crop(self):
        self.go(2)

    def _apply_settings(self):
        s = self.settings
        self.mode_badge.setText("Testmodus" if s.test_mode else "")
        self.subject.setText(s.subject)
        self.body.setPlainText(s.mail_text)
        controls = self.camera.has_controls
        self.iso.setEnabled(controls)
        self.ev.setEnabled(controls)
        self.shoot_button.setEnabled(self.camera.has_shutter)
        self.view.set_image(None)
        self.view.message = ""
        self.shown_problem = ""
        self._capture_layout()
        self._update_status()
        if self.guest:
            self.guest.apply()

    def _update_status(self):
        cam, settings = self.camera, self.settings

        def show(text):
            info = printing.find_printer(settings.printer)
            printer = "Drucker gefunden" if info else "Kein Drucker"
            self.status.setText(f"{text}\n{printer}")

        run_bg(cam.status, show, show)

    def open_settings(self):
        dialog = SettingsDialog(self.settings, self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)  # Gäste können weitermachen
        dialog.supplies_requested.connect(lambda: self.open_supplies(dialog))
        dialog.test_printed.connect(self.test_page_printed)
        before = dialog.result_settings()
        accepted = dialog.exec()
        if dialog.wants_update:
            QTimer.singleShot(0, self.check_update)
        if not accepted:
            return
        old = self.settings
        # nur Geändertes übernehmen: z. B. Beenden per PIN bei offenem Dialog bleibt erhalten
        after = dialog.result_settings()
        self.settings = replace(self.settings, **{
            f.name: getattr(after, f.name) for f in fields(after)
            if getattr(after, f.name) != getattr(before, f.name)})
        core.save_settings(self.settings)
        password = dialog.password.text()
        if password:
            user = self.settings.smtp_user or self.settings.sender_email
            if not mail.save_password(user, password):
                message_box(self, "Passwort", "Das Passwort konnte nicht dauerhaft gespeichert "
                            "werden und gilt nur bis zum Beenden.")
        key = dialog.whatsapp_key.text().strip()
        if key and not notify.save_key(key):
            message_box(self, "WhatsApp", "Der Schlüssel konnte nicht dauerhaft gespeichert "
                        "werden und gilt nur bis zum Beenden.")

        def source(s):  # nur was die Bildquelle wirklich betrifft
            extra = {"ordner": (s.watch_folder, s.archive_folder), "digicam": s.digicam_url}
            return s.camera, extra.get(s.camera)

        if source(old) != source(self.settings):
            previous = self.camera
            self.camera = camera.create_camera(self.settings)
            run_bg(lambda: self._release_camera(previous))
        if old.archive_folder != self.settings.archive_folder:
            self.grid_list.clear()
            self.photos = gallery.load_recent(self.settings)
            self.current = None
            self.guest_photos = []
            for photo in list(self.photos):
                self._add_item(photo)
        self._apply_settings()
        self.go(self.stack.currentIndex() if self.stack.currentIndex() != 3 else 0)
        self._show_supplies()
        self._check_supplies()
        self._place_guest()

    # ---------- Kamera ----------
    def _release_camera(self, cam):
        if hasattr(cam, "close"):
            cam.close()
        elif hasattr(cam, "stop_live"):
            cam.stop_live()

    def _guest_wants_live(self) -> bool:
        return bool(self.guest and self.guest.wants_live())

    def _live_tick(self):
        operator = self.stack.currentIndex() == 0 and not self.show_gallery
        if (self.live_busy or self.busy or self.camera_mode()
                or not (operator or self._guest_wants_live())):
            return
        self.live_busy = True
        cam = self.camera

        def show(data):
            self.live_busy = False
            if cam is not self.camera:
                return
            if data:
                image = QImage.fromData(data)
                if not image.isNull():
                    self.view.message = ""
                    self.view.set_image(image)
                    if self.guest:
                        self.guest.live_frame(image)
            problem = getattr(cam, "problem", None)
            if problem is not None and problem != self.shown_problem:
                self.shown_problem = problem
                if problem:
                    self.view.set_image(None)
                    if self.guest:
                        self.guest.live_frame(None)
                self.view.message = problem
                self.view.update()
                self._update_status()

        run_bg(cam.live_frame, show, lambda _: setattr(self, "live_busy", False))

    def _idle_tick(self):
        if (hasattr(self.camera, "idle") and not self.busy and not self.camera_mode()
                and not self._guest_wants_live()
                and (self.stack.currentIndex() != 0 or self.show_gallery)):
            run_bg(self.camera.idle, None, lambda _: None)

    def _tether_tick(self):
        """Sucher-Modus: Bilder der Kamera abholen, egal welche Seite offen ist."""
        if (self.tether_busy or self.busy or not self.camera_mode()
                or not hasattr(self.camera, "tether")):
            return
        self.tether_busy = True
        cam = self.camera

        def done(_):
            self.tether_busy = False
            problem = getattr(cam, "problem", "")
            if cam is self.camera and problem != self.shown_problem:
                self.shown_problem = problem
                self._gallery_info()
                self._update_status()

        run_bg(cam.tether, done, done)

    def _watch_tick(self):
        if not hasattr(self.camera, "poll") or self.busy:
            return
        for _ in range(5):
            path = self.camera.poll()
            if not path:
                break
            if self.add_photo(path) and not self.camera_mode() and not self.show_gallery:
                self.fresh += 1
            self._gallery_info()
            self._show(self.stack.currentIndex())

    def add_photo(self, path: Path, guest=True, quiet=False):
        """Foto archivieren und in die Auswahl stellen (ohne die Seite zu wechseln)."""
        try:
            return self._store(path, guest)
        except Exception as e:
            # quiet: Gäste warten nicht darauf, dass jemand ein Fenster wegklickt
            (self.show_warning if quiet else self.show_error)(f"Das Foto konnte nicht übernommen werden: {e}")
            return None

    def _store(self, path: Path, guest=True):
        photo = gallery.add(self.settings, path)
        self.photos.append(photo)
        added = self._add_item(photo)
        if added is not None and self.stack.currentIndex() == 1:
            self._fill_strip()  # Fotos, die beim Zuschneiden ankommen
        if added is not None and guest:
            self.guest_photos.append(photo)
            self._guests_changed()
            if self.guest:
                self.guest.new_photo()
        return photo

    def _recover(self):
        """Nach einem Absturz liegen gebliebene Kamerabilder übernehmen."""
        folder = core.data_dir() / "eingang"
        files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in camera.PICTURES) if folder.is_dir() else []
        for path in files:
            if path.name.startswith("test"):
                continue  # Bilder der Testkamera
            try:
                gallery.preview(path, 200)
            except Exception:  # unlesbar: beiseitelegen statt bei jedem Start zu melden
                path.replace(path.with_suffix(".defekt"))
                continue
            try:
                self._store(path, guest=False)
            except Exception as e:  # z. B. Speicherordner fehlt: beim nächsten Start erneut
                message = f"Ein Foto der Kamera wartet noch und konnte nicht gespeichert werden: {e}"
                QTimer.singleShot(0, lambda m=message: self.show_error(m))
                break

    def _set_camera(self, what, value):
        if self.camera.has_controls:
            cam = self.camera
            run_bg(lambda: cam.set_value(what, value), None, self.show_error)

    def _set_ev(self):
        if not self.camera.has_controls:
            return
        cam, wanted = self.camera, self.ev.value() / 3

        def work():
            options = [(o, camera.parse_ev(o)) for o in cam.options("exposurecompensation")]
            options = [(o, v) for o, v in options if v is not None]
            if not options:
                raise camera.CameraError("Die Kamera meldet keine Belichtungswerte.")
            cam.set_value("exposurecompensation", min(options, key=lambda x: abs(x[1] - wanted))[0])

        run_bg(work, None, self.show_error)

    def shoot(self):
        if self.busy or not self.camera.has_shutter or self.countdown.isActive():
            return
        if self.guest and self.guest.shooting:
            return
        if not self.timer_seconds:
            self._capture()
            return
        self.count = self.timer_seconds
        self._guest_countdown(str(self.count))
        self.view.overlay = str(self.count)
        self.view.update()
        self.shoot_button.setEnabled(False)
        self.countdown.start()

    def _tick(self):
        self.count -= 1
        self.view.overlay = str(self.count) if self.count > 0 else ""
        self._guest_countdown(self.view.overlay)
        self.view.update()
        if self.count <= 0:
            self.countdown.stop()
            self._capture()

    def _capture(self):
        self.busy = True
        self.shoot_button.setEnabled(False)

        def done(path):
            self.busy = False
            self.shoot_button.setEnabled(True)
            self.take(path)

        def failed(message):
            self.busy = False
            self.shoot_button.setEnabled(True)
            self.show_error(message)

        run_bg(self.camera.capture, done, failed)

    def guest_can_shoot(self) -> bool:
        return (self.settings.guest_shoot and self.camera.has_shutter and not self.camera_mode()
                and not self.busy and not self.countdown.isActive())

    def guest_capture(self, done, failed):
        """Gast hat ausgelöst: Foto in die Auswahl, die Seite des Bedieners bleibt."""
        self.busy = True
        self.shoot_button.setEnabled(False)

        def finish():
            self.busy = False
            self.shoot_button.setEnabled(self.camera.has_shutter)

        def ok(path):
            finish()
            photo = self.add_photo(path, quiet=True)
            self._gallery_info()
            if photo is None:
                failed()
            else:
                done(photo)

        def error(message):
            finish()
            self.show_warning(f"Gast-Aufnahme: {message}")  # kein Fenster, das jemand wegklicken muss
            failed()

        run_bg(self.camera.capture, ok, error)

    def _guest_countdown(self, text: str):
        if self.guest:
            self.guest.countdown(text)

    def _capture_test(self):
        self.add_photo(self.camera.capture())
        self._gallery_info()

    def open_photo(self):
        if self.busy:
            return
        self.countdown.stop()
        dialog = QFileDialog(self, "Fotos öffnen", str(self.settings.archive_path()),
                             "Bilder (*.jpg *.jpeg *.png)")
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)  # Gäste können weitermachen
        paths = dialog.selectedFiles() if dialog.exec() else []
        if len(paths) == 1:
            self.take(Path(paths[0]), guest=False)
            return
        added = [p for p in (self.add_photo(Path(x), guest=False) for x in paths) if p]
        for item in self._items():
            if item.data(Qt.ItemDataRole.UserRole) in added:
                item.setSelected(True)
        if added:
            self.show_gallery = True
        self.view.overlay = ""
        self.shoot_button.setEnabled(self.camera.has_shutter)
        self._capture_layout()

    def take(self, path: Path, guest=True):
        """Ein neues Foto: nur dieses auswählen und zum Zuschnitt wechseln."""
        photo = self.add_photo(path, guest)
        if photo is None:
            return
        self._new_order()
        self._select_only(photo)
        self.current = photo
        self.go(1)

    def _new_order(self):
        self.recipients.clear()
        self.subject.setText(self.settings.subject)
        self.body.setPlainText(self.settings.mail_text)
        self.consent.setChecked(False)
        self.do_print.setChecked(True)
        self.do_mail.setChecked(False)
        self.printed_now.clear()

    def _load_crop(self):
        photo = self.current
        try:
            self.proxy = gallery.preview(photo.original, 1600)
        except Exception as e:
            self.show_error(f"Das Foto konnte nicht geladen werden: {e}")
            return
        c = self.crop_view.crop = photo.crop
        self.fmt.set_value(c.format)
        self.style.set_value(c.style)
        for s, value in ((self.zoom, round(c.zoom * 100)), (self.angle, round(c.angle * 2))):
            s.blockSignals(True)
            s.setValue(value)
            s.blockSignals(False)
        self.zoom_label.setText(f"Zoom {c.zoom:.1f}-fach".replace(".", ","))
        self.angle_label.setText(f"Gerade richten {c.angle:g}°".replace(".", ","))
        self._fill_strip()
        self._render_crop()

    def _fill_strip(self):
        """Leiste neben dem Zuschnitt: alle Fotos in der Reihenfolge der Auswahl."""
        entries = []
        for item in self._items():
            photo = item.data(Qt.ItemDataRole.UserRole)
            entries.append((photo, item.icon(), photo.selected, photo is self.current))
        self.strip.show_photos(entries)
        chosen = len(self.selected())
        self.strip_count.setText(f"{chosen} von {len(entries)} gewählt")
        self.accept_button.setEnabled(bool(chosen))
        self.step_buttons[2].setEnabled(bool(chosen))

    def show_in_crop(self, photo):
        if photo is self.current or photo not in self.photos:
            return
        self.current.save()
        self.current = photo
        self._load_crop()

    def toggle_in_crop(self, photo):
        for item in self._items():
            if item.data(Qt.ItemDataRole.UserRole) is photo:
                item.setSelected(not item.isSelected())
        self._fill_strip()

    def _crop_set(self, name, value):
        setattr(self.crop_view.crop, name, value)
        self.printed_now.discard(self.current)  # geänderter Zuschnitt: neu drucken
        if name == "zoom":
            self.zoom_label.setText(f"Zoom {value:.1f}-fach".replace(".", ","))
        if name == "angle":
            self.angle_label.setText(f"Gerade richten {value:g}°".replace(".", ","))
        if name in ("style", "angle"):
            self._render_crop()
        else:
            self.crop_view.update()

    def _render_crop(self):
        if self.proxy is None:
            return
        c = self.crop_view.crop
        shown = core.apply_style(core.straighten(self.proxy, c.angle), c.style)
        self.crop_view.set_image(printing.to_qimage(shown))

    # ---------- Ausgabe ----------
    def _open_tab(self, index):
        self.tab.set_value(index)
        self.tab.changed.emit(index)

    def _sheet(self, photo, result):
        """Druckblatt, Papierformat und ob randlos gedruckt wird."""
        return core.make_sheet(result, photo.crop.format, self.layout_choice.value(),
                               self.caption.text(), self.marks.isChecked())

    def _load_output(self):
        try:
            self.proxy = gallery.preview(self.current.original, 1600)
        except Exception as e:
            self.show_error(f"Das Foto konnte nicht geladen werden: {e}")
            return
        self.copies.blockSignals(True)
        self.copies.setValue(self.current.copies)
        self.copies.blockSignals(False)
        self.stick_state.setText("")
        self._update_preview()
        self._check_output()

    def _set_copies(self, value):
        if self.current:
            self.current.copies = value
            self.current.save()
            self.printed_now.discard(self.current)
            self._refresh_items()
            self._update_preview()
            self._check_output()

    def _update_preview(self):
        self.caption.setVisible(self.layout_choice.value() == "text")
        if self.current is None or self.proxy is None or not self.selected():
            return
        sheet, fmt, _ = self._sheet(self.current, core.cut(self.proxy, self.current.crop))
        small = sheet.copy()
        small.thumbnail((1000, 1000))
        self.preview.set_image(printing.to_qimage(small))
        chosen = self.selected()
        _, w, h = core.FORMATS[fmt]
        place = chosen.index(self.current) + 1 if self.current in chosen else 1
        again = ", schon einmal gedruckt" if self.current.printed else ""
        self.sheet_info.setText(f"Foto {place} von {len(chosen)} · {w} × {h} mm{again}")
        total = sum(p.copies for p in chosen)
        left = self.supplies.total
        warn = " Bitte Papier nachlegen." if total > min(left, self.supplies.tray) else ""
        self.paper_label.setText(f"Zusammen {total} Blätter, noch etwa {left} im Vorrat.{warn}")

    def _check_output(self):
        printing_on, mailing = self.do_print.isChecked(), self.do_mail.isChecked()
        hint = ""
        if not printing_on and not mailing:
            hint = "Bitte Drucken oder E-Mail auswählen."
        elif printing_on and not any(p.copies for p in self.selected()):
            hint = "Bei allen Fotos stehen 0 Abzüge."
        elif mailing and mail.sender_problem(self.settings):
            hint = mail.sender_problem(self.settings)
        elif mailing and not mail.parse_recipients(self.recipients.text()):
            hint = "Bitte die Empfänger-Adresse prüfen."
        elif mailing and not self.consent.isChecked():
            hint = "Es fehlt noch das Einverständnis."
        self.hint.setText(hint)
        self._show_test_note(printing_on, mailing)
        self.go_button.setEnabled(not hint)
        self.stick_button.setEnabled(any(p.copies for p in self.selected()))
        self.go_button.setText("Drucken und senden" if printing_on and mailing
                               else "Senden" if mailing else "Drucken")

    def _show_test_note(self, printing_on, mailing):
        what = ("Kein Druck, keine E-Mail" if printing_on and mailing
                else "Keine E-Mail" if mailing else "Kein Druck")
        self.test_note.setText(f"Testmodus: {what}. In den Einstellungen abschalten.")
        self.test_note.setVisible(self.settings.test_mode)

    def save_to_stick(self):
        """Ohne Windows-Drucker: Druckblätter auf einen Stick, gedruckt wird am SELPHY."""
        chosen = [p for p in self.selected() if p.copies]
        if not chosen:
            return
        drives = core.removable_drives()
        folder = QFileDialog.getExistingDirectory(self, "USB-Stick wählen", drives[0] if drives else "")
        if not folder:
            return
        self.stick_state.setText("Wird gespeichert …")
        self.stick_button.setEnabled(False)
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:  # immer nur ein großes Bild im Speicher
            count = core.save_for_printer(Path(folder), (
                self._sheet(p, core.cut(core.load_image(p.original), p.crop))[0] for p in chosen))
        except Exception as e:
            self.stick_state.setText("")
            self.show_error(f"Speichern auf dem Stick fehlgeschlagen: {e}")
        else:
            files = "1 Bild" if count == 1 else f"{count} Bilder"
            self.stick_state.setText(f"{files} gespeichert. Stick jetzt sicher entfernen.")
        self.stick_button.setEnabled(True)

    def output(self):
        self.go_button.setEnabled(False)
        chosen = self.selected()
        printing_on, mailing = self.do_print.isChecked(), self.do_mail.isChecked()
        which, size = self.attach.value(), self.mail_size.value()
        stamp = f"{datetime.now():%H%M%S}"
        self.print_state.setText("")
        self.mail_state.setText("")
        problem = ""
        print_note, sheets, attachments, shown = "", 0, [], None
        for photo in chosen:  # immer nur ein großes Bild im Speicher
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            try:
                full = core.load_image(photo.original)
                result = core.cut(full, photo.crop)
                result.save(photo.original.parent / f"bearbeitet_{stamp}.jpg", quality=95)
                sheet, fmt, borderless = self._sheet(photo, result)
                if mailing:
                    for kind, image, wanted in (("zugeschnitten", result, which in ("cut", "both")),
                                                ("original", full, which in ("orig", "both"))):
                        if wanted:
                            path = photo.original.parent / f"mail_{kind}_{stamp}.jpg"
                            core.mail_image(image, size).save(path, quality=90)
                            attachments.append(path)
            except Exception as e:
                self.show_error(f"Speichern fehlgeschlagen: {e}")
                self._check_output()
                return
            if shown is None:
                shown = sheet.copy()
                shown.thumbnail((1400, 1400))
            if printing_on and photo.copies and photo not in self.printed_now and not problem:
                try:
                    print_note = printing.print_sheet(self.settings, sheet, fmt, photo.copies, borderless)
                except Exception as e:
                    handed = getattr(e, "handed", 0)
                    if handed:
                        self.printed(photo, handed, self.settings.test_mode)
                        self.watch_printer(handed)
                    problem = f"Nicht alles gedruckt: {e}"
                    self.alert("Fotostation: Druckfehler. Bitte am Drucker und PC nachsehen.")
                else:
                    self.printed_now.add(photo)  # beim Wiederholen überspringen
                    sheets += photo.copies
                    self.printed(photo, photo.copies, self.settings.test_mode)
                    if not self.settings.test_mode:
                        self.watch_printer(photo.copies)
                        if printing.NOT_BORDERLESS in print_note:
                            self.show_warning(printing.NOT_BORDERLESS)
        if printing_on:
            if problem:
                self.print_state.setText(f"{sheets} Blätter übergeben. {problem}")
            else:
                self.print_state.setText(f"{sheets} Blätter. {print_note}")
                self.do_print.setChecked(False)  # nicht versehentlich doppelt
                self.printed_now.clear()
        if self.caption.text() != self.settings.caption:
            self._remember(caption=self.caption.text())
        if mailing:
            try:
                self._queue_mail(attachments)
                self.do_mail.setChecked(False)
                self.mail_state.setText("E-Mail wird gesendet …")
                self.send_outbox()
            except Exception as e:
                problem = True
                self.mail_state.setText(f"E-Mail nicht vorbereitet: {e}")
        self._check_supplies()
        self._refresh_items()
        self.done_title.setText("Bitte prüfen" if problem else "Fertig (Testmodus)"
                                if self.settings.test_mode else "Fertig")
        sent = ("Nichts gedruckt und keine E-Mail verschickt." if printing_on and mailing
                else "Keine E-Mail verschickt." if mailing else "Nichts gedruckt.")
        self.done_test_note.setText(f"Testmodus ist an: {sent} Abschalten unter Einstellungen > "
                                    "Kamera und Drucker, dann noch einmal ausgeben.")
        self.done_test_note.setVisible(self.settings.test_mode)
        self.order_done = not problem
        if shown is not None:
            self.done_view.set_image(printing.to_qimage(shown))
        self._show(3)

    def _remember(self, **changes):
        """Nebenbei speichern; ein Fehler darf Druck und Versand nicht stören."""
        self.settings = replace(self.settings, **changes)
        try:
            core.save_settings(self.settings)
        except OSError:
            with open(core.data_dir() / "fehler.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc())

    def _queue_mail(self, attachments: list[Path]):
        batches = gallery.mail_batches(attachments)
        for to in mail.parse_recipients(self.recipients.text()):  # je Empfänger eigene Mails
            for number, images in enumerate(batches, 1):
                part = f" (Teil {number} von {len(batches)})" if len(batches) > 1 else ""
                self.outbox.add(to, self.subject.text() + part, self.body.toPlainText(), images,
                                self.settings.test_mode)

    def send_outbox(self):
        if self.sending:
            self.send_again = True  # danach noch einmal
            self._outbox_buttons()
            return
        if not self.outbox.items() or mail.sender_problem(self.settings):
            if self.guest:
                self.guest.mail_result()
            self._outbox_buttons()
            return
        self.sending = True
        settings = self.settings

        def done(result):
            sent, waiting, error = result
            self.sending = False
            text = []
            if sent:
                text.append(f"{sent} E-Mail(s) " + ("als Testdatei gespeichert." if settings.test_mode else "gesendet."))
            if waiting:
                text.append(f"{waiting} warten im Postausgang. {error}")
            if text:
                self.mail_state.setText(" ".join(text))
            self._outbox_buttons()
            if self.guest:
                self.guest.mail_result()
            if self.send_again:
                self.send_again = False
                self.send_outbox()

        def failed(message):
            self.sending = False
            self.mail_state.setText(message)

        run_bg(lambda: self.outbox.process(settings), done, failed, slow_pool())

    def _outbox_buttons(self):
        count = len(self.outbox.items())
        waiting = count > 0
        self.mail_badge.setText("1 E-Mail wartet" if count == 1 else f"{count} E-Mails warten")
        self.mail_badge.setVisible(waiting)
        self.retry_button.setVisible(waiting)
        self.drop_button.setVisible(waiting)

    def show_outbox(self):
        items = self.outbox.items()
        if not items:
            return
        lines = [f"{d['to']}: {d['error'] or 'wartet auf den Versand'}"
                 + (" (Test-Mail, nur im Testmodus)" if d.get("test") else "") for _, d in items[:8]]
        choice = message_box(self, "Wartende E-Mails", "\n\n".join(lines),
                             ("Jetzt senden", "Verwerfen", "Schließen"))
        if choice == 0:
            self.retry_now()
        elif choice == 1:
            self.drop_mails()

    def retry_now(self):
        if not self.sending:
            self.outbox.retry_all()
            self.send_outbox()

    def drop_mails(self):
        if self.sending:
            return
        if message_box(self, "Verwerfen", f"{len(self.outbox.items())} wartende E-Mail(s) löschen? "
                       "Auch die von Gästen werden gelöscht.", ("Löschen", "Abbrechen"),
                       QMessageBox.Icon.Question) == 0:
            if self.guest:
                self.guest.mails_dropped()
            self.outbox.clear()
            self.mail_state.setText("Wartende E-Mails wurden verworfen.")
            self._outbox_buttons()

    def next_photo(self):
        """Auftrag abschließen: Auswahl und Empfänger leeren, die Fotos bleiben."""
        self.order_done = True
        self.show_gallery = False
        self.go(0)

    def _reset_order(self):
        self.order_done = False
        self.grid_list.clearSelection()
        self.current = self.proxy = None
        self._new_order()
        self.crop_view.set_image(None)

    # ---------- Updates ----------
    def _update_found(self, release):
        self.release = release
        if release:
            self.update_button.setText(f"Update {release.version}")
            self.update_button.show()

    def install_update(self):
        if self.updating or not self.release:
            return
        if self._working():
            self.show_error("Bitte kurz warten, bis Aufnahme und Versand fertig sind.")
            return
        if message_box(self, "Update", f"Version {self.release.version} jetzt installieren? "
                       "Die Fotostation wird dabei neu gestartet.", ("Installieren", "Abbrechen"),
                       QMessageBox.Icon.Question) != 0:
            return
        self.updating = True
        self.update_button.setText("Update wird geladen …")

        def ready(setup):
            if self._working():
                failed("Gerade läuft eine Aufnahme oder ein Versand. Bitte erneut versuchen.")
                return
            try:
                update.install(setup)
            except OSError as e:
                failed(str(e))
                return
            self._close_guest()
            QApplication.quit()

        def failed(message):
            self.updating = False
            self._update_found(self.release)
            self.show_error(message)

        release = self.release
        run_bg(lambda: update.download(release), ready, failed)

    def check_update(self):
        if not update.can_update():
            message_box(self, "Update", "Updates gibt es nur im installierten Programm.",
                        icon=QMessageBox.Icon.Information)
            return

        def done(release):
            self._update_found(release)
            if release:
                self.install_update()
            else:
                message_box(self, "Update", f"Version {__version__} ist aktuell.",
                            icon=QMessageBox.Icon.Information)

        run_bg(update.check, done, self.show_error)

    # ---------- Sonstiges ----------
    def show_error(self, message: str):
        message_box(self, "Fotostation", message)

    def _working(self) -> bool:
        return bool(self.busy or self.sending or self.countdown.isActive()
                    or (self.guest and (self.guest.busy or self.guest.shooting)))

    # ---------- Gästebildschirm ----------
    def _guests_changed(self):
        count = len(self.guest_photos)
        self.guest_info.setText(f"Gäste sehen {count} Foto{'s' if count != 1 else ''}.")
        if self.guest:
            self.guest.refresh()

    def new_guests(self):
        if self.guest and (self.guest.busy or self.guest.shooting):
            self.show_error("Gerade wird für Gäste gedruckt oder gesendet. Bitte kurz warten.")
            return
        self.guest_photos = []
        if self.guest:
            self.guest.reset()
        self._guests_changed()

    def _guest_screen(self, without=None):
        """Ein Monitor, auf dem nicht der Bediener arbeitet."""
        own = self.screen()
        return next((x for x in QApplication.screens() if x is not own and x is not without), None)

    def _place_guest(self, without=None):
        self.guest_controls.setVisible(self.settings.guest_screen)
        self._guests_changed()
        screen = self._guest_screen(without) if self.settings.guest_screen else None
        if screen is None:
            if self.guest:
                self.guest.hide()
            if self.settings.guest_screen:
                self.guest_info.setText("Kein zweiter Monitor gefunden. In Windows mit "
                                        "Windows-Taste + P „Erweitern“ wählen.")
            return
        if self.guest is None:
            self.guest = GuestWindow(self)
        self.guest.hide()
        self.guest.setScreen(screen)
        self.guest.setGeometry(screen.geometry())
        self.guest.showFullScreen()
        self.guest.apply()

    def _screens_changed(self, *_):
        QTimer.singleShot(1000, self._place_guest)

    def _screen_removed(self, screen):
        if self.guest and self.guest.screen() is screen:
            self.guest.hide()  # sofort, bevor Windows das Fenster verschiebt
        QTimer.singleShot(1000, self._place_guest)

    def close_guest_screen(self):
        self._remember(guest_screen=False)
        self._place_guest()

    def _close_guest(self):
        if self.guest:
            self.guest.allow_close = True
            self.guest.close()

    def guest_print_finished(self, problem: str):
        if problem:
            self.show_warning(f"Druck für Gäste fehlgeschlagen: {problem}")
            self.alert("Fotostation: Druckfehler beim Druck für Gäste. Bitte am Drucker und PC nachsehen.")
        elif self.warning.startswith("Druck für Gäste"):
            self.warning = ""
        self._check_supplies()

    # ---------- Warteschlange ----------
    def watch_printer(self, sheets: int):
        info = printing.find_printer(self.settings.printer)
        if info is None:
            return
        if self.job is None:
            self.job = {"sheets": 0, "warned": False, "busy": False}
        self.job.update(name=info.printerName(), since=time.monotonic())
        self.job["sheets"] += sheets
        self.spool_timer.start()

    def _check_queue(self):
        job = self.job
        if job is None or job["busy"]:
            return
        job["busy"] = True

        def done(result):
            job["busy"] = False
            if job is self.job:
                self._queue_result(result)

        run_bg(lambda: spool.read(job["name"]), done, lambda _: done(None), slow_pool())

    def _queue_result(self, result):
        job = self.job
        if result is None or not result[1]:  # nicht lesbar oder alles gedruckt
            self.job = None
            self.spool_timer.stop()
            if self.warning.startswith("Drucker:"):
                self.show_warning("")
            return
        problem = spool.describe(*result)
        if not problem and time.monotonic() - job["since"] > 120 + 60 * job["sheets"]:
            problem = "Druckauftrag wartet noch"
        if problem and not job["warned"]:
            job["warned"] = True
            self.show_warning(f"Drucker: {problem}. Bitte nachsehen.")
            self.alert(f"Fotostation: Drucker meldet {problem}.")

    def test_page_printed(self):
        self.supplies.use(1)
        self.supplies.save()
        self.watch_printer(1)
        self._check_supplies()

    # ---------- Vorrat und Meldungen ----------
    def printed(self, photo, copies: int, test: bool):
        """Einzige Stelle, an der gedruckte Blätter gezählt werden."""
        if test:
            return
        photo.printed += copies
        photo.save()
        self.supplies.use(copies)
        self.supplies.save()
        self._show_supplies()
        self._refresh_items()

    def open_supplies(self, parent=None):
        dialog = SupplyDialog(self.supplies, self.settings, parent or self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        if dialog.exec():
            dialog.apply()
            self.supplies.save()
            self.warning = ""
            self._show_supplies()
            self._check_supplies()

    def show_warning(self, text: str):
        """Hinweis in der Leiste, ohne den Ablauf zu unterbrechen."""
        self.warning = text
        self._show_supplies()

    def _show_supplies(self):
        low = self.supplies.low(self.settings)
        lines = [self.warning] if self.warning else []
        if low:
            lines.append("Bitte nachfüllen (geschätzt): " + ", ".join(low.values()))
        self.banner_text.setText("\n".join(lines))
        self.banner.setVisible(bool(lines))

    def _check_supplies(self):
        new = self.supplies.newly_low(self.settings)
        if new:
            self.alert("Fotostation: Bitte nachfüllen. " + ", ".join(new))
        self._show_supplies()

    def alert(self, text: str):
        """Nachricht an den Betreiber; enthält nie Angaben über Gäste."""
        s = self.settings
        if s.alert_mail and not mail.sender_problem(s):
            try:
                self.outbox.add(s.sender_email, "Fotostation: Meldung", text, [], s.test_mode)
                self.send_outbox()
            except OSError as e:
                self.show_warning(f"Meldung per E-Mail nicht vorbereitet: {e}")
        if notify.configured(s):
            self.alerts.append([text, 0])
            self._send_alerts()

    def _send_alerts(self):
        if self.alerting or not self.alerts:
            return
        self.alerting = True
        entry, s = self.alerts[0], self.settings

        def done(_):
            self.alerting = False
            self.alerts.remove(entry)
            self._send_alerts()

        def failed(message):  # in einer Minute erneut, höchstens dreimal
            self.alerting = False
            entry[1] += 1
            if entry[1] >= 3:
                self.alerts.remove(entry)
                self.show_warning(f"WhatsApp-Meldung nicht gesendet: {message}")

        run_bg(lambda: notify.send_whatsapp(s.whatsapp_phone, notify.load_key(), entry[0]), done, failed,
               slow_pool())

    def _minute_tick(self):
        self.send_outbox()
        self._send_alerts()

    def eventFilter(self, obj, event):
        """Leertaste löst aus; das Mausrad verstellt nichts ohne vorherigen Klick."""
        if (self.guest and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin)
                and isinstance(obj, QWidget) and obj.window() is self.guest):
            self.guest.touched()
        if isinstance(obj, (QAbstractSpinBox, QComboBox, QSlider)):
            if event.type() == QEvent.Type.Polish:
                obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            elif event.type() == QEvent.Type.Wheel and not obj.hasFocus():
                event.ignore()  # die Seite scrollt weiter
                return True
        if (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space
                and QApplication.activeWindow() is self and self.stack.currentIndex() == 0
                and self.source_stack.currentIndex() == 0):
            if not event.isAutoRepeat():
                self.shoot()
            return True
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_screen_watch", False) and self.windowHandle():
            self._screen_watch = True  # Bedienfenster auf den anderen Monitor gezogen
            self.windowHandle().screenChanged.connect(self._screens_changed)

    def resizeEvent(self, event):
        self.title.setVisible(event.size().width() >= 1150)  # schmale Bildschirme
        super().resizeEvent(event)

    def closeEvent(self, event):
        if self.guest and self.guest.busy and message_box(
                self, "Beenden", "Für Gäste wird gerade gedruckt oder gesendet. Trotzdem beenden?",
                ("Beenden", "Abbrechen"), QMessageBox.Icon.Question) != 0:
            event.ignore()
            return
        if self.stack.currentIndex() == 1 and self.current:
            self.current.save()
        for timer in (self.live, self.idle, self.tether, self.watch, self.retry, self.spool_timer):
            timer.stop()
        self._close_guest()
        self.hide()  # das Trennen der Kamera kann ein paar Sekunden dauern
        self._release_camera(self.camera)
        super().closeEvent(event)


def install_error_log():
    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        with open(core.data_dir() / "fehler.log", "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now()} ---\n{text}\n")
        if QApplication.instance():
            parent = next((w for w in QApplication.topLevelWidgets() if isinstance(w, Window)), None)
            message_box(parent, "Fotostation", f"Unerwarteter Fehler:\n{value}\n\nDetails stehen in fehler.log.",
                        icon=QMessageBox.Icon.Critical)

    sys.excepthook = hook


def main():
    if "--selbsttest" in sys.argv:
        from . import selftest
        sys.exit(selftest.run(sys.argv[sys.argv.index("--selbsttest") + 1]))
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    use_light_theme(app)
    app.setStyleSheet(STYLE)
    install_error_log()
    lock = QLockFile(str(core.data_dir() / "programm.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "Fotostation", "Die Fotostation läuft bereits.")
        sys.exit(0)
    window = Window()
    window.showMaximized()
    sys.exit(app.exec())
