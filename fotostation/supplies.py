"""Verbrauch mitzählen: Der CP1500 meldet keinen Füllstand (ohne Oberfläche).

Eigene Datei vorrat.json, damit ein offener Einstellungsdialog nichts überschreibt.
Gezählt werden Blätter, die an Windows übergeben wurden; es sind also Schätzwerte.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields

from . import core

TRAY_SIZE = 18
INK_SIZES = (36, 54)  # KP-108IN: 3 Kassetten zu 36, RP-108: 2 zu 54
NAMES = {"tray": "Papierfach", "ink": "Farbkassette", "total": "Papiervorrat"}
_LIMITS = {"tray": "warn_tray", "ink": "warn_ink", "total": "warn_stock"}


@dataclass
class Supplies:
    total: int = 54
    tray: int = TRAY_SIZE
    ink: int = 36
    ink_size: int = 36
    warned: list = field(default_factory=list)  # schon gemeldet

    def save(self) -> None:
        try:
            core.write_json(core.data_dir() / "vorrat.json", asdict(self))
        except OSError:
            logging.warning("vorrat.json nicht gespeichert", exc_info=True)

    def use(self, sheets: int) -> None:
        self.tray = max(0, self.tray - sheets)
        self.ink = max(0, self.ink - sheets)
        self.total = max(0, self.total - sheets)

    def refill_tray(self) -> None:
        self.tray = TRAY_SIZE
        self.total = max(self.total, TRAY_SIZE)

    def new_cassette(self, size: int) -> None:
        self.ink = self.ink_size = size

    def low(self, s: core.Settings) -> dict[str, str]:
        """Erreichte Grenzen mit Text. Grenze 0 = erst melden, wenn leer."""
        return {key: f"{NAMES[key]}: noch {getattr(self, key)}"
                for key, limit in _LIMITS.items() if getattr(self, key) <= getattr(s, limit)}

    def newly_low(self, s: core.Settings) -> list[str]:
        """Nur einmal je Unterschreitung; nach dem Auffüllen wieder scharf."""
        now = self.low(s)
        new = [text for key, text in now.items() if key not in self.warned]
        if list(now) != self.warned:
            self.warned = list(now)
            self.save()
        return new


def load(s: core.Settings) -> Supplies:
    try:
        data = json.loads((core.data_dir() / "vorrat.json").read_text(encoding="utf-8"))
        known = {f.name: f.type for f in fields(Supplies)}
        result = Supplies(**{k: v for k, v in data.items() if k in known})
        if not all(isinstance(getattr(result, k), int) for k in ("total", "tray", "ink", "ink_size")):
            raise ValueError
        return result
    except (OSError, ValueError, TypeError, AttributeError):  # erster Start: alten Zähler übernehmen
        total = s.paper_left
        return Supplies(total=total, tray=min(TRAY_SIZE, total), ink=min(36, total))
