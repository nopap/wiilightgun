"""Virtual mouse (absolute, or relative on request) + keyboard through /dev/uinput."""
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


class RelativeMouse:
    """Turns an aimed screen position into relative mouse movements.

    For games that read mouse *movement* and ignore absolute positions. We assume the game cursor is clamped
    to the screen edges, so we first push it into the top-left corner (``resync``) to know where it is, then
    move it by the difference between two successive aim positions. ``counts_w`` is the mouse movement that
    crosses the whole screen width.

    Self-healing: whenever the aim goes clearly beyond a screen edge, we push the game cursor once more
    against that edge, which cancels any drift accumulated so far (lost events, game-side scaling).
    """
    CHUNK = 120        # largest single event, so no game or compositor clips it
    OVERSHOOT = 3.0    # resync pushes this many screens towards the corner
    EDGE_PIN = 0.02    # the aim must be this far (screen fraction) beyond an edge to pin the cursor to it
    PIN_AMOUNT = 0.15  # extra push (screen fraction) when pinning

    def __init__(self, emit, counts_w: float = 1920.0, aspect: float = 16 / 9):
        self.emit, self.cw, self.ch = emit, float(counts_w), float(counts_w) / float(aspect)
        self.pos = None                 # where we believe the game cursor is, in 0..1
        self._rx = self._ry = 0.0       # sub-count remainders, never lost
        self._pinned = [False, False]

    def resync(self, nx: float | None = None, ny: float | None = None):
        self._rx = self._ry = 0.0
        self._send(-self.OVERSHOOT * self.cw, -self.OVERSHOOT * self.ch)
        self.pos = (0.0, 0.0)
        self._rx = self._ry = 0.0
        self._pinned = [False, False]
        if nx is not None and ny is not None:
            self.move(nx, ny)

    def move(self, nx: float, ny: float):
        """nx, ny: aimed position, 0..1 over the screen (may be outside it)."""
        tx, ty = min(max(nx, 0.0), 1.0), min(max(ny, 0.0), 1.0)
        if self.pos is None:
            self.resync(tx, ty)
            return
        dx, dy = (tx - self.pos[0]) * self.cw, (ty - self.pos[1]) * self.ch
        for axis, v in ((0, nx), (1, ny)):
            beyond = v < -self.EDGE_PIN or v > 1 + self.EDGE_PIN
            if beyond and not self._pinned[axis]:
                push = self.PIN_AMOUNT * (self.cw if axis == 0 else self.ch) * (-1 if v < 0 else 1)
                if axis == 0:
                    dx += push
                else:
                    dy += push
            self._pinned[axis] = beyond
        self._send(dx, dy)
        self.pos = (tx, ty)

    def _send(self, dx: float, dy: float):
        dx, dy = dx + self._rx, dy + self._ry
        ix, iy = int(round(dx)), int(round(dy))
        self._rx, self._ry = dx - ix, dy - iy
        while ix or iy:
            sx = max(-self.CHUNK, min(self.CHUNK, ix))
            sy = max(-self.CHUNK, min(self.CHUNK, iy))
            self.emit(sx, sy)
            ix, iy = ix - sx, iy - sy


class VirtualDevices:
    def __init__(self, mouse_name: str, keyboard_name: str, keys: set[int], mode: str = "absolute",
                 counts: float = 1920.0, aspect: float = 16 / 9):
        from evdev import AbsInfo, UInput, ecodes as e
        from evdev.uinput import UInputError
        self.mode = mode
        try:
            self._create(mouse_name, keyboard_name, keys, AbsInfo, UInput, e)
        except UInputError as err:   # not an OSError: normalise it for the caller
            raise OSError(str(err)) from err
        self.rel = RelativeMouse(self._emit_rel, counts, aspect) if mode == "relative" else None

    def _create(self, mouse_name, keyboard_name, keys, AbsInfo, UInput, e):
        mouse_btns = [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE]
        if self.mode == "relative":
            caps = {e.EV_KEY: mouse_btns, e.EV_REL: [e.REL_X, e.REL_Y]}
        else:
            caps = {e.EV_KEY: mouse_btns,
                    e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, ABS_MAX, 0, 0, 0)), (e.ABS_Y, AbsInfo(0, 0, ABS_MAX, 0, 0, 0))]}
        self.mouse = UInput(caps, name=mouse_name)
        kb_keys = sorted(k for k in keys if k not in mouse_btns)
        self.kbd = UInput({e.EV_KEY: kb_keys or [e.KEY_A]}, name=keyboard_name)
        self._e, self._pos = e, None

    def _emit_rel(self, dx: int, dy: int):
        if dx:
            self.mouse.write(self._e.EV_REL, self._e.REL_X, dx)
        if dy:
            self.mouse.write(self._e.EV_REL, self._e.REL_Y, dy)
        self.mouse.syn()

    def move(self, nx: float, ny: float):
        """Absolute mode: nx, ny in 0..1 over the whole virtual desktop. Relative mode: aimed screen position."""
        if self.rel is not None:
            self.rel.move(nx, ny)
            return
        x = int(min(max(nx, 0.0), 1.0) * ABS_MAX + 0.5)
        y = int(min(max(ny, 0.0), 1.0) * ABS_MAX + 0.5)
        if (x, y) != self._pos:
            self._pos = (x, y)
            self.mouse.write(self._e.EV_ABS, self._e.ABS_X, x)
            self.mouse.write(self._e.EV_ABS, self._e.ABS_Y, y)
            self.mouse.syn()

    def resync(self, nx=None, ny=None):
        if self.rel is not None:
            self.rel.resync(nx, ny)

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
    def __init__(self, mode: str = "absolute", counts: float = 1920.0, aspect: float = 16 / 9):
        self.log: list = []
        self.deltas: list = []
        self.pos = None
        self.rel = RelativeMouse(lambda dx, dy: self.deltas.append((dx, dy)), counts, aspect) if mode == "relative" else None
    def move(self, nx, ny):
        self.pos = (nx, ny)
        if self.rel is not None:
            self.rel.move(nx, ny)
    def resync(self, nx=None, ny=None):
        if self.rel is not None:
            self.rel.resync(nx, ny)
    def key(self, code, down): self.log.append((code, down))
    def close(self): ...
