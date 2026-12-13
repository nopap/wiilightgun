"""Virtual absolute mouse + keyboard through /dev/uinput."""
from __future__ import annotations

ABS_MAX = 32767
_ALIASES = {
    "esc": "ESC", "escape": "ESC", "enter": "ENTER", "return": "ENTER", "space": "SPACE", "tab": "TAB",
    "backspace": "BACKSPACE", "up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT",
    "ctrl": "LEFTCTRL", "shift": "LEFTSHIFT", "alt": "LEFTALT", "super": "LEFTMETA",
    "pageup": "PAGEUP", "pagedown": "PAGEDOWN", "[": "LEFTBRACE", "]": "RIGHTBRACE",
}
MOUSE = {"mouse_left": "BTN_LEFT", "mouse_right": "BTN_RIGHT", "mouse_middle": "BTN_MIDDLE"}


def resolve_key(name: str) -> int:
    """Key name ("space", "f1", "5", "mouse_left", ...) -> evdev code."""
    from evdev import ecodes
    n = name.strip().lower()
    if n in MOUSE:
        return getattr(ecodes, MOUSE[n])
    code = getattr(ecodes, "KEY_" + _ALIASES.get(n, n.upper()), None)
    if code is None:
        code = getattr(ecodes, n.upper(), None)  # also accepts raw KEY_xxx / BTN_xxx names
    if not isinstance(code, int):
        raise ValueError(f"unknown key: {name!r}")
    return code


class VirtualDevices:
    def __init__(self, mouse_name: str, keyboard_name: str, keys: set[int]):
        from evdev import AbsInfo, UInput, ecodes as e
        from evdev.uinput import UInputError
        try:
            self._create(mouse_name, keyboard_name, keys, AbsInfo, UInput, e)
        except UInputError as err:   # not an OSError: normalise it for the caller
            raise OSError(str(err)) from err

    def _create(self, mouse_name, keyboard_name, keys, AbsInfo, UInput, e):
        mouse_btns = [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE]
        self.mouse = UInput(
            {e.EV_KEY: mouse_btns,
             e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, ABS_MAX, 0, 0, 0)), (e.ABS_Y, AbsInfo(0, 0, ABS_MAX, 0, 0, 0))]},
            name=mouse_name)
        kb_keys = sorted(k for k in keys if k not in mouse_btns)
        self.kbd = UInput({e.EV_KEY: kb_keys or [e.KEY_A]}, name=keyboard_name)
        self._e, self._pos = e, None

    def move(self, nx: float, ny: float):
        """Absolute move; nx, ny in 0..1 over the whole virtual desktop."""
        x = int(min(max(nx, 0.0), 1.0) * ABS_MAX + 0.5)
        y = int(min(max(ny, 0.0), 1.0) * ABS_MAX + 0.5)
        if (x, y) != self._pos:
            self._pos = (x, y)
            self.mouse.write(self._e.EV_ABS, self._e.ABS_X, x)
            self.mouse.write(self._e.EV_ABS, self._e.ABS_Y, y)
            self.mouse.syn()

    def key(self, code: int, down: bool):
        # mouse buttons live on the pointer device, everything else on the keyboard
        dev = self.mouse if code in (self._e.BTN_LEFT, self._e.BTN_RIGHT, self._e.BTN_MIDDLE) else self.kbd
        dev.write(self._e.EV_KEY, code, 1 if down else 0)
        dev.syn()

    def close(self):
        for d in (self.mouse, self.kbd):
            try:
                d.close()
            except Exception:
                pass


class NullDevices:
    """Fake output (tests / simulation without /dev/uinput): just records the events."""
    def __init__(self):
        self.log: list = []
        self.pos = None
    def move(self, nx, ny): self.pos = (nx, ny)
    def key(self, code, down): self.log.append((code, down))
    def close(self): ...
