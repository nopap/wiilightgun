"""Moteur : images Wiimote -> position du pointeur -> souris/clavier virtuels."""
from __future__ import annotations

import time

from .config import get_calibration
from .geometry import Calibration, OneEuro, QuadTracker, uv_from_quad
from .output import NullDevices, VirtualDevices, resolve_key
from .wiimote import BaseSource, Frame


class Engine:
    """S'abonne à une source (Wiimote réelle ou simulée) ; émet tant qu'il est démarré."""

    def __init__(self, source: BaseSource, cfg: dict, calibration: Calibration | None = None, dry_run: bool = False):
        self.src, self.cfg, self.dry = source, cfg, dry_run
        self.calibration = calibration
        self.tracker = QuadTracker()
        self.filter = OneEuro(float(cfg["pointer"]["smoothing"]))
        self.dev = None
        self.running = False
        self.visible = 0
        self.estimated = False
        self.pointer: tuple[float, float] | None = None
        self._held: dict[str, int] = {}  # bouton wiimote -> code envoyé (pour relâcher proprement)
        self._map = self._compile(cfg.get("buttons", {}))
        self._map_minus = self._compile(cfg.get("buttons_minus", {}))
        self._fire = resolve_key("mouse_left")
        self._stick_keys = {n: resolve_key(n) for n in ("up", "down", "left", "right")}

    @staticmethod
    def _compile(table: dict) -> dict[str, int]:
        return {btn: resolve_key(key) for btn, key in table.items()}

    # -- cycle de vie ------------------------------------------------------------------
    def start(self):
        if self.running:
            return
        if self.calibration is None:
            self.calibration = get_calibration(self.src.uniq)
        if self.calibration is None:
            raise RuntimeError("no-calibration")
        if self.dry:
            self.dev = NullDevices()
        else:
            codes = set(self._map.values()) | set(self._map_minus.values()) | set(self._stick_keys.values())
            self.dev = VirtualDevices(self.cfg["output"]["mouse_name"], self.cfg["output"]["keyboard_name"], codes)
        self.tracker.reset()
        self.src.add_listener(self.on_frame)
        self.running = True

    def stop(self):
        if not self.running:
            return
        self.src.remove_listener(self.on_frame)
        for code in set(self._held.values()):
            self.dev.key(code, False)
        self._held.clear()
        self.dev.close()
        self.running = False

    def set_smoothing(self, s: float):
        self.filter.set_strength(s)

    # -- traitement --------------------------------------------------------------------
    def on_frame(self, f: Frame):
        self._buttons(f)
        quad, n, est = self.tracker.update(f.ir, f.t)
        self.visible, self.estimated = n, est
        if quad is None:
            return
        uv = uv_from_quad(quad)
        pos = self.calibration.screen_pos(uv) if uv is not None else None
        if pos is None:
            return
        x, y = self.filter(pos, f.t)
        self.pointer = (float(x), float(y))
        rx, ry, rw, rh = self.calibration.region          # écran visé -> bureau virtuel
        cx, cy = min(max(self.pointer[0], 0.0), 1.0), min(max(self.pointer[1], 0.0), 1.0)
        self.dev.move(rx + cx * rw, ry + cy * rh)

    def _buttons(self, f: Frame):
        minus = "minus" in f.buttons
        table = self._map_minus if minus else self._map
        for b in f.pressed:
            if b == "minus":
                continue
            code = table.get(b)
            if code is not None:
                self._held[b] = code
                self.dev.key(code, True)
                if code == self._fire and self.cfg["pointer"].get("rumble"):
                    self.src.rumble(60)
        for b in f.released:
            code = self._held.pop(b, None)   # on relâche ce qui a été réellement envoyé
            if code is not None:
                self.dev.key(code, False)
        # stick du Nunchuk -> flèches (seuil simple)
        for name, cond in (("js_left", f.stick[0] < -0.5), ("js_right", f.stick[0] > 0.5),
                           ("js_up", f.stick[1] > 0.5), ("js_down", f.stick[1] < -0.5)):
            code = self._stick_keys[name[3:]]
            if cond and name not in self._held:
                self._held[name] = code; self.dev.key(code, True)
            elif not cond and name in self._held:
                self.dev.key(self._held.pop(name), False)
