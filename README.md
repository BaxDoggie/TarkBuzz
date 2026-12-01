# TarkBuzz

**Feel your damage in Escape from Tarkov.** TarkBuzz watches the health figure on your screen and drives Buttplug-compatible devices through [Intiface Central](https://intiface.com/central/): the more hurt you are, the harder it buzzes.

> [!WARNING]
> **18+ only.** This project is intended for adult toys and is NSFW.

> [!NOTE]
> TarkBuzz only **looks at your screen**, the same way a screen recorder does. It never reads or changes game files or game memory, and it sends nothing anywhere except vibration commands to Intiface on your own PC.

TarkBuzz is a work in progress. Bug reports and feedback are welcome in [Issues](https://github.com/BaxDoggie/TarkBuzz/issues).

---

## Contents

- [Features](#features)
- [What you need](#what-you-need)
- [Set up the game](#set-up-the-game)
- [Getting started](#getting-started)
- [The TarkBuzz window](#the-tarkbuzz-window)
- [How it reads the screen](#how-it-reads-the-screen)
- [Other screen sizes](#other-screen-sizes)
- [Troubleshooting](#troubleshooting)
- [Settings and log files](#settings-and-log-files)
- [For developers](#for-developers)

## Features

- **Per-limb damage detection.** Reads all seven limbs (head, thorax, stomach, both arms, both legs) as green, yellow, red or black (destroyed).
- **Your levels, your way.** Set how strongly each colour vibrates; the worst limb you track wins. Untick limbs you don't care about.
- **Dynamic Buzzing.** Optional pulse patterns that get faster the more limbs are hurt.
- **Pause While In Inventory.** Optional break from vibration while your inventory is open.
- **Raid outcome buzz.** Up to 60 seconds at maximum when you survive, die or run through. You pick which ones.
- **Reliable in any light.** Works over dark rooms, bright sky and the death screen without false readings, and holds your last colours while the health figure is hidden.
- **Reconnects on its own** if Intiface closes or the connection drops.
- **Remembers everything.** Every setting is saved automatically.

## What you need

- **Windows 10 or 11.**
- **[Intiface Central](https://intiface.com/central/)** with your device paired. Please read its documentation first.
- **Escape from Tarkov**, set up as below.

## Set up the game

In the game's settings, set **Health Condition** to:

| Setting | Value | Why |
| --- | --- | --- |
| Display | **Always Shown** | TarkBuzz can only read the health figure while it is on screen. |
| Colour | **Polychrome** | The green, yellow and red outline colours are what TarkBuzz reads. |

## Getting started

1. **Download [TarkBuzz.exe](https://github.com/BaxDoggie/TarkBuzz/releases/latest)** from the latest release. It's a single file with nothing to install.
   Windows may warn about an unrecognised app because the exe isn't code-signed: click **More info**, then **Run anyway**.
2. **Start Intiface Central** and click its **Start Server** button.
3. **Open TarkBuzz** and choose the screen the game runs on under **Game monitor**.
4. **Click Connect.** TarkBuzz connects to Intiface (`ws://localhost:12345` by default), lists your devices and starts detection. No device listed? Click **Scan for Devices**.
5. **Load into a raid.** Vibration begins once TarkBuzz has seen your health figure at full health (all limbs green), so menus and loading screens never set it off.
6. **First time?** Click **Show Detection Areas** in game and check that the outlines sit on the health figure. If they don't, see [Other screen sizes](#other-screen-sizes).

> [!TIP]
> Want to try it without a device? Click **Start Detection** without connecting, then watch the **Detected** column follow your health in game.

## The TarkBuzz window

### Connection

| Control | What it does |
| --- | --- |
| **Server URL** | Where Intiface Central is listening. The default matches Intiface's default. Press Enter to connect. |
| **Connect / Disconnect** | Connects to Intiface and starts detection. Disconnect stops all vibration and detection. |
| **Scan for Devices** | Asks Intiface to look for devices for 10 seconds. |
| **Game monitor** | The screen the game is on. |

### Vibration levels

One slider per colour, from 0 (off) to 1 (maximum). The defaults are:

| Limb colour | Meaning | Default |
| --- | --- | --- |
| Green | Healthy | 0.00 |
| Yellow | Damaged | 0.25 |
| Red | Badly damaged | 0.75 |
| Black | Destroyed | 1.00 |

**Reset to defaults** puts them back.

### Limbs

Each limb has a **Track** checkbox and a **Detected** column.

- **Track:** untick a limb to ignore it for vibration.
- **Detected:** what TarkBuzz currently sees for that limb:

| Detected shows | Meaning |
| --- | --- |
| Not running / Stopped | Detection is off. |
| Checking | Detection has started and is reading the limb. |
| Green, Yellow, Red, Black | The limb's current colour. |
| Checking Red (etc.) | A new colour was seen; it is confirmed on the next reading. |
| Hidden / Green (hidden) | The health figure isn't on screen (inventory, menu, loading, death screen). The last colour is kept. |

### Options

| Option | What it does |
| --- | --- |
| **Dynamic Buzzing** | Pulses instead of a steady buzz. Pulses run at your worst limb's level and get faster with more damaged limbs. |
| **Pause While In Inventory** | Stops vibration while your inventory is open. |
| **Raid outcome buzz** | Up to 60 seconds at maximum when a raid ends as **Death / KIA**, **Survived** or **Run Through**. Tick the ones you want; only Survived is on at first. It stops early as soon as you are back in a raid. |

### Buttons

| Button | What it does |
| --- | --- |
| **Start / Stop Detection** | Starts or stops reading the screen. Stop also stops all vibration but stays connected. |
| **Test Vibration (3 s)** | Plays what your tracked limbs would give right now, for 3 seconds. Needs a device and detection running. |
| **Show Detection Areas** | Draws exactly where TarkBuzz reads: the outline of each limb, the inventory tabs and the raid outcome badge. |
| **Calibrate...** | Moves or resizes those areas if they don't line up (see below). |

The pills at the top right show the connection and whether detection is running. The **Raid** and **Inventory** lines above the buttons show what detection currently sees, and the bar at the bottom shows the latest message and any problems. Hover over any button or option for a short explanation.

## How it reads the screen

The health figure in the top-left corner is a glowing outline whose colour shows each limb's health. TarkBuzz reads only the outline of each limb, so the game world showing through the figure doesn't confuse it.

- **Colour** comes from the outline's hue, which follows limb health whatever is behind it. Lightly damaged limbs show green until they are clearly yellow, so a limb sitting between two colours doesn't flicker.
- **Black (destroyed)** means the limb's outline is much darker than the rest of the figure, so a dark scene doesn't count as black.
- **Hidden figure.** When the figure isn't on screen (inventory, menus, loading, death screen, or the game minimised), TarkBuzz keeps the last colours instead of guessing. Use **Stop Detection** if you alt-tab away and want it quiet.
- **Inventory** is recognised from the tab bar at the top of the screen, and only while the health figure is hidden.
- **Raid outcome** is recognised from the badge on the raid results screen.

## Other screen sizes

Detection was tuned on a 3440x1440 screen and is scaled automatically for others; Windows display scaling (125%, 150% and so on) is handled too. If the outlines from **Show Detection Areas** don't sit on the HUD:

1. Make sure the right screen is chosen under **Game monitor**.
2. Click **Calibrate...** and move or resize each group (health figure, inventory tabs, raid outcome badge) until it lines up.

Calibration is saved per resolution. **Reset** in the calibration window returns to the tuned areas.

## Troubleshooting

<details>
<summary><b>Could not connect</b></summary>

Make sure Intiface Central's server is started and that the port in **Server URL** matches the one in Intiface (12345 by default).
</details>

<details>
<summary><b>My device isn't listed</b></summary>

Pair it in Intiface Central first, then click **Scan for Devices** in TarkBuzz.
</details>

<details>
<summary><b>Nothing vibrates in raid</b></summary>

- Check the **Detected** column. If it says **Not running**, click **Start Detection** (or **Connect**).
- Vibration starts after TarkBuzz has seen all limbs green once. If you start TarkBuzz while already hurt, heal up or start a new raid.
- Green is 0 by default, so a healthy character doesn't vibrate. Use **Test Vibration** to check your device.
- Check the limbs you care about are ticked under **Track**.
</details>

<details>
<summary><b>The Detected column is wrong or always says Hidden</b></summary>

- In the game, set Health Condition to **Always Shown** and **Polychrome**.
- Use **Show Detection Areas** to check the outlines sit on the figure, and **Calibrate...** if they don't.
- Check **Game monitor** is the screen the game is on.
</details>

<details>
<summary><b>It keeps vibrating after I alt-tab</b></summary>

When the figure isn't visible TarkBuzz holds your last damage level. Click **Stop Detection** while you are away, and **Start Detection** when you are back.
</details>

<details>
<summary><b>The connection dropped</b></summary>

TarkBuzz says so in the status bar and reconnects every 5 seconds until it succeeds or you click **Disconnect**.
</details>

## Settings and log files

| What | Where |
| --- | --- |
| Settings (saved automatically) | `%APPDATA%\TarkBuzz\settings.json` |
| Log | `%APPDATA%\TarkBuzz\tarkbuzz.log` |

Slider levels from older versions (`%USERPROFILE%\.buzz_levels.db`) are carried over the first time. To also log the detected colours, set the environment variable `TARKBUZZ_DEBUG=1` before starting TarkBuzz.

---

## For developers

### Run from source

Requires Python 3.13 on Windows.

```powershell
pip install -r requirements.txt
```

```powershell
python TarkBuzz_gui.py
```

### Build TarkBuzz.exe

Makes a single `dist\TarkBuzz.exe` that runs without Python. It runs the tests first and keeps its build environment in `%LOCALAPPDATA%\TarkBuzz-build`.

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

### Tests

```powershell
python -m unittest discover -s tests
```

Screen capture and the Buttplug connection are replaced with fakes, so the tests need neither the game nor a device. They include real crops recorded in game (`tests/fixtures/`).

### Record and replay what TarkBuzz sees

To check detection against real gameplay, record the screen areas TarkBuzz reads while you play, then replay detection over the recording. Recordings go to `samples/`, stay on your PC and aren't committed.

```powershell
python tools/record_samples.py --seconds 300 --label my_test
```

```powershell
python tools/replay_samples.py samples\<folder> --raw --sheet sheet.png
```

`--raw` shows every reading before smoothing, and `--sheet` saves a contact sheet of the health figure with what was detected.

### Project layout

| Path | What it is |
| --- | --- |
| `TarkBuzz_gui.py` | The window, device control and the detection loop. |
| `TarkBuzz.py` | Screen capture and detection. |
| `TarkBuzz_settings.py` | Loading and saving settings. |
| `assets/health_outline_mask.png` | Where each limb's outline sits in the health figure. |
| `tools/` | The recorder and replay tools. |
| `tests/` | Unit tests and recorded fixtures. |
