"""
Full pose estimation from IR blobs → screen coordinates.

Ports the core algorithms from arpruss/wii-lightgun:
  - Homography (4 points)
  - P3P (3 points) via OpenCV solveP3P / AP3P
  - P2PA (2 co-horizontal points) with accelerometer orientation
  - Point identification using accelerometer tilt
  - Sight-line / y-correction parallax
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple, Sequence
from dataclasses import dataclass, field

import numpy as np

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False
    print("[math_pose] OpenCV not found – P3P disabled, falling back to pure homography")

from .wiimote import IRBlob
from .config import LEDConfig
from .one_euro import OneEuroFilter2D

FLOAT = np.float64

# Camera intrinsics (Wiimote IR camera, approximately)
FOCAL_LENGTH_PIXELS = 1363.4
CAMERA_HEIGHT_PIXELS = 768.0
CENTER_X = 512.0
CENTER_Y = 384.0

INTRINSIC = np.array(
    [
        [FOCAL_LENGTH_PIXELS / CAMERA_HEIGHT_PIXELS, 0.0, 0.0],
        [0.0, FOCAL_LENGTH_PIXELS / CAMERA_HEIGHT_PIXELS, 0.0],
        [0.0, 0.0, 1.0],
    ],
    dtype=FLOAT,
)
INTRINSIC_INV = np.linalg.inv(INTRINSIC)

# Runtime flags
USE_P3P = True
USE_P2PA = True
P3P_PROXIMITY_PREFERENCE = False


# ---------------------------------------------------------------------------
# Small math helpers
# ---------------------------------------------------------------------------

def n(v: Sequence[float]) -> np.ndarray:
    v = np.asarray(v, dtype=FLOAT)
    norm = np.linalg.norm(v)
    if norm > 1e-12:
        return v / norm
    return np.zeros(3, dtype=FLOAT)


def cross2D(p: Tuple[float, float], q: Tuple[float, float]) -> float:
    return p[0] * q[1] - p[1] * q[0]


def cos_angle(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.cos(math.atan2(b[1], b[0]) - math.atan2(a[1], a[0]))


def align_vectors(a1, a2, b1, b2) -> np.ndarray:
    """Rotation that maps vectors a1,a2 onto b1,b2."""
    v1 = n(a1)
    u1 = n(b1)
    v2 = n(np.cross(v1, a2))
    u2 = n(np.cross(u1, b2))
    if np.linalg.norm(v2) < 1e-9 or np.linalg.norm(u2) < 1e-9:
        return np.eye(3, dtype=FLOAT)
    v3 = np.cross(v1, v2)
    u3 = np.cross(u1, u2)
    V = np.column_stack((v1, v2, v3))
    U = np.column_stack((u1, u2, u3))
    return V @ U.T


def dist2d_sq(p1, p2) -> float:
    dx = p1[0] - p2[0]
    dy = p1[1] - p2[1]
    return dx * dx + dy * dy


# ---------------------------------------------------------------------------
# Homography
# ---------------------------------------------------------------------------

class Homography:
    def __init__(self, src: Optional[Sequence], dst: Optional[Sequence]):
        if src is None or dst is None:
            self.matrix = None
            return
        src_arr = np.asarray(src, dtype=FLOAT)
        dst_arr = np.asarray(dst, dtype=FLOAT)
        if HAS_CV2:
            self.matrix, _ = cv2.findHomography(src_arr, dst_arr)
        else:
            self.matrix = self._dlt(src_arr, dst_arr)

    @staticmethod
    def _dlt(src: np.ndarray, dst: np.ndarray) -> Optional[np.ndarray]:
        A = []
        for i in range(4):
            x, y = src[i]
            u, v = dst[i]
            A.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
            A.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
        A = np.asarray(A, dtype=FLOAT)
        try:
            _, _, Vt = np.linalg.svd(A)
            H = Vt[-1].reshape(3, 3)
            return H / H[2, 2]
        except np.linalg.LinAlgError:
            return None

    def minimum_scaling_at_origin(self, aspect: float) -> float:
        if self.matrix is None:
            return 1.0
        A = aspect * (self.matrix[0, 0] - self.matrix[0, 2] * self.matrix[2, 0])
        B = aspect * (self.matrix[0, 1] - self.matrix[0, 2] * self.matrix[2, 1])
        C = self.matrix[1, 0] - self.matrix[1, 2] * self.matrix[2, 0]
        D = self.matrix[1, 1] - self.matrix[1, 2] * self.matrix[2, 1]
        S1 = A * A + B * B + C * C + D * D
        u = A * A + B * B - C * C - D * D
        v = A * C + B * D
        S2 = math.sqrt(u * u + v * v)
        return math.sqrt(max(0.0, (S1 - S2) / 2.0))

    def apply(self, xy: Tuple[float, float]) -> Tuple[float, float]:
        if self.matrix is None:
            return xy
        if HAS_CV2:
            out = cv2.perspectiveTransform(
                np.asarray(((xy,),), dtype=FLOAT), self.matrix
            )
            return tuple(out[0, 0])
        else:
            x, y = xy
            vec = self.matrix @ np.array([x, y, 1.0], dtype=FLOAT)
            if abs(vec[2]) < 1e-12:
                return (0.5, 0.5)
            return (float(vec[0] / vec[2]), float(vec[1] / vec[2]))


# ---------------------------------------------------------------------------
# P2PA (two co-horizontal markers)
# ---------------------------------------------------------------------------

def solution_to_xyz(m1, m2, d1, d2, h1, h2) -> np.ndarray:
    if m1[0] > m2[0]:
        m1, m2, d1, d2, h1, h2 = m2, m1, d2, d1, h2, h1
    d = math.hypot(m2[1] - m1[1], m2[0] - m1[0])
    if d < 1e-9:
        return np.array([m1[0], m1[1], h1 + m1[2]], dtype=FLOAT)
    x = m1[0] + (d * d - d2 * d2 + d1 * d1) / (2 * d)
    under = 4 * d * d * d1 * d1 - (d * d - d2 * d2 + d1 * d1) ** 2
    y = m1[1] - math.sqrt(max(0.0, under)) / (2 * d)
    z = h1 + m1[2]
    return np.array([x, y, z], dtype=FLOAT)


def compute_p2pa(m1, m2, cos_beta, rho1, rho2):
    i_is_1 = abs(rho1 - math.pi / 2) > 1e-6
    if i_is_1:
        rho_i, rho_j = rho1, rho2
    else:
        rho_i, rho_j = rho2, rho1
    cot_j = 1.0 / math.tan(rho_j) if abs(math.tan(rho_j)) > 1e-9 else 1e9
    tan_i = math.tan(rho_i)
    cottan = cot_j * tan_i
    a = 1 - 2 * cos_beta * cottan + cottan * cottan
    d = math.hypot(m2[1] - m1[1], m2[0] - m1[0])
    if a <= 0:
        a = 1e-9
    dj = d / math.sqrt(a)
    di = dj * cot_j * tan_i
    hj = -dj * cot_j
    hi = hj
    if i_is_1:
        return di, dj, hi, hj
    return dj, di, hj, hi


def pointer_position_2led(
    p1, p2, led1, led2, gravity: Optional[np.ndarray], cfg: LEDConfig
) -> Optional[Tuple[float, float]]:
    """P2PA or simple 2-point fallback."""
    dir1_orig = np.array(
        [p1[0] * CAMERA_HEIGHT_PIXELS, FOCAL_LENGTH_PIXELS, p1[1] * CAMERA_HEIGHT_PIXELS],
        dtype=FLOAT,
    )
    dir2_orig = np.array(
        [p2[0] * CAMERA_HEIGHT_PIXELS, FOCAL_LENGTH_PIXELS, p2[1] * CAMERA_HEIGHT_PIXELS],
        dtype=FLOAT,
    )
    avg_height = (led1[1] + led2[1]) / 2.0
    led_offset = getattr(cfg, "led_offset", 0.0)
    m1 = (led1[0] * cfg.aspect, led_offset, avg_height)
    m2 = (led2[0] * cfg.aspect, led_offset, avg_height)

    if gravity is not None and USE_P2PA:
        down = np.array([0.0, 0.0, -1.0], dtype=FLOAT)
        a = -gravity
        prod = np.cross(a, down)
        rot = align_vectors(down, prod, a, prod)
        dir1 = rot @ dir1_orig
        dir2 = rot @ dir2_orig
        d1 = math.hypot(dir1[0], dir1[1])
        d2 = math.hypot(dir2[0], dir2[1])
        h1 = -dir1[2]
        h2 = -dir2[2]
        cos_b = cos_angle((dir1[0], dir1[1]), (dir2[0], dir2[1]))
        rho1 = math.pi - math.atan2(d1, h1)
        rho2 = math.pi - math.atan2(d2, h2)
        camera_pos = solution_to_xyz(m1, m2, *compute_p2pa(m1, m2, cos_b, rho1, rho2))
    else:
        # Simple assumption: gun on the ray from screen center
        ray_angle = math.acos(
            np.clip(
                dir1_orig.dot(dir2_orig)
                / (np.linalg.norm(dir1_orig) * np.linalg.norm(dir2_orig) + 1e-12),
                -1.0,
                1.0,
            )
        )
        led_span = abs(led1[0] - led2[0]) * cfg.aspect
        cam_dist_led = led_span / (2.0 * math.tan(ray_angle / 2.0) + 1e-12)
        h = avg_height - 0.5
        if h < cam_dist_led:
            cam_dist_center = math.sqrt(max(0.0, cam_dist_led * cam_dist_led - h * h))
        else:
            cam_dist_center = cam_dist_led
        camera_pos = np.array([cfg.aspect * 0.5, -cam_dist_center, 0.5], dtype=FLOAT)

    dir1_obj = np.array(m1, dtype=FLOAT) - camera_pos
    dir2_obj = np.array(m2, dtype=FLOAT) - camera_pos
    cam_to_obj = align_vectors(dir1_obj, dir2_obj, dir1_orig, dir2_orig)
    pointing = cam_to_obj @ np.array([0.0, 1.0, 0.0], dtype=FLOAT)
    y_corr = cam_to_obj @ np.array([0.0, 0.0, cfg.y_correction], dtype=FLOAT)
    camera_pos = camera_pos + y_corr

    dy = -camera_pos[1]
    if abs(pointing[1]) < 1e-9:
        return None
    t = dy / pointing[1]
    x = camera_pos[0] + t * pointing[0]
    z = camera_pos[2] + t * pointing[2]
    return (x / cfg.aspect, z)


# ---------------------------------------------------------------------------
# Point identification (uses accelerometer tilt)
# ---------------------------------------------------------------------------

def identify_points(
    points: List[Tuple[float, float]], last_angle: float
) -> List[Optional[int]]:
    """Return for each detected point the LED index (0=TL,1=TR,2=BR,3=BL) or None."""
    n = len(points)
    identified = [None] * n
    if n < 2:
        return identified

    rot = last_angle - math.pi / 2
    c, s = math.cos(rot), math.sin(rot)

    def rotate(p):
        return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)

    rp = [rotate(p) for p in points]

    def abs_slope(a, b):
        if abs(a[0] - b[0]) < 1e-9:
            return math.inf
        return abs((b[1] - a[1]) / (b[0] - a[0]))

    if n == 2:
        if abs_slope(rp[0], rp[1]) < 0.75:
            if rp[0][1] < 0 and rp[1][1] < 0:
                if rp[0][0] < rp[1][0]:
                    identified[0], identified[1] = 0, 1
                else:
                    identified[0], identified[1] = 1, 0
            elif rp[0][1] > 0 and rp[1][1] > 0:
                if rp[0][0] < rp[1][0]:
                    identified[0], identified[1] = 3, 2
                else:
                    identified[0], identified[1] = 2, 3
        return identified

    # 3 or 4 points
    cx = sum(p[0] for p in points) / n
    cy = sum(p[1] for p in points) / n
    ordered = sorted(range(n), key=lambda i: math.atan2(points[i][1] - cy, points[i][0] - cx))

    if n == 4:
        for i in range(4):
            j = (i + 1) % 4
            k = (i + 2) % 4
            p = (
                points[ordered[j]][0] - points[ordered[i]][0],
                points[ordered[j]][1] - points[ordered[i]][1],
            )
            q = (
                points[ordered[k]][0] - points[ordered[j]][0],
                points[ordered[k]][1] - points[ordered[j]][1],
            )
            if cross2D(p, q) <= 0:
                return identified

    min_slope = math.inf
    min_idx = 0
    for i in range(n):
        j = (i + 1) % n
        slope = abs_slope(rp[ordered[i]], rp[ordered[j]])
        if slope < min_slope:
            min_slope = slope
            min_idx = i

    i = min_idx
    j = (min_idx + 1) % n
    k = (min_idx + 2) % n

    if n == 4:
        l = (min_idx + 3) % n
        if rp[ordered[j]][0] < rp[ordered[i]][0]:
            identified[ordered[i]] = 2
            identified[ordered[j]] = 3
            if 2 * rp[ordered[k]][0] < (rp[ordered[i]][0] + rp[ordered[j]][0]):
                identified[ordered[k]] = 0
                identified[ordered[l]] = 1
            else:
                identified[ordered[k]] = 1
                identified[ordered[l]] = 0
        else:
            identified[ordered[i]] = 0
            identified[ordered[j]] = 1
            if 2 * rp[ordered[k]][0] < (rp[ordered[i]][0] + rp[ordered[j]][0]):
                identified[ordered[k]] = 3
                identified[ordered[l]] = 2
            else:
                identified[ordered[k]] = 2
                identified[ordered[l]] = 3
    else:
        if rp[ordered[j]][0] < rp[ordered[i]][0]:
            identified[ordered[i]] = 2
            identified[ordered[j]] = 3
            if 2 * rp[ordered[k]][0] < (rp[ordered[i]][0] + rp[ordered[j]][0]):
                identified[ordered[k]] = 0
            else:
                identified[ordered[k]] = 1
        else:
            identified[ordered[i]] = 0
            identified[ordered[j]] = 1
            if 2 * rp[ordered[k]][0] < (rp[ordered[i]][0] + rp[ordered[j]][0]):
                identified[ordered[k]] = 3
            else:
                identified[ordered[k]] = 2

    return identified


# ---------------------------------------------------------------------------
# P3P / 4-point solve
# ---------------------------------------------------------------------------

def pixel_to_world(u: float, v: float, R: np.ndarray, tvec: np.ndarray) -> np.ndarray:
    uv = np.array([[u], [v], [1.0]], dtype=FLOAT)
    ray_cam = INTRINSIC_INV @ uv
    R_inv = R.T
    ray_world = R_inv @ ray_cam
    cam_pos = -R_inv @ tvec
    if abs(ray_world[2, 0]) < 1e-12:
        return np.array([0.5, 0.5], dtype=FLOAT)
    s = -cam_pos[2, 0] / ray_world[2, 0]
    world = cam_pos + s * ray_world
    return world.ravel()[:2]


def pointer_position_34(
    points: List[Optional[Tuple[float, float]]],
    cfg: LEDConfig,
    last_accel: np.ndarray,
    last_camera_pos: Optional[np.ndarray] = None,
) -> Optional[Tuple[float, float]]:
    if not HAS_CV2:
        valid = [(i, p) for i, p in enumerate(points) if p is not None]
        if len(valid) < 4:
            return None
        src = np.array([p for _, p in valid], dtype=FLOAT)
        dst = np.array([cfg.positions[i] for i, _ in valid], dtype=FLOAT)
        H = Homography(src, dst)
        cy = CENTER_Y + cfg.y_correction * CAMERA_HEIGHT_PIXELS
        return H.apply((CENTER_X, cy))

    source = []
    dest = []
    for i, p in enumerate(points):
        if p is not None:
            source.append(
                [
                    cfg.positions[i][0] * cfg.aspect,
                    cfg.positions[i][1],
                    getattr(cfg, "led_offset", 0.0),
                ]
            )
            dest.append(p)
    count = len(source)
    if count < 3:
        return None

    source = np.asarray(source, dtype=FLOAT)
    dest = np.asarray(dest, dtype=FLOAT)
    accel = n((-last_accel[0], last_accel[2], last_accel[1]))

    if count == 3:
        ok, rvecs, tvecs = cv2.solveP3P(
            source, dest, INTRINSIC, None, flags=cv2.SOLVEPNP_AP3P
        )
        if not ok:
            return None
        best = None
        if last_camera_pos is None or not P3P_PROXIMITY_PREFERENCE:
            best_dist = math.inf
            for i, (rvec, tvec) in enumerate(zip(rvecs, tvecs)):
                if np.isnan(tvec[0]):
                    continue
                R, _ = cv2.Rodrigues(rvec)
                vert = R[:, 1]
                d = np.linalg.norm(accel - vert)
                if d < best_dist:
                    best_dist = d
                    best = i
        else:
            best_dist = math.inf
            for i, tvec in enumerate(tvecs):
                if np.isnan(tvec[0]):
                    continue
                d = np.linalg.norm(tvec - last_camera_pos)
                if d < best_dist:
                    best_dist = d
                    best = i
        if best is None:
            return None
        rvec, tvec = rvecs[best], tvecs[best]
    else:
        ok, rvec, tvec = cv2.solvePnP(
            source, dest, INTRINSIC, None, flags=cv2.SOLVEPNP_AP3P
        )
        if not ok:
            return None

    R, _ = cv2.Rodrigues(rvec)
    out = pixel_to_world(0.0, 0.0, R, tvec)
    out[1] -= cfg.y_correction
    return (float(out[0] / cfg.aspect), float(out[1]))


# ---------------------------------------------------------------------------
# Public solver
# ---------------------------------------------------------------------------

@dataclass
class PointerSolver:
    led: LEDConfig
    # 1€ filter parameters (see one_euro.py)
    min_cutoff: float = 1.5      # lower = smoother when slow
    beta: float = 0.007          # higher = less lag when fast
    d_cutoff: float = 1.0
    use_p3p: bool = True
    use_p2pa: bool = True

    _last_pos: Optional[Tuple[float, float]] = field(default=None, init=False)
    _last_accel: np.ndarray = field(
        default_factory=lambda: np.array([0.0, 0.0, 1.0], dtype=FLOAT), init=False
    )
    _last_angle: float = field(default=math.pi / 2, init=False)
    _last_quad: Optional[List] = field(default=None, init=False)
    _last_camera_pos: Optional[np.ndarray] = field(default=None, init=False)
    _accel_time: float = field(default=-1.0, init=False)
    _filter: Optional["OneEuroFilter2D"] = field(default=None, init=False)

    def update_config(self, led_cfg: LEDConfig):
        self.led = led_cfg

    def update_accel(self, accel: Tuple[float, float, float], timestamp: float):
        a = np.asarray(accel, dtype=FLOAT)
        mag = np.linalg.norm(a)
        if 0.8 <= mag <= 1.2:
            if self._accel_time >= 0:
                dt = min(max(timestamp - self._accel_time, 0.01), 0.1)
                alpha = math.exp(-2.0 * math.pi * 12.0 * dt)
                a = alpha * self._last_accel + (1 - alpha) * a
            self._last_accel = a
            self._accel_time = timestamp
            try:
                self._last_angle = math.atan2(a[2], a[0])
            except Exception:
                pass
        else:
            self._accel_time = timestamp

    def _normalize_blobs(
        self, blobs: List[Optional[IRBlob]]
    ) -> List[Optional[Tuple[float, float]]]:
        out = []
        for b in blobs:
            if b is None or not getattr(b, "valid", True):
                out.append(None)
            else:
                x = (b.x - CENTER_X) / CAMERA_HEIGHT_PIXELS
                y = (b.y - CENTER_Y) / CAMERA_HEIGHT_PIXELS
                out.append((x, y))
        return out

    def solve(
        self, blobs: List[Optional[IRBlob]]
    ) -> Optional[Tuple[float, float]]:
        global USE_P3P, USE_P2PA
        USE_P3P = self.use_p3p
        USE_P2PA = self.use_p2pa

        norm = self._normalize_blobs(blobs)
        valid = [p for p in norm if p is not None]
        count = len(valid)

        if count < 2:
            return self._last_pos

        identified = identify_points(valid, self._last_angle)
        pos = None

        if count == 4 and None not in identified:
            quad: List[Optional[Tuple[float, float]]] = [None] * 4
            for i, idx in enumerate(identified):
                if idx is not None:
                    quad[idx] = valid[i]
            self._last_quad = quad
            pos = pointer_position_34(
                quad, self.led, self._last_accel, self._last_camera_pos
            )
        elif count == 3 and self.use_p3p and HAS_CV2:
            pos = pointer_position_34(
                valid + [None], self.led, self._last_accel, self._last_camera_pos
            )
        elif count >= 2:
            id2 = identify_points(valid[:2] if count == 2 else valid, self._last_angle)
            if 0 in id2 and 1 in id2:
                i0 = id2.index(0)
                i1 = id2.index(1)
                pos = pointer_position_2led(
                    valid[i0], valid[i1],
                    self.led.positions[0], self.led.positions[1],
                    self._last_accel if self.use_p2pa else None,
                    self.led,
                )
            elif 2 in id2 and 3 in id2:
                i2 = id2.index(2)
                i3 = id2.index(3)
                pos = pointer_position_2led(
                    valid[i2], valid[i3],
                    self.led.positions[2], self.led.positions[3],
                    self._last_accel if self.use_p2pa else None,
                    self.led,
                )
            elif count >= 4:
                src = np.array(valid[:4], dtype=FLOAT)
                dst = np.array(self.led.positions[:4], dtype=FLOAT)
                H = Homography(src, dst)
                cy = CENTER_Y + self.led.y_correction * CAMERA_HEIGHT_PIXELS
                pos = H.apply((CENTER_X, cy))
            else:
                pos = self._last_pos
        else:
            pos = self._last_pos

        if pos is None:
            return self._last_pos

        x = max(0.0, min(1.0, pos[0]))
        y = max(0.0, min(1.0, pos[1]))

        # Apply 1€ filter (adaptive low-pass)
        if self._filter is None:
            self._filter = OneEuroFilter2D(
                min_cutoff=self.min_cutoff,
                beta=self.beta,
                d_cutoff=self.d_cutoff,
            )
        x, y = self._filter((x, y))

        self._last_pos = (x, y)
        return self._last_pos
