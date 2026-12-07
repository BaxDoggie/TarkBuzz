# TarkBuzz roadmap to 1.0

Where TarkBuzz stands at v0.2.2, and what has to happen before a 1.0 release
and a listing among game integrations for Lovense and other Buttplug toys.

## How changes are made

- **`main`**: released versions only. Each release is a tag (v0.2.2, ...) with
  an exe on GitHub Releases.
- **`beta`**: changes that are ready to test, or tested and waiting for a
  release. Test builds come from here. When a round of testing passes, `beta`
  is merged into `main` and tagged.
- **`feature/<name>`**: work in progress, branched from `beta` and merged back
  into it once it works (for example `feature/screen-sizes`).

## Where it stands (v0.2.2)

TarkBuzz is a Windows desktop app. It reads Escape from Tarkov's health
figure from the screen, never from game memory or files, and drives toys
through Intiface Central (Buttplug protocol). Lovense toys work through
Intiface.

- **Detection (`TarkBuzz.py`).** dxcam captures the game monitor. The colour
  of each of the seven limbs comes from the hue of its outline, using a
  traced outline mask (`assets/health_outline_mask.png`): green, yellow, red,
  or black for destroyed. Inventory is recognised from the tab bar and the
  raid outcome (KIA, Survived, Run Through) from the results badge. Every
  reading is debounced. Regions were tuned at 3440x1440 and scale the way the
  game scales its UI, with calibration for each resolution.
- **App (`TarkBuzz_gui.py`).** A Tk window, an asyncio thread for Buttplug and
  one detection worker thread. Vibration follows the worst tracked limb, with
  optional pulse patterns, a pause while in the inventory, and an up-to-60 s
  buzz when a raid ends. It reconnects on its own.
- **Settings (`TarkBuzz_settings.py`).** JSON in `%APPDATA%\TarkBuzz`, written
  atomically and validated on load.
- **Quality.** 115 unit tests pass, including real in-game crops. CI runs them
  on Windows. A PyInstaller single-file exe ships on GitHub Releases with a
  SHA-256.

## 1. Must fix before 1.0

| # | Issue | Status |
|---|---|---|
| 1 | A device without a vibrator (or one that errors) stopped every device listed after it. | **Done.** Only devices that can vibrate are sent to, all at once, with errors caught per device. The others are marked "can't vibrate, ignored". |
| 2 | No vibration for a whole raid started while injured (it waited for all limbs green). | **Done, needs an in-game check.** Monitoring also starts once the health figure has been on screen for 3 s with every limb read. The same rule ends the raid outcome buzz. |
| 3 | Kept vibrating after leaving the game. | **Done, needs an in-game check.** New option *Pause When Game Isn't In Front* (on by default). Damage vibration also stops after the figure has been hidden for 20 s outside the inventory. |
| 4 | No panic stop and no overall maximum; the raid buzz was always 1.0 for 60 s. | **Done.** Ctrl+Alt+End stops everything from anywhere. A **Max** slider caps every command. The raid buzz has its own level and length (5-300 s). |
| 5 | No licence. | **Done.** MIT `LICENSE`. |
| - | UI could freeze for 5 s and then error when the detection thread was busy. | **Done.** It waits at most 2 s, then shows a message, and never errors. |
| 6 | Screen sizes other than 3440x1440 not checked in game. | **Open.** Being done alongside in-game testing (see section 2). Also check the window fits on a 1080p screen: it is about 1110 px tall at 100% scaling. |
## 2. In-game testing

Run these together in game before 1.0. The **Output** line in the window
shows what is being sent and why it is paused, and the log
(`%APPDATA%\TarkBuzz\tarkbuzz.log`) records each change.

**Detection (issue 2)**
- [x] Start a raid at full health: Raid line turns to *In raid; monitoring* at once.
- [x] Start a raid already hurt (a limb yellow, red or black): monitoring starts within about 3 s.
- [x] Main menu, hideout menus, loading and the queue screen never start monitoring.
- [x] After death or extract, the outcome buzz runs, then ends when the next raid loads.
- [x] Gradient: a slightly hurt limb buzzes gently (about 0.1 with default levels) and gets stronger as it turns yellow, then red.
- [x] Show Detection Areas lines up on the health figure at 3440x1440 (4 Dec).
- [x] With Show Detection Areas on in a raid, every limb still reads correctly (the overlay is now hidden from capture; before, the left arm read Unknown).

**Pauses (issue 3)**
- [x] Alt-tab out mid-raid while hurt: Output says *Paused (game isn't in front)*. Vibration resumes when you go back.
- [ ] Check this with the game in Borderless and in Fullscreen. The game's window title or process must be recognised, so check that anti-cheat doesn't block it.
- [ ] Inventory open with *Pause While In Inventory* off: it keeps vibrating past 20 s.

**Safety and devices (issues 1 and 4)**
- [x] Ctrl+Alt+End in game stops everything. The status bar says *Panic stop*.
- [x] Max at 0.5: no command goes above 0.5, including Test Vibration and the raid buzz.
- [x] Raid buzz level and seconds are used, and saved after a restart.
- [ ] A Lovense toy alone, two toys together, and a toy that can't vibrate (if available) alongside one that can.

**Screen sizes (issue 6)**
- [ ] 1920x1080, 2560x1440, 3840x2160, a 16:10 screen and 32:9: Show Detection Areas lines up on the HUD, inventory tabs and raid badge. Record fixtures with `tools/record_samples.py`.
- [ ] Windows scaling at 125% and 150%.
- [ ] The window fits on a 1080p screen.

## 3. Robustness

- **Resolution or display-mode changes mid-session.** The dxcam camera is
  created once. dxcam 0.3.0 has output recovery, but if the frame size stops
  matching `resolution()`, every region reads as off screen and detection goes
  quiet without saying so. Recreate the camera on a mismatch and say so in
  the status bar (`TarkBuzz.py:491`).
- **Name the minimum Intiface Central version.** buttplug-py 1.0 uses the
  newer protocol. Document the oldest Intiface Central version that works,
  and turn a handshake error into a plain "update Intiface Central" message.
- **Display mode.** The detection overlay can't be drawn over exclusive
  fullscreen. Document **Borderless** (or Windowed) as the setting for
  calibration, and confirm capture works in each mode.

## 4. Release and distribution

- **Build the exe in GitHub Actions** on a tag, not on a local PC. Publish
  the SHA-256 automatically and add a build-provenance attestation. That
  answers "is this exe safe?" for list moderators and users.
- **Shrink the exe and get fewer antivirus false positives.** Switch to
  `opencv-python-headless`, since the GUI parts of OpenCV aren't used. Think
  about shipping a one-folder zip as well as the one-file exe, because
  one-file PyInstaller builds are flagged more often. Look into code signing
  (for example Azure Trusted Signing, or SignPath for open-source projects).
- **Version in the app.** Add a `__version__`, show it in the window and the
  log, and set it in the exe's file properties. An update check, if any, must
  be opt-in: the README promises that nothing is sent anywhere.
- **Developer requirements.** `tools/make_icon.py` needs Pillow, which isn't in
  `requirements.txt`. Add a `requirements-dev.txt` with Pillow and the
  pinned PyInstaller.
- **Project files.** Add a `CHANGELOG.md` and issue templates. The bug report
  should ask for the resolution, Windows scaling, monitor, display mode, toy
  and the log file.

## 5. Getting listed (Lovense and other toy game lists)

- **Confirm what the target list needs.** No official Lovense or Intiface
  games list with a formal submission process turned up. Most listings are
  community-run. Read the chosen list's rules first: some want an
  open-source licence, a demo video or a tested-device list.
- **A "Lovense" section in the README.** How to pair a Lovense toy in
  Intiface Central (Bluetooth, or the Lovense USB dongle), and a table of
  toys tested with TarkBuzz.
- **Disclaimers.** Add "Not affiliated with Battlestate Games or Lovense"
  and a note on anti-cheat: TarkBuzz only captures the screen and draws a
  click-through overlay, it doesn't touch the game, and it is used at your
  own risk. Use no game logos or artwork.
- **Listing material.** A short demo video or GIF of damage turning into
  vibration, a social preview image, and a repo description and topics such
  as `escape-from-tarkov`, `buttplug`, `intiface`, `lovense`, `haptics`.

## 6. Nice to have (after 1.0)

- Per-device intensity and choosing which devices take part.
- Events beyond limb colour: bleeding, fractures, pain, low energy or water.
- A package layout (`tarkbuzz/` with `engine`, `gui`, `settings`) and a
  linter (ruff) in CI.
- Lovense Remote "Game Mode" as a second way to connect, for Lovense owners who don't use Intiface (TarkBuzz is Intiface-only for 1.0).
- Linux and Proton support (would need a capture backend other than dxcam).

## 1.0 checklist

- [x] Items 1-5 in section 1 and the UI freeze fixed
- [ ] Section 2 in-game testing passed, including item 6
- [ ] Tested on at least three resolutions, with one toy that vibrates and one that doesn't
- [x] Panic hotkey and maximum intensity in place
- [ ] `LICENSE`, `CHANGELOG.md`, disclaimers and the Lovense section in the README
- [ ] Exe built and checksummed by CI, version shown in the app
- [ ] Demo video and listing text ready
