"""Copernicus reanalysis via the Open-Meteo archive API: rain from ERA5, air temperature and top-soil
moisture from ERA5-Land.

The requests ask for `models=era5` and `models=era5_land`; Open-Meteo documents both as ECMWF/Copernicus
Climate Change Service reanalyses. Open-Meteo does not serve rain for ERA5-Land, hence ERA5 for rain.
No key needed (Open-Meteo is free for non-commercial use). ERA5-Land arrives about 5 days late, so the
window ends at the last day that has data.
"""
from __future__ import annotations

import json
import logging
import ssl
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import List, Optional

log = logging.getLogger("weather")

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
RAIN_MODEL = "era5"
LAND_MODEL = "era5_land"
WINDOW_DAYS = 30
TIMEOUT_S = 30


def _get(lat: float, lon: float, today: date, model: str, **fields: str) -> dict:
    q = urllib.parse.urlencode({
        "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
        "start_date": (today - timedelta(days=WINDOW_DAYS + 10)).isoformat(), "end_date": today.isoformat(),
        "models": model, "timezone": "UTC", **fields,
    })
    with urllib.request.urlopen(f"{ARCHIVE_URL}?{q}", timeout=TIMEOUT_S, context=ssl.create_default_context()) as resp:
        return json.loads(resp.read().decode())


def fetch_raw(lat: float, lon: float, today: Optional[date] = None) -> dict:
    """Daily rain (ERA5) merged with daily max temperature and hourly top-soil moisture (ERA5-Land)."""
    today = today or date.today()
    rain = _get(lat, lon, today, RAIN_MODEL, daily="precipitation_sum")
    land = _get(lat, lon, today, LAND_MODEL, daily="temperature_2m_max", hourly="soil_moisture_0_to_7cm")
    daily = {"time": rain["daily"]["time"], "precipitation_sum": rain["daily"]["precipitation_sum"]}
    tmax = dict(zip(land.get("daily", {}).get("time", []), land.get("daily", {}).get("temperature_2m_max", [])))
    daily["temperature_2m_max"] = [tmax.get(d) for d in daily["time"]]
    return {"daily": daily, "hourly": land.get("hourly", {})}


def summarise(raw: dict) -> Optional[dict]:
    """30 days up to the last day with data: total rain, hottest day, latest daily mean top-soil moisture."""
    daily = raw.get("daily", {})
    days: List[str] = daily.get("time", [])
    rain, tmax = daily.get("precipitation_sum", []), daily.get("temperature_2m_max", [])
    have = [i for i, r in enumerate(rain) if r is not None]
    if not have:
        return None
    last = have[-1]
    window = [i for i in have if i > last - WINDOW_DAYS]
    soil_by_day: dict = {}
    hourly = raw.get("hourly", {})
    for t, v in zip(hourly.get("time", []), hourly.get("soil_moisture_0_to_7cm", [])):
        if v is not None:
            soil_by_day.setdefault(t[:10], []).append(v)
    soil_days = sorted(soil_by_day)
    temps = [tmax[i] for i in window if i < len(tmax) and tmax[i] is not None]
    return {
        "rain_30d_mm": round(sum(rain[i] for i in window), 1),
        "max_air_temp_c": max(temps) if temps else None,
        "soil_moisture_m3m3": round(sum(soil_by_day[soil_days[-1]]) / len(soil_by_day[soil_days[-1]]), 3) if soil_days else None,
        "period_from": days[window[0]],
        "period_to": days[last],
        "source": "Copernicus ERA5 (rain) and ERA5-Land (soil moisture, temperature) via Open-Meteo",
    }


def zone_weather(lat: float, lon: float) -> Optional[dict]:
    try:
        return summarise(fetch_raw(lat, lon))
    except Exception as exc:
        log.warning("ERA5-Land request failed: %s", exc)
        return None
