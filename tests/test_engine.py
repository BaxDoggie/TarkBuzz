import unittest
from unittest import mock

import cv2
import numpy as np

import _support  # noqa: F401  (must come before TarkBuzz)
import TarkBuzz as tb

CAMERAS_CREATED_AT_IMPORT = list(_support.camera_creations)

REF = (tb.Reference_screen_width, tb.Reference_screen_height)
RESOLUTIONS = [(2560, 1440), (1920, 1080), (1600, 900), (1366, 768), (1280, 720)]


def all_regions():
    regions = [region for region, _ in tb.CV_LIMB_REGIONS.values()]
    regions += list(tb.INVENTORY_TAB_REGIONS.values())
    regions.append(tb.RAID_OUTCOME_REGION)
    return regions


class FakeClock:
    """Replaces time.monotonic/sleep in TarkBuzz so tests run instantly."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def install(self, test):
        patch = mock.patch.object(
            tb, "time", mock.Mock(monotonic=self.monotonic, sleep=self.sleep)
        )
        patch.start()
        test.addCleanup(patch.stop)


class ScalingTests(unittest.TestCase):
    """Scaling must match the detection test bench: width and height are
    scaled separately from the 3440x1440 reference, truncating to ints."""

    def test_reference_resolution_is_unchanged(self):
        for region in all_regions():
            self.assertEqual(tb.scale_region(region, *REF), region)

    def test_width_and_height_scale_separately(self):
        self.assertEqual(
            tb.scale_region((3440, 1440, 1720, 720), 1920, 1080),
            (1920, 1080, 960, 540),
        )

    def test_matches_test_bench_formula_at_other_resolutions(self):
        for width, height in [(2560, 1440), (1920, 1080), (3840, 2160), (1920, 1200)]:
            for left, top, right, bottom in all_regions():
                expected = (
                    int(left * width / 3440),
                    int(top * height / 1440),
                    int(right * width / 3440),
                    int(bottom * height / 1440),
                )
                self.assertEqual(
                    tb.scale_region((left, top, right, bottom), width, height),
                    expected,
                )


class InsetTests(unittest.TestCase):
    def test_reference_resolution_keeps_original_inset(self):
        self.assertEqual(tb.detection_inset(*REF), tb.DETECTION_INSET)
        for region in all_regions():
            left, top, right, bottom = region
            inset = tb.DETECTION_INSET
            self.assertEqual(
                tb.inset_region(region, tb.detection_inset(*REF)),
                (left + inset, top + inset, right - inset, bottom - inset),
            )

    def test_sample_regions_never_collapse_on_small_screens(self):
        for width, height in RESOLUTIONS:
            inset = tb.detection_inset(width, height)
            for region in all_regions():
                left, top, right, bottom = tb.inset_region(
                    tb.scale_region(region, width, height), inset
                )
                self.assertGreater(right - left, 0, (width, height, region))
                self.assertGreater(bottom - top, 0, (width, height, region))

    def test_inset_region_leaves_at_least_one_pixel(self):
        self.assertEqual(tb.inset_region((10, 10, 13, 20), 4), (11, 14, 12, 16))
        self.assertEqual(tb.inset_region((10, 10, 11, 11), 4), (10, 10, 11, 11))

    def test_limb_capture_works_at_small_resolutions(self):
        for width, height in RESOLUTIONS:
            detector = tb.Detector(_support.FakeCapture(width, height))
            for limb in tb.CV_LIMB_REGIONS:
                sample = detector.capture_limb_sample(limb)
                self.assertGreater(sample.size, 0, (width, height, limb))


class DetectorRegionTests(unittest.TestCase):
    """With no calibration the Detector samples exactly the tuned regions."""

    def test_default_regions_match_scaled_regions(self):
        for width, height in [REF] + RESOLUTIONS:
            detector = tb.Detector(_support.FakeCapture(width, height))
            inset = tb.detection_inset(width, height)
            for limb, (region, angle) in tb.CV_LIMB_REGIONS.items():
                self.assertEqual(
                    detector.limb_sample_region(limb, width, height),
                    (tb.inset_region(tb.scale_region(region, width, height), inset), angle),
                )
            self.assertEqual(
                detector.inventory_tab_regions(width, height),
                {
                    name: tb.scale_region(region, width, height)
                    for name, region in tb.INVENTORY_TAB_REGIONS.items()
                },
            )
            self.assertEqual(detector.inventory_inset(width, height), inset)
            self.assertEqual(
                detector.raid_outcome_region(width, height),
                tb.inset_region(tb.scale_region(tb.RAID_OUTCOME_REGION, width, height), inset),
            )


class CalibrationTests(unittest.TestCase):
    def test_identity_returns_regions_unchanged(self):
        regions = [(1, 2, 3, 4), (5, 6, 7, 8)]
        self.assertEqual(tb.calibrate_regions(regions, tb.GroupCalibration()), regions)

    def test_offset_moves_every_region(self):
        regions = [(10, 10, 20, 20), (30, 10, 40, 20)]
        moved = tb.calibrate_regions(regions, tb.GroupCalibration(dx=5, dy=-3))
        self.assertEqual(moved, [(15, 7, 25, 17), (35, 7, 45, 17)])

    def test_scale_resizes_around_group_centre(self):
        # Group spans 0..40 x 0..20, centre (20, 10).
        regions = [(0, 0, 20, 20), (20, 0, 40, 20)]
        scaled = tb.calibrate_regions(regions, tb.GroupCalibration(scale=0.5))
        self.assertEqual(scaled, [(10, 5, 20, 15), (20, 5, 30, 15)])

    def test_from_dict_clamps_values(self):
        calibration = tb.GroupCalibration.from_dict({"dx": 99999, "dy": -99999, "scale": 9})
        self.assertEqual(calibration.dx, tb.CALIBRATION_OFFSET_LIMIT)
        self.assertEqual(calibration.dy, -tb.CALIBRATION_OFFSET_LIMIT)
        self.assertEqual(calibration.scale, tb.CALIBRATION_SCALE_RANGE[1])

    def test_calibration_applies_only_to_its_group_and_resolution(self):
        detector = tb.Detector(_support.FakeCapture(1920, 1080))
        detector.set_calibrations({"1920x1080": {"health": tb.GroupCalibration(dx=10)}})
        moved, _ = detector.limb_sample_region("head", 1920, 1080)
        plain, _ = tb.Detector(_support.FakeCapture()).limb_sample_region("head", 1920, 1080)
        self.assertEqual(moved[0], plain[0] + 10)
        # Other groups and other resolutions are untouched.
        self.assertEqual(
            detector.raid_outcome_region(1920, 1080),
            tb.Detector(_support.FakeCapture()).raid_outcome_region(1920, 1080),
        )
        self.assertEqual(
            detector.limb_sample_region("head", 2560, 1440),
            tb.Detector(_support.FakeCapture()).limb_sample_region("head", 2560, 1440),
        )

    def test_calibrated_capture_reads_moved_region(self):
        clock = FakeClock()
        clock.install(self)
        capture = _support.FakeCapture()
        detector = tb.Detector(capture)
        detector.set_calibrations({"3440x1440": {"raid": tb.GroupCalibration(dy=50)}})
        detector.get_raid_outcome()
        expected = tb.inset_region(
            tuple(v + (50 if i % 2 else 0) for i, v in enumerate(tb.RAID_OUTCOME_REGION)),
            tb.DETECTION_INSET,
        )
        self.assertEqual(capture.regions[-1], expected)


def paint_screen(colours, width=3440, height=1440):
    """Paint each limb's rotated region in a BGR colour, like the game HUD."""
    screen = np.full((height, width, 3), 30, dtype=np.uint8)
    for limb, (region, angle) in tb.CV_LIMB_REGIONS.items():
        points = tb._rotated_region_points(tb.scale_region(region, width, height), angle)
        cv2.fillPoly(screen, [np.array(points, dtype=np.int32)], colours[limb])
    return screen


class DetectionTests(unittest.TestCase):
    def setUp(self):
        FakeClock().install(self)

    def test_limb_colours_are_debounced_then_reported(self):
        bgr = {"green": (40, 200, 40), "red": (30, 30, 220)}
        colours = {limb: bgr["green"] for limb in tb.CV_LIMB_REGIONS}
        colours["left_leg"] = bgr["red"]
        capture = _support.FakeCapture(screen=paint_screen(colours))
        detector = tb.Detector(capture)

        first = detector.get_all_limb_colors()
        self.assertEqual(set(first.values()), {None})  # one sample is not enough
        tb.time.monotonic = lambda: 2000.0
        second = detector.get_all_limb_colors()
        self.assertEqual(second["left_leg"], tb.DETECTED_COLOUR_RGB["red"])
        self.assertEqual(second["head"], tb.DETECTED_COLOUR_RGB["green"])
        self.assertFalse(tb.all_limbs_green(second))
        self.assertEqual(detector.get_limb_detection_statuses()["left_leg"], ("Red", "Red"))

    def test_reset_clears_all_state(self):
        detector = tb.Detector(_support.FakeCapture())
        detector.get_all_limb_colors()
        detector.get_inventory_status()
        detector.reset()
        self.assertEqual(
            set(detector.get_limb_detection_statuses().values()), {("Waiting", "Unknown")}
        )


class MonitorTests(unittest.TestCase):
    def test_primary_monitor_uses_primary_capture(self):
        primary = tb.Monitor(0, 0, r"\\.\DISPLAY1", "Display 1", primary=True)
        self.assertIsNone(tb.ScreenCapture(primary).monitor)

    def test_set_monitor_releases_old_capture_and_resets(self):
        old_capture = _support.FakeCapture()
        detector = tb.Detector(old_capture)
        detector.get_all_limb_colors()
        detector.set_monitor(None)
        self.assertTrue(old_capture.released)
        self.assertIsInstance(detector.capture, tb.ScreenCapture)
        self.assertEqual(
            set(detector.get_limb_detection_statuses().values()), {("Waiting", "Unknown")}
        )

    def test_secondary_monitor_creates_camera_for_its_output(self):
        secondary = tb.Monitor(0, 1, r"\\.\DISPLAY2", "Display 2", primary=False)
        _support.camera_creations.clear()
        tb.ScreenCapture(secondary).camera()
        self.assertEqual(
            _support.camera_creations,
            [{"device_idx": 0, "output_idx": 1, "output_color": "BGR"}],
        )
        _support.camera_creations.clear()

    def test_list_monitors_without_dxcam_factory_is_empty(self):
        with self.assertLogs("tarkbuzz", "WARNING"):
            self.assertEqual(tb.list_monitors(), [])


class ImportTests(unittest.TestCase):
    def test_import_does_not_open_screen_capture(self):
        self.assertEqual(CAMERAS_CREATED_AT_IMPORT, [])

    def test_detector_opens_capture_only_when_sampling(self):
        _support.camera_creations.clear()
        tb.Detector()
        self.assertEqual(_support.camera_creations, [])


class LevelTests(unittest.TestCase):
    def tearDown(self):
        tb.set_colour_levels(tb.DEFAULT_COLOUR_LEVELS)

    def test_levels_follow_set_colour_levels(self):
        red = tb.DETECTED_COLOUR_RGB["red"]
        tb.set_colour_levels({"red_limb": 0.4})
        self.assertEqual(tb.get_vibration_for_limb("head", red), 0.4)

    def test_levels_are_clamped(self):
        tb.set_colour_levels({"black_limb": 3})
        self.assertEqual(tb.get_colour_level("black_limb"), 1.0)

    def test_unknown_level_key_raises_and_changes_nothing(self):
        with self.assertRaises(ValueError):
            tb.set_colour_levels({"red_limb": 0.1, "orange_limb": 0.5})
        self.assertEqual(tb.get_colour_level("red_limb"), 0.75)

    def test_unknown_colour_is_no_vibration(self):
        self.assertEqual(tb.get_vibration_for_limb("head", None), 0.0)


class DynamicPatternTests(unittest.TestCase):
    def test_no_damage_gives_empty_pattern(self):
        self.assertEqual(tb.calculate_dynamic_buzz_pattern({}), [])

    def test_pattern_pulses_at_worst_level(self):
        pattern = tb.calculate_dynamic_buzz_pattern({"head": 0.75, "thorax": 0.25})
        self.assertEqual({level for level, _ in pattern}, {0.75, 0.0})


class FakeCamera:
    """Returns queued frames, then None (as dxcam does for a still screen)."""

    def __init__(self, frames=()):
        self.frames = list(frames)
        self.regions = []

    def grab(self, region):
        self.regions.append(region)
        return self.frames.pop(0) if self.frames else None

    def release(self):
        pass


def capture_with(camera):
    capture = tb.ScreenCapture()
    capture._camera = camera
    return capture


class GrabTests(unittest.TestCase):
    def test_still_screen_reuses_last_frame_for_that_region(self):
        frame = np.full((4, 4, 3), 7, dtype=np.uint8)
        capture = capture_with(FakeCamera([frame]))
        first = capture.grab((0, 0, 4, 4))
        second = capture.grab((0, 0, 4, 4))
        self.assertIs(first, frame)
        np.testing.assert_array_equal(second, frame)
        self.assertIsNot(second, frame)  # a copy, safe to modify

    def test_cache_is_kept_per_region_across_interleaved_grabs(self):
        a = np.full((2, 2, 3), 1, dtype=np.uint8)
        b = np.full((2, 2, 3), 2, dtype=np.uint8)
        capture = capture_with(FakeCamera([a, b]))
        capture.grab((0, 0, 2, 2))
        capture.grab((10, 10, 12, 12))
        again_a = capture.grab((0, 0, 2, 2))
        np.testing.assert_array_equal(again_a, a)

    def test_region_never_captured_gives_none(self):
        self.assertIsNone(capture_with(FakeCamera()).grab((0, 0, 2, 2)))

    def test_release_drops_cache(self):
        capture = capture_with(FakeCamera([np.zeros((2, 2, 3), dtype=np.uint8)]))
        capture.grab((0, 0, 2, 2))
        capture.release()
        capture._camera = FakeCamera()
        self.assertIsNone(capture.grab((0, 0, 2, 2)))

    def test_all_detectors_capture_through_the_capture(self):
        capture = _support.FakeCapture()
        detector = tb.Detector(capture)
        detector.get_raid_outcome()
        detector.get_inventory_status()
        detector.capture_limb_sample("head")
        self.assertEqual(len(capture.regions), 3)


if __name__ == "__main__":
    unittest.main()
