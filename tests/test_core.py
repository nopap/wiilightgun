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
        quad, n, est = tr.update(f.ir, t + i)   # widely spaced t -> "cold" labelling every time
        p = cal.screen_pos(uv_from_quad(quad))
        errs.append(math.hypot((p[0] - ax) * 16 / 9, p[1] - ay) / DIAG)
    assert np.mean(errs) < 0.004 and max(errs) < 0.012


@pytest.mark.parametrize("roll", [-25, 0, 20])
def test_labeling_independent_of_point_order_and_roll(roll):
    sim = SimWiimote(seed=4, roll_deg=roll, distance=3.6)
    cal, t = calibrated(sim)
    sim.set_aim(0.3, 0.7)
    seen = set()
    for i in range(20):                      # the point order is shuffled on every frame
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
    q, n, est = tr.update(f.ir[:3], t + 0.21)     # one LED leaves the field of view
    assert n == 3 and est
    p3 = cal.screen_pos(uv_from_quad(q))
    assert math.dist(p_full, p3) < 0.01


def test_one_euro_reduces_jitter_but_follows_motion():
    rng = np.random.default_rng(1)
    f = OneEuro(0.5)
    still = [f(np.array([0.5, 0.5]) + rng.normal(0, 0.002, 2), i * 0.01) for i in range(300)]
    assert np.std([p[0] for p in still[100:]]) < 0.0007
    out = None
    for i in range(30):                        # fast movement: the lag must stay small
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
    # "minus" layer
    sim.press("minus"); eng.on_frame(sim.frame()); sim.press("a"); eng.on_frame(sim.frame())
    assert eng.dev.log[-1] == (ecodes.KEY_F1, True)
    sim.release("minus"); eng.on_frame(sim.frame()); sim.release("a"); eng.on_frame(sim.frame())
    assert eng.dev.log[-1] == (ecodes.KEY_F1, False)   # released on the right key despite the layer change
    eng.stop()


def test_calibration_session_pre_press_window_ignores_trigger_jerk():
    sim = SimWiimote(seed=7, distance=3.6, noise_px=0.1)
    cs = CalibrationSession(); t = 0.0
    sim.set_aim(0.1, 0.1)
    for _ in range(40):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    for _ in range(3):                         # the trigger pull moves the gun right after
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
    for _ in range(150):                       # we did not move: the next target must not fire by itself
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.auto_progress(t) == 0.0
    sim.set_aim(0.5, 0.1)
    for _ in range(150):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.auto_progress(t) >= 1.0


def _feed_with_dropouts(cs, sim, t, n, rng, p_drop):
    """Frame by frame; with probability p_drop a random LED disappears (unstable LED)."""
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
    for _ in range(300):                       # ~25 % of the frames lose one LED
        t = _feed_with_dropouts(cs, sim, t, 1, rng, 0.25)
        states.append(cs.led_ok)
    assert all(states[30:])                    # the status no longer flickers
    assert len(cs.display_pts) == 4            # neither does the camera view
    assert 0.6 < cs.stability < 0.9            # but the instability is measured and reported
    assert cs.capture(t)                       # a capture is still possible


def test_led_lost_longer_than_grace_is_reported_and_capture_refused():
    sim = SimWiimote(seed=12, distance=3.6)
    cs, t = CalibrationSession(), 0.0
    sim.set_aim(0.5, 0.5)
    for _ in range(50):
        f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
    assert cs.led_ok
    for _ in range(50):                        # 0.5 s without LEDs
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
    assert run(0.10) is None                      # LEDs out of view in the corners
    cal, sim = run(0.20)                          # with a 20 % margin: it works
    assert cal.rms < 0.005
    sim.set_aim(0.10, 0.90)                       # outside the target square (extrapolation): still accurate
    q, _, _ = QuadTracker().update(sim.frame().ir, 900.0)
    assert q is not None
    p = cal.screen_pos(uv_from_quad(q))
    assert math.hypot((p[0] - 0.10) * 16 / 9, p[1] - 0.90) / DIAG < 0.006


def test_engine_health_reports_silence_and_lost_leds():
    sim = SimWiimote(seed=31, distance=3.6)
    cal, _ = calibrated(sim)
    eng = Engine(sim, load_config(), calibration=cal, dry_run=True)
    eng.start()
    sim.set_aim(0.5, 0.5)
    eng.on_frame(sim.frame())
    import time as _t
    assert eng.health(_t.monotonic())[0] == "ok"
    assert eng.health(_t.monotonic() + 5)[0] == "silent"          # no more frames
    f = sim.frame(); f.ir = []                                    # LEDs off: frames still arrive, without points
    eng.on_frame(f)
    kind, secs = eng.health(eng.last_frame + 0.5 + 0)
    eng.last_pointer -= 5
    assert eng.health(_t.monotonic())[0] == "lost"
    eng.stop()


def test_listener_exception_is_reported_once():
    sim = SimWiimote(seed=32)
    msgs = []
    sim.on_error = msgs.append
    sim.add_listener(lambda f: 1 / 0)
    for _ in range(20):
        sim._emit(sim.frame())
    assert len(msgs) == 1 and "ZeroDivisionError" in msgs[0]


# ---- --hotd preset ---------------------------------------------------------------------------------
def _hotd_engine(seed):
    from wiilightgun.presets import apply_preset
    sim = SimWiimote(seed=seed, distance=3.6, noise_px=0.2)
    cal, _ = calibrated(sim)
    eng = Engine(sim, apply_preset(load_config(), "hotd"), calibration=cal, dry_run=True)
    eng.start()
    return sim, eng


def _run(sim, eng, aim, t0, frames, lose_leds=False):
    """Feed `frames` frames (10 ms apart, with a controlled clock) at `aim`; returns the next time."""
    sim.set_aim(*aim)
    t = t0
    for _ in range(frames):
        f = sim.frame()
        f.t = t
        if lose_leds:
            f.ir = []
        eng.on_frame(f)
        t += 0.01
    return t


def test_hotd_button_mapping():
    from evdev import ecodes
    sim, eng = _hotd_engine(41)
    for name, key in (("one", ecodes.KEY_1), ("two", ecodes.KEY_2), ("a", ecodes.KEY_5), ("b", ecodes.BTN_LEFT)):
        sim.press(name); eng.on_frame(sim.frame()); sim.release(name); eng.on_frame(sim.frame())
        assert eng.dev.log[-2:] == [(key, True), (key, False)], name
    assert not any(code == ecodes.BTN_RIGHT for code, _ in eng.dev.log)   # A is key 5 now, not a right click
    eng.stop()


def test_hotd_right_click_when_pointer_leaves_the_screen_once_per_exit():
    from evdev import ecodes
    sim, eng = _hotd_engine(42)
    t = _run(sim, eng, (0.5, 0.5), 0.0, 30)
    assert eng.dev.log == []                                    # nothing while on screen
    t = _run(sim, eng, (0.5, 1.15), t, 30)                      # gun lowered below the screen
    clicks = [e for e in eng.dev.log if e[0] == ecodes.BTN_RIGHT]
    assert clicks == [(ecodes.BTN_RIGHT, True), (ecodes.BTN_RIGHT, False)]   # one click, already released
    t = _run(sim, eng, (0.5, 1.15), t, 100)                     # staying off-screen: no repeated clicks
    assert len([e for e in eng.dev.log if e[0] == ecodes.BTN_RIGHT]) == 2
    t = _run(sim, eng, (0.5, 0.5), t, 30)                       # back on screen: re-armed
    t = _run(sim, eng, (-0.12, 0.5), t, 30)                     # left side this time
    assert len([e for e in eng.dev.log if e[0] == ecodes.BTN_RIGHT]) == 4
    eng.stop()


def test_hotd_reload_when_leds_vanish_near_an_edge_but_not_in_the_middle():
    from evdev import ecodes
    sim, eng = _hotd_engine(43)
    t = _run(sim, eng, (0.5, 0.5), 0.0, 30)
    t = _run(sim, eng, (0.5, 0.5), t, 50, lose_leds=True)       # LEDs flicker out in mid-screen: no reload
    assert eng.dev.log == []
    t = _run(sim, eng, (0.5, 0.92), t, 30)                      # aim near the bottom edge...
    t = _run(sim, eng, (0.5, 0.92), t, 5, lose_leds=True)       # ...a 50 ms dropout is ignored
    assert eng.dev.log == []
    t = _run(sim, eng, (0.5, 0.92), t, 20, lose_leds=True)      # ...but a real loss near the edge = gun lowered
    assert (ecodes.BTN_RIGHT, True) in eng.dev.log
    eng.stop()


def test_offscreen_click_is_released_on_stop_and_disabled_by_default():
    from evdev import ecodes
    sim, eng = _hotd_engine(44)
    t = _run(sim, eng, (0.5, 0.5), 0.0, 20)
    _run(sim, eng, (0.5, 1.15), t, 2)                           # pressed, not yet released
    assert eng.dev.log[-1] == (ecodes.BTN_RIGHT, True)
    eng.stop()
    assert eng.dev.log[-1] == (ecodes.BTN_RIGHT, False)         # never left stuck
    sim2 = SimWiimote(seed=45, distance=3.6)
    cal, _ = calibrated(sim2)
    plain = Engine(sim2, load_config(), calibration=cal, dry_run=True)   # no preset
    plain.start()
    _run(sim2, plain, (0.5, 1.15), 0.0, 30)
    assert plain.dev.log == []
    plain.stop()


def test_unknown_key_in_config_is_ignored_not_fatal(capsys):
    cfg = load_config()
    cfg["buttons_minus"]["home"] = "frobnicate"                 # a typo / key that does not exist
    sim = SimWiimote(seed=46)
    cal, _ = calibrated(sim)
    eng = Engine(sim, cfg, calibration=cal, dry_run=True)
    assert "home" not in eng._map_minus
    assert "ignoring mapping" in capsys.readouterr().err


# ---- degraded tracking (1-2 LEDs in view) ------------------------------------------------------
def _hide_far_leds(points, keep):
    """Keep only the `keep` LEDs with the smallest image y (the ones nearest the top of the camera image)."""
    return sorted(points, key=lambda p: p[1])[:keep]


@pytest.mark.parametrize("keep,tol", [(2, 0.004), (1, 0.01)])
def test_degraded_tracking_follows_aim_with_two_or_one_leds(keep, tol):
    sim = SimWiimote(seed=51, distance=3.6, noise_px=0.2)
    cal, t = calibrated(sim)
    tr = QuadTracker(degraded=True)
    sim.set_aim(0.5, 0.5)
    for i in range(10):
        f = sim.frame(); tr.update(f.ir, t + i * 0.01)             # establish a full reference frame
    t += 0.2
    worst = 0.0
    for k in range(1, 21):                                       # aim moves up while the lower LEDs drop out of view
        ay = 0.5 - 0.02 * k
        sim.set_aim(0.5, ay)
        f = sim.frame()
        quad, n, est = tr.update(_hide_far_leds(f.ir, keep), t + k * 0.01)
        assert quad is not None and est and n == keep
        p = cal.screen_pos(uv_from_quad(quad))
        worst = max(worst, math.hypot((p[0] - 0.5) * 16 / 9, p[1] - ay) / DIAG)
    assert worst < tol


def test_degraded_tracking_is_off_by_default_and_rejects_outliers():
    sim = SimWiimote(seed=52, distance=3.6)
    cal, t = calibrated(sim)
    sim.set_aim(0.5, 0.5)
    plain, deg = QuadTracker(), QuadTracker(degraded=True)
    for i in range(10):
        f = sim.frame(); plain.update(f.ir, t + i * 0.01); deg.update(f.ir, t + i * 0.01)
    t += 0.2
    two = _hide_far_leds(sim.frame().ir, 2)
    assert plain.update(two, t)[0] is None                       # default behaviour unchanged
    assert deg.update(two, t)[0] is not None
    stray = [(10.0, 10.0)]                                       # a reflection far from every known LED
    assert deg.update(stray, t + 0.01)[0] is None


def test_non_finite_position_does_not_break_the_engine():
    sim = SimWiimote(seed=61, distance=3.6)
    cal, _ = calibrated(sim)
    eng = Engine(sim, load_config(), calibration=cal, dry_run=True)
    eng.start()
    sim.set_aim(0.5, 0.5)
    for _ in range(5):
        eng.on_frame(sim.frame())
    moves = eng.moves
    good = cal.screen_pos
    cal.screen_pos = lambda uv: (float("nan"), 0.5)         # a corrupted position
    eng.on_frame(sim.frame())
    cal.screen_pos = good
    for _ in range(5):                                       # tracking resumes normally afterwards
        eng.on_frame(sim.frame())
    assert eng.moves > moves and abs(eng.dev.pos[0] - 0.5) < 0.02
    eng.stop()


# ---- relative mouse mode (opt-in, --relative) ---------------------------------------------------------
class GameCursor:
    """A game cursor driven by relative mouse events and clamped to the screen, like real games do."""
    def __init__(self, counts_w, aspect, start=(0.37, 0.61), drop=0.0, seed=0):
        self.cw, self.ch = counts_w, counts_w / aspect
        self.x, self.y = start                      # unknown starting position
        self.drop, self.rng = drop, random.Random(seed)
    def __call__(self, dx, dy):
        if self.rng.random() < self.drop:           # the game missed this event
            return
        self.x = min(max(self.x + dx / self.cw, 0.0), 1.0)
        self.y = min(max(self.y + dy / self.ch, 0.0), 1.0)


def test_relative_mouse_syncs_with_the_game_cursor_and_does_not_drift():
    from wiilightgun.output import RelativeMouse
    game = GameCursor(1920, 16 / 9)
    rm = RelativeMouse(game, 1920, 16 / 9)
    rng = random.Random(3)
    aim = (0.5, 0.5)
    rm.move(*aim)
    assert abs(game.x - 0.5) < 1e-3 and abs(game.y - 0.5) < 1e-3     # the resync found the cursor
    for _ in range(2000):                                            # lots of small moves, some beyond the edges
        aim = (aim[0] + rng.uniform(-0.03, 0.03), aim[1] + rng.uniform(-0.03, 0.03))
        aim = (min(max(aim[0], -0.1), 1.1), min(max(aim[1], -0.1), 1.1))
        rm.move(*aim)
        assert abs(game.x - min(max(aim[0], 0), 1)) < 2e-3 and abs(game.y - min(max(aim[1], 0), 1)) < 2e-3


def test_relative_mouse_heals_lost_events_when_aiming_off_screen():
    from wiilightgun.output import RelativeMouse
    game = GameCursor(1920, 16 / 9, drop=0.5, seed=5)               # the game misses half of the events
    rm = RelativeMouse(game, 1920, 16 / 9)
    rm.move(0.5, 0.5)
    for k in range(160):
        rm.move(0.5 + 0.35 * math.sin(k / 4), 0.5 + 0.3 * math.cos(k / 5))
    assert abs(game.x - rm.pos[0]) > 0.03 or abs(game.y - rm.pos[1]) > 0.03   # it has drifted...
    game.drop = 0.0
    rm.move(-0.1, 0.5)                                              # ...a gesture beyond the left edge pins x again
    rm.move(0.5, 0.5)
    assert abs(game.x - 0.5) < 2e-3
    rm.move(0.5, 1.12); rm.move(0.5, 0.5)                           # and the same for y
    assert abs(game.y - 0.5) < 2e-3


def test_relative_mouse_manual_resync_and_fractions():
    from wiilightgun.output import RelativeMouse
    game = GameCursor(1000, 2.0)
    rm = RelativeMouse(game, 1000, 2.0)
    rm.move(0.5, 0.5)
    game.x, game.y = 0.9, 0.1                                       # the game moved the cursor on its own (menu)
    rm.resync(0.25, 0.75)
    assert abs(game.x - 0.25) < 2e-3 and abs(game.y - 0.75) < 2e-3
    total = 0
    for _ in range(1000):                                           # 0.0004 of a screen = 0.4 count: must not vanish
        rm.move(0.25 + (_ + 1) * 0.0004, 0.75)
    assert abs(game.x - (0.25 + 0.4)) < 2e-3


def test_engine_relative_preset_and_resync_button():
    from wiilightgun.presets import apply_preset
    cfg = apply_preset(load_config(), "relative")
    sim = SimWiimote(seed=71, distance=3.6)
    cal, _ = calibrated(sim)
    eng = Engine(sim, cfg, calibration=cal, dry_run=True)
    eng.start()
    assert eng.relative and eng.dev.rel is not None
    sim.set_aim(0.3, 0.4)
    for _ in range(5):
        eng.on_frame(sim.frame())
    n = len(eng.dev.deltas)
    assert n > 0
    sim.press("minus"); eng.on_frame(sim.frame())
    sim.press("home"); eng.on_frame(sim.frame())            # "-" + "Home" = resync, no key sent
    assert len(eng.dev.deltas) > n and eng.dev.log == []
    eng.stop()
    # default engine stays absolute
    plain = Engine(sim, load_config(), calibration=cal, dry_run=True)
    plain.start()
    assert not plain.relative and plain.dev.rel is None
    plain.stop()


def test_presets_combine_and_calibration_remembers_aspect():
    from wiilightgun.presets import apply_preset
    cfg = apply_preset(apply_preset(load_config(), "hotd"), "relative")
    assert cfg["buttons"]["one"] == "1" and cfg["output"]["mode"] == "relative" and cfg["offscreen"]["click"]
    cs = CalibrationSession(aspect=21 / 9)
    sim = SimWiimote(seed=72, distance=3.6)
    t = 0.0
    for tx, ty in cs.targets:
        sim.set_aim(tx, ty)
        for _ in range(30):
            f = sim.frame(); f.t = t; t += 0.01; cs.feed(f)
        assert cs.capture(t)
    assert abs(cs.fit().aspect - 21 / 9) < 1e-9


# ---- --blueestate preset ---------------------------------------------------------------------------
def test_blueestate_preset_relative_middle_click_and_offscreen_reload():
    from evdev import ecodes
    from wiilightgun.presets import apply_preset
    cfg = apply_preset(load_config(), "blueestate")
    assert cfg["output"]["mode"] == "relative" and cfg["buttons"]["a"] == "mouse_middle"
    sim = SimWiimote(seed=81, distance=3.6, noise_px=0.2)
    cal, _ = calibrated(sim)
    eng = Engine(sim, cfg, calibration=cal, dry_run=True)
    eng.start()
    assert eng.relative and eng.dev.rel is not None
    t = _run(sim, eng, (0.5, 0.5), 0.0, 30)
    assert eng.dev.deltas and eng.dev.log == []                       # relative moves, no clicks while on screen
    sim.press("a"); eng.on_frame(sim.frame()); sim.release("a"); eng.on_frame(sim.frame())
    assert eng.dev.log == [(ecodes.BTN_MIDDLE, True), (ecodes.BTN_MIDDLE, False)]   # A = middle click
    eng.dev.log.clear()
    t = _run(sim, eng, (0.5, 1.15), t, 30)                            # gun lowered below the screen
    assert eng.dev.log == [(ecodes.BTN_RIGHT, True), (ecodes.BTN_RIGHT, False)]     # one right click = reload
    t = _run(sim, eng, (0.5, 0.5), t, 30)
    t = _run(sim, eng, (-0.12, 0.5), t, 30)                           # and again after coming back
    assert len([e for e in eng.dev.log if e[0] == ecodes.BTN_RIGHT]) == 4
    n = len(eng.dev.deltas)
    sim.press("minus"); eng.on_frame(sim.frame()); sim.press("home"); eng.on_frame(sim.frame())
    assert len(eng.dev.deltas) > n                                     # "-" + "Home" re-synchronises the cursor
    eng.stop()
