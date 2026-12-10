"""Configuration management (TOML)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional, Tuple
import os

CONFIG_DIR = Path.home() / ".config" / "wiilightgun"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = CONFIG_DIR / "config.toml"
CALIB_FILE = CONFIG_DIR / "calibration.toml"


@dataclass
class LEDConfig:
    """Normalized LED positions in screen space (0-1). Order: TL, TR, BR, BL."""
    positions: List[Tuple[float, float]] = field(
        default_factory=lambda: [
            (0.05, 0.05),   # top-left
            (0.95, 0.05),   # top-right
            (0.95, 0.95),   # bottom-right
            (0.05, 0.95),   # bottom-left
        ]
    )
    y_correction: float = 0.035
    aspect: float = 16 / 9
    screen_height_mm: Optional[float] = None
    sight_height_mm: float = 4.75
    num_points: int = 4


@dataclass
class AppConfig:
    smoothing: float = 0.15
    rumble_on_trigger: bool = True
    mouse_name: str = "WiiLightgun"
    button_map: dict = field(default_factory=lambda: {
        "b": "left",
        "a": "right",
        "plus": "enter",
        "home": "esc",
        "1": "z",
        "2": "x",
    })


def load_led_config() -> LEDConfig:
    if not CALIB_FILE.exists():
        return LEDConfig()
    with open(CALIB_FILE, "rb") as f:
        data = tomllib.load(f)
    led = data.get("led", {})
    positions = [tuple(p) for p in led.get("positions", LEDConfig().positions)]
    return LEDConfig(
        positions=positions,
        y_correction=led.get("y_correction", 0.035),
        aspect=led.get("aspect", 16 / 9),
        screen_height_mm=led.get("screen_height_mm"),
        sight_height_mm=led.get("sight_height_mm", 4.75),
        num_points=led.get("num_points", 4),
    )


def save_led_config(cfg: LEDConfig):
    content = f"""# Wii Lightgun calibration
# Generated automatically – edit carefully

[led]
positions = [
    [{cfg.positions[0][0]:.6f}, {cfg.positions[0][1]:.6f}],  # top-left
    [{cfg.positions[1][0]:.6f}, {cfg.positions[1][1]:.6f}],  # top-right
    [{cfg.positions[2][0]:.6f}, {cfg.positions[2][1]:.6f}],  # bottom-right
    [{cfg.positions[3][0]:.6f}, {cfg.positions[3][1]:.6f}],  # bottom-left
]
y_correction = {cfg.y_correction:.6f}
aspect = {cfg.aspect:.6f}
num_points = {cfg.num_points}
"""
    if cfg.screen_height_mm is not None:
        content += f"screen_height_mm = {cfg.screen_height_mm}\n"
        content += f"sight_height_mm = {cfg.sight_height_mm}\n"

    CALIB_FILE.write_text(content)
    print(f"[Config] Saved calibration → {CALIB_FILE}")


def load_app_config() -> AppConfig:
    if not CONFIG_FILE.exists():
        return AppConfig()
    with open(CONFIG_FILE, "rb") as f:
        data = tomllib.load(f)
    app = data.get("app", {})
    return AppConfig(
        smoothing=app.get("smoothing", 0.15),
        rumble_on_trigger=app.get("rumble_on_trigger", True),
        mouse_name=app.get("mouse_name", "WiiLightgun"),
        button_map=app.get("button_map", AppConfig().button_map),
    )