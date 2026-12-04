"""TarkBuzz detection engine and vibration mapping.

Reads Escape from Tarkov's health figure, inventory tabs and raid-end badge
from the screen (never game memory or files) and turns them into vibration
levels. All detection state lives in a Detector, which captures through a
ScreenCapture for one monitor.

Regions and thresholds were tuned by hand at 3440x1440. Do not change the
detection rules without checking them in game.
"""
import ctypes
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import dxcam
import numpy as np

log = logging.getLogger("tarkbuzz")

REFERENCE_SCREEN_WIDTH = 3440
REFERENCE_SCREEN_HEIGHT = 1440
# The game lays its menus out in a 16:9 area: on a wider screen that area
# keeps its 16:9 size and is centred, and on a narrower screen it shrinks to
# fit the width. At the 3440x1440 reference the area is 2560x1440. UI sizes
# follow that area's scale and never stretch, so regions keep their shape.
UI_REFERENCE_WIDTH = 2560
DETECTION_INSET = 4
RAID_OUTCOME_REGION = (1440, 845, 1775, 930)
RAID_OUTCOME_CONFIRM_SAMPLES = 3
RAID_OUTCOME_SAMPLE_INTERVAL = 0.5
RAID_RED_MIN_SATURATION = 200
RAID_RED_MIN_VALUE = 140
RAID_MIN_RED_RATIO = 0.25
SURVIVED_GREEN_HUE_RANGE = (35, 85)
SURVIVED_GREEN_MIN_SATURATION = 100
SURVIVED_GREEN_MIN_VALUE = 100
SURVIVED_MIN_GREEN_RATIO = 0.25
RUN_THROUGH_WHITE_MAX_SATURATION = 70
RUN_THROUGH_WHITE_MIN_VALUE = 200
RUN_THROUGH_MIN_WHITE_RATIO = 0.25
RAID_MIN_BADGE_WIDTH_RATIO = 0.60
RAID_MIN_BADGE_HEIGHT_RATIO = 0.35
RAID_BADGE_ASPECT_RANGE = (3.7, 5.2)
RAID_MIN_BADGE_FILL_RATIO = 0.85
RUN_THROUGH_MIN_BADGE_FILL_RATIO = 0.65
RAID_MIN_BADGE_DETAIL_RATIO = 0.005
RAID_MAX_BADGE_CENTER_OFFSET = 0.15

# The health figure is drawn as a glowing outline, one closed shape per limb.
# Polychrome colours the outline from green (full health) through yellow and
# orange to red, and a destroyed limb is drawn as a black outline. Detection
# reads only the outline pixels: the inside of each limb is see-through, so
# sampling it mostly reads the game world behind the HUD.
#
# assets/health_outline_mask.png marks each limb's outline (pixel value 1-7,
# in LIMB_KEYS order) inside HEALTH_FIGURE_REGION, traced from a 3440x1440
# screenshot of a healthy character.
LIMB_KEYS = (
    "head",
    "thorax",
    "stomach",
    "right_arm",
    "left_arm",
    "right_leg",
    "left_leg",
)
HEALTH_FIGURE_REGION = (32, 28, 161, 322)
HEALTH_OUTLINE_MASK_FILE = os.path.join("assets", "health_outline_mask.png")
# An outline pixel counts as coloured at or above this saturation and value.
# Low enough to still see the figure when it fades while nothing changes.
OUTLINE_MIN_SATURATION = 60
OUTLINE_MIN_VALUE = 60
# A limb is coloured when at least this share of its outline is coloured.
LIMB_MIN_COLOURED_RATIO = 0.30
# A limb that isn't coloured is black (destroyed) when its outline is much
# darker than the coloured limbs' outlines: at most this fraction of their
# median brightness. In recordings a destroyed arm measured 0.01-0.32 (its
# edges pick up colour from a bright background), while a limb that is
# merely fading in measured about 0.9.
BLACK_MAX_RELATIVE_VALUE = 0.40
# The figure counts as on screen only when at least this many limbs are
# coloured and the outline stands out from the screen around it. Otherwise
# (inventory, menus, loading and death screens) the last colours are held.
HUD_MIN_COLOURED_LIMBS = 2
HUD_MIN_OUTLINE_CONTRAST = 0.15
# Polychrome health is a smooth hue gradient (OpenCV 0-180): full health
# measured 58-60 in game, yellow is about 30 and red 0. Vibration follows
# that gradient (see gradient_level): GRADIENT_GREEN_HUE and above gives the
# Green level, GRADIENT_YELLOW_HUE the Yellow level and GRADIENT_RED_HUE the
# Red level, with straight lines in between.
GRADIENT_GREEN_HUE = 58
GRADIENT_YELLOW_HUE = 30
GRADIENT_RED_HUE = 0
# The colour name a limb shows: below RED_MAX_HUE (or above
# RED_MIN_WRAP_HUE) is red, below YELLOW_MAX_HUE yellow (orange included),
# and up to GREEN_MAX_HUE green. The yellow/green cut-off sits halfway
# between their gradient points; orange (10-14) stays yellow, as labelled
# in the recordings, though its level is already close to Red.
RED_MAX_HUE = 10
RED_MIN_WRAP_HUE = 170
YELLOW_MAX_HUE = (GRADIENT_GREEN_HUE + GRADIENT_YELLOW_HUE) // 2
GREEN_MAX_HUE = 90
# A limb's hue only moves once a reading is this far from it, so one-step
# jitter in the outline doesn't change the vibration level every sample.
HUE_STEP = 2
# A limb already showing a colour keeps it until its hue is this far past
# the cut-off, so a limb sitting right on a cut-off can't flicker.
HUE_DEAD_ZONE = 4
UNKNOWN_HOLD_SAMPLES = 8
COLOUR_CHANGE_SAMPLES = 2
LIMB_SAMPLE_INTERVAL = 0.5
# A raid counts as started once the health figure has been on screen, with
# every limb read, for this long. Menus and loading screens never show the
# figure, so this also starts monitoring for a raid begun while injured.
RAID_START_STEADY_SECONDS = 3.0
INVENTORY_TAB_REGIONS = {
    "OVERALL": (455, 5, 685, 58),
    "GEAR": (685, 5, 950, 58),
    "HEALTH": (950, 5, 1165, 58),
    "SKILLS": (1165, 5, 1400, 58),
    "MAP": (1400, 5, 1645, 58),
    "TASKS": (1645, 5, 1900, 58),
    "ACHIEVEMENTS": (1900, 5, 2105, 58),
    "PRESTIGE": (2105, 5, 2310, 58),
}
INVENTORY_MIN_TAB_WHITE_RATIO = 0.30
INVENTORY_MIN_TAB_CONTRAST = 0.20
INVENTORY_MIN_TAB_BAR_DARK_RATIO = 0.15
INVENTORY_CONFIRM_SAMPLES = 3
INVENTORY_SAMPLE_INTERVAL = 0.5
DETECTED_COLOUR_RGB = {
    "green": (0, 255, 0),
    "yellow": (255, 255, 0),
    "red": (255, 0, 0),
    "black": (0, 0, 0),
}

# ---------------------------------------------------------------------------
# Vibration levels
# ---------------------------------------------------------------------------

# Vibration level for each detected colour. Read at call time, so the GUI
# can change these through set_colour_levels() while monitoring is running.
DEFAULT_COLOUR_LEVELS = {
    "green_limb": 0.0,
    "yellow_limb": 0.25,
    "red_limb": 0.75,
    "black_limb": 1.0,
}
COLOUR_LEVEL_KEYS = tuple(DEFAULT_COLOUR_LEVELS)
_colour_levels = dict(DEFAULT_COLOUR_LEVELS)


def set_colour_levels(levels):
    """Update vibration levels from a {'green_limb': 0.0, ...} dict."""
    for key in levels:
        if key not in COLOUR_LEVEL_KEYS:
            raise ValueError(f"Unknown colour level: {key}")
    for key, value in levels.items():
        _colour_levels[key] = min(1.0, max(0.0, float(value)))


def get_colour_level(key):
    return _colour_levels[key]


def get_damage_level_for_color(color):
    if color is None:
        return 0.0
    levels = {
        DETECTED_COLOUR_RGB["green"]: _colour_levels["green_limb"],
        DETECTED_COLOUR_RGB["yellow"]: _colour_levels["yellow_limb"],
        DETECTED_COLOUR_RGB["red"]: _colour_levels["red_limb"],
        DETECTED_COLOUR_RGB["black"]: _colour_levels["black_limb"],
    }
    return levels.get(tuple(color), 0.0)


def gradient_level(hue):
    """Vibration level for an outline hue, following the health gradient.

    Green, Yellow and Red levels sit at GRADIENT_GREEN_HUE,
    GRADIENT_YELLOW_HUE and GRADIENT_RED_HUE; a hue in between gets a level
    the same share of the way between the two. Hues past red (wrapping round
    from 180) count as red.
    """
    green = _colour_levels["green_limb"]
    yellow = _colour_levels["yellow_limb"]
    red = _colour_levels["red_limb"]
    if hue > RED_MIN_WRAP_HUE:
        hue = GRADIENT_RED_HUE
    if hue >= GRADIENT_GREEN_HUE:
        return green
    if hue >= GRADIENT_YELLOW_HUE:
        share = (GRADIENT_GREEN_HUE - hue) / (GRADIENT_GREEN_HUE - GRADIENT_YELLOW_HUE)
        return round(green + share * (yellow - green), 3)
    share = min(1.0, (GRADIENT_YELLOW_HUE - hue) / (GRADIENT_YELLOW_HUE - GRADIENT_RED_HUE))
    return round(yellow + share * (red - yellow), 3)


def get_vibration_for_limb(limb_name, color, hue=None):
    """Return the vibration level for a CV-classified limb colour.

    limb_name: one of LIMB_KEYS
    color: canonical RGB tuple, or None when unknown
    hue: the limb's outline hue, if known. A green, yellow or red limb then
        follows the gradient (gradient_level); without it, or for a black
        limb, the colour's own level is used.
    """
    if limb_name.lower() not in LIMB_KEYS:
        raise ValueError(f"Unknown limb: {limb_name}")
    if hue is not None and color is not None and tuple(color) in _GRADIENT_RGB:
        return gradient_level(hue)
    return get_damage_level_for_color(color)


_GRADIENT_RGB = frozenset(
    DETECTED_COLOUR_RGB[name] for name in ("green", "yellow", "red")
)


def calculate_dynamic_buzz_pattern(limb_levels_dict):
    """
    Generate a dynamic buzz pattern based on multiple limbs' damage levels.

    limb_levels_dict: dict of {limb_name: vibration_level} where vibration_level is 0.0-1.0
                     green = 0.0 (no damage, ignored in pattern)

    Returns: list of (intensity, duration_ms) tuples representing pulse pattern

    Pattern logic:
    - Green-only damage produces empty pattern (no buzzing)
    - Pulses run at the worst limb's level
    - More damaged limbs give more pulses with shorter gaps
    """
    # Filter out green (0.0) damage - we don't create patterns for it
    non_green_levels = {k: v for k, v in limb_levels_dict.items() if v > 0.0}

    if not non_green_levels:
        # No damage, return empty pattern
        return []

    num_damages = len(non_green_levels)
    max_level = max(non_green_levels.values())

    # Base pulse cycle times (in milliseconds)
    base_on_time = 150
    base_off_time = 100

    # Adjust pulse frequency based on damage count and severity
    # More damage = faster pulsing; higher severity = longer on-time
    on_time = base_on_time + int(max_level * 100)  # Critical damage has longer pulses
    off_time = max(50, base_off_time - int(num_damages * 15))  # More damage = shorter gaps

    # Number of pulses based on severity
    num_pulses = 2 + num_damages  # At least 2 pulses, more for multiple damages

    # Build pattern: alternate on and off
    pattern = []
    for i in range(num_pulses):
        pattern.append((max_level, on_time))  # Pulse on at max damage level
        if i < num_pulses - 1:  # Don't add final off-time
            pattern.append((0.0, off_time))  # Pulse off

    return pattern


# ---------------------------------------------------------------------------
# Screen geometry (pure functions)
# ---------------------------------------------------------------------------

def enable_dpi_awareness():
    """Make Windows report real pixel sizes, matching what dxcam captures.

    Without this, on a scaled display (125%, 150%, ...) GetSystemMetrics
    returns a smaller, scaled resolution and every region is misplaced.
    Must run before any window is created.
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


enable_dpi_awareness()


def get_primary_resolution():
    return (
        ctypes.windll.user32.GetSystemMetrics(0),
        ctypes.windll.user32.GetSystemMetrics(1),
    )


# ---------------------------------------------------------------------------
# Is the game the window in front?
# ---------------------------------------------------------------------------

GAME_PROCESS_NAMES = frozenset(("escapefromtarkov.exe",))
GAME_WINDOW_TITLE = "escapefromtarkov"  # compared without spaces or case


def is_game_window(title, process_name):
    """True when a window with this title and process (exe file name, or
    None when Windows won't say) belongs to Escape from Tarkov."""
    if process_name:
        return process_name.lower() in GAME_PROCESS_NAMES
    return GAME_WINDOW_TITLE in (title or "").replace(" ", "").lower()


_user32 = ctypes.WinDLL("user32", use_last_error=True) if os.name == "nt" else None
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None
if _user32 is not None:
    from ctypes import wintypes

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD),
    ]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_process_names = {}  # pid -> exe file name, or None when it can't be read


def _process_name(pid):
    if pid in _process_names:
        return _process_names[pid]
    name = None
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if handle:
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                name = os.path.basename(buffer.value)
        finally:
            _kernel32.CloseHandle(handle)
    if len(_process_names) > 256:
        _process_names.clear()
    _process_names[pid] = name
    return name


def game_in_foreground():
    """True when Escape from Tarkov is the window in front.

    Also True when Windows can't say (no foreground window, such as
    mid-alt-tab, or an error), so a failed check never silences the toy.
    The game's process name is used when Windows gives it; anti-cheat can
    refuse that, and then the window title is used instead.
    """
    if _user32 is None:
        return True
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buffer, length + 1)
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return is_game_window(buffer.value, _process_name(pid.value))
    except Exception as e:
        log.debug("Could not read the foreground window: %s", e)
        return True


def ui_scale(actual_width, actual_height):
    """How much larger the game's UI is than at 3440x1440 (1.0 there).

    The same in both directions, so the UI keeps its shape on any screen.
    """
    return min(
        actual_width / UI_REFERENCE_WIDTH,
        actual_height / REFERENCE_SCREEN_HEIGHT,
    )


# Where each group of regions is anchored on screen, as (x, y): "start" is
# the left or top edge, "centre" the middle of the screen.
HEALTH_ANCHOR = ("start", "start")  # HUD in the top-left corner
INVENTORY_ANCHOR = ("centre", "start")  # tab bar along the top
RAID_OUTCOME_ANCHOR = ("centre", "centre")  # badge on the results screen


def scale_region(region, actual_width, actual_height, anchor=("start", "start")):
    """Scale a region tuned at 3440x1440 to the current screen.

    Sizes scale by ui_scale() in both directions. A "start" anchor keeps
    the distance from the left or top edge in proportion; a "centre"
    anchor keeps the distance from the middle of the screen. Exactly the
    tuned region at 3440x1440.
    """
    scale = ui_scale(actual_width, actual_height)
    anchor_x, anchor_y = anchor

    def place(value, reference, actual, how):
        if how == "centre":
            return int(actual / 2 + (value - reference / 2) * scale)
        return int(value * scale)

    left, top, right, bottom = region
    return (
        place(left, REFERENCE_SCREEN_WIDTH, actual_width, anchor_x),
        place(top, REFERENCE_SCREEN_HEIGHT, actual_height, anchor_y),
        place(right, REFERENCE_SCREEN_WIDTH, actual_width, anchor_x),
        place(bottom, REFERENCE_SCREEN_HEIGHT, actual_height, anchor_y),
    )


def detection_inset(actual_width, actual_height):
    """DETECTION_INSET scaled with the UI (the inventory tabs and raid badge
    are shrunk by it before sampling). Exactly DETECTION_INSET at 3440x1440.
    """
    return max(1, round(DETECTION_INSET * ui_scale(actual_width, actual_height)))


def region_on_screen(region, width, height):
    """True when region lies wholly on a width x height screen."""
    left, top, right, bottom = region
    return 0 <= left < right <= width and 0 <= top < bottom <= height


def inset_region(region, inset):
    """Shrink a region by inset on every side, always leaving at least 1 px."""
    left, top, right, bottom = region
    inset_x = max(0, min(inset, (right - left - 1) // 2))
    inset_y = max(0, min(inset, (bottom - top - 1) // 2))
    return left + inset_x, top + inset_y, right - inset_x, bottom - inset_y


def _region_bounds(regions):
    return (
        min(region[0] for region in regions),
        min(region[1] for region in regions),
        max(region[2] for region in regions),
        max(region[3] for region in regions),
    )


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------

# Each group of regions can be nudged and resized as one, on top of the
# normal scaling, for screens where the tuned regions do not line up.
CALIBRATION_GROUPS = {
    "health": "Health figure",
    "inventory": "Inventory tabs",
    "raid": "Raid outcome badge",
}
CALIBRATION_SCALE_RANGE = (0.5, 2.0)
CALIBRATION_OFFSET_LIMIT = 2000


@dataclass(frozen=True)
class GroupCalibration:
    """Move a group of regions by (dx, dy) screen pixels and resize it by
    scale around the group's centre. The default changes nothing."""

    dx: int = 0
    dy: int = 0
    scale: float = 1.0

    @property
    def is_identity(self):
        return self.dx == 0 and self.dy == 0 and self.scale == 1.0

    @classmethod
    def from_dict(cls, data):
        """Build from saved settings, clamping out-of-range values."""
        limit = CALIBRATION_OFFSET_LIMIT
        low, high = CALIBRATION_SCALE_RANGE
        return cls(
            dx=max(-limit, min(limit, int(data.get("dx", 0)))),
            dy=max(-limit, min(limit, int(data.get("dy", 0)))),
            scale=max(low, min(high, float(data.get("scale", 1.0)))),
        )

    def to_dict(self):
        return {"dx": self.dx, "dy": self.dy, "scale": self.scale}


IDENTITY_CALIBRATION = GroupCalibration()


def calibrate_regions(regions, calibration):
    """Apply a GroupCalibration to already-scaled regions.

    Returns the regions unchanged for the default calibration, so
    detection is exactly as tuned unless the user calibrates.
    """
    if calibration.is_identity:
        return list(regions)
    left, top, right, bottom = _region_bounds(regions)
    center_x = (left + right) / 2
    center_y = (top + bottom) / 2
    scale = calibration.scale

    def move_x(x):
        return int(round(center_x + (x - center_x) * scale + calibration.dx))

    def move_y(y):
        return int(round(center_y + (y - center_y) * scale + calibration.dy))

    return [
        (move_x(l), move_y(t), move_x(r), move_y(b))
        for l, t, r, b in regions
    ]


def resolution_key(width, height):
    return f"{width}x{height}"


# ---------------------------------------------------------------------------
# Monitors and screen capture
# ---------------------------------------------------------------------------

@dataclass
class Monitor:
    """One display that dxcam can capture."""

    device_idx: int
    output_idx: int
    name: str  # Windows device name, such as \\.\DISPLAY2; stable across runs
    label: str
    primary: bool
    output: Any = field(default=None, repr=False, compare=False)

    def desktop_rect(self):
        """(left, top, width, height) in desktop pixels, read live."""
        self.output.update_desc()
        rect = self.output.desc.DesktopCoordinates
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def list_monitors():
    """Return the monitors dxcam can capture, or [] if they can't be listed.

    dxcam enumerates outputs once at import; this reads that list so that
    device/output indices match what dxcam.create() expects.
    """
    try:
        factory = vars(dxcam)["__factory"]
        monitors = []
        for device_idx, outputs in enumerate(factory.outputs):
            for output_idx, output in enumerate(outputs):
                output.update_desc()
                metadata = factory.output_metadata.get(output.devicename) or []
                primary = bool(metadata[1]) if len(metadata) > 1 else False
                friendly = ""
                if len(metadata) > 2 and metadata[2]:
                    friendly = metadata[2][0][1]
                width, height = output.resolution
                number = output.devicename.replace("\\\\.\\DISPLAY", "")
                label = f"Display {number}: {friendly or output.devicename} {width}x{height}"
                if primary:
                    label += " (primary)"
                monitors.append(Monitor(
                    device_idx, output_idx, output.devicename, label, primary, output,
                ))
        return monitors
    except Exception as e:
        log.warning("Could not list monitors: %s", e)
        return []


class ScreenCapture:
    """dxcam capture of one monitor (the primary one when monitor is None)."""

    def __init__(self, monitor=None):
        self.monitor = None if monitor is None or monitor.primary else monitor
        self._camera = None
        self._last_frame = None

    def resolution(self):
        if self.monitor is None:
            return get_primary_resolution()
        _, _, width, height = self.monitor.desktop_rect()
        return width, height

    def origin(self):
        """Top-left of this monitor on the desktop, for placing overlays."""
        if self.monitor is None:
            return 0, 0
        left, top, _, _ = self.monitor.desktop_rect()
        return left, top

    def camera(self):
        """Create the dxcam capture on first use instead of at import time."""
        if self._camera is None:
            if self.monitor is None:
                self._camera = dxcam.create(output_color="BGR")
            else:
                self._camera = dxcam.create(
                    device_idx=self.monitor.device_idx,
                    output_idx=self.monitor.output_idx,
                    output_color="BGR",
                )
        return self._camera

    def grab(self, region):
        """Capture a screen region from an up-to-date frame of the screen.

        dxcam returns None when no new frame arrived since its last capture
        of any region, which is always the case for a second region grabbed
        straight after a first. So the whole screen is captured (about 4 ms
        at 3440x1440) and the latest frame kept: None then means the screen
        hasn't changed, and that frame is still exactly what is on screen.
        Each region is cut from it as a copy, safe to modify. A region that
        is not wholly on screen gives an empty image, which detection treats
        as unreadable (numpy would otherwise wrap negative coordinates
        around to the far edge).
        """
        frame = self.camera().grab()
        if frame is not None:
            self._last_frame = frame
        if self._last_frame is None:
            return None
        left, top, right, bottom = (int(v) for v in region)
        height, width = self._last_frame.shape[:2]
        if not region_on_screen((left, top, right, bottom), width, height):
            return self._last_frame[0:0, 0:0].copy()
        return self._last_frame[top:bottom, left:right].copy()

    def release(self):
        camera, self._camera = self._camera, None
        self._last_frame = None
        if camera is not None:
            try:
                camera.release()
            except Exception as e:
                log.warning("Could not release screen capture: %s", e)


# ---------------------------------------------------------------------------
# Colour classification (pure functions)
# ---------------------------------------------------------------------------

def _resource_path(relative):
    """Path to a file shipped with TarkBuzz, also inside the built exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


_health_outline_mask = None


def health_outline_mask():
    """The per-limb outline mask for HEALTH_FIGURE_REGION at 3440x1440."""
    global _health_outline_mask
    if _health_outline_mask is None:
        path = _resource_path(HEALTH_OUTLINE_MASK_FILE)
        mask = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if mask is None:
            raise FileNotFoundError(f"Health outline mask missing: {path}")
        _health_outline_mask = mask
    return _health_outline_mask


_HUE_CUT_OFFS = {
    frozenset(("red", "yellow")): RED_MAX_HUE,
    frozenset(("yellow", "green")): YELLOW_MAX_HUE,
}


def outline_hue_colour(hue, previous=None):
    """Colour name for the median hue of a limb's coloured outline.

    previous: the colour the limb currently shows, if any. Within
    HUE_DEAD_ZONE of the cut-off between it and the new colour, the limb
    keeps showing previous.
    """
    if hue < RED_MAX_HUE or hue > RED_MIN_WRAP_HUE:
        colour = "red"
    elif hue < YELLOW_MAX_HUE:
        colour = "yellow"
    elif hue <= GREEN_MAX_HUE:
        colour = "green"
    else:
        return None
    cut_off = _HUE_CUT_OFFS.get(frozenset((colour, previous)))
    if cut_off is not None and abs(hue - cut_off) < HUE_DEAD_ZONE:
        return previous
    return colour


def classify_health_figure(frame, mask, previous=None, hues=None):
    """Read each limb's outline colour from a capture of the health figure.

    frame: BGR capture of the health figure region.
    mask: outline mask the same size as frame (0 = not outline, 1-7 = the
        limb in LIMB_KEYS order).
    previous: optional {limb: colour} each limb currently shows, for the
        dead zone at the hue cut-offs (see outline_hue_colour).
    hues: optional dict, filled with the median outline hue of each limb
        that was read as green, yellow or red.

    Returns (visible, colours). visible is False when the figure is not on
    screen (inventory, menus, loading or death screens); colours is then
    empty, so callers keep what they had. Otherwise colours maps every limb
    to green, yellow, red, black, or None when that limb can't be read.
    """
    if frame is None or frame.size == 0 or frame.shape[:2] != mask.shape:
        return False, {}
    if frame.shape[-1] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hue, saturation, value = cv2.split(hsv)
    coloured = (saturation >= OUTLINE_MIN_SATURATION) & (value >= OUTLINE_MIN_VALUE)

    readings = {}
    coloured_limbs = 0
    for index, limb in enumerate(LIMB_KEYS, start=1):
        limb_pixels = mask == index
        total = int(np.count_nonzero(limb_pixels))
        if total == 0:
            readings[limb] = (0.0, None, 255.0)
            continue
        limb_coloured = limb_pixels & coloured
        ratio = np.count_nonzero(limb_coloured) / total
        median_hue = float(np.median(hue[limb_coloured])) if ratio > 0 else None
        median_value = float(np.median(value[limb_pixels]))
        readings[limb] = (ratio, median_hue, median_value)
        if ratio >= LIMB_MIN_COLOURED_RATIO:
            coloured_limbs += 1

    # The outline has to stand out from the screen around it; a strongly
    # coloured background (such as a red wall behind a hidden HUD) colours
    # the outline area and its surroundings alike.
    outline = mask > 0
    surroundings = ~cv2.dilate(outline.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    outline_ratio = np.count_nonzero(coloured & outline) / max(1, np.count_nonzero(outline))
    surroundings_ratio = (
        np.count_nonzero(coloured & surroundings) / max(1, np.count_nonzero(surroundings))
    )
    visible = (
        coloured_limbs >= HUD_MIN_COLOURED_LIMBS
        and outline_ratio - surroundings_ratio >= HUD_MIN_OUTLINE_CONTRAST
    )
    if not visible:
        return False, {}

    coloured_brightness = float(np.median([
        median_value
        for ratio, _, median_value in readings.values()
        if ratio >= LIMB_MIN_COLOURED_RATIO
    ]))
    colours = {}
    for limb, (ratio, median_hue, median_value) in readings.items():
        if ratio >= LIMB_MIN_COLOURED_RATIO:
            colours[limb] = outline_hue_colour(median_hue, (previous or {}).get(limb))
            if hues is not None and colours[limb] is not None:
                hues[limb] = median_hue
        elif median_value <= BLACK_MAX_RELATIVE_VALUE * coloured_brightness:
            colours[limb] = "black"
        else:
            colours[limb] = None
    return True, colours


def all_limbs_green(colors):
    """Return True only when every limb region in colors is detected as green."""
    return all(
        colors.get(limb) == DETECTED_COLOUR_RGB["green"]
        for limb in LIMB_KEYS
    )


def _sample_region(frame, capture_region, sample_region, inset):
    left, top, right, bottom = inset_region(sample_region, inset)
    capture_left, capture_top, _, _ = capture_region
    return frame[
        top - capture_top:bottom - capture_top,
        left - capture_left:right - capture_left,
    ]


def _bright_neutral_ratio(frame, capture_region, sample_region, inset):
    sample = _sample_region(frame, capture_region, sample_region, inset)
    if sample.size == 0:
        return 0.0

    darkest_channel = sample.min(axis=2)
    brightest_channel = sample.max(axis=2)
    bright_neutral = (
        (darkest_channel > 170)
        & ((brightest_channel - darkest_channel) < 70)
    )
    return cv2.countNonZero(bright_neutral.astype(np.uint8)) / bright_neutral.size


def _dark_pixel_ratio(frame, capture_region, sample_region, inset):
    sample = _sample_region(frame, capture_region, sample_region, inset)
    if sample.size == 0:
        return 0.0

    grayscale = cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY)
    dark_pixels = grayscale < 100
    return cv2.countNonZero(dark_pixels.astype(np.uint8)) / dark_pixels.size


def _raid_badge_detected(
    frame,
    hue_ranges,
    minimum_saturation,
    minimum_value,
    minimum_color_ratio,
    maximum_saturation=255,
    minimum_fill_ratio=RAID_MIN_BADGE_FILL_RATIO,
):
    empty_metrics = {
        "color_ratio": 0.0,
        "aspect": 0.0,
        "fill": 0.0,
        "detail": 0.0,
        "center_offset": 1.0,
        "width_ratio": 0.0,
        "height_ratio": 0.0,
    }
    if frame is None or frame.size == 0:
        return False, empty_metrics

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    color_mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for hue_min, hue_max in hue_ranges:
        color_mask |= cv2.inRange(
            hsv,
            np.array([hue_min, minimum_saturation, minimum_value]),
            np.array([hue_max, maximum_saturation, 255]),
        )
    color_ratio = cv2.countNonZero(color_mask) / color_mask.size
    component_count, _, stats, _ = cv2.connectedComponentsWithStats(
        color_mask,
        connectivity=8,
    )
    if component_count <= 1:
        empty_metrics["color_ratio"] = color_ratio
        return False, empty_metrics

    component_index = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, width, height, area = stats[component_index]
    if width == 0 or height == 0:
        empty_metrics["color_ratio"] = color_ratio
        return False, empty_metrics

    fill_ratio = area / (width * height)
    detail_ratio = 1.0 - fill_ratio
    aspect_ratio = width / height
    width_ratio = width / frame.shape[1]
    height_ratio = height / frame.shape[0]
    center_offset = max(
        abs((x + width / 2) - frame.shape[1] / 2) / frame.shape[1],
        abs((y + height / 2) - frame.shape[0] / 2) / frame.shape[0],
    )
    metrics = {
        "color_ratio": color_ratio,
        "aspect": aspect_ratio,
        "fill": fill_ratio,
        "detail": detail_ratio,
        "center_offset": center_offset,
        "width_ratio": width_ratio,
        "height_ratio": height_ratio,
    }
    detected = (
        color_ratio >= minimum_color_ratio
        and width_ratio >= RAID_MIN_BADGE_WIDTH_RATIO
        and height_ratio >= RAID_MIN_BADGE_HEIGHT_RATIO
        and RAID_BADGE_ASPECT_RANGE[0] <= aspect_ratio <= RAID_BADGE_ASPECT_RANGE[1]
        and fill_ratio >= minimum_fill_ratio
        and detail_ratio >= RAID_MIN_BADGE_DETAIL_RATIO
        and center_offset <= RAID_MAX_BADGE_CENTER_OFFSET
    )
    return detected, metrics


def _detect_raid_badge(frame, outcome):
    if outcome == "kia":
        detected, metrics = _raid_badge_detected(
            frame,
            ((0, 10), (170, 180)),
            RAID_RED_MIN_SATURATION,
            RAID_RED_MIN_VALUE,
            RAID_MIN_RED_RATIO,
        )
    elif outcome == "survived":
        detected, metrics = _raid_badge_detected(
            frame,
            (SURVIVED_GREEN_HUE_RANGE,),
            SURVIVED_GREEN_MIN_SATURATION,
            SURVIVED_GREEN_MIN_VALUE,
            SURVIVED_MIN_GREEN_RATIO,
        )
    elif outcome == "run_through":
        detected, metrics = _raid_badge_detected(
            frame,
            ((0, 180),),
            0,
            RUN_THROUGH_WHITE_MIN_VALUE,
            RUN_THROUGH_MIN_WHITE_RATIO,
            maximum_saturation=RUN_THROUGH_WHITE_MAX_SATURATION,
            minimum_fill_ratio=RUN_THROUGH_MIN_BADGE_FILL_RATIO,
        )
    else:
        raise ValueError(f"Unknown raid outcome: {outcome}")

    metrics[f"{outcome}_ratio"] = metrics.pop("color_ratio")
    return detected, metrics


# ---------------------------------------------------------------------------
# Detector: all stateful, debounced detection
# ---------------------------------------------------------------------------

def _new_confirm_state():
    return {
        "confirmed": None,
        "pending": None,
        "pending_samples": 0,
        "last_sample_time": 0.0,
    }


class Detector:
    """Debounced detection of limb colours, inventory and raid outcome.

    Not thread-safe: call it from one thread (the GUI uses a single
    detection worker). set_calibrations() may be called from any thread.
    """

    def __init__(self, capture=None):
        self.capture = capture if capture is not None else ScreenCapture()
        # {"3440x1440": {"health": GroupCalibration, ...}, ...}
        self._calibrations = {}
        # (size, mask): the outline mask resized for the current region.
        self._health_mask_cache = None
        self.reset()

    # -- configuration ------------------------------------------------------

    def set_monitor(self, monitor):
        """Capture from another monitor (None for the primary one)."""
        self.capture.release()
        self.capture = ScreenCapture(monitor)
        self.reset()

    def set_calibrations(self, calibrations):
        """Set calibrations as {resolution_key: {group: GroupCalibration}}."""
        self._calibrations = {
            key: dict(groups) for key, groups in calibrations.items()
        }

    def calibration_for(self, group, width, height):
        groups = self._calibrations.get(resolution_key(width, height), {})
        return groups.get(group, IDENTITY_CALIBRATION)

    def screen_size(self):
        return self.capture.resolution()

    # -- regions (shared by detection and the on-screen overlay) ------------

    def _group_inset(self, group, width, height):
        inset = detection_inset(width, height)
        scale = self.calibration_for(group, width, height).scale
        if scale == 1.0:
            return inset
        return max(1, round(inset * scale))

    def health_region(self, width, height):
        """The health figure capture region on this screen."""
        (region,) = calibrate_regions(
            [scale_region(HEALTH_FIGURE_REGION, width, height, HEALTH_ANCHOR)],
            self.calibration_for("health", width, height),
        )
        return region

    def health_mask(self, width, height):
        """(region, mask): the outline mask resized to the capture region."""
        region = self.health_region(width, height)
        size = (region[2] - region[0], region[3] - region[1])
        if self._health_mask_cache is None or self._health_mask_cache[0] != size:
            mask = health_outline_mask()
            if mask.shape[1::-1] != size:
                mask = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
            self._health_mask_cache = (size, mask)
        return region, self._health_mask_cache[1]

    def limb_outlines(self, width, height):
        """{limb: [[(x, y), ...], ...]}: screen polygons of each limb's
        outline, for drawing on the overlay."""
        region, mask = self.health_mask(width, height)
        outlines = {}
        for index, limb in enumerate(LIMB_KEYS, start=1):
            contours, _ = cv2.findContours(
                (mask == index).astype(np.uint8),
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE,
            )
            outlines[limb] = [
                [(int(x) + region[0], int(y) + region[1]) for x, y in contour[:, 0]]
                for contour in contours
                if len(contour) >= 3
            ]
        return outlines

    def inventory_tab_regions(self, width, height):
        """{tab: scaled_region} before the detection inset."""
        names = list(INVENTORY_TAB_REGIONS)
        scaled = calibrate_regions(
            [
                scale_region(
                    INVENTORY_TAB_REGIONS[name], width, height, INVENTORY_ANCHOR
                )
                for name in names
            ],
            self.calibration_for("inventory", width, height),
        )
        return dict(zip(names, scaled))

    def inventory_inset(self, width, height):
        return self._group_inset("inventory", width, height)

    def raid_outcome_region(self, width, height):
        """The raid badge capture region, with the inset applied."""
        (region,) = calibrate_regions(
            [scale_region(RAID_OUTCOME_REGION, width, height, RAID_OUTCOME_ANCHOR)],
            self.calibration_for("raid", width, height),
        )
        return inset_region(region, self._group_inset("raid", width, height))

    def groups_off_screen(self, width, height):
        """CALIBRATION_GROUPS keys whose regions don't lie wholly on the
        screen (detection can't read them; usually a calibration moved
        them too far)."""
        regions = {
            "health": [self.health_region(width, height)],
            "inventory": list(self.inventory_tab_regions(width, height).values()),
            "raid": [self.raid_outcome_region(width, height)],
        }
        return [
            group
            for group, group_regions in regions.items()
            if not all(region_on_screen(r, width, height) for r in group_regions)
        ]

    # -- reset ----------------------------------------------------------------

    def reset(self):
        self.reset_limb_detection()
        self.reset_inventory_detection()
        self.reset_raid_outcome_detection()

    def reset_limb_detection(self):
        self._limb_states = {}
        self._last_limb_sample_time = 0.0
        # None until the first sample; then whether the figure was on screen.
        self.health_figure_visible = None
        # When the figure last came on screen or went off it (monotonic
        # seconds; None while it is in the other state).
        self._figure_visible_since = None
        self._figure_hidden_since = None

    def reset_inventory_detection(self):
        self._inventory_state = _new_confirm_state()

    def reset_raid_outcome_detection(self):
        self._raid_outcome_state = _new_confirm_state()

    # -- inventory --------------------------------------------------------------

    def get_inventory_status(self):
        """Return Checking, In inventory, or Not in inventory."""
        state = self._inventory_state
        now = time.monotonic()
        if now - state["last_sample_time"] >= INVENTORY_SAMPLE_INTERVAL:
            state["last_sample_time"] = now
            screen_width, screen_height = self.capture.resolution()
            scaled_tabs = self.inventory_tab_regions(screen_width, screen_height)
            inset = self.inventory_inset(screen_width, screen_height)
            capture_region = _region_bounds(list(scaled_tabs.values()))
            frame = self.capture.grab(capture_region)
            if frame is not None:
                tab_scores = {
                    name: _bright_neutral_ratio(
                        frame,
                        capture_region,
                        region,
                        inset=inset,
                    )
                    for name, region in scaled_tabs.items()
                }
                ranked_tabs = sorted(
                    tab_scores.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
                selected_tab_ratio = ranked_tabs[0][1]
                tab_contrast = selected_tab_ratio - ranked_tabs[1][1]
                tab_bar_dark_ratio = _dark_pixel_ratio(
                    frame,
                    capture_region,
                    capture_region,
                    inset=inset,
                )
                detected_inventory = (
                    selected_tab_ratio >= INVENTORY_MIN_TAB_WHITE_RATIO
                    and tab_contrast >= INVENTORY_MIN_TAB_CONTRAST
                    and tab_bar_dark_ratio >= INVENTORY_MIN_TAB_BAR_DARK_RATIO
                )
                # The inventory covers the health figure, so a figure on
                # screen means the tab bar match was the game world (such as
                # bright sky above dark objects).
                if detected_inventory and self.health_figure_on_screen():
                    detected_inventory = False

                if detected_inventory == state["pending"]:
                    state["pending_samples"] += 1
                else:
                    state["pending"] = detected_inventory
                    state["pending_samples"] = 1

                if state["pending_samples"] >= INVENTORY_CONFIRM_SAMPLES:
                    state["confirmed"] = detected_inventory

        if state["confirmed"] is None:
            return "Checking"
        return "In inventory" if state["confirmed"] else "Not in inventory"

    # -- raid outcome ---------------------------------------------------------

    def get_raid_outcome(self):
        """Return a raid outcome after three matching samples, or None while checking."""
        state = self._raid_outcome_state
        now = time.monotonic()
        if now - state["last_sample_time"] < RAID_OUTCOME_SAMPLE_INTERVAL:
            return state["confirmed"]
        state["last_sample_time"] = now

        screen_width, screen_height = self.capture.resolution()
        frame = self.capture.grab(
            self.raid_outcome_region(screen_width, screen_height)
        )
        if frame is None:
            return state["confirmed"]

        detected_outcomes = [
            outcome
            for outcome in ("kia", "survived", "run_through")
            if _detect_raid_badge(frame, outcome)[0]
        ]
        if len(detected_outcomes) > 1:
            candidate = "ambiguous"
        elif detected_outcomes:
            candidate = detected_outcomes[0]
        else:
            candidate = "none"

        if candidate == state["pending"]:
            state["pending_samples"] += 1
        else:
            state["pending"] = candidate
            state["pending_samples"] = 1

        if state["pending_samples"] >= RAID_OUTCOME_CONFIRM_SAMPLES:
            state["confirmed"] = candidate
        return state["confirmed"]

    # -- limbs ----------------------------------------------------------------

    def capture_health_figure(self):
        """(frame, mask) for the health figure, or (None, mask) if no capture."""
        screen_width, screen_height = self.capture.resolution()
        region, mask = self.health_mask(screen_width, screen_height)
        return self.capture.grab(region), mask

    def health_figure_on_screen(self):
        """Fresh check of whether the health figure is showing right now."""
        frame, mask = self.capture_health_figure()
        if frame is None:
            return False
        visible, _ = classify_health_figure(frame, mask)
        return visible

    def update_limb_colour(self, limb, detected_colour, hue=None):
        """Debounce one sample for a limb.

        detected_colour: green, yellow, red, black, or None when the limb was
        on screen but could not be read. A new colour needs
        COLOUR_CHANGE_SAMPLES matching samples, and the last colour is held
        for UNKNOWN_HOLD_SAMPLES unreadable samples.
        hue: the sample's outline hue (None for black). The limb's hue follows
        the samples that agree with the colour it shows, moving only once a
        reading is HUE_STEP away, so the level never runs ahead of the colour.
        """
        state = self._limb_states.setdefault(
            limb,
            {
                "last": None, "unknown_samples": 0, "pending": None,
                "pending_samples": 0, "hue": None,
            },
        )
        if detected_colour is None:
            state["unknown_samples"] += 1
            return

        state["unknown_samples"] = 0
        if detected_colour == state["last"]:
            state["pending"] = None
            state["pending_samples"] = 0
            if hue is None or state["hue"] is None or abs(hue - state["hue"]) >= HUE_STEP:
                state["hue"] = hue
            return

        if detected_colour == state["pending"]:
            state["pending_samples"] += 1
        else:
            state["pending"] = detected_colour
            state["pending_samples"] = 1

        if state["pending_samples"] >= COLOUR_CHANGE_SAMPLES:
            state["last"] = detected_colour
            state["pending"] = None
            state["pending_samples"] = 0
            state["hue"] = hue

    def sample_limbs(self):
        """Take one sample of every limb from a single screen capture.

        While the health figure is not on screen (inventory, menus, loading
        and death screens) nothing is updated, so the last colours are held.
        """
        frame, mask = self.capture_health_figure()
        if frame is None:
            return
        showing = {limb: state["last"] for limb, state in self._limb_states.items()}
        hues = {}
        visible, colours = classify_health_figure(frame, mask, showing, hues)
        self.health_figure_visible = visible
        now = time.monotonic()
        if visible:
            self._figure_hidden_since = None
            if self._figure_visible_since is None:
                self._figure_visible_since = now
        else:
            self._figure_visible_since = None
            if self._figure_hidden_since is None:
                self._figure_hidden_since = now
            return
        for limb in LIMB_KEYS:
            self.update_limb_colour(limb, colours.get(limb), hues.get(limb))

    def get_limb_hues(self):
        """{limb: hue} for limbs showing a colour, None otherwise.

        Matches get_all_limb_colors(): a limb whose colour is unknown, or
        black, has no hue.
        """
        hues = {}
        for limb in LIMB_KEYS:
            state = self._limb_states.get(limb)
            if state is None or state["unknown_samples"] > UNKNOWN_HOLD_SAMPLES:
                hues[limb] = None
            else:
                hues[limb] = state.get("hue")
        return hues

    def get_all_limb_colors(self):
        now = time.monotonic()
        if now - self._last_limb_sample_time >= LIMB_SAMPLE_INTERVAL:
            self._last_limb_sample_time = now
            self.sample_limbs()

        colors = {}
        for limb in LIMB_KEYS:
            state = self._limb_states.get(limb)
            if state is None or state["unknown_samples"] > UNKNOWN_HOLD_SAMPLES:
                colors[limb] = None
            else:
                colors[limb] = DETECTED_COLOUR_RGB.get(state["last"])
        return colors

    def figure_state(self):
        """{"steady": bool, "hidden_for": seconds} for the health figure.

        steady: the figure has been on screen for RAID_START_STEADY_SECONDS
        and every limb has a confirmed colour (whatever it is).
        hidden_for: how long the figure has been off screen (0 while shown).
        Based on the samples taken by get_all_limb_colors().
        """
        now = time.monotonic()
        since = self._figure_visible_since
        steady = (
            since is not None
            and now - since >= RAID_START_STEADY_SECONDS
            and all(
                self._limb_states.get(limb, {}).get("last") is not None
                for limb in LIMB_KEYS
            )
        )
        hidden_since = self._figure_hidden_since
        return {
            "steady": steady,
            "hidden_for": 0.0 if hidden_since is None else now - hidden_since,
        }

    def get_limb_detection_statuses(self):
        hidden = self.health_figure_visible is False
        statuses = {}
        for limb in LIMB_KEYS:
            state = self._limb_states.get(limb)
            if state is None:
                statuses[limb] = ("Hidden" if hidden else "Checking", "Unknown")
                continue

            pending_colour = state["pending"]
            if pending_colour is not None and pending_colour != state["last"]:
                statuses[limb] = (
                    f"Checking {pending_colour.title()}",
                    "Checking",
                )
            elif (
                state["last"] is not None
                and state["unknown_samples"] <= UNKNOWN_HOLD_SAMPLES
            ):
                text = state["last"].title()
                if hidden:
                    text += " (hidden)"
                statuses[limb] = (text, state["last"].title())
            else:
                statuses[limb] = ("Unknown", "Unknown")

        return statuses
