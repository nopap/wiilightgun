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


def cmd_run(a) -> int:
    from .engine import Engine
    cfg = config.load_config()
    if a.simulate:
        from .sim import SimWiimote
        src = SimWiimote()
    else:
        from .wiimote import Wiimote
        src = Wiimote(grab=bool(cfg["pointer"]["grab"]))
    src.start()
    t0 = time.monotonic()
    if not src.connected:
        print("En attente de la Wiimote… (appuyez sur un bouton, ou 1+2)", file=sys.stderr)
    while not src.connected:
        if time.monotonic() - t0 > a.wait:
            print("Wiimote introuvable (essayez « wiilightgun doctor »).", file=sys.stderr)
            return 2
        time.sleep(0.2)
    cal = config.get_calibration(src.uniq)
    if cal is None:
        print("Aucune calibration : lancez d'abord « wiilightgun gui --calibrate ».", file=sys.stderr)
        src.stop(); return 3
    try:
        eng = Engine(src, cfg, calibration=cal)
        eng.start()
    except OSError as e:
        print(f"Impossible de créer la souris virtuelle : {e}\nVoir install.sh (règle udev).", file=sys.stderr)
        src.stop(); return 4
    print("Pointeur actif.", file=sys.stderr)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        if a.command:
            cmd = a.command[1:] if a.command[0] == "--" else a.command
            proc = subprocess.Popen(cmd)
            while proc.poll() is None and not stop.is_set():
                time.sleep(0.2)
            if proc.poll() is None:
                proc.terminate()
            return proc.wait()
        stop.wait()
    finally:
        eng.stop(); src.stop()
    return 0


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
    r.add_argument("--wait", type=float, default=60, help="secondes d'attente de la Wiimote")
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
