"""Map layers as 256x256 PNG tiles (web-Mercator XYZ), rendered by Copernicus Sentinel Hub.

- moisture: Sentinel-2 L2A moisture index NDMI = (B08 - B11) / (B08 + B11): near infrared against
  short-wave infrared (SWIR). Per pixel, the newest image of the last 45 days that is not cloud,
  cloud shadow or snow (scene classification); pixels with no such image stay transparent.
- relief: Copernicus DEM GLO-90 elevation (90 m), coloured by height. GLO-30 needs a CDSE plan this
  account does not have (403).

Tiles need the CDSE credentials (see copernicus_service). They are cached on disk in .tile-cache/
(git-ignored): moisture for a day, relief for a year.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Tuple

import copernicus_service

log = logging.getLogger("layers")

CACHE_DIR = Path(__file__).resolve().parent / ".tile-cache"
ORIGIN = 20037508.342789244  # half the web-Mercator world width in metres
TILE = 256

EVAL_MOISTURE = """//VERSION=3
function setup() {
  return { input: [{ bands: ["B08", "B11", "SCL", "dataMask"] }], output: { bands: 4, sampleType: "AUTO" }, mosaicking: "ORBIT" };
}
// Newest first: keep, per pixel, the latest acquisition that is not cloud, cloud shadow or snow.
function preProcessScenes(collections) {
  collections.scenes.orbits.sort((a, b) => new Date(b.dateFrom) - new Date(a.dateFrom));
  return collections;
}
// dry (red, brown) -> wet (green, blue)
const stops = [-0.4, -0.2, -0.1, 0.0, 0.1, 0.2, 0.4];
const colours = [[0.45,0.1,0.05],[0.8,0.25,0.1],[0.95,0.55,0.15],[0.98,0.85,0.3],[0.6,0.8,0.35],[0.2,0.6,0.35],[0.1,0.35,0.7]];
function evaluatePixel(samples) {
  for (const s of samples) {
    const bad = s.dataMask == 0 || [0, 1, 3, 8, 9, 10, 11].includes(s.SCL) || (s.B08 + s.B11) == 0;
    if (bad) continue;
    const c = colorBlend((s.B08 - s.B11) / (s.B08 + s.B11), stops, colours);
    return [c[0], c[1], c[2], 0.85];
  }
  return [0, 0, 0, 0];
}
"""

EVAL_RELIEF = """//VERSION=3
function setup() {
  return { input: ["DEM", "dataMask"], output: { bands: 4, sampleType: "AUTO" } };
}
// Lowlands get most colour steps: peat lies in the lowest, flattest places.
const stops = [-10, 0, 90, 105, 115, 125, 135, 150, 170, 200, 250, 350, 600, 1200, 2500];
const colours = [[0.15,0.3,0.55],[0.2,0.45,0.7],[0.05,0.35,0.3],[0.1,0.5,0.35],[0.3,0.62,0.35],[0.55,0.74,0.38],
                 [0.78,0.82,0.42],[0.93,0.84,0.48],[0.93,0.7,0.38],[0.85,0.55,0.3],[0.72,0.42,0.25],[0.6,0.35,0.28],
                 [0.55,0.4,0.38],[0.78,0.74,0.72],[1,1,1]];
function evaluatePixel(s) {
  if (s.dataMask == 0) return [0, 0, 0, 0];
  const c = colorBlend(s.DEM, stops, colours);
  return [c[0], c[1], c[2], 0.8];
}
"""

LAYERS = {
    "moisture": {"min_zoom": 10, "ttl_s": 24 * 3600},
    "relief": {"min_zoom": 6, "ttl_s": 365 * 24 * 3600},
}


def tile_bbox(z: int, x: int, y: int) -> Tuple[float, float, float, float]:
    """Web-Mercator bounds (minx, miny, maxx, maxy) of an XYZ tile."""
    size = 2 * ORIGIN / (2 ** z)
    return (-ORIGIN + x * size, ORIGIN - (y + 1) * size, -ORIGIN + (x + 1) * size, ORIGIN - y * size)


def _payload(layer: str, bbox: Tuple[float, float, float, float], now: datetime) -> dict:
    bounds = {"bbox": list(bbox), "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/3857"}}
    if layer == "moisture":
        data = [{"type": "sentinel-2-l2a", "dataFilter": {
            "timeRange": {"from": (now - timedelta(days=45)).strftime("%Y-%m-%dT00:00:00Z"), "to": now.strftime("%Y-%m-%dT23:59:59Z")},
            "maxCloudCoverage": 90}}]
        script = EVAL_MOISTURE
    else:
        data = [{"type": "dem", "dataFilter": {"demInstance": "COPERNICUS_90"}}]
        script = EVAL_RELIEF
    return {
        "input": {"bounds": bounds, "data": data},
        "output": {"width": TILE, "height": TILE, "responses": [{"identifier": "default", "format": {"type": "image/png"}}]},
        "evalscript": script,
    }


def render(layer: str, z: int, x: int, y: int) -> bytes:
    """Fetch one tile from Sentinel Hub (no cache)."""
    payload = _payload(layer, tile_bbox(z, x, y), datetime.now(timezone.utc))
    req = urllib.request.Request(
        copernicus_service.PROCESS_URL,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {copernicus_service.get_access_token()}", "Content-Type": "application/json", "Accept": "image/png"},
    )
    with urllib.request.urlopen(req, timeout=60, context=copernicus_service._create_ssl_context()) as resp:
        return resp.read()


def tile(layer: str, z: int, x: int, y: int) -> Optional[bytes]:
    """A cached tile, or a freshly rendered one. None below the layer's minimum zoom."""
    spec = LAYERS[layer]
    if z < spec["min_zoom"]:
        return None
    path = CACHE_DIR / layer / str(z) / str(x) / f"{y}.png"
    if path.exists() and time.time() - path.stat().st_mtime < spec["ttl_s"]:
        return path.read_bytes()
    png = render(layer, z, x, y)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
    except OSError as exc:
        log.warning("Could not cache tile %s: %s", path, exc)
    return png
