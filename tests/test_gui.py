import asyncio
import json
import os
import sqlite3
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

import _support
import TarkBuzz as tb
import TarkBuzz_gui as gui
import TarkBuzz_settings as settings_store

GREEN = tb.DETECTED_COLOUR_RGB["green"]
RED = tb.DETECTED_COLOUR_RGB["red"]
YELLOW = tb.DETECTED_COLOUR_RGB["yellow"]
MAIN = threading.main_thread()


class GuiTestCase(unittest.TestCase):
    """Runs the real GUI and monitor loop against fake detection and devices."""

    def setUp(self):
        self.phase = {
            "colors": GREEN,
            "outcome": None,
            "inventory": "Not in inventory",
            "delay": 0.02,
            "foreground": True,
            "steady": False,
            "hidden_for": 0.0,
            "hue": None,
        }
        self.detect_threads = set()
        self.off_main_tk_writes = []
        self.tmp = tempfile.mkdtemp()
        self.settings_path = os.path.join(self.tmp, "TarkBuzz", "settings.json")
        self.legacy_db = os.path.join(self.tmp, "old_levels.db")

        def fake_colors():
            self.detect_threads.add(threading.current_thread().name)
            time.sleep(self.phase["delay"])
            return {limb: self.phase["colors"] for limb in tb.LIMB_KEYS}

        original_set = tk.Variable.set
        test = self

        def guarded_set(var, value):
            if threading.current_thread() is not MAIN:
                test.off_main_tk_writes.append(value)
            return original_set(var, value)

        self.detector = tb.Detector(_support.FakeCapture())
        patches = [
            mock.patch.object(settings_store, "LEGACY_DB_PATH", self.legacy_db),
            mock.patch.object(tb, "list_monitors", lambda: []),
            mock.patch.object(tk.Variable, "set", guarded_set),
            mock.patch.object(self.detector, "get_all_limb_colors", fake_colors),
            mock.patch.object(
                self.detector,
                "get_limb_detection_statuses",
                lambda: {limb: ("Green", "Green") for limb in tb.LIMB_KEYS},
            ),
            mock.patch.object(
                self.detector, "get_inventory_status", lambda: self.phase["inventory"]
            ),
            mock.patch.object(self.detector, "get_raid_outcome", lambda: self.phase["outcome"]),
            mock.patch.object(self.detector, "reset_raid_outcome_detection", lambda: None),
            mock.patch.object(self.detector, "reset", lambda: None),
            mock.patch.object(
                self.detector,
                "figure_state",
                lambda: {"steady": self.phase["steady"], "hidden_for": self.phase["hidden_for"]},
            ),
            mock.patch.object(tb, "game_in_foreground", lambda: self.phase["foreground"]),
            mock.patch.object(
                self.detector,
                "get_limb_hues",
                lambda: {limb: self.phase["hue"] for limb in tb.LIMB_KEYS},
            ),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

        self.device = _support.FakeDevice()
        _support.FakeClient.devices = {0: self.device}
        _support.FakeClient.instances = []
        _support.FakeClient.refuse_connections = False

        self.root = tk.Tk()
        self.root.withdraw()
        self.app = self.make_app()
        self.statuses = []
        self.app.raid_status_var.trace_add(
            "write", lambda *_: self.statuses.append(self.app.raid_status_var.get())
        )

    def make_app(self):
        return gui.TarkBuzzGUI(
            self.root, detector=self.detector, settings_path=self.settings_path
        )

    def tearDown(self):
        self.app.monitoring = False
        self.app.loop.call_soon_threadsafe(self.app.loop.stop)
        self.app.detection_executor.shutdown(wait=False)
        for after_id in self.root.tk.call("after", "info"):
            self.root.after_cancel(after_id)
        self.root.destroy()
        tb.set_colour_levels(gui.DEFAULT_LEVELS)

    def run_ui(self, steps, ticks, tick_ms=100):
        """Run the Tk main loop, calling steps[n] on the main thread at tick n."""

        def tick(n=0):
            if n in steps:
                steps[n]()
            if n >= ticks:
                self.root.quit()
                return
            self.root.after(tick_ms, tick, n + 1)

        self.root.after(0, tick)
        self.root.mainloop()
        self.assertEqual(self.off_main_tk_writes, [], "Tk touched off the main thread")

    def set_phase(self, **values):
        return lambda: self.phase.update(values)

    def on_loop(self, fn, *args):
        """A step that runs fn(*args) on the asyncio thread."""
        return lambda: self.app.loop.call_soon_threadsafe(fn, *args)

    def status(self):
        return self.app.status_var.get()


class MonitorTests(GuiTestCase):
    def test_raid_flow_sends_each_level_once(self):
        self.app.raid_vibration_enabled["kia"].set(True)
        skip_60s = self.on_loop(setattr, self.app, "raid_vibration_until", 0.0)
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                25: self.set_phase(outcome="kia"),
                35: skip_60s,
            },
            ticks=45,
        )
        levels = self.device.levels
        self.assertEqual(levels.count(0.75), 1, levels)
        self.assertIn(1.0, levels)
        self.assertEqual(levels[-1], 0.0)
        self.assertEqual(
            self.statuses[-1],
            "Raid status: killed in action (60-second vibration complete); "
            "waiting for gameplay",
        )

    def test_slow_detection_does_not_block_event_loop(self):
        self.phase["delay"] = 0.43
        ticks = []

        async def heartbeat():
            while self.app.monitoring or not ticks:
                ticks.append(time.monotonic())
                await asyncio.sleep(0.02)

        self.run_ui(
            {
                0: self.app.connect_client,
                2: lambda: self.app.run_async(heartbeat()),
            },
            ticks=25,
        )
        gaps = [b - a for a, b in zip(ticks, ticks[1:])]
        self.assertLess(max(gaps), 0.15)
        self.assertTrue(all(n.startswith("detection") for n in self.detect_threads))

    def test_pauses_while_in_inventory(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                18: self.set_phase(inventory="In inventory"),
                26: lambda: self.app.pause_in_inventory.set(False),
            },
            ticks=34,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75, 0.0, 0.75])

    def test_dynamic_buzzing_runs_during_monitoring(self):
        self.app.dynamic_buzz_enabled.set(True)
        self.run_ui(
            {0: self.app.connect_client, 10: self.set_phase(colors=RED)},
            ticks=30,
        )
        self.assertGreaterEqual(self.device.levels.count(0.75), 3)

    def test_dynamic_buzzing_ignores_green_even_with_green_level_set(self):
        self.app.dynamic_buzz_enabled.set(True)
        self.app.level_vars["green_limb"].set(0.5)
        self.run_ui({0: self.app.connect_client}, ticks=15)
        self.assertNotIn(0.5, self.device.levels)

    def test_dynamic_pattern_stops_when_disconnected(self):
        self.app.dynamic_buzz_enabled.set(True)
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: self.app.disconnect,
            },
            ticks=30,
        )
        client = _support.FakeClient.instances[0]
        sent_before_disconnect = client.levels_at_disconnect[0]
        self.assertEqual(len(self.device.levels), sent_before_disconnect)
        self.assertEqual(self.device.levels[-1], 0.0)

    def test_test_vibration_is_not_overwritten_by_monitor(self):
        with mock.patch.object(gui, "TEST_VIBRATION_SECONDS", 1):
            self.run_ui(
                {
                    0: self.app.connect_client,
                    10: self.set_phase(colors=RED),
                    16: self.app.test_vibration,
                    17: self.set_phase(colors=GREEN),
                },
                ticks=32,
            )
        # monitor: 0 then 0.75; test: Max (1.0) held for 1 s, then 0;
        # monitor resumes with the now-green limbs, already at 0.
        self.assertEqual(self.device.levels, [0.0, 0.75, 1.0, 0.0])
        self.assertIn("vibrated at 1.00", self.status())
        self.assertFalse(self.app.testing_vibration)

    def test_test_vibration_uses_max_even_at_full_health(self):
        self.app.max_level_var.set(0.6)
        self.app.dynamic_buzz_enabled.set(True)
        with mock.patch.object(gui, "TEST_VIBRATION_SECONDS", 1):
            self.run_ui(
                {0: self.app.connect_client, 10: self.app.test_vibration},
                ticks=24,
            )
        self.assertEqual(self.device.levels, [0.0, 0.6, 0.0])
        self.assertIn("vibrated at 0.60", self.status())

    def test_test_vibration_stops_when_detection_stops(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: self.app.test_vibration,
                18: self.app.toggle_detection,
            },
            ticks=24,
        )
        # monitor: 0 then 0.75; test: 1.0; Stop Detection: 0. The test's
        # 3 seconds are cut short and it sends nothing more.
        self.assertEqual(self.device.levels, [0.0, 0.75, 1.0, 0.0])
        self.assertFalse(self.app.testing_vibration)
        self.assertEqual(self.status(), "Test vibration stopped early.")

class DetectionWithoutDeviceTests(GuiTestCase):
    def test_limbs_say_not_running_before_start(self):
        # "Waiting" here looked as if detection were already running.
        self.assertEqual(
            {var.get() for var in self.app.limb_status_vars.values()}, {"Not running"}
        )

    def test_detection_runs_without_a_connection(self):
        self.run_ui(
            {0: self.app.toggle_detection, 8: self.set_phase(colors=RED)},
            ticks=15,
        )
        self.assertTrue(self.app.monitoring)
        self.assertIsNone(self.app.client)
        self.assertEqual(self.app.limb_status_vars["head"].get(), "Green")
        self.assertEqual(self.statuses[-1], "Raid status: in raid; monitoring")
        self.assertEqual(self.app.detection_button.cget("text"), "Stop Detection")

    def test_connecting_keeps_running_detection(self):
        tasks = []
        self.run_ui(
            {
                0: self.app.toggle_detection,
                5: lambda: tasks.append(self.app.monitor_task),
                6: self.set_phase(colors=RED),
                8: self.app.connect_client,
            },
            ticks=18,
        )
        self.assertIs(self.app.monitor_task, tasks[0])
        self.assertEqual(self.app.monitor_generation, 1)
        self.assertEqual(self.device.levels, [0.75])

    def test_stop_detection_stops_devices_but_stays_connected(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                8: self.set_phase(colors=RED),
                14: self.app.toggle_detection,
            },
            ticks=20,
        )
        self.assertEqual(self.device.levels[-1], 0.0)
        self.assertTrue(self.app.monitor_task.done())
        self.assertIsNotNone(self.app.client)
        self.assertEqual(self.app.detection_button.cget("text"), "Start Detection")
        self.assertEqual(self.app.limb_status_vars["head"].get(), "Stopped")

    def test_quick_start_then_stop_ends_stopped(self):
        def start_stop():
            self.app.toggle_detection()
            self.app.toggle_detection()

        self.run_ui({0: start_stop}, ticks=8)
        self.assertFalse(self.app.monitoring)
        self.assertFalse(self.app.detection_on)
        self.assertEqual(self.app.detection_button.cget("text"), "Start Detection")
        self.assertEqual(self.status(), "Detection stopped.")

    def test_quick_start_stop_start_ends_running_once(self):
        def start_stop_start():
            for _ in range(3):
                self.app.toggle_detection()

        self.run_ui({0: start_stop_start}, ticks=8)
        self.assertTrue(self.app.monitoring)
        self.assertTrue(self.app.detection_on)
        self.assertEqual(self.app.detection_button.cget("text"), "Stop Detection")
        self.assertFalse(self.app.monitor_task.done())

    def test_test_vibration_needs_detection_running(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                5: self.app.toggle_detection,
                8: self.app.test_vibration,
            },
            ticks=10,
        )
        self.assertIn("Start detection first", self.status())
        self.assertFalse(self.app.testing_vibration)


class RaidBuzzAndTestTests(GuiTestCase):
    def test_raid_buzz_resumes_after_test_vibration(self):
        self.app.raid_vibration_enabled["kia"].set(True)
        with mock.patch.object(gui, "TEST_VIBRATION_SECONDS", 1):
            self.run_ui(
                {
                    0: self.app.connect_client,
                    10: self.set_phase(colors=RED),
                    16: self.set_phase(outcome="kia"),
                    24: self.app.test_vibration,
                },
                ticks=45,
            )
        levels = self.device.levels
        # buzz at 1.0, test takes over (1.0, then 0), buzz comes back.
        self.assertEqual(levels[-4:], [1.0, 1.0, 0.0, 1.0], levels)

    def test_raid_buzz_end_does_not_cut_test_short(self):
        self.app.raid_vibration_enabled["kia"].set(True)
        end_buzz = self.on_loop(setattr, self.app, "raid_vibration_until", 0.0)
        with mock.patch.object(gui, "TEST_VIBRATION_SECONDS", 1):
            self.run_ui(
                {
                    0: self.app.connect_client,
                    10: self.set_phase(colors=RED),
                    16: self.set_phase(outcome="kia"),
                    24: self.app.test_vibration,
                    26: end_buzz,
                },
                ticks=45,
            )
        levels = self.device.levels
        # The test's buzz is followed only by the test's own stop.
        self.assertEqual(levels[-3:], [1.0, 1.0, 0.0], levels)


class GradientOutputTests(GuiTestCase):
    def test_level_follows_the_hue_between_colours(self):
        # Default levels: Green 0, Yellow 0.25. Hue 44 is halfway.
        self.run_ui(
            {0: self.app.connect_client, 10: self.set_phase(colors=YELLOW, hue=44)},
            ticks=18,
        )
        self.assertEqual(self.device.levels, [0.0, 0.125])

    def test_green_label_below_full_health_counts_as_damaged(self):
        self.app.limb_hues = {limb: 50 for limb in tb.LIMB_KEYS}
        colors = {limb: GREEN for limb in tb.LIMB_KEYS}
        damaged = self.app.damaged_limb_levels(colors)
        self.assertEqual(set(damaged), set(tb.LIMB_KEYS))
        self.app.limb_hues = {limb: 59 for limb in tb.LIMB_KEYS}
        self.assertEqual(self.app.damaged_limb_levels(colors), {})


class ConnectionTests(GuiTestCase):
    def test_double_disconnect_is_harmless(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                5: lambda: (self.app.disconnect(), self.app.disconnect()),
            },
            ticks=10,
        )
        self.assertEqual(self.status(), "Disconnected. Detection stopped.")
        self.assertIsNone(self.app.client)
        self.assertFalse(self.app.disconnecting)
        self.assertEqual(self.app.connection_var.get(), "Not connected")

    def test_disconnect_while_connecting_says_still_connecting(self):
        self.app.connecting = True
        self.app.disconnect()
        self.app.connecting = False
        self.assertIn("Still connecting", self.status())

    def test_second_connect_is_refused(self):
        self.run_ui(
            {0: self.app.connect_client, 5: self.app.connect_client},
            ticks=10,
        )
        self.assertEqual(len(_support.FakeClient.instances), 1)
        self.assertEqual(self.app.monitor_generation, 1)
        self.assertIn("Already connected", self.status())

    def test_connection_failure_is_shown(self):
        _support.FakeClient.refuse_connections = True
        self.run_ui({0: self.app.connect_client}, ticks=5)
        self.assertIsNone(self.app.client)
        self.assertFalse(self.app.monitoring)
        self.assertIn("Could not connect", self.status())
        self.assertEqual(
            self.app.status_label.cget("style"), "StatusBarError.TLabel"
        )
        self.assertEqual(self.app.connection_var.get(), "Not connected")

    def test_connected_shows_device_count(self):
        self.run_ui({0: self.app.connect_client}, ticks=5)
        self.assertEqual(self.app.connection_var.get(), "Connected: 1 device")
        self.assertEqual(self.app.devices_list.get(0, tk.END), ("Fake device",))

    def test_disconnect_stops_devices_and_monitor(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                18: self.app.disconnect,
            },
            ticks=28,
        )
        client = _support.FakeClient.instances[0]
        self.assertTrue(client.disconnected)
        self.assertEqual(self.device.levels[-1], 0.0)
        self.assertTrue(self.app.monitor_task.done())

    def test_reconnect_after_disconnect_runs_one_loop(self):
        tasks = []
        self.run_ui(
            {
                0: self.app.connect_client,
                4: lambda: tasks.append(self.app.monitor_task),
                5: self.app.disconnect,
                7: self.app.connect_client,
            },
            ticks=15,
        )
        self.assertEqual(len(_support.FakeClient.instances), 2)
        self.assertTrue(tasks[0].done(), "old monitor loop still running")
        self.assertIsNot(self.app.monitor_task, tasks[0])
        self.assertFalse(self.app.monitor_task.done())


class ConnectionLossTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(gui, "RECONNECT_INTERVAL_SECONDS", 0.3)
        patch.start()
        self.addCleanup(patch.stop)

    def drop(self):
        client = _support.FakeClient.instances[-1]
        return self.on_loop(client.server_dropped)

    def test_reconnects_and_resumes_output_after_server_drop(self):
        def refuse(value):
            return lambda: setattr(_support.FakeClient, "refuse_connections", value)

        self.run_ui(
            {
                0: self.app.connect_client,
                5: self.set_phase(colors=RED),
                10: lambda: self.drop()(),
                11: refuse(True),
                16: refuse(False),
            },
            ticks=25,
        )
        self.assertGreaterEqual(len(_support.FakeClient.instances), 3)  # failed tries
        self.assertIs(self.app.client, _support.FakeClient.instances[-1])
        self.assertTrue(self.app.monitoring)
        # 0 then 0.75 before the drop, and 0.75 again on the new connection.
        self.assertEqual(self.device.levels, [0.0, 0.75, 0.75])
        self.assertEqual(self.status(), "Reconnected to Intiface.")
        self.assertEqual(self.app.connection_var.get(), "Connected: 1 device")

    def test_drop_is_reported(self):
        _support.FakeClient.refuse_connections = False
        self.run_ui(
            {
                0: self.app.connect_client,
                5: lambda: self.drop()(),
                6: lambda: setattr(_support.FakeClient, "refuse_connections", True),
            },
            ticks=7,
        )
        self.assertIn("Lost connection to Intiface", self.status())
        self.assertIsNone(self.app.client)
        self.assertEqual(self.app.devices_list.size(), 0)

    def test_disconnect_stops_reconnecting(self):
        self.run_ui(
            {
                0: lambda: setattr(_support.FakeClient, "refuse_connections", False),
                1: self.app.connect_client,
                5: lambda: self.drop()(),
                6: lambda: setattr(_support.FakeClient, "refuse_connections", True),
                9: self.app.disconnect,
            },
            ticks=20,
        )
        attempts = len(_support.FakeClient.instances)
        self.assertIsNone(self.app.reconnect_task)
        self.assertFalse(self.app.monitoring)
        self.assertEqual(self.status(), "Disconnected. Detection stopped.")
        self.run_ui({}, ticks=8)
        self.assertEqual(len(_support.FakeClient.instances), attempts)

    def test_user_disconnect_does_not_trigger_reconnect(self):
        self.run_ui(
            {0: self.app.connect_client, 5: self.app.disconnect},
            ticks=12,
        )
        self.assertEqual(len(_support.FakeClient.instances), 1)
        self.assertIsNone(self.app.reconnect_task)


class ScanTests(GuiTestCase):
    def test_scan_starts_and_stops(self):
        with mock.patch.object(gui, "SCAN_SECONDS", 0.3):
            self.run_ui(
                {0: self.app.connect_client, 3: self.app.scan_devices},
                ticks=10,
            )
        self.assertEqual(_support.FakeClient.instances[0].scans, ["start", "stop"])
        self.assertEqual(self.status(), "Scan finished: 1 device connected.")
        self.assertFalse(self.app.scanning)

    def test_scan_needs_connection(self):
        self.app.scan_devices()
        self.assertIn("Connect to Intiface first", self.status())


class SettingsTests(GuiTestCase):
    def saved(self):
        self.app._save_settings_now()
        with open(self.settings_path, encoding="utf-8") as f:
            return json.load(f)

    def test_first_run_writes_defaults(self):
        self.assertEqual(self.saved(), settings_store.defaults())

    def test_every_setting_is_saved(self):
        self.app.level_vars["red_limb"].set(0.9)
        self.app.limb_enabled["left_arm"].set(False)
        self.app.dynamic_buzz_enabled.set(True)
        self.app.pause_in_inventory.set(False)
        self.app.raid_vibration_enabled["kia"].set(True)
        self.app.url_var.set("ws://127.0.0.1:9999")
        saved = self.saved()
        self.assertEqual(saved["colour_levels"]["red_limb"], 0.9)
        self.assertFalse(saved["limbs_enabled"]["left_arm"])
        self.assertTrue(saved["dynamic_buzz"])
        self.assertFalse(saved["pause_in_inventory"])
        self.assertTrue(saved["raid_vibration"]["kia"])
        self.assertEqual(saved["server_url"], "ws://127.0.0.1:9999")

    def test_new_options_are_saved_and_restored(self):
        self.app.max_level_var.set(0.6)
        self.app.raid_level_var.set(0.3)
        self.app.raid_seconds_var.set("20")
        self.app.pause_when_not_in_front.set(False)
        saved = self.saved()
        self.assertEqual(saved["max_level"], 0.6)
        self.assertEqual(saved["raid_level"], 0.3)
        self.assertEqual(saved["raid_seconds"], 20)
        self.assertFalse(saved["pause_when_game_not_in_front"])
        app = self.make_app()
        self.addCleanup(app.loop.call_soon_threadsafe, app.loop.stop)
        self.assertEqual(app.max_level_state, 0.6)
        self.assertEqual(app.raid_level_state, 0.3)
        self.assertEqual(app.raid_seconds_state, 20)
        self.assertFalse(app.pause_when_not_in_front_state)

    def test_bad_new_option_values_are_cleaned(self):
        cleaned = settings_store.clean({
            "max_level": 7,
            "raid_level": float("nan"),
            "raid_seconds": 1,
            "pause_when_game_not_in_front": "no",
        })
        self.assertEqual(cleaned["max_level"], 1.0)
        self.assertEqual(cleaned["raid_level"], 1.0)
        self.assertEqual(cleaned["raid_seconds"], 5)
        self.assertTrue(cleaned["pause_when_game_not_in_front"])

    def test_saved_settings_are_restored_on_start(self):
        self.app.level_vars["red_limb"].set(0.9)
        self.app.limb_enabled["left_arm"].set(False)
        self.app.raid_vibration_enabled["survived"].set(False)
        self.app._save_settings_now()
        app = self.make_app()
        self.addCleanup(app.loop.call_soon_threadsafe, app.loop.stop)
        self.assertEqual(app.level_vars["red_limb"].get(), 0.9)
        self.assertFalse(app.limb_enabled_state["left_arm"])
        self.assertFalse(app.raid_vibration_state["survived"])
        self.assertEqual(tb.get_vibration_for_limb("head", RED), 0.9)

    def test_changes_are_saved_automatically(self):
        self.run_ui(
            {0: lambda: self.app.limb_enabled["head"].set(False)},
            ticks=8,
        )
        with open(self.settings_path, encoding="utf-8") as f:
            self.assertFalse(json.load(f)["limbs_enabled"]["head"])

    def test_slider_changes_output_level_immediately(self):
        self.app.level_vars["red_limb"].set(0.9)
        self.assertEqual(tb.get_vibration_for_limb("head", RED), 0.9)

    def test_slider_level_is_rounded_to_what_is_shown(self):
        self.app.level_vars["red_limb"].set(0.73456)
        self.assertEqual(tb.get_colour_level("red_limb"), 0.73)

    def test_reset_restores_default_levels(self):
        self.app.level_vars["red_limb"].set(0.9)
        self.app.reset_to_default()
        self.assertEqual(tb.get_vibration_for_limb("head", RED), 0.75)
        self.assertEqual(self.saved()["colour_levels"]["red_limb"], 0.75)


class LegacyLevelsTests(GuiTestCase):
    def make_app(self):
        conn = sqlite3.connect(self.legacy_db)
        conn.execute("CREATE TABLE levels (color_name TEXT PRIMARY KEY, level REAL)")
        conn.execute("INSERT INTO levels VALUES ('red_limb', 0.5), ('purple_limb', 0.1)")
        conn.commit()
        conn.close()
        return super().make_app()

    def test_old_levels_are_carried_over(self):
        self.assertEqual(self.app.level_vars["red_limb"].get(), 0.5)
        with open(self.settings_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["colour_levels"]["red_limb"], 0.5)


class OverlayAndCalibrationTests(GuiTestCase):
    def attach_canvas(self):
        self.app.detection_overlay = mock.Mock()
        self.app.overlay_canvas = tk.Canvas(self.root)

    def test_overlay_draws_what_detection_samples(self):
        self.attach_canvas()
        self.app._redraw_overlay()
        canvas = self.app.overlay_canvas
        items = canvas.find_withtag("all")
        # Health box, its label, 8 tabs and the raid badge (shape + label
        # each), plus the outline polygons of the 7 limbs.
        outlines = self.detector.limb_outlines(3440, 1440)
        polygon_count = sum(len(polygons) for polygons in outlines.values())
        self.assertGreaterEqual(polygon_count, 7)
        self.assertEqual(len(items), 2 + (8 + 1) * 2 + polygon_count)
        self.assertEqual(
            [round(c) for c in canvas.coords(items[0])],
            list(self.detector.health_region(3440, 1440)),
        )
        head = outlines["head"][0]
        self.assertEqual(
            [round(c) for c in canvas.coords(items[1])],
            [c for point in head for c in point],
        )
        self.app.detection_overlay.geometry.assert_called_with("3440x1440+0+0")

    def test_calibration_moves_detection_and_is_saved(self):
        with mock.patch.object(self.app, "_show_overlay", self.attach_canvas):
            self.app.open_calibration()
        self.app.calibration_window.withdraw()
        before = self.detector.health_region(3440, 1440)
        dx_var, dy_var, scale_var = self.app.calibration_vars["health"]
        dx_var.set("12")
        scale_var.set("")  # half-typed: ignored until it is a number again
        self.assertEqual(self.app.settings["calibration"]["3440x1440"]["health"]["dx"], 12)
        scale_var.set("100")
        dy_var.set("-3")
        after = self.detector.health_region(3440, 1440)
        self.assertEqual(after[0], before[0] + 12)
        self.assertEqual(after[1], before[1] - 3)
        self.app._save_settings_now()
        with open(self.settings_path, encoding="utf-8") as f:
            saved = json.load(f)["calibration"]
        self.assertEqual(saved, {"3440x1440": {"health": {"dx": 12, "dy": -3, "scale": 1.0}}})

        self.app._reset_calibration("health")
        self.assertEqual(
            self.detector.health_region(3440, 1440), before
        )
        self.app._save_settings_now()
        with open(self.settings_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["calibration"], {})


    def open_calibration(self):
        patch = mock.patch.object(self.app, "_show_overlay", self.attach_canvas)
        patch.start()
        self.addCleanup(patch.stop)
        self.app.open_calibration()
        self.app.calibration_window.withdraw()

    def test_impossible_number_is_ignored(self):
        self.open_calibration()
        dx_var, _, scale_var = self.app.calibration_vars["health"]
        for text in ("inf", "-inf", "1e999", "nan"):
            dx_var.set(text)
            # Called directly too: Tk swallows errors raised in traces.
            self.app._on_calibration_change("health", "3440x1440")
        self.assertEqual(self.app.settings["calibration"], {})
        dx_var.set("0")
        scale_var.set("inf")
        self.app._on_calibration_change("health", "3440x1440")
        self.assertEqual(
            self.app.settings["calibration"]["3440x1440"]["health"]["scale"],
            tb.CALIBRATION_SCALE_RANGE[1],
        )

    def test_off_screen_group_is_warned_about(self):
        self.open_calibration()
        self.assertEqual(self.app.calibration_warning_var.get(), "")
        dx_var, _, _ = self.app.calibration_vars["health"]
        dx_var.set("-40")
        self.assertIn("Health figure", self.app.calibration_warning_var.get())
        self.assertNotIn("Raid", self.app.calibration_warning_var.get())
        dx_var.set("0")
        self.assertEqual(self.app.calibration_warning_var.get(), "")

    def test_calibration_follows_a_monitor_change(self):
        self.open_calibration()
        self.assertEqual(self.app.calibration_size, (3440, 1440))
        small = _support.FakeCapture(1920, 1080)
        monitor = tb.Monitor(0, 1, r"\\.\DISPLAY2", "Display 2", False)

        def set_monitor(_monitor):
            self.detector.capture = small

        with mock.patch.object(self.detector, "set_monitor", set_monitor):
            self.run_ui(
                {0: lambda: self.app.run_async(self.app._switch_monitor(monitor))},
                ticks=5,
            )
        self.assertIsNotNone(self.app.calibration_window)
        self.assertEqual(self.app.calibration_size, (1920, 1080))
        self.app.calibration_window.withdraw()
        self.app.calibration_vars["health"][0].set("7")
        self.assertEqual(
            self.app.settings["calibration"], {"1920x1080": {"health": {
                "dx": 7, "dy": 0, "scale": 1.0}}}
        )

    def test_overlay_reads_the_detector_on_the_detection_thread(self):
        threads = []
        original = self.detector.health_region

        def recording(*args):
            threads.append(threading.current_thread().name)
            return original(*args)

        self.attach_canvas()
        with mock.patch.object(self.detector, "health_region", recording):
            self.app._redraw_overlay()
            self.open_calibration()
        self.assertTrue(threads)
        self.assertTrue(all(name.startswith("detection") for name in threads), threads)

class DeviceOutputTests(GuiTestCase):
    def use_devices(self, *devices):
        _support.FakeClient.devices = dict(enumerate(devices))

    def test_device_that_cannot_vibrate_is_skipped(self):
        stroker = _support.FakeDevice("Stroker", vibrates=False)
        self.use_devices(stroker, self.device)
        self.run_ui(
            {0: self.app.connect_client, 10: self.set_phase(colors=RED)},
            ticks=18,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75])
        self.assertEqual(stroker.levels, [])
        self.assertEqual(
            self.app.devices_list.get(0, tk.END),
            ("Stroker (can't vibrate, ignored)", "Fake device"),
        )
        self.assertEqual(self.app.connection_var.get(), "Connected: 2 devices")

    def test_failing_device_does_not_block_the_others(self):
        broken = _support.FakeDevice("Broken", failing=True)
        self.use_devices(broken, self.device)
        self.run_ui(
            {0: self.app.connect_client, 10: self.set_phase(colors=RED)},
            ticks=18,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75])
        self.assertTrue(self.app.monitoring)

    def test_max_level_caps_every_command(self):
        self.app.max_level_var.set(0.5)
        self.app.raid_vibration_enabled["kia"].set(True)
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                18: self.set_phase(outcome="kia"),
            },
            ticks=26,
        )
        self.assertEqual(max(self.device.levels), 0.5, self.device.levels)
        self.assertEqual(self.device.levels[:2], [0.0, 0.5])

    def test_test_vibration_needs_a_device_that_can_vibrate(self):
        self.use_devices(_support.FakeDevice("Stroker", vibrates=False))
        self.run_ui({0: self.app.connect_client, 5: self.app.test_vibration}, ticks=7)
        self.assertIn("No device that can vibrate", self.status())
        self.assertFalse(self.app.testing_vibration)

    def test_output_line_shows_what_is_sent(self):
        seen = []
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: lambda: seen.append(self.app.output_status_var.get()),
                17: self.app.toggle_detection,
                # Stopping finishes on the asyncio thread; give slow
                # machines (CI) over a second before reading the line.
                30: lambda: seen.append(self.app.output_status_var.get()),
            },
            ticks=31,
        )
        self.assertEqual(seen, ["Output: Vibrating at 0.75", "Output: Off"])


class PauseTests(GuiTestCase):
    def test_pauses_when_game_is_not_in_front(self):
        seen = []
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                18: self.set_phase(foreground=False),
                24: lambda: seen.append(self.app.output_status_var.get()),
                26: self.set_phase(foreground=True),
            },
            ticks=34,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75, 0.0, 0.75])
        self.assertEqual(seen, ["Output: Paused (game isn't in front)"])

    def test_game_in_front_option_off_keeps_vibrating(self):
        self.app.pause_when_not_in_front.set(False)
        self.phase["foreground"] = False
        self.run_ui(
            {0: self.app.connect_client, 10: self.set_phase(colors=RED)},
            ticks=18,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75])

    def test_stops_once_figure_is_hidden_too_long(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                18: self.set_phase(hidden_for=gui.HIDDEN_HOLD_SECONDS),
            },
            ticks=24,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75, 0.0])

    def test_hidden_figure_in_inventory_keeps_vibrating_when_not_paused(self):
        self.app.pause_in_inventory.set(False)
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                18: self.set_phase(
                    inventory="In inventory", hidden_for=gui.HIDDEN_HOLD_SECONDS
                ),
            },
            ticks=24,
        )
        self.assertEqual(self.device.levels, [0.0, 0.75])

    def test_raid_buzz_pauses_when_game_is_not_in_front(self):
        self.app.raid_vibration_enabled["kia"].set(True)
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: self.set_phase(foreground=False),
                18: self.set_phase(outcome="kia"),
            },
            ticks=26,
        )
        self.assertNotIn(1.0, self.device.levels)
        self.assertEqual(self.device.levels[-1], 0.0)


class RaidStartTests(GuiTestCase):
    def test_raid_started_while_injured_is_monitored(self):
        self.phase["colors"] = RED
        sent_before = []
        self.run_ui(
            {
                0: self.app.connect_client,
                6: lambda: sent_before.append(list(self.device.levels)),
                7: self.set_phase(steady=True),
            },
            ticks=14,
        )
        self.assertEqual(sent_before, [[]])
        self.assertEqual(self.device.levels, [0.75])
        self.assertIn("Raid status: in raid; monitoring", self.statuses)

    def test_raid_outcome_ends_once_figure_is_steady_again(self):
        self.app.raid_vibration_enabled["kia"].set(True)
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: self.set_phase(outcome="kia"),
                24: self.set_phase(outcome=None, steady=True),
            },
            ticks=32,
        )
        self.assertEqual(self.statuses[-1], "Raid status: monitoring")
        self.assertEqual(self.device.levels[-2:], [0.0, 0.75], self.device.levels)

    def test_raid_buzz_uses_its_level_and_length(self):
        self.app.raid_vibration_enabled["kia"].set(True)
        self.app.raid_level_var.set(0.4)
        self.app.raid_seconds_var.set("5")
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: self.set_phase(outcome="kia"),
            },
            ticks=24,
        )
        self.assertEqual(self.app.raid_seconds_state, 5)
        self.assertIn(0.4, self.device.levels)
        self.assertNotIn(1.0, self.device.levels)
        self.assertIn(
            "Raid status: killed in action (vibration for up to 5 seconds)", self.statuses
        )

    def test_raid_seconds_box_ignores_half_typed_text(self):
        self.app.raid_seconds_var.set("")
        self.assertEqual(self.app.raid_seconds_state, 60)
        self.app.raid_seconds_var.set("9999")
        self.assertEqual(self.app.raid_seconds_state, 300)


class PanicTests(GuiTestCase):
    def test_panic_stops_vibration_and_detection_but_stays_connected(self):
        self.run_ui(
            {
                0: self.app.connect_client,
                10: self.set_phase(colors=RED),
                16: self.app.panic_stop,
            },
            ticks=22,
        )
        self.assertEqual(self.device.levels[-1], 0.0)
        self.assertFalse(self.app.monitoring)
        self.assertIsNotNone(self.app.client)
        self.assertIn("Panic stop", self.status())
        self.assertEqual(self.app.detection_button.cget("text"), "Start Detection")

    def test_hotkey_taken_by_another_program_is_reported(self):
        class TakenHotkey:
            def __init__(self, *args):
                pass

            def start(self):
                return False

            def stop(self):
                pass

        with mock.patch.object(gui, "GlobalHotkey", TakenHotkey):
            self.app.start_panic_hotkey()
        self.assertIn("is taken by another program", self.status())

    def test_hotkey_press_runs_panic_stop_on_the_ui_thread(self):
        captured = {}

        class RecordingHotkey:
            def __init__(self, modifiers, key, callback):
                captured["keys"] = (modifiers, key)
                captured["callback"] = callback

            def start(self):
                return True

        with mock.patch.object(gui, "GlobalHotkey", RecordingHotkey):
            self.app.start_panic_hotkey()
        self.assertEqual(captured["keys"], gui.PANIC_HOTKEY)
        pressed = threading.Thread(target=captured["callback"])
        self.run_ui(
            {0: self.app.toggle_detection, 5: pressed.start},
            ticks=10,
        )
        self.assertFalse(self.app.monitoring)
        self.assertIn("Panic stop", self.status())


class BusyDetectionThreadTests(GuiTestCase):
    def test_overlay_and_calibration_survive_a_busy_detection_thread(self):
        self.app.detection_overlay = mock.Mock()
        self.app.overlay_canvas = tk.Canvas(self.root)
        with mock.patch.object(gui, "DETECT_NOW_TIMEOUT_SECONDS", 0.1):
            self.app.detection_executor.submit(time.sleep, 0.6)
            self.app._redraw_overlay()  # must not raise
            self.assertIn("not responding", self.status())
            with mock.patch.object(self.app, "_show_overlay", lambda: None):
                self.app.open_calibration()
        self.assertIsNone(self.app.calibration_window)


class MonitorChoiceTests(GuiTestCase):
    def test_missing_saved_monitor_falls_back_to_primary(self):
        settings = settings_store.defaults()
        settings["monitor"] = r"\\.\DISPLAY9"
        settings_store.save(settings, self.settings_path)
        primary = tb.Monitor(0, 0, r"\\.\DISPLAY1", "Display 1 (primary)", True)
        other = tb.Monitor(0, 1, r"\\.\DISPLAY2", "Display 2", False)
        with mock.patch.object(tb, "list_monitors", lambda: [other, primary]):
            app = self.make_app()
        self.addCleanup(app.loop.call_soon_threadsafe, app.loop.stop)
        self.assertEqual(app.monitor_box.current(), 1)
        self.assertIn("was not found", app.status_var.get())


if __name__ == "__main__":
    unittest.main()
