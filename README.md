# Cassini — peat fire early warning

The dashboard shows which peatland zones are at risk of catching fire. The risk comes from Copernicus satellites: dry peat (Sentinel-2), carbon monoxide (Sentinel-5P) and night heat (Sentinel-3). Low-cost ground nodes in the zones measure the water in the peat and the air above it. They confirm the risk on site, and they raise an alarm between satellite passes.

This repository is a hackathon demo: simple, no authentication, template data plus one real sensor node.

```
frontend/   web dashboard (React + Vite)          -> see frontend/README.md
backend/    demo API (Python, FastAPI)            -> backend/main.py, backend/demo.py
firmware/   ESP8266 node (Wemos D1 mini, PlatformIO) -> firmware/src/main.cpp
docs/       wiring diagram                        -> docs/wiring.svg
```

## Design

Screens and components: [Figma: Peat fire monitoring, clear UI](https://www.figma.com/design/JhLXSNtHHYwUYiqUZXzTnS) (desktop map, device page, phone map).

Rules the UI follows so it needs no explaining:

- the header says what the site is;
- the map page opens with one sentence on what needs attention;
- zones are grouped by what they need, with the urgent one as a black block;
- every status says what to do ("Possible fire: check on site");
- every reading is shown next to its limit ("28 %, dry below 35 %");
- codes and raw values sit under "Technical details".

## Run the demo (one command)

Needs Python 3.9+ and Node.js 18+.

```bash
./start.sh
```

It installs what is missing, builds the dashboard and starts the backend, which serves both the dashboard and the API:

- dashboard: http://localhost:8000
- API docs (try every endpoint in the browser): http://localhost:8000/docs
- from a phone or the ESP8266 on the same Wi-Fi: `http://<laptop IP>:8000` (the script prints it)

Without the script:

```bash
python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt
cd frontend && npm ci && npm run build && cd ..
cd backend && .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
```

On Windows use `backend\.venv\Scripts\pip` and `backend\.venv\Scripts\uvicorn` instead.

## What the demo shows

Four real bogs in the Trubizh river basin around Baryshivka (Kyiv oblast), with outlines from OpenStreetMap (`natural=wetland`), each named after the nearest village: Paryshkiv bog (110 ha), Lukashi bog (24 ha), Rudnytske bog (12 ha) and Dymivka bog (12 ha). The sensors in them are 6 simulated nodes and 1 real node.

| Node | Zone | Behaviour |
|---|---|---|
| Node 01 (`node-01`) | Paryshkiv bog | **The real ESP8266.** "No data" until it sends its first reading |
| Node 02, 04, 06 | Paryshkiv bog, Lukashi bog, Dymivka bog | normal readings |
| Node 03 | Paryshkiv bog | **smouldering scenario**, see below |
| Node 05 | Rudnytske bog | peat is drying: water level below the threshold ("Elevated attention") |
| Node 07 | Lukashi bog | stopped sending 25 min ago ("No data from device") |

**Smouldering scenario (Node 03)** starts when the backend starts and repeats every 8 minutes:

1. 0–1 min: no signs;
2. 1–3 min: the water level falls below the dryness threshold → *Elevated attention*;
3. 3–7 min: air temperature rises, humidity drops, and from minute 4 a VIIRS hotspot appears ~600 m away → *Possible peat burning (needs checking)*;
4. 7–8 min: back to normal.

Restart it right before a pitch so the timing is predictable:

```bash
curl -X POST http://localhost:8000/api/v1/demo/restart
```

**Suggested 3-minute pitch flow:** open the map (zones, statuses) → click *Paryshkiv bog* → *Details* on Node 03 → charts show the water level dropping → wait for the zone to turn *Possible peat burning* and show the hotspot × on the map → *Alerts* page → plug in the real node and show *Paryshkiv bog* receiving live readings.

## Fire risk from satellites (Copernicus)

Each zone gets a fire risk from three satellite signs:

| Sign | Satellite | Fires when |
|---|---|---|
| Dry peat | Sentinel-2 moisture index NDMI (Statistical API: the latest acquisition day with ≥ 25 % cloud-free pixels; the dashboard shows its date) | NDMI < 0.10 |
| Dry peat (radar) | Sentinel-1 VV backscatter, sees through clouds | mean below −14 dB over the last 45 days |
| Smoke gas | Sentinel-5P carbon monoxide, average of all passes | the last week is ≥ 20 % above the 30 days before |
| Smoke gas (methane) | Sentinel-5P methane, average of all passes | the last 45 days are ≥ 1 % above the 45 days before (methane passes are rare; often "too few measurements") |
| Night heat | Sentinel-3 SLSTR, night passes | the zone is ≥ 2.5 °C warmer than the area around it |
| Dry weather | ERA5 rain (Copernicus Climate Change Service, via Open-Meteo, no key) | less than 20 mm in the 30 days up to the latest day available (ERA5 is about 5 days behind) |

- **High fire risk** (suspect): dry peat (NDMI or radar) together with smoke gas (CO or methane) or night heat, or smoke gas together with night heat.
- **Elevated fire risk** (watch): any one sign, including dry weather.
- **Low fire risk** (ok): no sign.

A zone's status on the map is the worse of its satellite risk and its ground sensors (see the rules below), so a sensor can raise the alarm between satellite passes.

Where the numbers come from:

1. **Live.** Copernicus credentials are set. The backend analyses all zones in the background at start and then every 6 hours (`SATELLITE_REFRESH_S`). It saves the result to `backend/satellite_report.json`, which git ignores.
2. **Saved.** No credentials, but `backend/satellite_report.json` exists from an earlier run.
3. **Example.** Neither. Made-up values are used, and the dashboard says "Demo mode" at the top.

To use real data:

1. Create an OAuth client in the Copernicus Data Space dashboard (Sentinel Hub, *User settings → OAuth clients*).
2. Put it in `backend/.env`, which git ignores. **Never put it in the code or in a commit.**

   ```
   CDSE_CLIENT_ID=sh-...
   CDSE_CLIENT_SECRET=...
   ```

3. Restart the backend. The first analysis takes a few minutes; until then the saved or example values are shown. `python backend/satellite_peat_fire.py` runs the same analysis once in the terminal and prints each zone.

Endpoints: `GET /api/v1/satellite/peat-risk` returns every zone's risk. `POST /api/v1/satellite/analyze-polygon` analyses any polygon; it needs credentials and takes a minute or more.

### Latest images (STAC catalogue)

For every bog the backend asks the Copernicus Data Space STAC catalogue (no key) for the latest Sentinel-2, Sentinel-1, Sentinel-3 night (ascending) and Sentinel-5P images. The zone details show each one's date and cloud cover, and the date of the last clear Sentinel-2 image. The sensor page's "Technical details" show the age and cloud cover of the latest Sentinel-2 image.

### Where to add a ground sensor

`backend/advice.py` scores a 16 × 16 grid of Sentinel-2 NDMI pixels over each bog. The **peat mask** is the bog outline from OpenStreetMap: only pixels inside it count, and cloudy pixels are skipped. Each pixel's score is dryness (lower NDMI) × 0.6 plus distance from the nearest existing sensor × 0.4. The two best spots at least 150 m apart are shown as numbered circles on the map when the zone is open, with coordinates in the zone details. Without Copernicus access the dryness factor is marked `unavailable` and only distance is used.

### Rewetting

Each zone gets a rewetting priority from three signs that the peat is losing water: the lowest water level among its reporting sensors (below 35 %), dry peat from satellites (NDMI or radar), and dry weather (ERA5 rain below 20 mm in 30 days).

- **High**: the sensors show low water and at least one other sign agrees.
- **Medium**: any two signs, or low water alone.
- **Low**: otherwise.

High and medium say "Block or close drainage ditches to keep water in the peat." This is decision support with demo limits, not a hydrological model.

## Real satellite data (NASA FIRMS)

Without a key the demo uses template hotspots. With a key, satellite hotspots come from NASA FIRMS (VIIRS active fires) for the area around the zones.

1. Get a free MAP_KEY on the FIRMS website (the MAP_KEY section). Keep it private: do not commit it.
2. Start the backend with the key in the environment:

   ```bash
   FIRMS_MAP_KEY=your-key ./start.sh
   ```

What changes with a key:

- hotspots are the real VIIRS detections from the last 72 hours; the scenario's template hotspot for Node 03 is no longer added, so Node 03 reaches "watch" but not "suspect" unless real heat appears;
- results are cached for 15 minutes (`FIRMS_CACHE_S`); if FIRMS is unreachable, the last good data is kept and a warning is logged;
- a key that FIRMS rejects shows as "no hotspots", not as an error page.

Known limits:

- VIIRS sees surface heat only; smouldering underground fire is usually invisible, and clouds hide fire.
- "Last satellite pass" is still approximated from the VIIRS schedule (about 01:30 and 13:30 UTC), not measured.
- For the pitch, decide before the demo whether to use the key (real data, quiet satellite most of the time) or go without it (scenario always reaches "suspect").

## Assessment rules (demo thresholds, not calibrated)

A node's status comes from four signals on its latest reading:

| Signal | Fires when |
|---|---|
| `C_DRY` | water level < 35 % |
| `I_HEAT` | air temperature > 35 °C |
| `I_LOW_HUMIDITY` | air humidity < 30 % |
| `I_HOTSPOT` | a satellite hotspot within 1 km in the last 24 h |

- **offline**: no reading for 10 minutes;
- **suspect**: heat together with dryness or a hotspot, or a hotspot together with low water;
- **watch**: any other signal;
- **ok**: no signal.

A zone takes the most serious status among its reporting nodes; it is "no data" only when none of them report. Alerts are the periods in the last 24 h when a node was *watch* or *suspect*.

Thresholds live at the top of `backend/demo.py`. Air temperature is measured above the ground, not in the peat; a satellite that sees nothing does not prove there is no fire.

## API

Base: `/api/v1`. No authentication.

| Method | Path | |
|---|---|---|
| GET | `/assessments/geojson` | nodes with status + satellite hotspots (GeoJSON) |
| GET | `/zones` | zones with status, area, nodes (GeoJSON polygons) |
| GET | `/devices` | node list |
| GET | `/devices/{id}/assessment` | status, reasons, signals |
| GET | `/devices/{id}/latest` | latest reading |
| GET | `/devices/{id}/readings?from=&to=&limit=360` | history, thinned to `limit` points |
| GET | `/devices/{id}/satellite` | hotspots within 5 km, coverage |
| GET | `/alerts?state=all\|open` | alerts |
| POST | `/readings` | **a node sends a reading** (see below) |
| POST | `/demo/restart` | restart the Node 03 scenario |

Data lives in memory: restarting the backend clears the real node's readings. Simulated readings are computed from the time of day, so history is always there.

Reading sent by a node:

```json
{"device_id": "node-01", "name": "Node 01", "air_temp_c": 22.8, "air_humidity_pct": 51,
 "water_raw": 420, "water_level_pct": 58.8, "lat": 50.389, "lon": 31.295, "gps_fix": true}
```

All fields except `device_id` are optional. Without `water_level_pct`, the backend computes it from `water_raw`. A new `device_id` is registered automatically. To test without hardware:

```bash
curl -X POST http://localhost:8000/api/v1/readings -H 'Content-Type: application/json' \
  -d '{"device_id":"node-01","air_temp_c":22.8,"air_humidity_pct":51,"water_raw":420}'
```

By default the real node stays at its demo position in *Paryshkiv bog* even when it has a GPS fix (its coordinates are still shown on its page). Start the backend with `USE_GPS_POSITION=1` to place it at its GPS position instead.

## Hardware

| Part | Notes |
|---|---|
| Wemos D1 mini (ESP8266) | powered over USB (power bank in the field) |
| DHT11 | air temperature and humidity; a 3-pin module has the pull-up resistor built in |
| GPS NEO-6M module (e.g. GY-NEO6MV2) | 9600 baud; first fix outdoors takes 1–5 min |
| HW-038 water level sensor | analog; put the probe strip in a perforated tube in the peat |

![Wiring](docs/wiring.svg)

| Module pin | Wemos D1 mini pin |
|---|---|
| DHT11 VCC | 3V3 |
| DHT11 DATA | D2 (GPIO4) |
| DHT11 GND | G |
| GPS VCC | 5V |
| GPS TX | D7 (GPIO13), the ESP receives here |
| GPS RX | D6 (GPIO12): the firmware sends the EGNOS and Galileo settings here |
| GPS GND | G |
| HW-038 + | D1 (GPIO5): the firmware powers the sensor only while measuring, so it corrodes much slower |
| HW-038 S | A0 |
| HW-038 − | G |

- **D3, D4, D8** are not used because they decide how the ESP8266 boots.
- **A0** on the D1 mini accepts 0–3.2 V, which is why the HW-038 runs from 3.3 V (D1) rather than 5 V.

## Firmware (PlatformIO)

```
firmware/
  platformio.ini            board d1_mini, libraries (installed automatically)
  src/main.cpp              the firmware
  include/config.example.h  settings template
  include/config.h          your settings (create it; git-ignored)
```

1. Install VS Code and the **PlatformIO IDE** extension.
2. *PlatformIO → Open Project* → select the `firmware` folder (the one with `platformio.ini`).
3. Copy `include/config.example.h` to `include/config.h`. Fill in the Wi-Fi name and password, and set `SERVER_HOST` to the laptop's IP (`./start.sh` prints it). The laptop and the node must be on the same Wi-Fi.
4. Connect the D1 mini over USB and click **Upload** (→ in the bottom bar), then **Monitor** (plug icon), which runs at 115200 baud.
5. Every 30 s the monitor prints the readings and the server's answer; the blue LED blinks after each reading is accepted.

From a terminal: `pio run -t upload` and `pio device monitor` inside `firmware/`.

**HW-038 calibration:** the monitor prints `water raw=`. Note the value with the probe dry and fully in water, and put both into `WATER_RAW_DRY` / `WATER_RAW_WET` in `include/config.h`.

## Data sources and limitations

- **GNSS on the node:** at start-up the firmware asks the receiver (UBX protocol) to use EGNOS corrections and Galileo, and reports whether each setting was accepted, along with the NMEA fix quality (2 = corrected by EGNOS) and the number of Galileo satellites in view. The NEO-6M accepts EGNOS but is GPS-only, so it rejects Galileo. A NEO-M8N or newer on the same pins supports Galileo with no code change. The GPS RX → D6 wire is needed to send these settings. Neither has been tested on hardware yet.
- Weather: Copernicus ERA5 (rain) and ERA5-Land (top-soil moisture, air temperature), requested from Open-Meteo with `models=era5` and `models=era5_land`. Open-Meteo is free for non-commercial use.

- Zone fire risk comes from Copernicus Sentinel-1, -2, -3 and -5P (Copernicus Data Space Ecosystem) when credentials are set, and from example values without them.
- Satellite hotspots come from NASA FIRMS (VIIRS active fires) when `FIRMS_MAP_KEY` is set, and from template data without it.
- The European EFFIS system (Copernicus/JRC) uses the same NASA detections and filters out agricultural fires. This demo does not use the EFFIS API: its access needs a separate request, and its terms are not clear.
- Maps and bog outlines: © OpenStreetMap contributors (ODbL).
- Satellite heat (Sentinel-3, about 1 km pixels) and carbon monoxide (Sentinel-5P, about 5.5 × 3.5 km pixels) are coarser than the smaller bogs. For those bogs they describe the surrounding area. The moisture index (Sentinel-2, 20 m) does resolve each bog.
- In late autumn and winter dead vegetation keeps the moisture index low, so "dry peat" fires in all zones. The 0.10 limit is meant for the growing season.
- Thresholds are uncalibrated demo values; statuses are indications of risk, not confirmation of fire.
