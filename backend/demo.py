"""Demo data and rules for the peat fire monitoring backend.

Everything here is made-up template data for demonstrations:
- zones and simulated devices around a drained peatland near Baryshivka (Kyiv oblast);
- simulated readings are a pure function of time, so history and "now" always agree
  and nothing has to run in the background;
- one simulated device (sim-03) loops through a smouldering scenario: ok -> watch -> suspect;
- real devices (the ESP8266 node) POST their readings and are kept in memory.

Thresholds are demo values, not calibrated.
"""
from __future__ import annotations

import csv
import io
import logging
import math
import os
import time
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, List, Optional, Tuple

import copernicus_service

log = logging.getLogger("demo")

# ---------------------------------------------------------------------------
# Demo thresholds (uncalibrated)
# ---------------------------------------------------------------------------
DRY_THRESHOLD_PCT = 35.0  # water level below this = dry peat
HEAT_THRESHOLD_C = 35.0  # air temperature above this = heat anomaly
LOW_HUMIDITY_PCT = 30.0  # air humidity below this
HOTSPOT_RADIUS_M = 1000.0  # satellite hotspot counts if this close
HOTSPOT_MAX_AGE_H = 24.0
OFFLINE_AFTER_S = 600  # no reading for 10 minutes = offline

STEP_S = 30  # simulated devices "send" every 30 s

# sim-03 scenario, counted from server start (or POST /api/v1/demo/restart), repeating:
# 0-1 min ok, 1-3 min watch (peat dries), 3-7 min suspect (heat + satellite hotspot), 7-8 min ok.
SCENARIO_PHASES = [("ok", 60), ("watch", 120), ("suspect", 240), ("ok", 60)]
SCENARIO_PERIOD_S = sum(s for _, s in SCENARIO_PHASES)
SCENARIO_START = datetime.now(timezone.utc)


def restart_scenario() -> None:
    global SCENARIO_START
    SCENARIO_START = datetime.now(timezone.utc)

# HW-038 calibration used when a device sends only the raw ADC value (ESP8266 A0: 0..1023).
WATER_RAW_DRY = int(os.getenv("WATER_RAW_DRY", "20"))
WATER_RAW_WET = int(os.getenv("WATER_RAW_WET", "700"))

# New devices a node may register by posting (protects the demo on shared Wi-Fi).
MAX_DEVICES = int(os.getenv("MAX_DEVICES", "20"))

# Show real devices at their GPS position when they have a fix (default: keep them at the
# configured position inside their demo zone, so the demo map stays tidy).
USE_GPS_POSITION = os.getenv("USE_GPS_POSITION", "0") == "1"

DISCLAIMER = "Demo assessment with uncalibrated thresholds. Not a confirmation of fire."
STATUS_ORDER = {"suspect": 0, "watch": 1, "offline": 2, "ok": 3}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Template zones and devices
# ---------------------------------------------------------------------------
# Polygons as [lon, lat] rings (GeoJSON order).
ZONES: List[dict] = [
    {
        "zone_id": "zone-north",
        "name": "North bog",
        "ring": [[31.268, 50.385], [31.290, 50.378], [31.325, 50.385], [31.310, 50.402], [31.270, 50.395], [31.268, 50.385]],
    },
    {
        "zone_id": "zone-floodplain",
        "name": "Trubizh floodplain",
        "ring": [[31.325, 50.385], [31.370, 50.382], [31.360, 50.398], [31.310, 50.402], [31.325, 50.385]],
    },
    {
        "zone_id": "zone-quarry",
        "name": "Old peat quarry",
        "ring": [[31.262, 50.365], [31.275, 50.350], [31.300, 50.355], [31.290, 50.378], [31.268, 50.385], [31.262, 50.365]],
    },
    {
        "zone_id": "zone-forest",
        "name": "Forest edge",
        "ring": [[31.290, 50.378], [31.300, 50.355], [31.320, 50.358], [31.365, 50.355], [31.370, 50.382], [31.325, 50.385], [31.290, 50.378]],
    },
]


@dataclass
class Device:
    device_id: str
    name: str
    lat: float
    lon: float
    is_simulated: bool
    profile: str = "normal"  # simulated behaviour: normal | drying | scenario | silent
    battery_v: Optional[float] = None
    readings: Deque[dict] = field(default_factory=lambda: deque(maxlen=5000))  # real devices only


DEVICES: Dict[str, Device] = {
    d.device_id: d
    for d in [
        # The real ESP8266 node: offline until it posts its first reading.
        Device("node-01", "Node 01", 50.3890, 31.2950, is_simulated=False),
        Device("sim-02", "Node 02", 50.3920, 31.2800, is_simulated=True, profile="normal", battery_v=3.95),
        Device("sim-03", "Node 03", 50.3930, 31.3400, is_simulated=True, profile="scenario", battery_v=3.88),
        Device("sim-04", "Node 04", 50.3890, 31.3550, is_simulated=True, profile="normal", battery_v=4.02),
        Device("sim-05", "Node 05", 50.3670, 31.2800, is_simulated=True, profile="drying", battery_v=3.71),
        Device("sim-06", "Node 06", 50.3700, 31.3300, is_simulated=True, profile="normal", battery_v=3.99),
        Device("sim-07", "Node 07", 50.3620, 31.3500, is_simulated=True, profile="silent", battery_v=3.41),
    ]
}


# ---------------------------------------------------------------------------
# Simulated readings: deterministic functions of time
# ---------------------------------------------------------------------------
def _noise(seed: str, step: int) -> float:
    """Repeatable pseudo-noise in [-1, 1] for a device and a time step."""
    h = hash((seed, step)) & 0xFFFFFFFF
    return (h / 0xFFFFFFFF) * 2 - 1


def _diurnal(t: datetime) -> float:
    """-1 at night, +1 around 15:00 local-ish (UTC+2)."""
    hour = (t.hour + 2 + t.minute / 60) % 24
    return math.sin((hour - 9) / 24 * 2 * math.pi)


def _scenario_phase(t: datetime) -> Tuple[str, float]:
    """sim-03 scenario phase at time t ("normal" before the scenario started) and progress 0..1 in it."""
    elapsed = (t - SCENARIO_START).total_seconds()
    if elapsed < 0:
        return "normal", 0.0
    s = elapsed % SCENARIO_PERIOD_S
    for name, length in SCENARIO_PHASES:
        if s < length:
            return name, s / length
        s -= length
    return "ok", 0.0


def simulated_reading(d: Device, t: datetime) -> dict:
    step = int(t.timestamp()) // STEP_S
    di = _diurnal(t)
    temp = 19 + 5 * di + 0.4 * _noise(d.device_id + "t", step)
    hum = 64 - 14 * di + 1.5 * _noise(d.device_id + "h", step)
    water = 58 + 4 * math.sin(t.timestamp() / 20000 + len(d.device_id)) + 0.6 * _noise(d.device_id + "w", step)

    if d.profile == "drying":
        water = 30 + 2 * math.sin(t.timestamp() / 15000) + 0.5 * _noise(d.device_id + "w", step)
        hum -= 10
    elif d.profile == "scenario":
        phase, p = _scenario_phase(t)
        if phase == "watch":  # the peat dries: water level falls below the threshold within ~30 s
            water = 52 - 24 * min(1.0, p * 4) + 0.4 * _noise(d.device_id + "w", step)
        elif phase == "suspect":  # still dry, heat anomaly builds up, humidity drops
            water = 28 + 0.4 * _noise(d.device_id + "w", step)
            temp = max(temp, 20) + 18 * min(1.0, p * 3)
            hum = min(hum, 50) - 30 * min(1.0, p * 3)

    water = max(0.0, min(100.0, water))
    raw = int(WATER_RAW_DRY + water / 100 * (WATER_RAW_WET - WATER_RAW_DRY))
    return {
        "received_at": t,
        "air_temp_c": round(temp, 1),
        "air_humidity_pct": round(max(5.0, min(100.0, hum)), 1),
        "water_level_pct": round(water, 1),
        "water_raw": raw,
        "lat": d.lat,
        "lon": d.lon,
        "gps_fix": True,
        "battery_v": d.battery_v,
    }


def _silent_until(t: datetime) -> datetime:
    """sim-07 stopped sending 25 minutes ago (shows the offline state)."""
    return t - timedelta(minutes=25)


def latest_reading(d: Device, t: Optional[datetime] = None) -> Optional[dict]:
    t = t or now_utc()
    if not d.is_simulated:
        # Newest first: most lookups are for "now", so this stops after one step.
        return next((r for r in reversed(d.readings) if r["received_at"] <= t), None)
    if d.profile == "silent":
        t = _silent_until(now_utc()) if t > _silent_until(now_utc()) else t
    snapped = datetime.fromtimestamp(int(t.timestamp()) // STEP_S * STEP_S, tz=timezone.utc)
    return simulated_reading(d, snapped)


def readings_between(d: Device, start: datetime, end: datetime) -> List[dict]:
    if not d.is_simulated:
        return [r for r in d.readings if start <= r["received_at"] <= end]
    if d.profile == "silent":
        end = min(end, _silent_until(now_utc()))
    out = []
    ts = int(start.timestamp()) // STEP_S * STEP_S + STEP_S
    while ts <= end.timestamp():
        out.append(simulated_reading(d, datetime.fromtimestamp(ts, tz=timezone.utc)))
        ts += STEP_S
    return out


# ---------------------------------------------------------------------------
# Real device ingest
# ---------------------------------------------------------------------------
def water_pct_from_raw(raw: Optional[float]) -> Optional[float]:
    if raw is None:
        return None
    pct = (raw - WATER_RAW_DRY) / (WATER_RAW_WET - WATER_RAW_DRY) * 100
    return round(max(0.0, min(100.0, pct)), 1)


class TooManyDevices(Exception):
    pass


def ingest(payload: dict) -> Device:
    """Store a reading posted by a real device. Unknown devices are registered on the fly."""
    did = payload["device_id"]
    # A position counts only with both coordinates; a half fix would break every map request.
    has_fix = bool(payload.get("gps_fix")) and payload.get("lat") is not None and payload.get("lon") is not None
    d = DEVICES.get(did)
    if d is None:
        if len(DEVICES) >= MAX_DEVICES:
            raise TooManyDevices(did)
        # New real device: place it at its GPS fix, otherwise in the North bog zone.
        d = Device(did, payload.get("name") or did, payload["lat"] if has_fix else 50.3880, payload["lon"] if has_fix else 31.2900, is_simulated=False)
        DEVICES[did] = d
    if payload.get("name"):
        d.name = payload["name"]
    if USE_GPS_POSITION and has_fix:
        d.lat, d.lon = payload["lat"], payload["lon"]
    water = payload.get("water_level_pct")
    if water is None:
        water = water_pct_from_raw(payload.get("water_raw"))
    d.readings.append(
        {
            "received_at": now_utc(),
            "air_temp_c": payload.get("air_temp_c"),
            "air_humidity_pct": payload.get("air_humidity_pct"),
            "water_level_pct": water,
            "water_raw": payload.get("water_raw"),
            "lat": payload["lat"] if has_fix else d.lat,
            "lon": payload["lon"] if has_fix else d.lon,
            "gps_fix": has_fix,
            "battery_v": payload.get("battery_v"),
        }
    )
    d.battery_v = payload.get("battery_v")
    return d


# ---------------------------------------------------------------------------
# Satellite (template VIIRS hotspots)
# ---------------------------------------------------------------------------
def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


VIIRS_LIMITATIONS = "About 375 m resolution; clouds and smoke hide fire; smouldering underground fire is usually not visible."


# Real satellite data: NASA FIRMS (VIIRS active fires). Free MAP_KEY from the FIRMS website.
# Without a key the template hotspots below are used, so the demo always runs.
FIRMS_MAP_KEY = os.getenv("FIRMS_MAP_KEY", "").strip()
FIRMS_SOURCE = os.getenv("FIRMS_SOURCE", "VIIRS_SNPP_NRT")
FIRMS_CACHE_S = int(os.getenv("FIRMS_CACHE_S", "900"))  # FIRMS updates a few times a day; 15 min is plenty
FIRMS_TIMEOUT_S = 10
FIRMS_CONFIDENCE = {"l": "low", "n": "nominal", "h": "high"}
_firms_cache: dict = {"at": float("-inf"), "rows": []}


def zones_bbox(pad_deg: float = 0.1) -> Tuple[float, float, float, float]:
    """West, south, east, north around all zones, for the FIRMS area query."""
    lons = [p[0] for z in ZONES for p in z["ring"]]
    lats = [p[1] for z in ZONES for p in z["ring"]]
    return min(lons) - pad_deg, min(lats) - pad_deg, max(lons) + pad_deg, max(lats) + pad_deg


def parse_firms_csv(text: str) -> List[dict]:
    """FIRMS CSV rows -> hotspot dicts. Rows with missing or bad fields are skipped."""
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        try:
            acquired = datetime.strptime(f"{r['acq_date']} {int(r['acq_time']):04d}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
            frp = r.get("frp")
            rows.append(
                {
                    "lat": float(r["latitude"]),
                    "lon": float(r["longitude"]),
                    "acquired_at": acquired,
                    "source": "VIIRS (NASA FIRMS)",
                    "confidence": FIRMS_CONFIDENCE.get((r.get("confidence") or "").strip().lower(), "nominal"),
                    "frp_mw": float(frp) if frp else None,
                }
            )
        except (KeyError, ValueError, TypeError):
            continue
    return rows


def fetch_firms() -> List[dict]:
    """Hotspots for the zones from FIRMS, cached. Never raises: on error it keeps the last good rows."""
    if not FIRMS_MAP_KEY:
        return []
    if time.time() - _firms_cache["at"] < FIRMS_CACHE_S:
        return _firms_cache["rows"]
    west, south, east, north = zones_bbox()
    # The key is in the URL: never log the URL itself.
    url = (
        f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{FIRMS_MAP_KEY}/{FIRMS_SOURCE}/"
        f"{west:.3f},{south:.3f},{east:.3f},{north:.3f}/2"
    )
    try:
        with urllib.request.urlopen(url, timeout=FIRMS_TIMEOUT_S) as resp:
            rows = parse_firms_csv(resp.read().decode("utf-8", "replace"))
    except Exception as exc:  # network, bad key, FIRMS outage: show what we had
        log.warning("FIRMS request failed (%s); using the last good data", type(exc).__name__)
        rows = _firms_cache["rows"]
    _firms_cache.update(at=time.time(), rows=rows)
    return rows


def hotspots(t: Optional[datetime] = None) -> List[dict]:
    """Real FIRMS hotspots when a key is set (last 72 h); otherwise the template hotspots."""
    t = t or now_utc()
    if FIRMS_MAP_KEY:
        return [h for h in fetch_firms() if (t - h["acquired_at"]).total_seconds() <= 72 * 3600]
    return _template_hotspots(t)


def _template_hotspots(t: datetime) -> List[dict]:
    """A distant old hotspot, plus one ~600 m from sim-03 from 1 min into its suspect phase."""
    t = t or now_utc()
    out = [
        {"lat": 50.3320, "lon": 31.4100, "acquired_at": t - timedelta(hours=30), "source": "VIIRS (NASA FIRMS)", "confidence": "low", "frp_mw": 2.3},
    ]
    phase, p = _scenario_phase(t)
    suspect_len = dict(SCENARIO_PHASES)["suspect"]
    if phase == "suspect" and p * suspect_len >= 60:
        acquired = t - timedelta(seconds=p * suspect_len - 60)
        out.append({"lat": 50.3975, "lon": 31.3445, "acquired_at": acquired, "source": "VIIRS (NASA FIRMS)", "confidence": "nominal", "frp_mw": 6.1})
    return out


def last_pass(t: datetime) -> datetime:
    """VIIRS passes roughly at 01:30 and 13:30 UTC (template schedule)."""
    for days in (0, 1):
        for h in (13, 1):
            cand = (t - timedelta(days=days)).replace(hour=h, minute=30, second=0, microsecond=0)
            if cand <= t:
                return cand
    return t - timedelta(hours=12)


def satellite_zone_assessment(zone_id: Optional[str]) -> Optional[dict]:
    if not zone_id:
        return None
    z = next((x for x in ZONES if x["zone_id"] == zone_id), None)
    if not z:
        return None
    geom = {"type": "Polygon", "coordinates": [z["ring"]]}
    try:
        return copernicus_service.assess_zone_fire_risk(z["zone_id"], z["name"], geom)
    except Exception as exc:
        log.warning("Copernicus assessment error for %s: %s", zone_id, exc)
        return None


def satellite_all_zones(force_refresh: bool = False) -> List[dict]:
    out = []
    for z in ZONES:
        geom = {"type": "Polygon", "coordinates": [z["ring"]]}
        try:
            r = copernicus_service.assess_zone_fire_risk(z["zone_id"], z["name"], geom, force_refresh=force_refresh)
            out.append(r)
        except Exception as exc:
            log.warning("Copernicus error for %s: %s", z["zone_id"], exc)
    return out


def satellite_for(d: Device) -> dict:
    t = now_utc()
    near = []
    for h in hotspots(t):
        dist = distance_m(d.lat, d.lon, h["lat"], h["lon"])
        if dist <= 5000:
            age_h = (t - h["acquired_at"]).total_seconds() / 3600
            near.append(
                {
                    "lat": h["lat"],
                    "lon": h["lon"],
                    "acquired_at": iso(h["acquired_at"]),
                    "age_hours": round(age_h, 1),
                    "distance_m": round(dist),
                    "confidence": h["confidence"],
                    "frp_mw": h["frp_mw"],
                    "source": h["source"],
                    "limitations": VIIRS_LIMITATIONS,
                }
            )
    pass_age_h = (t - last_pass(t)).total_seconds() / 3600
    zid = zone_of(d)
    copernicus_data = satellite_zone_assessment(zid)
    return {
        "hotspots": sorted(near, key=lambda h: h["distance_m"]),
        "coverage": {"last_hotspot_pass_age_h": round(pass_age_h, 1), "last_scene_age_h": 30.0, "cloud_cover_pct": 20, "source": "Copernicus & VIIRS"},
        "freshness": "fresh" if pass_age_h <= 24 else "stale" if pass_age_h <= 72 else "old",
        "stale_cache": False,
        "copernicus": copernicus_data,
    }


# ---------------------------------------------------------------------------
# Assessment
# ---------------------------------------------------------------------------
def assess(d: Device, t: Optional[datetime] = None) -> dict:
    t = t or now_utc()
    r = latest_reading(d, t)
    base = {"device_id": d.device_id, "name": d.name, "is_simulated": d.is_simulated, "disclaimer": DISCLAIMER, "assessed_at": iso(t)}
    if r is None or (t - r["received_at"]).total_seconds() > OFFLINE_AFTER_S:
        mins = None if r is None else int((t - r["received_at"]).total_seconds() // 60)
        reason = "The sensor has not sent anything yet." if r is None else f"No message from the sensor for {mins} min."
        return {**base, "status": "offline", "confidence": None, "reasons": [reason], "signals": {}}

    water, temp, hum = r.get("water_level_pct"), r.get("air_temp_c"), r.get("air_humidity_pct")
    near_m = None
    for h in hotspots(t):
        age_h = (t - h["acquired_at"]).total_seconds() / 3600
        dist = distance_m(d.lat, d.lon, h["lat"], h["lon"])
        if age_h <= HOTSPOT_MAX_AGE_H and dist <= HOTSPOT_RADIUS_M and (near_m is None or dist < near_m):
            near_m = dist

    signals = {
        "C_DRY": {"fired": water is not None and water < DRY_THRESHOLD_PCT, "value": water, "threshold": DRY_THRESHOLD_PCT},
        "I_HEAT": {"fired": temp is not None and temp > HEAT_THRESHOLD_C, "value": temp, "threshold": HEAT_THRESHOLD_C},
        "I_LOW_HUMIDITY": {"fired": hum is not None and hum < LOW_HUMIDITY_PCT, "value": hum, "threshold": LOW_HUMIDITY_PCT},
        "I_HOTSPOT": {"fired": near_m is not None, "value": None if near_m is None else round(near_m), "threshold": HOTSPOT_RADIUS_M},
    }
    fired = [k for k, s in signals.items() if s["fired"]]
    reasons = []
    if signals["C_DRY"]["fired"]:
        reasons.append(f"The peat is dry: water {water:.0f} % (dry below {DRY_THRESHOLD_PCT:.0f} %).")
    if signals["I_HEAT"]["fired"]:
        reasons.append(f"The air is hot: {temp:.1f} °C (hot above {HEAT_THRESHOLD_C:.0f} °C).")
    if signals["I_LOW_HUMIDITY"]["fired"]:
        reasons.append(f"The air is dry: humidity {hum:.0f} % (dry below {LOW_HUMIDITY_PCT:.0f} %).")
    if signals["I_HOTSPOT"]["fired"]:
        reasons.append(f"A satellite saw heat {near_m:.0f} m away in the last {HOTSPOT_MAX_AGE_H:.0f} h.")

    heat = signals["I_HEAT"]["fired"]
    dry = signals["C_DRY"]["fired"] or signals["I_LOW_HUMIDITY"]["fired"]
    hot = signals["I_HOTSPOT"]["fired"]
    if (heat and (dry or hot)) or (hot and signals["C_DRY"]["fired"]):
        status, confidence = "suspect", min(0.9, 0.5 + 0.1 * len(fired))
    elif fired:
        status, confidence = "watch", 0.5
    else:
        status, confidence = "ok", 0.6
        reasons.append("Water and air are within normal range.")
    return {**base, "status": status, "confidence": round(confidence, 2), "reasons": reasons, "signals": signals}


# ---------------------------------------------------------------------------
# Zones
# ---------------------------------------------------------------------------
def point_in_ring(lon: float, lat: float, ring: List[List[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def ring_area_ha(ring: List[List[float]]) -> float:
    lat0 = math.radians(sum(p[1] for p in ring) / len(ring))
    pts = [(p[0] * 111320 * math.cos(lat0), p[1] * 110574) for p in ring]
    area = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        area += x1 * y2 - x2 * y1
    return abs(area) / 2 / 10000


def zone_of(d: Device) -> Optional[str]:
    for z in ZONES:
        if point_in_ring(d.lon, d.lat, z["ring"]):
            return z["zone_id"]
    return None


def zones_geojson(assessments: Dict[str, dict]) -> dict:
    features = []
    for z in ZONES:
        members = [d for d in DEVICES.values() if zone_of(d) == z["zone_id"]]
        if members:
            # Worst status among devices that are reporting; "offline" only if none of them are.
            reporting = [d for d in members if assessments[d.device_id]["status"] != "offline"] or members
            worst = min(reporting, key=lambda d: STATUS_ORDER[assessments[d.device_id]["status"]])
            wa = assessments[worst.device_id]
            status, confidence = wa["status"], wa["confidence"]
            reasons = [f"{d.name}: {r}" for d in members if assessments[d.device_id]["status"] != "ok" for r in assessments[d.device_id]["reasons"]]
        else:
            status, confidence, reasons = "empty", None, []
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [z["ring"]]},
                "properties": {
                    "zone_id": z["zone_id"],
                    "name": z["name"],
                    "status": status,
                    "confidence": confidence,
                    "reasons": reasons,
                    "area_ha": round(ring_area_ha(z["ring"])),
                    "device_ids": [d.device_id for d in members],
                    "assessed_at": iso(now_utc()),
                    "copernicus": satellite_zone_assessment(z["zone_id"]),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


# ---------------------------------------------------------------------------
# Alerts: derived from each device's status history over the last 24 h
# ---------------------------------------------------------------------------
def alerts(hours: int = 24, step_min: int = 2) -> List[dict]:
    t_end = now_utc()
    out = []
    for d in DEVICES.values():
        open_alert = None
        t = t_end - timedelta(hours=hours)
        while t <= t_end:
            a = assess(d, t)
            active = a["status"] in ("watch", "suspect")
            if active and open_alert is None:
                open_alert = {"device_id": d.device_id, "device_name": d.name, "level": a["status"], "opened_at": t, "closed_at": None, "acknowledged": False, "description": " ".join(a["reasons"])}
            elif active and open_alert is not None and a["status"] == "suspect" and open_alert["level"] == "watch":
                open_alert["level"], open_alert["description"] = "suspect", " ".join(a["reasons"])
            elif not active and open_alert is not None:
                open_alert["closed_at"] = t
                out.append(open_alert)
                open_alert = None
            t += timedelta(minutes=step_min)
        if open_alert is not None:
            out.append(open_alert)
    out.sort(key=lambda a: (a["closed_at"] is not None, -a["opened_at"].timestamp()))
    for i, a in enumerate(out, 1):
        a["id"] = i
        a["opened_at"] = iso(a["opened_at"])
        a["closed_at"] = iso(a["closed_at"]) if a["closed_at"] else None
    return out
