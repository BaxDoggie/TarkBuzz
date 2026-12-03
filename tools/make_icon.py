"""Draw the TarkBuzz icon and save it as assets/TarkBuzz.ico.

The icon is a bold "TB" monogram with two vibration arcs, in the window's
accent blue on its dark background. Each size is drawn on its own (at 8x,
then scaled down) so the small sizes stay sharp; at 16 and 24 pixels the
arcs are left out because they would only blur.

Needs Pillow (not a runtime dependency):
    py -m pip install pillow
    py tools/make_icon.py [preview.png]
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

BACKGROUND = "#101217"
BORDER = "#2b303b"
ACCENT = "#4f8cff"
ARC = "#6b9fff"
FONT_FILE = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "seguibl.ttf")

SIZES = [16, 24, 32, 48, 64, 128, 256]
SUPERSAMPLE = 8
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT = os.path.join(ROOT, "assets", "TarkBuzz.ico")


def draw_icon(size):
    s = size * SUPERSAMPLE
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Dark rounded square; a thin border only where it can be seen.
    radius = round(s * 0.22)
    border = round(s * 0.03) if size >= 32 else 0
    draw.rounded_rectangle(
        (0, 0, s - 1, s - 1), radius=radius, fill=BACKGROUND,
        outline=BORDER if border else None, width=border,
    )

    with_arcs = size >= 32
    # Size the letters by width; they fill more of the tile when there are
    # no arcs beside them.
    target_w = s * (0.56 if with_arcs else 0.80)
    probe = ImageFont.truetype(FONT_FILE, 100)
    probe_left, _, probe_right, _ = draw.textbbox((0, 0), "TB", font=probe)
    font = ImageFont.truetype(FONT_FILE, round(100 * target_w / (probe_right - probe_left)))
    left, top, right, bottom = draw.textbbox((0, 0), "TB", font=font)
    text_w, text_h = right - left, bottom - top

    arc_space = s * 0.22 if with_arcs else 0
    x = (s - text_w - arc_space) / 2 - left
    y = (s - text_h) / 2 - top
    draw.text((x, y), "TB", font=font, fill=ACCENT)

    if with_arcs:
        # Two arcs to the right of the "B", centred on its middle.
        cx = x + left + text_w - s * 0.02
        cy = s / 2
        width = round(s * 0.05)
        for i, r in enumerate((s * 0.12, s * 0.21)):
            draw.arc(
                (cx - r, cy - r, cx + r, cy + r), start=-50, end=50,
                fill=ARC if i else ACCENT, width=width,
            )

    return image.resize((size, size), Image.LANCZOS)


def main():
    images = [draw_icon(size) for size in SIZES]
    largest = images[-1]
    largest.save(
        OUTPUT, format="ICO", sizes=[(n, n) for n in SIZES],
        append_images=images[:-1],
    )
    print(f"Wrote {OUTPUT}")

    if len(sys.argv) > 1:
        # A preview strip of every size, each shown at 2x on a mid-grey.
        scale = 2
        width = sum(n * scale + 16 for n in SIZES) + 16
        height = SIZES[-1] * scale + 32
        preview = Image.new("RGBA", (width, height), "#3a3f4a")
        offset = 16
        for size, image in zip(SIZES, images):
            big = image.resize((size * scale, size * scale), Image.NEAREST)
            preview.alpha_composite(big, (offset, 16))
            offset += size * scale + 16
        preview.save(sys.argv[1])
        print(f"Wrote {sys.argv[1]}")


if __name__ == "__main__":
    main()
