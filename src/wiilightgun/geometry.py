"""Pointer maths: homographies, 4-LED tracking, calibration model, smoothing filter.

Pure numpy (no OpenCV) and independent of any hardware, so it can be tested on its own.

Principle (same idea as the original project, with a much simpler calibration):

1. The Wiimote IR camera sees 4 points (the LEDs around the screen).
2. We compute the homography that maps those 4 points onto the unit square, then
   apply it to the centre of the camera image: this gives ``uv`` = "where the camera
   is looking, expressed in the frame of the LED rectangle".
3. Calibration learns a 3x3 homography ``A`` that converts ``uv`` into screen
   coordinates. It absorbs, in one go: the real LED positions, the offset of the
   camera centre, and the parallax between the sights and the camera.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# Wiimote IR camera resolution
CAM_W, CAM_H = 1024, 768
UNIT_SQUARE = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=float)


# --------------------------------------------------------------------------- #
# Homographies
# --------------------------------------------------------------------------- #
def apply_h(h: np.ndarray, p) -> np.ndarray | None:
    v = h @ np.array([p[0], p[1], 1.0])
    if abs(v[2]) < 1e-12:
        return None
    return v[:2] / v[2]


def homography_from_4(src, dst) -> np.ndarray | None:
    """Exact homography from 4 correspondences (8x8 linear system)."""
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    try:
        h = np.linalg.solve(np.array(a, float), np.array(b, float))
    except np.linalg.LinAlgError:
        return None
    return np.append(h, 1.0).reshape(3, 3)


def _normalize(pts: np.ndarray):
    c = pts.mean(axis=0)
    s = math.sqrt(2) / max(np.mean(np.linalg.norm(pts - c, axis=1)), 1e-12)
    t = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]])
    return t, (pts - c) * s


def fit_homography(src, dst, refine: int = 8) -> np.ndarray:
    """Least-squares homography (normalised DLT + Gauss-Newton refinement)."""
    src = np.asarray(src, float)
    dst = np.asarray(dst, float)
    if len(src) < 4:
        raise ValueError("il faut au moins 4 points")
    ts, s = _normalize(src)
    td, d = _normalize(dst)
    rows = []
    for (x, y), (u, v) in zip(s, d):
        rows.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        rows.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, vt = np.linalg.svd(np.array(rows))
    h = np.linalg.inv(td) @ vt[-1].reshape(3, 3) @ ts
    h /= h[2, 2]

    # Refine on the geometric error (the one that matters: screen pixels)
    p = h.flatten()[:8].copy()

    def resid(p):
        hh = np.append(p, 1.0).reshape(3, 3)
        w = (hh @ np.c_[src, np.ones(len(src))].T)
        return (w[:2] / w[2] - dst.T).T.flatten()

    for _ in range(refine):
        r = resid(p)
        j = np.empty((len(r), 8))
        for k in range(8):
            dp = np.zeros(8)
            dp[k] = 1e-6 * max(abs(p[k]), 1e-3)
            j[:, k] = (resid(p + dp) - r) / dp[k]
        step, *_ = np.linalg.lstsq(j, -r, rcond=None)
        p = p + step
        if np.linalg.norm(step) < 1e-12:
            break
    return np.append(p, 1.0).reshape(3, 3)


# --------------------------------------------------------------------------- #
# Tracking / identification of the 4 LEDs
# --------------------------------------------------------------------------- #
def cam_coords(x: float, y: float) -> np.ndarray:
    """Camera pixels -> centred, normalised coordinates (camera height = 1)."""
    return np.array([(x - CAM_W / 2) / CAM_H, (y - CAM_H / 2) / CAM_H])


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _is_convex_quad(q: np.ndarray) -> bool:
    s = [_cross(q[i], q[(i + 1) % 4], q[(i + 2) % 4]) for i in range(4)]
    return all(v > 1e-6 for v in s) or all(v < -1e-6 for v in s)


class QuadTracker:
    """Gives each IR point the label of its LED (0..3), frame after frame.

    Labels go round the LED rectangle: 0,1,2,3. At start-up we assume "gun held
    roughly upright", then follow the points from one frame to the next, so the
    orientation can no longer "jump". With 3 visible LEDs, the 4th is rebuilt
    (affine) from the last complete frame.
    """

    STALE = 0.5  # seconds without a usable frame -> start again from scratch
    MATCH_MAX = 0.3  # max distance (normalised units) between a seen point and the label it is matched to

    def __init__(self, degraded: bool = False):
        # degraded=True: keep tracking with only 2 LEDs (similarity transform) or 1 LED (translation),
        # estimated from the last complete frame. Less exact than 4 LEDs, but the pointer no longer
        # freezes when the camera cannot see the whole LED rectangle (screen edges at a short distance).
        self.degraded = degraded
        self.reset()

    def reset(self):
        self.last: np.ndarray | None = None   # last estimate, 4x2
        self.ref: np.ndarray | None = None    # last real, complete frame
        self.t_last = -1e9

    # -- cold identification ---------------------------------------------------
    @staticmethod
    def _label_cold(p: np.ndarray) -> np.ndarray | None:
        c = p.mean(axis=0)
        order = sorted(range(4), key=lambda i: math.atan2(p[i][1] - c[1], p[i][0] - c[0]))
        q = p[order]
        if not _is_convex_quad(q):
            return None
        best, best_s = None, -9.0
        for s in range(4):
            qq = np.roll(q, -s, axis=0)
            e = qq[1] - qq[0]
            score = e[0] / (np.linalg.norm(e) + 1e-9)  # edge 0->1 must point towards +x
            if score > best_s:
                best, best_s = qq, score
        return best

    def update(self, pts, t: float):
        """pts: list of (x, y) in camera pixels. Returns (quad 4x2 | None, point count, estimated)."""
        n = len(pts)
        P = np.array([cam_coords(x, y) for x, y in pts]) if n else np.zeros((0, 2))
        if t - self.t_last > self.STALE:
            self.reset()

        quad, estimated = None, False
        if n == 4:
            if self.last is not None:
                c = P.mean(axis=0)
                order = sorted(range(4), key=lambda i: math.atan2(P[i][1] - c[1], P[i][0] - c[0]))
                q = P[order]
                if not _is_convex_quad(q):
                    return None, n, False
                costs = [np.sum((np.roll(q, -s, axis=0) - self.last) ** 2) for s in range(4)]
                quad = np.roll(q, -int(np.argmin(costs)), axis=0)
            else:
                quad = self._label_cold(P)
            if quad is not None:
                self.ref = quad.copy()
        elif n == 3 and self.last is not None and self.ref is not None:
            # match the 3 points to the 3 nearest labels
            import itertools
            best, best_c = None, 1e9
            for labs in itertools.permutations(range(4), 3):
                cst = sum(np.sum((P[i] - self.last[l]) ** 2) for i, l in enumerate(labs))
                if cst < best_c:
                    best, best_c = labs, cst
            miss = ({0, 1, 2, 3} - set(best)).pop()
            src = np.array([self.ref[l] for l in best])
            dst = P[:3]
            # exact affine map: ref (3 pts) -> current, applied to the missing point
            m = np.c_[src, np.ones(3)]
            try:
                coef = np.linalg.solve(m, dst)
            except np.linalg.LinAlgError:
                return None, n, False
            quad = np.zeros((4, 2))
            for i, l in enumerate(best):
                quad[l] = P[i]
            quad[miss] = np.r_[self.ref[miss], 1.0] @ coef
            if not _is_convex_quad(quad):
                return None, n, False
            estimated = True

        elif n in (1, 2) and self.degraded and self.last is not None and self.ref is not None:
            quad = self._degraded(P)
            estimated = quad is not None

        if quad is None:
            return None, n, False
        self.last, self.t_last = quad, t
        return quad, n, estimated

    def _degraded(self, P: np.ndarray):
        """Estimate the whole quad from 1 or 2 visible LEDs, relative to the last complete frame."""
        import itertools
        n = len(P)
        best, best_c = None, 1e9
        for labs in itertools.permutations(range(4), n):
            c = sum(np.sum((P[i] - self.last[l]) ** 2) for i, l in enumerate(labs))
            if c < best_c:
                best, best_c = labs, c
        if best_c > n * self.MATCH_MAX ** 2:          # too far from anything we know: probably a reflection
            return None
        if n == 2:
            r1, r2 = self.ref[best[0]], self.ref[best[1]]
            zr, zp = complex(*(r2 - r1)), complex(*(P[1] - P[0]))
            if abs(zr) < 1e-9:
                return None
            z = zp / zr                                  # rotation + scale between the reference and now
            if not (0.5 < abs(z) < 2.0) or abs(math.atan2(z.imag, z.real)) > math.radians(60):
                return None
            quad = np.array([[w.real, w.imag] for w in
                             (z * complex(*(q - r1)) + complex(*P[0]) for q in self.ref)])
        else:
            quad = self.ref + (P[0] - self.ref[best[0]])  # translation only
        return quad if _is_convex_quad(quad) else None


def uv_from_quad(quad: np.ndarray) -> np.ndarray | None:
    """Where the camera centre is looking, in the (0..1)^2 frame of the LED rectangle."""
    h = homography_from_4(quad, UNIT_SQUARE)
    return None if h is None else apply_h(h, (0.0, 0.0))


# --------------------------------------------------------------------------- #
# Calibration
# --------------------------------------------------------------------------- #
def target_grid(margin: float = 0.1):
    """9 targets in a serpentine order (less travel between two shots)."""
    xs = (margin, 0.5, 1 - margin)
    out = []
    for r, y in enumerate(xs):
        row = [(x, y) for x in xs]
        out += row if r % 2 == 0 else row[::-1]
    return out


@dataclass
class Calibration:
    matrix: list                      # 3x3: uv -> normalised screen (0..1, y pointing down)
    rms: float = 0.0                  # RMS error, as a fraction of the screen diagonal
    worst: int = -1                   # index of the worst-fitted target
    errors: list = field(default_factory=list)
    created: str = ""
    # area of the aimed screen within the virtual desktop (0..1), for multi-monitor
    region: tuple = (0.0, 0.0, 1.0, 1.0)
    aspect: float = 16 / 9            # width / height of the calibrated screen (used by the relative mouse mode)

    def screen_pos(self, uv) -> tuple[float, float] | None:
        r = apply_h(np.array(self.matrix), uv)
        return None if r is None else (float(r[0]), float(r[1]))


def fit_calibration(uvs, targets, aspect: float = 16 / 9) -> Calibration:
    """Fit uv -> screen. The error is measured in an isotropic frame (diagonal = 1)."""
    h = fit_homography(uvs, targets)
    diag = math.hypot(aspect, 1.0)
    errs = []
    for uv, t in zip(uvs, targets):
        p = apply_h(h, uv)
        errs.append(math.hypot((p[0] - t[0]) * aspect, p[1] - t[1]) / diag if p is not None else 1.0)
    return Calibration(
        matrix=h.tolist(),
        rms=float(math.sqrt(np.mean(np.square(errs)))),
        worst=int(np.argmax(errs)),
        errors=[float(e) for e in errs],
        aspect=float(aspect),
    )


# --------------------------------------------------------------------------- #
# One-Euro filter (adaptive smoothing: steady when still, no lag when moving)
# --------------------------------------------------------------------------- #
class OneEuro:
    def __init__(self, strength: float = 0.35, beta: float = 30.0):
        self.set_strength(strength)
        self.beta = beta
        self.x = self.dx = self.t = None

    def set_strength(self, s: float):
        s = min(max(s, 0.0), 1.0)
        self.off = s <= 0.0
        self.min_cutoff = 4.0 * (0.15 / 4.0) ** s

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        x = np.asarray(x, float)
        if self.off or self.x is None or t - self.t > 0.5:
            self.x, self.dx, self.t = x, np.zeros_like(x), t
            return x
        dt = max(t - self.t, 1e-3)
        dx = (x - self.x) / dt
        self.dx = self.dx + self._alpha(1.0, dt) * (dx - self.dx)
        cutoff = self.min_cutoff + self.beta * np.linalg.norm(self.dx)
        self.x = self.x + self._alpha(cutoff, dt) * (x - self.x)
        self.t = t
        return self.x
