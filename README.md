# TarkBuzz

WIP prototype for screen-based haptics in Escape from Tarkov.

**18+ NSFW warning.**

TarkBuzz reads the game screen and turns in-game damage indicators into vibration output for Buttplug-compatible devices.

It never touches game files or game memory. It only reads what is on screen, which is the safest approach for a visual detection tool.

Please read the [Intiface Central](https://intiface.com/central/) documentation before setting this up and using it in game.

## What it does

- reads the health figure from the game screen and detects each limb's colour (green, yellow, red, black)
- vibrates at the level you set for each colour (the worst tracked limb wins), or in pulses with **Dynamic Buzzing**
- pauses while you are in the inventory (optional)
- detects the raid result (killed in action, survived, run through) and can vibrate at maximum for 60 seconds

## Game requirements

- Health Condition must be set to "Always Shown"
- Health Condition should be set to "polychrome"
- Windows only

## Running it

1. Install Python 3.13 and the dependencies:
   `pip install -r requirements.txt`
2. Start [Intiface Central](https://intiface.com/central/) and start its server.
3. Run the app: `python TarkBuzz_gui.py`
4. Pick the monitor the game runs on under **Game monitor**.
5. Click **Connect** (default server `ws://localhost:12345`). Detection starts, and your devices appear in the list. If a device is missing, click **Scan for Devices**.
6. Use **Show Detection Areas** in game to check the boxes line up with the health figure.

You can also click **Start Detection** without connecting, to check detection in game (the **Detected** column) before using a device. **Stop Detection** stops all vibration but stays connected.

If Intiface closes or the connection drops, TarkBuzz says so in the status bar and reconnects every 5 seconds until it succeeds or you click **Disconnect**.

## Other screen sizes and calibration

Detection areas were tuned on a 3440x1440 screen. Other resolutions are scaled from that (width and height separately), which may not line up on other aspect ratios. If the boxes from **Show Detection Areas** miss the HUD, click **Calibrate...** and move or resize each group (health figure, inventory tabs, raid outcome badge) until they line up. Calibration is saved per resolution, and the defaults (0, 0, 100%) are exactly the tuned areas.

## Settings and logs

Every setting is saved automatically to `%APPDATA%\TarkBuzz\settings.json`. Slider levels saved by older versions (`~/.buzz_levels.db`) are carried over the first time.

The log is written to `%APPDATA%\TarkBuzz\tarkbuzz.log`. Set the `TARKBUZZ_DEBUG=1` environment variable to also log detected limb colours and levels.

## Troubleshooting

- **The boxes are in the wrong place.** Check the game is on the monitor chosen under **Game monitor**, then use **Calibrate...**. Windows display scaling (125%, 150%, ...) is handled automatically.
- **Could not connect.** Make sure the Intiface Central server is started and the URL matches its port.
- **No devices listed.** Connect the device in Intiface Central, or click **Scan for Devices**.

## Building TarkBuzz.exe

To make a single `.exe` that runs without Python:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

It runs the tests, then writes `dist\TarkBuzz.exe`. The build environment lives in `%LOCALAPPDATA%\TarkBuzz-build`.

## Tests

`python -m unittest discover -s tests`

The tests replace the screen capture and the Buttplug connection with fakes, so they need neither the game nor a device.
