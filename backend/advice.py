"""Decision support per zone: where to add a ground sensor, and how urgent rewetting is.

Peat mask: the zone outline (OpenStreetMap natural=wetland) limits both; nothing outside it is used.
All weights and limits are demo values, not calibrated.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

GRID = 16  # Sentinel-2 NDMI grid per zone (pixels over the zone's bounding box)
WEIGHTS = {"dryness": 0.6, "distance": 0.4}
MAX_SUGGESTIONS = 2
MIN_SPACING_M = 150.0


def _inside(lon: float, lat: float, ring: Sequence[Sequence[float]]) -> bool:
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _dist_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    (la1, lo1), (la2, lo2) = a, b
    return math.hypot((la1 - la2) * 111_000, (lo1 - lo2) * 111_000 * math.cos(math.radians((la1 + la2) / 2)))


def cell_centres(ring: Sequence[Sequence[float]], n: int = GRID) -> List[Tuple[float, float]]:
    """Centres (lat, lon) of an n x n grid over the ring's bounding box, row-major from the north-west,
    the same order as Sentinel Hub output pixels."""
    lons, lats = [p[0] for p in ring], [p[1] for p in ring]
    w, e, s, nth = min(lons), max(lons), min(lats), max(lats)
    return [(nth - (r + 0.5) * (nth - s) / n, w + (c + 0.5) * (e - w) / n) for r in range(n) for c in range(n)]


def sensor_placement(ring: Sequence[Sequence[float]], sensors: List[Tuple[float, float]], ndmi: Optional[List[Optional[float]]]) -> dict:
    """Score each peat cell: drier (lower NDMI) and farther from existing sensors is better.
    Without NDMI (no Copernicus access), only distance is used and dryness is marked unavailable."""
    centres = cell_centres(ring)
    have_ndmi = bool(ndmi) and len(ndmi) == len(centres) and any(v is not None for v in ndmi)
    cells = []
    for i, (lat, lon) in enumerate(centres):
        if not _inside(lon, lat, ring):  # peat mask
            continue
        v = ndmi[i] if have_ndmi else None
        if have_ndmi and v is None:  # cloud or no data: cannot judge this cell
            continue
        cells.append({"lat": lat, "lon": lon, "ndmi": v})
    if not cells:
        return {"suggestions": [], "factors": {"dryness": "unavailable" if not have_ndmi else "used", "distance": "used"}, "weights": WEIGHTS}
    span = max(_dist_m((c["lat"], c["lon"]), (d["lat"], d["lon"])) for c in cells for d in cells) or 1.0
    for c in cells:
        near = min((_dist_m((c["lat"], c["lon"]), s) for s in sensors), default=span)
        c["distance_m"] = round(near)
        dist_score = min(1.0, near / span)
        dry_score = min(1.0, max(0.0, (0.30 - c["ndmi"]) / 0.5)) if c["ndmi"] is not None else None
        c["score"] = round(WEIGHTS["dryness"] * dry_score + WEIGHTS["distance"] * dist_score if dry_score is not None else dist_score, 3)
    picks: List[dict] = []
    for c in sorted(cells, key=lambda c: -c["score"]):
        if all(_dist_m((c["lat"], c["lon"]), (p["lat"], p["lon"])) >= MIN_SPACING_M for p in picks):
            picks.append({**c, "lat": round(c["lat"], 5), "lon": round(c["lon"], 5), "ndmi": None if c["ndmi"] is None else round(c["ndmi"], 3)})
        if len(picks) == MAX_SUGGESTIONS:
            break
    return {"suggestions": picks, "factors": {"dryness": "used" if have_ndmi else "unavailable", "distance": "used"}, "weights": WEIGHTS}


# Rewetting: the three signs that the peat is losing water.
def rewetting(water_pct: Optional[float], water_limit: float, satellite_dry: Optional[bool], rain_30d_mm: Optional[float], rain_limit: float) -> dict:
    """How urgent it is to raise the water table in this zone (block or close drainage ditches)."""
    signs = {
        "sensor_water_low": None if water_pct is None else water_pct < water_limit,
        "satellite_dry": satellite_dry,
        "dry_weather": None if rain_30d_mm is None else rain_30d_mm < rain_limit,
    }
    known = [v for v in signs.values() if v is not None]
    fired = sum(1 for v in known if v)
    if fired >= 2 and signs["sensor_water_low"]:
        priority = "high"
    elif fired >= 2 or signs["sensor_water_low"]:
        priority = "medium"
    else:
        priority = "low"
    return {"priority": priority, "signs": signs, "water_level_pct": water_pct, "rain_30d_mm": rain_30d_mm, "known_signs": len(known)}
