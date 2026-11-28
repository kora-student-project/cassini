# Cassini — peat fire early warning

Low-cost ground nodes measure the water level in the peat and the air above it; satellite fire hotspots (VIIRS) add context. A dashboard shows, per peatland zone, whether there are signs that peat may be drying out or smouldering, and where a crew should check first.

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

Template data around a drained peatland near Baryshivka (Kyiv oblast): 4 zones, 6 simulated nodes and 1 real node.

| Node | Zone | Behaviour |
|---|---|---|
| Node 01 (`node-01`) | North bog | **The real ESP8266.** "No data" until it sends its first reading |
| Node 02, 04, 06 | North bog, Trubizh floodplain, Forest edge | normal readings |
| Node 03 | Trubizh floodplain | **smouldering scenario**, see below |
| Node 05 | Old peat quarry | peat is drying: water level below the threshold ("Elevated attention") |
| Node 07 | Forest edge | stopped sending 25 min ago ("No data from device") |

**Smouldering scenario (Node 03)** starts when the backend starts and repeats every 8 minutes:

1. 0–1 min: no signs;
2. 1–3 min: the water level falls below the dryness threshold → *Elevated attention*;
3. 3–7 min: air temperature rises, humidity drops, and from minute 4 a VIIRS hotspot appears ~600 m away → *Possible peat burning (needs checking)*;
4. 7–8 min: back to normal.

Restart it right before a pitch so the timing is predictable:

```bash
curl -X POST http://localhost:8000/api/v1/demo/restart
```

**Suggested 3-minute pitch flow:** open the map (zones, statuses) → click *Trubizh floodplain* → *Details* on Node 03 → charts show the water level dropping → wait for the zone to turn *Possible peat burning* and show the hotspot × on the map → *Alerts* page → plug in the real node and show *North bog* receiving live readings.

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

By default the real node stays at its demo position in *North bog* even when it has a GPS fix (its coordinates are still shown on its page). Start the backend with `USE_GPS_POSITION=1` to place it at its GPS position instead.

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
| GPS RX | D6 (GPIO12), optional: the firmware only reads from the GPS |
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

- Satellite hotspots come from NASA FIRMS (VIIRS active fires) when `FIRMS_MAP_KEY` is set, and from template data without it.
- The European EFFIS system (Copernicus/JRC) uses the same NASA detections and filters out agricultural fires. This demo does not use the EFFIS API: its access needs a separate request, and its terms are not clear.
- Maps: © OpenStreetMap contributors.
- Thresholds are uncalibrated demo values; statuses are indications of risk, not confirmation of fire.
