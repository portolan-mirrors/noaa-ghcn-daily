#!/usr/bin/env python3
"""Draw the catalog icon as a 64 px PNG: a thermometer and rain drops over station dots.

No NOAA logo: NOAA's terms on the Registry of Open Data on AWS bar implying
endorsement. stac-js rejects SVG icons, hence PNG.

    uv run --no-project --with pillow==12.1.0 python tools/icon.py

Pillow is not in requirements.txt: only this one-off script needs it, and
the output is byte-identical with that version.
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "catalog" / "_assets" / "icon.png"
S = 256  # drawn at 4x, saved at 64 px
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([0, 0, S - 1, S - 1], radius=48, fill="#14324a")
# A scatter of station dots.
for x, y in [(40, 200), (70, 170), (100, 214), (196, 190), (220, 150), (180, 222), (130, 196)]:
    d.ellipse([x - 9, y - 9, x + 9, y + 9], fill="#f4a261")
# A thermometer: stem and bulb, red column.
d.rounded_rectangle([96, 34, 132, 150], radius=18, fill="#ffffff")
d.ellipse([84, 128, 144, 188], fill="#ffffff")
d.rounded_rectangle([106, 70, 122, 150], radius=8, fill="#e63946")
d.ellipse([94, 138, 134, 178], fill="#e63946")
# Two rain drops.
for cx, cy in [(178, 70), (208, 112)]:
    d.polygon([(cx, cy - 26), (cx - 14, cy), (cx + 14, cy)], fill="#4cc9f0")
    d.ellipse([cx - 14, cy - 12, cx + 14, cy + 16], fill="#4cc9f0")
OUT.parent.mkdir(parents=True, exist_ok=True)
img.resize((64, 64), Image.LANCZOS).save(OUT)
print(OUT)
