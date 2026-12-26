"""Einstellungen: Absender-E-Mail, Kamera, Drucker, Speicherorte."""
from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRegularExpression, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QRegularExpressionValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QHBoxLayout, QLineEdit, QPlainTextEdit,
                               QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from . import mail, notify, printing, supplies
from .core import Settings, data_dir
from . import poster as posters
from .version import __version__
from .widgets import button, label, run_bg


def number(value: int, maximum=9999, special="") -> QSpinBox:
    box = QSpinBox()
    box.setRange(0, maximum)
    if special:
        box.setSpecialValueText(special)
    box.setValue(value)
    return box


class SupplyDialog(QDialog):
    """Was noch da ist. Geschätzt, weil der Drucker keinen Füllstand meldet."""

    def __init__(self, state: supplies.Supplies, settings: Settings, parent=None):
        super().__init__(parent)
        self.state = state
        self.changed: set = set()  # nur das wird gespeichert; Gäste drucken evtl. währenddessen
        self.setWindowTitle("Vorrat")
        box = QVBoxLayout(self)
        box.addWidget(label("Gezählt werden die an den Drucker übergebenen Blätter. Nach einem "
                            "Papierstau oder Fehldruck die Zahlen hier anpassen.", "note"))
        form = QFormLayout()
        box.addLayout(form)
        self.tray = number(state.tray, supplies.TRAY_SIZE)
        self.ink = number(state.ink, 999)
        self.size = QComboBox()
        for n, text in zip(supplies.INK_SIZES, ("36 Drucke (KP-108IN)", "54 Drucke (RP-108)")):
            self.size.addItem(text, n)
        self.size.setCurrentIndex(max(0, self.size.findData(state.ink_size)))
        self.total = number(state.total)
        form.addRow("Blätter im Papierfach", self.tray)
        form.addRow("Drucke in der Farbkassette", self.ink)
        form.addRow("Kassettengröße", self.size)
        form.addRow("Blätter im Vorrat (mit Fach)", self.total)
        for name in ("tray", "ink", "total"):
            getattr(self, name).valueChanged.connect(lambda _, name=name: self.changed.add(name))
        self.size.currentIndexChanged.connect(lambda _: self.changed.add("ink_size"))
        row = QHBoxLayout()
        row.addWidget(button("Papier nachgelegt", self.refill))
        row.addWidget(button("Neue Farbkassette", self.cassette))
        box.addLayout(row)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Abbrechen", self.reject, "outline"))
        row.addWidget(button("Speichern", self.accept, "primary"))
        box.addLayout(row)
        self.setMinimumWidth(440)

    def refill(self):
        self.tray.setValue(supplies.TRAY_SIZE)
        self.total.setValue(max(self.total.value(), supplies.TRAY_SIZE))
        self.changed.add("tray")

    def cassette(self):
        self.ink.setValue(self.size.currentData())
        self.changed.add("ink")

    def apply(self):
        for name in self.changed:
            box = self.size if name == "ink_size" else getattr(self, name)
            setattr(self.state, name, box.currentData() if name == "ink_size" else box.value())


class SettingsDialog(QDialog):
    supplies_requested = Signal()
    test_printed = Signal()

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.original = settings
        self.setWindowTitle("Einstellungen")
        box = QVBoxLayout(self)
        tabs = QTabWidget()
        box.addWidget(tabs)
        s = settings

        # --- Absender ---
        form = self._tab(tabs, "Absender-E-Mail")
        self.name = QLineEdit(s.sender_name)
        self.email = QLineEdit(s.sender_email)
        self.email.setPlaceholderText("name@anbieter.de")
        self.provider = QComboBox()
        self.provider.addItems(list(mail.PROVIDERS))
        self.provider.setCurrentText(s.provider)
        self.hint = label("", "note")
        self.host = QLineEdit(s.smtp_host)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(s.smtp_port)
        self.security = QComboBox()
        self.security.addItem("STARTTLS (meist Port 587)", "starttls")
        self.security.addItem("SSL/TLS (meist Port 465)", "ssl")
        self.security.setCurrentIndex(self.security.findData(s.smtp_security))
        self.user = QLineEdit(s.smtp_user)
        self.user.setPlaceholderText("leer = Absender-Adresse")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("leer = gespeichertes Passwort behalten")
        self.subject = QLineEdit(s.subject)
        self.text = QPlainTextEdit(s.mail_text)
        self.text.setFixedHeight(90)
        for title, widget in (("Absender-Name", self.name), ("Absender-E-Mail", self.email),
                              ("Anbieter", self.provider), ("", self.hint), ("Server", self.host),
                              ("Port", self.port), ("Verschlüsselung", self.security),
                              ("Benutzername", self.user), ("Passwort", self.password),
                              ("Standard-Betreff", self.subject), ("Standard-Text", self.text)):
            form.addRow(title, widget)
        row = QHBoxLayout()
        self.test_button = button("Testmail an mich senden", self.send_test)
        row.addWidget(self.test_button)
        self.test_result = label("", "note")
        row.addWidget(self.test_result, 1)
        form.addRow("", row)
        self.provider.currentTextChanged.connect(self.apply_provider)
        self.hint.setText(mail.PROVIDERS.get(s.provider, ("", 0, "", ""))[3])

        # --- Kamera und Drucker ---
        form = self._tab(tabs, "Kamera und Drucker")
        self.test_mode = QCheckBox("Testmodus: nichts wirklich drucken oder versenden")
        self.test_mode.setChecked(s.test_mode)
        form.addRow("", self.test_mode)
        self.camera = QComboBox()
        self.camera.addItem("Testbilder (ohne Kamera)", "test")
        self.camera.addItem("EOS 600D direkt über USB", "eos")
        self.camera.addItem("EOS 600D über digiCamControl", "digicam")
        self.camera.addItem("Ordner überwachen (z. B. EOS Utility)", "ordner")
        self.camera.setCurrentIndex(max(0, self.camera.findData(s.camera)))
        form.addRow("Bildquelle", self.camera)
        form.addRow("", label("Direkt über USB braucht kein Zusatzprogramm. EOS Utility und "
                              "digiCamControl dabei schließen.", "note"))
        self.url = QLineEdit(s.digicam_url)
        form.addRow("digiCamControl-Adresse", self.url)
        form.addRow("", label("In digiCamControl den Webserver einschalten. Er hat keine Anmeldung, "
                              "deshalb Port 5513 in der Firewall nicht freigeben.", "note"))
        self.watch = self._folder(form, "Überwachter Ordner", s.watch_folder)
        self.archive = self._folder(form, "Fotos speichern in", s.archive_folder)
        self.printer = QComboBox()
        self.printer.addItem("Automatisch (CP1500 suchen)", "")
        names = printing.printer_names()
        if s.printer and s.printer not in names:
            names.append(s.printer)
        for name in names:
            self.printer.addItem(name, name)
        self.printer.setCurrentIndex(max(0, self.printer.findData(s.printer)))
        form.addRow("Drucker", self.printer)
        self.overscan = QDoubleSpinBox()
        self.overscan.setRange(0, 6)
        self.overscan.setSingleStep(0.5)
        self.overscan.setSuffix(" %")
        self.overscan.setValue(s.overscan)
        form.addRow("Randlos vergrößern um", self.overscan)
        row = QVBoxLayout()
        row.addWidget(button("Druckeinstellungen öffnen", self.open_driver))
        row.addWidget(button("Testseite drucken (1 Blatt)", self.print_test_page))
        row.addWidget(button("Druckerbericht speichern", self.save_report))
        form.addRow("Drucker prüfen", row)
        self.printer_result = label("", "note")
        form.addRow("", self.printer_result)

        # --- Gäste ---
        form = self._tab(tabs, "Gäste-Bildschirm")
        self.guest_screen = self._check(form, "Auf dem zweiten Monitor anzeigen", s.guest_screen)
        self.guest_print = self._check(form, "Gäste dürfen drucken", s.guest_print)
        self.guest_mail = self._check(form, "Gäste dürfen E-Mails senden", s.guest_mail)
        self.guest_shoot = self._check(form, "Gäste dürfen selbst auslösen (nur „Am PC“)",
                                       s.guest_shoot)
        self.poster_path = s.guest_poster
        self.poster_name = label("", "note")
        self._poster_name()
        self.guest_title = QLineEdit(s.guest_title)
        self.guest_title.setMaxLength(40)
        self.guest_title.setPlaceholderText("z. B. Sommerfest 2027")
        form.addRow("Name des Anlasses", self.guest_title)
        row = QHBoxLayout()
        row.addWidget(self.poster_name, 1)
        row.addWidget(button("Bild wählen", self.choose_poster))
        row.addWidget(button("Standard", self.default_poster))
        form.addRow("Startbild", row)
        self.guest_live = self._check(form, "Live-Bild anzeigen (nur beim Fotografieren „Am PC“)",
                                      s.guest_live)
        self.guest_live_mirror = self._check(form, "Live-Bild spiegeln (wie im Spiegel)",
                                             s.guest_live_mirror)
        self.max_order = number(s.guest_max_order, special="ohne Grenze")
        form.addRow("Höchstens Abzüge pro Bestellung", self.max_order)
        form.addRow("", label("Empfehlung: 4. Ein Blatt dauert gut 40 Sekunden.", "note"))
        self.max_photo = number(s.guest_max_photo, special="ohne Grenze")
        form.addRow("Höchstens Abzüge pro Foto", self.max_photo)
        form.addRow("", label("Empfehlung: 2.", "note"))
        self.pin = QLineEdit(s.guest_pin)
        self.pin.setMaxLength(8)
        self.pin.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d*"), self.pin))
        self.pin.setPlaceholderText("Ziffern")
        form.addRow("PIN zum Beenden", self.pin)
        form.addRow("", label("Mit PIN erscheint auf dem Gästebildschirm ein ✕ zum Beenden. Ohne "
                              "PIN lässt er sich nur hier abschalten. Die Gäste sehen die Fotos seit "
                              "dem letzten „Neue Gäste“.", "note"))

        # --- Vorrat und Meldungen ---
        form = self._tab(tabs, "Vorrat und Meldungen")
        form.addRow("", button("Vorrat ansehen und ändern", self.supplies_requested.emit))
        self.warn_tray = number(s.warn_tray)
        form.addRow("Melden: Papierfach ab", self.warn_tray)
        form.addRow("", label("Empfehlung: 4 Blatt (das Fach fasst 18).", "note"))
        self.warn_ink = number(s.warn_ink)
        form.addRow("Melden: Farbkassette ab", self.warn_ink)
        form.addRow("", label("Empfehlung: 6 Drucke.", "note"))
        self.warn_stock = number(s.warn_stock)
        form.addRow("Melden: Papiervorrat ab", self.warn_stock)
        form.addRow("", label("Empfehlung: 20 Blatt. Bei 0 wird erst gemeldet, wenn nichts mehr da ist.", "note"))
        self.whatsapp_on = self._check(form, "Per WhatsApp melden (CallMeBot)", s.whatsapp_on)
        self.phone = QLineEdit(s.whatsapp_phone)
        self.phone.setPlaceholderText("+49 …")
        form.addRow("Deine Handynummer", self.phone)
        self.whatsapp_key = QLineEdit()
        self.whatsapp_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.whatsapp_key.setPlaceholderText("leer = gespeicherten Schlüssel behalten")
        form.addRow("CallMeBot-Schlüssel", self.whatsapp_key)
        form.addRow("", label("Einmalig: auf callmebot.com die aktuelle Bot-Nummer nachsehen, als "
                              "Kontakt speichern und ihr per WhatsApp „I allow callmebot to send me "
                              "messages“ schicken. Die Antwort enthält den Schlüssel. CallMeBot ist "
                              "ein fremder, kostenloser Dienst ohne Garantie; Nummer und "
                              "Meldungstext laufen darüber.", "note"))
        self.alert_mail = self._check(form, "Auch per E-Mail an die Absender-Adresse melden", s.alert_mail)
        self.whatsapp_button = button("Testnachricht senden", self.send_whatsapp_test)
        form.addRow("", self.whatsapp_button)
        self.whatsapp_result = label("", "note")
        form.addRow("", self.whatsapp_result)

        self.wants_update = False
        buttons = QHBoxLayout()
        buttons.addWidget(label(f"Version {__version__}", "note", wrap=False))
        buttons.addWidget(button("Nach Updates suchen", self.ask_update))
        buttons.addStretch()
        buttons.addWidget(button("Abbrechen", self.reject, "outline"))
        save = button("Speichern", self.accept, "primary")
        save.setMinimumWidth(180)
        buttons.addWidget(save)
        box.addLayout(buttons)
        self._fit_screen()

    def _fit_screen(self):
        """Nie größer als der Bildschirm; die Knopfzeile unten bleibt immer sichtbar."""
        screen = (self.parentWidget() or self).screen().availableGeometry()
        width, height = min(720, screen.width() - 40), min(760, screen.height() - 60)
        self.resize(width, height)
        self.setMaximumHeight(screen.height() - 40)

    def ask_update(self):
        self.wants_update = True
        self.reject()

    def _tab(self, tabs, title) -> QFormLayout:
        page = QWidget()
        page.setObjectName("inner")
        form = QFormLayout(page)
        form.setSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        scroll = QScrollArea()  # auf kleinen Monitoren scrollt der Inhalt
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        tabs.addTab(scroll, title)
        return form

    def _folder(self, form, title, value) -> QLineEdit:
        edit = QLineEdit(value)
        edit.setPlaceholderText("Standard" if "speichern" in title else "")

        def choose():
            dialog = QFileDialog(self, title, edit.text())
            dialog.setFileMode(QFileDialog.FileMode.Directory)
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            if dialog.exec():
                edit.setText(dialog.selectedFiles()[0])

        row = QHBoxLayout()
        row.addWidget(edit, 1)
        row.addWidget(button("Wählen", choose))
        form.addRow(title, row)
        return edit

    def apply_provider(self, name):
        host, port, security, hint = mail.PROVIDERS[name]
        self.host.setText(host)
        self.port.setValue(port)
        self.security.setCurrentIndex(self.security.findData(security))
        self.hint.setText(hint)

    def result_settings(self) -> Settings:
        return replace(
            self.original,
            sender_name=self.name.text().strip(), sender_email=self.email.text().strip(),
            provider=self.provider.currentText(), smtp_host=self.host.text().strip(),
            smtp_port=self.port.value(), smtp_security=self.security.currentData(),
            smtp_user=self.user.text().strip(), subject=self.subject.text().strip(),
            mail_text=self.text.toPlainText(), test_mode=self.test_mode.isChecked(),
            camera=self.camera.currentData(), digicam_url=self.url.text().strip(),
            watch_folder=self.watch.text().strip(), archive_folder=self.archive.text().strip(),
            printer=self.printer.currentData(), overscan=self.overscan.value(),
            guest_screen=self.guest_screen.isChecked(), guest_print=self.guest_print.isChecked(),
            guest_mail=self.guest_mail.isChecked(), guest_live=self.guest_live.isChecked(),
            guest_live_mirror=self.guest_live_mirror.isChecked(),
            guest_shoot=self.guest_shoot.isChecked(), guest_poster=self.poster_path,
            guest_title=self.guest_title.text().strip(), guest_max_order=self.max_order.value(),
            guest_max_photo=self.max_photo.value(), guest_pin=self.pin.text(),
            warn_tray=self.warn_tray.value(), warn_ink=self.warn_ink.value(),
            warn_stock=self.warn_stock.value(), whatsapp_on=self.whatsapp_on.isChecked(),
            whatsapp_phone=self.phone.text().strip(), alert_mail=self.alert_mail.isChecked())

    def open_driver(self):
        info = printing.find_printer(self.printer.currentData())
        if info is None or sys.platform != "win32":
            self.printer_result.setText("Kein Drucker gefunden.")
            return
        subprocess.Popen(["rundll32", "printui.dll,PrintUIEntry", "/e", "/n", info.printerName()])
        self.printer_result.setText("Dort randlos wählen, falls angeboten. Danach die Testseite drucken.")

    def print_test_page(self):
        s = replace(self.result_settings(), test_mode=False)
        try:
            note = printing.print_sheet(s, printing.test_page(), "quer", 1)
        except Exception as e:
            self.printer_result.setText(str(e))
            return
        self.test_printed.emit()
        self.printer_result.setText(note + " Auf dem Blatt prüfen: kein weißer Rand, Rahmen an der Kante "
                                    "sichtbar oder knapp weg? Quadrat 50 mm? Farben bunt?")

    def save_report(self):
        try:
            path = data_dir() / "druckerbericht.txt"
            path.write_text(printing.report(self.result_settings()), encoding="utf-8")
        except Exception as e:
            self.printer_result.setText(f"Bericht nicht gespeichert: {e}")
            return
        self.printer_result.setText(f"Gespeichert: {path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _poster_name(self):
        self.poster_name.setText("Eigenes Bild" if self.poster_path else "Standardbild")

    def choose_poster(self):
        dialog = QFileDialog(self, "Startbild wählen")
        dialog.setNameFilter("Bilder (*.jpg *.jpeg *.png)")
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        if dialog.exec():
            self.take_poster(Path(dialog.selectedFiles()[0]))

    def take_poster(self, source: Path):
        """Kopie behalten, damit das Original verschoben werden darf."""
        if posters.load(str(source)) is None:
            self.poster_name.setText("Dieses Bild lässt sich nicht lesen.")
            return
        target = data_dir() / f"startbild-{datetime.now():%Y%m%d%H%M%S}{source.suffix.lower()}"
        try:
            shutil.copyfile(source, target)
        except OSError as e:
            self.poster_name.setText(f"Nicht kopiert: {e}")
            return
        self.poster_path = str(target)
        self._poster_name()

    def default_poster(self):
        self.poster_path = ""
        self._poster_name()

    def _check(self, form, text, value) -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(value)
        form.addRow("", box)
        return box

    def send_whatsapp_test(self):
        phone = self.phone.text()
        key = self.whatsapp_key.text().strip() or notify.load_key()
        self.whatsapp_button.setEnabled(False)
        self.whatsapp_result.setText("Sende …")

        def finish(text):
            self.whatsapp_button.setEnabled(True)
            self.whatsapp_result.setText(text)

        run_bg(lambda: notify.send_whatsapp(phone, key, "Fotostation: Testnachricht"),
               lambda _: finish("An CallMeBot übergeben. Bitte am Handy nachsehen."), finish)

    def send_test(self):
        """Prüft Anmeldung und Versand wirklich, auch im Testmodus."""
        s = self.result_settings()
        password = self.password.text() or mail.load_password(s.smtp_user or s.sender_email)
        if not mail.ADDRESS.match(s.sender_email) or not s.smtp_host or not password:
            self.test_result.setText("Bitte Adresse, Server und Passwort ausfüllen.")
            return
        self.test_button.setEnabled(False)
        self.test_result.setText("Verbinde …")

        def work():
            try:
                server = mail.connect(s, password)
                try:
                    server.send_message(mail.build_message(
                        s, s.sender_email, "Testmail der Fotostation", "Der Versand funktioniert.", []))
                finally:
                    server.close()
            except Exception as e:
                raise RuntimeError(mail.explain(e)) from e

        def finish(text):
            self.test_button.setEnabled(True)
            self.test_result.setText(text)

        note = ("\nAchtung: Der Testmodus ist an. Fotos werden erst verschickt, wenn er unter "
                "„Kamera und Drucker“ ausgeschaltet ist." if self.test_mode.isChecked() else "")
        run_bg(work, lambda _: finish("Testmail wurde verschickt." + note), finish)
