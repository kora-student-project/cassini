"""Checks for the demo status rules. Run: .venv/bin/python -m unittest -v"""
import io
import json
import tempfile
import unittest
from pathlib import Path
from datetime import timedelta
from unittest import mock

import advice
import layers
import catalogue
import copernicus_service
import demo
import weather


def reading(**values):
    base = {"air_temp_c": 20.0, "air_humidity_pct": 60.0, "water_level_pct": 60.0, "water_raw": 400, "gps_fix": False, "battery_v": None}
    return {**base, "received_at": demo.now_utc(), "lat": 50.2848, "lon": 31.38003, **values}


class StatusRules(unittest.TestCase):
    def setUp(self):
        self.saved = dict(demo.DEVICES)
        self.d = demo.Device("t-1", "Test", 50.2848, 31.38003, is_simulated=False)  # inside Borshchiv peatland
        demo.DEVICES["t-1"] = self.d

    def tearDown(self):
        demo.DEVICES.clear()
        demo.DEVICES.update(self.saved)
        demo.USE_GPS_POSITION = False

    def status(self, **values):
        self.d.readings.clear()
        self.d.readings.append(reading(**values))
        return demo.assess(self.d)["status"]

    def test_device_statuses(self):
        self.assertEqual(self.status(), "ok")
        self.assertEqual(self.status(water_level_pct=20.0), "watch")
        self.assertEqual(self.status(water_level_pct=20.0, air_temp_c=40.0), "suspect")
        self.assertEqual(self.status(air_temp_c=40.0, air_humidity_pct=20.0), "suspect")
        self.d.readings.clear()
        self.assertEqual(demo.assess(self.d)["status"], "offline")
        self.d.readings.append(reading(received_at=demo.now_utc() - timedelta(minutes=11)))
        self.assertEqual(demo.assess(self.d)["status"], "offline")

    def test_zone_ignores_silent_device_while_others_report(self):
        north = next(z for z in demo.zones_geojson({d.device_id: demo.assess(d) for d in demo.DEVICES.values()})["features"] if z["properties"]["zone_id"] == "zone-borshchiv")
        # node-01 has no readings (offline), sim-02 and the test device have none/ok: zone must not be "offline"
        self.assertNotEqual(north["properties"]["status"], "offline")

    def test_half_gps_fix_does_not_break_the_map(self):
        demo.USE_GPS_POSITION = True
        demo.ingest({"device_id": "t-1", "gps_fix": True, "lat": 50.4, "lon": None})
        self.assertEqual((self.d.lat, self.d.lon), (50.2848, 31.38003))
        demo.zones_geojson({d.device_id: demo.assess(d) for d in demo.DEVICES.values()})

    def test_device_cap(self):
        with self.assertRaises(demo.TooManyDevices):
            for i in range(demo.MAX_DEVICES + 1):
                demo.ingest({"device_id": f"spam-{i}"})

    def test_water_percent_from_raw(self):
        self.assertEqual(demo.water_pct_from_raw(demo.WATER_RAW_DRY), 0.0)
        self.assertEqual(demo.water_pct_from_raw(demo.WATER_RAW_WET + 100), 100.0)
        self.assertIsNone(demo.water_pct_from_raw(None))


SAMPLE_FIRMS = """latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight
50.3930,31.3400,330.1,0.5,0.5,2026-11-28,1355,N,VIIRS,h,2.0NRT,290.2,6.1,D
50.3800,31.3000,310.0,0.5,0.5,2026-11-28,0830,N,VIIRS,l,2.0NRT,285.0,,D
bad,row,,,,,,,,,,,,
"""


class Firms(unittest.TestCase):
    def setUp(self):
        self.key, self.cache = demo.FIRMS_MAP_KEY, dict(demo._firms_cache)
        demo.FIRMS_MAP_KEY = ""
        demo._firms_cache.update(at=float("-inf"), rows=[])

    def tearDown(self):
        demo.FIRMS_MAP_KEY = self.key
        demo._firms_cache.update(self.cache)

    def test_parse_skips_bad_rows_and_maps_confidence(self):
        rows = demo.parse_firms_csv(SAMPLE_FIRMS)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["confidence"], "high")
        self.assertEqual(rows[0]["frp_mw"], 6.1)
        self.assertEqual(rows[0]["acquired_at"].isoformat(), "2026-11-28T13:55:00+00:00")
        self.assertIsNone(rows[1]["frp_mw"])
        self.assertEqual(rows[1]["acquired_at"].isoformat(), "2026-11-28T08:30:00+00:00")

    def test_without_key_there_are_no_hotspots(self):
        self.assertEqual(demo.fetch_firms(), [])
        self.assertEqual(demo.hotspots(), [])  # no made-up hotspots without a key
        self.assertFalse(demo.firms_enabled())

    def test_with_key_uses_firms_rows(self):
        demo.FIRMS_MAP_KEY = "test-key"
        with mock.patch.object(demo.urllib.request, "urlopen", return_value=io.BytesIO(SAMPLE_FIRMS.encode()).__enter__()) as opener:
            rows = demo.hotspots(demo.parse_firms_csv(SAMPLE_FIRMS)[0]["acquired_at"] + timedelta(minutes=5))
        self.assertEqual(len(rows), 2)
        self.assertIn("test-key", opener.call_args[0][0])  # key goes in the URL only

    def test_failed_request_does_not_raise_and_keeps_last_data(self):
        demo.FIRMS_MAP_KEY = "test-key"
        demo._firms_cache.update(at=float("-inf"), rows=demo.parse_firms_csv(SAMPLE_FIRMS))
        with mock.patch.object(demo.urllib.request, "urlopen", side_effect=OSError("offline")):
            rows = demo.fetch_firms()
        self.assertEqual(len(rows), 2)  # last good rows, no exception

    def test_cache_avoids_a_second_request(self):
        demo.FIRMS_MAP_KEY = "test-key"
        with mock.patch.object(demo.urllib.request, "urlopen", return_value=io.BytesIO(SAMPLE_FIRMS.encode()).__enter__()) as opener:
            demo.fetch_firms()
            demo.fetch_firms()
        self.assertEqual(opener.call_count, len(demo.FIRMS_SOURCES))  # one request per satellite, then cached


class SatelliteRisk(unittest.TestCase):
    def setUp(self):
        self.saved, self.path = dict(demo._sat), demo.SAT_REPORT_PATH
        self.tmp = tempfile.TemporaryDirectory()
        demo.SAT_REPORT_PATH = Path(self.tmp.name) / "report.json"

    def tearDown(self):
        demo._sat.clear()
        demo._sat.update(self.saved)
        demo.SAT_REPORT_PATH = self.path
        self.tmp.cleanup()

    def rule(self, ndmi, co, dt):
        return copernicus_service.classify("z", "Z", {"mean_ndmi": ndmi, "is_dry_risk": ndmi is not None and ndmi < 0.1},
                                           {"co_anomaly_pct": co, "has_gas_anomaly": co is not None and co >= 20},
                                           {"delta_temp_k": dt, "has_thermal_spike": dt is not None and dt >= 2.5}, demo.now_utc())["status"]

    def test_rule(self):
        self.assertEqual(self.rule(0.3, 5.0, 0.2), "ok")
        self.assertEqual(self.rule(0.05, 5.0, 0.2), "watch")
        self.assertEqual(self.rule(0.05, 25.0, 0.2), "suspect")
        self.assertEqual(self.rule(0.05, None, 3.0), "suspect")
        self.assertEqual(self.rule(None, None, None), "ok")  # no data is not a risk signal by itself

    def test_without_credentials_or_report_uses_marked_examples(self):
        with mock.patch.object(copernicus_service, "has_credentials", return_value=False):
            demo.start_satellite(background=False)
        self.assertEqual(demo._sat["source"], "example")
        self.assertEqual(demo.satellite_zone("zone-korzhi")["status"], "suspect")
        self.assertIn("Example", demo.satellite_zone("zone-korzhi")["source_text"])

    def test_saved_report_is_used(self):
        row = demo._example_satellite()["zone-borshchiv"]
        demo.SAT_REPORT_PATH.write_text(json.dumps([{**row, "status": "watch"}]))
        with mock.patch.object(copernicus_service, "has_credentials", return_value=False):
            demo.start_satellite(background=False)
        self.assertEqual(demo._sat["source"], "saved")
        self.assertEqual(demo.satellite_zone("zone-borshchiv")["status"], "watch")
        self.assertIsNone(demo.satellite_zone("zone-korzhi"))

    def test_zone_takes_the_worse_of_satellite_and_sensors(self):
        demo._sat.update(source="example", zones=demo._example_satellite())
        zones = {f["properties"]["zone_id"]: f["properties"] for f in demo.zones_geojson({d.device_id: demo.assess(d) for d in demo.DEVICES.values()})["features"]}
        self.assertEqual(zones["zone-korzhi"]["status"], "suspect")  # satellite: dry peat + carbon monoxide
        self.assertEqual(zones["zone-pylypche"]["satellite_status"], "ok")
        self.assertIn(zones["zone-pylypche"]["status"], ("ok", "watch", "suspect"))  # a silent sensor never hides the satellite risk

    def test_failed_refresh_keeps_previous_data(self):
        demo._sat.update(source="saved", zones={"zone-borshchiv": demo._example_satellite()["zone-borshchiv"]})
        with mock.patch.object(copernicus_service, "assess_zone_fire_risk", side_effect=OSError("offline")):
            demo.refresh_satellite()
        self.assertEqual(demo._sat["source"], "saved")
        self.assertFalse(demo.SAT_REPORT_PATH.exists())

    def test_refresh_does_missing_zones_first_and_shows_each_result(self):
        first = demo.ZONES[0]["zone_id"]
        demo._sat.update(source="saved", zones={first: demo._example_satellite()[first]})
        order, seen = [], []
        def fake(zid, name, geom, **kw):
            order.append(zid)
            seen.append(len(demo._sat["zones"]))  # zones visible when this one starts
            return demo._example_satellite().get(zid) or {"zone_id": zid, "status": "ok", "signals": {}}
        with mock.patch.object(copernicus_service, "assess_zone_fire_risk", side_effect=fake), \
                mock.patch.object(copernicus_service, "fetch_ndmi_grid", return_value=None):
            demo.refresh_satellite()
        self.assertEqual(order[-1], first)  # the zone that already had data goes last
        self.assertEqual(seen[:3], [1, 2, 3])  # each result is visible before the next zone starts
        self.assertEqual(demo._sat["source"], "live")
        self.assertTrue(demo.SAT_REPORT_PATH.exists())


class TiffParser(unittest.TestCase):
    def test_sentinel_hub_tile_is_cropped_to_the_image(self):
        data = (Path(__file__).parent / "testdata" / "sentinel2_ndmi_sample.tif").read_bytes()
        values = copernicus_service.parse_tiff_float32(data)
        self.assertLessEqual(len(values), 16 * 16)  # a 16x16 image, not the 256x256 padded tile
        self.assertTrue(all(-1 <= v <= 1 for v in values))


class MoreSignals(unittest.TestCase):
    def rule(self, **kw):
        m = {"mean_ndmi": kw.get("ndmi", 0.3), "is_dry_risk": kw.get("ndmi", 0.3) < 0.1, "mean_vv_db": kw.get("vv", -10.0),
             "is_radar_dry": kw.get("vv", -10.0) < copernicus_service.RADAR_DRY_DB}
        g = {"co_anomaly_pct": 0.0, "has_gas_anomaly": False, "ch4_anomaly_pct": kw.get("ch4"), "has_ch4_anomaly": (kw.get("ch4") or 0) >= copernicus_service.CH4_ANOMALY_PCT}
        th = {"delta_temp_k": kw.get("dt", 0.0), "has_thermal_spike": kw.get("dt", 0.0) >= 2.5}
        return copernicus_service.classify("z", "Z", m, g, th, demo.now_utc(), kw.get("weather"))["status"]

    def test_radar_alone_marks_dry_peat(self):
        self.assertEqual(self.rule(vv=-16.0), "watch")
        self.assertEqual(self.rule(vv=-16.0, dt=3.0), "suspect")  # dry by radar + night heat

    def test_methane_counts_as_smoke(self):
        self.assertEqual(self.rule(ch4=1.5), "watch")
        self.assertEqual(self.rule(ndmi=0.05, ch4=1.5), "suspect")

    def test_dry_weather_alone_is_watch(self):
        self.assertEqual(self.rule(weather={"rain_30d_mm": 5.0}), "watch")
        self.assertEqual(self.rule(weather={"rain_30d_mm": 60.0}), "ok")

    def test_era5_land_summary_ends_at_last_day_with_data(self):
        raw = {"daily": {"time": ["2026-11-01", "2026-11-02", "2026-11-03"], "precipitation_sum": [2.0, 3.5, None], "temperature_2m_max": [5.0, 7.0, None]},
               "hourly": {"time": ["2026-11-02T00:00", "2026-11-02T01:00"], "soil_moisture_0_to_7cm": [0.30, 0.32]}}
        w = weather.summarise(raw)
        self.assertEqual((w["rain_30d_mm"], w["period_to"], w["max_air_temp_c"], w["soil_moisture_m3m3"]), (5.5, "2026-11-02", 7.0, 0.31))
        self.assertIsNone(weather.summarise({"daily": {"time": [], "precipitation_sum": []}}))

    def test_catalogue_summary(self):
        items = [{"properties": {"datetime": "2026-11-27T09:02:29Z", "eo:cloud_cover": 99.5}},
                 {"properties": {"datetime": "2026-11-22T09:03:01Z", "eo:cloud_cover": 29.2}}]
        s = catalogue.summarise(items)
        self.assertEqual((s["latest"], s["latest_clear"], s["count"]), ("2026-11-27T09:02:29Z", "2026-11-22T09:03:01Z", 2))
        self.assertEqual(catalogue.summarise(items, ("sat:orbit_state", "ascending"))["count"], 0)

    def test_placement_prefers_dry_cells_far_from_sensors_inside_the_bog(self):
        z = next(z for z in demo.ZONES if z["zone_id"] == "zone-borshchiv")
        centres = advice.cell_centres(z["ring"])
        ndmi = [0.30] * len(centres)
        driest = next(i for i, (la, lo) in enumerate(centres) if advice._inside(lo, la, z["ring"]))
        ndmi[driest] = -0.40
        p = advice.sensor_placement(z["ring"], [], ndmi)
        self.assertEqual(p["factors"]["dryness"], "used")
        self.assertEqual((p["suggestions"][0]["lat"], p["suggestions"][0]["lon"]), tuple(round(v, 5) for v in centres[driest]))
        for s in p["suggestions"]:
            self.assertTrue(advice._inside(s["lon"], s["lat"], z["ring"]))  # peat mask
        self.assertEqual(advice.sensor_placement(z["ring"], [], None)["factors"]["dryness"], "unavailable")

    def test_rewetting_priority(self):
        self.assertEqual(advice.rewetting(20.0, 35.0, True, 5.0, 20.0)["priority"], "high")
        self.assertEqual(advice.rewetting(None, 35.0, True, 5.0, 20.0)["priority"], "medium")
        self.assertEqual(advice.rewetting(60.0, 35.0, False, 80.0, 20.0)["priority"], "low")

    def test_grid_keeps_nodata_positions(self):
        data = (Path(__file__).parent / "testdata" / "sentinel2_ndmi_sample.tif").read_bytes()
        grid = copernicus_service.parse_tiff_float32(data, keep_nodata=True)
        self.assertEqual(len(grid), 16 * 16)
        self.assertEqual(len([v for v in grid if v is not None]), len(copernicus_service.parse_tiff_float32(data)))


class MapLayers(unittest.TestCase):
    def test_tile_bounds(self):
        o = layers.ORIGIN
        self.assertEqual(layers.tile_bbox(0, 0, 0), (-o, -o, o, o))
        self.assertEqual(layers.tile_bbox(1, 1, 0), (0.0, 0.0, o, o))  # north-east quarter

    def test_below_min_zoom_no_request(self):
        with mock.patch.object(layers, "render") as render:
            self.assertIsNone(layers.tile("moisture", layers.LAYERS["moisture"]["min_zoom"] - 1, 0, 0))
        render.assert_not_called()

    def test_tiles_are_cached(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(layers, "CACHE_DIR", Path(d)), \
                mock.patch.object(layers, "render", return_value=b"png") as render:
            self.assertEqual(layers.tile("relief", 12, 2405, 1382), b"png")
            self.assertEqual(layers.tile("relief", 12, 2405, 1382), b"png")
        self.assertEqual(render.call_count, 1)


class OtherCountry(unittest.TestCase):
    def test_polish_peatlands_have_no_sensors_and_use_satellite_status(self):
        polish = [z for z in demo.ZONES if z.get("country") == "Poland"]
        self.assertEqual(len(polish), 4)
        saved = dict(demo._sat)
        try:
            zid = polish[0]["zone_id"]
            row = copernicus_service.classify(zid, polish[0]["name"], {"mean_ndmi": 0.05, "is_dry_risk": True},
                                              {"co_anomaly_pct": 0.0, "has_gas_anomaly": False}, {"delta_temp_k": 0.0, "has_thermal_spike": False}, demo.now_utc())
            demo._sat.update(source="live", zones={zid: row})
            fc = demo.zones_geojson({d.device_id: demo.assess(d) for d in demo.DEVICES.values()})
            p = next(f["properties"] for f in fc["features"] if f["properties"]["zone_id"] == zid)
            self.assertEqual((p["country"], p["sensor_status"], p["status"], p["device_ids"]), ("Poland", "empty", "watch", []))
        finally:
            demo._sat.clear()
            demo._sat.update(saved)


if __name__ == "__main__":
    unittest.main()
