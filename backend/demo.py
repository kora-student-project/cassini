"""Demo data and rules for the peat fire monitoring backend.

Everything here is made-up template data for demonstrations:
- zones and simulated devices on real bogs (OpenStreetMap outlines) near Baryshivka (Kyiv oblast);
- simulated readings are a pure function of time, so history and "now" always agree
  and nothing has to run in the background;
- one simulated device (sim-03) loops through a smouldering scenario: ok -> watch -> suspect;
- real devices (the ESP8266 node) POST their readings and are kept in memory.

Thresholds are demo values, not calibrated.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import threading
import time
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

import advice
import catalogue
import copernicus_service
import weather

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
# Peatland outlines from OpenStreetMap (natural=wetland, © OpenStreetMap contributors, ODbL),
# simplified to under 60 points: bogs of the Trubizh river basin around Baryshivka (Kyiv oblast).
# Named after the nearest village. Polygons are [lon, lat] rings (GeoJSON order).
ZONES: List[dict] = [
    {
        "zone_id": "zone-paryshkiv",
        "name": "Paryshkiv bog",
        "ring": [[31.41106, 50.39715], [31.40983, 50.39838], [31.40957, 50.39925], [31.40911, 50.39886], [31.40811, 50.39871], [31.40778, 50.39915], [31.4079, 50.39979], [31.40938, 50.39974], [31.40888, 50.40063], [31.41005, 50.3998], [31.41086, 50.39937], [31.41233, 50.40075], [31.41486, 50.39992], [31.41642, 50.40071], [31.41696, 50.40033], [31.4185, 50.40013], [31.41955, 50.39991], [31.4196, 50.39855], [31.41996, 50.39777], [31.42199, 50.39698], [31.42241, 50.39662], [31.42333, 50.3973], [31.42319, 50.39688], [31.42257, 50.39629], [31.4249, 50.39593], [31.42561, 50.39549], [31.42553, 50.39477], [31.42698, 50.39485], [31.42855, 50.39461], [31.42926, 50.39319], [31.43042, 50.39355], [31.43191, 50.3927], [31.43337, 50.39275], [31.43446, 50.39156], [31.43468, 50.3904], [31.42974, 50.38902], [31.42749, 50.38943], [31.42506, 50.38941], [31.42532, 50.38868], [31.42553, 50.38797], [31.42489, 50.38753], [31.42232, 50.38923], [31.41781, 50.3918], [31.4154, 50.39401], [31.41357, 50.39548], [31.41183, 50.39656], [31.41106, 50.39715]],
    },
    {
        "zone_id": "zone-lukashi",
        "name": "Lukashi bog",
        "ring": [[31.44835, 50.4427], [31.44632, 50.44316], [31.44652, 50.44355], [31.4468, 50.44419], [31.44632, 50.44466], [31.44664, 50.4448], [31.44725, 50.44536], [31.44772, 50.44648], [31.44734, 50.44738], [31.44775, 50.44794], [31.44761, 50.44904], [31.44738, 50.44953], [31.44757, 50.45075], [31.44655, 50.45339], [31.44688, 50.45437], [31.44713, 50.45488], [31.44719, 50.45524], [31.44548, 50.45718], [31.44557, 50.45746], [31.4451, 50.45809], [31.44592, 50.45828], [31.44632, 50.45799], [31.4468, 50.45793], [31.44705, 50.45724], [31.44738, 50.45679], [31.44795, 50.45543], [31.44858, 50.45483], [31.44871, 50.4538], [31.44861, 50.45319], [31.44922, 50.45143], [31.45016, 50.45097], [31.45135, 50.45073], [31.4512, 50.45049], [31.45046, 50.45033], [31.44991, 50.44978], [31.45039, 50.44932], [31.44981, 50.449], [31.44978, 50.44842], [31.44956, 50.44788], [31.44921, 50.44758], [31.44965, 50.44675], [31.44968, 50.44596], [31.44979, 50.44514], [31.4493, 50.44459], [31.44875, 50.44408], [31.44843, 50.44277], [31.44835, 50.4427]],
    },
    {
        "zone_id": "zone-rudnytske",
        "name": "Rudnytske bog",
        "ring": [[31.3659, 50.43392], [31.36809, 50.43644], [31.3729, 50.43471], [31.37105, 50.43224], [31.3659, 50.43392]],
    },
    {
        "zone_id": "zone-dymivka",
        "name": "Dymivka bog",
        "ring": [[31.18595, 50.44455], [31.18596, 50.44437], [31.18602, 50.44423], [31.18639, 50.44398], [31.18664, 50.44394], [31.18699, 50.44415], [31.18723, 50.44436], [31.18561, 50.44533], [31.18515, 50.44567], [31.18349, 50.44669], [31.18317, 50.4469], [31.18305, 50.4469], [31.183, 50.44674], [31.18288, 50.44662], [31.18261, 50.44664], [31.18235, 50.44683], [31.18227, 50.44699], [31.18245, 50.44722], [31.18237, 50.44743], [31.18173, 50.4479], [31.18143, 50.44793], [31.17952, 50.44702], [31.17864, 50.44659], [31.17837, 50.44656], [31.17843, 50.44646], [31.1783, 50.44632], [31.1781, 50.4462], [31.17784, 50.44624], [31.17747, 50.44615], [31.17701, 50.44597], [31.177, 50.44589], [31.17715, 50.44586], [31.17751, 50.44598], [31.17787, 50.44602], [31.17817, 50.44596], [31.17852, 50.44578], [31.17869, 50.4456], [31.179, 50.44535], [31.17915, 50.44513], [31.17957, 50.44496], [31.18053, 50.44479], [31.18165, 50.44478], [31.18195, 50.44484], [31.18232, 50.44516], [31.18252, 50.44517], [31.18266, 50.44507], [31.18286, 50.44507], [31.18331, 50.44524], [31.18361, 50.44519], [31.18384, 50.44501], [31.18384, 50.44473], [31.18404, 50.44474], [31.18441, 50.44481], [31.18467, 50.44476], [31.18515, 50.44478], [31.18548, 50.44462], [31.18592, 50.44457], [31.18595, 50.44455]],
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
        Device("node-01", "Node 01", 50.3923, 31.4228, is_simulated=False),
        Device("sim-02", "Node 02", 50.3995, 31.4129, is_simulated=True, profile="normal", battery_v=3.95),
        Device("sim-03", "Node 03", 50.3899, 31.4326, is_simulated=True, profile="scenario", battery_v=3.88),
        Device("sim-04", "Node 04", 50.4522, 31.4473, is_simulated=True, profile="normal", battery_v=4.02),
        Device("sim-05", "Node 05", 50.4342, 31.3695, is_simulated=True, profile="drying", battery_v=3.71),
        Device("sim-06", "Node 06", 50.446, 31.1808, is_simulated=True, profile="normal", battery_v=3.99),
        Device("sim-07", "Node 07", 50.4431, 31.448, is_simulated=True, profile="silent", battery_v=3.41),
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
        # New real device: place it at its GPS fix, otherwise in the Paryshkiv bog zone.
        d = Device(did, payload.get("name") or did, payload["lat"] if has_fix else 50.3923, payload["lon"] if has_fix else 31.4228, is_simulated=False)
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
            # GNSS details from the node: fix quality 2 = differential (SBAS, i.e. EGNOS over Europe)
            "gnss_fix_quality": payload.get("gnss_fix_quality"),
            "egnos": payload.get("gnss_fix_quality") == 2 if payload.get("gnss_fix_quality") is not None else None,
            "satellites_used": payload.get("satellites_used"),
            "galileo_in_view": payload.get("galileo_in_view"),
            "galileo_enabled": payload.get("galileo_enabled"),
            "sbas_enabled": payload.get("sbas_enabled"),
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
        out.append({"lat": 50.3944, "lon": 31.4366, "acquired_at": acquired, "source": "VIIRS (NASA FIRMS)", "confidence": "nominal", "frp_mw": 6.1})
    return out


def last_pass(t: datetime) -> datetime:
    """VIIRS passes roughly at 01:30 and 13:30 UTC (template schedule)."""
    for days in (0, 1):
        for h in (13, 1):
            cand = (t - timedelta(days=days)).replace(hour=h, minute=30, second=0, microsecond=0)
            if cand <= t:
                return cand
    return t - timedelta(hours=12)


# ---------------------------------------------------------------------------
# Satellite fire risk per zone (Copernicus: Sentinel-1, -2, -3, -5P)
# ---------------------------------------------------------------------------
# Where the numbers come from, best first:
#   "live":    Copernicus credentials are set; a background thread re-analyses every zone
#              every SATELLITE_REFRESH_S and saves the result to satellite_report.json;
#   "saved":   no credentials, but satellite_report.json from an earlier run exists;
#   "example": neither; made-up values so the demo still shows a risk map (marked as such).
SAT_REPORT_PATH = Path(__file__).resolve().parent / "satellite_report.json"
SAT_REFRESH_S = int(os.getenv("SATELLITE_REFRESH_S", "21600"))  # 6 h: moisture, gas and night heat change slowly
SAT_SOURCE_TEXT = {
    "live": "Copernicus Sentinel-1, -2, -3, -5P",
    "saved": "Copernicus Sentinel-1, -2, -3, -5P (saved analysis)",
    "example": "Example values: Copernicus credentials are not set",
}
_EXAMPLE_SATELLITE = {  # zone_id: (NDMI, radar VV dB, CO %, CH4 %, night heat K)
    "zone-paryshkiv": (0.08, -12.5, 6.0, 0.3, 0.9),
    "zone-lukashi": (0.21, -11.0, 4.0, 0.2, 0.3),
    "zone-rudnytske": (0.03, -15.2, 27.0, 1.4, 1.4),
    "zone-dymivka": (0.18, -11.8, 3.0, None, 0.4),
}
_sat: dict = {"source": "example", "zones": {}}
# Keyless context per zone, refreshed in the background: ERA5-Land weather and the latest images (STAC).
_context: Dict[str, dict] = {}


def zone_geometry(z: dict) -> dict:
    return {"type": "Polygon", "coordinates": [z["ring"]]}


def zone_centre(z: dict) -> Tuple[float, float]:
    pts = z["ring"][:-1]
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)


def _example_satellite() -> Dict[str, dict]:
    t = now_utc().replace(minute=0, second=0, microsecond=0)
    out = {}
    for zid, (ndmi, vv, co, ch4, dt) in _EXAMPLE_SATELLITE.items():
        name = next(z["name"] for z in ZONES if z["zone_id"] == zid)
        moisture = {"mean_ndmi": ndmi, "is_dry_risk": ndmi < 0.10, "mean_vv_db": vv, "is_radar_dry": vv < copernicus_service.RADAR_DRY_DB}
        gas = {"co_anomaly_pct": co, "has_gas_anomaly": co >= 20.0, "ch4_anomaly_pct": ch4,
               "has_ch4_anomaly": ch4 is not None and ch4 >= copernicus_service.CH4_ANOMALY_PCT}
        thermal = {"delta_temp_k": dt, "has_thermal_spike": dt >= 2.5}
        out[zid] = copernicus_service.classify(zid, name, moisture, gas, thermal, t, _context.get(zid, {}).get("weather"))
    return out


def _load_saved_satellite() -> Dict[str, dict]:
    try:
        rows = json.loads(SAT_REPORT_PATH.read_text(encoding="utf-8"))
        known = {z["zone_id"] for z in ZONES}  # an analysis of zones that no longer exist is ignored
        return {r["zone_id"]: r for r in rows if r.get("zone_id") in known and r.get("status") in ("suspect", "watch", "ok")}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        if SAT_REPORT_PATH.exists():
            log.warning("Could not read %s: %s", SAT_REPORT_PATH.name, exc)
        return {}


def refresh_context() -> None:
    """Weather (ERA5-Land) and latest images (STAC) for every zone. No keys; keeps old values on failure."""
    for z in ZONES:
        ctx = _context.setdefault(z["zone_id"], {})
        w = weather.zone_weather(*zone_centre(z))
        if w:
            ctx["weather"] = w
        scenes = catalogue.latest_scenes(zone_geometry(z))
        if any("error" not in v for v in scenes.values()):
            ctx["scenes"] = scenes


def refresh_satellite() -> None:
    """Analyse every zone with Copernicus now (slow: a few minutes). Keeps the old result per zone on error."""
    fresh = dict(_sat["zones"]) if _sat["source"] == "live" else {}
    for z in ZONES:
        zid, geom = z["zone_id"], zone_geometry(z)
        try:
            r = copernicus_service.assess_zone_fire_risk(zid, z["name"], geom, force_refresh=True, weather=_context.get(zid, {}).get("weather"))
        except Exception as exc:  # network, auth or quota: keep what we had
            log.warning("Copernicus analysis failed for %s: %s", zid, exc)
            continue
        try:
            r["ndmi_grid"] = copernicus_service.fetch_ndmi_grid(geom)
        except Exception as exc:
            log.warning("NDMI grid failed for %s: %s", zid, exc)
        r["scenes"] = _context.get(zid, {}).get("scenes")
        fresh[zid] = r
    if not fresh:
        return
    _sat.update(source="live", zones=fresh)
    try:
        SAT_REPORT_PATH.write_text(json.dumps(list(fresh.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("Could not save %s: %s", SAT_REPORT_PATH.name, exc)


def _satellite_loop() -> None:
    while True:
        refresh_context()
        if copernicus_service.has_credentials():
            refresh_satellite()
        elif _sat["source"] == "example":
            _sat["zones"] = _example_satellite()  # now with real weather
        time.sleep(SAT_REFRESH_S)


def start_satellite(background: bool = True) -> None:
    """Pick the best available satellite data and keep it fresh in the background."""
    saved = _load_saved_satellite()
    if saved:
        _sat.update(source="saved", zones=saved)
    else:
        _sat.update(source="example", zones=_example_satellite())
    if background:
        threading.Thread(target=_satellite_loop, name="satellite", daemon=True).start()
    log.info("Satellite data: %s; Copernicus credentials %s", _sat["source"], "found" if copernicus_service.has_credentials() else "not set")


def _fmt_signed(v: float, digits: int = 0) -> str:
    return f"{v:+.{digits}f}"


def satellite_zone(zone_id: str) -> Optional[dict]:
    """The satellite risk of one zone in plain words, for the UI."""
    r = _sat["zones"].get(zone_id)
    if not r:
        return None
    sig = r.get("signals", {})

    def ind(key: str, name: str, unit: str, threshold: float, text_fired, text_ok, text_none) -> dict:
        s = sig.get(key, {})
        v = s.get("value")
        text = text_none if v is None else (text_fired(v) if s.get("fired") else text_ok(v))
        return {"key": name, "fired": bool(s.get("fired")), "value": v, "threshold": threshold, "unit": unit, "text": text}

    w = r.get("weather") or {}
    img = sig.get("SATELLITE_NDMI_DEFICIT", {}).get("acquired_on")
    img_txt = f", image of {img}" if img else ""
    indicators = [
        ind("SATELLITE_NDMI_DEFICIT", "moisture", "NDMI", 0.10,
            lambda v: f"The peat surface is dry: moisture index {v:.2f} (dry below 0.10{img_txt}).",
            lambda v: f"The peat surface is moist: moisture index {v:.2f} (dry below 0.10{img_txt}).",
            "No cloud-free image in the last 45 days."),
        ind("SATELLITE_RADAR_DRY", "radar", "dB", copernicus_service.RADAR_DRY_DB,
            lambda v: f"Radar shows a dry surface: {v:.1f} dB (dry below {copernicus_service.RADAR_DRY_DB:.0f} dB). Radar sees through clouds.",
            lambda v: f"Radar shows a moist surface: {v:.1f} dB (dry below {copernicus_service.RADAR_DRY_DB:.0f} dB). Radar sees through clouds.",
            "No radar image in the last 45 days."),
        ind("SATELLITE_GAS_ANOMALY", "gas", "%", 20.0,
            lambda v: f"Carbon monoxide is up {_fmt_signed(v)} % on the 30-day average (smoulder sign from +20 %).",
            lambda v: f"Carbon monoxide is normal: {_fmt_signed(v)} % on the 30-day average (smoulder sign from +20 %).",
            "No gas measurement this week."),
        ind("SATELLITE_CH4_ANOMALY", "methane", "%", copernicus_service.CH4_ANOMALY_PCT,
            lambda v: f"Methane is up {_fmt_signed(v, 1)} % on the 45 days before (smoulder sign from +{copernicus_service.CH4_ANOMALY_PCT:.0f} %).",
            lambda v: f"Methane is normal: {_fmt_signed(v, 1)} % on the 45 days before (smoulder sign from +{copernicus_service.CH4_ANOMALY_PCT:.0f} %).",
            "Too few methane measurements: the satellite keeps only clear-sky passes."),
        ind("SATELLITE_THERMAL_TREND", "heat", "°C", 2.5,
            lambda v: f"At night the ground is {v:.1f} °C warmer than around it (heat sign from +2.5 °C).",
            lambda v: f"At night the ground is as warm as around it: {_fmt_signed(v, 1)} °C (heat sign from +2.5 °C).",
            "No clear night image in the last 14 days."),
        ind("WEATHER_DRY", "weather", "mm", copernicus_service.WEATHER_DRY_RAIN_MM,
            lambda v: f"Little rain: {v:.0f} mm in the 30 days to {w.get('period_to')} (dry below {copernicus_service.WEATHER_DRY_RAIN_MM:.0f} mm).",
            lambda v: f"Rain: {v:.0f} mm in the 30 days to {w.get('period_to')} (dry below {copernicus_service.WEATHER_DRY_RAIN_MM:.0f} mm).",
            "No weather data yet."),
    ]
    zone = next(z for z in ZONES if z["zone_id"] == zone_id)
    sensors = [(d.lat, d.lon) for d in DEVICES.values() if zone_of(d) == zone_id]
    scenes = _context.get(zone_id, {}).get("scenes") or r.get("scenes") or {}
    return {"status": r["status"], "assessed_at": r.get("assessed_at"), "source": _sat["source"],
            "source_text": SAT_SOURCE_TEXT[_sat["source"]], "indicators": indicators,
            "weather": r.get("weather") or _context.get(zone_id, {}).get("weather"),
            "images": [{"satellite": k, **{f: v.get(f) for f in ("latest", "latest_clear", "cloud_cover_pct", "count")}} for k, v in scenes.items() if "error" not in v],
            "placement": advice.sensor_placement(zone["ring"], sensors, r.get("ndmi_grid"))}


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
    s2 = ((_context.get(zid) or {}).get("scenes") or {}).get("sentinel-2") or {}
    s2_at = datetime.fromisoformat(s2["latest"].replace("Z", "+00:00")) if s2.get("latest") else None
    return {
        "hotspots": sorted(near, key=lambda h: h["distance_m"]),
        "coverage": {"last_hotspot_pass_age_h": round(pass_age_h, 1), "last_scene_age_h": round((t - s2_at).total_seconds() / 3600, 1) if s2_at else None, "cloud_cover_pct": s2.get("cloud_cover_pct"), "source": "VIIRS (NASA FIRMS)" if FIRMS_MAP_KEY else "VIIRS (template data)"},
        "freshness": "fresh" if pass_age_h <= 24 else "stale" if pass_age_h <= 72 else "old",
        "stale_cache": False,
        "zone_risk": satellite_zone(zid) if zid else None,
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
    """Zones with fire risk: the worse of the satellite risk and what the zone's ground sensors report."""
    features = []
    for z in ZONES:
        members = [d for d in DEVICES.values() if zone_of(d) == z["zone_id"]]
        reporting = [d for d in members if assessments[d.device_id]["status"] != "offline"]
        if reporting:
            sensor_status = min((assessments[d.device_id]["status"] for d in reporting), key=STATUS_ORDER.__getitem__)
        else:
            sensor_status = "offline" if members else "empty"
        sat = satellite_zone(z["zone_id"])
        candidates = [s for s in (sat and sat["status"], sensor_status) if s in STATUS_ORDER and s != "offline"]
        status = min(candidates, key=STATUS_ORDER.__getitem__) if candidates else sensor_status
        sensor_reasons = [f"{d.name}: {r}" for d in members if assessments[d.device_id]["status"] != "ok" for r in assessments[d.device_id]["reasons"]]
        sat_reasons = [i["text"] for i in sat["indicators"] if i["fired"]] if sat else []
        waters = [r.get("water_level_pct") for r in (latest_reading(d) for d in reporting) if r and r.get("water_level_pct") is not None]
        sig = (_sat["zones"].get(z["zone_id"]) or {}).get("signals", {})
        sat_dry = (sig["SATELLITE_NDMI_DEFICIT"]["fired"] or sig.get("SATELLITE_RADAR_DRY", {}).get("fired", False)) if sig else None
        rain = (sat or {}).get("weather", {}) or {}
        rewet = advice.rewetting(round(min(waters), 1) if waters else None, DRY_THRESHOLD_PCT, sat_dry,
                                 rain.get("rain_30d_mm"), copernicus_service.WEATHER_DRY_RAIN_MM)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [z["ring"]]},
                "properties": {
                    "zone_id": z["zone_id"],
                    "name": z["name"],
                    "status": status,
                    "satellite_status": sat["status"] if sat else None,
                    "sensor_status": sensor_status,
                    "reasons": sat_reasons + sensor_reasons,
                    "satellite": sat,
                    "rewetting": rewet,
                    "area_ha": round(ring_area_ha(z["ring"])),
                    "device_ids": [d.device_id for d in members],
                    "assessed_at": iso(now_utc()),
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
