# Wii Lightgun – Modern Linux / Bazzite version

Modern rewrite of [arpruss/wii-lightgun](https://github.com/arpruss/wii-lightgun) targeting **Bazzite (Steam)** and recent Linux distributions.

## Key improvements

- **hidapi forced** (no more pydbus / sockets)
- **Dear PyGui** interface (much more modern and pleasant than Tkinter)
- Guided step-by-step calibration wizard
- Live IR blob visualization + crosshair
- Full pose algorithms: Homography + P3P + P2PA
- **1€ filter** for adaptive low-latency smoothing
- Clean TOML configuration
- Proper installable package structure

## Bazzite / Fedora prerequisites

```bash
# 1. udev rules (once)
sudo cp udev/99-wiilightgun.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger

# Add your user to the input group
sudo usermod -aG input $USER
# → log out and back in required

# 2. System dependencies
sudo dnf install python3-devel python3-pip hidapi libusb1
```

## Installation

```bash
cd wiilightgun
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Wiimote pairing (required with hidapi)

```bash
bluetoothctl
power on
agent on
default-agent
scan on
# Press 1+2 on the Wiimote
pair XX:XX:XX:XX:XX:XX
trust XX:XX:XX:XX:XX:XX
connect XX:XX:XX:XX:XX:XX
exit
```

The Wiimote must already be **paired and connected** before launching the program.

## Usage

```bash
source .venv/bin/activate
wiilightgun
```

1. Click **Connect Wiimote** (or let auto-connect run)
2. Check that the 4 IR blobs appear in the camera view
3. Run **Guided calibration** the first time
4. Click **Start mouse emulation**
5. Launch your emulator / game (RetroArch, etc.)

### Default button mapping

| Wiimote button | Action          |
|----------------|-----------------|
| B              | Left click (fire) |
| A              | Right click     |
| +              | Enter           |
| Home           | Escape          |
| 1 / 2          | Z / X           |

You can change the mapping in `~/.config/wiilightgun/config.toml`.

## Calibration

The wizard guides you through pointing several targets.  
IR LED positions around the screen are stored in:

```
~/.config/wiilightgun/calibration.toml
```

For best results:
- 4 IR LEDs (or a classic Wii sensor bar + 2 extra LEDs)
- LEDs clearly visible and not too close to the edges
- 16:9 screen preferred

## 1€ Filter

An adaptive low-pass filter (1€ filter) is used by default instead of a simple exponential moving average.

- Low speed → stronger filtering (less jitter)
- High speed → weaker filtering (less lag)

You can tune it in code via `PointerSolver(min_cutoff=..., beta=...)`:
- `min_cutoff` (default 1.5): lower = smoother when slow
- `beta` (default 0.007): higher = less lag when moving fast

## Bazzite / Steam Deck-like notes

- Works under **Wayland** (KDE) thanks to uinput.
- Steam Input can sometimes interfere: disable it for the game if needed.
- If the absolute mouse does not appear in RetroArch, check the mouse index.

## Current limitations (v0.2)

- Multi-Wiimote not yet supported.
- The calibration wizard is intentionally simpler and more guided than the original.
- Advanced edge cases of the original P3P/P2PA code may still need fine-tuning.

Contributions to further improve the pose math or the calibration UX are welcome.

## License

Inspired by the original work of arpruss.  
Rewritten code – free to use and modify.
