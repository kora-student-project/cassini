"""Copernicus Data Space Ecosystem (CDSE) / Sentinel Hub real satellite integration.

Multi-satellite peatland fire risk assessment:
1. Moisture Deficit:
   - Sentinel-2 L2A: NDMI = (B08 - B11) / (B08 + B11), cloud masked with SCL.
   - Sentinel-1 GRD: SAR VV backscatter (dB = 10 * log10(VV)).
   Threshold: NDMI < 0.1 indicates dry peatland / severe vegetation drought.
2. Gas Anomaly (Smouldering emissions):
   - Sentinel-5P L2: Tropospheric CO (and CH4) total column.
   - 30-day baseline comparison: deviation % = ((Current - Mean_30d) / Mean_30d) * 100%.
   Threshold: delta > +20% indicates strong smouldering emission signature.
3. Thermal Trend:
   - Sentinel-3 SLSTR: Nighttime surface brightness temperature (S8/S9 / F1).
   - Differential vs background: delta_T = T_zone - T_background.
   Threshold: delta_T > 2.5 K indicates abnormal surface heating / smouldering.
"""
from __future__ import annotations

import json
import logging
import math
import os
import ssl
import struct
import time
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("copernicus")

def _load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines from backend/.env (git-ignored) into the environment, without overriding it."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file(Path(__file__).resolve().parent / ".env")

# Credentials come only from the environment or backend/.env. Never put them in the code.
CDSE_CLIENT_ID = os.getenv("CDSE_CLIENT_ID", "").strip()
CDSE_CLIENT_SECRET = os.getenv("CDSE_CLIENT_SECRET", "").strip()


def has_credentials() -> bool:
    return bool(CDSE_CLIENT_ID and CDSE_CLIENT_SECRET)

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"
STATISTICS_URL = "https://sh.dataspace.copernicus.eu/api/v1/statistics"
REPORT_PATH = Path(__file__).resolve().parent / "satellite_report.json"

# In-memory token cache: { "token": str, "expires_at": float }
_token_cache: Dict[str, Any] = {"token": None, "expires_at": 0.0}

# In-memory analysis cache to prevent spamming the API: { zone_id: { "at": float, "data": dict } }
_analysis_cache: Dict[str, Any] = {}
# Moisture, gas and nighttime temperature do not move by the minute. A long cache keeps the map responsive.
CACHE_TTL_SECONDS = int(os.getenv("SATELLITE_CACHE_TTL", "21600"))  # 6 hours


def _create_ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def get_access_token(client_id: Optional[str] = None, client_secret: Optional[str] = None) -> str:
    """Retrieve or reuse OAuth2 Bearer token from Copernicus Data Space Ecosystem."""
    cid = client_id or CDSE_CLIENT_ID
    sec = client_secret or CDSE_CLIENT_SECRET

    if not cid or not sec:
        raise ValueError("Missing Copernicus Data Space client ID or secret")

    now = time.time()
    if _token_cache["token"] and _token_cache["expires_at"] > now + 60:
        return _token_cache["token"]

    data = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": cid,
        "client_secret": sec
    }).encode("utf-8")

    req = urllib.request.Request(
        TOKEN_URL,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"}
    )

    ctx = _create_ssl_context()
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        token = res["access_token"]
        expires_in = res.get("expires_in", 1800)
        _token_cache["token"] = token
        _token_cache["expires_at"] = now + expires_in
        return token


def parse_tiff_float32(data: bytes, keep_nodata: bool = False) -> List[Optional[float]]:
    """Parse raw Sentinel Hub TIFF response with FLOAT32 tiles/strips, cropping tile padding.

    With keep_nodata, no-data cells come back as None, so values stay in row-major pixel order."""
    if len(data) < 8:
        return []
    endian = "<" if data[:2] == b"II" else ">"
    ifd_offset = struct.unpack(f"{endian}I", data[4:8])[0]
    num_entries = struct.unpack(f"{endian}H", data[ifd_offset:ifd_offset + 2])[0]
    pos = ifd_offset + 2

    img_width = 0
    img_height = 0
    tile_width = 0
    tile_height = 0
    tile_offsets: List[int] = []
    tile_byte_counts: List[int] = []
    is_tiled = False

    for _ in range(num_entries):
        tag, typ, count, val = struct.unpack(f"{endian}HHI4s", data[pos:pos + 12])
        # SHORT (type 3) with count 1 is stored in the first 2 bytes of val
        if typ == 3 and count == 1:
            v = struct.unpack(f"{endian}H", val[:2])[0]
        else:
            v = struct.unpack(f"{endian}I", val)[0]

        if tag == 256:  # ImageWidth
            img_width = v
        elif tag == 257:  # ImageLength
            img_height = v
        elif tag == 322:  # TileWidth
            tile_width = v
            is_tiled = True
        elif tag == 323:  # TileLength
            tile_height = v
        elif tag in (324, 273):  # TileOffsets or StripOffsets
            if count == 1:
                tile_offsets.append(v)
            else:
                for j in range(count):
                    tile_offsets.append(struct.unpack(f"{endian}I", data[v + j * 4: v + (j + 1) * 4])[0])
        elif tag in (325, 279):  # TileByteCounts or StripByteCounts
            if count == 1:
                tile_byte_counts.append(v)
            else:
                for j in range(count):
                    tile_byte_counts.append(struct.unpack(f"{endian}I", data[v + j * 4: v + (j + 1) * 4])[0])
        pos += 12

    values: List[float] = []
    for offset, bcount in zip(tile_offsets, tile_byte_counts):
        chunk = data[offset:offset + bcount]
        try:
            decompressed = zlib.decompress(chunk)
        except Exception:
            decompressed = chunk
        n_floats = len(decompressed) // 4
        floats = struct.unpack(f"{endian}{n_floats}f", decompressed[:n_floats * 4])

        if is_tiled and tile_width > 0 and img_width > 0 and img_height > 0:
            # Crop only the valid [0:img_height, 0:img_width] region from the padded tile
            rows_to_read = min(img_height, tile_height or img_height)
            cols_to_read = min(img_width, tile_width)
            for r in range(rows_to_read):
                row_start = r * tile_width
                for c in range(cols_to_read):
                    f = floats[row_start + c]
                    if not math.isnan(f) and not math.isinf(f) and f > -800:
                        values.append(f)
                    elif keep_nodata:
                        values.append(None)
        else:
            for f in floats:
                if not math.isnan(f) and not math.isinf(f) and f > -800:
                    values.append(f)
                elif keep_nodata:
                    values.append(None)
    return values


def query_process_api(
    collection_type: str,
    evalscript: str,
    geometry: dict,
    t_from: str,
    t_to: str,
    width: int = 16,
    height: int = 16,
    extra_filter: Optional[dict] = None,
    keep_nodata: bool = False,
) -> List[Optional[float]]:
    """Execute a query against Sentinel Hub Process API on Copernicus Data Space."""
    token = get_access_token()
    data_filter: Dict[str, Any] = {"timeRange": {"from": t_from, "to": t_to}}
    if extra_filter:
        data_filter.update(extra_filter)

    payload = {
        "input": {
            "bounds": {"geometry": geometry},
            "data": [{
                "type": collection_type,
                "dataFilter": data_filter
            }]
        },
        "output": {
            "width": width,
            "height": height,
            "responses": [{
                "identifier": "default",
                "format": {"type": "image/tiff"}
            }]
        },
        "evalscript": evalscript
    }

    req = urllib.request.Request(
        PROCESS_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "image/tiff"
        }
    )

    ctx = _create_ssl_context()
    with urllib.request.urlopen(req, timeout=45, context=ctx) as resp:
        return parse_tiff_float32(resp.read(), keep_nodata=keep_nodata)


# ---------------------------------------------------------------------------
# Layer 1: Moisture Deficit (Sentinel-2 NDMI + Sentinel-1 SAR VV)
# ---------------------------------------------------------------------------
EVALSCRIPT_S2_NDMI = """//VERSION=3
function setup() {
  return {
    input: ["B08", "B11", "SCL", "dataMask"],
    output: { id: "default", bands: 1, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(sample) {
  let isCloud = (sample.SCL == 3 || sample.SCL == 8 || sample.SCL == 9 || sample.SCL == 10);
  if (sample.dataMask == 0 || isCloud) return [-999];
  let denom = sample.B08 + sample.B11;
  if (denom == 0) return [-999];
  let ndmi = (sample.B08 - sample.B11) / denom;
  return [ndmi];
}
"""

EVALSCRIPT_S1_VV = """//VERSION=3
function setup() {
  return {
    input: ["VV", "dataMask"],
    output: { id: "default", bands: 1, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(sample) {
  if (sample.dataMask == 0) return [-999];
  let db = 10 * Math.log10(Math.max(0.000001, sample.VV));
  return [db];
}
"""


# Statistical API evalscript: NDMI with a data mask, so cloudy pixels are counted as no-data.
EVALSCRIPT_S2_NDMI_STATS = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["B08", "B11", "SCL", "dataMask"] }],
    output: [{ id: "ndmi", bands: 1, sampleType: "FLOAT32" }, { id: "dataMask", bands: 1 }]
  };
}
function evaluatePixel(s) {
  let cloud = [3, 8, 9, 10].includes(s.SCL);
  let ok = s.dataMask == 1 && !cloud && (s.B08 + s.B11) > 0;
  return { ndmi: [ok ? (s.B08 - s.B11) / (s.B08 + s.B11) : NaN], dataMask: [ok ? 1 : 0] };
}
"""
# A day counts as a clear acquisition when at least this share of the zone's pixels is cloud-free.
MIN_CLEAR_SHARE = 0.25


def fetch_ndmi_series(geometry: dict, t_from: str, t_to: str) -> List[dict]:
    """Sentinel-2 NDMI per acquisition day over the zone (Statistical API), oldest first.

    Each row: {"date", "mean", "clear_share"}; days without any clear pixel are left out."""
    payload = {
        "input": {
            "bounds": {"geometry": geometry, "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [{"type": "sentinel-2-l2a", "dataFilter": {"maxCloudCoverage": 90}}],
        },
        "aggregation": {
            "timeRange": {"from": t_from, "to": t_to},
            "aggregationInterval": {"of": "P1D"},
            "evalscript": EVALSCRIPT_S2_NDMI_STATS,
            "resx": 0.0002,
            "resy": 0.0002,
        },
        "calculations": {"default": {}},
    }
    req = urllib.request.Request(
        STATISTICS_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {get_access_token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60, context=_create_ssl_context()) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    rows = []
    for item in body.get("data", []):
        stats = item.get("outputs", {}).get("ndmi", {}).get("bands", {}).get("B0", {}).get("stats", {})
        total, nodata, mean = stats.get("sampleCount") or 0, stats.get("noDataCount") or 0, stats.get("mean")
        if total and isinstance(mean, (int, float)) and not math.isnan(mean) and total > nodata:
            rows.append({"date": item["interval"]["from"][:10], "mean": round(mean, 4), "clear_share": round((total - nodata) / total, 2)})
    return sorted(rows, key=lambda r: r["date"])


# Sentinel-1 VV backscatter below this (dB) is read as a dry peat surface. Radar sees through clouds.
RADAR_DRY_DB = -14.0


def fetch_moisture_deficit(
    geometry: dict,
    date_to: Optional[datetime] = None,
    days_back: int = 45
) -> dict:
    """Fetch Sentinel-2 NDMI and Sentinel-1 SAR VV to quantify peatland moisture deficit."""
    t_end = date_to or datetime.now(timezone.utc)
    t_start = t_end - timedelta(days=days_back)
    t_to_str = t_end.strftime("%Y-%m-%dT23:59:59Z")
    t_from_str = t_start.strftime("%Y-%m-%dT00:00:00Z")

    ndmi_vals: List[float] = []
    try:
        ndmi_vals = query_process_api(
            "sentinel-2-l2a",
            EVALSCRIPT_S2_NDMI,
            geometry,
            t_from_str,
            t_to_str,
            width=16,
            height=16,
            extra_filter={"maxCloudCoverage": 40, "mosaickingOrder": "leastCC"}
        )
    except Exception as exc:
        log.warning("Sentinel-2 NDMI query error: %s", exc)

    vv_vals: List[float] = []
    try:
        vv_vals = query_process_api(
            "sentinel-1-grd",
            EVALSCRIPT_S1_VV,
            geometry,
            t_from_str,
            t_to_str,
            width=16,
            height=16
        )
    except Exception as exc:
        log.warning("Sentinel-1 VV query error: %s", exc)

    mean_ndmi = (sum(ndmi_vals) / len(ndmi_vals)) if ndmi_vals else None

    # Prefer the latest clear acquisition day (Statistical API): it has a real date.
    series: List[dict] = []
    acquired_on: Optional[str] = None
    try:
        series = fetch_ndmi_series(geometry, t_from_str, t_to_str)
        clear = [r for r in series if r["clear_share"] >= MIN_CLEAR_SHARE]
        if clear:
            mean_ndmi, acquired_on = clear[-1]["mean"], clear[-1]["date"]
    except Exception as exc:
        log.warning("Sentinel-2 Statistical API error (falling back to the mosaic): %s", exc)
    min_ndmi = min(ndmi_vals) if ndmi_vals else None
    max_ndmi = max(ndmi_vals) if ndmi_vals else None

    mean_vv_db = (sum(vv_vals) / len(vv_vals)) if vv_vals else None

    # Moisture deficit score (0 = moist/wet, 1 = extreme dry drought)
    # Peatlands: NDMI < 0.1 indicates dry moss and desiccation; NDMI < 0.0 is severe drought.
    # Sentinel-1 VV backscatter: values below -14 dB typically indicate dried peat surfaces.
    deficit_score = 0.0
    moisture_status = "normal"

    if mean_ndmi is not None:
        if mean_ndmi < 0.0:
            deficit_score = 0.95
            moisture_status = "severe_deficit"
        elif mean_ndmi < 0.10:
            deficit_score = 0.75 + (0.10 - mean_ndmi) * 2.0
            moisture_status = "high_deficit"
        elif mean_ndmi < 0.25:
            deficit_score = 0.35 + (0.25 - mean_ndmi) * 2.5
            moisture_status = "moderate"
        else:
            deficit_score = max(0.05, 0.35 - (mean_ndmi - 0.25))
            moisture_status = "wet"

    # Radar adjustment if available
    if mean_vv_db is not None and mean_vv_db < -14.0:
        deficit_score = min(1.0, deficit_score + 0.15)

    is_radar_dry = bool(mean_vv_db is not None and mean_vv_db < RADAR_DRY_DB)
    return {
        "mean_ndmi": round(mean_ndmi, 4) if mean_ndmi is not None else None,
        "ndmi_acquired_on": acquired_on,
        "ndmi_series": series[-12:],
        "is_radar_dry": is_radar_dry,
        "radar_dry_below_db": RADAR_DRY_DB,
        "min_ndmi": round(min_ndmi, 4) if min_ndmi is not None else None,
        "max_ndmi": round(max_ndmi, 4) if max_ndmi is not None else None,
        "sample_count_s2": len(ndmi_vals),
        "mean_vv_db": round(mean_vv_db, 2) if mean_vv_db is not None else None,
        "sample_count_s1": len(vv_vals),
        "deficit_score": round(deficit_score, 2),
        "status": moisture_status,
        "is_dry_risk": bool(mean_ndmi is not None and mean_ndmi < 0.10)
    }


def fetch_ndmi_grid(geometry: dict, date_to: Optional[datetime] = None, size: int = 16, days_back: int = 45) -> List[Optional[float]]:
    """Sentinel-2 NDMI as a size x size grid over the polygon's bounding box, row-major from the north-west.
    Pixels outside the polygon or under cloud are None."""
    t_end = date_to or datetime.now(timezone.utc)
    t_start = t_end - timedelta(days=days_back)
    return query_process_api("sentinel-2-l2a", EVALSCRIPT_S2_NDMI, geometry,
                             t_start.strftime("%Y-%m-%dT00:00:00Z"), t_end.strftime("%Y-%m-%dT23:59:59Z"),
                             width=size, height=size, extra_filter={"maxCloudCoverage": 40, "mosaickingOrder": "leastCC"},
                             keep_nodata=True)


# ---------------------------------------------------------------------------
# Layer 2: Gas Anomaly (Sentinel-5P CO / CH4 30-day baseline deviation)
# ---------------------------------------------------------------------------
# Average every valid Sentinel-5P pass in the period per pixel (one pass alone is often cloud-masked).
EVALSCRIPT_S5P_CO = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["CO", "dataMask"] }],
    output: { id: "default", bands: 1, sampleType: "FLOAT32" },
    mosaicking: "ORBIT"
  };
}
function evaluatePixel(samples) {
  let sum = 0, n = 0;
  for (const s of samples) {
    if (s.dataMask == 1 && s.CO > 0.005 && s.CO < 0.5) { sum += s.CO; n++; }
  }
  return n ? [sum / n] : [-999];
}
"""

EVALSCRIPT_S5P_CH4 = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["CH4", "dataMask"] }],
    output: { id: "default", bands: 1, sampleType: "FLOAT32" },
    mosaicking: "ORBIT"
  };
}
function evaluatePixel(samples) {
  let sum = 0, n = 0;
  for (const s of samples) {
    if (s.dataMask == 1 && s.CH4 > 1500 && s.CH4 < 2500) { sum += s.CH4; n++; }
  }
  return n ? [sum / n] : [-999];
}
"""
# Methane retrievals are sparse (strict quality filtering), so the windows are longer than for CO.
CH4_RECENT_DAYS = 45
CH4_BASELINE_DAYS = 45
CH4_ANOMALY_PCT = 1.0  # about +19 ppb on a ~1900 ppb background; demo value, not calibrated


def fetch_methane_anomaly(geometry: dict, date_to: Optional[datetime] = None) -> dict:
    """Sentinel-5P CH4 (ppb): mean of the last 45 days against the 45 days before."""
    t_end = date_to or datetime.now(timezone.utc)
    t_mid = t_end - timedelta(days=CH4_RECENT_DAYS)
    t_start = t_mid - timedelta(days=CH4_BASELINE_DAYS)

    def mean_between(a: datetime, b: datetime) -> Tuple[Optional[float], int]:
        try:
            vals = [v for v in query_process_api("sentinel-5p-l2", EVALSCRIPT_S5P_CH4, geometry,
                                                 a.strftime("%Y-%m-%dT00:00:00Z"), b.strftime("%Y-%m-%dT23:59:59Z"), 8, 8) if v]
        except Exception as exc:
            log.warning("Sentinel-5P CH4 query error: %s", exc)
            return None, 0
        return (sum(vals) / len(vals) if vals else None), len(vals)

    cur, n_cur = mean_between(t_mid, t_end)
    base, n_base = mean_between(t_start, t_mid)
    pct = ((cur - base) / base * 100.0) if (cur is not None and base) else None
    return {
        "ch4_current_ppb": round(cur, 1) if cur is not None else None,
        "ch4_baseline_ppb": round(base, 1) if base is not None else None,
        "ch4_anomaly_pct": round(pct, 2) if pct is not None else None,
        "ch4_samples": n_cur,
        "has_ch4_anomaly": bool(pct is not None and pct >= CH4_ANOMALY_PCT),
    }



def fetch_gas_anomaly(
    geometry: dict,
    date_to: Optional[datetime] = None,
    recent_days: int = 7,
    baseline_days: int = 30
) -> dict:
    """Compare current Sentinel-5P CO/CH4 concentration against 30-day baseline."""
    t_curr_end = date_to or datetime.now(timezone.utc)
    t_curr_start = t_curr_end - timedelta(days=recent_days)

    t_base_end = t_curr_start
    t_base_start = t_base_end - timedelta(days=baseline_days)

    curr_co_vals: List[float] = []
    base_co_vals: List[float] = []

    curr_co_vals: List[float] = []
    base_co_vals: List[float] = []

    # Try 7 days, fallback to 14 days if cloud-obscured
    for days in (recent_days, 14, 21):
        t_curr_start = t_curr_end - timedelta(days=days)
        try:
            curr_co_vals = query_process_api(
                "sentinel-5p-l2",
                EVALSCRIPT_S5P_CO,
                geometry,
                t_curr_start.strftime("%Y-%m-%dT00:00:00Z"),
                t_curr_end.strftime("%Y-%m-%dT23:59:59Z"),
                width=8,
                height=8
            )
            # Filter out no-data / unphysical zero values
            curr_co_vals = [v for v in curr_co_vals if v > 1e-6]
            if curr_co_vals:
                break
        except Exception as exc:
            log.warning("Sentinel-5P current CO query error: %s", exc)

    try:
        base_co_vals = query_process_api(
            "sentinel-5p-l2",
            EVALSCRIPT_S5P_CO,
            geometry,
            t_base_start.strftime("%Y-%m-%dT00:00:00Z"),
            t_base_end.strftime("%Y-%m-%dT23:59:59Z"),
            width=8,
            height=8
        )
        base_co_vals = [v for v in base_co_vals if v > 1e-6]
    except Exception as exc:
        log.warning("Sentinel-5P baseline CO query error: %s", exc)

    mean_curr = (sum(curr_co_vals) / len(curr_co_vals)) if curr_co_vals else None
    mean_base = (sum(base_co_vals) / len(base_co_vals)) if base_co_vals else None

    anomaly_pct: Optional[float] = None
    if mean_curr is not None and mean_base is not None and mean_base > 1e-6:
        anomaly_pct = ((mean_curr - mean_base) / mean_base) * 100.0

    # Gas anomaly flags:
    # Smouldering peat emits elevated CO (> +20% over 30d local baseline)
    has_anomaly = bool(anomaly_pct is not None and anomaly_pct >= 20.0)

    return {
        "co_current_mol_m2": round(mean_curr, 6) if mean_curr is not None else None,
        "co_baseline_30d_mol_m2": round(mean_base, 6) if mean_base is not None else None,
        "co_anomaly_pct": round(anomaly_pct, 1) if anomaly_pct is not None else None,
        "has_gas_anomaly": has_anomaly,
        "anomaly_level": "high" if (anomaly_pct and anomaly_pct > 35) else "moderate" if has_anomaly else "normal"
    }


# ---------------------------------------------------------------------------
# Layer 3: Thermal Trend (Sentinel-3 SLSTR Nighttime Brightness / Background)
# ---------------------------------------------------------------------------
EVALSCRIPT_S3_SLSTR = """//VERSION=3
function setup() {
  return {
    input: ["S8", "dataMask"],
    output: { id: "default", bands: 1, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(sample) {
  if (sample.dataMask == 0) return [-999];
  // S8: brightness temperature at 10.85 um, in kelvin
  return [sample.S8];
}
"""


# Sentinel-3 ascending passes cross Ukraine in the evening (about 21:00 local): night-time surface.
NIGHT_PASS = {"orbitDirection": "ASCENDING"}
# Land surface brightness temperatures outside this range are no-data or broken pixels.
PLAUSIBLE_K = (180.0, 350.0)


def _make_buffered_bbox_polygon(geometry: dict, pad_deg: float = 0.08) -> dict:
    """Generate a buffered regional bounding box around the polygon for background comparison."""
    coords = geometry["coordinates"][0]
    lons = [pt[0] for pt in coords]
    lats = [pt[1] for pt in coords]
    min_lon, max_lon = min(lons) - pad_deg, max(lons) + pad_deg
    min_lat, max_lat = min(lats) - pad_deg, max(lats) + pad_deg
    return {
        "type": "Polygon",
        "coordinates": [[
            [min_lon, min_lat],
            [max_lon, min_lat],
            [max_lon, max_lat],
            [min_lon, max_lat],
            [min_lon, min_lat]
        ]]
    }


def fetch_thermal_trend(
    geometry: dict,
    date_to: Optional[datetime] = None,
    days_back: int = 14
) -> dict:
    """Evaluate Sentinel-3 SLSTR thermal surface trend and differential against surrounding background."""
    t_end = date_to or datetime.now(timezone.utc)
    t_start = t_end - timedelta(days=days_back)
    t_to_str = t_end.strftime("%Y-%m-%dT23:59:59Z")
    t_from_str = t_start.strftime("%Y-%m-%dT00:00:00Z")

    zone_vals: List[float] = []
    try:
        zone_vals = query_process_api(
            "sentinel-3-slstr",
            EVALSCRIPT_S3_SLSTR,
            geometry,
            t_from_str,
            t_to_str,
            width=8,
            height=8,
            extra_filter=NIGHT_PASS,
        )
        zone_vals = [v for v in zone_vals if PLAUSIBLE_K[0] < v < PLAUSIBLE_K[1]]
    except Exception as exc:
        log.warning("Sentinel-3 zone thermal query error: %s", exc)

    # Query background region
    bg_geom = _make_buffered_bbox_polygon(geometry)
    bg_vals: List[float] = []
    try:
        bg_vals = query_process_api(
            "sentinel-3-slstr",
            EVALSCRIPT_S3_SLSTR,
            bg_geom,
            t_from_str,
            t_to_str,
            width=16,
            height=16,
            extra_filter=NIGHT_PASS,
        )
        bg_vals = [v for v in bg_vals if PLAUSIBLE_K[0] < v < PLAUSIBLE_K[1]]
    except Exception as exc:
        log.warning("Sentinel-3 background thermal query error: %s", exc)

    mean_zone = (sum(zone_vals) / len(zone_vals)) if zone_vals else None
    mean_bg = (sum(bg_vals) / len(bg_vals)) if bg_vals else None

    temp_diff_k: Optional[float] = None
    if mean_zone is not None and mean_bg is not None:
        temp_diff_k = mean_zone - mean_bg

    # Significant thermal spike: zone is hotter than surrounding background by >= 2.5 K
    has_thermal_spike = bool(temp_diff_k is not None and temp_diff_k >= 2.5)

    return {
        "zone_brightness_temp_k": round(mean_zone, 2) if mean_zone is not None else None,
        "background_brightness_temp_k": round(mean_bg, 2) if mean_bg is not None else None,
        "delta_temp_k": round(temp_diff_k, 2) if temp_diff_k is not None else None,
        "has_thermal_spike": has_thermal_spike,
        "thermal_level": "hot_anomaly" if has_thermal_spike else "normal"
    }


# ---------------------------------------------------------------------------
# Integrated Peatland Fire Risk Synthesis
# ---------------------------------------------------------------------------
def assess_zone_fire_risk(
    zone_id: str,
    zone_name: str,
    geometry: dict,
    date_to: Optional[datetime] = None,
    force_refresh: bool = False,
    weather: Optional[dict] = None,
) -> dict:
    """Synthesize moisture deficit, gas anomaly, and thermal trend into an authoritative peat fire risk status."""
    now = time.time()
    if not force_refresh and zone_id in _analysis_cache:
        cached = _analysis_cache[zone_id]
        if now - cached["at"] < CACHE_TTL_SECONDS:
            return cached["data"]

    t_eval = date_to or datetime.now(timezone.utc)

    # 1. Fetch the 3 satellite indicators
    moisture = fetch_moisture_deficit(geometry, t_eval)
    gas = fetch_gas_anomaly(geometry, t_eval)
    gas.update(fetch_methane_anomaly(geometry, t_eval))
    thermal = fetch_thermal_trend(geometry, t_eval)

    result = classify(zone_id, zone_name, moisture, gas, thermal, t_eval, weather)
    _analysis_cache[zone_id] = {"at": now, "data": result}
    return result


# Weather: less rain than this in 30 days (ERA5-Land) counts as a dry spell. Demo value, not calibrated.
WEATHER_DRY_RAIN_MM = 20.0


def classify(zone_id: str, zone_name: str, moisture: dict, gas: dict, thermal: dict, t_eval: datetime,
             weather: Optional[dict] = None) -> dict:
    """Turn the indicators into a peat fire risk status (no network).

    Signs: dry peat (Sentinel-2 NDMI or Sentinel-1 radar), smoke gas (Sentinel-5P CO or CH4),
    night heat (Sentinel-3), dry weather (ERA5-Land rain).
    suspect: dry peat together with smoke or heat, or smoke together with heat.
    watch: any one sign. ok: none."""
    ndmi, vv = moisture.get("mean_ndmi"), moisture.get("mean_vv_db")
    co, ch4 = gas.get("co_anomaly_pct"), gas.get("ch4_anomaly_pct")
    dt = thermal.get("delta_temp_k")
    rain = (weather or {}).get("rain_30d_mm")
    signals: Dict[str, Any] = {
        "SATELLITE_NDMI_DEFICIT": {"fired": bool(moisture.get("is_dry_risk")), "value": ndmi, "threshold": 0.10,
                                   "acquired_on": moisture.get("ndmi_acquired_on"), "label": "Dry peat surface (Sentinel-2 NDMI)"},
        "SATELLITE_RADAR_DRY": {"fired": bool(moisture.get("is_radar_dry")), "value": vv, "threshold": RADAR_DRY_DB,
                                "label": "Dry peat surface (Sentinel-1 VV radar, dB)"},
        "SATELLITE_GAS_ANOMALY": {"fired": bool(gas.get("has_gas_anomaly")), "value": co, "threshold": 20.0,
                                  "label": "Carbon monoxide vs 30-day average (Sentinel-5P, %)"},
        "SATELLITE_CH4_ANOMALY": {"fired": bool(gas.get("has_ch4_anomaly")), "value": ch4, "threshold": CH4_ANOMALY_PCT,
                                  "label": "Methane, last 45 days vs the 45 before (Sentinel-5P, %)"},
        "SATELLITE_THERMAL_TREND": {"fired": bool(thermal.get("has_thermal_spike")), "value": dt, "threshold": 2.5,
                                    "label": "Night surface heat vs surroundings (Sentinel-3 SLSTR, K)"},
        "WEATHER_DRY": {"fired": bool(rain is not None and rain < WEATHER_DRY_RAIN_MM), "value": rain, "threshold": WEATHER_DRY_RAIN_MM,
                        "label": "Rain in the last 30 days (ERA5, mm)"},
    }
    dry = signals["SATELLITE_NDMI_DEFICIT"]["fired"] or signals["SATELLITE_RADAR_DRY"]["fired"]
    smoke = signals["SATELLITE_GAS_ANOMALY"]["fired"] or signals["SATELLITE_CH4_ANOMALY"]["fired"]
    heat = signals["SATELLITE_THERMAL_TREND"]["fired"]
    weather_dry = signals["WEATHER_DRY"]["fired"]
    if (dry and (smoke or heat)) or (smoke and heat):
        status, confidence = "suspect", (0.88 if dry and smoke and heat else 0.76)
        action = "Check on site: probe the peat for smouldering."
    elif dry or smoke or heat or weather_dry:
        status, confidence, action = "watch", 0.65, "Keep watching the zone."
    else:
        status, confidence, action = "ok", 0.8, "No action needed."
    return {
        "zone_id": zone_id,
        "name": zone_name,
        "status": status,
        "confidence": confidence,
        "action_required": action,
        "assessed_at": t_eval.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reasons": [s["label"] for s in signals.values() if s["fired"]],
        "signals": signals,
        "satellite_metrics": {"moisture": moisture, "gas": gas, "thermal": thermal},
        "weather": weather,
        "data_source": "Copernicus Data Space Ecosystem (Sentinel-1, -2, -3, -5P); ERA5-Land via Open-Meteo",
    }
