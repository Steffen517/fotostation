"""PTP-Befehle an die Kamera über den Windows-Treiber (Windows Portable Devices).

Braucht weder digiCamControl noch das Canon-SDK. Die COM-Schnittstellen sind von
Hand deklariert (Reihenfolge wie in den Windows-SDK-Headern), damit im fertigen
Programm nichts zur Laufzeit erzeugt werden muss. Nur unter Windows importieren.
"""
from __future__ import annotations

from ctypes import (HRESULT, POINTER, Structure, Union, byref, c_long, c_ubyte, c_ulong,
                    c_ulonglong, c_ushort, c_void_p, c_wchar_p, cast, create_unicode_buffer,
                    sizeof, string_at, windll, wstring_at)

import comtypes
from comtypes import COMMETHOD, GUID, IUnknown


class PROPERTYKEY(Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_ulong)]


class _Value(Union):
    _fields_ = [("ulVal", c_ulong), ("raw", c_ubyte * (2 * sizeof(c_void_p)))]


class PROPVARIANT(Structure):
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                ("u", _Value)]


VT_UI4 = 19
_K, _U4, _U8, _VP = POINTER(PROPERTYKEY), c_ulong, c_ulonglong, c_void_p


def _m(name, *types):
    return COMMETHOD([], HRESULT, name, *[(["in"], t, f"a{i}") for i, t in enumerate(types)])


class IPropVariants(IUnknown):
    _iid_ = GUID("{89B2E422-4F1B-4316-BCEF-A44AFEA83EB3}")
    _methods_ = [_m("GetCount", POINTER(_U4)), _m("GetAt", _U4, POINTER(PROPVARIANT)),
                 _m("Add", POINTER(PROPVARIANT))]


class IValues(IUnknown):
    _iid_ = GUID("{6848F6F2-3155-4F86-B6F5-263EEEAB3143}")
    _methods_ = [
        _m("GetCount"), _m("GetAt"), _m("SetValue"), _m("GetValue"),  # nur Platzhalter
        _m("SetStringValue", _K, c_wchar_p), _m("GetStringValue", _K, POINTER(_VP)),
        _m("SetUnsignedIntegerValue", _K, _U4),
        _m("GetUnsignedIntegerValue", _K, POINTER(_U4)),
        _m("SetSignedIntegerValue"), _m("GetSignedIntegerValue"),
        _m("SetUnsignedLargeIntegerValue", _K, _U8),
        _m("GetUnsignedLargeIntegerValue", _K, POINTER(_U8)),
        _m("SetSignedLargeIntegerValue"), _m("GetSignedLargeIntegerValue"),
        _m("SetFloatValue"), _m("GetFloatValue"),
        _m("SetErrorValue"), _m("GetErrorValue", _K, POINTER(c_long)),
        _m("SetKeyValue"), _m("GetKeyValue"), _m("SetBoolValue"), _m("GetBoolValue"),
        _m("SetIUnknownValue"), _m("GetIUnknownValue"),
        _m("SetGuidValue", _K, POINTER(GUID)), _m("GetGuidValue"),
        _m("SetBufferValue", _K, POINTER(c_ubyte), _U4),
        _m("GetBufferValue", _K, POINTER(_VP), POINTER(_U4)),
        _m("SetIPortableDeviceValuesValue"), _m("GetIPortableDeviceValuesValue"),
        _m("SetPropVariants", _K, POINTER(IPropVariants)),
        _m("GetPropVariants", _K, POINTER(POINTER(IPropVariants))),
    ]


class IDevice(IUnknown):
    _iid_ = GUID("{625E2DF8-6392-4CF0-9AD1-3CFA5F17775C}")
    _methods_ = [_m("Open", c_wchar_p, POINTER(IValues)),
                 _m("SendCommand", _U4, POINTER(IValues), POINTER(POINTER(IValues))),
                 _m("Content"), _m("Capabilities"), _m("Cancel"), _m("Close")]


class IManager(IUnknown):
    _iid_ = GUID("{A1567595-4C2F-4574-A6FA-ECEF917B9A40}")
    _methods_ = [_m("GetDevices", POINTER(_VP), POINTER(_U4)), _m("RefreshDeviceList"),
                 _m("GetDeviceFriendlyName", c_wchar_p, c_wchar_p, POINTER(_U4))]


CLSID_MANAGER = "{0AF10CEC-2ECD-4B92-9581-34F6AE0637F3}"
CLSID_DEVICE = "{F7C0039A-4762-488A-B4B3-760EF9A1BA9B}"
CLSID_VALUES = "{0C15D503-D017-47CE-9016-7B3F978721CC}"
CLSID_PROPVARIANTS = "{08A99E2F-6D6D-4B80-AF5A-BAF2BCBE4CB9}"

_COMMON = "{F0422A9C-5DC8-4440-B5BD-5DF28835658A}"
_CLIENT = "{204D9F0C-2292-4080-9F42-40664E70F859}"
_MTP = "{4D545058-1A2E-4106-A357-771E0819FC56}"

_free = windll.ole32.CoTaskMemFree
_free.argtypes = [c_void_p]
_free.restype = None


def _create(clsid, interface):
    return comtypes.CoCreateInstance(GUID(clsid), interface=interface, clsctx=1)


def _key(fmtid, pid):
    return byref(PROPERTYKEY(GUID(fmtid), pid))


def _set_u4(values, fmtid, pid, number):
    values.SetUnsignedIntegerValue(_key(fmtid, pid), number)


def _get_u4(values, fmtid, pid) -> int:
    out = _U4()
    values.GetUnsignedIntegerValue(_key(fmtid, pid), byref(out))
    return out.value


def list_devices() -> list[tuple[str, str]]:
    """(Geräte-ID, Anzeigename) aller tragbaren Geräte."""
    manager = _create(CLSID_MANAGER, IManager)
    manager.RefreshDeviceList()
    count = _U4(0)
    manager.GetDevices(None, byref(count))
    if not count.value:
        return []
    ids = (c_void_p * count.value)()
    manager.GetDevices(ids, byref(count))
    result = []
    for pointer in ids[:count.value]:
        device_id = wstring_at(pointer)
        _free(pointer)
        name = ""
        try:
            length = _U4(0)
            manager.GetDeviceFriendlyName(device_id, None, byref(length))
            buffer = create_unicode_buffer(length.value + 1)
            manager.GetDeviceFriendlyName(device_id, cast(buffer, c_wchar_p), byref(length))
            name = buffer.value
        except comtypes.COMError:
            pass
        result.append((device_id, name))
    return result


def find_canon() -> str | None:
    devices = list_devices()
    for device_id, _ in devices:
        if "vid_04a9&pid_3218" in device_id.lower():  # EOS 600D
            return device_id
    for device_id, name in devices:
        if "vid_04a9" in device_id.lower() and "eos" in name.lower():
            return device_id
    return None


def _open(device_id):
    device = _create(CLSID_DEVICE, IDevice)
    client = _create(CLSID_VALUES, IValues)
    client.SetStringValue(_key(_CLIENT, 2), "Fotostation")
    for pid, number in ((3, 1), (4, 0), (5, 0), (8, 0x00020000), (9, 0xC0000000)):
        _set_u4(client, _CLIENT, pid, number)
    device.Open(device_id, client)
    return device


class Transport:
    def __init__(self, device_id: str):
        self.device_id = device_id
        self.device = _open(device_id)

    def close(self) -> None:
        if self.device is not None:
            try:
                self.device.Close()
            finally:
                self.device = None

    # ---------- Bausteine ----------
    def _command(self, pid):
        values = _create(CLSID_VALUES, IValues)
        values.SetGuidValue(_key(_COMMON, 1001), byref(GUID(_MTP)))
        _set_u4(values, _COMMON, 1002, pid)
        return values

    def _operation(self, pid, op, params):
        values = self._command(pid)
        _set_u4(values, _MTP, 1001, op)
        collection = _create(CLSID_PROPVARIANTS, IPropVariants)  # muss auch leer dabei sein
        for number in params:
            item = PROPVARIANT(vt=VT_UI4)
            item.u.ulVal = number
            collection.Add(byref(item))
        values.SetPropVariants(_key(_MTP, 1002), collection)
        return values

    def _send(self, values, device=None):
        result = POINTER(IValues)()
        (device or self.device).SendCommand(0, values, byref(result))
        status = c_long(0)
        result.GetErrorValue(_key(_COMMON, 1003), byref(status))
        if status.value < 0:
            raise OSError(f"Windows-Treiber meldet 0x{status.value & 0xFFFFFFFF:08X}")
        return result

    def _response(self, result):
        code = _get_u4(result, _MTP, 1003)
        params = []
        try:
            collection = POINTER(IPropVariants)()
            result.GetPropVariants(_key(_MTP, 1004), byref(collection))
            count = _U4(0)
            collection.GetCount(byref(count))
            for i in range(count.value):
                item = PROPVARIANT()
                collection.GetAt(i, byref(item))
                params.append(item.u.ulVal)
        except comtypes.COMError:
            pass  # viele Antworten haben keine Parameter
        return code, params

    @staticmethod
    def _context(result) -> str | None:
        pointer = c_void_p()
        try:
            result.GetStringValue(_key(_MTP, 1006), byref(pointer))
        except comtypes.COMError:
            return None
        text = wstring_at(pointer)
        _free(pointer)
        return text

    def _end(self, context, device=None):
        values = self._command(17)
        values.SetStringValue(_key(_MTP, 1006), context)
        return self._response(self._send(values, device))

    @staticmethod
    def _total(result) -> int:
        """Je nach Treiber als 64- oder 32-Bit-Wert."""
        try:
            large = c_ulonglong(0)
            result.GetUnsignedLargeIntegerValue(_key(_MTP, 1007), byref(large))
            return large.value
        except comtypes.COMError:
            return _get_u4(result, _MTP, 1007)

    # ---------- Befehle ----------
    def run(self, op, params=()):
        """Befehl ohne Daten: (Antwortcode, Antwortparameter)."""
        return self._response(self._send(self._operation(12, op, params)))

    def read(self, op, params=(), detached=False):
        """Daten von der Kamera: (Antwortcode, Bytes).

        detached: eigene Verbindung, die ohne den Abschlussbefehl geschlossen wird
        (Ausweichweg, falls der Abschluss beim Live-Bild hängen bleibt).
        """
        device = _open(self.device_id) if detached else self.device
        try:
            result = self._send(self._operation(13, op, params), device)
            context = self._context(result)
            if context is None:
                return self._response(result)[0], b""
            data = bytearray()
            code = 0x2001
            try:
                total = self._total(result)
                unknown = total == 0xFFFFFFFF  # Größe unbekannt: bis zum kurzen Block lesen
                while len(data) < total:
                    size = min(total - len(data), 1 << 20)
                    values = self._command(15)
                    values.SetStringValue(_key(_MTP, 1006), context)
                    _set_u4(values, _MTP, 1008, size)
                    buffer = (c_ubyte * size)()
                    values.SetBufferValue(_key(_MTP, 1012), buffer, size)
                    answer = self._send(values, device)
                    pointer, length = c_void_p(), _U4(0)
                    answer.GetBufferValue(_key(_MTP, 1012), byref(pointer), byref(length))
                    got = min(_get_u4(answer, _MTP, 1009), length.value)
                    data += string_at(pointer, got)
                    _free(pointer)
                    if not got or (unknown and got < size):
                        break
                if not unknown and len(data) < total:
                    raise OSError(f"Übertragung unvollständig ({len(data)} von {total} Byte)")
            finally:
                if not detached:
                    code = self._end(context)[0]  # immer abschließen
            return code, bytes(data)
        finally:
            if detached:
                device.Close()

    def write(self, op, params, data: bytes):
        """Daten an die Kamera: Antwortcode."""
        values = self._operation(14, op, params)
        values.SetUnsignedLargeIntegerValue(_key(_MTP, 1007), len(data))
        result = self._send(values)
        context = self._context(result)
        if context is None:
            return self._response(result)[0]
        try:
            values = self._command(16)
            values.SetStringValue(_key(_MTP, 1006), context)
            _set_u4(values, _MTP, 1010, len(data))
            buffer = (c_ubyte * len(data)).from_buffer_copy(data)
            values.SetBufferValue(_key(_MTP, 1012), buffer, len(data))
            self._send(values)
        finally:
            code = self._end(context)[0]
        return code


def check() -> str:
    """Selbsttest ohne Kamera: prüft die deklarierten Schnittstellen unter Windows."""
    comtypes.CoInitialize()
    values = _create(CLSID_VALUES, IValues)
    values.SetStringValue(_key(_CLIENT, 2), "Test")
    pointer = c_void_p()
    values.GetStringValue(_key(_CLIENT, 2), byref(pointer))
    assert wstring_at(pointer) == "Test"
    _free(pointer)
    values.SetUnsignedIntegerValue(_key(_CLIENT, 3), 7)
    assert _get_u4(values, _CLIENT, 3) == 7
    values.SetUnsignedLargeIntegerValue(_key(_MTP, 1007), 1 << 40)
    large = c_ulonglong(0)
    values.GetUnsignedLargeIntegerValue(_key(_MTP, 1007), byref(large))
    assert large.value == 1 << 40
    buffer = (c_ubyte * 4)(1, 2, 3, 4)
    values.SetBufferValue(_key(_MTP, 1012), buffer, 4)
    pointer, length = c_void_p(), _U4(0)
    values.GetBufferValue(_key(_MTP, 1012), byref(pointer), byref(length))
    assert string_at(pointer, length.value) == b"\x01\x02\x03\x04"
    _free(pointer)
    collection = _create(CLSID_PROPVARIANTS, IPropVariants)
    item = PROPVARIANT(vt=VT_UI4)
    item.u.ulVal = 42
    collection.Add(byref(item))
    values.SetPropVariants(_key(_MTP, 1002), collection)
    back = POINTER(IPropVariants)()
    values.GetPropVariants(_key(_MTP, 1002), byref(back))
    out = PROPVARIANT()
    back.GetAt(0, byref(out))
    assert out.u.ulVal == 42
    return f"Kamera-Schnittstelle OK, {len(list_devices())} tragbare Geräte"
