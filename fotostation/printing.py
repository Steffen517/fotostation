"""Druck auf dem SELPHY CP1500 über den Windows-Drucker; im Testmodus als PNG."""
from __future__ import annotations

import platform
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import QMarginsF, QPointF, qVersion
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

from .core import FORMATS, Settings, _font, data_dir, print_pixels

RESTART = " Danach die Fotostation neu starten."
HELP = ("Hilfe bei Windows 11: Die Drucker-Firmware auf Version 1.0.7.0 oder neuer bringen, "
        "den Drucker in Windows entfernen und neu hinzufügen. Das haben Nutzer berichtet, "
        "von Canon bestätigt ist es nicht." + RESTART)
NOT_BORDERLESS = ("Der Druckertreiber steht anscheinend nicht auf randlos. In den Einstellungen "
                  "„Druckeinstellungen öffnen“ und randlos wählen.")


class PrintError(RuntimeError):
    """handed: Blätter, die trotz Fehler schon an den Drucker gingen."""

    def __init__(self, message: str, handed: int = 0):
        super().__init__(message)
        self.handed = handed


def to_qimage(im: Image.Image) -> QImage:
    rgb = im.convert("RGB")
    data = rgb.tobytes()
    return QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888).copy()


def paper_mm(fmt: str) -> tuple[float, float]:
    _, w, h = FORMATS[fmt]
    return min(w, h), max(w, h)


def printer_names() -> list[str]:
    # nur die Namen: availablePrinters() öffnet jeden Drucker und kann lange hängen
    return list(QPrinterInfo.availablePrinterNames())


def find_printer(name: str) -> QPrinterInfo | None:
    names = printer_names()
    if name:
        return QPrinterInfo.printerInfo(name) if name in names else None
    found = [QPrinterInfo.printerInfo(n) for n in names if "CP1500" in n.upper()]
    ready = [i for i in found if i.state() != QPrinter.PrinterState.Error]
    return (ready or found or [None])[0]


def find_page_size(info: QPrinterInfo, fmt: str) -> QPageSize | None:
    """Papierformat nach Millimetern suchen (±2 mm); ein randloser Eintrag geht vor."""
    want = paper_mm(fmt)
    best = None
    for size in info.supportedPageSizes():
        mm = size.size(QPageSize.Unit.Millimeter)
        have = sorted((mm.width(), mm.height()))
        diff = max(abs(have[0] - want[0]), abs(have[1] - want[1]))
        name = size.name().lower()
        rank = (not ("borderless" in name or "randlos" in name), diff)
        if diff <= 2 and (best is None or rank < best[0]):
            best = (rank, size)
    return best[1] if best else None


def check_printer(s: Settings, fmt: str) -> str:
    """Leer, wenn alles passt; sonst eine Erklärung."""
    info = find_printer(s.printer)
    if info is None:
        others = [n for n in printer_names() if "CP1500" in n.upper()]
        hint = f" Gefunden wurde: {', '.join(others)}." if s.printer and others else ""
        return "Kein SELPHY CP1500 gefunden. Drucker anschließen oder in den Einstellungen wählen." + hint
    modes = info.supportedColorModes()
    if modes and QPrinter.ColorMode.Color not in modes:
        return "Windows bietet für diesen Drucker nur Graustufen an. " + HELP
    if find_page_size(info, fmt) is None:
        w, h = paper_mm(fmt)
        return f"Der Drucker bietet das Format {w:g} × {h:g} mm nicht an. " + HELP
    return ""


def configure(printer: QPrinter, size: QPageSize) -> None:
    printer.setColorMode(QPrinter.ColorMode.Color)
    printer.setPageSize(size)
    printer.setPageOrientation(QPageLayout.Orientation.Portrait)
    printer.setFullPage(True)
    printer.setPageMargins(QMarginsF(0, 0, 0, 0))
    printer.setCopyCount(1)  # sonst gälte die Voreinstellung des Treibers zusätzlich


def hard_margin(printer: QPrinter) -> float:
    """Größter Rand in mm, den der Treiber nicht bedrucken will."""
    layout = printer.pageLayout()
    layout.setUnits(QPageLayout.Unit.Millimeter)
    m = layout.minimumMargins()
    return max(m.left(), m.top(), m.right(), m.bottom())


def draw_pages(printer: QPrinter, sheet: Image.Image, copies: int, grow: float) -> None:
    painter = QPainter()
    if not painter.begin(printer):
        raise PrintError("Der Druckauftrag konnte nicht gestartet werden.")
    done = 0
    try:
        width, height = printer.width(), printer.height()  # Gerätepixel, ganzes Blatt
        # Bild so drehen, dass es zur Ausrichtung des Papiers passt
        if (sheet.width > sheet.height) != (width > height):
            sheet = sheet.rotate(90, expand=True)
        size = (round(width * (1 + grow)), round(height * (1 + grow)))
        image = to_qimage(sheet.resize(size, Image.Resampling.LANCZOS))  # Windows skaliert grob
        corner = QPointF(round((width - size[0]) / 2), round((height - size[1]) / 2))
        for n in range(copies):
            if n and not printer.newPage():
                raise PrintError("Der Drucker hat keine weitere Seite angenommen.", done)
            painter.drawImage(corner, image)
            done += 1
    finally:
        painter.end()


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
        raise PrintError(problem)
    info = find_printer(s.printer)
    printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
    configure(printer, find_page_size(info, fmt))
    printer.setDocName("Fotostation")
    warn = borderless and hard_margin(printer) > 0.5
    draw_pages(printer, sheet, copies, s.overscan / 100 if borderless else 0)
    return "An den Drucker übergeben." + (" " + NOT_BORDERLESS if warn else "")


def test_page() -> Image.Image:
    """Ein Blatt, das Rand, Maßstab, Drehung und Farbe zeigt."""
    w, h = print_pixels("quer")
    page = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(page)
    mm = w / 148
    d.rectangle((0, 0, w - 1, h - 1), outline="black", width=3)
    for i in range(11):  # Lineale ab jeder Kante, ein Strich je mm
        for x in (i * mm, w - 1 - i * mm):
            d.line((x, h / 2 - 40, x, h / 2 + (60 if i % 5 == 0 else 40)), fill="black", width=2)
        for y in (i * mm, h - 1 - i * mm):
            d.line((w / 2 - 40, y, w / 2 + (60 if i % 5 == 0 else 40), y), fill="black", width=2)
    side = 50 * mm
    d.rectangle((w / 2 - side / 2, h / 2 - side / 2, w / 2 + side / 2, h / 2 + side / 2),
                outline="black", width=3)
    for i, color in enumerate(("cyan", "magenta", "yellow", "red", "green", "blue", "black", "gray")):
        d.rectangle((150 + i * 180, h - 260, 150 + i * 180 + 150, h - 160), fill=color)
    d.text((w / 2, 200), "OBEN", fill="black", font=_font(90), anchor="mm")
    d.text((w / 2, h / 2), "Quadrat: 50 mm", fill="black", font=_font(40), anchor="mm")
    return page


def report(s: Settings) -> str:
    """Was Windows über die Drucker meldet. Druckt nichts."""
    lines = [f"Fotostation Druckerbericht, {datetime.now():%d.%m.%Y %H:%M}",
             f"Windows/System: {platform.platform()}, Qt {qVersion()}",
             f"Gewählt: {s.printer or 'automatisch'}, Vergrößerung {s.overscan} %",
             "Alle Drucker: " + (", ".join(printer_names()) or "keine")]
    wanted = [n for n in printer_names() if "CP1500" in n.upper() or n == s.printer]
    for name in wanted:
        info = QPrinterInfo.printerInfo(name)
        printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
        lines += ["", f"== {name} ==", f"Treiber: {info.makeAndModel()}", f"Zustand: {info.state().name}",
                  f"Auflösungen: {info.supportedResolutions()}",
                  f"Farbmodi: {[m.name for m in info.supportedColorModes()]}",
                  f"Kopien voreingestellt: {printer.copyCount()}"]
        for size in info.supportedPageSizes():
            configure(printer, size)
            mm = size.size(QPageSize.Unit.Millimeter)
            lines.append(f"  {size.name()} [{size.windowsId()}] {mm.width():g}x{mm.height():g} mm, "
                         f"{printer.resolution()} dpi, Blatt {printer.width()}x{printer.height()} px, "
                         f"Mindestrand {hard_margin(printer):.1f} mm")
    return "\n".join(lines) + "\n"
