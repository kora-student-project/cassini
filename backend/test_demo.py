"""Checks for the demo status rules. Run: .venv/bin/python -m unittest -v"""
import unittest
from datetime import timedelta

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


if __name__ == "__main__":
    unittest.main()
