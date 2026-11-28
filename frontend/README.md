# Frontend

React + TypeScript + Vite web UI. Leaflet map, inline SVG charts, plain `fetch` polling, hash routing. No UI kit, no router or state library. English only; all interface text is in `src/i18n.ts`.

It only displays what the backend returns; it never computes a status itself.

## Run

Usually you don't run it on its own: `../start.sh` builds it and the backend serves it on http://localhost:8000.

For UI development with hot reload (the backend must be running on :8000):

```bash
npm install
npm run dev      # http://localhost:5173, /api is forwarded to http://localhost:8000
npm run build    # type-check + production build into dist/ (served by the backend)
```

`VITE_API_BASE_URL` (see `.env.example`) is optional: leave it empty to call the API on the same address as the UI. Set it only when the UI and the API run on different hosts.

## Pages

| Hash | Content | Data (`/api/v1/…`) | Poll |
|---|---|---|---|
| `#/` | Map with zones and devices; side panel with zones per status and the zone list. Clicking a zone fits the map to it and lists its devices with a Details button | `assessments/geojson`, `zones` | 15 s / 30 s |
| `#/device/<id>` | Status, reasons and signals, latest reading, charts (1/6/24 h), satellite data | `devices/<id>/assessment`, `latest`, `readings`, `satellite` | 10 s |
| `#/alerts` | Alerts, open first | `alerts?state=all` | 30 s |

A failed request shows "Could not load data: …" under the last good data; polling continues. Data is cached per request for the session, so switching pages never blanks the map.

## Design rules

Monochrome UI: only `#000`, `#fff`, `#666` in CSS; no shadows, gradients, rounded corners or CSS animations. Status is shown by marker shape plus text, never by colour (suspect: framed square, watch: filled circle, ok: hollow circle, offline: dashed circle, satellite hotspot: ×). Zones are shaded darker the more serious their status. `leaflet/dist/leaflet.css` is not imported; the few Leaflet layout rules are in `src/styles.css`. Map tiles are standard OpenStreetMap in colour.

Check the CSS rules after a build:

```bash
grep -oE "gradient|box-shadow|border-radius:[^;}]*|transition|animation" dist/assets/*.css   # only border-radius:0
grep -oiE "#[0-9a-f]{3,8}\b|rgba?\(" dist/assets/*.css | sort -u                              # only #000 #fff #666
```

## Code layout

- `src/api.ts` — every backend call and the response types.
- `src/usePoll.ts` — interval polling that keeps the last good result.
- `src/format.ts` — local time, ages ("12 s ago"), numbers.
- `src/i18n.ts` — all interface text.
- `src/components/` — `MapPage` (map, zones, list), `DevicePage`, `AlertsPage`, `LineChart`, `StatusMarker`, `Fetched`.
