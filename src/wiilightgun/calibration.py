"""Calibration session (Qt-free, hence testable): 9 shots -> one homography."""
from __future__ import annotations

import datetime as dt
from collections import deque

import numpy as np

from .geometry import Calibration, QuadTracker, fit_calibration, target_grid, uv_from_quad
from .wiimote import Frame

PRE_PRESS = (0.25, 0.03)   # average the aim just BEFORE the press (pulling the trigger moves the gun)
STABLE_RADIUS = 0.03       # tolerance for a "still" aim (uv frame; noise grows towards the corners)
STABLE_TIME = 1.0          # stillness duration for auto-capture
MIN_TRAVEL = 0.08          # the aim must have moved since the previous target
GRACE = 0.3                # s: a shorter LED loss is tolerated ("OK" state is kept)
STABILITY_WINDOW = 2.0     # s: window used to measure LED stability


class CalibrationSession:
    def __init__(self, margin: float = 0.1, aspect: float = 16 / 9):
        self.targets = target_grid(margin)
        self.aspect = aspect
        self.tracker = QuadTracker()
        self.buf: deque = deque(maxlen=200)
        self.samples: list = [None] * len(self.targets)
        self.idx = 0
        self.visible = 0          # number of IR points seen
        self.uv = None            # last reliable measurement (4 real LEDs), else None
        self.last_uv = None       # last captured uv (for movement detection)
        self.now = 0.0
        self.last_good_t = -1e9   # last frame with 4 real LEDs
        self.last_full_pts: list = []
        self.display_pts: list = []   # points to display (no flicker during a brief dropout)
        self.hist: deque = deque()    # (t, good?) used to measure stability
        self.calib: Calibration | None = None

    # -- flux ----------------------------------------------------------------------
    def feed(self, f: Frame):
        self.now = f.t
        quad, n, est = self.tracker.update(f.ir, f.t)
        self.visible = n
        self.uv = None
        if quad is not None and not est:
            self.uv = uv_from_quad(quad)
            if self.uv is not None:
                self.buf.append((f.t, self.uv))
                self.last_good_t = f.t
                self.last_full_pts = list(f.ir)
        self.hist.append((f.t, self.uv is not None))
        while self.hist and f.t - self.hist[0][0] > STABILITY_WINDOW:
            self.hist.popleft()
        # during a brief dropout, keep displaying the last 4 points
        in_grace = f.t - self.last_good_t <= GRACE
        self.display_pts = self.last_full_pts if (self.uv is None and in_grace) else list(f.ir)

    @property
    def led_ok(self) -> bool:
        """4 LEDs seen, or lost for less than GRACE seconds (the status does not flicker)."""
        return self.now - self.last_good_t <= GRACE

    @property
    def stability(self) -> float:
        """Share of recent frames with 4 LEDs (1.0 = perfect). Used to flag an unstable LED setup."""
        if len(self.hist) < 30:
            return 1.0
        return sum(1 for _, ok in self.hist if ok) / len(self.hist)

    @property
    def finished(self) -> bool:
        return all(s is not None for s in self.samples)

    @property
    def target(self):
        return self.targets[self.idx] if self.idx < len(self.targets) else None

    # -- capture ---------------------------------------------------------------------
    def capture(self, t_now: float) -> bool:
        """Record the aim on the current target (called when the trigger is pressed)."""
        if t_now - self.last_good_t > GRACE:
            return False                      # LEDs lost for too long
        win = [uv for t, uv in self.buf if t_now - PRE_PRESS[0] <= t <= t_now - PRE_PRESS[1]]
        if len(win) < 3:                      # dropouts inside the window: widen it
            win = [uv for t, uv in self.buf if t_now - 0.6 <= t <= t_now]
        if len(win) < 3:
            return False
        self._store(np.median(np.array(win), axis=0))
        return True

    def auto_progress(self, t_now: float) -> float:
        """0..1: progress of the auto-capture (aim held still for ~1 s)."""
        if len(self.buf) < 5 or not self.led_ok:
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
        # next target without a sample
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
