"""Peat fire monitoring demo API (FastAPI). No authentication: this is a demo.

Run:  uvicorn main:app --host 0.0.0.0 --port 8000
Then: http://localhost:8000/docs for the API, and http://localhost:8000 for the web UI
      (after `npm run build` in ../frontend).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import copernicus_service
import demo
import layers

app = FastAPI(title="Peat fire monitoring demo API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def start_satellite() -> None:
    demo.start_satellite()


def device_or_404(device_id: str) -> demo.Device:
    d = demo.DEVICES.get(device_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return d


def reading_json(r: dict) -> dict:
    t = demo.now_utc()
    return {**r, "received_at": demo.iso(r["received_at"]), "age_seconds": round((t - r["received_at"]).total_seconds())}


def parse_time(value: Optional[str], default: datetime) -> datetime:
    if not value:
        return default
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Bad time: {value}")
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Read endpoints used by the web UI
# ---------------------------------------------------------------------------
@app.get("/api/v1/health")
def health() -> dict:
    return {"ok": True, "time": demo.iso(demo.now_utc()), "devices": len(demo.DEVICES),
            "copernicus": copernicus_service.has_credentials(), "firms": demo.firms_enabled()}


@app.get("/api/v1/assessments/geojson")
def assessments_geojson() -> dict:
    """Devices with their status, plus satellite hotspots, as one GeoJSON FeatureCollection."""
    features = []
    for d in demo.DEVICES.values():
        a = demo.assess(d)
        r = demo.latest_reading(d)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [d.lon, d.lat]},
                "properties": {
                    "device_id": d.device_id,
                    "name": d.name,
                    "status": a["status"],
                    "confidence": a["confidence"],
                    "reasons": a["reasons"],
                    "age_seconds": None if r is None else round((demo.now_utc() - r["received_at"]).total_seconds()),
                    "is_simulated": d.is_simulated,
                },
            }
        )
    t = demo.now_utc()
    for h in demo.hotspots(t):
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]},
                "properties": {
                    "kind": "satellite_hotspot",
                    "acquired_at": demo.iso(h["acquired_at"]),
                    "age_hours": round((t - h["acquired_at"]).total_seconds() / 3600, 1),
                    "source": h["source"],
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


@app.get("/api/v1/zones")
def zones() -> dict:
    assessments = {d.device_id: demo.assess(d) for d in demo.DEVICES.values()}
    return demo.zones_geojson(assessments)


@app.get("/api/v1/devices")
def devices() -> List[dict]:
    return [
        {"device_id": d.device_id, "name": d.name, "lat": d.lat, "lon": d.lon, "is_simulated": d.is_simulated, "zone_id": demo.zone_of(d)}
        for d in demo.DEVICES.values()
    ]


@app.get("/api/v1/devices/{device_id}/assessment")
def device_assessment(device_id: str) -> dict:
    return demo.assess(device_or_404(device_id))


@app.get("/api/v1/devices/{device_id}/latest")
def device_latest(device_id: str) -> dict:
    d = device_or_404(device_id)
    r = demo.latest_reading(d)
    if r is None:
        raise HTTPException(status_code=404, detail="No readings yet")
    return {**reading_json(r), "is_simulated": d.is_simulated}


@app.get("/api/v1/devices/{device_id}/readings")
def device_readings(
    device_id: str,
    from_: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    limit: int = Query(360, ge=1, le=5000),
) -> List[dict]:
    """Readings in [from, to] (default: last hour), evenly thinned to at most `limit` points."""
    d = device_or_404(device_id)
    end = parse_time(to, demo.now_utc())
    start = parse_time(from_, end - timedelta(hours=1))
    rows = demo.readings_between(d, start, end)
    if len(rows) > limit:
        stride = len(rows) / limit
        rows = [rows[int(i * stride)] for i in range(limit - 1)] + [rows[-1]]
    return [reading_json(r) for r in rows]


@app.get("/api/v1/devices/{device_id}/satellite")
def device_satellite(device_id: str) -> dict:
    return demo.satellite_for(device_or_404(device_id))


@app.get("/api/v1/satellite/peat-risk")
def satellite_peat_risk() -> dict:
    """Peat fire risk of every zone from Copernicus satellites (moisture, carbon monoxide, night heat)."""
    return {"source": demo._sat["source"], "zones": [{"zone_id": z["zone_id"], "name": z["name"], **(demo.satellite_zone(z["zone_id"]) or {})} for z in demo.ZONES]}


@app.post("/api/v1/satellite/analyze-polygon")
def analyze_custom_polygon(body: dict) -> dict:
    """Analyse any peatland polygon with Copernicus (slow, needs credentials).
    Body: { "geometry": { "type": "Polygon", "coordinates": [[[lon, lat], ...]] }, "name": "Bog 1" }
    """
    if not copernicus_service.has_credentials():
        raise HTTPException(status_code=503, detail="Copernicus credentials are not set (CDSE_CLIENT_ID, CDSE_CLIENT_SECRET)")
    geom = body.get("geometry") or body
    if geom.get("type") != "Polygon" or not isinstance(geom.get("coordinates"), list):
        raise HTTPException(status_code=422, detail="geometry must be a GeoJSON Polygon")
    return copernicus_service.assess_zone_fire_risk("custom-polygon", str(body.get("name", "Custom peatland")), geom, force_refresh=True)


@app.get("/api/v1/tiles/{layer}/{z}/{x}/{y}.png")
def map_tile(layer: str, z: int, x: int, y: int) -> Response:
    """Map layer tile (XYZ, web-Mercator): `moisture` (Sentinel-2 NDMI) or `relief` (Copernicus DEM)."""
    if layer not in layers.LAYERS:
        raise HTTPException(status_code=404, detail="Unknown layer")
    if not (0 <= z <= 18 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(status_code=404, detail="No such tile")
    if not copernicus_service.has_credentials():
        raise HTTPException(status_code=503, detail="Copernicus credentials are not set (CDSE_CLIENT_ID, CDSE_CLIENT_SECRET)")
    try:
        png = layers.tile(layer, z, x, y)
    except Exception as exc:  # Sentinel Hub error, quota, network
        raise HTTPException(status_code=502, detail=f"Sentinel Hub: {type(exc).__name__}")
    if png is None:
        raise HTTPException(status_code=404, detail=f"Zoom in: this layer starts at zoom {layers.LAYERS[layer]['min_zoom']}")
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/v1/alerts")
def alerts(state: str = Query("all", pattern="^(all|open)$")) -> List[dict]:
    rows = demo.alerts()
    return rows if state == "all" else [a for a in rows if a["closed_at"] is None]


# ---------------------------------------------------------------------------
# Ingest from the ESP8266 node (no authentication in the demo)
# ---------------------------------------------------------------------------
class ReadingIn(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=64, examples=["node-01"])
    name: Optional[str] = Field(None, max_length=64)
    air_temp_c: Optional[float] = Field(None, ge=-40, le=80)
    air_humidity_pct: Optional[float] = Field(None, ge=0, le=100)
    water_raw: Optional[int] = Field(None, ge=0, le=1023, description="HW-038 raw ADC value (ESP8266 A0)")
    water_level_pct: Optional[float] = Field(None, ge=0, le=100, description="If omitted, computed from water_raw")
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)
    gps_fix: bool = False
    battery_v: Optional[float] = Field(None, ge=0, le=10)
    gnss_fix_quality: Optional[int] = Field(None, ge=0, le=8, description="NMEA GGA fix quality: 1 = GNSS, 2 = differential (SBAS/EGNOS)")
    satellites_used: Optional[int] = Field(None, ge=0, le=64)
    galileo_in_view: Optional[int] = Field(None, ge=0, le=64, description="Galileo satellites in view (GAGSV), needs a multi-GNSS receiver")
    galileo_enabled: Optional[bool] = Field(None, description="The receiver accepted the Galileo configuration (UBX ACK)")
    sbas_enabled: Optional[bool] = Field(None, description="The receiver accepted the SBAS/EGNOS configuration (UBX ACK)")


@app.post("/api/v1/readings", status_code=201)
def post_reading(body: ReadingIn) -> dict:
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        d = demo.ingest(data)
    except demo.TooManyDevices:
        raise HTTPException(status_code=409, detail=f"Device limit reached ({demo.MAX_DEVICES}); set MAX_DEVICES to allow more")
    a = demo.assess(d)
    return {"ok": True, "device_id": d.device_id, "status": a["status"], "reasons": a["reasons"]}


@app.post("/api/v1/demo/restart")
def restart_demo() -> dict:
    """Restart the Node 03 smouldering scenario from the beginning (handy right before a pitch)."""
    demo.restart_scenario()
    return {"ok": True, "phases": [{"status": n, "seconds": s} for n, s in demo.SCENARIO_PHASES]}


# ---------------------------------------------------------------------------
# Serve the built web UI from the same address (one process for the whole demo)
# ---------------------------------------------------------------------------
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="ui")
