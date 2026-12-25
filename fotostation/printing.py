"""Druck auf dem SELPHY CP1500 über den Windows-Drucker; im Testmodus als PNG."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QMarginsF, QRectF
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

from .core import FORMATS, Settings, data_dir

HELP = ("Hilfe bei Windows 11: Die Drucker-Firmware auf Version 1.0.7.0 oder neuer bringen, "
        "den Drucker in Windows entfernen und neu hinzufügen. Das haben Nutzer berichtet, "
        "von Canon bestätigt ist es nicht.")


def to_qimage(im: Image.Image) -> QImage:
    rgb = im.convert("RGB")
    data = rgb.tobytes()
    return QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888).copy()


def paper_mm(fmt: str) -> tuple[float, float]:
    _, w, h = FORMATS[fmt]
    return min(w, h), max(w, h)


def find_printer(name: str) -> QPrinterInfo | None:
    infos = QPrinterInfo.availablePrinters()
    for info in infos:
        if info.printerName() == name:
            return info
    if name:
        return None
    return next((i for i in infos if "CP1500" in i.printerName().upper()), None)


def find_page_size(info: QPrinterInfo, fmt: str) -> QPageSize | None:
    """Papierformat nach Millimetern suchen (±2 mm), nicht nach dem Namen."""
    want = paper_mm(fmt)
    best = None
    for size in info.supportedPageSizes():
        mm = size.size(QPageSize.Unit.Millimeter)
        have = sorted((mm.width(), mm.height()))
        diff = max(abs(have[0] - want[0]), abs(have[1] - want[1]))
        if diff <= 2 and (best is None or diff < best[0]):
            best = (diff, size)
    return best[1] if best else None


def check_printer(s: Settings, fmt: str) -> str:
    """Leer, wenn alles passt; sonst eine Erklärung."""
    info = find_printer(s.printer)
    if info is None:
        return "Kein SELPHY CP1500 gefunden. Drucker anschließen oder in den Einstellungen wählen."
    modes = info.supportedColorModes()
    if modes and QPrinter.ColorMode.Color not in modes:
        return "Windows bietet für diesen Drucker nur Graustufen an. " + HELP
    if find_page_size(info, fmt) is None:
        w, h = paper_mm(fmt)
        return f"Der Drucker bietet das Format {w:g} × {h:g} mm nicht an. " + HELP
    return ""


def print_sheet(s: Settings, sheet: Image.Image, fmt: str, copies: int,
                borderless: bool = True) -> str:
    if s.test_mode:
        folder = data_dir() / "testdrucke"
        folder.mkdir(exist_ok=True)
        path = folder / f"{datetime.now():%Y%m%d-%H%M%S-%f}_{fmt}_{copies}x.png"
        sheet.save(path, dpi=(300, 300))
        return f"Testdruck gespeichert: {path}"

    problem = check_printer(s, fmt)
    if problem:
        raise RuntimeError(problem)
    info = find_printer(s.printer)
    printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
    printer.setColorMode(QPrinter.ColorMode.Color)
    printer.setPageSize(find_page_size(info, fmt))
    printer.setPageOrientation(QPageLayout.Orientation.Portrait)
    printer.setFullPage(True)
    printer.setPageMargins(QMarginsF(0, 0, 0, 0))
    printer.setDocName("Fotostation")

    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("Der Druckauftrag konnte nicht gestartet werden.")
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        page = QRectF(printer.paperRect(QPrinter.Unit.DevicePixel))
        page.moveTo(0, 0)
        # Bild so drehen, dass es zur Ausrichtung des Papiers passt
        if (sheet.width > sheet.height) != (page.width() > page.height()):
            sheet = sheet.rotate(90, expand=True)
        image = to_qimage(sheet)
        grow = s.overscan / 100 if borderless else 0
        target = page.adjusted(-page.width() * grow / 2, -page.height() * grow / 2,
                               page.width() * grow / 2, page.height() * grow / 2)
        for n in range(copies):
            if n and not printer.newPage():
                raise RuntimeError("Der Drucker hat keine weitere Seite angenommen.")
            painter.drawImage(target, image)
    finally:
        painter.end()
    return "An den Drucker übergeben. Status bitte am Drucker ablesen."


def printer_names() -> list[str]:
    return [i.printerName() for i in QPrinterInfo.availablePrinters()]
