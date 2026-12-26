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
                lines.append(wpd.check())
            app = QApplication.instance() or QApplication(sys.argv[:1])
            app.setStyleSheet(STYLE)
            from . import printing, spool
            names = printing.printer_names()
            lines.append(f"Drucker: {names}, Warteschlange: {spool.read(names[0]) if names else '-'}")
            text = printing.report(core.Settings(printer=names[0] if names else ""))
            lines.append(f"Druckerbericht: {len(text.splitlines())} Zeilen")
            core.save_settings(core.Settings(archive_folder=str(Path(folder) / "fotos"),
                                             sender_email="test@example.com"))
            window = Window()
            errors = []
            window.show_error = errors.append
            window.take(window.camera.capture())
            window.set_mode("kamera")
            window._capture_test()
            window._capture_test()
            window.grid_list.selectAll()
            window.grid_list.item(0).setSelected(False)
            window.grid_list.item(0).setSelected(True)
            window.grid_list.setCurrentRow(0)
            window.item_copies.setValue(2)
            window.go(2)
            window.do_mail.setChecked(True)
            window.recipients.setText("gast@example.com")
            window.consent.setChecked(True)
            window.output()
            SettingsDialog(window.settings, window)
            assert window.stack.currentIndex() == 3, "Schritt Fertig nicht erreicht"
            prints = sorted(p.name.rsplit("_", 1)[1] for p in (Path(folder) / "testdrucke").glob("*.png"))
            assert prints == ["1x.png", "1x.png", "2x.png"], prints
            assert not errors, errors
            from PySide6.QtCore import QThreadPool

            from .guest import GuestWindow
            guest = window.guest = GuestWindow(window)
            guest.apply()
            from . import guest_ui
            assert guest.start_screen.image is not None, "Bilder des Gästebildschirms fehlen"
            assert "Manrope" in guest_ui.family(), "Schrift fehlt"
            collage = core.make_collage([core.load_image(p.original) for p in window.photos], "Test", "01.01.")
            assert collage.size == core.print_pixels("quer")
            guest.show_photos()
            assert len(guest.photos()) == 3, "Gästebildschirm ohne Fotos"
            guest.tap(0)
            guest.print_order()
            for _ in range(200):  # Rückmeldungen aus dem Hintergrund zustellen
                QThreadPool.globalInstance().waitForDone(100)
                app.processEvents()
                if not guest.busy:
                    break
            assert not guest.busy and "gedruckt" in guest.message.text(), guest.message.text()
            guest.allow_close = True
            guest.close()
            QThreadPool.globalInstance().waitForDone(20000)
            lines.insert(0, "OK")
            code = 0
        except BaseException:
            lines.append(traceback.format_exc())
            code = 1
        Path(report).write_text("\n".join(lines), encoding="utf-8")
        return code
