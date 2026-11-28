# Peat fire early-warning — minimal frontend

Monochrome display layer for the existing FastAPI backend. It only shows what the API returns: statuses, reasons, readings, satellite context and alerts. It never computes, upgrades or downgrades a status.

## Run

```bash
cp .env.example .env   # set VITE_API_BASE_URL if the backend is not on http://localhost:8000
npm install
npm run dev            # http://localhost:5173
npm run build          # type-check + production build into dist/
```

The only setting is `VITE_API_BASE_URL` (base URL without `/api/v1`). The app itself contains no mock or demo data; everything comes from the backend.

### Trying the UI without the real backend

```bash
npm run test-server    # dev/test-server.mjs: imitates the API on http://localhost:8000
```

A development-only stand-in (Node built-ins, not part of the app bundle). It serves four devices, one satellite hotspot and two alerts; `node-01` cycles `ok → watch → suspect` every 20 s, `node-03` returns HTTP 503 for satellite data. Stop it and the UI shows the network-error state while keeping the last data.

## Pages

| Hash | Content | Data | Poll |
|---|---|---|---|
| `#/` | Map with zones and device markers; side panel with a count of zones per status and the zone list. Clicking a zone fits the map to it and lists its devices, each linking to its device page | `GET /api/v1/assessments/geojson` | 15 s |
| `#/device/<id>` | Header, reasons + signals, latest reading, 3 SVG charts (1/6/24 h), satellite, disclaimer | `assessment`, `latest`, `readings?limit=360&from=…`, `satellite` | 10 s |
| `#/alerts` | Alerts table, open first | `GET /api/v1/alerts?state=all` | 30 s |

A failed request shows `Не вдалося отримати дані: <HTTP status | помилка мережі>` under the last good data, with `Останнє оновлення: <time>`; polling continues. The top bar shows `Оновлено: <time>` of the last successful request.

## Zones (beta)

The map page lists **zones** (monitored peatland areas) instead of individual devices. The backend does not provide zones yet. The UI already requests the planned endpoint and switches to it as soon as it exists:

`GET /api/v1/zones` → GeoJSON `FeatureCollection` of `Polygon` features, one per zone, with `properties`:

| field | type | meaning |
|---|---|---|
| `zone_id` | string | stable id |
| `name` | string | display name (English) |
| `status` | `ok` \| `watch` \| `suspect` \| `offline` \| `empty` | zone status computed by the backend; `empty` = no devices |
| `confidence` | number 0..1 or string, optional | shown as a column when any zone has it |
| `reasons` | string[] | why the zone has this status |
| `area_ha` | number, optional | area in hectares |
| `device_ids` | string[] | devices inside the zone (must match `device_id` in `/assessments/geojson`) |
| `assessed_at` | ISO time, optional | when the status was computed |

While that endpoint returns 404, `src/zonesPreview.ts` draws **placeholder zones** and the panel shows a "Beta: zone preview" notice. The placeholders split the area around the devices into up to four rectangles; each takes the highest-priority status of the devices inside it (device statuses still come from the API). Delete `src/zonesPreview.ts` and its import once the backend ships zones.

On the map, zones are shaded black by severity: `suspect` darkest with a 3px outline, `watch` lighter, `ok` almost clear, `offline` dashed, `empty` dashed grey. Device markers stay on the map without names; clicking one opens its zone.

## Code layout

- `src/api.ts` — every backend call (add an auth header here later) and response types.
- `src/usePoll.ts` — interval polling that keeps the last good result, cached per request for the session so switching pages never blanks the map or tables.
- `src/format.ts` — local time `YYYY-MM-DD HH:MM:SS`, ages `N с / хв / год тому`, numbers.
- `src/App.tsx` — top bar and hand-written hash routing.
- `src/components/` — `MapPage`, `DevicePage`, `AlertsPage`, `LineChart` (inline SVG), `StatusMarker`, `Fetched`.
- `src/styles.css` — the only stylesheet. Colours are limited to `#000`, `#fff`, `#666`. The interface is frameless: no boxes around the map, tables, charts or controls; only 1px dividers (a black line between the map and the device list, grey lines between table rows and page sections). The map has no zoom-button box (zoom with wheel, double-click, pinch or the +/− keys) and the attribution is plain text. The device details opened by a marker click appear at the top of the side panel instead of over the map. The OpenStreetMap tiles are shown in their original colours; markers have a white outline so they stay readable on them. `leaflet/dist/leaflet.css` is deliberately **not** imported; the few Leaflet layout rules needed are written in `styles.css` so no rounded corners, shadows, extra colours or transitions reach the build. Leaflet zoom/fade animations are disabled in the map options. Markers are inline-SVG div icons, so no image assets are used.

## Status markers (no colour)

| status | marker |
|---|---|
| `suspect` | solid black 16px square inside a 3px outer ring, bold label |
| `watch` | solid black 12px circle |
| `ok` | hollow 12px circle, 2px border |
| `offline` | hollow 12px circle, dashed border, grey label |
| satellite hotspot | black ×, 12px |

## Checking the style rules

```bash
npm run build
grep -oE "gradient|box-shadow|border-radius:[^;}]*|transition|animation" dist/assets/*.css   # only border-radius:0
grep -oiE "#[0-9a-f]{3,8}\b|rgba?\(" dist/assets/*.css | sort -u                              # only #000 #fff #666
```

## Assumptions

- **Device name:** GeoJSON device features may carry `name`; if absent, `device_id` is shown. Same for the assessment response on the node page.
- **Status label:** taken from `status_label_uk`; if missing, the fixed labels from the spec are used for the same status (never a different status).
- **Confidence:** numbers in `0..1` are shown as a percentage, anything else as returned.
- **Signals** may arrive either as an object keyed by id (`{"C_DRY": {fired, value, threshold}}`) or as an array of `{id, fired, value, threshold}`; both are supported. Descriptions for `C_DRY`, `C_DRYING`, `C_STALE`, `I_HEAT`, `I_HEAT_RISE`, `I_HUMIDITY_DROP`, `I_LOW_HUMIDITY`, `I_HOTSPOT`, `S_HOTSPOT` live in `SIGNAL_DESCRIPTIONS` (`DevicePage.tsx`); unknown ids show "—". Extend that map when the backend's signal list is final.
- **Assessment time** is read from `assessed_at`.
- **Readings:** requested with `limit=360&from=<now − period>`, no `order` parameter; points are sorted client-side. If the backend returns the oldest 360 rows first, a 24 h view may not reach "now" at high sampling rates.
- **Readings / alerts** responses may be a bare array or wrapped (`{readings: [...]}`, `{alerts: [...]}`).
- **Alerts fields:** `device_id`, `device_name`, `level_label_uk` (fallback `level`), `opened_at`, `closed_at`, `acknowledged` or `acknowledged_at`, `description` (fallback `message`). "Open" means `closed_at` is empty.
- **Satellite:** `limitations` may be a string or an array (joined with spaces). `coverage.source` / `coverage.limitations` are printed if present. `freshness` is shown as text: `fresh` → свіжі, `stale` → застарілі, `old` → дуже застарілі; other values as returned. Scenes are not listed (not in the page spec).
- **Hotspot markers** on the map are not clickable (no behaviour specified).
- **Gaps in charts:** a gap is any interval longer than 3× the median sampling interval of the shown series.
- **Unknown device:** a 404 from the assessment endpoint shows "Пристрій не знайдено" for the whole node page.
- **Size:** about 950 lines of TS/TSX plus a ~200-line stylesheet, a large part of which is the hand-written Leaflet layout CSS.
- **Deviations from front.md (on request):** the map tiles are in colour (no `grayscale` filter), and boxes/frames were removed in favour of dividers; buttons are underlined text instead of bordered boxes.
- **Design within the palette:** hierarchy comes from weight, the 18px size for page titles and status counts, and spacing on a 4px grid; tables use tabular numerals rather than monospace (monospace is kept only for signal IDs). Device names are drawn next to map markers with a white text stroke so they stay legible on the colour tiles.
- **Row click (deviation from front.md, on request):** a table row click selects the device and moves the map to it instead of opening the node page; the device name in the row is a link to the node page. The move is a 0.6 s Leaflet pan/zoom (JavaScript, not CSS), and is instant when the system asks for reduced motion.
- **Responsive tables:** tables with more than two columns switch to stacked rows (one block per row, "label: value" pairs) when their own container is narrower than 640px, using CSS container queries. The device list on the map page is always stacked in the side panel: name and age on the first line, status under it, then confidence. Column headers stay in the markup for screen readers.
- **Language (deviation from front.md, on request):** English only; there is no language switch for now. All interface strings live in `src/i18n.ts`, so another language can be added there later. Status labels are the English translation of the API's `status` code. Text that comes from the API (device names, `reasons`, alert descriptions, `disclaimer`, limitations) is shown as returned, so the backend must send it in English. Place names inside the OpenStreetMap tiles are drawn by OSM in the local language.
- **Zones in the list:** clicking a zone opens its reasons and devices directly under that row (the list does not jump) and fits the map to the zone; clicking a zone or one of its devices on the map opens the same details and scrolls the list to it. On phones the map stays pinned at the top (42% of the screen) while the list scrolls under it. Row hover inversion applies only to devices with a real pointer.
