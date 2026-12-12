"""Ligne de commande : gui | run | doctor | config | reset-calibration."""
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


def _log(msg: str):
    """Affiche ET écrit dans ~/.cache/wiilightgun/run.log (Steam masque la sortie des options de lancement)."""
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, file=sys.stderr, flush=True)
    try:
        os.makedirs(os.path.dirname(_log_path()), exist_ok=True)
        with open(_log_path(), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def _child_env() -> dict:
    """Environnement du jeu : celui de Steam, restauré si le wrapper l'a nettoyé pour nous."""
    env = dict(os.environ)
    for var in ("LD_PRELOAD", "LD_LIBRARY_PATH"):
        saved = env.pop("WLG_" + var, None)
        if saved is not None:
            if saved:
                env[var] = saved
            else:
                env.pop(var, None)
    return env


def cmd_run(a) -> int:
    """Le pointeur est un *plus* : avec une commande, le jeu démarre quoi qu'il arrive."""
    from .engine import Engine
    cmd = (a.command[1:] if a.command and a.command[0] == "--" else a.command) or None
    cfg = config.load_config()
    if a.simulate:
        from .sim import SimWiimote
        src = SimWiimote()
    else:
        from .wiimote import Wiimote
        src = Wiimote(grab=bool(cfg["pointer"]["grab"]))
    src.add_status_listener(lambda ok, msg: _log("Wiimote connectée." if ok else f"Wiimote : {msg or 'déconnectée'}"))
    src.start()
    _log(f"wiilightgun {__version__} — jeu : {cmd[0] if cmd else '(aucun)'}")
    stop = threading.Event()
    state = {"eng": None}

    def supervise():
        warned: set[str] = set()
        t_engine = time.monotonic()

        def warn(key, msg):
            if key not in warned:
                warned.add(key); _log(msg)
        while not stop.is_set():
            if src.connected and state["eng"] is None:
                cal = config.get_calibration(src.uniq)
                if cal is None:
                    warn("cal", "Aucune calibration : lancez « wiilightgun gui --calibrate » (le jeu démarre sans pointeur).")
                else:
                    try:
                        eng = Engine(src, cfg, calibration=cal)
                        eng.start()
                        state["eng"] = eng
                        t_engine = time.monotonic()
                        _log("Pointeur actif (souris virtuelle créée).")
                    except Exception as e:  # noqa: BLE001
                        warn("uinput", f"Souris virtuelle impossible : {e} — voir install.sh (règle udev).")
            eng = state["eng"]
            if eng is not None:   # diagnostic : pourquoi le curseur ne bouge pas ?
                if eng.pointer is not None:
                    warn("moving", "Le pointeur bouge (position calculée) : si le jeu ne réagit pas, il ignore la souris virtuelle.")
                elif time.monotonic() - t_engine > 5:
                    warn("noled", f"Aucune position calculée : {eng.visible} LED vue(s) sur 4 — visez l'écran ; voir « wiilightgun doctor ».")
            stop.wait(0.5)

    threading.Thread(target=supervise, daemon=True, name="supervisor").start()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    rc = 0
    try:
        if cmd:
            # on laisse un court instant au pointeur pour être prêt, puis le jeu démarre dans tous les cas
            t0 = time.monotonic()
            while state["eng"] is None and time.monotonic() - t0 < a.wait and not stop.is_set():
                time.sleep(0.1)
            if state["eng"] is None:
                _log("Pointeur pas encore prêt (Wiimote absente ?) : le jeu démarre, le pointeur s'activera dès que possible.")
            try:
                proc = subprocess.Popen(cmd, env=_child_env())
            except OSError as e:
                _log(f"Impossible de lancer {cmd[0]!r} : {e}")
                return 127
            while proc.poll() is None and not stop.is_set():
                time.sleep(0.2)
            if proc.poll() is None:
                proc.terminate()
            rc = proc.wait()
        else:
            if not src.connected:
                _log("En attente de la Wiimote… (appuyez sur un bouton, ou 1+2)")
            stop.wait()
    finally:
        stop.set()
        if state["eng"]:
            state["eng"].stop()
        src.stop()
    return rc


def cmd_gui(a) -> int:
    from .gui import run_gui
    return run_gui(simulate=a.simulate, calibrate=a.calibrate)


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
    g.set_defaults(fn=cmd_gui)
    r = sub.add_parser("run", help="pointeur sans interface ; « run -- jeu » le lance et s'arrête avec lui")
    r.add_argument("--wait", type=float, default=4, help="secondes d'attente du pointeur avant de lancer le jeu")
    r.add_argument("--simulate", action="store_true")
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
