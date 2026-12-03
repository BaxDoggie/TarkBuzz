"""TarkBuzz settings: one JSON file in %APPDATA%\\TarkBuzz.

Every setting in the window is saved here automatically. Unknown keys and
values of the wrong type are ignored, so an old or hand-edited file never
stops the app from starting.
"""
import copy
import json
import logging
import math
import os
import sqlite3

import TarkBuzz as tarkbuzz

log = logging.getLogger("tarkbuzz")

SETTINGS_VERSION = 1
DEFAULT_SERVER_URL = "ws://localhost:12345"
RAID_OUTCOMES = ("kia", "survived", "run_through")
RAID_SECONDS_RANGE = (5, 300)
# Plain on/off options, all saved at the top level of the file.
BOOL_OPTIONS = ("dynamic_buzz", "pause_in_inventory", "pause_when_game_not_in_front")
# Levels from 0 to 1, all saved at the top level of the file.
LEVEL_OPTIONS = ("max_level", "raid_level")

DEFAULTS = {
    "version": SETTINGS_VERSION,
    "server_url": DEFAULT_SERVER_URL,
    "colour_levels": dict(tarkbuzz.DEFAULT_COLOUR_LEVELS),
    "limbs_enabled": {limb: True for limb in tarkbuzz.LIMB_KEYS},
    "dynamic_buzz": False,
    "pause_in_inventory": True,
    "pause_when_game_not_in_front": True,
    # Every command sent to a device is capped at this level.
    "max_level": 1.0,
    "raid_vibration": {"kia": False, "survived": True, "run_through": False},
    "raid_level": 1.0,
    "raid_seconds": 60,
    # Windows display name (such as \\.\DISPLAY2), or None for the primary.
    "monitor": None,
    # {"1920x1080": {"health": {"dx": 0, "dy": 0, "scale": 1.0}, ...}}
    "calibration": {},
}

# Where versions before the settings file kept the slider levels.
LEGACY_DB_PATH = os.path.expanduser("~/.buzz_levels.db")


def settings_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "TarkBuzz")


def settings_path():
    return os.path.join(settings_dir(), "settings.json")


def defaults():
    return copy.deepcopy(DEFAULTS)


def _bool_map(saved, default):
    """Copy booleans from saved for the keys default has."""
    result = dict(default)
    if isinstance(saved, dict):
        for key in default:
            if isinstance(saved.get(key), bool):
                result[key] = saved[key]
    return result


def _is_finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _clean_calibration(saved):
    result = {}
    if not isinstance(saved, dict):
        return result
    for resolution, groups in saved.items():
        if not isinstance(groups, dict):
            continue
        clean_groups = {}
        for group, values in groups.items():
            if group not in tarkbuzz.CALIBRATION_GROUPS or not isinstance(values, dict):
                continue
            try:
                calibration = tarkbuzz.GroupCalibration.from_dict(values)
            except (TypeError, ValueError):
                continue
            if not calibration.is_identity:
                clean_groups[group] = calibration.to_dict()
        if clean_groups:
            result[str(resolution)] = clean_groups
    return result


def clean(saved):
    """Merge saved settings over the defaults, dropping anything invalid."""
    settings = defaults()
    if not isinstance(saved, dict):
        return settings

    if isinstance(saved.get("server_url"), str) and saved["server_url"].strip():
        settings["server_url"] = saved["server_url"].strip()

    levels = saved.get("colour_levels")
    if isinstance(levels, dict):
        for key in tarkbuzz.COLOUR_LEVEL_KEYS:
            value = levels.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                settings["colour_levels"][key] = min(1.0, max(0.0, float(value)))

    settings["limbs_enabled"] = _bool_map(
        saved.get("limbs_enabled"), settings["limbs_enabled"]
    )
    settings["raid_vibration"] = _bool_map(
        saved.get("raid_vibration"), settings["raid_vibration"]
    )
    for key in BOOL_OPTIONS:
        if isinstance(saved.get(key), bool):
            settings[key] = saved[key]
    for key in LEVEL_OPTIONS:
        if _is_finite_number(saved.get(key)):
            settings[key] = min(1.0, max(0.0, float(saved[key])))
    if _is_finite_number(saved.get("raid_seconds")):
        low, high = RAID_SECONDS_RANGE
        settings["raid_seconds"] = int(min(high, max(low, round(saved["raid_seconds"]))))

    if isinstance(saved.get("monitor"), str):
        settings["monitor"] = saved["monitor"]

    settings["calibration"] = _clean_calibration(saved.get("calibration"))
    return settings


def _load_legacy_levels(path):
    """Read slider levels saved by older versions in ~/.buzz_levels.db."""
    if not os.path.exists(path):
        return {}
    try:
        conn = sqlite3.connect(path)
        try:
            rows = conn.execute("SELECT color_name, level FROM levels").fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        log.warning("Could not read old levels from %s: %s", path, e)
        return {}
    return {
        name: level
        for name, level in rows
        if name in tarkbuzz.COLOUR_LEVEL_KEYS and isinstance(level, (int, float))
    }


def load(path=None, legacy_db_path=None):
    """Load settings, falling back to defaults on any problem.

    The first time (no settings file yet), slider levels saved by older
    versions are carried over. A file that can't be read is renamed to
    settings.json.bad so it isn't lost, and defaults are used.
    """
    path = path or settings_path()
    legacy_db_path = legacy_db_path or LEGACY_DB_PATH
    if not os.path.exists(path):
        settings = defaults()
        legacy = _load_legacy_levels(legacy_db_path)
        if legacy:
            log.info("Carried over saved levels from %s", legacy_db_path)
            settings = clean({"colour_levels": legacy})
        return settings

    try:
        with open(path, encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError) as e:
        log.warning("Settings file %s could not be read (%s); using defaults", path, e)
        try:
            os.replace(path, path + ".bad")
        except OSError:
            pass
        return defaults()


def save(settings, path=None):
    """Write settings atomically, so a crash never leaves a half-written file."""
    path = path or settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(clean(settings), f, indent=2, sort_keys=True)
    os.replace(temporary, path)


def calibrations_for_detector(settings):
    """Convert saved calibration into Detector.set_calibrations() form."""
    return {
        resolution: {
            group: tarkbuzz.GroupCalibration.from_dict(values)
            for group, values in groups.items()
        }
        for resolution, groups in settings["calibration"].items()
    }
