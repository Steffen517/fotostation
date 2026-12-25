"""--selbsttest: ein kompletter Durchlauf im Testmodus, ohne Kamera und Drucker."""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path


def run(report: str) -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ["FOTOSTATION_DATA"] = folder
        lines = []
        try:
            from PySide6.QtWidgets import QApplication

            from . import core
            from .app import Window
            from .settings_dialog import SettingsDialog
            from .widgets import STYLE

            if sys.platform == "win32":
                import keyring.backends.Windows  # noqa: F401  muss im Paket sein
                from win32ctypes.pywin32 import win32cred
                assert win32cred.CRED_TYPE_GENERIC
                from . import wpd
                try:
                    lines.append(wpd.check())
                except Exception:
                    lines.append("WARNUNG Kamera-Schnittstelle:\n" + traceback.format_exc())
            app = QApplication.instance() or QApplication(sys.argv[:1])
            app.setStyleSheet(STYLE)
            core.save_settings(core.Settings(archive_folder=str(Path(folder) / "fotos"),
                                             sender_email="test@example.com"))
            window = Window()
            errors = []
            window.show_error = errors.append
            window.take(window.camera.capture())
            window.go(2)
            window.do_mail.setChecked(True)
            window.recipients.setText("gast@example.com")
            window.consent.setChecked(True)
            window.output()
            SettingsDialog(window.settings, window)
            assert window.stack.currentIndex() == 3, "Schritt Fertig nicht erreicht"
            assert list((Path(folder) / "testdrucke").glob("*.png")), "kein Testdruck"
            assert not errors, errors
            from PySide6.QtCore import QThreadPool
            QThreadPool.globalInstance().waitForDone(20000)
            lines.insert(0, "OK")
            code = 0
        except BaseException:
            lines.append(traceback.format_exc())
            code = 1
        Path(report).write_text("\n".join(lines), encoding="utf-8")
        return code
