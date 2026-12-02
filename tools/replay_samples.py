"""Run TarkBuzz detection over recorded samples and print what it decided.

Usage:
    python tools/replay_samples.py samples/20261201-113402_scenarios
    python tools/replay_samples.py <folder> --raw      # per-sample, no debounce
    python tools/replay_samples.py <folder> --sheet out.png  # contact sheet

Each recorded crop is pasted back at its screen position on a blank screen,
so the Detector reads exactly the regions it would read in game. The
debounced results replay with the recorded timing, so they match what the
app would have shown.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import TarkBuzz as tarkbuzz  # noqa: E402

NAME = re.compile(r"(\d{5})_(\d+\.\d+)_(health|inventory|raid)_(\d+)_(\d+)\.png$")
SHORT = {None: "-", "green": "G", "yellow": "Y", "red": "R", "black": "B", "hidden": "h"}
RGB_TO_NAME = {rgb: name for name, rgb in tarkbuzz.DETECTED_COLOUR_RGB.items()}


def load_samples(folder):
    with open(os.path.join(folder, "info.json"), encoding="utf-8") as f:
        info = json.load(f)
    samples = collections.defaultdict(dict)
    for path in glob.glob(os.path.join(folder, "*.png")):
        match = NAME.search(os.path.basename(path))
        if not match:
            continue
        index, seconds, group, left, top = match.groups()
        sample = samples[int(index)]
        sample["seconds"] = float(seconds)
        sample[group] = (cv2.imread(path), int(left), int(top))
    return info, [samples[i] for i in sorted(samples)]


class ReplayCapture:
    """A capture that returns regions of a rebuilt screen."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.screen = np.zeros((height, width, 3), dtype=np.uint8)

    def load(self, sample):
        self.screen[:] = 0
        for group in ("health", "inventory", "raid"):
            if group in sample:
                image, left, top = sample[group]
                h, w = image.shape[:2]
                self.screen[top:top + h, left:left + w] = image

    def resolution(self):
        return self.width, self.height

    def origin(self):
        return 0, 0

    def grab(self, region):
        left, top, right, bottom = (int(v) for v in region)
        return self.screen[top:bottom, left:right].copy()

    def release(self):
        pass


def raw_limb_colours(detector):
    frame, mask = detector.capture_health_figure()
    visible, colours = tarkbuzz.classify_health_figure(frame, mask)
    if not visible:
        return {limb: "hidden" for limb in tarkbuzz.LIMB_KEYS}
    return colours


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--raw", action="store_true", help="no debounce")
    parser.add_argument("--sheet", help="write a contact sheet PNG here")
    parser.add_argument("--every", type=int, default=1, help="print every Nth sample")
    args = parser.parse_args()

    info, samples = load_samples(args.folder)
    capture = ReplayCapture(info["width"], info["height"])
    detector = tarkbuzz.Detector(capture)

    clock = [0.0]
    limbs = tarkbuzz.LIMB_KEYS
    print("time     " + " ".join(l[:6].ljust(6) for l in limbs) + "  inventory         raid")
    rows = []
    with mock.patch.object(tarkbuzz.time, "monotonic", lambda: clock[0]), \
            mock.patch.object(tarkbuzz.time, "sleep", lambda s: None):
        for n, sample in enumerate(samples):
            clock[0] = 1000.0 + sample["seconds"]
            capture.load(sample)
            if args.raw:
                colours = raw_limb_colours(detector)
            else:
                # Force one limb pass per sample, at the recorded time.
                detector._last_limb_sample_time = 0.0
                colours = {
                    limb: RGB_TO_NAME.get(rgb)
                    for limb, rgb in detector.get_all_limb_colors().items()
                }
            detector._inventory_state["last_sample_time"] = 0.0
            inventory = detector.get_inventory_status()
            detector._raid_outcome_state["last_sample_time"] = 0.0
            raid = detector.get_raid_outcome()
            rows.append((sample, colours, inventory, raid))
            if n % args.every == 0:
                print(
                    f"{sample['seconds']:7.2f}  "
                    + " ".join(SHORT[colours[l]].ljust(6) for l in limbs)
                    + f"  {inventory:<17} {raid}"
                )

    counts = collections.Counter(
        (limb, colours[limb]) for _, colours, _, _ in rows for limb in limbs
    )
    print("\nPer-limb totals:")
    for limb in limbs:
        print(
            f"  {limb:<10} "
            + "  ".join(f"{SHORT[c]}={counts[(limb, c)]}" for c in SHORT)
        )

    if args.sheet:
        with_health = [row for row in rows if "health" in row[0]]
        if not with_health:
            print("No health figure crops to put on a contact sheet.")
            return
        tiles = []
        for sample, colours, _, _ in with_health[:: max(1, len(with_health) // 48)]:
            image = sample["health"][0].copy()
            label = "".join(SHORT[colours[l]] for l in limbs)
            cv2.putText(image, f"{sample['seconds']:.0f}s {label}", (2, 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
            tiles.append(image)
        h = max(t.shape[0] for t in tiles)
        w = max(t.shape[1] for t in tiles)
        tiles = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, w - t.shape[1],
                                    cv2.BORDER_CONSTANT) for t in tiles]
        while len(tiles) % 12:
            tiles.append(np.zeros_like(tiles[0]))
        sheet = np.vstack([np.hstack(tiles[i:i + 12]) for i in range(0, len(tiles), 12)])
        cv2.imwrite(args.sheet, sheet)
        print(f"Contact sheet: {args.sheet}")


if __name__ == "__main__":
    main()
