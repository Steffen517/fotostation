"""Einstellungen: Absender-E-Mail, Kamera, Drucker, Speicherorte."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QHBoxLayout, QLineEdit, QPlainTextEdit,
                               QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from . import mail, printing
from .core import Settings
from .version import __version__
from .widgets import button, label, run_bg


class SettingsDialog(QDialog):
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
        self.paper = QSpinBox()
        self.paper.setRange(0, 999)
        self.paper.setValue(s.paper_left)
        form.addRow("Restliche Blätter", self.paper)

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
            path = QFileDialog.getExistingDirectory(self, title, edit.text())
            if path:
                edit.setText(path)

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
            paper_left=self.paper.value())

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

        run_bg(work, lambda _: finish("Testmail wurde verschickt."), finish)
