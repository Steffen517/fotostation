"""Blick in die Windows-Warteschlange: Windows meldet Fehler erst nach dem Übergeben."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

PRINTER_FLAGS = {0x2: "Fehler", 0x8: "Papierstau", 0x10: "Papier leer", 0x40: "Papierproblem",
                 0x80: "Drucker offline", 0x1000: "nicht verfügbar", 0x40000: "Farbe leer",
                 0x100000: "Eingriff am Drucker nötig", 0x400000: "Klappe offen"}
JOB_FLAGS = {0x2: "Fehler", 0x20: "Drucker offline", 0x40: "Papier leer", 0x200: "Auftrag blockiert",
             0x400: "Eingriff am Drucker nötig"}


def describe(printer_status: int, job_status: list[int]) -> str:
    """Leer, wenn nichts Auffälliges gemeldet wird."""
    found = [text for bit, text in PRINTER_FLAGS.items() if printer_status & bit]
    for status in job_status:
        found += [text for bit, text in JOB_FLAGS.items() if status & bit]
    return ", ".join(dict.fromkeys(found))


class _Job(ctypes.Structure):  # JOB_INFO_1W
    _fields_ = [("JobId", wintypes.DWORD)] + [(n, wintypes.LPWSTR) for n in (
        "pPrinterName", "pMachineName", "pUserName", "pDocument", "pDatatype", "pStatus")] + [
        (n, wintypes.DWORD) for n in ("Status", "Priority", "Position", "TotalPages", "PagesPrinted")
    ] + [("Submitted", wintypes.WORD * 8)]


def read(name: str) -> tuple[int, list[int]] | None:
    """(Druckerzustand, Zustände der eigenen Aufträge); None, wenn nicht lesbar."""
    if sys.platform != "win32":
        return None
    spooler = ctypes.WinDLL("winspool.drv", use_last_error=True)
    dword, pointer = wintypes.DWORD, ctypes.POINTER
    spooler.OpenPrinterW.argtypes = [wintypes.LPWSTR, pointer(wintypes.HANDLE), ctypes.c_void_p]
    spooler.ClosePrinter.argtypes = [wintypes.HANDLE]
    spooler.GetPrinterW.argtypes = [wintypes.HANDLE, dword, ctypes.c_void_p, dword, pointer(dword)]
    spooler.EnumJobsW.argtypes = [wintypes.HANDLE, dword, dword, dword, ctypes.c_void_p, dword,
                                  pointer(dword), pointer(dword)]
    handle = wintypes.HANDLE()
    if not spooler.OpenPrinterW(name, ctypes.byref(handle), None):
        return None
    try:
        needed, count, status = dword(), dword(), dword()
        spooler.GetPrinterW(handle, 6, ctypes.byref(status), ctypes.sizeof(status), ctypes.byref(needed))
        spooler.EnumJobsW(handle, 0, 100, 1, None, 0, ctypes.byref(needed), ctypes.byref(count))
        if not needed.value:
            return status.value, []
        buffer = ctypes.create_string_buffer(needed.value)
        if not spooler.EnumJobsW(handle, 0, 100, 1, buffer, needed.value, ctypes.byref(needed),
                                 ctypes.byref(count)):
            return None
        jobs = (_Job * count.value).from_buffer(buffer)
        return status.value, [j.Status for j in jobs if (j.pDocument or "").startswith("Fotostation")]
    finally:
        spooler.ClosePrinter(handle)
