import math
import random

import numpy as np
import pytest

from wiilightgun.calibration import CalibrationSession
from wiilightgun.config import load_config
from wiilightgun.engine import Engine
from wiilightgun.geometry import (Calibration, OneEuro, QuadTracker, apply_h, fit_calibration, fit_homography,
                                  homography_from_4, uv_from_quad)
from wiilightgun.sim import SimWiimote

DIAG = math.hypot(16 / 9, 1)


def calibrated(sim, seed=1):
    cs, t, rng = CalibrationSession(), 0.0, random.Random(seed)
    for tx, ty in cs.targets:
        for _ in range(60):
            sim.set_aim(tx + rng.gauss(0, 0.002), ty + rng.gauss(0, 0.002))
            f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
        assert cs.capture(t)
    return cs.fit(), t


def test_homography_roundtrip():
    h0 = np.array([[1.1, 0.2, 3], [-0.1, 0.9, 1], [0.001, 0.002, 1]])
    src = np.random.default_rng(0).uniform(0, 10, (12, 2))
    dst = np.array([apply_h(h0, p) for p in src])
    h = fit_homography(src, dst)
    assert np.allclose([apply_h(h, p) for p in src], dst, atol=1e-6)
    h4 = homography_from_4(src[:4], dst[:4])
    assert np.allclose(apply_h(h4, src[7]), dst[7], atol=1e-6)


def test_fit_is_accurate_and_generalises():
    sim = SimWiimote(seed=3, distance=3.5)
    cal, t = calibrated(sim)
    assert cal.rms < 0.005
    rng, tr, errs = random.Random(9), QuadTracker(), []
    for i in range(300):
        ax, ay = rng.uniform(0.05, 0.95), rng.uniform(0.05, 0.95)
        sim.set_aim(ax, ay); f = sim.frame()
        quad, n, est = tr.update(f.ir, t + i)   # t espacés -> étiquetage « à froid » à chaque fois
        p = cal.screen_pos(uv_from_quad(quad))
        errs.append(math.hypot((p[0] - ax) * 16 / 9, p[1] - ay) / DIAG)
    assert np.mean(errs) < 0.004 and max(errs) < 0.012


@pytest.mark.parametrize("roll", [-25, 0, 20])
def test_labeling_independent_of_point_order_and_roll(roll):
    sim = SimWiimote(seed=4, roll_deg=roll, distance=3.6)
    cal, t = calibrated(sim)
    sim.set_aim(0.3, 0.7)
    seen = set()
    for i in range(20):                      # l'ordre des points est mélangé à chaque image
        f = sim.frame()
        quad, _, _ = QuadTracker().update(f.ir, 1000.0 + i)
        seen.add(tuple(np.round(cal.screen_pos(uv_from_quad(quad)), 2)))
    assert len(seen) == 1


def test_three_leds_reconstruction():
    sim = SimWiimote(seed=5, distance=3.6, noise_px=0.2)
    cal, t = calibrated(sim)
    tr = QuadTracker()
    sim.set_aim(0.5, 0.5)
    for i in range(10):
        f = sim.frame(); tr.update(f.ir, t + i * 0.01)
    f = sim.frame()
    full, _, _ = tr.update(f.ir, t + 0.2)
    p_full = cal.screen_pos(uv_from_quad(full))
    q, n, est = tr.update(f.ir[:3], t + 0.21)     # une LED sort du champ
    assert n == 3 and est
    p3 = cal.screen_pos(uv_from_quad(q))
    assert math.dist(p_full, p3) < 0.01


def test_one_euro_reduces_jitter_but_follows_motion():
    rng = np.random.default_rng(1)
    f = OneEuro(0.5)
    still = [f(np.array([0.5, 0.5]) + rng.normal(0, 0.002, 2), i * 0.01) for i in range(300)]
    assert np.std([p[0] for p in still[100:]]) < 0.0007
    out = None
    for i in range(30):                        # mouvement rapide : le retard doit rester faible
        out = f(np.array([0.5 + i * 0.01, 0.5]), 3.0 + i * 0.01)
    assert abs(out[0] - 0.79) < 0.05


def test_engine_end_to_end_buttons_and_pointer():
    cfg = load_config()
    sim = SimWiimote(seed=6, distance=3.6)
    cal, t = calibrated(sim)
    eng = Engine(sim, cfg, calibration=cal, dry_run=True)
    eng.start()
    sim.set_aim(0.25, 0.8)
    for _ in range(5):
        eng.on_frame(sim.frame())
    assert abs(eng.dev.pos[0] - 0.25) < 0.01 and abs(eng.dev.pos[1] - 0.8) < 0.01
    sim.press("b"); eng.on_frame(sim.frame()); sim.release("b"); eng.on_frame(sim.frame())
    from evdev import ecodes
    assert eng.dev.log == [(ecodes.BTN_LEFT, True), (ecodes.BTN_LEFT, False)]
    assert sim.rumbles == 1
    # couche « minus »
    sim.press("minus"); eng.on_frame(sim.frame()); sim.press("a"); eng.on_frame(sim.frame())
    assert eng.dev.log[-1] == (ecodes.KEY_F1, True)
    sim.release("minus"); eng.on_frame(sim.frame()); sim.release("a"); eng.on_frame(sim.frame())
    assert eng.dev.log[-1] == (ecodes.KEY_F1, False)   # relâché sur la bonne touche malgré le changement de couche
    eng.stop()


def test_calibration_session_pre_press_window_ignores_trigger_jerk():
    sim = SimWiimote(seed=7, distance=3.6, noise_px=0.1)
    cs = CalibrationSession(); t = 0.0
    sim.set_aim(0.1, 0.1)
    for _ in range(40):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    for _ in range(3):                         # l'appui fait bouger l'arme juste après
        sim.set_aim(0.1 + 0.05, 0.1 + 0.05)
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.capture(t)
    uv_true = None
    sim.set_aim(0.1, 0.1)
    quad, _, _ = QuadTracker().update(sim.frame().ir, 99.0)
    uv_true = uv_from_quad(quad)
    assert np.linalg.norm(cs.samples[0] - uv_true) < 0.005


def test_auto_capture_needs_motion_then_stillness():
    sim = SimWiimote(seed=8, distance=3.6)
    cs = CalibrationSession(); t = 0.0
    sim.set_aim(0.1, 0.1)
    for _ in range(150):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.auto_progress(t) >= 1.0 and cs.capture_auto(t)
    for _ in range(150):                       # on n'a pas bougé : la cible suivante ne doit pas se déclencher seule
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.auto_progress(t) == 0.0
    sim.set_aim(0.5, 0.1)
    for _ in range(150):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.auto_progress(t) >= 1.0


def _feed_with_dropouts(cs, sim, t, n, rng, p_drop):
    """Image par image ; avec probabilité p_drop, une LED aléatoire disparaît (LED instable)."""
    for _ in range(n):
        f = sim.frame()
        pts = list(f.ir)
        if pts and rng.random() < p_drop:
            pts.pop(rng.randrange(len(pts)))
        f.ir, f.t = pts, t
        t += 0.01
        cs.feed(f)
    return t


def test_brief_dropouts_do_not_flicker_status_and_capture_still_works():
    sim = SimWiimote(seed=11, distance=3.6)
    cs, rng = CalibrationSession(), random.Random(2)
    sim.set_aim(0.5, 0.5)
    t = 0.0
    states = []
    for _ in range(300):                       # ~25 % des images perdent une LED
        t = _feed_with_dropouts(cs, sim, t, 1, rng, 0.25)
        states.append(cs.led_ok)
    assert all(states[30:])                    # l'état ne clignote plus
    assert len(cs.display_pts) == 4            # la vue caméra non plus
    assert 0.6 < cs.stability < 0.9            # mais l'instabilité est mesurée et signalée
    assert cs.capture(t)                       # une capture reste possible


def test_led_lost_longer_than_grace_is_reported_and_capture_refused():
    sim = SimWiimote(seed=12, distance=3.6)
    cs, t = CalibrationSession(), 0.0
    sim.set_aim(0.5, 0.5)
    for _ in range(50):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.led_ok
    for _ in range(50):                        # 0,5 s sans LED
        f = sim.frame(); f.ir, f.t = f.ir[:2], t; t += 0.01; cs.feed(f)
    assert not cs.led_ok
    assert not cs.capture(t)
    assert cs.stability < 0.9


def test_calibration_accuracy_unaffected_by_dropouts():
    sim = SimWiimote(seed=13, distance=3.6)
    cs, rng, t = CalibrationSession(), random.Random(3), 0.0
    for tx, ty in cs.targets:
        sim.set_aim(tx, ty)
        t = _feed_with_dropouts(cs, sim, t, 80, rng, 0.2)
        assert cs.capture(t)
    assert cs.fit().rms < 0.005


def test_larger_target_margin_allows_calibration_when_corner_leds_leave_the_view():
    def run(margin):
        sim = SimWiimote(seed=3, distance=2.4)
        cs, t = CalibrationSession(margin=margin), 0.0
        for tx, ty in cs.targets:
            sim.set_aim(tx, ty)
            for _ in range(40):
                f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
            if not cs.capture(t):
                return None
        return cs.fit(), sim
    assert run(0.10) is None                      # LED hors champ dans les coins
    cal, sim = run(0.20)                          # avec 20 % de marge : ça passe
    assert cal.rms < 0.005
    sim.set_aim(0.10, 0.90)                       # hors du carré des cibles (extrapolation) : reste précis
    q, _, _ = QuadTracker().update(sim.frame().ir, 900.0)
    assert q is not None
    p = cal.screen_pos(uv_from_quad(q))
    assert math.hypot((p[0] - 0.10) * 16 / 9, p[1] - 0.90) / DIAG < 0.006
