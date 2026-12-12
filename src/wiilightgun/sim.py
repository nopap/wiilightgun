"""Wiimote simulée : sert aux tests automatiques et à ``--simulate`` (sans matériel).

On modélise une vraie caméra pinhole devant un écran plat entouré de 4 LED, avec
bruit, décalage du centre optique, parallaxe visée/caméra, roulis et ordre
aléatoire des points (comme le fait le noyau). La « visée » est un point écran
normalisé (0..1) que l'appelant déplace (ex. avec la souris).
"""
from __future__ import annotations

import math
import random
import threading
import time

import numpy as np

from .wiimote import BaseSource, Frame

FOCAL_PX = 1363.4


class SimWiimote(BaseSource):
    def __init__(self, seed: int = 1, noise_px: float = 0.4, distance: float = 2.8,
                 screen_m=(1.2, 0.675), led_layout=(1 / 3, 2 / 3, 0.10), center_px=(527.0, 391.0),
                 sight_offset_m: float = 0.03, roll_deg: float = 0.0, hz: float = 100.0):
        super().__init__()
        self.rng = random.Random(seed)
        self.noise, self.distance, self.screen = noise_px, distance, screen_m
        self.center_px, self.sight_offset, self.roll = center_px, sight_offset_m, math.radians(roll_deg)
        w, h = screen_m
        x1, x2, my = led_layout
        # 2 LED au-dessus et 2 en dessous de l'écran, vers 1/3 et 2/3 de la largeur
        # (repère mètres, y vers le bas) : c'est le montage de l'original.
        self.leds = np.array([[x1 * w, -my * h, 0], [x2 * w, -my * h, 0],
                              [x2 * w, (1 + my) * h, 0], [x1 * w, (1 + my) * h, 0]], float)
        self.aim = (0.5, 0.5)
        self.down: set[str] = set()
        self.hz = hz
        self.visible = True
        self._stop = threading.Event()
        self._thread = None
        self._pending: set[str] = set()
        self._rel: set[str] = set()
        self.uniq = "SIM:00:00"
        self.rumbles = 0

    # -- pilotage ----------------------------------------------------------------
    def set_aim(self, nx: float, ny: float): self.aim = (nx, ny)
    def press(self, name: str): self.down.add(name); self._pending.add(name)
    def release(self, name: str): self.down.discard(name); self._rel.add(name)
    def rumble(self, ms=60): self.rumbles += 1

    # -- projection ----------------------------------------------------------------
    def project(self, aim=None, extra_roll=0.0):
        aim = aim or self.aim
        w, h = self.screen
        target = np.array([aim[0] * w, aim[1] * h, 0.0])
        # la visée (organes de visée) est au-dessus de la caméra : décalage vertical
        cam_pos = np.array([target[0], target[1] - self.sight_offset, -self.distance])
        cam_pos[:2] += np.array([0.0, 0.0])
        fwd = target - cam_pos
        fwd /= np.linalg.norm(fwd)
        right = np.cross([0, 1, 0], fwd); right /= np.linalg.norm(right)
        down = np.cross(fwd, right)
        r = self.roll + extra_roll
        right, down = (math.cos(r) * right + math.sin(r) * down,
                       -math.sin(r) * right + math.cos(r) * down)
        pts = []
        for p in self.leds:
            d = p - cam_pos
            z = d @ fwd
            if z <= 0.05:
                pts.append(None); continue
            x = self.center_px[0] + FOCAL_PX * (d @ right) / z
            y = self.center_px[1] + FOCAL_PX * (d @ down) / z
            pts.append((x, y) if 0 <= x < 1023 and 0 <= y < 768 else None)
        return pts

    def frame(self) -> Frame:
        pts = self.project() if self.visible else [None] * 4
        pts = [(x + self.rng.gauss(0, self.noise), y + self.rng.gauss(0, self.noise))
               for p in pts if p for x, y in [p]]
        self.rng.shuffle(pts)
        f = Frame(time.monotonic(), pts, frozenset(self.down), frozenset(self._pending), frozenset(self._rel))
        self._pending, self._rel = set(), set()
        return f

    # -- thread ----------------------------------------------------------------------
    def start(self):
        self._stop.clear()
        self._set_status(True, "connected")
        self._thread = threading.Thread(target=self._run, daemon=True, name="sim")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)

    def _run(self):
        dt = 1.0 / self.hz
        nxt = time.monotonic()
        while not self._stop.is_set():
            self._emit(self.frame())
            nxt += dt
            time.sleep(max(0.0, nxt - time.monotonic()))
