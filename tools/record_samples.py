"""Record what TarkBuzz sees, for testing detection against real screens.

Saves crops of the health figure, the inventory tab bar and the raid badge
area a few times a second, plus an occasional full screenshot for context,
into a new folder under samples/. Each crop's PNG name holds its screen
offset, so tools/replay_samples.py can put it back in place.

Usage (from the repository folder, with the game running):
    python tools/record_samples.py --seconds 180 --label dark_scene
    python tools/record_samples.py --monitor 2

Nothing is sent anywhere; the folder stays on this PC.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402

import TarkBuzz as tarkbuzz  # noqa: E402

HEALTH_MARGIN = 20
FULL_FRAME_EVERY = 20


def group_boxes(detector, width, height):
    """Capture boxes (left, top, right, bottom) for each detection group."""
    left, top, right, bottom = detector.health_region(width, height)
    health = (
        max(0, left - HEALTH_MARGIN),
        max(0, top - HEALTH_MARGIN),
        min(width, right + HEALTH_MARGIN),
        min(height, bottom + HEALTH_MARGIN),
    )
    inventory = tarkbuzz._region_bounds(
        list(detector.inventory_tab_regions(width, height).values())
    )
    raid = detector.raid_outcome_region(width, height)
    return {"health": health, "inventory": inventory, "raid": raid}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--interval", type=float, default=0.25)
    parser.add_argument("--label", default="session")
    parser.add_argument(
        "--monitor", type=int, default=None,
        help="display number (as in Windows); default is the primary",
    )
    args = parser.parse_args()

    monitor = None
    if args.monitor is not None:
        matches = [
            m for m in tarkbuzz.list_monitors()
            if m.name.endswith(f"DISPLAY{args.monitor}")
        ]
        if not matches:
            sys.exit(f"Display {args.monitor} not found")
        monitor = matches[0]

    capture = tarkbuzz.ScreenCapture(monitor)
    detector = tarkbuzz.Detector(capture)
    width, height = capture.resolution()
    boxes = group_boxes(detector, width, height)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.join(
        root, "samples", time.strftime("%Y%m%d-%H%M%S") + "_" + args.label
    )
    os.makedirs(folder)
    with open(os.path.join(folder, "info.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"width": width, "height": height, "boxes": boxes, "label": args.label},
            f, indent=2,
        )

    print(f"Recording to {folder} for {args.seconds:g} s (Ctrl+C to stop early)")
    start = time.monotonic()
    index = 0
    saved = 0
    try:
        while time.monotonic() - start < args.seconds:
            tick = time.monotonic()
            frame = capture.camera().grab()
            if frame is not None:
                stamp = f"{index:05d}_{tick - start:07.2f}"
                for group, (l, t, r, b) in boxes.items():
                    cv2.imwrite(
                        os.path.join(folder, f"{stamp}_{group}_{l}_{t}.png"),
                        frame[t:b, l:r],
                    )
                if index % FULL_FRAME_EVERY == 0:
                    cv2.imwrite(
                        os.path.join(folder, f"{stamp}_full.jpg"),
                        cv2.resize(frame, (width // 2, height // 2)),
                        [cv2.IMWRITE_JPEG_QUALITY, 80],
                    )
                saved += 1
                index += 1
            time.sleep(max(0.0, args.interval - (time.monotonic() - tick)))
    except KeyboardInterrupt:
        pass
    finally:
        capture.release()
    print(f"Saved {saved} samples to {folder}")


if __name__ == "__main__":
    main()
