"""Einstellungen, Zuschnitt, Bildbearbeitung und Archiv (ohne Oberfläche)."""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

DPI = 300
FORMATS = {  # Schlüssel: (Bezeichnung, Breite mm, Höhe mm)
    "quer": ("Postkarte quer", 148, 100),
    "hoch": ("Postkarte hoch", 100, 148),
    "karte": ("Scheckkarte", 86, 54),
    "quad": ("Quadrat", 50, 50),
}
STYLES = {"orig": "Original", "warm": "Warm", "sw": "Schwarzweiß", "kraft": "Kräftig"}
LAYOUTS = {"voll": "Randlos", "rand": "Mit weißem Rand", "text": "Mit Schriftzug"}
MAIL_SIZES = {"klein": 1280, "mittel": 2400, "orig": None}


def data_dir() -> Path:
    env = os.environ.get("FOTOSTATION_DATA")
    if env:
        base = Path(env)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Fotostation"
    else:
        base = Path.home() / ".fotostation"
    base.mkdir(parents=True, exist_ok=True)
    return base


@dataclass
class Settings:
    sender_name: str = ""
    sender_email: str = ""
    provider: str = "GMX"
    smtp_host: str = "mail.gmx.net"
    smtp_port: int = 587
    smtp_security: str = "starttls"  # starttls | ssl
    smtp_user: str = ""
    camera: str = "test"  # test | eos | ordner | digicam
    watch_folder: str = ""
    digicam_url: str = "http://127.0.0.1:5513"
    archive_folder: str = ""
    printer: str = ""
    test_mode: bool = True  # nichts wird wirklich gedruckt oder versendet
    overscan: float = 1.5  # Prozent Vergrößerung beim randlosen Druck
    paper_left: int = 54
    subject: str = "Dein Foto"
    mail_text: str = "Hallo,\n\nanbei dein Foto. Viel Freude damit!\n\nViele Grüße"
    caption: str = ""
    capture_mode: str = "pc"  # pc (Live-Bild) | kamera (durch den Sucher)
    guest_screen: bool = False  # Gästebildschirm auf dem zweiten Monitor
    guest_print: bool = True
    guest_mail: bool = True
    guest_live: bool = True  # Live-Bild auf dem Gästebildschirm (nur beim Fotografieren am PC)
    guest_live_mirror: bool = True  # wie im Spiegel
    guest_shoot: bool = True  # Gäste lösen selbst aus
    guest_poster: str = ""  # eigenes Startbild; leer = mitgeliefertes
    guest_title: str = ""  # Name des Anlasses auf Startbild und Collage
    guest_max_order: int = 0  # Abzüge je Bestellung, 0 = ohne Grenze
    guest_max_photo: int = 0  # Abzüge je Foto, 0 = ohne Grenze
    guest_pin: str = ""
    warn_tray: int = 4  # 0 = erst melden, wenn leer
    warn_ink: int = 6
    warn_stock: int = 20
    whatsapp_on: bool = False
    whatsapp_phone: str = ""
    alert_mail: bool = False

    def archive_path(self) -> Path:
        if self.archive_folder:
            return Path(self.archive_folder)
        return Path.home() / "Pictures" / "Fotostation"


def load_settings() -> Settings:
    path = data_dir() / "settings.json"
    if not path.exists():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        defaults = Settings()
        known = {f.name for f in fields(Settings)}
        values = {k: v for k, v in raw.items()
                  if k in known and isinstance(v, type(getattr(defaults, k)))}
        if "digicam_url" in values:
            values["digicam_url"] = values["digicam_url"].replace("//localhost", "//127.0.0.1")
        return Settings(**values)
    except (OSError, ValueError, AttributeError):
        shutil.copy(path, path.with_suffix(".bak"))
        return Settings()


def write_json(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def save_settings(s: Settings) -> None:
    write_json(data_dir() / "settings.json", asdict(s))


@dataclass
class Crop:
    format: str = "quer"
    zoom: float = 1.0
    angle: float = 0.0  # Grad, positiv = im Uhrzeigersinn
    cx: float = 0.5  # Mittelpunkt, 0..1
    cy: float = 0.5
    style: str = "orig"


def straighten_scale(w: int, h: int, angle: float) -> float:
    """Vergrößerung, damit beim Drehen keine leeren Ecken sichtbar werden."""
    a = math.radians(abs(angle))
    return math.cos(a) + max(w / h, h / w) * math.sin(a)


def crop_window(c: Crop, w: int, h: int) -> tuple[float, float, float, float]:
    """Ausschnitt (links, oben, Breite, Höhe) im Bild; begrenzt auf das Bild."""
    _, mw, mh = FORMATS[c.format]
    ratio = mw / mh
    cw, ch = (w, w / ratio) if w / h < ratio else (h * ratio, h)
    cw, ch = cw / c.zoom, ch / c.zoom
    cx = min(max(c.cx * w, cw / 2), w - cw / 2)
    cy = min(max(c.cy * h, ch / 2), h - ch / 2)
    return cx - cw / 2, cy - ch / 2, cw, ch


def load_image(path: Path) -> Image.Image:
    """Lädt ein Foto, dreht nach EXIF und wandelt in sRGB."""
    with Image.open(path) as im:
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if icc:
            try:
                import io
                from PIL import ImageCms
                im = ImageCms.profileToProfile(
                    im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                    ImageCms.createProfile("sRGB"), outputMode="RGB")
            except Exception:
                pass  # ohne Farbverwaltung weitermachen
        return im.convert("RGB")


def apply_style(im: Image.Image, style: str) -> Image.Image:
    if style == "sw":
        return ImageEnhance.Contrast(ImageOps.grayscale(im)).enhance(1.08).convert("RGB")
    if style == "warm":
        r, g, b = im.split()
        r = r.point(lambda v: min(255, int(v * 1.07 + 4)))
        b = b.point(lambda v: int(v * 0.90))
        return ImageEnhance.Color(Image.merge("RGB", (r, g, b))).enhance(1.08)
    if style == "kraft":
        return ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(1.4)).enhance(1.06)
    return im


def straighten(im: Image.Image, angle: float) -> Image.Image:
    """Dreht und vergrößert; Bildgröße bleibt gleich."""
    if not angle:
        return im
    w, h = im.size
    k = straighten_scale(w, h, angle)
    turned = im.rotate(-angle, resample=Image.Resampling.BICUBIC)
    box = (w / 2 - w / k / 2, h / 2 - h / k / 2, w / 2 + w / k / 2, h / 2 + h / k / 2)
    return turned.resize((w, h), Image.Resampling.LANCZOS, box=box)


def cut(im: Image.Image, c: Crop) -> Image.Image:
    """Endgültiger Ausschnitt in voller Auflösung; das Original bleibt unverändert."""
    base = straighten(im, c.angle)
    x, y, w, h = crop_window(c, *base.size)
    out = base.crop((round(x), round(y), round(x + w), round(y + h)))
    return apply_style(out, c.style)


def print_pixels(fmt: str) -> tuple[int, int]:
    _, w, h = FORMATS[fmt]
    return round(w / 25.4 * DPI), round(h / 25.4 * DPI)


def _font(size: int):
    for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def render_sheet(photo: Image.Image, fmt: str, layout: str, caption: str) -> Image.Image:
    """Das Druckblatt in 300 dpi."""
    size = print_pixels(fmt)
    lanczos = Image.Resampling.LANCZOS
    if layout == "voll":
        return ImageOps.fit(photo, size, lanczos)
    w, h = size
    border = round(min(w, h) * 0.05)
    foot = round(h * 0.11) if layout == "text" and caption.strip() else 0
    sheet = Image.new("RGB", size, "white")
    inner = (w - 2 * border, h - 2 * border - foot)
    sheet.paste(ImageOps.fit(photo, inner, lanczos), (border, border))
    if foot:
        draw = ImageDraw.Draw(sheet)
        px = round(foot * 0.55)
        font = _font(px)
        while px > 14 and draw.textlength(caption, font=font) > inner[0]:
            px -= 2
            font = _font(px)
        draw.text((w / 2, h - border - foot / 2), caption, fill="#17181c", font=font, anchor="mm")
    return sheet


def make_collage(images: list, title: str, date: str) -> Image.Image:
    """Serie für Gäste: ein großes und zwei kleine Fotos auf einer Postkarte quer."""
    w, h = print_pixels("quer")
    margin, foot = round(w * 0.028), round(w * 0.085)
    inner = h - 2 * margin - foot
    big = round((w - 3 * margin) * 0.62)
    small, half = w - 3 * margin - big, (inner - margin) // 2
    page = Image.new("RGB", (w, h), "white")
    places = ((margin, margin, big, inner), (2 * margin + big, margin, small, half),
              (2 * margin + big, 2 * margin + half, small, inner - margin - half))
    for image, (x, y, bw, bh) in zip(images, places):
        page.paste(ImageOps.fit(image.convert("RGB"), (bw, bh), Image.Resampling.LANCZOS), (x, y))
    draw = ImageDraw.Draw(page)
    bold = Path(__file__).parent / "assets" / "Manrope-SemiBold.ttf"
    size = w // 42
    font = ImageFont.truetype(str(bold), size) if bold.exists() else _font(size)
    y = h - foot // 2 - margin // 4

    def spaced(x, text, color, gap):
        for char in text:
            draw.text((x, y), char, fill=color, font=font, anchor="lm")
            x += draw.textlength(char, font=font) + gap

    def width(text, gap):
        return sum(draw.textlength(c, font=font) + gap for c in text) - gap

    gap = size * 0.18
    date_x = w - margin - width(date, gap)
    spaced(date_x, date, "#777777", gap)
    text, gap = title.upper(), size * 0.32
    while text and margin + width(text, gap) > date_x - margin:
        text = text[:-1]
    spaced(margin, text, "#141414", gap)
    return page


def on_postcard(sheet: Image.Image) -> Image.Image:
    """Kleines Format in echter Größe mit Schnittmarken auf eine Postkarte setzen."""
    page = Image.new("RGB", print_pixels("quer"), "white")
    w, h = sheet.size
    x, y = (page.width - w) // 2, (page.height - h) // 2
    page.paste(sheet, (x, y))
    d = ImageDraw.Draw(page)
    for px, sx in ((x, -1), (x + w, 1)):
        for py, sy in ((y, -1), (y + h, 1)):
            d.line([(px + sx * 8, py), (px + sx * 60, py)], fill="black", width=2)
            d.line([(px, py + sy * 8), (px, py + sy * 60)], fill="black", width=2)
    return page


def make_sheet(result: Image.Image, fmt: str, layout: str, caption: str,
               marks: bool) -> tuple[Image.Image, str, bool]:
    """Druckblatt, Papierformat und ob randlos gedruckt wird."""
    sheet = render_sheet(result, fmt, layout, caption)
    # ein Quadrat-Papier meldet Windows nicht: es geht nur mit Schnittmarken auf die Postkarte
    if fmt == "quad" or (fmt == "karte" and marks):
        return on_postcard(sheet), "quer", False
    return sheet, fmt, True


def mail_image(photo: Image.Image, size_key: str) -> Image.Image:
    limit = MAIL_SIZES[size_key]
    if not limit or max(photo.size) <= limit:
        return photo
    out = photo.copy()
    out.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    return out


def removable_drives() -> list[str]:
    """Eingesteckte Wechseldatenträger (nur Windows)."""
    if sys.platform != "win32":
        return []
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    roots = [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]
    # 2 = Wechseldatenträger; leere Kartenleser gibt es nicht als Pfad
    return [r for r in roots if ctypes.windll.kernel32.GetDriveTypeW(r) == 2 and os.path.exists(r)]


def save_for_printer(folder: Path, sheets) -> int:
    """Druckblätter als JPEG ablegen, die der SELPHY direkt vom Stick drucken kann."""
    now = datetime.now()
    stamp, taken = f"{now:%Y%m%d-%H%M%S}", f"{now:%Y:%m:%d %H:%M:%S}"
    count = 0
    for count, sheet in enumerate(sheets, 1):
        path = folder / f"FOTO_{stamp}_{count:02d}.jpg"
        # der SELPHY erwartet Exif-JPEGs, sonst zeigt er beim Stick nur ein Fragezeichen
        exif = Image.Exif()
        exif.update({0x010F: "Fotostation", 0x0110: "Fotostation", 0x0112: 1, 0x0132: taken})
        exif.get_ifd(0x8769).update({0x9000: b"0220", 0x9003: taken, 0xA001: 1,
                                     0xA002: sheet.width, 0xA003: sheet.height})
        sheet.convert("RGB").save(path, quality=95, dpi=(300, 300), exif=exif)
    return count


def new_job_folder(s: Settings) -> Path:
    now = datetime.now()
    base = s.archive_path() / now.strftime("%Y-%m-%d")
    folder = base / now.strftime("%H-%M-%S")
    n = 2
    while folder.exists():
        folder = base / f"{now:%H-%M-%S}_{n}"
        n += 1
    folder.mkdir(parents=True)
    return folder


def archive_original(s: Settings, source: Path) -> Path:
    target = new_job_folder(s) / ("original" + source.suffix.lower())
    shutil.copyfile(source, target)
    return target


def make_test_photo(path: Path, number: int = 1) -> Path:
    """Beispielbild für den Testmodus."""
    w, h = 2400, 1600
    im = Image.new("RGB", (w, h), "#f2957a")
    d = ImageDraw.Draw(im)
    d.ellipse((520, 160, 1920, 1560), fill="#f9b48c")
    d.ellipse((750, 390, 1690, 1330), fill="#fdd3a0")
    d.pieslice((-600, 1000, 1700, 2500), 180, 360, fill="#2f6f73")
    d.pieslice((700, 1080, 3200, 2500), 180, 360, fill="#1f5054")
    for x, shirt, skin in ((640, "#f4c21f", "#eda983"), (1200, "#f7f4ee", "#a56a49"),
                           (1760, "#c23a5c", "#f5bd9b")):
        d.rounded_rectangle((x - 290, 1120, x + 290, 1900), 260, fill=shirt)
        d.ellipse((x - 180, 620, x + 180, 1060), fill=skin)
        d.pieslice((x - 195, 590, x + 195, 940), 180, 360, fill="#33201d")
        for eye in (-70, 70):
            d.ellipse((x + eye - 17, 830, x + eye + 17, 864), fill="#1f1416")
        d.pieslice((x - 80, 860, x + 80, 990), 0, 180, fill="white")
    d.text((60, 50), f"Testbild {number}", fill="#17181c", font=_font(70))
    im.save(path, quality=92)
    return path
