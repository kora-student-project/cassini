#!/usr/bin/env python3
"""CLI utility to assess peatland fire risk zones using real satellite data from Copernicus.

Data sources:
- Sentinel-2: NDMI (Moisture Deficit: NDMI < 0.1)
- Sentinel-1: SAR VV backscatter (soil moisture & roughness)
- Sentinel-5P: CO/CH4 concentration vs 30-day baseline anomaly (%)
- Sentinel-3 SLSTR: Nighttime surface temperature trend vs background (delta K)

Usage:
    python backend/satellite_peat_fire.py
    python backend/satellite_peat_fire.py --output-geojson peat_risk.geojson
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import copernicus_service
import demo

# Terminal colors for neat CLI reporting
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


def print_banner():
    print(f"{CYAN}{BOLD}======================================================================{RESET}")
    print(f"{CYAN}{BOLD}   FIRESIGHT Cassini — Моніторинг ризику загоряння торфовищ           {RESET}")
    print(f"{CYAN}   Реальні дані сузір'я Sentinel (Copernicus Data Space Ecosystem)    {RESET}")
    print(f"{CYAN}{BOLD}======================================================================{RESET}\n")


def status_badge(status: str) -> str:
    if status == "suspect":
        return f"{RED}{BOLD}[КРИТИЧНО: ЙМОВІРНЕ ЗАГОРЯННЯ]{RESET}"
    elif status == "watch":
        return f"{YELLOW}{BOLD}[УВАГА: СУХИЙ ТОРФ / АНОМАЛІЯ]{RESET}"
    else:
        return f"{GREEN}[БЕЗПЕЧНО / НОРМА]{RESET}"


def run_analysis(output_geojson_path: Optional[str] = None, output_json_path: Optional[str] = None):
    print_banner()

    print(f"Підключення до Copernicus Data Space Ecosystem...")
    print(f"Client ID: {copernicus_service.CDSE_CLIENT_ID}")
    try:
        token = copernicus_service.get_access_token()
        print(f"{GREEN}✓ Авторизація успішна (OAuth2 токен отримано).{RESET}\n")
    except Exception as exc:
        print(f"{RED}✗ Помилка авторизації в Copernicus Data Space: {exc}{RESET}")
        print("Перевірте client_id та client_secret.")
        sys.exit(1)

    print(f"Аналіз торфовищних полігонів ({len(demo.ZONES)} тестових зон у басейні р. Трубіж, Київщина):\n")

    features = []
    zone_reports = []

    for idx, z in enumerate(demo.ZONES, 1):
        zone_id = z["zone_id"]
        zone_name = z["name"]
        ring = z["ring"]
        polygon_geom = {"type": "Polygon", "coordinates": [ring]}

        print(f"{BOLD}[{idx}/{len(demo.ZONES)}] Зона: {zone_name} ({zone_id}){RESET}")
        print(f"  Координати: {ring[0]} ... {len(ring)} вершин, площа: ~{demo.ring_area_ha(ring):.0f} га")
        print(f"  Запит супутників Sentinel-2, Sentinel-1, Sentinel-5P, Sentinel-3...")

        try:
            res = copernicus_service.assess_zone_fire_risk(
                zone_id,
                zone_name,
                polygon_geom,
                force_refresh=True
            )
        except Exception as exc:
            print(f"  {RED}Помилка збору даних для зони {zone_id}: {exc}{RESET}")
            continue

        status = res["status"]
        moisture = res["satellite_metrics"]["moisture"]
        gas = res["satellite_metrics"]["gas"]
        thermal = res["satellite_metrics"]["thermal"]

        ndmi_str = f"{moisture['mean_ndmi']:.3f}" if moisture['mean_ndmi'] is not None else "Немає безхмарного кадру"
        vv_str = f"{moisture['mean_vv_db']:.1f} dB" if moisture['mean_vv_db'] is not None else "Н/Д"
        co_anom_str = f"{gas['co_anomaly_pct']:+.1f}%" if gas['co_anomaly_pct'] is not None else "Н/Д"
        delta_t_str = f"{thermal['delta_temp_k']:+.1f} K" if thermal['delta_temp_k'] is not None else "Н/Д"

        print(f"  Статус: {status_badge(status)} (достовірність: {res['confidence']*100:.0f}%)")
        print(f"  1. Дефіцит вологи: NDMI = {ndmi_str} (критично < 0.10) | Радар Sentinel-1 VV = {vv_str}")
        print(f"  2. Газ CO (Sentinel-5P): відхилення від 30-денного фону = {co_anom_str} (аномалія >= +20%)")
        print(f"  3. Тепло SLSTR (Sentinel-3): градієнт нічної температури = {delta_t_str} (аномалія >= +2.5 K)")
        print(f"  Причини/ознаки:")
        for r in res["reasons"]:
            print(f"    - {r}")
        print(f"  Рекомендована дія: {BOLD}{res['action_required']}{RESET}")
        print("-" * 70)

        zone_reports.append(res)

        features.append({
            "type": "Feature",
            "geometry": polygon_geom,
            "properties": {
                "zone_id": zone_id,
                "name": zone_name,
                "status": status,
                "confidence": res["confidence"],
                "action": res["action_required"],
                "mean_ndmi": moisture["mean_ndmi"],
                "mean_vv_db": moisture["mean_vv_db"],
                "co_anomaly_pct": gas["co_anomaly_pct"],
                "delta_temp_k": thermal["delta_temp_k"],
                "reasons": res["reasons"],
                "assessed_at": res["assessed_at"],
                "source": "Copernicus Data Space Ecosystem"
            }
        })

    # Save output GeoJSON
    geojson_path = Path(output_geojson_path) if output_geojson_path else backend_dir / "satellite_peatland_risk.geojson"
    geojson_data = {
        "type": "FeatureCollection",
        "metadata": {
            "title": "Copernicus Peatland Fire Risk Assessment",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "sensor_systems": ["Sentinel-2 NDMI", "Sentinel-1 VV", "Sentinel-5P CO", "Sentinel-3 SLSTR"]
        },
        "features": features
    }
    with open(geojson_path, "w", encoding="utf-8") as f:
        json.dump(geojson_data, f, ensure_ascii=False, indent=2)
    print(f"\n{GREEN}✓ GeoJSON збережено: {geojson_path}{RESET}")

    # Save output JSON report
    json_path = Path(output_json_path) if output_json_path else backend_dir / "satellite_report.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(zone_reports, f, ensure_ascii=False, indent=2)
    print(f"{GREEN}✓ Повний звіт JSON збережено: {json_path}{RESET}")


def main():
    parser = argparse.ArgumentParser(description="Sentinel Peat Fire Early Warning Analyzer")
    parser.add_argument("--output-geojson", type=str, default=None, help="Шлях для збереження GeoJSON файлу")
    parser.add_argument("--output-json", type=str, default=None, help="Шлях для збереження JSON звіту")
    args = parser.parse_args()

    run_analysis(args.output_geojson, args.output_json)


if __name__ == "__main__":
    main()
