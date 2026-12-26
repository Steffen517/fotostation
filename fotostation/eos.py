"""Canon EOS direkt über USB: Live-Bild, Auslöser, ISO, Belichtung, Bild laden.

Die Befehle sind Canons PTP-Erweiterungen (Codes wie in libgphoto2). Die
Übertragung steckt in wpd.py. Alle Aufrufe laufen in einem eigenen Thread,
weil die COM-Objekte an ihren Thread gebunden sind.
"""
from __future__ import annotations

import queue
import struct
import sys
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime
from pathlib import Path

from .camera import CameraError
from .core import data_dir

OK, SESSION_NOT_OPEN, NOT_SUPPORTED, BUSY, ALREADY_OPEN, NOT_READY = (
    0x2001, 0x2003, 0x2005, 0x2019, 0x201E, 0xA102)

GET_OBJECT, OPEN_SESSION, GET_OBJECT_STD = 0x9104, 0x1002, 0x1009
RELEASE, SET_PROP, REMOTE_MODE, EVENT_MODE = 0x910F, 0x9110, 0x9114, 0x9115
GET_EVENT, TRANSFER_DONE, CAPACITY, KEEP_ON = 0x9116, 0x9117, 0x911A, 0x911D
RELEASE_ON, RELEASE_OFF, VIEWFINDER, AF_CANCEL = 0x9128, 0x9129, 0x9153, 0x9160

P_ISO, P_EV, P_SHOTS, P_DEST, P_EVF_OUT, P_EVF_MODE = 0xD103, 0xD104, 0xD11B, 0xD11C, 0xD1B0, 0xD1B1

ISO = {"Auto": 0x00, "100": 0x48, "200": 0x50, "400": 0x58, "800": 0x60,
       "1600": 0x68, "3200": 0x70, "6400": 0x78}

DIAL_HINT = "Bitte das Wahlrad an der Kamera auf P, Av, Tv oder M stellen."


def ev_text(code: int) -> str:
    """Canons Byte (Achtel, Drittel als 3 und 5) als Dezimalzahl."""
    value = code - 256 if code > 127 else code
    whole, rest = divmod(abs(value), 8)
    amount = whole + {0: 0, 3: 1 / 3, 4: 0.5, 5: 2 / 3}.get(rest, rest / 8)
    return f"{-amount if value < 0 else amount:+.3f}"


def parse_events(data: bytes):
    """Liefert (Ereigniscode, ganzer Datensatz)."""
    pos = 0
    while pos + 8 <= len(data):
        size, code = struct.unpack_from("<II", data, pos)
        if size < 8 or pos + size > len(data) or (size == 8 and code == 0):
            return
        yield code, data[pos:pos + size]
        pos += size


def viewfinder_jpeg(data: bytes) -> bytes | None:
    pos = 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack_from("<II", data, pos)
        if size < 8 or pos + size > len(data):
            return None
        body = data[pos + 8:pos + size]
        if kind in (1, 11) and body[:2] == b"\xff\xd8":
            return body
        pos += size
    return None


class Log:
    """Kamera-Protokoll zur Fehlersuche (kamera.log)."""

    def __init__(self):
        self.path = data_dir() / "kamera.log"
        self.last: dict[int, tuple] = {}

    def __call__(self, text: str) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > 1_000_000:
                self.path.replace(self.path.with_suffix(".alt.log"))
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%d.%m. %H:%M:%S.%f} {text}\n")
        except OSError:
            pass

    def operation(self, op, params, code, size, seconds) -> None:
        if op in (GET_EVENT, VIEWFINDER):  # Wiederholungen nur bei Änderungen
            state = (code, size > 8)
            if self.last.get(op) == state and seconds < 1:
                return
            self.last[op] = state
        args = ",".join(f"{p:X}" for p in params)
        self(f"Befehl {op:04X}({args}) -> {code:04X}, {size} Byte, {seconds:.2f} s")


class Session:
    """Eine geöffnete Kamera. Nur aus dem Kamera-Thread benutzen."""

    def __init__(self, transport, log, detached_live=False):
        self.t = transport
        self.log = log
        self.detached_live = detached_live
        self.values: dict[int, int] = {}
        self.allowed: dict[int, list[int]] = {}
        self.objects: list[tuple[int, str]] = []
        self.in_viewfinder = False
        self.live = False
        self.live_before = 0
        self.dest_before = None
        self.last_keep = 0.0
        self.last_capacity = 0.0
        self.fetch_failures: dict[int, int] = {}

    # ---------- Übertragung ----------
    def run(self, op, *params):
        start = time.monotonic()
        code, answer = self.t.run(op, params)
        self.log.operation(op, params, code, 0, time.monotonic() - start)
        return code, answer

    def read(self, op, *params, **kw):
        start = time.monotonic()
        code, data = self.t.read(op, params, **kw)
        self.log.operation(op, params, code, len(data), time.monotonic() - start)
        return code, data

    def events(self) -> int:
        code, data = self.read(GET_EVENT)
        count = 0
        if code != OK:
            return count
        for event, record in parse_events(data):
            count += 1
            if event == 0xC189 and len(record) >= 16:
                prop, value = struct.unpack_from("<II", record, 8)
                self.values[prop] = value
            elif event == 0xC18A and len(record) >= 20:
                prop, kind, n = struct.unpack_from("<III", record, 8)
                if kind == 3 and len(record) >= 20 + 4 * n:
                    self.allowed[prop] = list(struct.unpack_from(f"<{n}I", record, 20))
            elif event in (0xC186, 0xC181) and len(record) >= 16:
                handle = struct.unpack_from("<I", record, 8)[0]
                start = 28 if event == 0xC186 else 40
                name = record[start:].split(b"\0")[0].decode("ascii", "replace")
                self.log(f"Neues Bild {event:04X}: {name} (Handle {handle:X})")
                self.objects.append((handle, name))
        return count

    def drain(self, rounds=10) -> None:
        for _ in range(rounds):
            if not self.events():
                return

    def set_prop(self, prop, value, wait=5.0) -> None:
        if self.values.get(prop) == value:
            return
        end = time.monotonic() + wait
        while True:
            start = time.monotonic()
            code = self.t.write(SET_PROP, (), struct.pack("<III", 12, prop, value))
            self.log(f"Setze {prop:04X} = {value:X} -> {code:04X} ({time.monotonic() - start:.2f} s)")
            if code == OK:
                self.values[prop] = value
                return
            if code != BUSY or time.monotonic() > end:
                raise CameraError(f"Die Kamera lehnt die Einstellung ab (Code {code:04X}).")
            time.sleep(0.15)
            self.events()

    # ---------- Ablauf ----------
    def start(self) -> None:
        code, _ = self.run(REMOTE_MODE, 1)
        if code == SESSION_NOT_OPEN:
            self.run(OPEN_SESSION, 1)
            code, _ = self.run(REMOTE_MODE, 1)
        if code != OK:
            raise CameraError(f"Die Kamera lässt sich nicht fernsteuern (Code {code:04X}). "
                              "EOS Utility und digiCamControl schließen, Kamera aus- und einschalten.")
        self.run(EVENT_MODE, 1)
        for _ in range(10):
            if not self.events() and P_EVF_OUT in self.values:
                break
            time.sleep(0.05)
        self.dest_before = self.values.get(P_DEST)
        self.set_prop(P_DEST, 4)  # Bilder an den PC
        self.run(CAPACITY, 0x0FFFFFFF, 0x1000, 1)
        end = time.monotonic() + 3
        while not self.values.get(P_SHOTS) and time.monotonic() < end:
            self.events()
            time.sleep(0.05)

    def frame(self) -> bytes | None:
        self.events()
        # auch neu einschalten, wenn die Kamera das Live-Bild selbst beendet hat
        if not self.live or not self.values.get(P_EVF_OUT, 0) & 2:
            try:
                self.set_prop(P_EVF_MODE, 1, wait=1)
            except CameraError:
                pass
            if not self.live:
                self.live_before = self.values.get(P_EVF_OUT, 0) & ~2
            self.set_prop(P_EVF_OUT, 2, wait=1)
            self.live = True
        self.keep_on()
        kw = {"detached": True} if self.detached_live else {}
        self.in_viewfinder = True
        code, data = self.read(VIEWFINDER, 0x00200000, 0, 0, **kw)
        self.in_viewfinder = False
        if code not in (OK, NOT_READY, BUSY):
            raise CameraError(f"Kein Live-Bild (Code {code:04X}).")
        return viewfinder_jpeg(data)

    def keep_on(self) -> None:
        if time.monotonic() - self.last_keep > 10:
            self.last_keep = time.monotonic()
            self.run(KEEP_ON)

    def stop_live(self) -> None:
        if self.live:
            self.live = False
            self.set_prop(P_EVF_OUT, self.live_before, wait=2)

    def _fetch(self, handle: int) -> bytes:
        for _ in range(3):
            code, data = self.read(GET_OBJECT, handle)
            if code != OK or not data:
                code, data = self.read(GET_OBJECT_STD, handle)
            if code == OK and data:
                return data
            time.sleep(0.3)
        return b""

    def download(self, folder: Path, wait_more=True, limit=None, keep_failed=False
                 ) -> tuple[list[Path], bool]:
        """Alle angekündigten Bilder speichern und erst dann freigeben.

        Liefert die JPEG-Dateien und ob überhaupt etwas angekündigt war.
        """
        saved: list[Path] = []
        any_object = failed = False
        last = time.monotonic()
        while self.objects or (wait_more and any_object and time.monotonic() - last < 0.8):
            if limit is not None and limit <= 0:
                break
            if not self.objects:
                time.sleep(0.05)
                self.events()
                continue
            handle, name = self.objects[0]
            any_object = True
            data = self._fetch(handle)
            if data:
                jpeg = data[:2] == b"\xff\xd8"
                suffix = ".jpg" if jpeg else (Path(name).suffix.lower() or ".cr2")
                if not jpeg and suffix in (".jpg", ".jpeg"):
                    suffix = ".cr2"
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / f"eos_{datetime.now():%Y%m%d_%H%M%S_%f}{suffix}"
                target.write_bytes(data)
                if jpeg:
                    saved.append(target)
            else:
                failed = True
                tries = self.fetch_failures.get(handle, 0) + 1
                self.fetch_failures[handle] = tries
                if keep_failed and tries < 3:
                    break  # bleibt in der Kamera, nächster Versuch gleich
            self.objects.pop(0)
            if limit is not None:
                limit -= 1
            self.run(TRANSFER_DONE, handle)  # sonst blockiert die Kamera
            last = time.monotonic()
        if failed and not saved:
            raise CameraError("Das Bild konnte nicht von der Kamera geladen werden. Bitte noch einmal.")
        return saved, any_object

    def tether(self, folder: Path) -> list[Path]:
        """Ein Durchgang im Sucher-Modus: höchstens ein Bild, damit nichts hängt."""
        self.stop_live()
        self.keep_on()
        self.events()
        if self.values.get(P_SHOTS, 999) < 100 and time.monotonic() - self.last_capacity > 5:
            self.last_capacity = time.monotonic()
            self.run(CAPACITY, 0x0FFFFFFF, 0x1000, 1)  # sonst meldet die Kamera "voll"
        if not self.objects:
            return []
        saved, any_object = self.download(folder, wait_more=False, limit=1, keep_failed=True)
        if any_object and not saved and not self.objects:
            raise CameraError("Bitte die Kamera auf JPEG stellen (es kam nur eine RAW-Datei).")
        return saved

    def _press(self, *steps) -> None:
        on = []
        try:
            for stage, no_af in steps:
                on.append(stage)
                end = time.monotonic() + 3
                while True:
                    code, _ = self.run(RELEASE_ON, stage, no_af)
                    if code != BUSY or time.monotonic() > end:
                        break
                    time.sleep(0.2)
                    self.events()
                if code != OK:
                    raise CameraError(f"Die Kamera löst nicht aus (Code {code:04X}).")
        finally:
            for stage in reversed(on):
                self.run(RELEASE_OFF, stage)  # nie gedrückt lassen

    def capture(self, folder: Path) -> list[Path]:
        """Auslösen. Das erste Element ist das neue Foto, weitere kamen nebenbei an."""
        self.run(AF_CANCEL)
        self.drain()
        earlier, _ = self.download(folder, wait_more=False)  # vorher an der Kamera ausgelöst

        def release():
            end = time.monotonic() + 5
            while True:
                code, answer = self.run(RELEASE)
                if code != BUSY or time.monotonic() > end:
                    return code, answer
                time.sleep(0.2)
                self.events()

        code, answer = release()
        if code == BUSY and self.live:
            self.stop_live()
            code, answer = release()
        if code == NOT_SUPPORTED:
            self._press((1, 0), (2, 0))
        elif code != OK:
            raise CameraError(f"Die Kamera löst nicht aus (Code {code:04X}).")
        elif answer and answer[0] == 1:  # nicht scharf: trotzdem auslösen
            self.log("Kein Fokus, löse ohne Autofokus aus")
            self._press((3, 1))
        elif answer and answer[0]:
            raise CameraError(f"Die Kamera löst nicht aus (Antwort {answer[0]:X}). "
                              "Speicher, Objektiv und Akku prüfen.")
        end = time.monotonic() + 30
        while not self.objects and time.monotonic() < end:
            self.events()
            if not self.objects:
                time.sleep(0.05)
        paths, any_object = self.download(folder)
        if paths:
            return paths + earlier
        if any_object:
            raise CameraError("Bitte die Kamera auf JPEG stellen (es kam nur eine RAW-Datei).")
        raise CameraError("Nach dem Auslösen ist kein Bild angekommen.")

    def close(self, lost=False) -> None:
        steps = [] if lost else [self.stop_live]
        if self.dest_before is not None and not lost:
            steps.append(lambda: self.set_prop(P_DEST, self.dest_before, wait=1))
        if not lost:
            steps += [lambda: self.run(EVENT_MODE, 0), lambda: self.run(REMOTE_MODE, 0)]
        steps.append(self.t.close)
        for step in steps:
            try:
                step()
            except Exception as e:
                self.log(f"Beim Trennen: {e}")


class Worker:
    """Ein Thread, der nacheinander alle Kamera-Aufträge ausführt."""

    def __init__(self, init):
        self.session: Session | None = None  # gehört allein diesem Thread
        self.abandoned = False
        self.jobs: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._loop, args=(init,), daemon=True)
        self.thread.start()

    def _loop(self, init):
        done = init()
        try:
            while True:
                job = self.jobs.get()
                if job is None:
                    return
                fn, future = job
                try:
                    future.set_result(fn())
                except BaseException as e:
                    future.set_exception(e)
        finally:
            done()

    def submit(self, fn) -> Future:
        future: Future = Future()
        self.jobs.put((fn, future))
        return future


def _windows_transport():
    from . import wpd
    device = wpd.find_canon()
    return wpd.Transport(device) if device else None


def _init_com():
    if sys.platform != "win32":
        return lambda: None
    import comtypes
    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    return comtypes.CoUninitialize


class EosCamera:
    name = "EOS direkt über USB"
    has_shutter = True
    has_controls = True

    def __init__(self, transport_factory=None):
        if transport_factory is None and sys.platform == "win32":
            import comtypes  # noqa: F401  erster Import im Hauptthread
        self.factory = transport_factory or _windows_transport
        self.folder = data_dir() / "eingang"
        self.log = Log()
        self._problem = self._notice = ""
        self._notice_until = 0.0
        self.incoming: list[Path] = []  # an der Kamera ausgelöste Bilder
        self.detached_live = False
        self.closed = False
        self._retry_at = 0.0
        self._worker: Worker | None = None
        self._guard = threading.Lock()

    @property
    def problem(self) -> str:
        """Verbindungsproblem, sonst ein noch frischer Hinweis zum letzten Bild."""
        if self._problem:
            return self._problem
        return self._notice if time.monotonic() < self._notice_until else ""

    @problem.setter
    def problem(self, text: str) -> None:
        self._problem = text

    # ---------- Kamera-Thread ----------
    def _call(self, fn, timeout=20):
        """fn(worker) im Kamera-Thread ausführen."""
        with self._guard:
            if self.closed:
                raise CameraError("Die Kamera wurde getrennt.")
            if self._worker is None:
                self._worker = Worker(_init_com)
            worker = self._worker
            future = worker.submit(lambda: fn(worker))
        try:
            return future.result(timeout)
        except FutureTimeout:
            self.log("Zeitüberschreitung: Kamera antwortet nicht")
            if worker.session and worker.session.in_viewfinder:
                self.detached_live = True  # Ausweichweg für das Live-Bild
            self._abandon(worker)
            self.problem = "Die Kamera antwortet nicht. Bitte aus- und wieder einschalten."
            raise CameraError(self.problem) from None

    def _abandon(self, worker) -> None:
        """Thread aufgeben: er räumt selbst auf, sobald er wieder frei ist."""
        with self._guard:
            worker.abandoned = True
            if self._worker is worker:
                self._worker = None
        worker.submit(lambda: self._disconnect(worker))
        worker.jobs.put(None)

    def _disconnect(self, worker) -> None:
        session, worker.session = worker.session, None
        if session:
            try:
                self.incoming += session.download(self.folder, wait_more=False)[0]
            except Exception as e:
                self.log(f"Beim Trennen: {e}")
            session.close()

    def _connect(self, worker) -> Session:
        if worker.session:
            return worker.session
        if time.monotonic() < self._retry_at:
            raise CameraError(self.problem or "Keine Kamera verbunden.")
        self._retry_at = time.monotonic() + 2
        session = None
        try:
            if sys.platform != "win32" and self.factory is _windows_transport:
                raise CameraError("Die direkte Kamerasteuerung gibt es nur unter Windows.")
            transport = self.factory()
            if transport is None:
                raise CameraError("Keine Kamera gefunden. USB-Kabel prüfen und Kamera einschalten.")
            session = Session(transport, self.log, self.detached_live)
            session.start()
        except Exception as e:
            self.log(f"Verbinden fehlgeschlagen: {e!r}")
            if session:
                session.close()
            self.problem = (str(e) if isinstance(e, CameraError)
                            else f"Kamera-Verbindung fehlgeschlagen: {e}")
            raise CameraError(self.problem) from e
        worker.session = session
        self.log("Kamera verbunden")
        return session

    def _use(self, fn, timeout=20):
        """Verbinden (mit eigener, langer Frist), ausführen, bei Störungen trennen."""
        self._call(self._connect, 30)

        def work(worker):
            session = self._connect(worker)
            try:
                result = fn(session)
            except CameraError:
                raise  # Kamera antwortet, lehnt nur ab
            except Exception as e:
                self.log(f"Verbindung verloren: {e!r}")
                worker.session = None
                session.close(lost=True)
                self.problem = "Verbindung zur Kamera verloren. USB-Kabel und Akku prüfen."
                raise CameraError(self.problem) from e
            self.problem = ""
            return result

        return self._call(work, timeout)

    # ---------- Schnittstelle zum Programm ----------
    def status(self) -> str:
        try:
            self._call(self._connect, 30)
        except CameraError:
            return "Keine EOS verbunden"
        return "EOS verbunden"

    def live_frame(self) -> bytes | None:
        def frame(s):
            data = s.frame()
            if s.objects:  # Auslöser an der Kamera gedrückt
                self.incoming += s.download(self.folder)[0]
            return data

        try:
            return self._use(frame, 10)
        except CameraError as e:
            self.problem = str(e)
            return None

    def idle(self) -> None:
        """Außerhalb des Live-Bilds: Kamera wach halten, ihre Bilder abholen."""
        def work(worker):
            session = worker.session
            if session:
                session.keep_on()
                session.events()
                if session.objects:
                    self.incoming += session.download(self.folder)[0]

        try:
            self._call(work)
        except Exception as e:
            self.log(f"Wachhalten: {e}")

    def tether(self) -> None:
        """Vom Programm regelmäßig aufgerufen, solange an der Kamera fotografiert wird."""
        def work(s):
            try:
                saved = s.tether(self.folder)
            except CameraError as e:  # Verbindung steht, nur dieses Bild nicht
                self._notice, self._notice_until = str(e), time.monotonic() + 15
                return
            if saved:
                self.incoming += saved
                self._notice = ""

        try:
            self._use(work)
        except CameraError as e:
            self.problem = str(e)

    def stop_live(self) -> None:
        try:
            self._call(lambda w: w.session and w.session.stop_live(), 10)
        except Exception as e:
            self.log(f"Live-Bild beenden: {e}")

    def poll(self) -> Path | None:
        return self.incoming.pop(0) if self.incoming else None

    def capture(self) -> Path:
        def shoot(s):
            paths = s.capture(self.folder)
            self.incoming += paths[1:]
            worker = self._worker
            if worker is None or worker.session is not s:  # niemand wartet mehr
                self.incoming.append(paths[0])
            return paths[0]

        self._retry_at = 0
        return self._use(shoot, 60)

    def options(self, what: str) -> list[str]:
        def get(s):
            s.events()
            allowed = s.allowed.get(P_EV if what == "exposurecompensation" else P_ISO)
            if not allowed:
                raise CameraError(DIAL_HINT)
            if what == "exposurecompensation":
                return [ev_text(v) for v in allowed]
            return [name for name, code in ISO.items() if code in allowed]

        return self._use(get)

    def set_value(self, what: str, value: str) -> None:
        def put(s):
            s.events()
            prop = P_EV if what == "exposurecompensation" else P_ISO
            allowed = s.allowed.get(prop)
            if allowed is not None and not allowed:
                raise CameraError(DIAL_HINT)
            if prop == P_ISO:
                code = ISO[value]
            else:
                code = next((v for v in allowed or [] if ev_text(v) == value), None)
                if code is None:
                    raise CameraError(DIAL_HINT)
            if allowed and code not in allowed:
                raise CameraError(f"ISO {value} ist bei dieser Kameraeinstellung nicht möglich.")
            s.set_prop(prop, code)

        self._use(put)

    def close(self) -> None:
        with self._guard:
            worker = self._worker
            if self.closed or worker is None:
                self.closed = True
                return
            self.closed = True
            self._worker = None
            future = worker.submit(lambda: self._disconnect(worker))
            worker.jobs.put(None)
        try:
            future.result(4)
        except Exception as e:
            self.log(f"Beim Beenden: {e!r}")
