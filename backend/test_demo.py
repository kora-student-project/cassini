"""Checks for the demo status rules. Run: .venv/bin/python -m unittest -v"""
import io
import unittest
from datetime import timedelta
from unittest import mock

import demo


def reading(**values):
    base = {"air_temp_c": 20.0, "air_humidity_pct": 60.0, "water_level_pct": 60.0, "water_raw": 400, "gps_fix": False, "battery_v": None}
    return {**base, "received_at": demo.now_utc(), "lat": 50.389, "lon": 31.295, **values}


class StatusRules(unittest.TestCase):
    def setUp(self):
        self.saved = dict(demo.DEVICES)
        self.d = demo.Device("t-1", "Test", 50.3890, 31.2950, is_simulated=False)  # inside North bog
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
        north = next(z for z in demo.zones_geojson({d.device_id: demo.assess(d) for d in demo.DEVICES.values()})["features"] if z["properties"]["zone_id"] == "zone-north")
        # node-01 has no readings (offline), sim-02 and the test device have none/ok: zone must not be "offline"
        self.assertNotEqual(north["properties"]["status"], "offline")

    def test_half_gps_fix_does_not_break_the_map(self):
        demo.USE_GPS_POSITION = True
        demo.ingest({"device_id": "t-1", "gps_fix": True, "lat": 50.4, "lon": None})
        self.assertEqual((self.d.lat, self.d.lon), (50.3890, 31.2950))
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

    def test_without_key_template_hotspots_are_used(self):
        self.assertEqual(demo.fetch_firms(), [])
        self.assertTrue(demo.hotspots())  # the template scenario still has its hotspot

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
        self.assertEqual(opener.call_count, 1)


if __name__ == "__main__":
    unittest.main()
