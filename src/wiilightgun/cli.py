"""Command line: gui | run | doctor | config | reset-calibration."""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

from . import __version__, config


def _ok(b): return "\033[32m✓\033[0m" if b else "\033[31m✗\033[0m"


def cmd_doctor(_a) -> int:
    print(f"wiilightgun {__version__} — diagnostic\n")
    bad = 0
    mod = os.path.exists("/sys/module/hid_wiimote") or os.path.exists("/sys/bus/hid/drivers/wiimote")
    print(f"{_ok(mod)} pilote noyau hid-wiimote chargé" + ("" if mod else "  (sudo modprobe hid_wiimote ; il se charge seul à la connexion)"))
    u = os.path.exists("/dev/uinput")
    uw = u and os.access("/dev/uinput", os.W_OK)
    print(f"{_ok(uw)} /dev/uinput accessible en écriture"
          + ("" if uw else "  → lancez install.sh (règle udev) puis redémarrez" if u else "  → sudo modprobe uinput"))
    bad += not uw
    if shutil.which("bluetoothctl"):
        try:
            out = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True, timeout=4).stdout
            nin = [l for l in out.splitlines() if "Nintendo" in l or "RVL" in l]
            print(f"{_ok(bool(nin))} Wiimote connue de BlueZ : {nin[0] if nin else 'aucune (appairez-la dans les réglages Bluetooth)'}")
        except Exception:  # noqa: BLE001
            pass
    from .wiimote import Wiimote, discover
    found = discover()
    print(f"{_ok(bool(found))} périphériques evdev Wiimote : {', '.join(f'{k} {sorted(v)}' for k, v in found.items()) or 'aucun (appuyez sur un bouton de la Wiimote)'}")
    if not found:
        return 1
    if not any("ir" in v for v in found.values()):
        print(f"{_ok(False)} pas de périphérique IR"); return 1
    print("\nLecture de la caméra IR pendant 4 s — visez vos LED…")
    wm, best = Wiimote(grab=False), [0]
    wm.add_listener(lambda f: best.__setitem__(0, max(best[0], len(f.ir))))
    wm.start(); time.sleep(4); wm.stop()
    print(f"{_ok(best[0] == 4)} maximum de LED vues : {best[0]}/4")
    return 0 if best[0] == 4 and not bad else 1


def _log_path():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "wiilightgun", "run.log")


_LOG_ON = False   # logging is off unless enabled in the config ([logging] enabled) or with --log


def _log(msg: str, echo: bool = True):
    """Print AND append to ~/.cache/wiilightgun/run.log (Steam hides the output of launch options).

    Does nothing unless logging is enabled."""
    if not _LOG_ON:
        return
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    if echo:
        print(line, file=sys.stderr, flush=True)
    try:
        path = _log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:   # keep the log small
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def _child_env() -> dict:
    """Environment for the game: Steam's own, restored if the wrapper script cleaned it up for us."""
    env = dict(os.environ)
    for var in ("LD_PRELOAD", "LD_LIBRARY_PATH"):
        saved = env.pop("WLG_" + var, None)
        if saved is not None:
            if saved:
                env[var] = saved
            else:
                env.pop(var, None)
    return env


def _presets(a) -> list[str]:
    return [n for n in ("hotd", "blueestate", "relative") if getattr(a, n, False)]


def _cfg_for(a) -> dict:
    """User config + the presets selected on the command line."""
    from .presets import apply_preset
    cfg = config.load_config()
    for name in _presets(a):
        cfg = apply_preset(cfg, name)
    if getattr(a, "counts", None):
        cfg["output"]["relative_counts"] = a.counts
    return cfg


def cmd_run(a) -> int:
    """The pointer is a bonus: when given a command, the game starts no matter what."""
    from .engine import Engine
    cmd = (a.command[1:] if a.command and a.command[0] == "--" else a.command) or None
    cfg = _cfg_for(a)
    global _LOG_ON
    _LOG_ON = bool(cfg.get("logging", {}).get("enabled")) or a.log
    if a.simulate:
        from .sim import SimWiimote
        src = SimWiimote()
    else:
        from .wiimote import Wiimote
        src = Wiimote(grab=bool(cfg["pointer"]["grab"]))
    src.add_status_listener(lambda ok, msg: _log("Wiimote connected." if ok else f"Wiimote: {msg or 'disconnected'}"))
    if a.hotd:
        _log("HOTD preset: 1/2 -> keys 1/2, A -> key 5, automatic right click when the pointer leaves the screen (reload).")
    if a.blueestate:
        _log("Blue Estate preset: relative mouse, A -> middle click, automatic right click when the pointer leaves the screen (reload).")
    if a.relative or a.blueestate:
        _log(f"Relative mode: {cfg['output']['relative_counts']} counts to cross the screen; '-' + 'Home' re-synchronises the cursor.")
    src.on_error = lambda m: _log("Internal error:\n" + m)
    src.start()
    _log(f"wiilightgun {__version__} - game: {cmd[0] if cmd else '(none)'}")
    stop = threading.Event()
    state = {"eng": None}

    def supervise():
        warned: set[str] = set()
        t_engine = time.monotonic()
        last_health = ["ok"]
        last_beat = [0.0]

        def warn(key, msg):
            if key not in warned:
                warned.add(key); _log(msg)
        while not stop.is_set():
            if src.connected and state["eng"] is None:
                cal = config.get_calibration(src.uniq)
                if cal is None:
                    warn("cal", "No calibration: run `wiilightgun gui --calibrate` (the game starts without the pointer).")
                else:
                    try:
                        eng = Engine(src, cfg, calibration=cal)
                        eng.start()
                        state["eng"] = eng
                        t_engine = time.monotonic()
                        _log("Pointer active (virtual mouse created).")
                    except Exception as e:  # noqa: BLE001
                        warn("uinput", f"Cannot create the virtual mouse: {e} - see install.sh (udev rule).")
            eng = state["eng"]
            if eng is not None:   # diagnostics: why is the cursor not moving (any more)?
                now = time.monotonic()
                if eng.pointer is None and now - t_engine > 5:
                    warn("noled0", f"No position computed: {eng.visible} LED(s) seen out of 4 - aim at the screen; see `wiilightgun doctor`.")
                kind, secs = eng.health(now)
                if kind != last_health[0]:
                    if kind == "silent":
                        _log(f"No more frames from the Wiimote for {secs:.0f} s (connected: {src.connected}): "
                             "Wiimote asleep or disconnected? Press a button.")
                    elif kind == "lost":
                        _log(f"Pointer lost for {secs:.0f} s: {eng.visible} LED(s) seen out of 4 - LEDs off or out of view?")
                    elif last_health[0] != "ok":
                        _log("Pointer recovered.")
                    last_health[0] = kind
            if eng is not None and time.monotonic() - last_beat[0] >= 5:
                # heartbeat (file only): tells whether wiilightgun is still sending positions when a game freezes
                last_beat[0] = time.monotonic()
                ptr = f"({eng.pointer[0]:.3f}, {eng.pointer[1]:.3f})" if eng.pointer else "-"
                _log(f"[heartbeat] frames={eng.frames} moves={eng.moves} pointer={ptr} LEDs={eng.visible}/4 "
                     f"state={eng.health(time.monotonic())[0]}", echo=False)
            stop.wait(0.5)

    threading.Thread(target=supervise, daemon=True, name="supervisor").start()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    rc = 0
    try:
        if cmd:
            # give the pointer a short moment to become ready, then start the game in any case
            t0 = time.monotonic()
            while state["eng"] is None and time.monotonic() - t0 < a.wait and not stop.is_set():
                time.sleep(0.1)
            if state["eng"] is None:
                _log("Pointer not ready yet (Wiimote missing?): starting the game anyway; the pointer starts as soon as it can.")
            try:
                proc = subprocess.Popen(cmd, env=_child_env())
            except OSError as e:
                _log(f"Cannot start {cmd[0]!r}: {e}")
                return 127
            while proc.poll() is None and not stop.is_set():
                time.sleep(0.2)
            if proc.poll() is None:
                proc.terminate()
            rc = proc.wait()
        else:
            if not src.connected:
                _log("Waiting for the Wiimote... (press a button, or 1+2)")
            stop.wait()
    finally:
        stop.set()
        if state["eng"]:
            state["eng"].stop()
        src.stop()
    return rc


def cmd_gui(a) -> int:
    from .gui import run_gui
    return run_gui(simulate=a.simulate, calibrate=a.calibrate, presets=_presets(a), counts=a.counts)


def cmd_config(a) -> int:
    p = config.write_default_config(force=a.reset)
    print(p)
    return 0


def cmd_reset(_a) -> int:
    config.clear_calibrations(); print("Calibration effacée."); return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wiilightgun", description="Pistolet lumineux Wiimote (4 LED IR) pour Linux")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    g = sub.add_parser("gui", help="interface graphique (défaut)")
    g.add_argument("--calibrate", action="store_true", help="ouvre directement l'assistant")
    g.add_argument("--simulate", action="store_true", help="Wiimote simulée : la souris joue le rôle du pistolet")
    g.add_argument("--relative", action="store_true",
                 help="souris relative (jeux qui ignorent la position absolue) ; moins précis que l'absolu")
    g.add_argument("--counts", type=float, default=None, help="mode relatif : unités souris pour traverser l'écran")
    g.add_argument("--blueestate", action="store_true",
                 help="preset Blue Estate : souris relative, A -> clic milieu, clic droit automatique quand le pointeur sort de l'écran (recharge)")
    g.add_argument("--hotd", action="store_true", help="preset The House of the Dead: Remake : 1/2 -> touches 1/2, A -> touche 5, clic droit automatique quand le pointeur sort de l'écran (recharge)")
    g.set_defaults(fn=cmd_gui)
    r = sub.add_parser("run", help="pointeur sans interface ; « run -- jeu » le lance et s'arrête avec lui")
    r.add_argument("--wait", type=float, default=4, help="secondes d'attente du pointeur avant de lancer le jeu")
    r.add_argument("--simulate", action="store_true")
    r.add_argument("--log", action="store_true", help="enable logging for this run (see [logging] in the config)")
    r.add_argument("--relative", action="store_true",
                 help="souris relative (jeux qui ignorent la position absolue) ; moins précis que l'absolu")
    r.add_argument("--counts", type=float, default=None, help="mode relatif : unités souris pour traverser l'écran")
    r.add_argument("--blueestate", action="store_true",
                 help="preset Blue Estate : souris relative, A -> clic milieu, clic droit automatique quand le pointeur sort de l'écran (recharge)")
    r.add_argument("--hotd", action="store_true", help="preset The House of the Dead: Remake : 1/2 -> touches 1/2, A -> touche 5, clic droit automatique quand le pointeur sort de l'écran (recharge)")
    r.add_argument("command", nargs=argparse.REMAINDER)
    r.set_defaults(fn=cmd_run)
    sub.add_parser("doctor", help="diagnostic").set_defaults(fn=cmd_doctor)
    c = sub.add_parser("config", help="crée/affiche le fichier de configuration")
    c.add_argument("--reset", action="store_true"); c.set_defaults(fn=cmd_config)
    sub.add_parser("reset-calibration", help="efface la calibration").set_defaults(fn=cmd_reset)
    a = ap.parse_args(argv)
    if not a.cmd:
        a = ap.parse_args(["gui"])
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
