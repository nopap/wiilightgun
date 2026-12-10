"""
1€ Filter – adaptive low-pass filter for noisy signals with minimal lag.

Reference: Casiez, Roussel, Vogel – "1€ Filter: A Simple Speed-based
Low-pass Filter for Noisy Input in Interactive Systems" (CHI 2012)
"""

from __future__ import annotations
import math
from typing import Optional, Tuple


class OneEuroFilter:
    """One-dimensional 1€ filter."""

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.007,
        d_cutoff: float = 1.0,
    ):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self._x_prev: Optional[float] = None
        self._dx_prev: float = 0.0
        self._t_prev: Optional[float] = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x: float, t: Optional[float] = None) -> float:
        if t is None:
            import time
            t = time.monotonic()

        if self._x_prev is None:
            self._x_prev = x
            self._t_prev = t
            return x

        dt = t - self._t_prev
        if dt <= 0:
            return self._x_prev

        # Derivative of the signal
        dx = (x - self._x_prev) / dt
        edx = self._alpha(self.d_cutoff, dt) * dx + (1.0 - self._alpha(self.d_cutoff, dt)) * self._dx_prev

        # Adaptive cutoff
        cutoff = self.min_cutoff + self.beta * abs(edx)

        # Filter the signal
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self._x_prev

        self._x_prev = x_hat
        self._dx_prev = edx
        self._t_prev = t
        return x_hat

    def reset(self):
        self._x_prev = None
        self._dx_prev = 0.0
        self._t_prev = None


class OneEuroFilter2D:
    """Two-dimensional 1€ filter (independent axes)."""

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.007,
        d_cutoff: float = 1.0,
    ):
        self.fx = OneEuroFilter(min_cutoff, beta, d_cutoff)
        self.fy = OneEuroFilter(min_cutoff, beta, d_cutoff)

    def __call__(
        self, point: Tuple[float, float], t: Optional[float] = None
    ) -> Tuple[float, float]:
        x, y = point
        return (self.fx(x, t), self.fy(y, t))

    def reset(self):
        self.fx.reset()
        self.fy.reset()
