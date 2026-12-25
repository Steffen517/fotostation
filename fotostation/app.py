"""Hauptfenster mit den Schritten Aufnehmen, Zuschneiden, Ausgeben, Fertig."""
from __future__ import annotations

import sys
import traceback
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QLockFile, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout,
                               QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QSlider,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import camera, core, mail, printing, update
from .settings_dialog import SettingsDialog
from .version import __version__
from .widgets import STYLE, Choice, CropView, Picture, button, label, panel, run_bg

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
        self.original: Path | None = None  # archiviertes Foto
        self.photo = None  # geladenes Bild (volle Auflösung)
        self.proxy = None  # verkleinert für die Vorschau
        self.result = None  # fertiger Ausschnitt
        self.busy = False
        self.sending = False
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
        self.stack = QStackedWidget()
        box.addWidget(self.stack, 1)
        for build in (self._capture_page, self._crop_page, self._output_page, self._done_page):
            self.stack.addWidget(build())

        self.countdown = QTimer(self, interval=1000, timeout=self._tick)
        self.live = QTimer(self, interval=100, timeout=self._live_tick)
        self.watch = QTimer(self, interval=1000, timeout=self._watch_tick)
        self.retry = QTimer(self, interval=60_000, timeout=self.send_outbox)
        self.live_busy = False
        self.shown_problem = ""
        self.idle = QTimer(self, interval=10_000, timeout=self._idle_tick)
        for t in (self.live, self.watch, self.retry, self.idle):
            t.start()
        QApplication.instance().installEventFilter(self)
        self._apply_settings()
        self.go(0)
        self.send_outbox()
        if update.can_update():
            run_bg(update.check, self._update_found, lambda _: None)  # still, ohne Internet egal

    # ---------- Aufbau ----------
    def _header(self):
        head = QFrame()
        head.setObjectName("header")
        row = QHBoxLayout(head)
        row.setContentsMargins(24, 10, 24, 10)
        title = label("Fotostation", "heading", wrap=False)
        title.setStyleSheet("font-size: 20px; font-weight: 700; margin-right: 4px")
        row.addWidget(title)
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
        self.status.setFixedWidth(170)
        self.update_button = button("", self.install_update)
        self.update_button.hide()
        row.addWidget(self.update_button)
        self.mail_badge = button("", self.show_outbox)
        self.mail_badge.hide()
        row.addWidget(self.mail_badge)
        row.addWidget(self.mode_badge)
        row.addSpacing(16)
        row.addWidget(self.status)
        row.addSpacing(16)
        row.addWidget(button("Einstellungen", self.open_settings, "outline"))
        return head

    def _page(self):
        page = QWidget()
        page.setObjectName("page")
        row = QHBoxLayout(page)
        row.setContentsMargins(24, 20, 24, 24)
        row.setSpacing(20)
        return page, row

    def _capture_page(self):
        page, row = self._page()
        self.view = Picture()
        self.view.grid = True
        row.addWidget(self.view, 1)
        side, box = panel(360)
        row.addWidget(side)
        box.addWidget(label("Foto aufnehmen", "title"))
        timer = Choice("Selbstauslöser", [(0, "Aus"), (3, "3 s"), (5, "5 s"), (10, "10 s")], 3)
        timer.changed.connect(lambda v: setattr(self, "timer_seconds", v))
        box.addWidget(timer)
        self.iso = Choice("ISO", [(v, v) for v in ("Auto", "400", "800", "1600")])
        self.iso.changed.connect(lambda v: self._set_camera("iso", v))
        box.addWidget(self.iso)
        grid = Choice("Hilfslinien", [(True, "An"), (False, "Aus")], True, 2)
        grid.changed.connect(lambda v: (setattr(self.view, "grid", v), self.view.update()))
        box.addWidget(grid)
        mirror = Choice("Vorschau spiegeln", [(True, "An"), (False, "Aus")], False, 2)
        mirror.changed.connect(lambda v: (setattr(self.view, "mirror", v), self.view.update()))
        box.addWidget(mirror)
        self.ev_label = label("Belichtung 0", "heading")
        box.addWidget(self.ev_label)
        self.ev = slider(-6, 6, 0)  # Drittelstufen
        self.ev.setAccessibleName("Belichtungskorrektur")
        self.ev.valueChanged.connect(lambda v: self.ev_label.setText(f"Belichtung {v / 3:+.1f}".replace(".", ",")))
        self.ev.sliderReleased.connect(self._set_ev)
        box.addWidget(self.ev)
        self.shoot_button = button("Auslösen (Leertaste)", self.shoot, "primary")
        box.addWidget(self.shoot_button)
        box.addWidget(button("Vorhandenes Foto öffnen", self.open_photo, "outline"))
        box.addStretch()
        return page

    def _crop_page(self):
        page, row = self._page()
        self.crop_view = CropView()
        row.addWidget(self.crop_view, 1)
        side, box = panel(360)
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
        row2 = QHBoxLayout()
        row2.addWidget(button("Neu aufnehmen", lambda: self.go(0), "outline"))
        row2.addWidget(button("Übernehmen", lambda: self.go(2), "primary"))
        box.addLayout(row2)
        box.addStretch()
        return page

    def _output_page(self):
        page, row = self._page()
        left = QVBoxLayout()
        self.preview = Picture("#dcdce2")
        self.preview.setMinimumWidth(300)
        left.addWidget(self.preview, 1)
        self.sheet_info = label("", "note")
        left.addWidget(self.sheet_info)
        row.addLayout(left, 1)

        side, box = panel(300)
        row.addWidget(side)
        box.addWidget(label("Drucken", "title"))
        self.do_print = QCheckBox("Foto drucken")
        self.do_print.setChecked(True)
        box.addWidget(self.do_print)
        self.layout_choice = Choice("Gestaltung", list(core.LAYOUTS.items()), "voll", 1)
        self.layout_choice.changed.connect(lambda _: self._update_preview())
        box.addWidget(self.layout_choice)
        self.caption = QLineEdit(self.settings.caption)
        self.caption.setPlaceholderText("Schriftzug, z. B. Sommerfest 2026")
        self.caption.setMaxLength(40)
        self.caption.textChanged.connect(lambda _: self._update_preview())
        box.addWidget(self.caption)
        self.marks = QCheckBox("Auf Postkarte mit Schnittmarken")
        self.marks.toggled.connect(lambda _: self._update_preview())
        box.addWidget(self.marks)
        box.addWidget(label("Exemplare", "heading"))
        self.copies = QSpinBox()
        self.copies.setRange(1, 18)
        box.addWidget(self.copies)
        self.paper_label = label("", "note")
        box.addWidget(self.paper_label)
        box.addStretch()

        self.hint = label("", "warn")
        self.go_button = button("Drucken", self.output, "primary")
        side, box = panel(340, [self.hint, self.go_button])
        row.addWidget(side)
        box.addWidget(label("Per E-Mail senden", "title"))
        self.do_mail = QCheckBox("Foto per E-Mail senden")
        box.addWidget(self.do_mail)
        box.addWidget(label("Empfänger (mehrere mit Komma)", "heading"))
        self.recipients = QLineEdit()
        self.recipients.setPlaceholderText("name@beispiel.de")
        box.addWidget(self.recipients)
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
        self.consent = QCheckBox("Einverständnis liegt vor")
        self.consent.setToolTip("Die fotografierten Personen sind mit dem Versand einverstanden.")
        box.addWidget(self.consent)
        box.addWidget(label("Die fotografierten Personen sind mit dem Versand einverstanden.", "note"))
        box.addStretch()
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
        box.addWidget(button("Nächstes Foto", self.next_photo, "primary"))
        return page

    # ---------- Ablauf ----------
    def go(self, index):
        if index in (1, 2) and self.photo is None:
            index = 0
        if index == 3 and self.stack.currentIndex() != 3:
            index = self.stack.currentIndex()
        self.countdown.stop() if hasattr(self, "countdown") else None
        self.view.overlay = ""
        self.shoot_button.setEnabled(self.camera.has_shutter and not self.busy)
        if index != 0 and hasattr(self.camera, "stop_live") and not self.busy:
            run_bg(self.camera.stop_live)
        if index == 2:
            self.result = core.cut(self.photo, self.crop_view.crop)
            self.marks.setVisible(self.crop_view.crop.format in ("karte", "quad"))
            self._update_preview()
            self._check_output()
        self._show(index)

    def _show(self, index):
        self.stack.setCurrentIndex(index)
        for i, b in enumerate(self.step_buttons):
            b.setChecked(i == index)
            b.setEnabled(i == index or i == 0 or (i < 3 and self.photo is not None))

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
        if not self.camera.has_shutter:
            self.view.message = ("Bitte an der Kamera auslösen. Neue Bilder im überwachten "
                                 "Ordner werden automatisch übernommen.")
        self._update_status()

    def _update_status(self):
        cam, settings = self.camera, self.settings

        def show(text):
            info = printing.find_printer(settings.printer)
            printer = "Drucker gefunden" if info else "Kein Drucker"
            self.status.setText(f"{text}\n{printer}")

        run_bg(cam.status, show, show)

    def open_settings(self):
        dialog = SettingsDialog(self.settings, self)
        accepted = dialog.exec()
        if dialog.wants_update:
            QTimer.singleShot(0, self.check_update)
        if not accepted:
            return
        old = self.settings
        self.settings = dialog.result_settings()
        core.save_settings(self.settings)
        password = dialog.password.text()
        if password:
            user = self.settings.smtp_user or self.settings.sender_email
            if not mail.save_password(user, password):
                QMessageBox.warning(self, "Passwort", "Das Passwort konnte nicht dauerhaft gespeichert "
                                    "werden und gilt nur bis zum Beenden.")
        def source(s):  # nur was die Bildquelle wirklich betrifft
            extra = {"ordner": (s.watch_folder, s.archive_folder), "digicam": s.digicam_url}
            return s.camera, extra.get(s.camera)

        if source(old) != source(self.settings):
            previous = self.camera
            self.camera = camera.create_camera(self.settings)
            run_bg(lambda: self._release_camera(previous))
        self._apply_settings()
        self._check_output()

    # ---------- Kamera ----------
    def _release_camera(self, cam):
        if hasattr(cam, "close"):
            cam.close()
        elif hasattr(cam, "stop_live"):
            cam.stop_live()

    def _live_tick(self):
        if self.live_busy or self.busy or self.stack.currentIndex() != 0 or not self.camera.has_shutter:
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
            problem = getattr(cam, "problem", None)
            if problem is not None and problem != self.shown_problem:
                self.shown_problem = problem
                if problem:
                    self.view.set_image(None)
                self.view.message = problem
                self.view.update()
                self._update_status()

        run_bg(cam.live_frame, show, lambda _: setattr(self, "live_busy", False))

    def _idle_tick(self):
        if hasattr(self.camera, "idle") and not self.busy and self.stack.currentIndex() != 0:
            run_bg(self.camera.idle, None, lambda _: None)

    def _watch_tick(self):
        if hasattr(self.camera, "poll") and not self.busy and self.stack.currentIndex() in (0, 3):
            path = self.camera.poll()
            if path:
                self.take(path)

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
        if not self.timer_seconds:
            self._capture()
            return
        self.count = self.timer_seconds
        self.view.overlay = str(self.count)
        self.view.update()
        self.shoot_button.setEnabled(False)
        self.countdown.start()

    def _tick(self):
        self.count -= 1
        self.view.overlay = str(self.count) if self.count > 0 else ""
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

    def open_photo(self):
        if self.busy:
            return
        self.countdown.stop()
        path, _ = QFileDialog.getOpenFileName(self, "Foto öffnen", str(self.settings.archive_path()),
                                              "Bilder (*.jpg *.jpeg *.png)")
        if path:
            self.take(Path(path))
        else:
            self.view.overlay = ""
            self.shoot_button.setEnabled(self.camera.has_shutter)

    def take(self, path: Path):
        """Foto archivieren, laden und zum Zuschnitt wechseln."""
        try:
            stored = core.archive_original(self.settings, path)
            photo = core.load_image(stored)
        except Exception as e:
            self.show_error(f"Das Foto konnte nicht übernommen werden: {e}")
            return
        self.original, self.photo = stored, photo
        self.proxy = photo.copy()
        self.proxy.thumbnail((1600, 1600))
        self.crop_view.crop = core.Crop(format="hoch" if photo.height > photo.width else "quer")
        self.fmt.set_value(self.crop_view.crop.format)
        self.style.set_value("orig")
        for s, value in ((self.zoom, 100), (self.angle, 0)):
            s.blockSignals(True)
            s.setValue(value)
            s.blockSignals(False)
        self.zoom_label.setText("Zoom 1,0-fach")
        self.angle_label.setText("Gerade richten 0°")
        self.recipients.clear()
        self.subject.setText(self.settings.subject)
        self.body.setPlainText(self.settings.mail_text)
        self.consent.setChecked(False)
        self.copies.setValue(1)
        self.do_print.setChecked(True)
        self.do_mail.setChecked(False)
        self._render_crop()
        self.go(1)

    def _crop_set(self, name, value):
        setattr(self.crop_view.crop, name, value)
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
    def _sheet(self):
        fmt = self.crop_view.crop.format
        sheet = core.render_sheet(self.result, fmt, self.layout_choice.value(), self.caption.text())
        if fmt in ("karte", "quad") and self.marks.isChecked():
            return core.on_postcard(sheet), "quer"
        return sheet, fmt

    def _update_preview(self):
        self.caption.setVisible(self.layout_choice.value() == "text")
        if self.result is None:
            return
        sheet, fmt = self._sheet()
        small = sheet.copy()
        small.thumbnail((1000, 1000))
        self.preview.set_image(printing.to_qimage(small))
        _, w, h = core.FORMATS[fmt]
        self.sheet_info.setText(f"Papier {w} × {h} mm, 300 dpi")
        self.paper_label.setText(f"Noch etwa {self.settings.paper_left} Blätter in der Kassette")

    def _check_output(self):
        printing_on, mailing = self.do_print.isChecked(), self.do_mail.isChecked()
        hint = ""
        if not printing_on and not mailing:
            hint = "Bitte Drucken oder E-Mail auswählen."
        elif mailing and mail.sender_problem(self.settings):
            hint = mail.sender_problem(self.settings)
        elif mailing and not mail.parse_recipients(self.recipients.text()):
            hint = "Bitte die Empfänger-Adresse prüfen."
        elif mailing and not self.consent.isChecked():
            hint = "Es fehlt noch das Einverständnis."
        self.hint.setText(hint)
        self.go_button.setEnabled(not hint)
        self.go_button.setText("Drucken und senden" if printing_on and mailing
                               else "Senden" if mailing else "Drucken")

    def output(self):
        self.go_button.setEnabled(False)
        try:
            sheet, fmt = self._sheet()
            folder = self.original.parent
            stamp = f"{datetime.now():%H%M%S}"
            edited = folder / f"bearbeitet_{stamp}.jpg"
            self.result.save(edited, quality=95)
        except Exception as e:
            self.show_error(f"Speichern fehlgeschlagen: {e}")
            self._check_output()
            return
        self.print_state.setText("")
        self.mail_state.setText("")
        problem = False
        mailing = self.do_mail.isChecked()
        if self.do_print.isChecked():
            try:
                copies = self.copies.value()
                borderless = not (self.marks.isChecked() and self.crop_view.crop.format in ("karte", "quad"))
                self.print_state.setText(printing.print_sheet(self.settings, sheet, fmt, copies, borderless))
            except Exception as e:
                problem = True
                self.print_state.setText(f"Nicht gedruckt: {e}")
            else:
                self.do_print.setChecked(False)  # nicht versehentlich doppelt
                if not self.settings.test_mode:
                    self._remember(paper_left=max(0, self.settings.paper_left - copies))
        if self.caption.text() != self.settings.caption:
            self._remember(caption=self.caption.text())
        if mailing:
            try:
                self._queue_mail(folder, stamp)
                self.do_mail.setChecked(False)
                self.mail_state.setText("E-Mail wird gesendet …")
                self.send_outbox()
            except Exception as e:
                problem = True
                self.mail_state.setText(f"E-Mail nicht vorbereitet: {e}")
        self.done_title.setText("Bitte prüfen" if problem else "Fertig")
        small = sheet.copy()
        small.thumbnail((1400, 1400))
        self.done_view.set_image(printing.to_qimage(small))
        self._show(3)

    def _remember(self, **changes):
        """Nebenbei speichern; ein Fehler darf Druck und Versand nicht stören."""
        self.settings = replace(self.settings, **changes)
        try:
            core.save_settings(self.settings)
        except OSError:
            with open(core.data_dir() / "fehler.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc())

    def _queue_mail(self, folder: Path, stamp: str):
        images = []
        which, size = self.attach.value(), self.mail_size.value()
        sources = []
        if which in ("cut", "both"):
            sources.append(("zugeschnitten", self.result))
        if which in ("orig", "both"):
            sources.append(("original", self.photo))
        for name, image in sources:
            path = folder / f"mail_{name}_{stamp}.jpg"
            core.mail_image(image, size).save(path, quality=90)
            images.append(path)
        for to in mail.parse_recipients(self.recipients.text()):  # je Empfänger eine Mail
            self.outbox.add(to, self.subject.text(), self.body.toPlainText(), images,
                            self.settings.test_mode)

    def send_outbox(self):
        if self.sending or not self.outbox.items():
            self._outbox_buttons()
            return
        if mail.sender_problem(self.settings):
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

        def failed(message):
            self.sending = False
            self.mail_state.setText(message)

        run_bg(lambda: self.outbox.process(settings), done, failed)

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
        box = QMessageBox(self)
        box.setWindowTitle("Wartende E-Mails")
        box.setText("\n\n".join(lines))
        retry = box.addButton("Jetzt senden", QMessageBox.ButtonRole.AcceptRole)
        drop = box.addButton("Verwerfen", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Schließen", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == retry:
            self.retry_now()
        elif box.clickedButton() == drop:
            self.drop_mails()

    def retry_now(self):
        if not self.sending:
            self.outbox.retry_all()
            self.send_outbox()

    def drop_mails(self):
        if self.sending:
            return
        answer = QMessageBox.question(self, "Verwerfen", f"{len(self.outbox.items())} wartende E-Mail(s) löschen?")
        if answer == QMessageBox.StandardButton.Yes:
            self.outbox.clear()
            self.mail_state.setText("Wartende E-Mails wurden verworfen.")
            self._outbox_buttons()

    def next_photo(self):
        self.photo = self.proxy = self.result = self.original = None
        self.crop_view.set_image(None)
        self.go(0)

    # ---------- Updates ----------
    def _update_found(self, release):
        self.release = release
        if release:
            self.update_button.setText(f"Update {release.version}")
            self.update_button.show()

    def install_update(self):
        if self.updating or not self.release:
            return
        if self.busy or self.sending or self.countdown.isActive():
            self.show_error("Bitte kurz warten, bis Aufnahme und Versand fertig sind.")
            return
        answer = QMessageBox.question(
            self, "Update", f"Version {self.release.version} jetzt installieren? "
            "Die Fotostation wird dabei neu gestartet.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.updating = True
        self.update_button.setText("Update wird geladen …")

        def ready(setup):
            if self.busy or self.sending or self.countdown.isActive():
                failed("Gerade läuft eine Aufnahme oder ein Versand. Bitte erneut versuchen.")
                return
            try:
                update.install(setup)
            except OSError as e:
                failed(str(e))
                return
            QApplication.quit()

        def failed(message):
            self.updating = False
            self._update_found(self.release)
            self.show_error(message)

        release = self.release
        run_bg(lambda: update.download(release), ready, failed)

    def check_update(self):
        if not update.can_update():
            QMessageBox.information(self, "Update", "Updates gibt es nur im installierten Programm.")
            return

        def done(release):
            self._update_found(release)
            if release:
                self.install_update()
            else:
                QMessageBox.information(self, "Update", f"Version {__version__} ist aktuell.")

        run_bg(update.check, done, self.show_error)

    # ---------- Sonstiges ----------
    def show_error(self, message: str):
        QMessageBox.warning(self, "Fotostation", message)

    def eventFilter(self, obj, event):
        """Leertaste löst aus, auch wenn gerade ein Knopf ausgewählt ist."""
        if (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space
                and QApplication.activeWindow() is self and self.stack.currentIndex() == 0):
            if not event.isAutoRepeat():
                self.shoot()
            return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        self.live.stop()
        self.idle.stop()
        self.hide()  # das Trennen der Kamera kann ein paar Sekunden dauern
        self._release_camera(self.camera)
        super().closeEvent(event)


def install_error_log():
    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        with open(core.data_dir() / "fehler.log", "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now()} ---\n{text}\n")
        if QApplication.instance():
            QMessageBox.critical(None, "Fotostation", f"Unerwarteter Fehler:\n{value}\n\nDetails stehen in fehler.log.")

    sys.excepthook = hook


def main():
    if "--selbsttest" in sys.argv:
        from . import selftest
        sys.exit(selftest.run(sys.argv[sys.argv.index("--selbsttest") + 1]))
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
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
