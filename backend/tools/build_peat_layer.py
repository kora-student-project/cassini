"""Build the Global Peatland Map 2.0 map layer (dev-time tool, needs Pillow).

Input: peatGPA22WGS_2cl.tif from GPM2022_GMC.zip (Greifswald Mire Centre, 2022),
       https://greifswaldmoor.de/global-peatland-database-en.html
Output: frontend/public/layers/peatland-gpm2.png  (web-Mercator, transparent outside peat)
        frontend/public/layers/peatland-gpm2.json (bounds for Leaflet)

Licence of the data and of this derived layer: CC BY-NC-SA 4.0.
Credit: Greifswald Mire Centre (2022) Global Peatland Map 2.0.

Run:  python -m venv /tmp/pil && /tmp/pil/bin/pip install Pillow
      /tmp/pil/bin/python backend/tools/build_peat_layer.py path/to/peatGPA22WGS_2cl.tif
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from PIL import Image

# Geotransform of peatGPA22WGS_2cl.tif (from its .tfw file).
PX = 0.0099813876
WEST0 = -179.7612521222
NORTH0 = 78.3175227116

# Region to cut: Poland, Lithuania, Belarus and Ukraine.
WEST, EAST, SOUTH, NORTH = 14.0, 41.0, 44.0, 57.0
# 1 = peat dominated, 2 = peat in soil mosaic; RGBA colours for the map.
COLOURS = {1: (120, 72, 24, 210), 2: (196, 150, 80, 170)}

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "layers"


def merc_y(lat: float) -> float:
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def main(tif: str) -> None:
    Image.MAX_IMAGE_PIXELS = None
    src = Image.open(tif)
    c0, c1 = round((WEST - WEST0) / PX), round((EAST - WEST0) / PX)
    r0, r1 = round((NORTH0 - NORTH) / PX), round((NORTH0 - SOUTH) / PX)
    crop = src.crop((c0, r0, c1, r1)).load()
    width = c1 - c0
    # Same horizontal resolution; rows spaced evenly in Mercator y.
    y_top, y_bottom = merc_y(NORTH), merc_y(SOUTH)
    height = round((y_top - y_bottom) / math.radians(PX))
    out = Image.new("P", (width, height), 0)
    out.putpalette([0, 0, 0] + [v for k in (1, 2) for v in COLOURS[k][:3]] + [0, 0, 0] * 253)
    px = out.load()
    for y in range(height):
        my = y_top - (y + 0.5) * (y_top - y_bottom) / height
        lat = math.degrees(2 * math.atan(math.exp(my)) - math.pi / 2)
        row = min(r1 - r0 - 1, max(0, int((NORTH - lat) / PX)))
        for x in range(width):
            v = crop[x, row]
            if v in COLOURS:
                px[x, y] = v
    alpha = bytes([0, COLOURS[1][3], COLOURS[2][3]] + [0] * 253)
    OUT.mkdir(parents=True, exist_ok=True)
    out.save(OUT / "peatland-gpm2.png", transparency=alpha, optimize=True)
    (OUT / "peatland-gpm2.json").write_text(json.dumps({
        "bounds": [[SOUTH, WEST], [NORTH, EAST]],
        "attribution": "Global Peatland Map 2.0 © GMC 2022, CC BY-NC-SA",
        "classes": {"1": "peat dominated", "2": "peat in soil mosaic"},
    }, indent=2, ensure_ascii=False))
    print("written", OUT / "peatland-gpm2.png", out.size)


if __name__ == "__main__":
    main(sys.argv[1])
