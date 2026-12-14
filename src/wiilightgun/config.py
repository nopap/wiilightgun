"""User configuration (TOML, human-editable) and calibrations (JSON, written by the app)."""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "wiilightgun"
CONFIG_FILE = CONFIG_DIR / "config.toml"
CALIB_FILE = CONFIG_DIR / "calibration.json"

DEFAULT_TOML = """\
# wiilightgun configuration. Restart the pointer after editing.

[pointer]
smoothing = 0.35      # 0 = no smoothing ... 1 = very strong (adaptive One-Euro filter)
rumble    = true      # vibrate the Wiimote when firing (button mapped to mouse_left)
grab      = true      # hide the Wiimote buttons from the desktop / Steam Input
degraded_tracking = true   # keep following the aim with only 1-2 LEDs in view (less exact than 4)

[calibration]
margin = 0.10     # distance of the targets from the screen edge (0.10 to 0.25); raise it if LEDs leave the view in the corners

[logging]
enabled = false   # true: write diagnostics to ~/.cache/wiilightgun/run.log (and to stderr). Or run with --log.

[output]
mouse_name    = "LightgunMouse"
keyboard_name = "WiimoteButtons"
# Relative mouse (for games that ignore absolute positions): enable with `wiilightgun run --relative`.
relative_counts = 1920   # mouse movement that crosses the screen width; tune it per game (--counts N)

# Optional: click automatically when the pointer leaves the screen (e.g. reload by raising or
# lowering the gun). "" disables it. `wiilightgun run --hotd` enables it with mouse_right.
[offscreen]
click = ""

# Wiimote buttons: a b one two plus minus home up down left right  |  Nunchuk: c z
# Targets: mouse_left mouse_right mouse_middle, or any evdev key name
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

# Alternative layer while "-" (minus) is held down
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
                cfg[section] = val          # a user mapping completely replaces the default one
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


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return f"{value:g}"
    return '"' + str(value).replace('"', '\\"') + '"'


def set_option(section: str, key: str, value):
    """Update (or add) section.key while preserving comments and the rest of the file."""
    write_default_config()
    lines = CONFIG_FILE.read_text(encoding="utf-8").splitlines()
    val = _toml_value(value)
    cur, sec_start, done = None, None, False
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st.startswith("["):
            cur = st.strip("[]")
            if cur == section:
                sec_start = i
        elif cur == section and not done and st.split("=")[0].strip() == key and "=" in st:
            comment = ln.split("#", 1)[1] if "#" in ln else ""
            lines[i] = f"{key} = {val}" + (f"      #{comment}" if comment else "")
            done = True
    if not done:
        if sec_start is None:
            lines += ["", f"[{section}]", f"{key} = {val}"]
        else:
            lines.insert(sec_start + 1, f"{key} = {val}")
    CONFIG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_pointer_option(key: str, value, section: str = "pointer"):
    set_option(section, key, value)


# -- calibrations (one per Wiimote, plus "last" as a fallback) ---------------------------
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
