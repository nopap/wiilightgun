"""Session de calibration (sans Qt, donc testable) : 9 tirs -> une homographie."""
from __future__ import annotations

import datetime as dt
from collections import deque

import numpy as np

from .geometry import Calibration, QuadTracker, fit_calibration, target_grid, uv_from_quad
from .wiimote import Frame

PRE_PRESS = (0.25, 0.03)   # on moyenne la visée juste AVANT l'appui (l'appui fait bouger l'arme)
STABLE_RADIUS = 0.03       # tolérance de la visée « immobile » (repère uv ; le bruit grimpe vers les coins)
STABLE_TIME = 1.0          # durée d'immobilité pour la capture automatique
MIN_TRAVEL = 0.08          # il faut avoir bougé depuis la cible précédente


class CalibrationSession:
    def __init__(self, margin: float = 0.1, aspect: float = 16 / 9):
        self.targets = target_grid(margin)
        self.aspect = aspect
        self.tracker = QuadTracker()
        self.buf: deque = deque(maxlen=200)
        self.samples: list = [None] * len(self.targets)
        self.idx = 0
        self.visible = 0          # nb de points IR vus
        self.uv = None            # dernière mesure fiable (4 LED réelles), sinon None
        self.last_uv = None       # dernière uv capturée (pour la détection de mouvement)
        self.calib: Calibration | None = None

    # -- flux ----------------------------------------------------------------------
    def feed(self, f: Frame):
        quad, n, est = self.tracker.update(f.ir, f.t)
        self.visible = n
        self.uv = None
        if quad is not None and not est:
            self.uv = uv_from_quad(quad)
            if self.uv is not None:
                self.buf.append((f.t, self.uv))

    @property
    def led_ok(self) -> bool:
        return self.uv is not None

    @property
    def finished(self) -> bool:
        return all(s is not None for s in self.samples)

    @property
    def target(self):
        return self.targets[self.idx] if self.idx < len(self.targets) else None

    # -- capture ---------------------------------------------------------------------
    def capture(self, t_now: float) -> bool:
        """Enregistre la visée sur la cible courante (appelée à l'appui sur la gâchette)."""
        win = [uv for t, uv in self.buf if t_now - PRE_PRESS[0] <= t <= t_now - PRE_PRESS[1]]
        if len(win) < 3:
            win = [uv for t, uv in self.buf if t_now - 0.4 <= t <= t_now]
        if len(win) < 3:
            return False
        self._store(np.median(np.array(win), axis=0))
        return True

    def auto_progress(self, t_now: float) -> float:
        """0..1 : avancement de la capture automatique (visée immobile ~1 s)."""
        if len(self.buf) < 5 or self.uv is None:
            return 0.0
        ref = np.median(np.array([uv for _, uv in list(self.buf)[-5:]]), axis=0)
        if self.last_uv is not None and np.linalg.norm(ref - self.last_uv) < MIN_TRAVEL:
            return 0.0
        since = self.buf[-1][0]
        for t, uv in reversed(self.buf):
            if np.linalg.norm(uv - ref) > STABLE_RADIUS:
                break
            since = t
        return min(1.0, (t_now - since) / STABLE_TIME)

    def capture_auto(self, t_now: float) -> bool:
        pts = [uv for t, uv in self.buf if t >= t_now - STABLE_TIME]
        if len(pts) < 5:
            return False
        self._store(np.median(np.array(pts), axis=0))
        return True

    def _store(self, uv):
        self.samples[self.idx] = uv
        self.last_uv = uv
        # prochaine cible sans échantillon
        self.idx = next((i for i, s in enumerate(self.samples) if s is None), len(self.targets))

    def redo(self, index: int | None = None):
        if index is None:
            self.samples = [None] * len(self.targets)
            self.idx = 0
        else:
            self.samples[index] = None
            self.idx = index
        self.calib = None

    # -- calcul ------------------------------------------------------------------------
    def fit(self, region=(0.0, 0.0, 1.0, 1.0)) -> Calibration:
        self.calib = fit_calibration(self.samples, self.targets, self.aspect)
        self.calib.region = tuple(region)
        self.calib.created = dt.datetime.now().isoformat(timespec="seconds")
        return self.calib
