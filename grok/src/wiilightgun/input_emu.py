"""
Absolute mouse + keyboard injection via uinput (Linux).
"""

from __future__ import annotations

import time
from typing import Optional, Tuple

try:
    import uinput
    HAS_UINPUT = True
except ImportError:
    HAS_UINPUT = False
    print("[input] python-uinput not available – mouse emulation disabled")


class AbsoluteMouse:
    def __init__(self, width: int = 1920, height: int = 1080, name: str = "WiiLightgun"):
        self.width = width
        self.height = height
        self.device = None
        if not HAS_UINPUT:
            return

        events = (
            uinput.ABS_X + (0, width - 1, 0, 0),
            uinput.ABS_Y + (0, height - 1, 0, 0),
            uinput.BTN_LEFT,
            uinput.BTN_RIGHT,
            uinput.BTN_MIDDLE,
        )
        self.device = uinput.Device(events, name=name)
        print(f"[input] Created absolute mouse '{name}' ({width}x{height})")

    def move(self, nx: float, ny: float):
        """nx, ny in 0..1"""
        if not self.device:
            return
        x = int(max(0, min(self.width - 1, nx * (self.width - 1))))
        y = int(max(0, min(self.height - 1, ny * (self.height - 1))))
        self.device.emit(uinput.ABS_X, x, syn=False)
        self.device.emit(uinput.ABS_Y, y)

    def button(self, btn: str, pressed: bool):
        if not self.device:
            return
        code = {
            "left": uinput.BTN_LEFT,
            "right": uinput.BTN_RIGHT,
            "middle": uinput.BTN_MIDDLE,
        }.get(btn)
        if code:
            self.device.emit(code, 1 if pressed else 0)

    def close(self):
        if self.device:
            self.device.destroy()
            self.device = None


# Simple key mapping (extend as needed)
KEY_MAP = {
    "a": uinput.KEY_A if HAS_UINPUT else None,
    "b": uinput.KEY_B if HAS_UINPUT else None,
    "x": uinput.KEY_X if HAS_UINPUT else None,
    "z": uinput.KEY_Z if HAS_UINPUT else None,
    "enter": uinput.KEY_ENTER if HAS_UINPUT else None,
    "esc": uinput.KEY_ESC if HAS_UINPUT else None,
    "space": uinput.KEY_SPACE if HAS_UINPUT else None,
    "left": uinput.KEY_LEFT if HAS_UINPUT else None,
    "right": uinput.KEY_RIGHT if HAS_UINPUT else None,
    "up": uinput.KEY_UP if HAS_UINPUT else None,
    "down": uinput.KEY_DOWN if HAS_UINPUT else None,
}


class ButtonMapper:
    def __init__(self, mapping: dict):
        self.mapping = mapping  # e.g. {"b": "left", "a": "right", "plus": "enter"}
        self._prev_buttons = 0
        self.mouse: Optional[AbsoluteMouse] = None
        self.key_device = None
        if HAS_UINPUT:
            keys = [v for v in KEY_MAP.values() if v is not None]
            if keys:
                self.key_device = uinput.Device(keys, name="WiiLightgunKeys")

    def set_mouse(self, mouse: AbsoluteMouse):
        self.mouse = mouse

    def update(self, buttons: int):
        changed = buttons ^ self._prev_buttons
        if not changed:
            return

        from .wiimote import Buttons

        btn_map = {
            Buttons.B: "b",
            Buttons.A: "a",
            Buttons.PLUS: "plus",
            Buttons.HOME: "home",
            Buttons.ONE: "1",
            Buttons.TWO: "2",
            Buttons.MINUS: "minus",
        }

        for mask, name in btn_map.items():
            if changed & mask:
                pressed = bool(buttons & mask)
                action = self.mapping.get(name)
                if not action:
                    continue
                if action in ("left", "right", "middle") and self.mouse:
                    self.mouse.button(action, pressed)
                elif action in KEY_MAP and self.key_device and KEY_MAP[action]:
                    self.key_device.emit(KEY_MAP[action], 1 if pressed else 0)

        self._prev_buttons = buttons

    def close(self):
        if self.key_device:
            self.key_device.destroy()
            self.key_device = None