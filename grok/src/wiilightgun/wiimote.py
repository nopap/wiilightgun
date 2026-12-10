"""
Wiimote driver – HIDAPI only (forced).
Pre-pair the Wiimote with bluetoothctl before launching.
"""

from __future__ import annotations

import time
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional, List, Tuple
from enum import IntEnum

import hid

# Nintendo Wiimote
VID = 0x057E
PIDS = (0x0306, 0x0330)  # original + Plus / Motion Plus

class Buttons(IntEnum):
    TWO = 0x0001
    ONE = 0x0002
    B = 0x0004
    A = 0x0008
    MINUS = 0x0010
    HOME = 0x0080
    LEFT = 0x0100
    RIGHT = 0x0200
    DOWN = 0x0400
    UP = 0x0800
    PLUS = 0x1000
    # Nunchuk (shifted)
    Z = 0x010000
    C = 0x020000


@dataclass
class IRBlob:
    x: float
    y: float
    size: int
    valid: bool = True


@dataclass
class WiimoteState:
    buttons: int = 0
    ir: List[Optional[IRBlob]] = field(default_factory=lambda: [None] * 4)
    accel: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    timestamp: float = 0.0


class Wiimote:
    """Simple HIDAPI-only Wiimote with IR + buttons + accelerometer."""

    def __init__(self, timeout: float = 8.0):
        self.handle: Optional[hid.device] = None
        self.path: Optional[bytes] = None
        self.id: str = "unknown"
        self.state = WiimoteState()
        self._callback: Optional[Callable[[WiimoteState], None]] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._rumble = False
        self._leds = 0
        self._timeout = timeout

    def open(self) -> bool:
        """Find and open the first available Wiimote."""
        for dev in hid.enumerate(VID):
            if dev["product_id"] not in PIDS:
                continue
            path = dev["path"]
            try:
                h = hid.device()
                h.open_path(path)
                h.set_nonblocking(True)
                # Quick status request to confirm it's alive
                h.write(b"\x15\x00")
                time.sleep(0.05)
                data = h.read(32, timeout_ms=300)
                if data:
                    self.handle = h
                    self.path = path
                    serial = h.get_serial_number_string() or "wiimote"
                    self.id = serial.replace(":", "").upper()
                    print(f"[Wiimote] Connected: {self.id} ({path.decode(errors='ignore')})")
                    self._init_device()
                    return True
            except Exception as e:
                print(f"[Wiimote] Failed to open {path}: {e}")
                continue
        return False

    def _init_device(self):
        assert self.handle
        # Enable IR camera (basic setup – sensitivity level 3)
        # Report mode: buttons + accel + IR extended
        self._write(b"\x12\x00\x33")  # continuous reporting, mode 0x33
        time.sleep(0.05)
        # IR enable sequence (simplified, good enough for most cases)
        self._write(b"\x13\x04")  # enable IR
        time.sleep(0.02)
        self._write(b"\x1a\x04")  # enable IR 2
        time.sleep(0.02)
        # Sensitivity (level ~3)
        self._write(b"\x16\x04\xb0\x00\x00\x01\x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00")
        time.sleep(0.02)
        self._write(b"\x16\x04\xb0\x00\x1a\x01\x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00")
        time.sleep(0.02)
        self._write(b"\x16\x04\xb0\x00\x33\x01\x03")
        time.sleep(0.02)
        self._write(b"\x16\x04\xb0\x00\x30\x01\x08")
        time.sleep(0.05)
        self.set_leds(0b0001)  # LED 1

    def _write(self, data: bytes):
        if self.handle:
            self.handle.write(data)

    def set_leds(self, mask: int):
        self._leds = mask & 0x0F
        rumble_bit = 0x01 if self._rumble else 0x00
        self._write(bytes([0x11, (self._leds << 4) | rumble_bit]))

    def set_rumble(self, on: bool):
        self._rumble = on
        self.set_leds(self._leds)

    def start(self, callback: Callable[[WiimoteState], None]):
        self._callback = callback
        self._running = True
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)
        if self.handle:
            try:
                self.handle.close()
            except Exception:
                pass
            self.handle = None

    def _read_loop(self):
        assert self.handle
        while self._running:
            try:
                data = self.handle.read(32, timeout_ms=50)
                if not data:
                    continue
                self._parse(data)
                if self._callback:
                    self._callback(self.state)
            except Exception as e:
                print(f"[Wiimote] Read error: {e}")
                time.sleep(0.1)

    def _parse(self, data: bytes):
        report = data[0]
        st = self.state
        st.timestamp = time.monotonic()

        if report in (0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37):
            # Buttons (always present in these reports)
            st.buttons = data[1] | (data[2] << 8)

        if report in (0x31, 0x33, 0x35, 0x37):  # has accel
            # Rough accel (uncalibrated)
            ax = data[3]
            ay = data[4]
            az = data[5]
            st.accel = ((ax - 512) / 100.0, (ay - 512) / 100.0, (az - 512) / 100.0)

        if report == 0x33:  # buttons + accel + IR extended (12 bytes)
            # IR blobs (4 × 3 bytes)
            ir_data = data[6:18]
            blobs: List[Optional[IRBlob]] = []
            for i in range(4):
                base = i * 3
                if base + 2 >= len(ir_data):
                    blobs.append(None)
                    continue
                x = ir_data[base] | ((ir_data[base + 2] & 0x30) << 4)
                y = ir_data[base + 1] | ((ir_data[base + 2] & 0xC0) << 2)
                size = ir_data[base + 2] & 0x0F
                if x == 1023 and y == 1023:
                    blobs.append(None)
                else:
                    blobs.append(IRBlob(x=float(x), y=float(y), size=size))
            st.ir = blobs

    def close(self):
        self.stop()


def find_and_connect(timeout: float = 10.0) -> Optional[Wiimote]:
    """Convenience: try to open a Wiimote for a few seconds."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        wm = Wiimote()
        if wm.open():
            return wm
        time.sleep(0.4)
    return None