<h1 align="center">TarkBuzz</h1>

<p align="center">
  <b>Feel your damage in Escape from Tarkov.</b><br>
  TarkBuzz watches the health figure on your screen and drives Buttplug-compatible devices through
  <a href="https://intiface.com/central/">Intiface Central</a>: the more hurt you are, the harder it buzzes.
</p>

<p align="center">
  <a href="https://github.com/BaxDoggie/TarkBuzz/releases/latest"><img alt="Download the latest release" src="https://img.shields.io/github/v/release/BaxDoggie/TarkBuzz?label=Download&style=for-the-badge&color=4f8cff"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-2b303b?style=for-the-badge">
  <img alt="18+ only" src="https://img.shields.io/badge/18%2B-only-ff6b6b?style=for-the-badge">
</p>

<p align="center">
  <img src="docs/screenshot.png" alt="The TarkBuzz window, connected to a device with detection running" width="620">
</p>

> [!WARNING]
> **18+ only.** This project is intended for adult toys and is NSFW.

> [!NOTE]
> TarkBuzz only **looks at your screen**, the same way a screen recorder does. It never reads or changes game files or game memory, and it sends nothing anywhere except vibration commands to Intiface on your own PC.

TarkBuzz is a work in progress. Bug reports and feedback are welcome in [Issues](https://github.com/BaxDoggie/TarkBuzz/issues).

---

## Contents

- [Quick start](#quick-start)
- [Features](#features)
- [What you need](#what-you-need)
- [Set up the game](#set-up-the-game)
- [Getting started](#getting-started)
- [The TarkBuzz window](#the-tarkbuzz-window)
- [How it reads the screen](#how-it-reads-the-screen)
- [Other screen sizes](#other-screen-sizes)
- [Troubleshooting](#troubleshooting)
- [Updating and uninstalling](#updating-and-uninstalling)
- [Settings and log files](#settings-and-log-files)
- [For developers](#for-developers)

## Quick start

1. Download **[TarkBuzz.exe](https://github.com/BaxDoggie/TarkBuzz/releases/latest)**.
2. In Tarkov, set **Health Condition** to **Always Shown** and **Polychrome**.
3. Start **Intiface Central**, pair your device and click **Start Server**.
4. Open TarkBuzz, pick your **Game monitor** and click **Connect**.
5. Load into a raid. It starts buzzing when you get hurt.

**Panic stop:** press **Ctrl+Alt+End** at any time, even in game, to stop all vibration at once.

The full walkthrough is in [Getting started](#getting-started).

## Features

- **Per-limb damage detection.** Reads all seven limbs (head, thorax, stomach, both arms, both legs) as green, yellow, red or black (destroyed).
- **Your levels, your way.** Set how strongly each colour vibrates; the worst limb you track wins. Untick limbs you don't care about.
- **Dynamic Buzzing.** Optional pulse patterns that get faster the more limbs are hurt.
- **Pause While In Inventory.** Optional break from vibration while your inventory is open.
- **Pause When Game Isn't In Front.** Stops vibrating when you alt-tab away, and after the health figure has been gone for 20 seconds.
- **Panic stop and a Max level.** Ctrl+Alt+End stops everything from anywhere, and the **Max** slider caps every buzz.
- **Raid outcome buzz.** A buzz at the level and length you choose (up to 60 seconds at full strength by default) when you survive, die or run through. You pick which ones.
- **Reliable in any light.** Works over dark rooms, bright sky and the death screen without false readings, and holds your last colours while the health figure is hidden.
- **Works on any screen size.** Scales to your resolution and Windows display scaling, with calibration if you need it.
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

1. **Download [TarkBuzz.exe](https://github.com/BaxDoggie/TarkBuzz/releases/latest)** from the latest release. It's a single file with nothing to install. Put it anywhere you like, such as your desktop.
   Windows may warn about an unrecognised app because the exe isn't code-signed: click **More info**, then **Run anyway**.
2. **Start Intiface Central** and click its **Start Server** button.
3. **Open TarkBuzz** and choose the screen the game runs on under **Game monitor**.
4. **Click Connect.** TarkBuzz connects to Intiface (`ws://localhost:12345` by default), lists your devices and starts detection. No device listed? Click **Scan for Devices**.
5. **Load into a raid.** Vibration begins once TarkBuzz has seen your health figure on screen for a few seconds (at once if every limb is green), so menus and loading screens never set it off. It works when you start a raid already hurt, too.
6. **First time?** Click **Show Detection Areas** in game and check that the outlines sit on the health figure. If they don't, see [Other screen sizes](#other-screen-sizes).

> [!TIP]
> Want to try it without a device? Click **Start Detection** without connecting, then watch the **Detected** column follow your health in game.

## The TarkBuzz window

Hover over any button or option in TarkBuzz for a short explanation.

### Status pills

The two pills at the top right show, at a glance:

| Pill | Dot |
| --- | --- |
| **Connection** | Green when connected (with the device count), amber while connecting or reconnecting, red if the connection was lost, grey when not connected. |
| **Detection** | Green while TarkBuzz is reading the screen, grey when it is off. |

### Connection

| Control | What it does |
| --- | --- |
| **Server URL** | Where Intiface Central is listening. The default matches Intiface's default. Press Enter to connect. |
| **Connect** | Connects to Intiface and starts detection. |
| **Disconnect** | Stops all vibration and detection, then disconnects. |
| **Scan for Devices** | Asks Intiface to look for devices for 10 seconds. |
| **Game monitor** | The screen the game is on. Changing it while detection runs restarts detection on the new screen. |
| **Devices** | The devices Intiface has connected. Every device that can vibrate is used; any that can't (such as a stroker) are marked and left alone. |

### Limbs

Each limb has a **Track** checkbox and a **Detected** badge.

- **Track:** untick a limb to ignore it for vibration. It is still shown under Detected.
- **Detected:** what TarkBuzz currently sees for that limb:

| Detected shows | Meaning |
| --- | --- |
| Not running / Stopped | Detection is off. |
| Checking | Detection has started and is reading the limb. |
| Green, Yellow, Red, Black | The limb's current colour. |
| Checking Red (etc.) | A new colour was seen; it is confirmed on the next reading. |
| Hidden / Green (hidden) | The health figure isn't on screen (inventory, menu, loading, death screen). The last colour is kept. |
| Unknown | The limb couldn't be read for a few seconds while the figure was on screen. |

### Vibration levels

One slider per colour, from 0 (off) to 1 (maximum). Vibration follows the worst limb you track. The defaults are:

| Limb colour | Meaning | Default |
| --- | --- | --- |
| Green | Healthy | 0.00 |
| Yellow | Damaged | 0.25 |
| Red | Badly damaged | 0.75 |
| Black | Destroyed | 1.00 |

The game shades limb health smoothly from green through yellow to red, and so does the vibration: a limb partway between green and yellow gets a level partway between those two sliders. With the defaults, a slightly hurt limb buzzes at about 0.1 and a fully yellow one at 0.25. Black (destroyed) always uses its own slider.

The **Max** slider below them caps every buzz TarkBuzz sends: damage, pulses, the raid outcome buzz and Test Vibration. It is 1.00 (no cap) by default.

**Reset to defaults** puts the colour sliders back.

### Options

| Option | What it does | Default |
| --- | --- | --- |
| **Dynamic Buzzing** | Pulses instead of a steady buzz. Pulses run at your worst damaged limb's level and get faster with more damaged limbs. Healthy (green) limbs never pulse. | Off |
| **Pause While In Inventory** | Stops vibration while your inventory is open. | On |
| **Pause When Game Isn't In Front** | Stops vibration while another window (including TarkBuzz itself) is in front of the game, such as after alt-tab. | On |
| **Raid outcome buzz** | Buzzes when a raid ends as **Death / KIA**, **Survived** or **Run Through**; tick the ones you want. **Level** sets how strong and **For up to** how long (5 to 300 seconds). It stops early as soon as you are back in a raid. | Survived only, 1.00 for 60 s |

### Raid and Inventory

The panel above the buttons shows what detection is doing right now:

| Line | Examples |
| --- | --- |
| **Raid** | *Detection not running*, *Waiting for raid start* (TarkBuzz hasn't seen the health figure yet), *In raid; monitoring*, *Survived (vibration for up to 60 seconds)*. |
| **Inventory** | *Checking*, *In inventory*, *Not in inventory*. |
| **Output** | What is being sent: *Vibrating at 0.75*, *Pulsing at 0.75*, *Off (no damage)*, *Paused (game isn't in front)*, *Paused (inventory open)*, *Raid outcome buzz at 1.00*, *No device that can vibrate*. |

### Buttons

| Button | What it does |
| --- | --- |
| **Start / Stop Detection** | Starts or stops reading the screen. Works without a device. Stop also stops all vibration but stays connected. **Ctrl+Alt+End** does the same from anywhere. |
| **Test Vibration (3 s)** | Vibrates at your **Max** level for 3 seconds, so you can check your devices work. Needs a device and detection running. |
| **Show / Hide Detection Areas** | Draws exactly where TarkBuzz reads, on top of the game: the outline of each limb, the inventory tabs and the raid outcome badge. Clicks pass through to the game, and detection ignores the drawing, so you can leave it on while you play. It won't show in screenshots or recordings either. |
| **Calibrate...** | Moves or resizes those areas if they don't line up (see [Other screen sizes](#other-screen-sizes)). |
| **Quit** | Stops all vibration, disconnects and closes TarkBuzz. Closing the window does the same. |

The bar at the bottom shows the latest message, with problems in red.

## How it reads the screen

The health figure in the top-left corner is a glowing outline whose colour shows each limb's health. TarkBuzz reads only the outline of each limb, so the game world showing through the figure doesn't confuse it.

- **Colour** comes from the outline's hue, which follows limb health whatever is behind it. The vibration level follows that hue smoothly. The colour name shown switches halfway between green and yellow, and a limb sitting right on that point doesn't flicker.
- **Black (destroyed)** means the limb's outline is much darker than the rest of the figure, so a dark scene doesn't count as black.
- **Changes are confirmed** over two readings (about a second), so one odd frame never sets off a buzz.
- **Hidden figure.** When the figure isn't on screen (inventory, menus, loading, death screen, or the game minimised), TarkBuzz keeps the last colours instead of guessing. Outside the inventory, damage vibration stops once the figure has been gone for 20 seconds.
- **Inventory** is recognised from the tab bar at the top of the screen, and only while the health figure is hidden.
- **Raid outcome** is recognised from the badge on the raid results screen.

## Other screen sizes

Detection was tuned on a 3440x1440 screen and is scaled automatically for others, the way the game scales its own interface: the areas keep their shape, the health figure stays in the top-left corner and the inventory tabs and raid badge stay centred. Windows display scaling (125%, 150% and so on) is handled too. Not every screen size has been checked in game yet, so if the outlines from **Show Detection Areas** don't sit on the HUD:

1. Make sure the right screen is chosen under **Game monitor**.
2. Click **Calibrate...**. The detection areas are drawn over the game while the window is open.
3. For each group (health figure, inventory tabs, raid outcome badge), change **Move X**, **Move Y** (in pixels) and **Size** (50% to 200%) until the outlines line up. The drawing updates as you type.

Calibration is saved for each resolution separately. **Reset** returns a group to the tuned default (0, 0, 100%). If a group is moved even partly off the screen, the window says so: TarkBuzz can't read it there.

## Troubleshooting

<details>
<summary><b>Windows won't let me open TarkBuzz.exe</b></summary>

The exe isn't code-signed, so SmartScreen warns about it. Click **More info**, then **Run anyway**. If your antivirus removes it, restore it from quarantine or [run from source](#run-from-source).
</details>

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
- Check the **Raid** line. If it says *Waiting for raid start*, TarkBuzz hasn't seen the health figure yet: check the game settings below and **Show Detection Areas**.
- Check the **Output** line: it says why nothing is sent, such as *Paused (game isn't in front)*.
- Green is 0 by default, so a healthy character doesn't vibrate. Use **Test Vibration** to check your device.
- Check the limbs you care about are ticked under **Track**.
- With **Pause While In Inventory** on, vibration stops while the inventory is open.
</details>

<details>
<summary><b>The Detected column is wrong or always says Hidden</b></summary>

- In the game, set Health Condition to **Always Shown** and **Polychrome**.
- Use **Show Detection Areas** to check the outlines sit on the figure, and **Calibrate...** if they don't.
- Check **Game monitor** is the screen the game is on.
</details>

<details>
<summary><b>It keeps vibrating after I alt-tab</b></summary>

With **Pause When Game Isn't In Front** on (the default), vibration stops as soon as another window is in front of the game. If it doesn't, check that the option is ticked, and use **Ctrl+Alt+End** to stop everything at once.
</details>

<details>
<summary><b>The connection dropped</b></summary>

The connection pill turns red, the status bar says so, and TarkBuzz reconnects every 5 seconds until it succeeds or you click **Disconnect**.
</details>

## Updating and uninstalling

- **Update:** download the new **TarkBuzz.exe** from the [latest release](https://github.com/BaxDoggie/TarkBuzz/releases/latest) and replace the old one. Your settings are kept.
- **Uninstall:** delete **TarkBuzz.exe**. To remove your settings and log too, delete the `%APPDATA%\TarkBuzz` folder.

## Settings and log files

| What | Where |
| --- | --- |
| Settings (saved automatically) | `%APPDATA%\TarkBuzz\settings.json` |
| Log | `%APPDATA%\TarkBuzz\tarkbuzz.log` |

Paste `%APPDATA%\TarkBuzz` into File Explorer's address bar to open the folder. When reporting a bug, attaching the log helps.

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
| `docs/` | Images for this README. |

## License

TarkBuzz is released under the [MIT License](LICENSE).
