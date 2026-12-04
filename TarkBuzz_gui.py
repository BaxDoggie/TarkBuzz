import asyncio
import contextlib
import ctypes
import logging
import logging.handlers
import os
import queue
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk

from buttplug import DeviceOutputCommand, OutputType

import TarkBuzz as tarkbuzz
import TarkBuzz_settings as settings_store

log = logging.getLogger("tarkbuzz")

TEST_VIBRATION_SECONDS = 3
RECONNECT_INTERVAL_SECONDS = 5.0
SCAN_SECONDS = 10.0
SETTINGS_SAVE_DELAY_MS = 500
APP_ICON_FILE = os.path.join("assets", "TarkBuzz.ico")
# Damage vibration stops once the health figure has been hidden this long
# outside the inventory (menus, loading, the game closed or minimised).
HIDDEN_HOLD_SECONDS = 20.0
# Longest the window waits for the detection thread before giving up.
DETECT_NOW_TIMEOUT_SECONDS = 2.0

# Panic stop: a key combination that works while the game is in front.
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_END = 0x23
PANIC_HOTKEY = (MOD_CONTROL | MOD_ALT, VK_END)
PANIC_HOTKEY_LABEL = "Ctrl+Alt+End"
# SetWindowDisplayAffinity: shown on screen but left out of screen captures
# (Windows 10 2004 and later).
WDA_EXCLUDEFROMCAPTURE = 0x11

RAID_OUTCOME_LABELS = {
    "kia": "killed in action",
    "survived": "survived",
    "run_through": "run through",
}

DEFAULT_LEVELS = dict(tarkbuzz.DEFAULT_COLOUR_LEVELS)
COLOR_KEYS = list(DEFAULT_LEVELS)
COLOR_LABELS = ["Green Limb", "Yellow Limb", "Red Limb", "Black Limb"]

COLOR_MEANINGS = ["Healthy", "Damaged", "Badly damaged", "Destroyed"]

DARK_THEME = {
    "window": "#101217",
    "panel": "#181b22",
    "raised": "#222730",
    "input": "#0d0f13",
    "text": "#e8eaef",
    "muted": "#8d95a5",
    "subtle": "#5c6474",
    "accent": "#4f8cff",
    "accent_active": "#6b9fff",
    "accent_pressed": "#3b73d9",
    "button": "#262b35",
    "button_active": "#313744",
    "border": "#2b303b",
    "selection": "#2c4a7a",
    "error": "#ff6b6b",
    "success": "#4fd18b",
    "warning": "#f2c14e",
}

FONT_FAMILY = "Segoe UI"
FONTS = {
    "base": (FONT_FAMILY, 10),
    "small": (FONT_FAMILY, 9),
    "small_bold": (FONT_FAMILY, 9, "bold"),
    "bold": (FONT_FAMILY, 10, "bold"),
    "card_title": (FONT_FAMILY, 11, "bold"),
    "title": (FONT_FAMILY, 17, "bold"),
    "caps": (FONT_FAMILY, 8, "bold"),
}

# Colour of each vibration level's slider, matching the limb colours.
LEVEL_COLOURS = {
    "green_limb": DARK_THEME["success"],
    "yellow_limb": DARK_THEME["warning"],
    "red_limb": DARK_THEME["error"],
    "black_limb": "#a3abb9",
    "max_level": DARK_THEME["accent"],
    "raid_level": DARK_THEME["accent"],
}

# Foreground and background of the limb "Detected" badges.
LIMB_STATUS_COLOURS = {
    "Unknown": (DARK_THEME["muted"], DARK_THEME["raised"]),
    "Green": (DARK_THEME["success"], "#163026"),
    "Yellow": (DARK_THEME["warning"], "#332b15"),
    "Red": (DARK_THEME["error"], "#3a1d22"),
    "Black": ("#f2f3f6", "#000000"),
    "Checking": (DARK_THEME["warning"], "#26231a"),
}

# Colour of the dot in the header's connection and detection pills.
PILL_COLOURS = {
    "off": DARK_THEME["subtle"],
    "ok": DARK_THEME["success"],
    "busy": DARK_THEME["warning"],
    "bad": DARK_THEME["error"],
}

LIMB_OVERLAY_COLOURS = {
    "head": "#43d9ff",
    "thorax": "#55e6a5",
    "stomach": "#f0d44a",
    "right_arm": "#ff9d45",
    "left_arm": "#d68aff",
    "right_leg": "#ff667a",
    "left_leg": "#68a0ff",
}


def _device_name(device):
    try:
        return device.name
    except Exception:
        return str(device)


def _can_vibrate(device):
    """True when a Buttplug device has a vibrator. Sending VIBRATE to one
    without (a stroker, say) raises an error."""
    try:
        return bool(device.has_output(OutputType.VIBRATE))
    except Exception as e:
        log.warning("Could not read the outputs of %s: %s", _device_name(device), e)
        return False


# ----------------------------------------------------------------------
# Drawing helpers for the theme's checkbox and slider images
# ----------------------------------------------------------------------


def _hex_to_rgb(colour):
    colour = colour.lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def _lighten(colour, amount):
    return "#%02x%02x%02x" % tuple(
        round(c + (255 - c) * amount) for c in _hex_to_rgb(colour)
    )


def _rounded_rect(cx, cy, half_w, half_h, radius):
    """Signed distance to a rounded rectangle (negative inside)."""

    def sdf(x, y):
        qx = abs(x - cx) - half_w + radius
        qy = abs(y - cy) - half_h + radius
        outside = (max(qx, 0.0) ** 2 + max(qy, 0.0) ** 2) ** 0.5
        return outside + min(max(qx, qy), 0.0) - radius

    return sdf


def _circle(cx, cy, radius):
    return lambda x, y: ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 - radius


def _polyline(points, thickness):
    """Signed distance to a thick line through points."""
    segments = list(zip(points, points[1:]))

    def sdf(x, y):
        best = float("inf")
        for (ax, ay), (bx, by) in segments:
            dx, dy = bx - ax, by - ay
            t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)
            t = min(max(t, 0.0), 1.0)
            best = min(best, ((x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2) ** 0.5)
        return best - thickness / 2

    return sdf


def render_image(master, width, height, background, layers):
    """Draw anti-aliased shapes onto a solid background as a PhotoImage.

    layers is a list of (sdf, colour), painted in order. Tk has no alpha
    blending for these images, so each pixel is blended with the colour
    under it here.
    """
    image = tk.PhotoImage(master=master, width=width, height=height)
    colours = [(sdf, _hex_to_rgb(colour)) for sdf, colour in layers]
    base = _hex_to_rgb(background)
    rows = []
    for py in range(height):
        row = []
        for px in range(width):
            r, g, b = base
            for sdf, (lr, lg, lb) in colours:
                coverage = min(max(0.5 - sdf(px + 0.5, py + 0.5), 0.0), 1.0)
                if coverage:
                    r += (lr - r) * coverage
                    g += (lg - g) * coverage
                    b += (lb - b) * coverage
            row.append("#%02x%02x%02x" % (round(r), round(g), round(b)))
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))
    return image


class GlobalHotkey:
    """A system-wide key combination, registered on its own thread.

    RegisterHotKey delivers WM_HOTKEY to the thread that registered it, so
    that thread runs a message loop and calls callback() (from that
    thread) each time the keys are pressed.
    """

    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012

    def __init__(self, modifiers, key, callback):
        self.modifiers = modifiers
        self.key = key
        self.callback = callback
        self.registered = False
        self._ready = threading.Event()
        self._thread_id = None
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)

    def start(self, timeout=2.0):
        """Register the hotkey. Returns False if another program has it."""
        self._thread.start()
        self._ready.wait(timeout)
        return self.registered

    def _run(self):
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT,
        ]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
        ]
        self._thread_id = kernel32.GetCurrentThreadId()
        self.registered = bool(user32.RegisterHotKey(
            None, 1, self.modifiers | MOD_NOREPEAT, self.key
        ))
        self._ready.set()
        if not self.registered:
            return
        try:
            message = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == self.WM_HOTKEY:
                    try:
                        self.callback()
                    except Exception as e:
                        log.warning("Hotkey action failed: %s", e)
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self._thread_id is not None and self.registered:
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            ]
            user32.PostThreadMessageW(self._thread_id, self.WM_QUIT, 0, 0)


class Tooltip:
    """A small hint shown under a widget while the pointer rests on it."""

    DELAY_MS = 500

    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self._after_id = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.DELAY_MS, self._show)

    def _cancel(self):
        if self._after_id is not None:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self):
        self._after_id = None
        if self._tip is not None or not self.widget.winfo_viewable():
            return
        tip = tk.Toplevel(self.widget)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        tk.Label(
            tip,
            text=self.text,
            justify=tk.LEFT,
            wraplength=300,
            background=DARK_THEME["raised"],
            foreground=DARK_THEME["text"],
            highlightthickness=1,
            highlightbackground=DARK_THEME["border"],
            font=FONTS["small"],
            padx=9,
            pady=6,
        ).pack()
        x = self.widget.winfo_rootx() + 6
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        tip.geometry(f"+{x}+{y}")
        self._tip = tip

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


class TarkBuzzGUI:
    def __init__(self, root, detector=None, settings_path=None):
        self.root = root
        root.title("TarkBuzz")
        self.configure_dark_theme()

        self.settings_path = settings_path or settings_store.settings_path()
        first_run = not os.path.exists(self.settings_path)
        self.settings = settings_store.load(self.settings_path)
        self._save_after_id = None

        self.detector = detector if detector is not None else tarkbuzz.Detector()
        self.detector.set_calibrations(
            settings_store.calibrations_for_detector(self.settings)
        )
        self.monitors = tarkbuzz.list_monitors()
        startup_notice = self._apply_saved_monitor()

        # Buttplug client and devices (touched on the asyncio thread).
        self.client = None
        self.server_url = None
        self.devices = []
        self._sent_levels = {}
        self.reconnect_task = None
        self.scanning = False

        # Detection / raid state (touched on the asyncio thread).
        self.monitoring = False
        # Start and stop run one at a time, in the order they were asked for.
        self._detection_lock = asyncio.Lock()
        self.monitor_generation = 0
        self.monitor_task = None
        self.raid_started = False
        self.raid_end_outcome = None
        self.raid_vibration_until = None
        self._last_inventory_status = None
        self.testing_vibration = False
        # Outline hue of each limb from the latest sample (see sample_limbs).
        self.limb_hues = {}

        # Set on the Tk thread before the work is handed to the asyncio thread.
        self.connecting = False
        self.disconnecting = False
        # Whether detection is on or has been asked to start, as the Tk
        # thread sees it; self.monitoring only changes once the asyncio
        # thread gets to it, so the button must not decide from that.
        self.detection_on = False

        self.detection_overlay = None
        self.overlay_canvas = None
        self.calibration_window = None
        self.calibration_size = None

        # Tkinter is not thread-safe: the asyncio thread queues UI work here
        # and the Tk main thread runs it (see call_in_ui / _drain_ui_queue).
        self.ui_queue = queue.Queue()
        # Screen detection blocks (dxcam grabs and image processing), so it
        # runs on one worker thread, which also serialises access to the
        # Detector's state.
        self.detection_executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="detection",
        )
        # Plain-Python copies of the checkboxes for the asyncio thread to read.
        self.limb_enabled_state = {}
        self.raid_vibration_state = {}
        self.dynamic_buzz_state = False
        self.pause_in_inventory_state = True
        self.pause_when_not_in_front_state = True
        self.max_level_state = self.settings["max_level"]
        self.raid_level_state = self.settings["raid_level"]
        self.raid_seconds_state = self.settings["raid_seconds"]
        # Devices whose last command failed, so each failure is logged once.
        self._failed_devices = set()
        self._output_text = None
        self.panic_hotkey = None

        # Persistent event loop for async operations
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self.run_event_loop, daemon=True)
        self.loop_thread.start()

        self.root.grid_columnconfigure(0, weight=1)
        self._build_header()
        self._build_connection_panel()
        middle = ttk.Frame(self.root)
        middle.grid(row=2, column=0, sticky="nsew", padx=16, pady=(12, 0))
        middle.grid_columnconfigure(0, weight=1, uniform="middle")
        middle.grid_columnconfigure(1, weight=1, uniform="middle")
        self.root.grid_rowconfigure(2, weight=1)
        self._build_limb_panel(middle)
        right = ttk.Frame(middle)
        right.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self._build_level_sliders(right)
        self._build_raid_panel(right)
        self._build_live_panel()
        self._build_actions()
        self._build_status_bar()
        self.root.update_idletasks()
        self.root.minsize(self.root.winfo_reqwidth(), self.root.winfo_reqheight())

        if first_run:
            # Keep levels carried over from older versions.
            self._save_settings_now()
        if startup_notice:
            self._apply_status(startup_notice, error=True)

        self.root.after(50, self._drain_ui_queue)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _card(self, parent, title, caption=None):
        """A bordered panel with a title. Returns (card, body frame)."""
        card = ttk.Frame(parent, style="Card.TFrame", padding=(16, 12, 16, 14))
        card.grid_columnconfigure(0, weight=1)
        ttk.Label(card, text=title, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        if caption:
            ttk.Label(card, text=caption, style="CardCaption.TLabel").grid(
                row=1, column=0, sticky="w", pady=(1, 0)
            )
        body = ttk.Frame(card, style="CardBody.TFrame")
        body.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        card.grid_rowconfigure(2, weight=1)
        return card, body

    def _pill(self, parent, variable):
        """A rounded status chip: a coloured dot and a label. Returns the dot."""
        pill = ttk.Frame(parent, style="Pill.TFrame", padding=(10, 3, 12, 3))
        dot = ttk.Label(pill, text="●", style="PillDot.off.TLabel")
        dot.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(pill, textvariable=variable, style="Pill.TLabel").pack(side=tk.LEFT)
        pill.pack(side=tk.LEFT, padx=(8, 0))
        return dot

    def _build_header(self):
        header = ttk.Frame(self.root, padding=(16, 14, 16, 0))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ttk.Label(header, text="TarkBuzz", style="Title.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            header,
            text="Feel your damage in Escape from Tarkov",
            style="Subtitle.TLabel",
        ).grid(row=1, column=0, sticky="w")

        pills = ttk.Frame(header)
        pills.grid(row=0, column=1, rowspan=2, sticky="e")
        self.connection_var = tk.StringVar(value="Not connected")
        self.connection_dot = self._pill(pills, self.connection_var)
        self.connection_var.trace_add("write", lambda *_: self._update_connection_pill())
        self.detection_state_var = tk.StringVar(value="Detection off")
        self.detection_dot = self._pill(pills, self.detection_state_var)

    def _build_connection_panel(self):
        card, body = self._card(
            self.root,
            "Connection",
            "Start Intiface Central's server first, then connect.",
        )
        card.grid(row=1, column=0, sticky="ew", padx=16, pady=(14, 0))
        body.grid_columnconfigure(1, weight=1)

        ttk.Label(body, text="Server URL", style="Field.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 14)
        )
        self.url_var = tk.StringVar(value=self.settings["server_url"])
        self.url_var.trace_add("write", lambda *_: self._on_url_change())
        url_entry = ttk.Entry(body, textvariable=self.url_var, width=30)
        url_entry.grid(row=0, column=1, sticky="ew")
        url_entry.bind("<Return>", lambda _e: self.connect_client())
        Tooltip(url_entry, "Where Intiface Central is listening. Press Enter to connect.")

        buttons = ttk.Frame(body, style="CardBody.TFrame")
        buttons.grid(row=0, column=2, sticky="e", padx=(10, 0))
        connect_button = ttk.Button(
            buttons, text="Connect", style="Accent.TButton", command=self.connect_client
        )
        connect_button.pack(side=tk.LEFT)
        Tooltip(connect_button, "Connect to Intiface and start detection.")
        disconnect_button = ttk.Button(buttons, text="Disconnect", command=self.disconnect)
        disconnect_button.pack(side=tk.LEFT, padx=(6, 0))
        Tooltip(disconnect_button, "Stop all vibration and detection, then disconnect.")
        self.scan_button = ttk.Button(
            buttons, text="Scan for Devices", command=self.scan_devices
        )
        self.scan_button.pack(side=tk.LEFT, padx=(6, 0))
        Tooltip(
            self.scan_button,
            f"Ask Intiface to look for devices for {SCAN_SECONDS:g} seconds.",
        )

        ttk.Label(body, text="Game monitor", style="Field.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 14), pady=(10, 0)
        )
        self.monitor_var = tk.StringVar()
        self.monitor_box = ttk.Combobox(
            body,
            textvariable=self.monitor_var,
            state="readonly",
            width=45,
            values=self._monitor_labels(),
        )
        self.monitor_box.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(10, 0))
        self.monitor_box.current(self._selected_monitor_index())
        self.monitor_box.bind("<<ComboboxSelected>>", lambda _e: self._on_monitor_selected())
        Tooltip(self.monitor_box, "The screen Escape from Tarkov runs on.")

        ttk.Label(body, text="Devices", style="Field.TLabel").grid(
            row=2, column=0, sticky="nw", padx=(0, 14), pady=(14, 0)
        )
        self.devices_list = tk.Listbox(body, height=3, width=40, activestyle="none")
        self.devices_list.configure(
            background=DARK_THEME["input"],
            foreground=DARK_THEME["text"],
            selectbackground=DARK_THEME["selection"],
            selectforeground=DARK_THEME["text"],
            highlightthickness=1,
            highlightbackground=DARK_THEME["border"],
            highlightcolor=DARK_THEME["border"],
            borderwidth=6,  # drawn in the background colour: inner padding
            relief=tk.FLAT,
            font=FONTS["base"],
        )
        self.devices_list.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(10, 0))
        self.devices_empty_label = ttk.Label(
            self.devices_list,
            text="No devices yet. Connect, then Scan for Devices if none appear.",
            style="Empty.TLabel",
        )
        self._update_devices_placeholder()

    def _build_level_sliders(self, parent):
        card, sliders = self._card(
            parent,
            "Vibration levels",
            "How hard each colour buzzes (0-1); colours in between blend.",
        )
        card.grid(row=0, column=0, sticky="nsew")
        sliders.grid_columnconfigure(2, weight=1)

        self.level_vars = {}
        levels = self.settings["colour_levels"]
        tarkbuzz.set_colour_levels(levels)

        for i, (key, label, meaning) in enumerate(zip(COLOR_KEYS, COLOR_LABELS, COLOR_MEANINGS)):

            def apply_colour(value, color_key=key):
                tarkbuzz.set_colour_levels({color_key: value})
                self.settings["colour_levels"][color_key] = value

            self.level_vars[key] = self._level_slider(
                sliders, i, key, label.replace(" Limb", ""), meaning,
                levels[key], apply_colour,
            )

        row = len(COLOR_KEYS)
        ttk.Separator(sliders).grid(row=row, column=0, columnspan=4, sticky="ew", pady=8)

        def apply_max(value):
            self.max_level_state = value
            self.settings["max_level"] = value

        self.max_level_var = self._level_slider(
            sliders, row + 1, "max_level", "Max", "Caps every buzz",
            self.settings["max_level"], apply_max,
        )
        Tooltip(
            self.max_level_var.scale,
            "Nothing is ever sent stronger than this: damage, pulses, the raid "
            "outcome buzz and Test Vibration.",
        )

        reset_button = ttk.Button(
            sliders,
            text="Reset to defaults",
            style="Link.TButton",
            command=self.reset_to_default,
        )
        reset_button.grid(row=row + 2, column=0, columnspan=4, sticky="e", pady=(6, 0))
        Tooltip(
            reset_button,
            "Put the sliders back to "
            + ", ".join(f"{DEFAULT_LEVELS[key]:.2f}" for key in COLOR_KEYS)
            + ".",
        )

    def _level_slider(self, parent, row, key, label, caption, initial, apply):
        """A 0-1 slider row: swatch, name, caption, slider and value.

        apply(value) runs on every change with the value rounded to what the
        label shows, so 0.75 on screen is 0.75 sent; settings are then saved.
        Returns the slider's DoubleVar, with the Scale as its .scale.
        """
        if label:
            ttk.Label(parent, text="●", style=f"Swatch.{key}.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=3
            )
            name = ttk.Frame(parent, style="CardBody.TFrame")
            name.grid(row=row, column=1, sticky="w", pady=3)
            ttk.Label(name, text=label, style="Card.TLabel").pack(side=tk.LEFT)
            if caption:
                ttk.Label(name, text=caption, style="CardCaption.TLabel").pack(
                    side=tk.LEFT, padx=(6, 0)
                )
        variable = tk.DoubleVar(value=initial)
        scale = ttk.Scale(
            parent,
            from_=0.0,
            to=1.0,
            orient=tk.HORIZONTAL,
            variable=variable,
            style=f"{key}.Horizontal.TScale",
        )
        scale.grid(row=row, column=2, sticky="we", padx=12, pady=3)
        value_label = ttk.Label(
            parent, text=f"{initial:.2f}", width=4, anchor="e", style="Value.TLabel"
        )
        value_label.grid(row=row, column=3, sticky="e", pady=3)

        def on_change(*_):
            value = round(float(variable.get()), 2)
            value_label.config(text=f"{value:.2f}")
            apply(value)
            self._settings_changed()

        variable.trace_add("write", on_change)
        variable.scale = scale
        return variable

    def _build_limb_panel(self, parent):
        card, limb_frame = self._card(
            parent, "Limbs", "Untick a limb to ignore it for vibration."
        )
        card.grid(row=0, column=0, sticky="nsew")
        limb_frame.grid_columnconfigure(0, weight=1)

        self.limb_enabled = {}
        self.limb_status_vars = {}
        self.limb_status_labels = {}
        limb_keys = tarkbuzz.LIMB_KEYS
        ttk.Label(
            limb_frame, text="TRACK", style="LimbStatusHeader.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Label(
            limb_frame, text="DETECTED", style="LimbStatusHeader.TLabel",
        ).grid(row=0, column=1, sticky="e", pady=(0, 4))

        for i, key in enumerate(limb_keys, start=1):
            label = key.replace("_", " ").title()
            toggle_var = tk.BooleanVar(value=self.settings["limbs_enabled"][key])
            ttk.Checkbutton(limb_frame, text=label, variable=toggle_var).grid(
                row=i, column=0, sticky="w", pady=4
            )
            self.limb_enabled[key] = toggle_var
            self._bind_bool(
                toggle_var,
                lambda on, limb=key: self.limb_enabled_state.__setitem__(limb, on),
                ("limbs_enabled", key),
            )
            status_var = tk.StringVar(value="Not running")
            status_label = ttk.Label(
                limb_frame,
                textvariable=status_var,
                style="LimbStatus.Unknown.TLabel",
                width=16,
                anchor="center",
            )
            status_label.grid(row=i, column=1, sticky="ew", padx=(12, 0), pady=4)
            self.limb_status_vars[key] = status_var
            self.limb_status_labels[key] = status_label

    def _build_raid_panel(self, parent):
        card, options = self._card(parent, "Options")
        card.grid(row=1, column=0, sticky="nsew", pady=(12, 0))

        self.dynamic_buzz_enabled = tk.BooleanVar(value=self.settings["dynamic_buzz"])
        self._bind_bool(
            self.dynamic_buzz_enabled,
            lambda on: setattr(self, "dynamic_buzz_state", on),
            ("dynamic_buzz",),
        )
        dynamic = ttk.Checkbutton(
            options, text="Dynamic Buzzing", variable=self.dynamic_buzz_enabled
        )
        dynamic.grid(row=0, column=0, columnspan=3, sticky="w", pady=2)
        Tooltip(
            dynamic,
            "Pulse instead of a steady buzz. Pulses run at your worst limb's "
            "level and get faster the more limbs are damaged.",
        )

        self.pause_in_inventory = tk.BooleanVar(value=self.settings["pause_in_inventory"])
        self._bind_bool(
            self.pause_in_inventory,
            lambda on: setattr(self, "pause_in_inventory_state", on),
            ("pause_in_inventory",),
        )
        pause = ttk.Checkbutton(
            options, text="Pause While In Inventory", variable=self.pause_in_inventory,
        )
        pause.grid(row=1, column=0, columnspan=3, sticky="w", pady=2)
        Tooltip(pause, "Stop vibrating while your inventory is open.")

        self.pause_when_not_in_front = tk.BooleanVar(
            value=self.settings["pause_when_game_not_in_front"]
        )
        self._bind_bool(
            self.pause_when_not_in_front,
            lambda on: setattr(self, "pause_when_not_in_front_state", on),
            ("pause_when_game_not_in_front",),
        )
        front = ttk.Checkbutton(
            options, text="Pause When Game Isn't In Front",
            variable=self.pause_when_not_in_front,
        )
        front.grid(row=2, column=0, columnspan=3, sticky="w", pady=2)
        Tooltip(
            front,
            "Stop vibrating while another window (including this one) is in "
            "front of Escape from Tarkov, such as after alt-tab.",
        )

        ttk.Separator(options).grid(row=3, column=0, columnspan=3, sticky="ew", pady=10)
        ttk.Label(options, text="Raid outcome buzz", style="Card.TLabel").grid(
            row=4, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            options,
            text="Buzz when a raid ends as:",
            style="CardCaption.TLabel",
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(0, 4))

        self.raid_vibration_enabled = {}
        outcome_options = (
            ("kia", "Death / KIA"),
            ("survived", "Survived"),
            ("run_through", "Run Through"),
        )
        for column, (outcome, label) in enumerate(outcome_options):
            enabled = tk.BooleanVar(value=self.settings["raid_vibration"][outcome])
            ttk.Checkbutton(options, text=label, variable=enabled).grid(
                row=6, column=column, sticky="w", padx=(0, 14), pady=2
            )
            self.raid_vibration_enabled[outcome] = enabled
            self._bind_bool(
                enabled,
                lambda on, o=outcome: self.raid_vibration_state.__setitem__(o, on),
                ("raid_vibration", outcome),
            )

        strength = ttk.Frame(options, style="CardBody.TFrame")
        strength.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        strength.grid_columnconfigure(2, weight=1)
        ttk.Label(strength, text="Level", style="Field.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )

        def apply_raid_level(value):
            self.raid_level_state = value
            self.settings["raid_level"] = value

        self.raid_level_var = self._level_slider(
            strength, 0, "raid_level", None, None,
            self.settings["raid_level"], apply_raid_level,
        )
        seconds = ttk.Frame(options, style="CardBody.TFrame")
        seconds.grid(row=8, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(seconds, text="For up to", style="Field.TLabel").pack(side=tk.LEFT)
        self.raid_seconds_var = tk.StringVar(value=str(self.settings["raid_seconds"]))
        low, high = settings_store.RAID_SECONDS_RANGE
        seconds_box = ttk.Spinbox(
            seconds, textvariable=self.raid_seconds_var, from_=low, to=high,
            increment=5, width=5,
        )
        seconds_box.pack(side=tk.LEFT, padx=8)
        ttk.Label(seconds, text="seconds", style="Field.TLabel").pack(side=tk.LEFT)
        self.raid_seconds_var.trace_add("write", lambda *_: self._on_raid_seconds_change())
        Tooltip(
            seconds_box,
            f"{low} to {high} seconds. The buzz stops early as soon as you are "
            "back in a raid.",
        )

    def _on_raid_seconds_change(self):
        try:
            value = float(self.raid_seconds_var.get())
        except ValueError:
            return  # half-typed; wait for a number
        cleaned = settings_store.clean({"raid_seconds": value})["raid_seconds"]
        self.raid_seconds_state = cleaned
        self.settings["raid_seconds"] = cleaned
        self._settings_changed()

    def _build_live_panel(self):
        live = ttk.Frame(self.root, style="Card.TFrame", padding=(16, 10))
        live.grid(row=3, column=0, sticky="ew", padx=16, pady=(12, 0))
        live.grid_columnconfigure(1, weight=1)

        # The full "Raid status: ..." text stays in raid_status_var; the
        # panel shows it without the prefix under its own heading.
        self.raid_status_var = tk.StringVar(value="Raid status: detection not running")
        self.inventory_status_var = tk.StringVar(value="Inventory: -")
        self.output_status_var = tk.StringVar(value="Output: -")
        for row, (heading, variable, prefix) in enumerate((
            ("RAID", self.raid_status_var, "Raid status:"),
            ("INVENTORY", self.inventory_status_var, "Inventory:"),
            ("OUTPUT", self.output_status_var, "Output:"),
        )):
            ttk.Label(live, text=heading, style="LiveHeading.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 14), pady=2
            )
            shown = tk.StringVar()
            ttk.Label(live, textvariable=shown, style="Card.TLabel").grid(
                row=row, column=1, sticky="w", pady=2
            )

            def mirror(*_, source=variable, target=shown, prefix=prefix):
                text = source.get()
                if text.startswith(prefix):
                    text = text[len(prefix):].strip()
                target.set(text[:1].upper() + text[1:] if text != "-" else "—")

            variable.trace_add("write", mirror)
            mirror()

    def _build_actions(self):
        actions = ttk.Frame(self.root, padding=(16, 12, 16, 14))
        actions.grid(row=4, column=0, sticky="ew")
        actions.grid_columnconfigure(2, weight=1)
        self.detection_button = ttk.Button(
            actions,
            text="Start Detection",
            style="Accent.TButton",
            width=16,
            command=self.toggle_detection,
        )
        self.detection_button.grid(row=0, column=0)
        Tooltip(
            self.detection_button,
            "Start or stop reading the screen. Works without a device. "
            "Stopping also stops all vibration but stays connected. "
            f"{PANIC_HOTKEY_LABEL} does the same from anywhere, even in game.",
        )
        self.test_button = ttk.Button(
            actions,
            text=f"Test Vibration ({TEST_VIBRATION_SECONDS:g} s)",
            command=self.test_vibration,
        )
        self.test_button.grid(row=0, column=1, padx=(8, 0))
        Tooltip(
            self.test_button,
            f"Vibrate at the Max level for {TEST_VIBRATION_SECONDS:g} seconds, to check "
            "your devices. Needs a device and detection running.",
        )
        self.detection_overlay_button = ttk.Button(
            actions, text="Show Detection Areas", command=self.toggle_detection_overlay,
        )
        self.detection_overlay_button.grid(row=0, column=3, padx=(8, 0))
        Tooltip(
            self.detection_overlay_button,
            "Draw exactly where TarkBuzz reads the screen, on top of the game.",
        )
        calibrate_button = ttk.Button(
            actions, text="Calibrate...", command=self.open_calibration
        )
        calibrate_button.grid(row=0, column=4, padx=(8, 0))
        Tooltip(calibrate_button, "Move or resize the detection areas if they don't line up.")
        ttk.Button(actions, text="Quit", style="Ghost.TButton", command=self.on_quit).grid(
            row=0, column=5, padx=(8, 0)
        )

    def _build_status_bar(self):
        bar = ttk.Frame(self.root, padding=(16, 6), style="StatusBar.TFrame")
        bar.grid(row=5, column=0, sticky="ew")
        self.status_var = tk.StringVar(
            value="Ready. Connect to Intiface or start detection. "
            f"Panic stop: {PANIC_HOTKEY_LABEL}."
        )
        self.status_label = ttk.Label(
            bar, textvariable=self.status_var, style="StatusBar.TLabel"
        )
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        # Long messages wrap instead of widening the window.
        bar.bind(
            "<Configure>",
            lambda e: self.status_label.configure(wraplength=max(e.width - 32, 200)),
        )

    def _update_connection_pill(self):
        text = self.connection_var.get()
        if text.startswith("Connected"):
            state = "ok"
        elif text.startswith(("Connecting", "Reconnecting")):
            state = "busy"
        elif text.startswith("Connection lost"):
            state = "bad"
        else:
            state = "off"
        self.connection_dot.configure(style=f"PillDot.{state}.TLabel")

    def _update_devices_placeholder(self):
        if self.devices_list.size():
            self.devices_empty_label.place_forget()
        else:
            self.devices_empty_label.place(relx=0.5, rely=0.5, anchor="center")

    # ------------------------------------------------------------------
    # Thread plumbing and status
    # ------------------------------------------------------------------

    def _bind_bool(self, var, apply, setting_path):
        """Mirror a BooleanVar into plain Python state and the settings."""

        def on_change(*_):
            value = bool(var.get())
            apply(value)
            target = self.settings
            for key in setting_path[:-1]:
                target = target[key]
            target[setting_path[-1]] = value
            self._settings_changed()

        apply(bool(var.get()))
        var.trace_add("write", on_change)

    def call_in_ui(self, fn, *args):
        """Run fn(*args) on the Tk main thread. Safe to call from any thread."""
        self.ui_queue.put((fn, args))

    def _drain_ui_queue(self):
        # Reschedule first so updates keep flowing even if one fails.
        self.root.after(50, self._drain_ui_queue)
        while True:
            try:
                fn, args = self.ui_queue.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception as e:
                log.warning("UI update error: %s", e)

    def set_status(self, text, error=False):
        """Show a message in the status bar. Safe to call from any thread."""
        if error:
            log.warning("%s", text)
        else:
            log.info("%s", text)
        self.call_in_ui(self._apply_status, text, error)

    def _apply_status(self, text, error=False):
        self.status_var.set(text)
        self.status_label.configure(
            style="StatusBarError.TLabel" if error else "StatusBar.TLabel"
        )

    def _set_connection(self, text):
        self.call_in_ui(self.connection_var.set, text)

    def set_raid_status(self, text):
        self.call_in_ui(self.raid_status_var.set, text)

    def run_event_loop(self):
        """Run the asyncio event loop in a background thread"""
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run_async(self, coro):
        """Schedule an async coroutine on the persistent event loop"""
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def detect(self, fn, *args):
        """Run a blocking detection call on the detection thread."""
        return await asyncio.get_running_loop().run_in_executor(
            self.detection_executor, fn, *args
        )

    def detect_now(self, fn, *args):
        """Run fn(*args) on the detection thread and wait for it (Tk thread).

        The Detector and its screen capture are only used from that thread,
        so the overlay and calibration window read them through here.
        Returns None, with a message in the status bar, when the thread is
        busy for longer than DETECT_NOW_TIMEOUT_SECONDS or fn fails, so a
        stuck screen capture never freezes or breaks the window.
        """
        try:
            return self.detection_executor.submit(fn, *args).result(
                timeout=DETECT_NOW_TIMEOUT_SECONDS
            )
        except TimeoutError:
            log.warning("Detection thread busy; skipped %s", getattr(fn, "__name__", fn))
            self._apply_status(
                "Screen capture is not responding. Try again in a moment.", error=True
            )
        except RuntimeError as e:  # the worker was shut down (quitting)
            log.warning("Detection thread unavailable: %s", e)
        except Exception as e:
            log.exception("Reading the detection areas failed")
            self._apply_status(f"Could not read the detection areas: {e}", error=True)
        return None

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _settings_changed(self):
        """Save settings shortly after the last change (Tk thread)."""
        if self._save_after_id is not None:
            self.root.after_cancel(self._save_after_id)
        self._save_after_id = self.root.after(
            SETTINGS_SAVE_DELAY_MS, self._save_settings_now
        )

    def _save_settings_now(self):
        if self._save_after_id is not None:
            self.root.after_cancel(self._save_after_id)
            self._save_after_id = None
        try:
            settings_store.save(self.settings, self.settings_path)
        except OSError as e:
            self._apply_status(f"Could not save settings: {e}", error=True)

    def _on_url_change(self):
        url = self.url_var.get().strip()
        if url:
            self.settings["server_url"] = url
            self._settings_changed()

    def reset_to_default(self):
        """Reset the level sliders to their defaults (the traces apply and save)."""
        for key in COLOR_KEYS:
            self.level_vars[key].set(DEFAULT_LEVELS[key])
        self._apply_status("Vibration levels reset to defaults.")

    # ------------------------------------------------------------------
    # Monitors
    # ------------------------------------------------------------------

    def _apply_saved_monitor(self):
        """Point the detector at the saved monitor. Returns a notice or None."""
        name = self.settings["monitor"]
        if name is None:
            return None
        for monitor in self.monitors:
            if monitor.name == name:
                self.detector.set_monitor(monitor)
                return None
        return f"Saved game monitor {name} was not found; using the primary monitor."

    def _monitor_labels(self):
        if not self.monitors:
            return ["Primary monitor"]
        return [monitor.label for monitor in self.monitors]

    def _selected_monitor_index(self):
        # The saved monitor, else the primary one (the detector falls back
        # to the primary when the saved monitor is missing).
        name = self.settings["monitor"]
        for index, monitor in enumerate(self.monitors):
            if monitor.name == name:
                return index
        for index, monitor in enumerate(self.monitors):
            if monitor.primary:
                return index
        return 0

    def _on_monitor_selected(self):
        if not self.monitors:
            return
        monitor = self.monitors[self.monitor_box.current()]
        self.settings["monitor"] = None if monitor.primary else monitor.name
        self._settings_changed()
        self.run_async(self._switch_monitor(monitor))

    async def _switch_monitor(self, monitor):
        was_running = self.monitoring
        if was_running:
            await self._stop_detection()
        await self.detect(self.detector.set_monitor, monitor)
        if was_running:
            await self._start_detection()
        self.set_status(f"Watching {monitor.label}.")
        self.call_in_ui(self._redraw_overlay)
        # Calibration is per resolution, and the new monitor's may differ.
        self.call_in_ui(self._reopen_calibration)

    # ------------------------------------------------------------------
    # Detection areas overlay and calibration
    # ------------------------------------------------------------------

    def toggle_detection_overlay(self):
        if self.detection_overlay is not None:
            self._hide_overlay()
        else:
            self._show_overlay()

    def _show_overlay(self):
        if self.detection_overlay is not None:
            return
        overlay = tk.Toplevel(self.root)
        overlay.overrideredirect(True)
        overlay.attributes("-topmost", True)
        overlay.attributes("-transparentcolor", "magenta")
        canvas = tk.Canvas(overlay, bg="magenta", highlightthickness=0)
        canvas.pack()
        self.detection_overlay = overlay
        self.overlay_canvas = canvas
        self._redraw_overlay()

        # Let clicks pass through to the game.
        overlay.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(overlay.winfo_id())
        styles = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, styles | 0x20 | 0x80 | 0x8000000)
        # Keep the overlay out of screen captures, or detection reads its
        # outlines instead of the game's. You still see it on screen.
        if not user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            log.warning(
                "Could not hide the detection areas from screen capture; "
                "detection may read them while they are shown."
            )
        self.detection_overlay_button.configure(text="Hide Detection Areas")

    def _hide_overlay(self):
        if self.detection_overlay is not None:
            self.detection_overlay.destroy()
        self.detection_overlay = None
        self.overlay_canvas = None
        self.detection_overlay_button.configure(text="Show Detection Areas")

    def _overlay_shapes(self):
        """Everything the overlay draws (runs on the detection thread)."""
        detector = self.detector
        width, height = detector.screen_size()
        inset = detector.inventory_inset(width, height)
        return {
            "size": (width, height),
            "origin": detector.capture.origin(),
            "health": detector.health_region(width, height),
            "limbs": detector.limb_outlines(width, height),
            "tabs": {
                tab: tarkbuzz.inset_region(region, inset)
                for tab, region in detector.inventory_tab_regions(width, height).items()
            },
            "raid": detector.raid_outcome_region(width, height),
        }

    def _redraw_overlay(self):
        """Draw the regions detection actually samples (Tk thread)."""
        if self.detection_overlay is None:
            return
        shapes = self.detect_now(self._overlay_shapes)
        if shapes is None:
            return
        width, height = shapes["size"]
        left, top = shapes["origin"]
        self.detection_overlay.geometry(f"{width}x{height}{left:+d}{top:+d}")
        canvas = self.overlay_canvas
        canvas.configure(width=width, height=height)
        canvas.delete("all")

        # The edges of the limb outlines detection reads, inside the box
        # that is captured for the health figure.
        health_region = shapes["health"]
        canvas.create_rectangle(*health_region, outline="#ffffff", width=1)
        for limb, polygons in shapes["limbs"].items():
            color = LIMB_OVERLAY_COLOURS[limb]
            for points in polygons:
                canvas.create_polygon(
                    *[coordinate for point in points for coordinate in point],
                    outline=color, fill="", width=1,
                )
        canvas.create_text(
            health_region[2] + 6, health_region[1],
            text="Health figure", fill="#ffffff", anchor="nw",
            font=("TkDefaultFont", 11, "bold"),
        )

        for tab, tab_region in shapes["tabs"].items():
            canvas.create_rectangle(*tab_region, outline="#ff55d8", width=2)
            canvas.create_text(
                tab_region[0] + 4, tab_region[1] + 4,
                text=f"Inventory {tab}", fill="#ff55d8", anchor="nw",
                font=("TkDefaultFont", 10, "bold"),
            )

        raid_region = shapes["raid"]
        canvas.create_rectangle(*raid_region, outline="#ffffff", width=3)
        canvas.create_text(
            raid_region[0] + 4, raid_region[1] + 4,
            text="Raid outcome", fill="#ffffff", anchor="nw",
            font=("TkDefaultFont", 11, "bold"),
        )

    def open_calibration(self):
        if self.calibration_window is not None:
            self.calibration_window.lift()
            return
        self._show_overlay()
        size = self.detect_now(self.detector.screen_size)
        if size is None:
            return
        width, height = size
        key = tarkbuzz.resolution_key(width, height)
        self.calibration_size = (width, height)

        window = tk.Toplevel(self.root)
        window.title("Calibrate Detection Areas")
        window.configure(background=DARK_THEME["window"])
        window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", self._close_calibration)
        self.calibration_window = window

        outer = ttk.Frame(window, padding=16)
        outer.grid(row=0, column=0, sticky="nsew")
        ttk.Label(outer, text="Calibrate detection areas", style="WindowTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            outer,
            text=(
                f"Screen {width}x{height}. Move and resize each group until the "
                "limb outlines and boxes sit on the game's HUD.\n"
                "Saved for this resolution only. "
                "All zeros and 100% is the tuned default."
            ),
            style="Subtitle.TLabel",
            justify=tk.LEFT,
        ).grid(row=1, column=0, sticky="w", pady=(2, 12))
        frame = ttk.Frame(outer, style="Card.TFrame", padding=(14, 10))
        frame.grid(row=2, column=0, sticky="nsew")
        for column, heading in enumerate(("GROUP", "MOVE X (PX)", "MOVE Y (PX)", "SIZE (%)")):
            ttk.Label(frame, text=heading, style="LimbStatusHeader.TLabel").grid(
                row=1, column=column, sticky="w", padx=4, pady=(0, 4)
            )

        self.calibration_vars = {}
        saved = self.settings["calibration"].get(key, {})
        limit = tarkbuzz.CALIBRATION_OFFSET_LIMIT
        low, high = tarkbuzz.CALIBRATION_SCALE_RANGE
        for row, (group, label) in enumerate(tarkbuzz.CALIBRATION_GROUPS.items(), start=2):
            calibration = tarkbuzz.GroupCalibration.from_dict(saved.get(group, {}))
            variables = (
                tk.StringVar(value=str(calibration.dx)),
                tk.StringVar(value=str(calibration.dy)),
                tk.StringVar(value=f"{calibration.scale * 100:g}"),
            )
            self.calibration_vars[group] = variables
            ttk.Label(frame, text=label, style="Card.TLabel").grid(
                row=row, column=0, sticky="w", padx=(4, 16), pady=4
            )
            ranges = ((-limit, limit, 1), (-limit, limit, 1), (low * 100, high * 100, 0.5))
            for column, (variable, (start, end, step)) in enumerate(zip(variables, ranges), start=1):
                ttk.Spinbox(
                    frame, textvariable=variable, from_=start, to=end,
                    increment=step, width=8,
                ).grid(row=row, column=column, padx=4, pady=4)
                variable.trace_add(
                    "write", lambda *_, g=group, k=key: self._on_calibration_change(g, k)
                )
            ttk.Button(
                frame, text="Reset", style="Link.TButton",
                command=lambda g=group: self._reset_calibration(g),
            ).grid(row=row, column=4, padx=(8, 0), pady=4)

        self.calibration_warning_var = tk.StringVar()
        ttk.Label(
            outer,
            textvariable=self.calibration_warning_var,
            style="CalibrationWarning.TLabel",
            wraplength=520,
            justify=tk.LEFT,
        ).grid(row=3, column=0, sticky="w", pady=(10, 0))
        self._update_calibration_warning()

        ttk.Button(
            outer, text="Close", style="Accent.TButton", command=self._close_calibration,
        ).grid(row=4, column=0, sticky="e", pady=(14, 0))

    def _update_calibration_warning(self):
        """Warn about groups moved (partly) off the screen: detection can't
        read them there."""
        if self.calibration_window is None:
            return
        off_screen = self.detect_now(
            self.detector.groups_off_screen, *self.calibration_size
        )
        if off_screen is None:
            return  # couldn't check; keep what is shown
        if off_screen:
            names = ", ".join(tarkbuzz.CALIBRATION_GROUPS[g] for g in off_screen)
            self.calibration_warning_var.set(
                f"Off the screen: {names}. TarkBuzz can't read an area that is "
                "even partly off the screen; move it back."
            )
        else:
            self.calibration_warning_var.set("")

    def _on_calibration_change(self, group, key):
        dx_var, dy_var, scale_var = self.calibration_vars[group]
        try:
            calibration = tarkbuzz.GroupCalibration.from_dict({
                "dx": int(float(dx_var.get())),
                "dy": int(float(dy_var.get())),
                "scale": float(scale_var.get()) / 100,
            })
        except (ValueError, OverflowError):
            return  # half-typed or impossible number; wait for a valid one
        groups = self.settings["calibration"].setdefault(key, {})
        if calibration.is_identity:
            groups.pop(group, None)
            if not groups:
                self.settings["calibration"].pop(key, None)
        else:
            groups[group] = calibration.to_dict()
        self.detector.set_calibrations(
            settings_store.calibrations_for_detector(self.settings)
        )
        self._settings_changed()
        self._redraw_overlay()
        self._update_calibration_warning()

    def _reset_calibration(self, group):
        dx_var, dy_var, scale_var = self.calibration_vars[group]
        dx_var.set("0")
        dy_var.set("0")
        scale_var.set("100")

    def _close_calibration(self):
        if self.calibration_window is not None:
            self.calibration_window.destroy()
        self.calibration_window = None

    def _reopen_calibration(self):
        """Rebuild an open calibration window for the current screen."""
        if self.calibration_window is not None:
            self._close_calibration()
            self.open_calibration()

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def configure_dark_theme(self):
        palette = DARK_THEME
        self.root.configure(background=palette["window"])

        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            ".",
            background=palette["window"],
            foreground=palette["text"],
            bordercolor=palette["border"],
            lightcolor=palette["border"],
            darkcolor=palette["border"],
            troughcolor=palette["input"],
            focuscolor=palette["accent"],
            selectbackground=palette["selection"],
            selectforeground=palette["text"],
            font=FONTS["base"],
        )
        style.configure("TFrame", background=palette["window"])
        style.configure("TLabel", background=palette["window"], foreground=palette["text"])
        style.configure("Title.TLabel", font=FONTS["title"])
        style.configure("Subtitle.TLabel", foreground=palette["muted"])
        style.configure("WindowTitle.TLabel", font=FONTS["card_title"])
        style.configure("CalibrationWarning.TLabel", foreground=palette["error"])

        # Cards: bordered panels holding each group of controls.
        style.configure(
            "Card.TFrame",
            background=palette["panel"],
            borderwidth=1,
            relief="solid",
            bordercolor=palette["border"],
            lightcolor=palette["border"],
            darkcolor=palette["border"],
        )
        style.layout("Card.TFrame", [("Frame.border", {"sticky": "nswe"})])
        style.configure("CardBody.TFrame", background=palette["panel"])
        for name, options in {
            "Card.TLabel": {},
            "CardTitle.TLabel": {"font": FONTS["card_title"]},
            "CardCaption.TLabel": {"foreground": palette["muted"], "font": FONTS["small"]},
            "Field.TLabel": {"foreground": palette["muted"]},
            "Value.TLabel": {"font": FONTS["bold"]},
            "LiveHeading.TLabel": {"foreground": palette["subtle"], "font": FONTS["caps"]},
            "LimbStatusHeader.TLabel": {"foreground": palette["subtle"], "font": FONTS["caps"]},
            "Empty.TLabel": {
                "background": palette["input"],
                "foreground": palette["subtle"],
                "font": FONTS["small"],
            },
        }.items():
            style.configure(
                name,
                **{"background": palette["panel"], "foreground": palette["text"], **options},
            )
        for key, colour in LEVEL_COLOURS.items():
            style.configure(
                f"Swatch.{key}.TLabel",
                background=palette["panel"],
                foreground=colour,
                font=FONTS["base"],
            )

        # Header pills.
        style.configure("Pill.TFrame", background=palette["raised"])
        style.configure("Pill.TLabel", background=palette["raised"], font=FONTS["small"])
        for state, colour in PILL_COLOURS.items():
            style.configure(
                f"PillDot.{state}.TLabel",
                background=palette["raised"],
                foreground=colour,
                font=FONTS["base"],
            )

        # Buttons: flat, with an accent style for the main action of a row.
        flat = {"lightcolor": None, "darkcolor": None, "bordercolor": None}
        for name, base, active, pressed, foreground in (
            ("TButton", palette["button"], palette["button_active"],
             palette["selection"], palette["text"]),
            ("Accent.TButton", palette["accent"], palette["accent_active"],
             palette["accent_pressed"], "#ffffff"),
            ("Stop.TButton", "#4a2329", "#5a2a31", "#3a1b20", "#ffd9dc"),
            ("Ghost.TButton", palette["window"], palette["button"],
             palette["button_active"], palette["muted"]),
            ("Link.TButton", palette["panel"], palette["panel"],
             palette["panel"], palette["accent"]),
        ):
            style.configure(
                name,
                background=base,
                foreground=foreground,
                padding=(14, 6),
                anchor="center",
                focusthickness=1,
                focuscolor=palette["accent"],
                **{option: base for option in flat},
            )
            style.map(
                name,
                background=[
                    ("disabled", palette["button"]),
                    ("pressed", pressed),
                    ("active", active),
                ],
                **{
                    option: [
                        ("disabled", palette["button"]),
                        ("pressed", pressed),
                        ("active", active),
                    ]
                    for option in flat
                },
                foreground=[("disabled", palette["subtle"])],
            )
        style.configure("Link.TButton", padding=(4, 2), font=FONTS["small"])
        style.map(
            "Link.TButton",
            foreground=[("active", palette["accent_active"]), ("disabled", palette["subtle"])],
        )

        # Text fields.
        for widget in ("TEntry", "TCombobox", "TSpinbox"):
            style.configure(
                widget,
                fieldbackground=palette["input"],
                foreground=palette["text"],
                insertcolor=palette["text"],
                bordercolor=palette["border"],
                lightcolor=palette["input"],
                darkcolor=palette["input"],
                arrowcolor=palette["muted"],
                background=palette["button"],
                padding=(8, 5),
            )
            style.map(
                widget,
                bordercolor=[("focus", palette["accent"]), ("hover", palette["subtle"])],
                arrowcolor=[("active", palette["text"])],
                background=[("active", palette["button_active"])],
            )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", palette["input"])],
            foreground=[("readonly", palette["text"])],
            selectbackground=[("readonly", palette["input"])],
            selectforeground=[("readonly", palette["text"])],
            bordercolor=[("focus", palette["accent"]), ("hover", palette["subtle"])],
        )
        self.root.option_add("*TCombobox*Listbox.background", palette["input"])
        self.root.option_add("*TCombobox*Listbox.foreground", palette["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", palette["selection"])
        self.root.option_add("*TCombobox*Listbox.font", FONTS["base"])
        style.configure("TSeparator", background=palette["border"])

        self._configure_drawn_elements(style)

        # Limb "Detected" badges.
        for status, (foreground, background) in LIMB_STATUS_COLOURS.items():
            style.configure(
                f"LimbStatus.{status}.TLabel",
                background=background,
                foreground=foreground,
                # One font size for every state, so rows never change height.
                font=FONTS["small_bold"] if status != "Unknown" else FONTS["small"],
                padding=(8, 3),
            )

        style.configure("StatusBar.TFrame", background=palette["panel"])
        style.configure(
            "StatusBar.TLabel",
            background=palette["panel"],
            foreground=palette["muted"],
            font=FONTS["small"],
        )
        style.configure(
            "StatusBarError.TLabel",
            background=palette["panel"],
            foreground=palette["error"],
            font=FONTS["small"],
        )

    def _configure_drawn_elements(self, style):
        """Replace clam's checkbox and slider with drawn, DPI-scaled ones."""
        palette = DARK_THEME
        if "TB.Checkbutton.indicator" in style.element_names():
            return  # already set up on this Tk root
        scale = float(self.root.tk.call("tk", "scaling")) * 72 / 96
        # Kept on the root: Tk drops images that nothing references.
        self.root._tarkbuzz_theme_images = images = []

        def image(width, height, background, layers):
            img = render_image(self.root, width, height, background, layers)
            images.append(img)
            return img

        # Checkbox: a rounded box, filled with a tick when selected. The
        # image includes the gap before the text.
        box = round(16 * scale)
        gap = round(8 * scale)
        half = box / 2
        outline = _rounded_rect(half, half, half, half, 4 * scale)
        inner = _rounded_rect(half, half, half - scale, half - scale, 3 * scale)
        tick = _polyline(
            [(x * scale, y * scale) for x, y in ((4.2, 8.3), (6.9, 11), (11.9, 5.3))],
            1.9 * scale,
        )
        panel = palette["panel"]

        def checkbox(border, fill, mark=None):
            layers = [(outline, border), (inner, fill)]
            if mark:
                layers.append((tick, mark))
            return image(box + gap, box, panel, layers)

        style.element_create(
            "TB.Checkbutton.indicator",
            "image",
            checkbox(palette["border"], palette["input"]),
            ("disabled", checkbox(palette["border"], palette["panel"])),
            ("selected", "active", checkbox(
                palette["accent_active"], palette["accent_active"], "#ffffff")),
            ("selected", checkbox(palette["accent"], palette["accent"], "#ffffff")),
            ("active", checkbox(palette["subtle"], palette["input"])),
            sticky="w",
        )
        style.layout("TCheckbutton", [
            ("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("TB.Checkbutton.indicator", {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Checkbutton.label", {"sticky": "nswe"}),
                ]}),
            ]}),
        ])
        style.configure(
            "TCheckbutton",
            background=panel,
            foreground=palette["text"],
            padding=(0, 2),
            focusthickness=0,
        )
        style.map(
            "TCheckbutton",
            background=[("active", panel)],
            foreground=[("disabled", palette["subtle"])],
        )

        # Sliders: a thin rounded track and a round thumb in the level's colour.
        thumb = round(16 * scale)
        track = max(2, round(4 * scale))
        r = thumb / 2
        trough = image(
            thumb * 3, thumb, panel,
            [(_rounded_rect(thumb * 1.5, r, thumb * 1.5 - 1, track / 2, track / 2),
              palette["raised"])],
        )
        style.element_create(
            "TB.Horizontal.Scale.trough", "image", trough,
            border=(thumb, 0), sticky="ew",
        )
        for key, colour in LEVEL_COLOURS.items():
            def knob(fill):
                return image(thumb, thumb, panel, [
                    (_circle(r, r, r - 0.5), fill),
                    (_circle(r, r, r * 0.38), palette["panel"]),
                ])

            element = f"TB.{key}.Horizontal.Scale.slider"
            style.element_create(
                element, "image", knob(colour),
                ("pressed", knob(_lighten(colour, 0.35))),
                ("active", knob(_lighten(colour, 0.2))),
            )
            style.layout(f"{key}.Horizontal.TScale", [
                ("TB.Horizontal.Scale.trough", {"sticky": "nswe", "children": [
                    (element, {"side": "left", "sticky": ""}),
                ]}),
            ])
            style.configure(f"{key}.Horizontal.TScale", background=panel)

    def _apply_limb_status(self, statuses, generation=None):
        # A sample that finishes after Stop Detection must not overwrite
        # "Stopped" (generation is the monitor run it was taken for).
        if generation is not None and not self._monitor_active(generation):
            return
        for limb, (text, style) in statuses.items():
            if limb not in self.limb_status_vars:
                continue
            self.limb_status_vars[limb].set(text)
            self.limb_status_labels[limb].configure(style=f"LimbStatus.{style}.TLabel")

    # ------------------------------------------------------------------
    # Device output
    # ------------------------------------------------------------------

    def _sample_limbs_blocking(self):
        colors = self.detector.get_all_limb_colors()
        return (
            colors,
            self.detector.get_limb_hues(),
            self.detector.get_limb_detection_statuses(),
            self.detector.figure_state(),
        )

    async def sample_limbs(self):
        """Sample limb colours off the event loop and refresh the limb labels.

        Returns (colors, figure): figure is Detector.figure_state(). The
        limbs' hues from the same sample are kept in self.limb_hues, for the
        gradient levels in enabled_limb_levels().
        """
        generation = self.monitor_generation
        colors, hues, statuses, figure = await self.detect(self._sample_limbs_blocking)
        self.limb_hues = hues
        self.call_in_ui(self._apply_limb_status, statuses, generation)
        return colors, figure

    def enabled_limb_levels(self, colors):
        return {
            limb: tarkbuzz.get_vibration_for_limb(
                limb, colors[limb], self.limb_hues.get(limb)
            )
            for limb in tarkbuzz.LIMB_KEYS
            if self.limb_enabled_state.get(limb) and limb in colors
        }

    def damaged_limb_levels(self, colors):
        """Levels for enabled limbs that are detected and below full health.

        A limb still labelled green counts once its hue has slid down the
        gradient from full health.
        """
        green = tarkbuzz.DETECTED_COLOUR_RGB["green"]

        def damaged(limb):
            if colors[limb] is None:
                return False
            if colors[limb] != green:
                return True
            hue = self.limb_hues.get(limb)
            return hue is not None and hue < tarkbuzz.GRADIENT_GREEN_HUE

        return {
            limb: level
            for limb, level in self.enabled_limb_levels(colors).items()
            if damaged(limb)
        }

    def _monitor_active(self, generation):
        return self.monitoring and generation == self.monitor_generation

    async def set_all_devices(self, level, force=False, active=None):
        """Send a vibration level to every device that can vibrate.

        The level is capped at the Max slider. Devices already at that level
        are skipped unless force is set, so the monitor loop does not resend
        the same command every pass. Devices are sent to at the same time,
        and one failing never stops the others. With an active() check,
        nothing is sent once it returns False.
        """
        level = min(float(level), float(self.max_level_state))
        if active is not None and not active():
            return
        targets = [
            device for device in list(self.devices)
            if force or self._sent_levels.get(id(device)) != level
        ]
        if targets:
            await asyncio.gather(*(self._send_level(d, level) for d in targets))

    async def _send_level(self, device, level):
        key = id(device)
        try:
            await device.run_output(DeviceOutputCommand(OutputType.VIBRATE, level))
        except Exception as e:
            # Not recorded as sent, so it is tried again on the next pass;
            # logged once until it works again.
            self._sent_levels.pop(key, None)
            if key not in self._failed_devices:
                self._failed_devices.add(key)
                log.warning("Could not send to %s: %s", _device_name(device), e)
            return
        self._failed_devices.discard(key)
        self._sent_levels[key] = level

    def _set_output(self, text):
        """Show what is being sent in the Output line (asyncio thread)."""
        if text != self._output_text:
            self._output_text = text
            self.call_in_ui(self.output_status_var.set, f"Output: {text}")

    async def play_pattern(self, pattern, active, is_test=False):
        """Play a dynamic buzz pattern on every device, then stop them.

        Checks active() before every pulse, so a pattern stops at once when
        monitoring stops or the client disconnects instead of pulsing on
        after the stop command. A monitor pattern also yields as soon as
        Test Vibration starts.
        """
        for intensity, duration_ms in pattern:
            if not active():
                return
            if self.testing_vibration and not is_test:
                return
            await self.set_all_devices(intensity, active=active)
            await asyncio.sleep(duration_ms / 1000.0)
        await self.set_all_devices(0.0, active=active)

    async def stop_all_devices(self):
        try:
            await self.set_all_devices(0.0, force=True)
        except Exception as e:
            log.warning("Could not stop devices: %s", e)

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    async def _open_client(self, url):
        from buttplug.client import ButtplugClient

        client = ButtplugClient("TarkBuzz GUI")
        client.on_device_added = lambda _device: self._refresh_devices(client)
        client.on_device_removed = lambda _device: self._refresh_devices(client)
        client.on_server_disconnect = lambda: self._on_server_disconnect(client)
        await client.connect(url)
        return client

    def _adopt_client(self, client, url):
        self.client = client
        self.server_url = url
        self.devices = []
        self._sent_levels = {}
        self._refresh_devices(client)

    def _refresh_devices(self, client):
        """Read the client's device list (asyncio thread)."""
        if client is not self.client:
            return
        devices = list(client.devices.values())
        # Only devices that can vibrate are sent to; the rest (such as
        # strokers) are listed but left alone.
        self.devices = [d for d in devices if _can_vibrate(d)]
        current = {id(d) for d in self.devices}
        self._sent_levels = {k: v for k, v in self._sent_levels.items() if k in current}
        self._failed_devices &= current
        names = [
            _device_name(d) + ("" if id(d) in current else " (can't vibrate, ignored)")
            for d in devices
        ]
        self.call_in_ui(self._show_devices, names)
        count = len(devices)
        self._set_connection(f"Connected: {count} device{'' if count == 1 else 's'}")

    def _show_devices(self, names):
        self.devices_list.delete(0, tk.END)
        for name in names:
            self.devices_list.insert(tk.END, name)
        self._update_devices_placeholder()

    def _on_server_disconnect(self, client):
        """Intiface went away without us disconnecting (asyncio thread)."""
        if client is not self.client or self.disconnecting:
            return
        self.client = None
        self.devices = []
        self._sent_levels = {}
        self.call_in_ui(self._show_devices, [])
        self._set_connection("Connection lost")
        self.set_status(
            "Lost connection to Intiface. Reconnecting every "
            f"{RECONNECT_INTERVAL_SECONDS:g} s; click Disconnect to stop.",
            error=True,
        )
        self.reconnect_task = asyncio.get_running_loop().create_task(
            self._reconnect_loop(self.server_url)
        )

    async def _reconnect_loop(self, url):
        attempt = 0
        while True:
            await asyncio.sleep(RECONNECT_INTERVAL_SECONDS)
            attempt += 1
            self._set_connection(f"Reconnecting (attempt {attempt})")
            try:
                client = await self._open_client(url)
            except Exception as e:
                log.info("Reconnect attempt %d failed: %s", attempt, e)
                self._set_connection("Connection lost")
                continue
            self.reconnect_task = None
            self._adopt_client(client, url)
            self.set_status("Reconnected to Intiface.")
            return

    async def _cancel_reconnect(self):
        task, self.reconnect_task = self.reconnect_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def connect_client(self):
        url = self.url_var.get().strip()
        if not url:
            self._apply_status("Enter the Intiface server URL first.", error=True)
            return
        if self.disconnecting:
            self._apply_status("Still disconnecting. Try again in a moment.")
            return
        if self.connecting or self.client is not None:
            self._apply_status("Already connected. Disconnect first to connect again.")
            return
        self.connecting = True
        self.connection_var.set("Connecting...")

        async def do_connect():
            try:
                await self._cancel_reconnect()
                client = await self._open_client(url)
                self._adopt_client(client, url)
                await self._start_detection()
                self.set_status("Connected to Intiface. Detection is running.")
            except Exception as e:
                self._set_connection("Not connected")
                self.set_status(f"Could not connect to {url}: {e}", error=True)
            finally:
                self.connecting = False

        self.run_async(do_connect())

    def disconnect(self):
        if self.disconnecting:
            return
        if self.connecting:
            self._apply_status("Still connecting. Try again once the connection finishes.")
            return
        if self.client is None and self.reconnect_task is None:
            self._apply_status("Not connected.")
            return
        self.disconnecting = True

        async def do_disconnect():
            client = self.client
            try:
                await self._cancel_reconnect()
                await self._stop_detection()
                if client is not None:
                    await client.disconnect()
                self.set_status("Disconnected. Detection stopped.")
            except Exception as e:
                self.set_status(f"Disconnect error: {e}", error=True)
            finally:
                self.client = None
                self.devices = []
                self._sent_levels = {}
                self.call_in_ui(self._show_devices, [])
                self._set_connection("Not connected")
                self.disconnecting = False

        self.run_async(do_disconnect())

    def scan_devices(self):
        if self.client is None:
            self._apply_status("Connect to Intiface first, then scan.", error=True)
            return
        if self.scanning:
            return
        self.scanning = True
        self.scan_button.state(["disabled"])

        async def do_scan():
            client = self.client
            try:
                if client is None:
                    return
                await client.start_scanning()
                self.set_status(f"Scanning for devices for {SCAN_SECONDS:g} seconds...")
                await asyncio.sleep(SCAN_SECONDS)
                if client is not self.client:
                    return
                await client.stop_scanning()
                count = len(client.devices)
                self.set_status(
                    f"Scan finished: {count} device{'' if count == 1 else 's'} connected."
                )
            except Exception as e:
                self.set_status(f"Scan failed: {e}", error=True)
            finally:
                self.scanning = False
                self.call_in_ui(self.scan_button.state, ["!disabled"])

        self.run_async(do_scan())

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    def toggle_detection(self):
        if self.detection_on:
            self.detection_on = False
            self.run_async(self._stop_detection())
            self._apply_status("Detection stopped.")
        else:
            self.detection_on = True
            self.run_async(self._start_detection())
            if self.client is None:
                self._apply_status(
                    "Detection running without a device: check the Detected "
                    "column and the detection areas in game."
                )
            else:
                self._apply_status("Detection running.")

    async def _start_detection(self):
        async with self._detection_lock:
            if self.monitoring:
                return
            self.raid_started = False
            self.raid_end_outcome = None
            self.raid_vibration_until = None
            await self.detect(self.detector.reset)
            self._last_inventory_status = None
            self._output_text = None
            # A new generation makes any older monitor loop exit.
            self.monitor_generation += 1
            self.monitoring = True
            self.monitor_task = asyncio.create_task(
                self.monitor_loop(self.monitor_generation)
            )
            self.call_in_ui(self._show_detection_running)

    async def _stop_detection(self):
        async with self._detection_lock:
            self.monitoring = False
            self.monitor_generation += 1
            await self.stop_all_devices()
            self._output_text = None
            self.call_in_ui(self._show_detection_stopped)

    def _show_detection_running(self):
        self.detection_on = True
        self.detection_button.configure(text="Stop Detection", style="Stop.TButton")
        self.detection_state_var.set("Detecting")
        self.detection_dot.configure(style="PillDot.ok.TLabel")
        self.raid_status_var.set("Raid status: waiting for raid start (health figure on screen)")
        self.inventory_status_var.set("Inventory: Checking")

    def _show_detection_stopped(self):
        self.detection_on = False
        self.detection_button.configure(text="Start Detection", style="Accent.TButton")
        self.detection_state_var.set("Detection off")
        self.detection_dot.configure(style="PillDot.off.TLabel")
        self.raid_status_var.set("Raid status: detection not running")
        self.inventory_status_var.set("Inventory: -")
        self.output_status_var.set("Output: Off")
        for limb in self.limb_status_vars:
            self.limb_status_vars[limb].set("Stopped")
            self.limb_status_labels[limb].configure(style="LimbStatus.Unknown.TLabel")

    def panic_stop(self):
        """Stop all vibration and detection at once (Tk thread).

        Run by the panic hotkey; stays connected so Start Detection resumes.
        """
        log.warning("Panic stop")
        self.detection_on = False

        async def stop():
            await self._stop_detection()
            await self.stop_all_devices()

        self.run_async(stop())
        self._apply_status(
            "Panic stop: all vibration stopped and detection is off. "
            "Click Start Detection to carry on.",
            error=True,
        )

    def start_panic_hotkey(self):
        """Register the panic hotkey (called once from main())."""
        self.panic_hotkey = GlobalHotkey(
            *PANIC_HOTKEY, lambda: self.call_in_ui(self.panic_stop)
        )
        if not self.panic_hotkey.start():
            self._apply_status(
                f"The panic key {PANIC_HOTKEY_LABEL} is taken by another program. "
                "Use Stop Detection to stop vibration.",
                error=True,
            )

    @staticmethod
    def _figure_back(colors, figure):
        """True once the health figure is back on screen in a raid: all
        limbs green, or the figure shown steadily with every limb read."""
        return tarkbuzz.all_limbs_green(colors) or figure["steady"]

    def _pause_reason(self, inventory_status, in_front, figure):
        """Why damage vibration should be paused right now, or None."""
        in_inventory = inventory_status == "In inventory"
        if self.pause_in_inventory_state and in_inventory:
            return "inventory open"
        if not in_front:
            return "game isn't in front"
        if not in_inventory and figure["hidden_for"] >= HIDDEN_HOLD_SECONDS:
            return "health figure hidden"
        return None

    async def monitor_loop(self, generation):
        last_logged_levels = None
        active = lambda: self._monitor_active(generation)  # noqa: E731
        while active():
            try:
                inventory_status = await self.detect(self.detector.get_inventory_status)
                if not active():
                    break
                if inventory_status != self._last_inventory_status:
                    self._last_inventory_status = inventory_status
                    log.info("Inventory: %s", inventory_status)
                    self.call_in_ui(
                        self.inventory_status_var.set, f"Inventory: {inventory_status}",
                    )
                in_front = (
                    not self.pause_when_not_in_front_state
                    or tarkbuzz.game_in_foreground()
                )

                colors = figure = None
                if not self.raid_started:
                    colors, figure = await self.sample_limbs()
                    if not self._figure_back(colors, figure):
                        self._set_output("Off (waiting for raid start)")
                        await asyncio.sleep(0.1)
                        continue

                    self.raid_started = True
                    log.info("Health figure on screen; raid monitoring enabled")
                    self.set_raid_status("Raid status: in raid; monitoring")

                now = time.monotonic()
                if self.raid_end_outcome is not None:
                    colors, figure = await self.sample_limbs()
                    # While Test Vibration runs it owns the devices; it
                    # stops them itself when it finishes.
                    testing = self.testing_vibration
                    if self._figure_back(colors, figure):
                        log.info("Gameplay resumed: health figure on screen")
                        if self.raid_vibration_until is not None and not testing:
                            await self.set_all_devices(0.0, active=active)
                        self.raid_end_outcome = None
                        self.raid_vibration_until = None
                        await self.detect(self.detector.reset_raid_outcome_detection)
                        self.set_raid_status("Raid status: monitoring")

                    if self.raid_end_outcome is not None:
                        until = self.raid_vibration_until
                        if until is not None and now < until:
                            if not testing:
                                await self._raid_buzz(in_front, active)
                        elif until is not None:
                            if not testing:
                                await self.set_all_devices(0.0, active=active)
                            self.raid_vibration_until = None
                            self._set_output("Off (raid over)")
                            outcome_label = RAID_OUTCOME_LABELS[self.raid_end_outcome]
                            self.set_raid_status(
                                f"Raid status: {outcome_label} "
                                f"({self.raid_seconds_state:g}-second vibration "
                                "complete); waiting for gameplay"
                            )
                        await asyncio.sleep(0.1)
                        continue

                outcome = await self.detect(self.detector.get_raid_outcome)
                if outcome in RAID_OUTCOME_LABELS:
                    self.raid_end_outcome = outcome
                    outcome_label = RAID_OUTCOME_LABELS[outcome]
                    # During Test Vibration, leave the devices alone; the
                    # raid-end branch above starts the buzz once it ends.
                    testing = self.testing_vibration
                    if self.raid_vibration_state.get(outcome):
                        self.raid_vibration_until = now + self.raid_seconds_state
                        if not testing:
                            await self._raid_buzz(in_front, active)
                        status = (
                            f"Raid status: {outcome_label} (vibration for up to "
                            f"{self.raid_seconds_state:g} seconds)"
                        )
                    else:
                        self.raid_vibration_until = None
                        if not testing:
                            await self.set_all_devices(0.0, active=active)
                        self._set_output("Off (raid over)")
                        status = (
                            f"Raid status: {outcome_label}; vibration disabled, "
                            "waiting for gameplay"
                        )
                    log.info("Confirmed raid outcome: %s", outcome)
                    self.set_raid_status(status)
                    await asyncio.sleep(0.1)
                    continue

                if colors is None:
                    colors, figure = await self.sample_limbs()

                limb_levels = self.enabled_limb_levels(colors)
                if limb_levels != last_logged_levels:
                    last_logged_levels = limb_levels
                    log.debug("Limb colours: %s", colors)
                    log.debug("Limb levels: %s", limb_levels)

                if not self.devices:
                    self._set_output("No device that can vibrate")
                    await asyncio.sleep(0.5)
                    continue

                if self.testing_vibration:
                    # Test Vibration owns the devices until it finishes.
                    await asyncio.sleep(0.1)
                    continue

                pause = self._pause_reason(inventory_status, in_front, figure)
                if pause:
                    await self.set_all_devices(0.0, active=active)
                    self._set_output(f"Paused ({pause})")
                elif self.dynamic_buzz_state:
                    pattern = tarkbuzz.calculate_dynamic_buzz_pattern(
                        self.damaged_limb_levels(colors)
                    )
                    if pattern:
                        peak = min(pattern[0][0], self.max_level_state)
                        self._set_output(f"Pulsing at {peak:.2f}")
                        await self.play_pattern(pattern, active)
                        continue
                    await self.set_all_devices(0.0, active=active)
                    self._set_output("Off (no damage)")
                else:
                    level = max(limb_levels.values(), default=0.0)
                    await self.set_all_devices(level, active=active)
                    level = min(level, self.max_level_state)
                    self._set_output(
                        f"Vibrating at {level:.2f}" if level > 0 else "Off (no damage)"
                    )

                await asyncio.sleep(0.1)

            except Exception as e:
                log.warning("Monitor loop error: %s", e)
                await asyncio.sleep(1)

    async def _raid_buzz(self, in_front, active):
        """Send the raid outcome buzz, or 0 while the game isn't in front."""
        if in_front:
            await self.set_all_devices(self.raid_level_state, active=active)
            level = min(self.raid_level_state, self.max_level_state)
            self._set_output(f"Raid outcome buzz at {level:.2f}")
        else:
            await self.set_all_devices(0.0, active=active)
            self._set_output("Paused (game isn't in front)")

    def test_vibration(self):
        """Vibrate for a few seconds at the Max level, to check the devices.

        The monitor loop holds off while the test runs, so the test level is
        not overwritten, and the devices stop on their own afterwards. The
        test stops early if detection stops or the client disconnects.
        """
        if not self.devices:
            self._apply_status(
                "No device that can vibrate is connected. Connect one first.", error=True
            )
            return
        if not self.monitoring:
            self._apply_status(
                "Start detection first: the test plays what the detected limbs give.",
                error=True,
            )
            return
        if self.testing_vibration:
            return
        self.testing_vibration = True
        self.test_button.state(["disabled"])
        client = self.client

        async def run_test():
            generation = self.monitor_generation

            def active():
                return self.client is client and self._monitor_active(generation)

            try:
                level = self.max_level_state
                await self.set_all_devices(level, force=True, active=active)
                end = time.monotonic() + TEST_VIBRATION_SECONDS
                while active() and time.monotonic() < end:
                    await asyncio.sleep(0.05)
                await self.set_all_devices(0.0, force=True, active=active)
                message = f"Test: vibrated at {level:.2f} for {TEST_VIBRATION_SECONDS:g} seconds."
                if not active():
                    # Stopping detection or disconnecting already stopped
                    # the devices.
                    message = "Test vibration stopped early."
                self.set_status(message)
            except Exception as e:
                log.exception("Test vibration failed")
                self.set_status(f"Test vibration failed: {e}", error=True)
            finally:
                self.testing_vibration = False
                self.call_in_ui(self.test_button.state, ["!disabled"])

        self.run_async(run_test())

    # ------------------------------------------------------------------
    # Quit
    # ------------------------------------------------------------------

    def on_quit(self):
        if self.panic_hotkey is not None:
            self.panic_hotkey.stop()
        self._close_calibration()
        self._hide_overlay()
        self._save_settings_now()
        try:
            self.monitoring = False

            async def stop_and_disconnect():
                self.monitor_generation += 1
                await self._cancel_reconnect()
                client = self.client
                if client is not None:
                    await self.stop_all_devices()
                    await client.disconnect()

            self.run_async(stop_and_disconnect()).result(timeout=5)
        except Exception as e:
            log.warning("Error while quitting: %s", e)
        finally:
            # Stop the event loop and the detection worker
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.detection_executor.shutdown(wait=False, cancel_futures=True)
        self.root.quit()


def configure_logging():
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    # Debug output only from TarkBuzz itself, not from dxcam or asyncio.
    if os.environ.get("TARKBUZZ_DEBUG"):
        log.setLevel(logging.DEBUG)
    # A windowed .exe has no console (sys.stderr is None).
    if sys.stderr is not None:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        root_logger.addHandler(stream)
    try:
        os.makedirs(settings_store.settings_dir(), exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            os.path.join(settings_store.settings_dir(), "tarkbuzz.log"),
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        )
        root_logger.addHandler(file_handler)
    except OSError as e:
        log.warning("Could not open the log file: %s", e)


def main():
    configure_logging()
    root = tk.Tk()
    try:
        # default= gives the same icon to any dialog windows opened later.
        root.iconbitmap(default=tarkbuzz._resource_path(APP_ICON_FILE))
    except tk.TclError as e:
        log.warning("Could not load the window icon: %s", e)
    app = TarkBuzzGUI(root)
    app.start_panic_hotkey()
    root.protocol("WM_DELETE_WINDOW", app.on_quit)
    root.mainloop()


if __name__ == "__main__":
    main()
