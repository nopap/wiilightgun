"""Read the Wiimote through the ``hid-wiimote`` kernel driver (evdev).

On Linux the kernel exposes each paired Wiimote as several evdev devices
(same ``uniq`` = Bluetooth address):

    "Nintendo Wii Remote"          buttons (+ FF_RUMBLE vibration)
    "Nintendo Wii Remote IR"       4 IR points  (ABS_HAT0X/Y .. ABS_HAT3X/Y)
    "Nintendo Wii Remote Nunchuk"  stick + C/Z

This is much simpler and more robust than speaking L2CAP/HID ourselves: no
pydbus, no hidapi, and reconnection is handled by BlueZ + the kernel.
Opening the IR device is what switches the camera on, kernel-side.
"""
from __future__ import annotations

import errno
import os
import selectors
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

IR_INVALID_X, IR_INVALID_Y = 1023, 768  # the kernel sends 1023 for "point absent"


@dataclass
class Frame:
    t: float
    ir: list                      # list of (x, y) camera pixels (valid points only)
    buttons: frozenset            # buttons currently held down
    pressed: frozenset = frozenset()
    released: frozenset = frozenset()
    stick: tuple = (0.0, 0.0)     # Nunchuk stick, -1..1 (y pointing up)


class BaseSource:
    """Common interface of the real Wiimote and the simulator."""

    uniq: str = ""
    connected: bool = False

    def __init__(self):
        self._listeners: list[Callable[[Frame], None]] = []
        self.on_error: Callable[[str], None] | None = None
        self._err_seen: set[str] = set()
        self._status_listeners: list[Callable[[bool, str], None]] = []

    def add_listener(self, cb): self._listeners.append(cb)
    def remove_listener(self, cb):
        if cb in self._listeners:
            self._listeners.remove(cb)
    def add_status_listener(self, cb): self._status_listeners.append(cb)

    def _emit(self, frame: Frame):
        for cb in list(self._listeners):
            try:
                cb(frame)
            except Exception:  # a faulty listener must not kill the reading loop
                import traceback
                msg = traceback.format_exc()
                if msg not in self._err_seen:      # only once: we are running at 100 frames/s
                    self._err_seen.add(msg)
                    (self.on_error or (lambda m: print(m, file=__import__("sys").stderr)))(msg)

    def _set_status(self, connected: bool, msg: str = ""):
        changed = connected != self.connected
        self.connected = connected
        if changed or msg:
            for cb in list(self._status_listeners):
                cb(connected, msg)

    def start(self): ...
    def stop(self): ...
    def rumble(self, ms: int = 60): ...


# --------------------------------------------------------------------------- #
# Discovery
# --------------------------------------------------------------------------- #
_ROLES = {"": "buttons", " IR": "ir", " Nunchuk": "nunchuk", " Accelerometer": "accel"}


def discover() -> dict[str, dict[str, str]]:
    """{uniq: {role: /dev/input/eventN}} for every visible Wiimote."""
    import evdev
    found: dict[str, dict[str, str]] = {}
    for path in evdev.list_devices():
        try:
            d = evdev.InputDevice(path)
        except OSError:
            continue
        name = d.name
        if name.startswith("Nintendo Wii Remote"):
            role = _ROLES.get(name[len("Nintendo Wii Remote"):])
            if role:
                found.setdefault(d.uniq or d.phys or "wiimote", {})[role] = path
        d.close()
    return found


# --------------------------------------------------------------------------- #
# evdev reader
# --------------------------------------------------------------------------- #
class Wiimote(BaseSource):
    def __init__(self, grab: bool = True):
        super().__init__()
        self.grab = grab
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._devs: dict = {}
        self._rumble_id = None

    # -- lifecycle -------------------------------------------------------------
    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="wiimote", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    # -- main loop ---------------------------------------------------------------
    def _run(self):
        while not self._stop.is_set():
            try:
                paths = None
                for uniq, roles in discover().items():
                    if "ir" in roles and "buttons" in roles:
                        paths, self.uniq = roles, uniq
                        break
                if paths is None:
                    self._set_status(False, "waiting")
                    self._stop.wait(1.0)
                    continue
                self._session(paths)
            except PermissionError:
                self._set_status(False, "permission")
                self._stop.wait(2.0)
            except Exception as e:  # noqa: BLE001
                self._set_status(False, f"error: {e}")
                self._stop.wait(1.0)

    def _session(self, paths: dict[str, str]):
        import evdev
        from evdev import ecodes as e

        devs = {role: evdev.InputDevice(p) for role, p in paths.items() if role in ("buttons", "ir", "nunchuk")}
        self._devs = devs
        sel = selectors.DefaultSelector()
        for role, d in devs.items():
            os.set_blocking(d.fd, False)
            sel.register(d, selectors.EVENT_READ, role)
        if self.grab:
            for role in ("buttons", "nunchuk"):
                if role in devs:
                    try:
                        devs[role].grab()
                    except OSError:
                        pass
        self._setup_rumble(devs["buttons"])

        # Buttons: kernel codes -> names
        names = {
            e.BTN_A: "a", e.BTN_B: "b", e.BTN_1: "one", e.BTN_2: "two", e.BTN_MODE: "home",
            e.KEY_NEXT: "plus", e.BTN_START: "plus", e.KEY_PREVIOUS: "minus", e.BTN_SELECT: "minus",
            e.KEY_UP: "up", e.KEY_DOWN: "down", e.KEY_LEFT: "left", e.KEY_RIGHT: "right",
            e.BTN_C: "c", e.BTN_Z: "z",
        }
        down: set[str] = set()
        ir_raw = [[IR_INVALID_X, IR_INVALID_Y] for _ in range(4)]
        stick = [0.0, 0.0]
        absinfo = {}
        if "nunchuk" in devs:
            for code, info in devs["nunchuk"].capabilities().get(e.EV_ABS, []):
                if code in (e.ABS_X, e.ABS_Y):
                    absinfo[code] = info
        pressed, released = set(), set()
        self._set_status(True, "connected")

        try:
            while not self._stop.is_set():
                dirty = False
                for key, _ in sel.select(timeout=0.25):
                    role = key.data
                    try:
                        events = list(key.fileobj.read())
                    except BlockingIOError:
                        continue
                    for ev in events:
                        if ev.type == e.EV_KEY and ev.code in names:
                            n = names[ev.code]
                            if ev.value == 1:
                                down.add(n); pressed.add(n)
                            elif ev.value == 0:
                                down.discard(n); released.add(n)
                        elif ev.type == e.EV_ABS and role == "ir" and e.ABS_HAT0X <= ev.code <= e.ABS_HAT3Y:
                            i, axis = divmod(ev.code - e.ABS_HAT0X, 2)
                            ir_raw[i][axis] = ev.value
                        elif ev.type == e.EV_ABS and role == "nunchuk" and ev.code in absinfo:
                            info = absinfo[ev.code]
                            mid, half = (info.max + info.min) / 2, max((info.max - info.min) / 2, 1)
                            v = max(-1.0, min(1.0, (ev.value - mid) / half))
                            if ev.code == e.ABS_X: stick[0] = v
                            else: stick[1] = -v  # the kernel has Y pointing down
                        elif ev.type == e.EV_SYN:
                            dirty = True
                if dirty or pressed or released:
                    pts = [(x, y) for x, y in ir_raw if 0 <= x < IR_INVALID_X and 0 <= y < IR_INVALID_Y]
                    self._emit(Frame(time.monotonic(), pts, frozenset(down), frozenset(pressed),
                                     frozenset(released), (stick[0], stick[1])))
                    pressed, released = set(), set()
        except OSError as err:
            if err.errno not in (errno.ENODEV, errno.EIO):
                raise
        finally:
            for d in devs.values():
                try:
                    d.ungrab()
                except OSError:
                    pass
                d.close()
            self._devs, self._rumble_id = {}, None
            self._set_status(False, "disconnected")

    # -- rumble --------------------------------------------------------------------
    def _setup_rumble(self, dev):
        from evdev import ecodes as e, ff
        try:
            if e.EV_FF not in dev.capabilities():
                return
            eff = ff.Effect(e.FF_RUMBLE, -1, 0, ff.Trigger(0, 0), ff.Replay(60, 0),
                            ff.EffectType(ff_rumble_effect=ff.Rumble(strong_magnitude=0xC000, weak_magnitude=0)))
            self._rumble_id = dev.upload_effect(eff)
        except OSError:
            self._rumble_id = None

    def rumble(self, ms: int = 60):
        from evdev import ecodes as e
        dev = self._devs.get("buttons")
        if dev is not None and self._rumble_id is not None:
            try:
                dev.write(e.EV_FF, self._rumble_id, 1)
            except OSError:
                pass
