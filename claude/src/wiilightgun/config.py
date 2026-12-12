"""Configuration utilisateur (TOML, lisible/éditable) et calibrations (JSON, écrites par l'app)."""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "wiilightgun"
CONFIG_FILE = CONFIG_DIR / "config.toml"
CALIB_FILE = CONFIG_DIR / "calibration.json"

DEFAULT_TOML = """\
# wiilightgun — configuration. Redémarrez le pointeur après modification.

[pointer]
smoothing = 0.35      # 0 = aucun lissage ... 1 = très fort (filtre adaptatif One-Euro)
rumble    = true      # vibration de la Wiimote au tir (bouton mappé sur mouse_left)
grab      = true      # empêche le bureau / Steam Input de voir aussi les boutons de la Wiimote

[calibration]
margin = 0.10     # distance des cibles au bord de l'écran (0.10 à 0.25) ; augmentez si les LED sortent du champ dans les coins

[output]
mouse_name    = "LightgunMouse"
keyboard_name = "WiimoteButtons"

# Boutons Wiimote : a b one two plus minus home up down left right  |  Nunchuk : c z
# Cibles : mouse_left mouse_right mouse_middle, ou n'importe quelle touche evdev
#          (a..z, 0..9, space, enter, esc, tab, f1..f12, up, down, left, right, leftctrl, ...)
[buttons]
b = "mouse_left"
a = "mouse_right"
one = "z"
two = "x"
c = "a"
z = "s"
plus = "space"
home = "enter"
up = "up"
down = "down"
left = "left"
right = "right"

# Couche alternative tant que « − » (minus) est maintenu
[buttons_minus]
up = "f7"
down = "f6"
left = "f4"
right = "f2"
a = "f1"
b = "tab"
one = "leftbrace"
two = "rightbrace"
"""


def ensure_dir():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    cfg = tomllib.loads(DEFAULT_TOML)
    try:
        user = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        user = {}
    for section, val in user.items():
        if isinstance(val, dict) and isinstance(cfg.get(section), dict):
            if section.startswith("buttons"):
                cfg[section] = val          # un mapping utilisateur remplace entièrement le défaut
            else:
                cfg[section].update(val)
        else:
            cfg[section] = val
    return cfg


def write_default_config(force: bool = False) -> Path:
    ensure_dir()
    if force or not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(DEFAULT_TOML, encoding="utf-8")
    return CONFIG_FILE


def set_pointer_option(key: str, value, section: str = "pointer"):
    """Met à jour une clé d'une section en conservant le reste du fichier (édition textuelle simple)."""
    write_default_config()
    lines = CONFIG_FILE.read_text(encoding="utf-8").splitlines()
    out, in_ptr, done = [], False, False
    val = ("true" if value else "false") if isinstance(value, bool) else (f"{value:.2f}" if isinstance(value, float) else str(value))
    for ln in lines:
        st = ln.strip()
        if st.startswith("["):
            in_ptr = st == f"[{section}]"
        if in_ptr and not done and st.split("=")[0].strip() == key:
            comment = ln.split("#", 1)[1] if "#" in ln else ""
            ln = f"{key} = {val}" + (f"      #{comment}" if comment else "")
            done = True
        out.append(ln)
    CONFIG_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")


# -- calibrations (une par Wiimote, + « last » comme repli) ----------------------------
def load_calibrations() -> dict:
    try:
        return json.loads(CALIB_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def get_calibration(uniq: str):
    from .geometry import Calibration
    data = load_calibrations()
    d = data.get(uniq) or data.get("last")
    if not d:
        return None
    d = dict(d)
    d["region"] = tuple(d.get("region", (0, 0, 1, 1)))
    return Calibration(**d)


def save_calibration(uniq: str, cal) -> None:
    from dataclasses import asdict
    ensure_dir()
    data = load_calibrations()
    data[uniq] = asdict(cal)
    data["last"] = asdict(cal)
    CALIB_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def clear_calibrations() -> None:
    try:
        CALIB_FILE.unlink()
    except FileNotFoundError:
        pass
