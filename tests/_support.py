"""Shared test setup: stub out screen capture and Buttplug before import.

Import this module before TarkBuzz or TarkBuzz_gui in every test module.
"""
import os
import sys
import types

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

camera_creations = []


class DeviceOutputCommand:
    def __init__(self, output_type, level):
        self.output_type = output_type
        self.level = level


class FakeDevice:
    """Records every vibration level it is sent.

    Like a real Buttplug device, one without a vibrator (vibrates=False)
    raises on a VIBRATE command. failing=True makes every command fail, as
    when a device drops out mid-command.
    """

    def __init__(self, name="Fake device", vibrates=True, failing=False):
        self.name = name
        self.vibrates = vibrates
        self.failing = failing
        self.levels = []

    def has_output(self, output_type):
        return self.vibrates and output_type == "vibrate"

    async def run_output(self, command):
        if not self.has_output(command.output_type):
            raise RuntimeError(f"{self.name} has no {command.output_type} features")
        if self.failing:
            raise ConnectionError(f"{self.name} stopped responding")
        self.levels.append(command.level)


class FakeClient:
    """Stands in for ButtplugClient; tests set FakeClient.devices first.

    Set FakeClient.refuse_connections to make connect() fail, as it does
    when Intiface isn't running.
    """

    devices = {}
    instances = []
    refuse_connections = False

    def __init__(self, name):
        self.devices = dict(FakeClient.devices)
        self.connected_to = None
        self.disconnected = False
        self.scans = []
        self.on_device_added = None
        self.on_device_removed = None
        self.on_server_disconnect = None
        FakeClient.instances.append(self)

    async def connect(self, url):
        if FakeClient.refuse_connections:
            raise ConnectionRefusedError(f"Failed to connect to {url}")
        self.connected_to = url

    async def disconnect(self):
        self.disconnected = True
        self.levels_at_disconnect = {
            key: len(device.levels) for key, device in self.devices.items()
        }

    async def start_scanning(self):
        self.scans.append("start")

    async def stop_scanning(self):
        self.scans.append("stop")

    def server_dropped(self):
        """Simulate Intiface closing the connection (call on the event loop)."""
        self.devices = {}
        self.on_server_disconnect()


class FakeCapture:
    """A ScreenCapture that crops from an in-memory screen image."""

    def __init__(self, width=3440, height=1440, screen=None):
        self.width = width
        self.height = height
        self.screen = (
            screen if screen is not None
            else np.zeros((height, width, 3), dtype=np.uint8)
        )
        self.regions = []
        self.released = False

    def resolution(self):
        return self.width, self.height

    def origin(self):
        return 0, 0

    def grab(self, region):
        self.regions.append(tuple(region))
        left, top, right, bottom = region
        return self.screen[top:bottom, left:right].copy()

    def release(self):
        self.released = True


if "TarkBuzz" not in sys.modules:
    dxcam = types.ModuleType("dxcam")

    def _create(**kwargs):
        camera_creations.append(kwargs)
        return None

    dxcam.create = _create
    buttplug = types.ModuleType("buttplug")
    buttplug.DeviceOutputCommand = DeviceOutputCommand
    buttplug.OutputType = types.SimpleNamespace(VIBRATE="vibrate")
    buttplug_client = types.ModuleType("buttplug.client")
    buttplug_client.ButtplugClient = FakeClient
    buttplug.client = buttplug_client
    sys.modules["dxcam"] = dxcam
    sys.modules["buttplug"] = buttplug
    sys.modules["buttplug.client"] = buttplug_client

# Keep status-bar messages that the app logs out of the test output.
import logging  # noqa: E402

logging.getLogger("tarkbuzz").addHandler(logging.NullHandler())
logging.getLogger("tarkbuzz").propagate = False
