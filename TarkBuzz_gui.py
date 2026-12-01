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
RAID_VIBRATION_SECONDS = 60.0
RECONNECT_INTERVAL_SECONDS = 5.0
SCAN_SECONDS = 10.0
SETTINGS_SAVE_DELAY_MS = 500

RAID_OUTCOME_LABELS = {
    "kia": "killed in action",
    "survived": "survived",
    "run_through": "run through",
}

DEFAULT_LEVELS = dict(tarkbuzz.DEFAULT_COLOUR_LEVELS)
COLOR_KEYS = list(DEFAULT_LEVELS)
COLOR_LABELS = ["Green Limb", "Yellow Limb", "Red Limb", "Black Limb"]

DARK_THEME = {
    "window": "#15181e",
    "panel": "#1e232b",
    "input": "#11151b",
    "text": "#e7eaf0",
    "muted": "#aab3c2",
    "accent": "#5b9cff",
    "button": "#2a313c",
    "button_active": "#374252",
    "border": "#343c48",
    "selection": "#365a8a",
    "error": "#ff7474",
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
        self._detection_starting = False
        self.monitor_generation = 0
        self.monitor_task = None
        self.raid_started = False
        self.raid_end_outcome = None
        self.raid_vibration_until = None
        self._last_inventory_status = None
        self.testing_vibration = False

        # Set on the Tk thread before the work is handed to the asyncio thread.
        self.connecting = False
        self.disconnecting = False

        self.detection_overlay = None
        self.overlay_canvas = None
        self.calibration_window = None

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

        # Persistent event loop for async operations
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self.run_event_loop, daemon=True)
        self.loop_thread.start()

        self._build_connection_panel()
        self._build_level_sliders()
        self._build_limb_panel()
        self._build_raid_panel()
        self._build_actions()
        self._build_status_bar()

        if first_run:
            # Keep levels carried over from older versions.
            self._save_settings_now()
        if startup_notice:
            self._apply_status(startup_notice, error=True)

        self.root.after(50, self._drain_ui_queue)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build_connection_panel(self):
        top = ttk.Frame(self.root, padding=10)
        top.grid(row=0, column=0, columnspan=2, sticky="nsew")

        ttk.Label(top, text="Intiface server URL:").grid(row=0, column=0, sticky="w")
        self.url_var = tk.StringVar(value=self.settings["server_url"])
        self.url_var.trace_add("write", lambda *_: self._on_url_change())
        ttk.Entry(top, textvariable=self.url_var, width=30).grid(row=0, column=1, sticky="w")
        ttk.Button(top, text="Connect", command=self.connect_client).grid(row=0, column=2, padx=6)
        ttk.Button(top, text="Disconnect", command=self.disconnect).grid(row=0, column=3)
        self.scan_button = ttk.Button(
            top, text="Scan for Devices", command=self.scan_devices
        )
        self.scan_button.grid(row=0, column=4, padx=6)

        ttk.Label(top, text="Devices:").grid(row=1, column=0, sticky="nw", pady=(8, 0))
        self.devices_list = tk.Listbox(top, height=4, width=40)
        self.devices_list.configure(
            background=DARK_THEME["input"],
            foreground=DARK_THEME["text"],
            selectbackground=DARK_THEME["selection"],
            selectforeground=DARK_THEME["text"],
            highlightbackground=DARK_THEME["border"],
            highlightcolor=DARK_THEME["accent"],
            relief=tk.FLAT,
        )
        self.devices_list.grid(row=1, column=1, columnspan=4, sticky="w", pady=(8, 0))

        ttk.Label(top, text="Game monitor:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.monitor_var = tk.StringVar()
        self.monitor_box = ttk.Combobox(
            top,
            textvariable=self.monitor_var,
            state="readonly",
            width=45,
            values=self._monitor_labels(),
        )
        self.monitor_box.grid(row=2, column=1, columnspan=4, sticky="w", pady=(8, 0))
        self.monitor_box.current(self._selected_monitor_index())
        self.monitor_box.bind("<<ComboboxSelected>>", lambda _e: self._on_monitor_selected())

    def _build_level_sliders(self):
        sliders = ttk.LabelFrame(self.root, text="Color Vibration Levels", padding=10)
        sliders.grid(row=2, column=0, sticky="nsew", padx=10, pady=8)

        self.level_vars = {}
        levels = self.settings["colour_levels"]
        tarkbuzz.set_colour_levels(levels)

        for i, (key, label) in enumerate(zip(COLOR_KEYS, COLOR_LABELS)):
            initial_val = levels[key]
            ttk.Label(sliders, text=label).grid(row=i, column=0, sticky="w")
            v = tk.DoubleVar(value=initial_val)
            s = ttk.Scale(sliders, from_=0.0, to=1.0, orient=tk.HORIZONTAL, variable=v)
            s.grid(row=i, column=1, sticky="we", padx=8)
            val_label = ttk.Label(sliders, text=f"{initial_val:.2f}", width=5, anchor="e")
            val_label.grid(row=i, column=2, sticky="e")

            def make_trace(color_key, var, lab):
                def on_change(*_):
                    # Apply what the label shows, so 0.75 on screen is 0.75 sent.
                    value = round(float(var.get()), 2)
                    lab.config(text=f"{value:.2f}")
                    tarkbuzz.set_colour_levels({color_key: value})
                    self.settings["colour_levels"][color_key] = value
                    self._settings_changed()
                return on_change

            v.trace_add("write", make_trace(key, v, val_label))
            self.level_vars[key] = v

        ttk.Button(
            sliders, text="Reset Levels to Default", command=self.reset_to_default
        ).grid(row=len(COLOR_KEYS), column=0, columnspan=3, sticky="w", pady=(8, 0))

    def _build_limb_panel(self):
        limb_frame = ttk.LabelFrame(self.root, text="Limb Toggle", padding=10)
        limb_frame.grid(row=2, column=1, sticky="nsew", padx=10, pady=8)

        self.limb_enabled = {}
        self.limb_status_vars = {}
        self.limb_status_labels = {}
        limb_keys = tarkbuzz.LIMB_KEYS
        ttk.Label(
            limb_frame, text="Track", style="LimbStatusHeader.TLabel",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            limb_frame, text="Detected", style="LimbStatusHeader.TLabel",
        ).grid(row=0, column=1, sticky="e")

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
                width=15,
                anchor="e",
            )
            status_label.grid(row=i, column=1, sticky="e", padx=(12, 0), pady=4)
            self.limb_status_vars[key] = status_var
            self.limb_status_labels[key] = status_label

        self.dynamic_buzz_enabled = tk.BooleanVar(value=self.settings["dynamic_buzz"])
        self._bind_bool(
            self.dynamic_buzz_enabled,
            lambda on: setattr(self, "dynamic_buzz_state", on),
            ("dynamic_buzz",),
        )
        ttk.Checkbutton(
            limb_frame, text="Dynamic Buzzing", variable=self.dynamic_buzz_enabled
        ).grid(row=len(limb_keys) + 1, column=0, sticky="w", pady=(8, 0))

        self.pause_in_inventory = tk.BooleanVar(value=self.settings["pause_in_inventory"])
        self._bind_bool(
            self.pause_in_inventory,
            lambda on: setattr(self, "pause_in_inventory_state", on),
            ("pause_in_inventory",),
        )
        ttk.Checkbutton(
            limb_frame, text="Pause While In Inventory", variable=self.pause_in_inventory,
        ).grid(row=len(limb_keys) + 2, column=0, columnspan=2, sticky="w")

    def _build_raid_panel(self):
        outcome_frame = ttk.LabelFrame(
            self.root,
            text=f"Raid Outcome Vibration ({RAID_VIBRATION_SECONDS:g} seconds at maximum)",
            padding=10,
        )
        outcome_frame.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=8)
        self.raid_vibration_enabled = {}
        outcome_options = (
            ("kia", "Death / Killed in Action"),
            ("survived", "Survived"),
            ("run_through", "Run Through"),
        )
        for column, (outcome, label) in enumerate(outcome_options):
            enabled = tk.BooleanVar(value=self.settings["raid_vibration"][outcome])
            ttk.Checkbutton(outcome_frame, text=label, variable=enabled).grid(
                row=0, column=column, sticky="w", padx=8
            )
            self.raid_vibration_enabled[outcome] = enabled
            self._bind_bool(
                enabled,
                lambda on, o=outcome: self.raid_vibration_state.__setitem__(o, on),
                ("raid_vibration", outcome),
            )

    def _build_actions(self):
        actions = ttk.Frame(self.root, padding=10)
        actions.grid(row=5, column=0, columnspan=2, sticky="ew")
        self.detection_button = ttk.Button(
            actions, text="Start Detection", command=self.toggle_detection
        )
        self.detection_button.grid(row=0, column=0, padx=6)
        self.test_button = ttk.Button(
            actions,
            text=f"Test Vibration ({TEST_VIBRATION_SECONDS:g} s)",
            command=self.test_vibration,
        )
        self.test_button.grid(row=0, column=1, padx=6)
        self.detection_overlay_button = ttk.Button(
            actions, text="Show Detection Areas", command=self.toggle_detection_overlay,
        )
        self.detection_overlay_button.grid(row=0, column=2, padx=6)
        ttk.Button(actions, text="Calibrate...", command=self.open_calibration).grid(
            row=0, column=3, padx=6
        )
        ttk.Button(actions, text="Quit", command=self.on_quit).grid(row=0, column=4, padx=6)

        self.raid_status_var = tk.StringVar(value="Raid status: detection not running")
        ttk.Label(actions, textvariable=self.raid_status_var).grid(
            row=1, column=0, columnspan=5, sticky="w", padx=6, pady=(8, 0)
        )
        self.inventory_status_var = tk.StringVar(value="Inventory: -")
        ttk.Label(actions, textvariable=self.inventory_status_var).grid(
            row=2, column=0, columnspan=5, sticky="w", padx=6, pady=(4, 0)
        )

    def _build_status_bar(self):
        bar = ttk.Frame(self.root, padding=(10, 4), style="StatusBar.TFrame")
        bar.grid(row=6, column=0, columnspan=2, sticky="ew")
        self.root.grid_columnconfigure(0, weight=1)
        self.connection_var = tk.StringVar(value="Not connected")
        ttk.Label(bar, textvariable=self.connection_var, style="StatusBar.TLabel").pack(
            side=tk.LEFT
        )
        ttk.Label(bar, text="|", style="StatusBar.TLabel").pack(side=tk.LEFT, padx=6)
        self.status_var = tk.StringVar(value="Ready. Connect to Intiface or start detection.")
        self.status_label = ttk.Label(
            bar, textvariable=self.status_var, style="StatusBar.TLabel"
        )
        self.status_label.pack(side=tk.LEFT)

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
        self.detection_overlay_button.configure(text="Hide Detection Areas")

    def _hide_overlay(self):
        if self.detection_overlay is not None:
            self.detection_overlay.destroy()
        self.detection_overlay = None
        self.overlay_canvas = None
        self.detection_overlay_button.configure(text="Show Detection Areas")

    def _redraw_overlay(self):
        """Draw the regions detection actually samples (Tk thread)."""
        if self.detection_overlay is None:
            return
        detector = self.detector
        width, height = detector.screen_size()
        left, top = detector.capture.origin()
        self.detection_overlay.geometry(f"{width}x{height}{left:+d}{top:+d}")
        canvas = self.overlay_canvas
        canvas.configure(width=width, height=height)
        canvas.delete("all")

        # The edges of the limb outlines detection reads, inside the box
        # that is captured for the health figure.
        health_region = detector.health_region(width, height)
        canvas.create_rectangle(*health_region, outline="#ffffff", width=1)
        for limb, polygons in detector.limb_outlines(width, height).items():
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

        inset = detector.inventory_inset(width, height)
        for tab, region in detector.inventory_tab_regions(width, height).items():
            tab_region = tarkbuzz.inset_region(region, inset)
            canvas.create_rectangle(*tab_region, outline="#ff55d8", width=2)
            canvas.create_text(
                tab_region[0] + 4, tab_region[1] + 4,
                text=f"Inventory {tab}", fill="#ff55d8", anchor="nw",
                font=("TkDefaultFont", 10, "bold"),
            )

        raid_region = detector.raid_outcome_region(width, height)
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
        width, height = self.detector.screen_size()
        key = tarkbuzz.resolution_key(width, height)

        window = tk.Toplevel(self.root)
        window.title("Calibrate Detection Areas")
        window.configure(background=DARK_THEME["window"])
        window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", self._close_calibration)
        self.calibration_window = window

        frame = ttk.Frame(window, padding=10)
        frame.grid(row=0, column=0, sticky="nsew")
        ttk.Label(
            frame,
            text=(
                f"Screen {width}x{height}. Move and resize each group until the "
                "limb outlines and boxes sit on the game's HUD.\n"
                "Saved for this resolution only. "
                "All zeros and 100% is the tuned default."
            ),
            justify=tk.LEFT,
        ).grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 8))
        for column, heading in enumerate(("Group", "Move X (px)", "Move Y (px)", "Size (%)")):
            ttk.Label(frame, text=heading).grid(row=1, column=column, sticky="w", padx=4)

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
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=4, pady=3)
            ranges = ((-limit, limit, 1), (-limit, limit, 1), (low * 100, high * 100, 0.5))
            for column, (variable, (start, end, step)) in enumerate(zip(variables, ranges), start=1):
                ttk.Spinbox(
                    frame, textvariable=variable, from_=start, to=end,
                    increment=step, width=8,
                ).grid(row=row, column=column, padx=4, pady=3)
                variable.trace_add(
                    "write", lambda *_, g=group, k=key: self._on_calibration_change(g, k)
                )
            ttk.Button(
                frame, text="Reset", command=lambda g=group: self._reset_calibration(g),
            ).grid(row=row, column=4, padx=4, pady=3)

        ttk.Button(frame, text="Close", command=self._close_calibration).grid(
            row=len(tarkbuzz.CALIBRATION_GROUPS) + 2, column=4, sticky="e", pady=(8, 0)
        )

    def _on_calibration_change(self, group, key):
        dx_var, dy_var, scale_var = self.calibration_vars[group]
        try:
            calibration = tarkbuzz.GroupCalibration.from_dict({
                "dx": int(float(dx_var.get())),
                "dy": int(float(dy_var.get())),
                "scale": float(scale_var.get()) / 100,
            })
        except ValueError:
            return  # half-typed number; wait for a valid one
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

    def _reset_calibration(self, group):
        dx_var, dy_var, scale_var = self.calibration_vars[group]
        dx_var.set("0")
        dy_var.set("0")
        scale_var.set("100")

    def _close_calibration(self):
        if self.calibration_window is not None:
            self.calibration_window.destroy()
        self.calibration_window = None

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
            focuscolor=palette["accent"],
        )
        style.configure("TFrame", background=palette["window"])
        style.configure("TLabel", background=palette["window"], foreground=palette["text"])
        style.configure(
            "TLabelframe",
            background=palette["panel"],
            foreground=palette["text"],
            bordercolor=palette["border"],
        )
        style.configure(
            "TLabelframe.Label", background=palette["panel"], foreground=palette["text"]
        )
        style.configure(
            "TButton",
            background=palette["button"],
            foreground=palette["text"],
            bordercolor=palette["border"],
            padding=(10, 5),
        )
        style.map(
            "TButton",
            background=[("pressed", palette["selection"]), ("active", palette["button_active"])],
            foreground=[("disabled", palette["muted"])],
        )
        style.configure(
            "TCheckbutton",
            background=palette["panel"],
            foreground=palette["text"],
            indicatorcolor=palette["input"],
            padding=3,
        )
        style.map(
            "TCheckbutton",
            background=[("active", palette["panel"])],
            foreground=[("disabled", palette["muted"])],
            indicatorcolor=[("selected", palette["accent"]), ("active", palette["button_active"])],
        )
        for widget in ("TEntry", "TCombobox", "TSpinbox"):
            style.configure(
                widget,
                fieldbackground=palette["input"],
                foreground=palette["text"],
                insertcolor=palette["text"],
                bordercolor=palette["border"],
                arrowcolor=palette["text"],
                background=palette["button"],
            )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", palette["input"])],
            foreground=[("readonly", palette["text"])],
        )
        self.root.option_add("*TCombobox*Listbox.background", palette["input"])
        self.root.option_add("*TCombobox*Listbox.foreground", palette["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", palette["selection"])
        style.configure(
            "Horizontal.TScale",
            background=palette["panel"],
            troughcolor=palette["input"],
            bordercolor=palette["border"],
        )
        for status, foreground in {
            "Unknown": palette["muted"],
            "Green": "#69d391",
            "Yellow": "#f2cd63",
            "Red": "#ff7474",
            "Black": "#e7eaf0",
            "Checking": "#f2cd63",
        }.items():
            style.configure(
                f"LimbStatus.{status}.TLabel",
                background=palette["panel"],
                foreground=foreground,
                font=("TkDefaultFont", 9, "bold"),
            )
        style.configure(
            "LimbStatusHeader.TLabel", background=palette["panel"], foreground=palette["muted"]
        )
        style.configure("StatusBar.TFrame", background=palette["panel"])
        style.configure("StatusBar.TLabel", background=palette["panel"], foreground=palette["muted"])
        style.configure(
            "StatusBarError.TLabel", background=palette["panel"], foreground=palette["error"]
        )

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
        return colors, self.detector.get_limb_detection_statuses()

    async def sample_limbs(self):
        """Sample limb colours off the event loop and refresh the limb labels."""
        generation = self.monitor_generation
        colors, statuses = await self.detect(self._sample_limbs_blocking)
        self.call_in_ui(self._apply_limb_status, statuses, generation)
        return colors

    def enabled_limb_levels(self, colors):
        return {
            limb: tarkbuzz.get_vibration_for_limb(limb, colors[limb])
            for limb in tarkbuzz.LIMB_KEYS
            if self.limb_enabled_state.get(limb) and limb in colors
        }

    def damaged_limb_levels(self, colors):
        """Levels for enabled limbs that are detected and not green."""
        green = tarkbuzz.DETECTED_COLOUR_RGB["green"]
        return {
            limb: level
            for limb, level in self.enabled_limb_levels(colors).items()
            if colors[limb] is not None and colors[limb] != green
        }

    def _monitor_active(self, generation):
        return self.monitoring and generation == self.monitor_generation

    async def set_all_devices(self, level, force=False, active=None):
        """Send a vibration level to every device.

        Skips devices already at that level unless force is set, so the
        monitor loop does not resend the same command every pass. With an
        active() check, stops sending as soon as it returns False.
        """
        level = float(level)
        for device in list(self.devices):
            if active is not None and not active():
                return
            key = id(device)
            if not force and self._sent_levels.get(key) == level:
                continue
            await device.run_output(DeviceOutputCommand(OutputType.VIBRATE, level))
            self._sent_levels[key] = level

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
        self.devices = devices
        current = {id(d) for d in devices}
        self._sent_levels = {k: v for k, v in self._sent_levels.items() if k in current}
        names = []
        for d in devices:
            try:
                names.append(d.name)
            except Exception:
                names.append(str(d))
        self.call_in_ui(self._show_devices, names)
        count = len(devices)
        self._set_connection(f"Connected: {count} device{'' if count == 1 else 's'}")

    def _show_devices(self, names):
        self.devices_list.delete(0, tk.END)
        for name in names:
            self.devices_list.insert(tk.END, name)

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
                count = len(self.devices)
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
        if self.monitoring:
            self.run_async(self._stop_detection())
            self._apply_status("Detection stopped.")
        else:
            self.run_async(self._start_detection())
            if self.client is None:
                self._apply_status(
                    "Detection running without a device: check the Detected "
                    "column and the detection areas in game."
                )
            else:
                self._apply_status("Detection running.")

    async def _start_detection(self):
        if self.monitoring or self._detection_starting:
            return
        self._detection_starting = True
        try:
            self.raid_started = False
            self.raid_end_outcome = None
            self.raid_vibration_until = None
            await self.detect(self.detector.reset)
            self._last_inventory_status = None
            # A new generation makes any older monitor loop exit.
            self.monitor_generation += 1
            self.monitoring = True
            self.monitor_task = asyncio.create_task(
                self.monitor_loop(self.monitor_generation)
            )
        finally:
            self._detection_starting = False
        self.call_in_ui(self._show_detection_running)

    async def _stop_detection(self):
        self.monitoring = False
        self.monitor_generation += 1
        await self.stop_all_devices()
        self.call_in_ui(self._show_detection_stopped)

    def _show_detection_running(self):
        self.detection_button.configure(text="Stop Detection")
        self.raid_status_var.set("Raid status: waiting for raid start (all health regions green)")
        self.inventory_status_var.set("Inventory: Checking")

    def _show_detection_stopped(self):
        self.detection_button.configure(text="Start Detection")
        self.raid_status_var.set("Raid status: detection not running")
        self.inventory_status_var.set("Inventory: -")
        for limb in self.limb_status_vars:
            self.limb_status_vars[limb].set("Stopped")
            self.limb_status_labels[limb].configure(style="LimbStatus.Unknown.TLabel")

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

                colors = None
                if not self.raid_started:
                    colors = await self.sample_limbs()
                    if not tarkbuzz.all_limbs_green(colors):
                        await asyncio.sleep(0.1)
                        continue

                    self.raid_started = True
                    log.info("All health regions are green; raid monitoring enabled")
                    self.set_raid_status("Raid status: in raid; monitoring")

                now = time.monotonic()
                if self.raid_end_outcome is not None:
                    colors = await self.sample_limbs()
                    # While Test Vibration runs it owns the devices; it
                    # stops them itself when it finishes.
                    testing = self.testing_vibration
                    if tarkbuzz.all_limbs_green(colors):
                        log.info("Gameplay resumed: all health regions are green")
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
                                # Only resends after a test changed the level.
                                await self.set_all_devices(1.0, active=active)
                        elif until is not None:
                            if not testing:
                                await self.set_all_devices(0.0, active=active)
                            self.raid_vibration_until = None
                            outcome_label = RAID_OUTCOME_LABELS[self.raid_end_outcome]
                            self.set_raid_status(
                                f"Raid status: {outcome_label} ({RAID_VIBRATION_SECONDS:g}-second "
                                "vibration complete); waiting for gameplay"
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
                        self.raid_vibration_until = now + RAID_VIBRATION_SECONDS
                        if not testing:
                            await self.set_all_devices(1.0, active=active)
                        status = (
                            f"Raid status: {outcome_label} "
                            f"(maximum vibration for up to {RAID_VIBRATION_SECONDS:g} seconds)"
                        )
                    else:
                        self.raid_vibration_until = None
                        if not testing:
                            await self.set_all_devices(0.0, active=active)
                        status = (
                            f"Raid status: {outcome_label}; vibration disabled, "
                            "waiting for gameplay"
                        )
                    log.info("Confirmed raid outcome: %s", outcome)
                    self.set_raid_status(status)
                    await asyncio.sleep(0.1)
                    continue

                if colors is None:
                    colors = await self.sample_limbs()

                limb_levels = self.enabled_limb_levels(colors)
                if limb_levels != last_logged_levels:
                    last_logged_levels = limb_levels
                    log.debug("Limb colours: %s", colors)
                    log.debug("Limb levels: %s", limb_levels)

                if not self.devices:
                    await asyncio.sleep(0.5)
                    continue

                if self.testing_vibration:
                    # Test Vibration owns the devices until it finishes.
                    await asyncio.sleep(0.1)
                    continue

                if self.pause_in_inventory_state and inventory_status == "In inventory":
                    await self.set_all_devices(0.0, active=active)
                elif self.dynamic_buzz_state:
                    pattern = tarkbuzz.calculate_dynamic_buzz_pattern(
                        self.damaged_limb_levels(colors)
                    )
                    if pattern:
                        await self.play_pattern(pattern, active)
                        continue
                    await self.set_all_devices(0.0, active=active)
                else:
                    await self.set_all_devices(
                        max(limb_levels.values(), default=0.0), active=active,
                    )

                await asyncio.sleep(0.1)

            except Exception as e:
                log.warning("Monitor loop error: %s", e)
                await asyncio.sleep(1)

    def test_vibration(self):
        """Vibrate for a few seconds at what the ticked limbs currently give.

        The monitor loop holds off while the test runs, so the test level is
        not overwritten, and the devices stop on their own afterwards. The
        test stops early if the client disconnects.
        """
        if not self.devices:
            self._apply_status("No devices connected. Connect a device first.", error=True)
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
        active = lambda: self.client is client  # noqa: E731

        async def run_test():
            try:
                colors = await self.sample_limbs()
                limb_levels = self.enabled_limb_levels(colors)
                log.debug("Test vibration: colours %s, levels %s", colors, limb_levels)

                if self.dynamic_buzz_state:
                    pattern = tarkbuzz.calculate_dynamic_buzz_pattern(
                        self.damaged_limb_levels(colors)
                    )
                    if pattern:
                        await self.play_pattern(pattern, active, is_test=True)
                        message = "Test: played one dynamic buzz pattern."
                    else:
                        message = "Test: no damage detected, so dynamic buzzing has nothing to play."
                else:
                    level = max(limb_levels.values(), default=0.0)
                    await self.set_all_devices(level, force=True, active=active)
                    await asyncio.sleep(TEST_VIBRATION_SECONDS)
                    await self.set_all_devices(0.0, force=True, active=active)
                    message = f"Test: vibrated at {level:.2f} for {TEST_VIBRATION_SECONDS:g} seconds."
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
    app = TarkBuzzGUI(root)
    root.protocol("WM_DELETE_WINDOW", app.on_quit)
    root.mainloop()


if __name__ == "__main__":
    main()
