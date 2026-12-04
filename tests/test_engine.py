import os
import unittest
from unittest import mock

import cv2
import numpy as np

import _support  # noqa: F401  (must come before TarkBuzz)
import TarkBuzz as tb

CAMERAS_CREATED_AT_IMPORT = list(_support.camera_creations)

REF = (tb.REFERENCE_SCREEN_WIDTH, tb.REFERENCE_SCREEN_HEIGHT)
RESOLUTIONS = [(2560, 1440), (1920, 1080), (1600, 900), (1366, 768), (1280, 720)]


FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def all_regions():
    regions = [tb.HEALTH_FIGURE_REGION]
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
    """The game's UI keeps its shape on every screen: sizes scale by
    ui_scale() in both directions. The health figure is anchored to the
    top-left corner; the tab bar and raid badge to the middle of the screen."""

    def test_reference_resolution_is_unchanged(self):
        self.assertEqual(tb.ui_scale(*REF), 1.0)
        for anchor in (("start", "start"), ("centre", "start"), ("centre", "centre")):
            for region in all_regions():
                self.assertEqual(tb.scale_region(region, *REF, anchor), region)

    def test_ui_scale_follows_the_16_9_area(self):
        self.assertEqual(tb.ui_scale(2560, 1440), 1.0)
        self.assertEqual(tb.ui_scale(5120, 1440), 1.0)  # super-ultrawide
        self.assertEqual(tb.ui_scale(1920, 1080), 0.75)
        self.assertEqual(tb.ui_scale(3840, 2160), 1.5)
        self.assertEqual(tb.ui_scale(1920, 1200), 0.75)  # 16:10: width-limited
        self.assertEqual(tb.ui_scale(1280, 1024), 0.5)  # 5:4: width-limited

    def test_regions_keep_their_shape(self):
        for width, height in RESOLUTIONS + [(1920, 1200), (1280, 1024), (5120, 1440)]:
            scale = tb.ui_scale(width, height)
            detector = tb.Detector(_support.FakeCapture(width, height))
            regions = [(tb.HEALTH_FIGURE_REGION, detector.health_region(width, height))]
            regions += [
                (tb.INVENTORY_TAB_REGIONS[name], region)
                for name, region in detector.inventory_tab_regions(width, height).items()
            ]
            for (l, t, r, b), (sl, st, sr, sb) in regions:
                self.assertAlmostEqual(sr - sl, (r - l) * scale, delta=1, msg=(width, height))
                self.assertAlmostEqual(sb - st, (b - t) * scale, delta=1, msg=(width, height))

    def test_16_9_at_1440p_is_the_reference_without_the_side_margins(self):
        detector = tb.Detector(_support.FakeCapture(2560, 1440))
        # The HUD sits in the corner: the same pixels as at 3440x1440.
        self.assertEqual(detector.health_region(2560, 1440), tb.HEALTH_FIGURE_REGION)
        # Centred UI moves left by the 440 px margin a 3440 screen has.
        for name, (l, t, r, b) in detector.inventory_tab_regions(2560, 1440).items():
            self.assertEqual((l, t, r, b), tuple(
                v - (440 if i % 2 == 0 else 0)
                for i, v in enumerate(tb.INVENTORY_TAB_REGIONS[name])
            ))

    def test_wider_screens_move_centred_ui_to_the_middle(self):
        detector = tb.Detector(_support.FakeCapture(5120, 1440))
        self.assertEqual(detector.health_region(5120, 1440), tb.HEALTH_FIGURE_REGION)
        l, t, r, b = tb.INVENTORY_TAB_REGIONS["OVERALL"]
        self.assertEqual(
            detector.inventory_tab_regions(5120, 1440)["OVERALL"], (l + 840, t, r + 840, b)
        )

    def test_every_region_is_on_screen_at_common_resolutions(self):
        for width, height in RESOLUTIONS + [
            REF, (3840, 2160), (1920, 1200), (1680, 1050), (1280, 1024),
            (2560, 1080), (5120, 1440),
        ]:
            detector = tb.Detector(_support.FakeCapture(width, height))
            self.assertEqual(detector.groups_off_screen(width, height), [], (width, height))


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
        for width, height in RESOLUTIONS + [(1280, 1024)]:
            detector = tb.Detector(_support.FakeCapture(width, height))
            inset = detector.inventory_inset(width, height)
            regions = [
                tb.inset_region(region, inset)
                for region in detector.inventory_tab_regions(width, height).values()
            ]
            regions.append(detector.raid_outcome_region(width, height))
            for left, top, right, bottom in regions:
                self.assertGreater(right - left, 0, (width, height))
                self.assertGreater(bottom - top, 0, (width, height))

    def test_inset_region_leaves_at_least_one_pixel(self):
        self.assertEqual(tb.inset_region((10, 10, 13, 20), 4), (11, 14, 12, 16))
        self.assertEqual(tb.inset_region((10, 10, 11, 11), 4), (10, 10, 11, 11))

    def test_health_mask_fits_capture_at_small_resolutions(self):
        for width, height in RESOLUTIONS:
            detector = tb.Detector(_support.FakeCapture(width, height))
            frame, mask = detector.capture_health_figure()
            self.assertEqual(frame.shape[:2], mask.shape, (width, height))
            for index in range(1, len(tb.LIMB_KEYS) + 1):
                self.assertTrue((mask == index).any(), (width, height, index))


class DetectorRegionTests(unittest.TestCase):
    """With no calibration the Detector samples exactly the tuned regions."""

    def test_default_regions_match_scaled_regions(self):
        for width, height in [REF] + RESOLUTIONS:
            detector = tb.Detector(_support.FakeCapture(width, height))
            inset = tb.detection_inset(width, height)
            self.assertEqual(
                detector.health_region(width, height),
                tb.scale_region(tb.HEALTH_FIGURE_REGION, width, height, tb.HEALTH_ANCHOR),
            )
            self.assertEqual(
                detector.inventory_tab_regions(width, height),
                {
                    name: tb.scale_region(region, width, height, tb.INVENTORY_ANCHOR)
                    for name, region in tb.INVENTORY_TAB_REGIONS.items()
                },
            )
            self.assertEqual(detector.inventory_inset(width, height), inset)
            self.assertEqual(
                detector.raid_outcome_region(width, height),
                tb.inset_region(
                    tb.scale_region(
                        tb.RAID_OUTCOME_REGION, width, height, tb.RAID_OUTCOME_ANCHOR
                    ),
                    inset,
                ),
            )

    def test_reference_regions_are_exactly_as_tuned(self):
        detector = tb.Detector(_support.FakeCapture())
        self.assertEqual(detector.health_region(*REF), tb.HEALTH_FIGURE_REGION)
        self.assertEqual(
            detector.inventory_tab_regions(*REF), dict(tb.INVENTORY_TAB_REGIONS)
        )
        self.assertEqual(
            detector.raid_outcome_region(*REF),
            tb.inset_region(tb.RAID_OUTCOME_REGION, tb.DETECTION_INSET),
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
        moved = detector.health_region(1920, 1080)
        plain = tb.Detector(_support.FakeCapture()).health_region(1920, 1080)
        self.assertEqual(moved[0], plain[0] + 10)
        # Other groups and other resolutions are untouched.
        self.assertEqual(
            detector.raid_outcome_region(1920, 1080),
            tb.Detector(_support.FakeCapture()).raid_outcome_region(1920, 1080),
        )
        self.assertEqual(
            detector.health_region(2560, 1440),
            tb.Detector(_support.FakeCapture()).health_region(2560, 1440),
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


BGR = {
    "green": (40, 200, 40),
    "yellow": (30, 200, 230),
    "red": (30, 30, 220),
    "black": (5, 5, 5),
}


def paint_screen(colours, width=3440, height=1440, background=(30, 30, 30)):
    """Draw each limb's outline in a BGR colour, like the game HUD."""
    screen = np.full((height, width, 3), background, dtype=np.uint8)
    detector = tb.Detector(_support.FakeCapture(width, height))
    (left, top, right, bottom), mask = detector.health_mask(width, height)
    figure = screen[top:bottom, left:right]
    for index, limb in enumerate(tb.LIMB_KEYS, start=1):
        figure[mask == index] = colours[limb]
    return screen


def fixture(name):
    image = cv2.imread(os.path.join(FIXTURES, f"health_{name}.png"))
    assert image is not None, name
    return image


class RealScreenTests(unittest.TestCase):
    """Crops recorded in game (see tests/fixtures/README.md)."""

    def classify(self, name):
        return tb.classify_health_figure(fixture(name), tb.health_outline_mask())

    def assert_colours(self, name, expected):
        visible, colours = self.classify(name)
        self.assertTrue(visible, name)
        self.assertEqual(colours, expected, name)

    def test_healthy_reads_green_on_any_background(self):
        # The old box sampling read the thorax as black over a dark scene.
        for name in ("healthy_dark", "healthy_bright", "sky_not_inventory"):
            self.assert_colours(name, {limb: "green" for limb in tb.LIMB_KEYS})

    def test_light_damage_reads_the_same_on_any_background(self):
        # Hue follows limb health, not the background: the same light damage
        # over a white sky and over black (figure faded) reads the same.
        # Limbs showing green stay green until clearly past the cut-off;
        # the head (hue 38-40) is clearly yellow.
        showing = {limb: "green" for limb in tb.LIMB_KEYS}
        expected = dict(showing, head="yellow")
        for name in ("light_damage_bright", "light_damage_faded"):
            visible, colours = tb.classify_health_figure(
                fixture(name), tb.health_outline_mask(), showing
            )
            self.assertTrue(visible, name)
            self.assertEqual(colours, expected, name)

    def test_destroyed_arm_reads_black_on_a_bright_background(self):
        expected = {limb: "yellow" for limb in tb.LIMB_KEYS}
        expected["right_arm"] = "black"
        self.assert_colours("damaged_black_arm_bright", expected)

    def test_red_head(self):
        expected = {limb: "yellow" for limb in tb.LIMB_KEYS}
        expected["head"] = "red"
        expected["right_arm"] = "black"
        self.assert_colours("damaged_red_head", expected)

    def test_hidden_figure_is_not_read_as_black(self):
        # The old box sampling read every limb as black here (maximum vibration).
        for name in ("hidden_inventory", "hidden_death"):
            self.assertEqual(self.classify(name), (False, {}), name)

    def test_coloured_wall_is_not_trusted(self):
        # The outline doesn't stand out from the wall, so nothing is updated.
        self.assertEqual(self.classify("pink_wall"), (False, {}))

    def test_lightly_damaged_olive_limbs_read_yellow(self):
        # Hue 37-38, which flickered between green and yellow at the old
        # cut-off of 36.
        expected = {limb: "yellow" for limb in tb.LIMB_KEYS}
        expected["thorax"] = "red"
        expected["right_arm"] = "black"
        self.assert_colours("damaged_olive", expected)
        # Also when the limbs were showing green before.
        visible, colours = tb.classify_health_figure(
            fixture("damaged_olive"), tb.health_outline_mask(),
            {limb: "green" for limb in tb.LIMB_KEYS},
        )
        self.assertEqual(colours, expected)


class HueTests(unittest.TestCase):
    def test_cut_offs(self):
        self.assertEqual(tb.outline_hue_colour(60), "green")
        self.assertEqual(tb.outline_hue_colour(55), "green")
        self.assertEqual(tb.outline_hue_colour(38), "yellow")
        self.assertEqual(tb.outline_hue_colour(16), "yellow")
        self.assertEqual(tb.outline_hue_colour(4), "red")
        self.assertEqual(tb.outline_hue_colour(175), "red")
        self.assertIsNone(tb.outline_hue_colour(120))

    def test_dead_zone_keeps_the_colour_showing(self):
        cut = tb.YELLOW_MAX_HUE
        self.assertEqual(tb.outline_hue_colour(cut - 1, "green"), "green")
        self.assertEqual(tb.outline_hue_colour(cut + 1, "yellow"), "yellow")
        self.assertEqual(tb.outline_hue_colour(tb.RED_MAX_HUE + 1, "red"), "red")
        self.assertEqual(tb.outline_hue_colour(tb.RED_MAX_HUE - 1, "yellow"), "yellow")

    def test_clear_changes_pass_the_dead_zone(self):
        cut = tb.YELLOW_MAX_HUE
        self.assertEqual(tb.outline_hue_colour(cut - tb.HUE_DEAD_ZONE, "green"), "yellow")
        self.assertEqual(tb.outline_hue_colour(cut + tb.HUE_DEAD_ZONE, "yellow"), "green")
        # Only between neighbouring colours: green to red is never held.
        self.assertEqual(tb.outline_hue_colour(4, "green"), "red")
        self.assertEqual(tb.outline_hue_colour(cut - 1, "black"), "yellow")


class InventoryTests(unittest.TestCase):
    """The tab bar check against real recorded screens."""

    def setUp(self):
        self.clock = FakeClock()
        self.clock.install(self)

    def status_for(self, name):
        """name: fixtures health_<name>.png and inventory_<name>.png."""
        screen = np.zeros((1440, 3440, 3), np.uint8)
        detector = tb.Detector(_support.FakeCapture(screen=screen))
        left, top, right, bottom = detector.health_region(3440, 1440)
        screen[top:bottom, left:right] = fixture(name)
        tabs = cv2.imread(os.path.join(FIXTURES, f"inventory_{name}.png"))
        # The recorder saved the tab bar from (455, 5).
        screen[5:5 + tabs.shape[0], 455:455 + tabs.shape[1]] = tabs
        for _ in range(tb.INVENTORY_CONFIRM_SAMPLES):
            self.clock.now += tb.INVENTORY_SAMPLE_INTERVAL
            status = detector.get_inventory_status()
        return status

    def test_open_inventory_is_detected(self):
        self.assertEqual(self.status_for("open"), "In inventory")

    def test_bright_sky_with_figure_showing_is_not_inventory(self):
        # The tab bar check alone matched here (dark train car under bright
        # sky); the health figure on screen rules the inventory out.
        self.assertEqual(self.status_for("sky_not_inventory"), "Not in inventory")


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.detector = tb.Detector(_support.FakeCapture())

    def classify(self, screen):
        height, width = screen.shape[:2]
        self.detector.capture = _support.FakeCapture(width, height, screen)
        return tb.classify_health_figure(*self.detector.capture_health_figure())

    def test_each_colour_is_read(self):
        colours = dict(zip(tb.LIMB_KEYS, ["green", "yellow", "red", "black", "green", "green", "red"]))
        visible, read = self.classify(paint_screen({l: BGR[c] for l, c in colours.items()}))
        self.assertTrue(visible)
        self.assertEqual(read, colours)

    def test_orange_counts_as_yellow(self):
        orange = (0, 140, 255)  # hue 16
        colours = {limb: BGR["green"] for limb in tb.LIMB_KEYS}
        colours["head"] = orange
        _, read = self.classify(paint_screen(colours))
        self.assertEqual(read["head"], "yellow")

    def test_empty_screen_is_hidden(self):
        self.assertEqual(self.classify(np.zeros((1440, 3440, 3), np.uint8)), (False, {}))

    def test_one_coloured_limb_is_not_enough(self):
        colours = {limb: (30, 30, 30) for limb in tb.LIMB_KEYS}
        colours["head"] = BGR["green"]
        self.assertEqual(self.classify(paint_screen(colours)), (False, {}))

    def test_uniform_coloured_screen_is_hidden(self):
        screen = np.full((1440, 3440, 3), BGR["red"], np.uint8)
        self.assertEqual(self.classify(screen), (False, {}))

    def test_wrong_size_frame_is_hidden(self):
        mask = tb.health_outline_mask()
        self.assertEqual(
            tb.classify_health_figure(np.zeros((5, 5, 3), np.uint8), mask), (False, {})
        )

    def test_works_at_other_resolutions(self):
        colours = {limb: BGR["green"] for limb in tb.LIMB_KEYS}
        colours["left_leg"] = BGR["red"]
        for width, height in RESOLUTIONS:
            self.detector = tb.Detector(_support.FakeCapture(width, height))
            visible, read = self.classify(paint_screen(colours, width, height))
            self.assertTrue(visible, (width, height))
            self.assertEqual(read["left_leg"], "red", (width, height))
            self.assertEqual(read["head"], "green", (width, height))


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.clock.install(self)

    def sample(self, detector):
        self.clock.now += tb.LIMB_SAMPLE_INTERVAL
        return detector.get_all_limb_colors()

    def test_limb_colours_are_debounced_then_reported(self):
        colours = {limb: BGR["green"] for limb in tb.LIMB_KEYS}
        colours["left_leg"] = BGR["red"]
        detector = tb.Detector(_support.FakeCapture(screen=paint_screen(colours)))

        first = self.sample(detector)
        self.assertEqual(set(first.values()), {None})  # one sample is not enough
        second = self.sample(detector)
        self.assertEqual(second["left_leg"], tb.DETECTED_COLOUR_RGB["red"])
        self.assertEqual(second["head"], tb.DETECTED_COLOUR_RGB["green"])
        self.assertFalse(tb.all_limbs_green(second))
        self.assertEqual(detector.get_limb_detection_statuses()["left_leg"], ("Red", "Red"))

    def test_one_capture_per_sample(self):
        capture = _support.FakeCapture(screen=paint_screen({l: BGR["green"] for l in tb.LIMB_KEYS}))
        detector = tb.Detector(capture)
        self.sample(detector)
        self.assertEqual(len(capture.regions), 1)

    def test_hidden_figure_holds_last_colours(self):
        green = paint_screen({l: BGR["green"] for l in tb.LIMB_KEYS})
        capture = _support.FakeCapture(screen=green)
        detector = tb.Detector(capture)
        self.sample(detector)
        self.sample(detector)
        capture.screen = np.zeros_like(green)  # inventory opened
        for _ in range(tb.UNKNOWN_HOLD_SAMPLES * 3):
            colours = self.sample(detector)
        self.assertTrue(tb.all_limbs_green(colours))
        self.assertFalse(detector.health_figure_visible)
        self.assertEqual(
            detector.get_limb_detection_statuses()["head"], ("Green (hidden)", "Green")
        )

    def test_unreadable_limb_is_dropped_after_hold(self):
        colours = {limb: BGR["green"] for limb in tb.LIMB_KEYS}
        capture = _support.FakeCapture(screen=paint_screen(colours))
        detector = tb.Detector(capture)
        self.sample(detector)
        self.sample(detector)
        colours["head"] = (200, 200, 200)  # grey: neither coloured nor dark
        capture.screen = paint_screen(colours)
        for _ in range(tb.UNKNOWN_HOLD_SAMPLES):
            self.assertEqual(self.sample(detector)["head"], tb.DETECTED_COLOUR_RGB["green"])
        self.assertIsNone(self.sample(detector)["head"])

    def test_statuses_before_any_sample(self):
        detector = tb.Detector(_support.FakeCapture())
        self.assertEqual(
            set(detector.get_limb_detection_statuses().values()), {("Checking", "Unknown")}
        )

    def test_hidden_before_any_colour(self):
        detector = tb.Detector(_support.FakeCapture())
        self.sample(detector)
        self.assertEqual(
            set(detector.get_limb_detection_statuses().values()), {("Hidden", "Unknown")}
        )

    def test_reset_clears_all_state(self):
        detector = tb.Detector(_support.FakeCapture())
        detector.get_all_limb_colors()
        detector.get_inventory_status()
        detector.reset()
        self.assertEqual(
            set(detector.get_limb_detection_statuses().values()), {("Checking", "Unknown")}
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
            set(detector.get_limb_detection_statuses().values()), {("Checking", "Unknown")}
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
        self.assertEqual(tb.get_vibration_for_limb("head", None, 40), 0.0)


class GradientTests(unittest.TestCase):
    """Vibration follows the health gradient between the colour levels."""

    def setUp(self):
        tb.set_colour_levels(
            {"green_limb": 0.0, "yellow_limb": 0.4, "red_limb": 1.0, "black_limb": 0.9}
        )
        self.addCleanup(tb.set_colour_levels, tb.DEFAULT_COLOUR_LEVELS)

    def test_gradient_points_give_the_colour_levels(self):
        self.assertEqual(tb.gradient_level(60), 0.0)
        self.assertEqual(tb.gradient_level(tb.GRADIENT_GREEN_HUE), 0.0)
        self.assertEqual(tb.gradient_level(tb.GRADIENT_YELLOW_HUE), 0.4)
        self.assertEqual(tb.gradient_level(tb.GRADIENT_RED_HUE), 1.0)

    def test_in_between_hues_blend(self):
        # Halfway from full health (58) to yellow (30) is 44.
        self.assertEqual(tb.gradient_level(44), 0.2)
        # Halfway from yellow (30) to red (0) is 15.
        self.assertEqual(tb.gradient_level(15), 0.7)
        # The limbs from the 4 Dec raid: slightly hurt limbs stay low.
        self.assertLess(tb.gradient_level(45), tb.gradient_level(40))
        self.assertLess(tb.gradient_level(40), 0.4)

    def test_wrapped_red_hue_is_red(self):
        self.assertEqual(tb.gradient_level(175), 1.0)

    def test_limb_level_uses_the_hue_except_for_black(self):
        rgb = tb.DETECTED_COLOUR_RGB
        self.assertEqual(tb.get_vibration_for_limb("head", rgb["yellow"], 44), 0.2)
        self.assertEqual(tb.get_vibration_for_limb("head", rgb["green"], 44), 0.2)
        self.assertEqual(tb.get_vibration_for_limb("head", rgb["yellow"]), 0.4)
        self.assertEqual(tb.get_vibration_for_limb("head", rgb["black"], 44), 0.9)

    def test_labels_switch_halfway_to_yellow(self):
        self.assertEqual(tb.YELLOW_MAX_HUE, 44)
        self.assertEqual(tb.outline_hue_colour(45), "green")
        self.assertEqual(tb.outline_hue_colour(43), "yellow")
        self.assertEqual(tb.outline_hue_colour(12), "yellow")
        self.assertEqual(tb.outline_hue_colour(8), "red")


class LimbHueTrackingTests(unittest.TestCase):
    """Detector keeps each limb's hue in step with the colour it shows."""

    def setUp(self):
        self.detector = tb.Detector(_support.FakeCapture())

    def feed(self, colour, hue, times=1):
        for _ in range(times):
            self.detector.update_limb_colour("head", colour, hue)
        return self.detector.get_limb_hues()["head"]

    def test_hue_set_when_colour_confirmed(self):
        self.assertIsNone(self.feed("yellow", 40))
        self.assertEqual(self.feed("yellow", 40), 40)

    def test_small_jitter_is_ignored(self):
        self.feed("yellow", 40, times=2)
        self.assertEqual(self.feed("yellow", 41), 40)
        self.assertEqual(self.feed("yellow", 38), 38)

    def test_hue_waits_for_a_new_colour_to_be_confirmed(self):
        self.feed("green", 55, times=2)
        self.assertEqual(self.feed("yellow", 35), 55)
        self.assertEqual(self.feed("yellow", 35), 35)

    def test_black_and_unknown_have_no_hue(self):
        self.feed("red", 5, times=2)
        self.assertIsNone(self.feed("black", None, times=2))
        hues = self.detector.get_limb_hues()
        self.assertIsNone(hues["thorax"])

    def test_real_crop_gives_hues(self):
        hues = {}
        visible, colours = tb.classify_health_figure(
            fixture("damaged_olive"), tb.health_outline_mask(), hues=hues
        )
        self.assertTrue(visible)
        self.assertNotIn("right_arm", hues)  # black
        for limb, hue in hues.items():
            self.assertIsNotNone(colours[limb], limb)
            self.assertLessEqual(0, hue)


class DynamicPatternTests(unittest.TestCase):
    def test_no_damage_gives_empty_pattern(self):
        self.assertEqual(tb.calculate_dynamic_buzz_pattern({}), [])

    def test_pattern_pulses_at_worst_level(self):
        pattern = tb.calculate_dynamic_buzz_pattern({"head": 0.75, "thorax": 0.25})
        self.assertEqual({level for level, _ in pattern}, {0.75, 0.0})


class FakeCamera:
    """Returns queued whole-screen frames, then None, as dxcam does when no
    new frame has arrived since its last capture."""

    def __init__(self, frames=()):
        self.frames = list(frames)
        self.grabs = 0

    def grab(self, region=None):
        assert region is None, "ScreenCapture grabs the whole screen"
        self.grabs += 1
        return self.frames.pop(0) if self.frames else None

    def release(self):
        pass


def capture_with(camera):
    capture = tb.ScreenCapture()
    capture._camera = camera
    return capture


def numbered_screen(value_offset=0):
    """A 6x6 screen whose every pixel is different."""
    values = np.arange(36, dtype=np.uint8).reshape(6, 6) + value_offset
    return np.dstack([values] * 3)


class GrabTests(unittest.TestCase):
    def test_region_is_cut_from_the_screen(self):
        screen = numbered_screen()
        capture = capture_with(FakeCamera([screen]))
        np.testing.assert_array_equal(capture.grab((1, 2, 4, 5)), screen[2:5, 1:4])

    def test_still_screen_reuses_last_frame(self):
        screen = numbered_screen()
        capture = capture_with(FakeCamera([screen]))
        first = capture.grab((0, 0, 6, 6))
        second = capture.grab((0, 0, 6, 6))
        np.testing.assert_array_equal(second, screen)
        second[:] = 0  # a copy, safe to modify
        np.testing.assert_array_equal(first, screen)
        np.testing.assert_array_equal(capture.grab((0, 0, 6, 6)), screen)

    def test_second_region_grabbed_straight_after_is_current(self):
        # dxcam gives None for the second grab of the same frame. The old
        # per-region cache then returned whatever that region last showed,
        # possibly seconds old (such as the health figure from before the
        # inventory was opened).
        before = numbered_screen()
        after = numbered_screen(100)
        camera = FakeCamera([before])
        capture = capture_with(camera)
        capture.grab((0, 0, 3, 3))
        capture.grab((3, 3, 6, 6))
        camera.frames.append(after)  # the screen changes
        capture.grab((0, 0, 3, 3))  # takes the new frame
        np.testing.assert_array_equal(capture.grab((3, 3, 6, 6)), after[3:6, 3:6])

    def test_nothing_captured_yet_gives_none(self):
        self.assertIsNone(capture_with(FakeCamera()).grab((0, 0, 2, 2)))

    def test_release_drops_cache(self):
        capture = capture_with(FakeCamera([numbered_screen()]))
        capture.grab((0, 0, 2, 2))
        capture.release()
        capture._camera = FakeCamera()
        self.assertIsNone(capture.grab((0, 0, 2, 2)))

    def test_all_detectors_capture_through_the_capture(self):
        capture = _support.FakeCapture()
        detector = tb.Detector(capture)
        detector.get_raid_outcome()
        detector.get_inventory_status()
        detector.get_all_limb_colors()
        self.assertEqual(len(capture.regions), 3)


    def test_region_off_the_screen_gives_an_empty_image(self):
        # numpy would wrap a negative coordinate round to the far edge.
        capture = capture_with(FakeCamera([numbered_screen()]))
        for region in [(-2, 0, 3, 3), (0, -1, 3, 3), (4, 0, 7, 3), (0, 4, 3, 7)]:
            self.assertEqual(capture.grab(region).size, 0, region)
        self.assertEqual(capture.grab((0, 0, 6, 6)).shape, (6, 6, 3))


class OffScreenTests(unittest.TestCase):
    """Calibration can move a group (partly) off the screen."""

    def screen_capture(self, screen):
        return capture_with(FakeCamera([screen]))

    def test_off_screen_groups_are_reported(self):
        detector = tb.Detector(_support.FakeCapture())
        self.assertEqual(detector.groups_off_screen(*REF), [])
        detector.set_calibrations({"3440x1440": {
            "health": tb.GroupCalibration(dx=-40),
            "raid": tb.GroupCalibration(dy=600),
        }})
        self.assertEqual(detector.groups_off_screen(*REF), ["health", "raid"])
        detector.set_calibrations({"3440x1440": {"inventory": tb.GroupCalibration(dy=-10)}})
        self.assertEqual(detector.groups_off_screen(*REF), ["inventory"])

    def test_figure_moved_partly_off_screen_reads_as_hidden(self):
        screen = paint_screen({limb: BGR["green"] for limb in tb.LIMB_KEYS})
        detector = tb.Detector(self.screen_capture(screen))
        detector.set_calibrations({"3440x1440": {"health": tb.GroupCalibration(dx=-40)}})
        frame, mask = detector.capture_health_figure()
        self.assertEqual(tb.classify_health_figure(frame, mask), (False, {}))
        clock = FakeClock()
        clock.install(self)
        self.assertEqual(detector.get_inventory_status(), "Checking")
        self.assertIsNone(detector.get_raid_outcome())


class OtherResolutionScreenTests(unittest.TestCase):
    """Real recorded figures drawn the way the game draws them on other
    screens (same shape, scaled by ui_scale), not with TarkBuzz's own
    scaling, so these check the scaling itself."""

    def setUp(self):
        self.clock = FakeClock()
        self.clock.install(self)

    def game_screen(self, width, height, health_name, tabs_name=None):
        scale = tb.ui_scale(width, height)
        screen = np.zeros((height, width, 3), np.uint8)
        figure = fixture(health_name)
        left, top, _, _ = tb.HEALTH_FIGURE_REGION
        size = (round(figure.shape[1] * scale), round(figure.shape[0] * scale))
        if scale != 1.0:
            figure = cv2.resize(figure, size, interpolation=cv2.INTER_AREA)
        x, y = round(left * scale), round(top * scale)
        screen[y:y + figure.shape[0], x:x + figure.shape[1]] = figure
        if tabs_name:
            tabs = cv2.imread(os.path.join(FIXTURES, f"inventory_{tabs_name}.png"))
            if scale != 1.0:
                tabs = cv2.resize(
                    tabs,
                    (round(tabs.shape[1] * scale), round(tabs.shape[0] * scale)),
                    interpolation=cv2.INTER_AREA,
                )
            # Saved from (455, 5) at 3440x1440; the tab bar is centred.
            x = round(width / 2 + (455 - 1720) * scale)
            y = round(5 * scale)
            screen[y:y + tabs.shape[0], x:x + tabs.shape[1]] = tabs
        return screen

    def classify(self, width, height, name):
        detector = tb.Detector(_support.FakeCapture(width, height,
                                                    self.game_screen(width, height, name)))
        return tb.classify_health_figure(*detector.capture_health_figure())

    def test_recorded_figures_read_the_same_at_16_9_1440p(self):
        for name in ("healthy_dark", "damaged_black_arm_bright", "damaged_red_head",
                     "damaged_olive"):
            self.assertEqual(
                self.classify(2560, 1440, name),
                tb.classify_health_figure(fixture(name), tb.health_outline_mask()),
                name,
            )

    def test_recorded_figures_read_at_smaller_screens(self):
        for width, height in [(1920, 1080), (1920, 1200), (3840, 2160)]:
            visible, colours = self.classify(width, height, "healthy_dark")
            self.assertTrue(visible, (width, height))
            self.assertEqual(colours, {l: "green" for l in tb.LIMB_KEYS}, (width, height))
            visible, colours = self.classify(width, height, "damaged_red_head")
            self.assertTrue(visible, (width, height))
            self.assertEqual(colours["head"], "red", (width, height))
            self.assertEqual(colours["right_arm"], "black", (width, height))
            self.assertEqual(colours["thorax"], "yellow", (width, height))

    def test_old_separate_scaling_misread_16_9(self):
        # What the previous scaling read at 2560x1440: the figure squashed
        # to three quarters of its width, so the outlines missed.
        screen = self.game_screen(2560, 1440, "healthy_dark")
        left, top, right, bottom = (23, 28, 119, 322)
        mask = cv2.resize(tb.health_outline_mask(), (right - left, bottom - top),
                          interpolation=cv2.INTER_NEAREST)
        visible, colours = tb.classify_health_figure(screen[top:bottom, left:right], mask)
        self.assertNotEqual(colours, {l: "green" for l in tb.LIMB_KEYS})

    def inventory_status(self, width, height, name):
        detector = tb.Detector(_support.FakeCapture(
            width, height, self.game_screen(width, height, name, tabs_name=name)
        ))
        for _ in range(tb.INVENTORY_CONFIRM_SAMPLES):
            self.clock.now += tb.INVENTORY_SAMPLE_INTERVAL
            status = detector.get_inventory_status()
        return status

    def test_inventory_at_other_screens(self):
        for width, height in [(2560, 1440), (5120, 1440), (1920, 1080)]:
            self.assertEqual(
                self.inventory_status(width, height, "open"), "In inventory", (width, height)
            )
            self.assertEqual(
                self.inventory_status(width, height, "sky_not_inventory"),
                "Not in inventory", (width, height),
            )


class GameWindowTests(unittest.TestCase):
    def test_game_process_counts_whatever_the_title(self):
        self.assertTrue(tb.is_game_window("", "EscapeFromTarkov.exe"))

    def test_other_process_does_not_count_even_with_the_game_in_its_title(self):
        self.assertFalse(tb.is_game_window("Escape from Tarkov wiki - Browser", "browser.exe"))
        self.assertFalse(tb.is_game_window("TarkBuzz", "TarkBuzz.exe"))

    def test_title_is_used_when_the_process_name_is_hidden(self):
        self.assertTrue(tb.is_game_window("EscapeFromTarkov", None))
        self.assertTrue(tb.is_game_window("Escape From Tarkov", None))
        self.assertFalse(tb.is_game_window("Notepad", None))
        self.assertFalse(tb.is_game_window(None, None))

    def test_foreground_check_runs(self):
        # On a test machine the game isn't in front; the call must work.
        self.assertIn(tb.game_in_foreground(), (True, False))


class FigureStateTests(unittest.TestCase):
    """Detector.figure_state(): steady figure for raid start, hidden time."""

    def setUp(self):
        self.now = 1000.0
        self.visible = True
        self.colours = {limb: "red" for limb in tb.LIMB_KEYS}
        patches = [
            mock.patch.object(tb.time, "monotonic", lambda: self.now),
            mock.patch.object(
                tb,
                "classify_health_figure",
                lambda frame, mask, previous=None, hues=None: (
                    (True, dict(self.colours)) if self.visible else (False, {})
                ),
            ),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.detector = tb.Detector(_support.FakeCapture())

    def sample(self, seconds):
        """Sample every half second for this many seconds."""
        for _ in range(int(seconds / tb.LIMB_SAMPLE_INTERVAL)):
            self.detector.get_all_limb_colors()
            self.now += tb.LIMB_SAMPLE_INTERVAL

    def test_steady_after_the_figure_has_been_shown_long_enough(self):
        self.sample(1.0)
        self.assertFalse(self.detector.figure_state()["steady"])
        self.sample(tb.RAID_START_STEADY_SECONDS)
        self.assertTrue(self.detector.figure_state()["steady"])

    def test_not_steady_while_a_limb_has_no_colour(self):
        self.colours["head"] = None
        self.sample(tb.RAID_START_STEADY_SECONDS + 1)
        self.assertFalse(self.detector.figure_state()["steady"])

    def test_hiding_resets_steady_and_counts_hidden_time(self):
        self.sample(tb.RAID_START_STEADY_SECONDS + 1)
        self.visible = False
        self.sample(5.0)
        state = self.detector.figure_state()
        self.assertFalse(state["steady"])
        self.assertAlmostEqual(state["hidden_for"], 5.0, delta=tb.LIMB_SAMPLE_INTERVAL)
        self.visible = True
        self.sample(1.0)
        self.assertEqual(self.detector.figure_state(), {"steady": False, "hidden_for": 0.0})

    def test_reset_forgets_the_figure(self):
        self.sample(tb.RAID_START_STEADY_SECONDS + 1)
        self.detector.reset()
        self.assertEqual(self.detector.figure_state(), {"steady": False, "hidden_for": 0.0})


if __name__ == "__main__":
    unittest.main()
