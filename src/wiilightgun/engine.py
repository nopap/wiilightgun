"""Engine: Wiimote frames -> pointer position -> virtual mouse / keyboard."""
from __future__ import annotations

import math
import sys
import time

from .config import get_calibration
from .geometry import Calibration, OneEuro, QuadTracker, uv_from_quad
from .output import NullDevices, VirtualDevices, resolve_key
from .wiimote import BaseSource, Frame

# Off-screen detection (used by the optional "click when the pointer leaves the screen" feature)
OFFSCREEN_MARGIN = 0.03   # pointer must go this far (fraction of the screen) beyond an edge
LOST_DEBOUNCE = 0.10      # s: LEDs must stay lost this long before counting as "off-screen"
EDGE_ZONE = 0.20          # tracking loss only counts if the last position was this close to an edge
CLICK_TIME = 0.06         # s: how long the automatic click is held


class Engine:
    """Subscribes to a source (real or simulated Wiimote); emits events while started."""

    def __init__(self, source: BaseSource, cfg: dict, calibration: Calibration | None = None, dry_run: bool = False):
        self.src, self.cfg, self.dry = source, cfg, dry_run
        self.calibration = calibration
        self.tracker = QuadTracker(degraded=bool(cfg["pointer"].get("degraded_tracking", True)))
        self.filter = OneEuro(float(cfg["pointer"]["smoothing"]))
        self.dev = None
        self.running = False
        self.visible = 0
        self.estimated = False
        self.pointer: tuple[float, float] | None = None
        self.relative = False
        self.frames = 0
        self.moves = 0                # number of cursor moves actually sent to the virtual mouse
        self.last_frame = self.last_pointer = None   # time.monotonic() of the last frame / position
        self._held: dict[str, int] = {}  # Wiimote button -> code actually sent (so we release the right key)
        self._map = self._compile(cfg.get("buttons", {}))
        self._map_minus = self._compile(cfg.get("buttons_minus", {}))
        self._fire = resolve_key("mouse_left")
        self._stick_keys = {n: resolve_key(n) for n in ("up", "down", "left", "right")}
        # automatic click when the pointer leaves the screen
        name = str(cfg.get("offscreen", {}).get("click", "")).strip()
        self._off_code = resolve_key(name) if name else None
        self._off = False              # currently considered off-screen
        self._off_release = None       # frame time at which to release the automatic click
        self._lost_since = None
        self._last_pos = None

    @staticmethod
    def _compile(table: dict) -> dict:
        """Button name -> key code, or the special action "resync" (relative mode only).

        Unknown key names are skipped with a warning, never fatal."""
        out = {}
        for btn, key in table.items():
            try:
                out[btn] = "resync" if str(key).lower() == "resync" else resolve_key(key)
            except ValueError as e:
                print(f"wiilightgun: ignoring mapping {btn} = {key!r}: {e}", file=sys.stderr)
        return out

    # -- lifecycle -----------------------------------------------------------------------
    def start(self):
        if self.running:
            return
        if self.calibration is None:
            self.calibration = get_calibration(self.src.uniq)
        if self.calibration is None:
            raise RuntimeError("no-calibration")
        out = self.cfg["output"]
        mode = str(out.get("mode", "absolute")).lower()
        counts = float(out.get("relative_counts", 1920))
        aspect = float(getattr(self.calibration, "aspect", 16 / 9))
        self.relative = mode == "relative"
        if self.dry:
            self.dev = NullDevices(mode, counts, aspect)
        else:
            codes = {c for c in set(self._map.values()) | set(self._map_minus.values()) if isinstance(c, int)}
            codes |= set(self._stick_keys.values())
            if self._off_code is not None:
                codes.add(self._off_code)
            self.dev = VirtualDevices(out["mouse_name"], out["keyboard_name"], codes, mode, counts, aspect)
        self.tracker.reset()
        self.src.add_listener(self.on_frame)
        self.running = True

    def stop(self):
        if not self.running:
            return
        self.src.remove_listener(self.on_frame)
        for code in set(self._held.values()):   # never leave a key stuck down
            self.dev.key(code, False)
        self._held.clear()
        self.dev.close()
        self.running = False

    def set_smoothing(self, s: float):
        self.filter.set_strength(s)

    # -- processing ----------------------------------------------------------------------
    def health(self, now: float, grace: float = 2.0):
        """('ok'|'silent'|'lost', seconds): is the Wiimote silent, or does it see too few LEDs?"""
        if self.last_frame is not None and now - self.last_frame > grace:
            return "silent", now - self.last_frame
        if self.last_pointer is not None and now - self.last_pointer > grace:
            return "lost", now - self.last_pointer
        return "ok", 0.0

    def on_frame(self, f: Frame):
        self.frames += 1
        self.last_frame = time.monotonic()
        self._buttons(f)
        pos = self._track(f)
        if self._off_code is not None:
            self._offscreen(f.t, pos)

    def _track(self, f: Frame):
        """Update the pointer from the IR points; returns the filtered position, or None if tracking failed."""
        quad, n, est = self.tracker.update(f.ir, f.t)
        self.visible, self.estimated = n, est
        if quad is None:
            return None
        uv = uv_from_quad(quad)
        pos = self.calibration.screen_pos(uv) if uv is not None else None
        if pos is None:
            return None
        x, y = self.filter(pos, f.t)
        if not (math.isfinite(x) and math.isfinite(y)):
            self.filter = OneEuro(float(self.cfg["pointer"]["smoothing"]))   # never let a NaN stick in the filter
            return None
        self.pointer = (float(x), float(y))
        self.last_pointer = time.monotonic()
        rx, ry, rw, rh = self.calibration.region          # aimed screen -> virtual desktop
        cx, cy = min(max(self.pointer[0], 0.0), 1.0), min(max(self.pointer[1], 0.0), 1.0)
        if self.relative:
            self.dev.move(self.pointer[0], self.pointer[1])   # unclamped: lets the mouse pin itself to an edge
        else:
            self.dev.move(rx + cx * rw, ry + cy * rh)       # the cursor stays on the screen edge
        self.moves += 1
        return self.pointer                                 # ...but we keep the unclamped value

    def _offscreen(self, t: float, pos):
        """Click once each time the pointer leaves the screen, and re-arm when it comes back.

        "Left the screen" means either a computed position beyond an edge, or the LEDs vanishing
        while the last known position was near an edge (the gun was raised/lowered out of the camera view).
        """
        if self._off_release is not None and t >= self._off_release:
            self.dev.key(self._off_code, False)
            self._held.pop("offscreen", None)
            self._off_release = None
        m = OFFSCREEN_MARGIN
        if pos is not None:
            self._lost_since, self._last_pos = None, pos
            outside = not (-m <= pos[0] <= 1 + m and -m <= pos[1] <= 1 + m)
            inside = 0.0 <= pos[0] <= 1.0 and 0.0 <= pos[1] <= 1.0
        else:
            if self._lost_since is None:
                self._lost_since = t
            lp = self._last_pos
            near_edge = lp is not None and min(lp[0], 1 - lp[0], lp[1], 1 - lp[1]) < EDGE_ZONE
            outside = near_edge and t - self._lost_since >= LOST_DEBOUNCE
            inside = False
        if outside and not self._off:
            self._off = True
            self._held["offscreen"] = self._off_code
            self.dev.key(self._off_code, True)
            self._off_release = t + CLICK_TIME
        elif self._off and inside:
            self._off = False

    def _buttons(self, f: Frame):
        minus = "minus" in f.buttons
        table = self._map_minus if minus else self._map
        for b in f.pressed:
            if b == "minus":
                continue
            code = table.get(b)
            if code == "resync":
                p = self.pointer or (0.5, 0.5)
                self.dev.resync(min(max(p[0], 0.0), 1.0), min(max(p[1], 0.0), 1.0))
            elif code is not None:
                self._held[b] = code
                self.dev.key(code, True)
                if code == self._fire and self.cfg["pointer"].get("rumble"):
                    self.src.rumble(60)
        for b in f.released:
            code = self._held.pop(b, None)   # release what was actually sent (the layer may have changed)
            if code is not None:
                self.dev.key(code, False)
        # Nunchuk stick -> arrow keys (simple threshold)
        for name, cond in (("js_left", f.stick[0] < -0.5), ("js_right", f.stick[0] > 0.5),
                           ("js_up", f.stick[1] > 0.5), ("js_down", f.stick[1] < -0.5)):
            code = self._stick_keys[name[3:]]
            if cond and name not in self._held:
                self._held[name] = code; self.dev.key(code, True)
            elif not cond and name in self._held:
                self.dev.key(self._held.pop(name), False)
