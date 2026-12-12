"""Maths du pointeur : homographies, suivi des 4 LED, modèle de calibration, filtre.

Tout est en numpy pur (pas d'OpenCV) et ne dépend d'aucun matériel : testable seul.

Principe (identique à l'original, mais avec une calibration beaucoup plus simple) :

1. La caméra IR de la Wiimote voit 4 points (les LED autour de l'écran).
2. On calcule l'homographie qui envoie ces 4 points sur le carré unité, puis on
   l'applique au centre de l'image caméra : on obtient ``uv`` = « où la caméra
   regarde, exprimé dans le repère du rectangle de LED ».
3. La calibration apprend une homographie ``A`` (3x3) qui convertit ``uv`` en
   coordonnées écran. Elle absorbe en une seule fois : position réelle des LED,
   décalage du centre de la caméra, parallaxe entre la visée et la caméra.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# Résolution de la caméra IR de la Wiimote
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
    """Homographie exacte à partir de 4 correspondances (système 8x8)."""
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
    """Homographie aux moindres carrés (DLT normalisé + affinage Gauss-Newton)."""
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

    # Affinage sur l'erreur géométrique (celle qui compte : des pixels écran)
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
# Suivi / identification des 4 LED
# --------------------------------------------------------------------------- #
def cam_coords(x: float, y: float) -> np.ndarray:
    """Pixels caméra -> coordonnées centrées, normalisées (hauteur caméra = 1)."""
    return np.array([(x - CAM_W / 2) / CAM_H, (y - CAM_H / 2) / CAM_H])


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _is_convex_quad(q: np.ndarray) -> bool:
    s = [_cross(q[i], q[(i + 1) % 4], q[(i + 2) % 4]) for i in range(4)]
    return all(v > 1e-6 for v in s) or all(v < -1e-6 for v in s)


class QuadTracker:
    """Donne à chaque point IR l'étiquette de sa LED (0..3), image après image.

    Les étiquettes suivent le rectangle de LED : 0,1,2,3 font le tour du
    rectangle. On part de l'hypothèse « arme tenue à peu près droite » au
    démarrage, puis on suit les points d'une image à l'autre : l'orientation ne
    peut donc plus « sauter ». Avec 3 LED visibles, la 4e est reconstruite
    (affine) à partir de la dernière image complète.
    """

    STALE = 0.5  # s sans image exploitable -> on repart de zéro

    def __init__(self):
        self.reset()

    def reset(self):
        self.last: np.ndarray | None = None   # dernière estimation 4x2
        self.ref: np.ndarray | None = None    # dernière image complète réelle
        self.t_last = -1e9

    # -- identification à froid ------------------------------------------------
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
            score = e[0] / (np.linalg.norm(e) + 1e-9)  # l'arête 0->1 doit aller vers +x
            if score > best_s:
                best, best_s = qq, score
        return best

    def update(self, pts, t: float):
        """pts : liste de (x, y) en pixels caméra. Retourne (quad 4x2 | None, nb_points, estimé)."""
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
            # associer les 3 points aux 3 étiquettes les plus proches
            import itertools
            best, best_c = None, 1e9
            for labs in itertools.permutations(range(4), 3):
                cst = sum(np.sum((P[i] - self.last[l]) ** 2) for i, l in enumerate(labs))
                if cst < best_c:
                    best, best_c = labs, cst
            miss = ({0, 1, 2, 3} - set(best)).pop()
            src = np.array([self.ref[l] for l in best])
            dst = P[:3]
            # affine exacte : ref(3 pts) -> courant, appliquée au point manquant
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

        if quad is None:
            return None, n, False
        self.last, self.t_last = quad, t
        return quad, n, estimated


def uv_from_quad(quad: np.ndarray) -> np.ndarray | None:
    """Où regarde le centre de la caméra, dans le repère (0..1)² du rectangle de LED."""
    h = homography_from_4(quad, UNIT_SQUARE)
    return None if h is None else apply_h(h, (0.0, 0.0))


# --------------------------------------------------------------------------- #
# Calibration
# --------------------------------------------------------------------------- #
def target_grid(margin: float = 0.1):
    """9 cibles en serpentin (moins de déplacement entre deux tirs)."""
    xs = (margin, 0.5, 1 - margin)
    out = []
    for r, y in enumerate(xs):
        row = [(x, y) for x in xs]
        out += row if r % 2 == 0 else row[::-1]
    return out


@dataclass
class Calibration:
    matrix: list                      # 3x3 : uv -> écran normalisé (0..1, y vers le bas)
    rms: float = 0.0                  # erreur RMS, en fraction de la diagonale de l'écran
    worst: int = -1                   # indice de la cible la moins bien ajustée
    errors: list = field(default_factory=list)
    created: str = ""
    # zone de l'écran visé dans le bureau virtuel (0..1), pour le multi-écran
    region: tuple = (0.0, 0.0, 1.0, 1.0)

    def screen_pos(self, uv) -> tuple[float, float] | None:
        r = apply_h(np.array(self.matrix), uv)
        return None if r is None else (float(r[0]), float(r[1]))


def fit_calibration(uvs, targets, aspect: float = 16 / 9) -> Calibration:
    """Ajuste uv -> écran. L'erreur est mesurée dans un repère isotrope (diagonale = 1)."""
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
    )


# --------------------------------------------------------------------------- #
# Filtre One-Euro (lissage adaptatif : stable à l'arrêt, sans retard en mouvement)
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
