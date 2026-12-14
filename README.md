# wiilightgun 2 — Wiimote light gun for Linux (Bazzite / Steam)

A full rewrite of [arpruss/wii-lightgun](https://github.com/arpruss/wii-lightgun) (MIT) for Linux and
Bazzite. Same principle (4 IR LEDs around the screen + homography), but built around an easy calibration.

| | Original | wiilightgun 2 |
|---|---|---|
| Language / GUI | Python 3 + Tk/pygame, OpenCV | Python 3.11+, **Qt 6 (PySide6)**, numpy only |
| Wiimote access | home-made Bluetooth stack (pydbus/hidapi) | **`hid-wiimote` kernel driver (evdev)**: reconnection is handled by BlueZ |
| Dependencies | needs compiling OpenCV / evdev | prebuilt wheels only (`evdev-binary`), no compiler needed |
| Calibration | centre (Wiimote upside down) + 4 corners + manual LED measurement | **one wizard: 9 shots**, live verification, self-diagnosis |
| Smoothing | exponential | **One-Euro** (steady when still, no lag when moving) |
| Only 3 LEDs visible | P3P (experimental) | the 4th LED is reconstructed |
| Steam | — | `wiilightgun-steam %command%` (the game always starts) |
| Game presets | — | `--hotd` (The House of the Dead: Remake), `--blueestate` (Blue Estate), `--relative` (games that read mouse movement) |

## Install (Bazzite)

```bash
./install.sh          # venv in ~/.local/share, udev rule (sudo), launchers
wiilightgun doctor    # checks everything, reads the IR camera for 4 s
```

1. **Pair the Wiimote** in the system Bluetooth settings (red SYNC button, or 1+2, then add
   "Nintendo RVL-CNT-01"). The kernel then creates the *Nintendo Wii Remote / IR / Nunchuk* input devices.
2. **Wire the LEDs** (see below).
3. `wiilightgun gui --calibrate` and follow the wizard (black background, 9 targets, B button).
4. Press **Enable pointer**, or run `wiilightgun run` without any window.

## LED setup

Put **2 IR LEDs above and 2 below the screen, at about 1/3 and 2/3 of its width** (same as the original
project). The IR camera only sees about 41° × 31°, so this placement keeps all 4 LEDs in view up to the corners.

* 940 nm LEDs work. Give **each LED its own resistor**, wired in parallel on the 5 V supply. Example:
  a 5 mm LED rated 100 mA continuous with Vf ≈ 1.6 V → 47 Ω (≈ 72 mA); a 20 mA LED → 200 Ω, and use 2–3 LEDs
  per position to get enough light. Use ½ W resistors above ~50 mA.
* A narrow beam (20°) loses signal off-axis: aim the LEDs at where you play, or lightly sand/tape the dome to
  widen the beam (test on one LED first).
* Flickering LEDs that change at random are usually too faint (current too low) or badly powered. Solder
  rather than using breadboard/Dupont links.

### How far from the screen?

The limit is vertical (camera field of view ≈ 31°). Share of a **55″** screen where the pointer exists in
game (simulation):

| Distance | LEDs flush with the bezel | LEDs 10 % above/below |
|---|---|---|
| 2.0 m | 62 % | 44 % |
| 2.2 m | 83 % | 63 % |
| 2.4 m | 98 % | 80 % |
| 2.5 m | **100 %** | 88 % |
| 2.8 m | 100 % | 100 % |

Rule of thumb: distance ≥ 3.6 × the screen height (LEDs flush with the bezel).

**Closer than that**, the pointer would freeze near the top/bottom edges (with logging enabled the log says "Pointer lost: 1 LED(s)
seen"). With `degraded_tracking = true` (default, `[pointer]` in the config) wiilightgun keeps following the
aim with only 2 LEDs (rotation + scale from the last complete frame) or 1 LED (translation). In simulation at
2 m on a 55″ screen this raises the covered share of the screen from 63 % to 77 % with 0.1–0.3 % error; the
rest still has no LED in view at all, which only more distance or LEDs closer to the screen centre can fix. A larger *target margin* lets
you **calibrate** closer, but it does not create a pointer where the LEDs are out of view while playing.

## Calibration wizard

The background is black and 9 targets appear one by one. Aim at the centre of each and press **B**. The aim
is averaged over the ~250 ms *before* the press, so the trigger pull does not spoil the measurement.

* **−** goes back one target, **2** toggles auto-shoot (hold your aim for 1 s).
* At the end, a live crosshair lets you check the result: **A** saves, **1** starts over, **2** redoes the
  worst target. An error below 0.5 % of the screen diagonal is excellent.
* **LEDs leave the view in the corners?** Press **+** (or **M** on the keyboard) to move the targets away from
  the edges (10 → 15 → 20 → 25 %). The calibration extrapolates to the corners with no loss of accuracy (tested
  in simulation). The same setting is in the main window.
* **Unstable LEDs:** drops shorter than 0.3 s are tolerated (the "4/4" status does not flicker and capture
  still works). An orange warning appears if fewer than 90 % of recent frames see all 4 LEDs: fix the hardware
  (more light, stable power), the tolerance only hides the symptom.

## Steam

Launch options for the game (**full path**: Steam does not have `~/.local/bin` in its PATH; `install.sh`
prints it):

    /home/YOUR_NAME/.local/bin/wiilightgun-steam %command%

The game **always starts**, even if the Wiimote is missing, not calibrated or `/dev/uinput` is refused: the
pointer starts as soon as it can and stops with the game. Diagnostics can be written to a log file (disabled
by default, see [Logging](#logging)), because Steam hides the output of launch options. The `wiilightgun-steam` script isolates Python from Steam's
`LD_PRELOAD` / `LD_LIBRARY_PATH`, and the game gets them back untouched. Calibrate in Desktop mode; Game
mode (gamescope) uses the saved calibration.

### The House of the Dead: Remake (`--hotd`)

    WINEDLLOVERRIDES="winhttp=n,b" /home/YOUR_NAME/.local/bin/wiilightgun-steam --hotd %command%

The preset changes three things:

| Wiimote | Sends |
|---|---|
| **1** / **2** | keyboard **1** / **2** |
| **A** | keyboard **5** |
| pointer **leaves the screen** | automatic **right click** (reload by raising or lowering the gun) |

`B` stays the left click (fire). The reload click fires **once per exit**: the pointer must come back on
screen before it can fire again. "Leaving the screen" means a computed position more than 3 % beyond an edge,
or the LEDs vanishing for more than 0.1 s while you were aiming within 20 % of an edge (gun raised or
lowered out of the camera view). A shorter dropout, or one in the middle of the screen, is ignored.

The game ignores a plain absolute mouse (the crosshair stays in the middle). It was reported to work with a
community BepInEx lightgun patch installed in the game folder and the `WINEDLLOVERRIDES` variable above, which
BepInEx needs under Proton. Also try disabling Steam Input for the game.

**Important:** in the game / patch settings, enable the option that **shows the mouse pointer**. With the
pointer hidden the game locks the cursor after a few seconds and ignores the (absolute) virtual mouse, so the
crosshair freezes even though wiilightgun keeps sending positions (the `[heartbeat]` lines in `run.log` keep
changing). With the pointer shown, the crosshair keeps following the gun. `--hotd` also works with the GUI:
`wiilightgun gui --hotd`.

The same click can be enabled for any game without the preset, in the config file:

```toml
[offscreen]
click = "mouse_right"
```

### Blue Estate (`--blueestate`)

    /home/YOUR_NAME/.local/bin/wiilightgun-steam --blueestate %command%

| Wiimote | Sends |
|---|---|
| **B** | left click (fire) |
| **A** | **middle click** |
| pointer **leaves the screen** | automatic **right click** (reload by raising or lowering the gun) |

It also switches to the **relative mouse** mode (see below), including the "−" + "Home" re-synchronisation, and
accepts `--counts N` to tune the sensitivity. Enable the game's **raw input** setting. The off-screen click
works as described for `--hotd`.

### Games that ignore the pointer: `--relative`

Some games read mouse *movement* (typically the ones with a "raw input" option) and ignore the absolute
position our virtual mouse sends: the real mouse moves the cursor, the gun does not. For those, opt in:

    /home/YOUR_NAME/.local/bin/wiilightgun-steam --relative %command%
    /home/YOUR_NAME/.local/bin/wiilightgun-steam --relative --counts 2400 %command%

(or `wiilightgun run --relative`, `wiilightgun gui --relative`; it combines with `--hotd`). It is **off by
default** because it is less precise than the absolute mode.

* At the first move wiilightgun pushes the game cursor into the top-left corner (the game clamps it there) so
  it knows where it is, then moves it by the difference between two aim positions.
* **Self-healing:** each time you aim clearly beyond a screen edge, the cursor is pushed once more against
  that edge, which cancels any drift (so reload gestures, or just aiming off-screen, re-synchronise it).
  **"−" + "Home"** forces a re-synchronisation (e.g. after a menu or a level change).
* **Sensitivity:** `--counts N` (config: `[output] relative_counts`, default 1920) is the mouse movement that
  crosses the screen width. Tune it per game: if the game cursor reaches the edge *before* your aim does,
  lower it; if it stops short, raise it.
* Prefer the game's **raw input** setting when it has one: it bypasses the desktop's pointer acceleration, which
  otherwise makes the cursor drift away from the aim (on KDE you can also set the "LightgunMouse" device to a
  flat acceleration profile in System Settings → Mouse).

## Configuration

`~/.config/wiilightgun/config.toml` (`wiilightgun config` creates it): smoothing, rumble, calibration target
margin, degraded tracking, button mapping (alternative layer while holding "−"), automatic off-screen click. Calibrations are
stored per Wiimote in `calibration.json`. Unknown key names in the mapping are ignored with a warning.

## Logging

Logging is **disabled by default**: nothing is written and nothing is printed by `wiilightgun run`. To enable it,
edit `~/.config/wiilightgun/config.toml` (`wiilightgun config` creates it) and set:

```toml
[logging]
enabled = true
```

or enable it for a single run with `--log` (for Steam: `wiilightgun-steam --log %command%`). Messages are then
written to `~/.cache/wiilightgun/run.log` (rotated at 1 MB) and printed to stderr when run from a terminal.
Set `enabled = false` again to turn it off.

## Troubleshooting

`wiilightgun doctor` checks the kernel driver, `/dev/uinput`, BlueZ and the IR camera. When the pointer
does not move in a game, [enable logging](#logging) and read `~/.cache/wiilightgun/run.log`:

| Message | Cause |
|---|---|
| `No calibration` | run `wiilightgun gui --calibrate` |
| `Wiimote: waiting` (never `Wiimote connected`) | press a button on the Wiimote, see `doctor` |
| `Cannot create the virtual mouse` | `/dev/uinput` is not accessible: udev rule from `install.sh`, then reboot |
| `No position computed: N LED(s) seen` | the 4 LEDs are not visible: aim at the screen |
| `Pointer lost` / `No more frames from the Wiimote` | LEDs switched off or out of view / Wiimote asleep or disconnected |
| `[heartbeat]` lines keep changing, yet the game does not react | wiilightgun works: the game ignores the virtual mouse |

While the game runs, a `[heartbeat]` line is written to the log every 5 s (`frames`, `moves`, last pointer
position, LEDs seen). If the crosshair freezes but `moves` keeps increasing and the position keeps changing,
wiilightgun is still sending positions and the problem is between the virtual mouse and the game (focus,
cursor lock, Steam Input); if the numbers stop, the problem is on the Wiimote / LED side.

Note: the command-line help and the `doctor` output are currently in French; the GUI follows the system
language (FR/EN). Log messages are in English.

## Simulation mode (no hardware)

`wiilightgun gui --simulate`: the mouse plays the gun in the wizard. `pytest` validates the maths
(calibration, LED labelling, 3-LED reconstruction, filter, buttons, off-screen click) on a simulated camera.

## Known limitations

* IR sensitivity is fixed by the kernel driver (not adjustable, unlike the original).
* No Joy-Con, Quest, Balance Board, no 2-LED (sensor bar) mode, no accelerometer correction: start with the
  gun roughly upright (the tracking then handles roll).
* The virtual mouse is *absolute* (uinput) by default: fine under X11/XWayland; under Wayland/gamescope it
  depends on the game. Games that read relative movement ignore it: use `--relative` (less precise).
* Multi-monitor: the screen chosen in the window is mapped into the virtual desktop.
