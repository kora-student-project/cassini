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
# Ukraine: the peatlands around Baryshivka (Kyiv oblast) as mapped in the Global Peatland Map 2.0
# (Greifswald Mire Centre 2022, about 1 km cells, CC BY-NC-SA 4.0), outlined along their cells and named
# after the nearest village. Polygons are [lon, lat] rings (GeoJSON order).
# Poland: peatlands of the Biebrza valley (Biebrza National Park), OpenStreetMap natural=wetland,
# all on peat in the Global Peatland Map 2.0. They have no ground sensors: their status comes from satellites.
ZONES: List[dict] = [
    {
        "zone_id": "zone-pylypche",
        "country": "Ukraine",
        "name": "Pylypche peatland",
        "ring": [[31.54472, 50.40956], [31.5547, 50.40956], [31.5547, 50.39958], [31.54472, 50.39958], [31.54472, 50.37962], [31.53474, 50.37962], [31.53474, 50.40956], [31.51478, 50.40956], [31.51478, 50.41954], [31.53474, 50.41954], [31.53474, 50.42953], [31.52476, 50.42953], [31.52476, 50.44949], [31.53474, 50.44949], [31.53474, 50.46945], [31.5547, 50.46945], [31.5547, 50.44949], [31.54472, 50.44949], [31.54472, 50.40956]],
    },
    {
        "zone_id": "zone-korzhi",
        "country": "Ukraine",
        "name": "Korzhi peatland",
        "ring": [[31.33511, 50.35966], [31.3451, 50.35966], [31.3451, 50.37962], [31.35508, 50.37962], [31.35508, 50.35966], [31.36506, 50.35966], [31.36506, 50.33969], [31.35508, 50.33969], [31.35508, 50.32971], [31.36506, 50.32971], [31.36506, 50.31973], [31.35508, 50.31973], [31.35508, 50.30975], [31.33511, 50.30975], [31.33511, 50.33969], [31.3451, 50.33969], [31.3451, 50.34967], [31.33511, 50.34967], [31.33511, 50.35966]],
    },
    {
        "zone_id": "zone-sezenkiv",
        "country": "Ukraine",
        "name": "Sezenkiv peatland",
        "ring": [[31.22532, 50.40956], [31.22532, 50.43951], [31.2353, 50.43951], [31.2353, 50.42953], [31.25526, 50.42953], [31.25526, 50.41954], [31.26524, 50.41954], [31.26524, 50.40956], [31.22532, 50.40956]],
    },
    {
        "zone_id": "zone-borshchiv",
        "country": "Ukraine",
        "name": "Borshchiv peatland",
        "ring": [[31.35508, 50.29977], [31.36506, 50.29977], [31.36506, 50.30975], [31.38502, 50.30975], [31.38502, 50.29977], [31.41497, 50.29977], [31.41497, 50.2798], [31.40498, 50.2798], [31.40498, 50.25984], [31.3451, 50.25984], [31.3451, 50.26982], [31.35508, 50.26982], [31.35508, 50.29977]],
    },
    {
        "zone_id": "zone-lawki",
        "country": "Poland",
        "name": "Bagno Ławki",
        "ring": [[22.56042, 53.30161], [22.58332, 53.30372], [22.57838, 53.30285], [22.57604, 53.30423], [22.57015, 53.30193], [22.56815, 53.29869], [22.57843, 53.29628], [22.57788, 53.29539], [22.57801, 53.29467], [22.58092, 53.29521], [22.58162, 53.29522], [22.58263, 53.29645], [22.58898, 53.29861], [22.59139, 53.29927], [22.59134, 53.29883], [22.59237, 53.29867], [22.59502, 53.29752], [22.60046, 53.29733], [22.60467, 53.29903], [22.61525, 53.27804], [22.61678, 53.27401], [22.61591, 53.27374], [22.59961, 53.26755], [22.5954, 53.26775], [22.59272, 53.26715], [22.58448, 53.26691], [22.57038, 53.2671], [22.55846, 53.26762], [22.54776, 53.26715], [22.53994, 53.26594], [22.53239, 53.26622], [22.5273, 53.26648], [22.4934, 53.26031], [22.4915, 53.26369], [22.49501, 53.26711], [22.49956, 53.2667], [22.50475, 53.26675], [22.50447, 53.26907], [22.50339, 53.27076], [22.50371, 53.27312], [22.4999, 53.27102], [22.49803, 53.26898], [22.49358, 53.26997], [22.49261, 53.26789], [22.48852, 53.26711], [22.48672, 53.26468], [22.48516, 53.26153], [22.47893, 53.26608], [22.48805, 53.27798], [22.51582, 53.30208], [22.51868, 53.30227], [22.52164, 53.3022], [22.52053, 53.30032], [22.52085, 53.30013], [22.52227, 53.30063], [22.52367, 53.29889], [22.5311, 53.29887], [22.53803, 53.30094], [22.54111, 53.30154], [22.55425, 53.30505], [22.56042, 53.30161]],
    },
    {
        "zone_id": "zone-czerwone",
        "country": "Poland",
        "name": "Czerwone Bagno",
        "ring": [[22.82217, 53.63785], [22.82598, 53.63445], [22.82686, 53.63354], [22.8282, 53.63213], [22.83167, 53.62983], [22.83324, 53.62915], [22.83594, 53.62866], [22.83942, 53.62853], [22.83978, 53.62917], [22.84058, 53.62964], [22.84253, 53.62943], [22.84618, 53.6287], [22.84849, 53.62811], [22.84922, 53.62814], [22.85133, 53.62862], [22.85234, 53.6287], [22.85272, 53.62806], [22.85158, 53.62767], [22.85195, 53.62706], [22.85343, 53.62632], [22.85594, 53.62562], [22.85841, 53.62488], [22.85929, 53.62408], [22.86004, 53.62386], [22.86141, 53.62403], [22.86321, 53.62414], [22.86594, 53.62455], [22.86922, 53.62574], [22.8704, 53.62616], [22.87139, 53.62706], [22.87128, 53.62784], [22.87064, 53.62904], [22.86933, 53.63097], [22.87292, 53.63132], [22.87987, 53.63187], [22.87965, 53.63479], [22.87071, 53.63613], [22.8679, 53.64165], [22.86339, 53.65088], [22.85945, 53.65883], [22.85948, 53.65939], [22.85702, 53.65922], [22.83723, 53.65766], [22.83598, 53.66051], [22.83264, 53.66081], [22.83208, 53.66071], [22.83343, 53.65734], [22.83039, 53.65713], [22.82972, 53.65952], [22.82804, 53.66112], [22.82624, 53.66249], [22.82534, 53.66379], [22.82453, 53.66425], [22.8219, 53.66375], [22.82478, 53.65663], [22.82384, 53.65659], [22.82184, 53.66121], [22.81875, 53.66076], [22.81781, 53.66327], [22.81629, 53.66336], [22.81597, 53.66327], [22.81492, 53.66101], [22.8166, 53.656], [22.80884, 53.65539], [22.81161, 53.64658], [22.8112, 53.64656], [22.81161, 53.64626], [22.82217, 53.63785]],
    },
    {
        "zone_id": "zone-biebrza-1",
        "country": "Poland",
        "name": "Biebrza bog 1",
        "ring": [[22.88805, 53.61843], [22.88831, 53.6179], [22.88887, 53.6176], [22.88919, 53.6172], [22.88943, 53.61694], [22.88888, 53.61725], [22.88821, 53.61737], [22.88645, 53.6159], [22.88418, 53.6143], [22.88251, 53.61339], [22.87928, 53.61276], [22.88068, 53.61059], [22.88152, 53.60991], [22.88276, 53.60924], [22.88225, 53.60742], [22.87049, 53.60373], [22.86881, 53.60317], [22.86885, 53.60427], [22.86901, 53.60526], [22.87051, 53.60521], [22.87033, 53.60673], [22.86719, 53.60643], [22.86583, 53.60678], [22.86344, 53.60673], [22.86118, 53.60841], [22.85769, 53.60961], [22.85505, 53.61124], [22.8598, 53.61187], [22.85816, 53.61436], [22.85561, 53.61318], [22.85438, 53.61413], [22.85427, 53.61707], [22.85335, 53.61855], [22.84942, 53.6193], [22.85246, 53.62104], [22.85571, 53.6202], [22.86362, 53.61836], [22.86628, 53.61884], [22.86855, 53.61963], [22.87093, 53.62072], [22.87281, 53.62099], [22.87251, 53.62233], [22.87387, 53.62295], [22.87466, 53.62298], [22.8741, 53.62387], [22.87249, 53.62368], [22.87175, 53.62436], [22.87089, 53.62434], [22.87403, 53.62543], [22.87665, 53.62638], [22.87771, 53.62614], [22.88137, 53.62761], [22.88542, 53.62789], [22.88665, 53.62788], [22.88759, 53.62773], [22.88818, 53.62776], [22.88763, 53.62661], [22.89105, 53.62637], [22.88879, 53.62418], [22.88765, 53.62402], [22.88734, 53.62465], [22.88782, 53.62484], [22.88845, 53.62541], [22.88762, 53.62541], [22.88669, 53.62536], [22.88593, 53.62505], [22.88646, 53.62378], [22.88386, 53.62], [22.88729, 53.61936], [22.88805, 53.61843]],
    },
    {
        "zone_id": "zone-biebrza-2",
        "country": "Poland",
        "name": "Biebrza bog 2",
        "ring": [[22.92229, 53.58215], [22.91848, 53.58763], [22.91442, 53.58574], [22.91058, 53.58376], [22.90949, 53.58539], [22.91106, 53.58652], [22.9103, 53.58952], [22.90803, 53.58746], [22.90738, 53.58642], [22.90228, 53.58369], [22.89037, 53.58112], [22.88957, 53.57902], [22.89281, 53.58011], [22.89701, 53.57986], [22.90048, 53.57658], [22.89834, 53.57447], [22.89691, 53.57199], [22.89309, 53.57098], [22.89285, 53.57187], [22.8931, 53.57289], [22.89299, 53.57355], [22.89119, 53.57352], [22.89122, 53.5741], [22.89071, 53.57454], [22.89095, 53.5755], [22.88962, 53.57584], [22.88871, 53.57744], [22.89184, 53.56884], [22.89331, 53.56993], [22.89589, 53.56992], [22.89459, 53.56896], [22.89218, 53.56818], [22.8914, 53.56735], [22.89264, 53.56637], [22.89231, 53.56548], [22.89341, 53.56465], [22.89454, 53.56365], [22.89493, 53.56288], [22.89599, 53.56172], [22.90001, 53.56184], [22.90193, 53.56288], [22.90521, 53.56802], [22.91006, 53.56946], [22.9109, 53.56993], [22.91192, 53.56916], [22.91943, 53.57152], [22.91678, 53.57366], [22.91518, 53.57436], [22.91634, 53.57466], [22.91697, 53.57654], [22.91922, 53.57806], [22.92106, 53.5817], [22.92248, 53.58107], [22.92159, 53.57968], [22.92176, 53.57923], [22.92407, 53.57927], [22.92327, 53.58026], [22.92229, 53.58215]],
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
        Device("node-01", "Node 01", 50.2848, 31.38003, is_simulated=False),
        Device("sim-02", "Node 02", 50.26483, 31.35009, is_simulated=True, profile="normal", battery_v=3.95),
        Device("sim-03", "Node 03", 50.26483, 31.39999, is_simulated=True, profile="scenario", battery_v=3.88),
        Device("sim-04", "Node 04", 50.42454, 31.53973, is_simulated=True, profile="normal", battery_v=4.02),
        Device("sim-05", "Node 05", 50.34468, 31.35009, is_simulated=True, profile="drying", battery_v=3.71),
        Device("sim-06", "Node 06", 50.42454, 31.24029, is_simulated=True, profile="normal", battery_v=3.99),
        Device("sim-07", "Node 07", 50.46446, 31.54971, is_simulated=True, profile="silent", battery_v=3.41),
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
        # New real device: place it at its GPS fix, otherwise in the Borshchiv peatland zone.
        d = Device(did, payload.get("name") or did, payload["lat"] if has_fix else 50.2848, payload["lon"] if has_fix else 31.38003, is_simulated=False)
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
# Satellite hotspots (NASA FIRMS VIIRS, needs FIRMS_MAP_KEY)
# ---------------------------------------------------------------------------
def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


VIIRS_LIMITATIONS = "About 375 m resolution; clouds and smoke hide fire; smouldering underground fire is usually not visible."


# Real satellite data: NASA FIRMS (VIIRS active fires). Free MAP_KEY from the FIRMS website.
# Without a key there are no hotspots; the page says so instead of showing made-up ones.
FIRMS_MAP_KEY = os.getenv("FIRMS_MAP_KEY", "").strip()
# VIIRS on NOAA-20 and NOAA-21. Suomi NPP (VIIRS_SNPP_NRT) returned no data in November 2026.
FIRMS_SOURCES = [x.strip() for x in os.getenv("FIRMS_SOURCE", "VIIRS_NOAA20_NRT,VIIRS_NOAA21_NRT").split(",") if x.strip()]
FIRMS_SOURCE_LABEL = {"VIIRS_NOAA20_NRT": "VIIRS NOAA-20", "VIIRS_NOAA21_NRT": "VIIRS NOAA-21", "VIIRS_SNPP_NRT": "VIIRS Suomi NPP", "MODIS_NRT": "MODIS"}
FIRMS_CACHE_S = int(os.getenv("FIRMS_CACHE_S", "900"))  # FIRMS updates a few times a day; 15 min is plenty
FIRMS_TIMEOUT_S = 10
FIRMS_CONFIDENCE = {"l": "low", "n": "nominal", "h": "high"}
_firms_cache: dict = {"at": float("-inf"), "rows": []}


def zones_bbox(pad_deg: float = 0.1) -> Tuple[float, float, float, float]:
    """West, south, east, north around all zones, for the FIRMS area query."""
    lons = [p[0] for z in ZONES for p in z["ring"]]
    lats = [p[1] for z in ZONES for p in z["ring"]]
    return min(lons) - pad_deg, min(lats) - pad_deg, max(lons) + pad_deg, max(lats) + pad_deg


def parse_firms_csv(text: str, source: str = "VIIRS") -> List[dict]:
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
                    "source": f"{source} (NASA FIRMS)",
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
    rows: List[dict] = []
    ok = False
    for src in FIRMS_SOURCES:
        # The key is in the URL: never log the URL itself.
        url = (
            f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{FIRMS_MAP_KEY}/{src}/"
            f"{west:.3f},{south:.3f},{east:.3f},{north:.3f}/2"
        )
        try:
            with urllib.request.urlopen(url, timeout=FIRMS_TIMEOUT_S) as resp:
                rows += parse_firms_csv(resp.read().decode("utf-8", "replace"), FIRMS_SOURCE_LABEL.get(src, src))
            ok = True
        except Exception as exc:  # network, bad key, FIRMS outage
            log.warning("FIRMS request for %s failed (%s)", src, type(exc).__name__)
    if not ok:  # every source failed: show what we had
        rows = _firms_cache["rows"]
    _firms_cache.update(at=time.time(), rows=rows)
    return rows


def firms_enabled() -> bool:
    return bool(FIRMS_MAP_KEY)


def hotspots(t: Optional[datetime] = None) -> List[dict]:
    """Real NASA FIRMS VIIRS hotspots from the last 72 h. Without FIRMS_MAP_KEY there are none: no made-up data."""
    t = t or now_utc()
    if not FIRMS_MAP_KEY:
        return []
    return [h for h in fetch_firms() if (t - h["acquired_at"]).total_seconds() <= 72 * 3600]


def last_pass(t: datetime) -> datetime:
    """VIIRS passes roughly at 01:30 and 13:30 UTC (an estimate; used only when FIRMS is on)."""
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
    "zone-borshchiv": (0.08, -12.5, 6.0, 0.3, 0.9),
    "zone-pylypche": (0.21, -11.0, 4.0, 0.2, 0.3),
    "zone-korzhi": (0.03, -15.2, 27.0, 1.4, 1.4),
    "zone-sezenkiv": (0.18, -11.8, 3.0, None, 0.4),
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


def _save_report(zones: Dict[str, dict]) -> None:
    try:
        SAT_REPORT_PATH.write_text(json.dumps(list(zones.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("Could not save %s: %s", SAT_REPORT_PATH.name, exc)


def refresh_satellite() -> None:
    """Analyse every zone with Copernicus now (slow: about 1.5 min per zone). Keeps the old result per zone
    on error. Zones with no real analysis yet go first, and each result is shown and saved as soon as it is
    ready, so a restart never loses finished zones."""
    fresh = dict(_sat["zones"]) if _sat["source"] in ("live", "saved") else {}
    for z in sorted(ZONES, key=lambda z: z["zone_id"] in fresh):  # missing zones first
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
        _sat.update(source="live", zones=dict(fresh))
        _save_report(fresh)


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
        "coverage": {"last_hotspot_pass_age_h": round(pass_age_h, 1) if FIRMS_MAP_KEY else None, "last_scene_age_h": round((t - s2_at).total_seconds() / 3600, 1) if s2_at else None, "cloud_cover_pct": s2.get("cloud_cover_pct"), "source": "VIIRS (NASA FIRMS)" if FIRMS_MAP_KEY else "VIIRS: off (no FIRMS_MAP_KEY set)"},
        "firms_enabled": firms_enabled(),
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
                    "country": z.get("country"),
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
