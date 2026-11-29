"""Copernicus Data Space STAC catalogue: the latest images over a zone, with dates and cloud cover.

No key needed. Used to show users how fresh each satellite input is, instead of guessing.
"""
from __future__ import annotations

import json
import logging
import ssl
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

log = logging.getLogger("catalogue")

STAC_SEARCH_URL = "https://stac.dataspace.copernicus.eu/v1/search"
TIMEOUT_S = 30

# (key, STAC collection, how far back to look, extra filter on item properties)
COLLECTIONS = [
    ("sentinel-2", "sentinel-2-l2a", 45, None),
    ("sentinel-1", "sentinel-1-grd", 20, None),
    ("sentinel-3-night", "sentinel-3-sl-2-lst-ntc", 20, ("sat:orbit_state", "ascending")),
    ("sentinel-5p", "sentinel-5p-l2-co-nrti", 14, None),
]


def _search(collection: str, geometry: dict, start: datetime, end: datetime, limit: int) -> List[dict]:
    body = {
        "collections": [collection],
        "intersects": geometry,
        "datetime": f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "limit": limit,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    }
    req = urllib.request.Request(STAC_SEARCH_URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S, context=ssl.create_default_context()) as resp:
        return json.loads(resp.read().decode()).get("features", [])


def summarise(items: List[dict], prop_filter: Optional[tuple] = None) -> dict:
    """Latest acquisition, its cloud cover, and the number of images in the window."""
    if prop_filter:
        items = [i for i in items if i.get("properties", {}).get(prop_filter[0]) == prop_filter[1]]
    if not items:
        return {"latest": None, "cloud_cover_pct": None, "count": 0, "latest_clear": None}
    props = [i["properties"] for i in items]
    clear = [p for p in props if p.get("eo:cloud_cover") is not None and p["eo:cloud_cover"] <= 40]
    return {
        "latest": props[0].get("datetime"),
        "cloud_cover_pct": props[0].get("eo:cloud_cover"),
        "count": len(props),
        "latest_clear": clear[0].get("datetime") if clear else None,
    }


def latest_scenes(geometry: dict, now: Optional[datetime] = None) -> Dict[str, dict]:
    """For each satellite: the latest image over the geometry. A failed lookup gives {"error": ...}."""
    now = now or datetime.now(timezone.utc)
    out: Dict[str, dict] = {}
    for key, collection, days, prop_filter in COLLECTIONS:
        try:
            out[key] = {"collection": collection, **summarise(_search(collection, geometry, now - timedelta(days=days), now, 30), prop_filter)}
        except Exception as exc:
            log.warning("STAC search failed for %s: %s", collection, exc)
            out[key] = {"collection": collection, "error": str(exc)[:120]}
    return out
