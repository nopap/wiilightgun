"""Per-game presets, selected with a command-line switch such as ``--hotd``."""
from __future__ import annotations

import copy

PRESETS = {
    # The House of the Dead: Remake
    "hotd": {
        # Wiimote 1 / 2 -> keyboard 1 / 2 (start buttons), A -> keyboard 5 (insert coin)
        "buttons": {"one": "1", "two": "2", "a": "5"},
        # Pointer leaves the screen (gun raised or lowered) -> right click = reload
        "offscreen": {"click": "mouse_right"},
    },
    # Games that read mouse *movement* and ignore absolute positions (opt-in: less precise than absolute)
    "relative": {
        "output": {"mode": "relative"},
        # "-" + "Home" pushes the game cursor back into the corner to re-synchronise it
        "buttons_minus": {"home": "resync"},
    },
    # Blue Estate: relative mouse, A = middle click, pointer leaves the screen = right click (reload)
    "blueestate": {
        "output": {"mode": "relative"},
        "buttons": {"a": "mouse_middle"},
        "buttons_minus": {"home": "resync"},          # "-" + "Home" re-synchronises the game cursor
        "offscreen": {"click": "mouse_right"},
    },
}


def apply_preset(cfg: dict, name: str) -> dict:
    """Return a copy of ``cfg`` with the preset merged in (the preset wins over the config file)."""
    out = copy.deepcopy(cfg)
    for section, values in PRESETS[name].items():
        out.setdefault(section, {}).update(values)
    return out
