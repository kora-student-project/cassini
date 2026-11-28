// BETA stub: the backend does not provide zones yet. Until GET /api/v1/zones exists, the UI draws
// placeholder zones so the layout can be reviewed. Remove this file once the endpoint ships.
//
// The area around the devices is split into a grid of up to 4 rectangles. A zone takes the
// highest-priority status of the devices inside it (each device status still comes from the API);
// a zone without devices is "empty".
import type { DeviceProps, Feature, Status, ZoneCollection, ZoneFeature } from './api';
import { STATUS_ORDER } from './components/StatusMarker';

const LETTERS = 'ABCD';

function areaHa(minLon: number, minLat: number, maxLon: number, maxLat: number): number {
  const midLat = ((minLat + maxLat) / 2) * (Math.PI / 180);
  const w = (maxLon - minLon) * 111_320 * Math.cos(midLat);
  const h = (maxLat - minLat) * 110_574;
  return Math.round((w * h) / 10_000);
}

export function previewZones(devices: Feature<DeviceProps>[]): ZoneCollection {
  const pts = devices.filter((d) => d.geometry).map((d) => ({ p: d.properties, lon: d.geometry!.coordinates[0], lat: d.geometry!.coordinates[1] }));
  if (pts.length === 0) return { type: 'FeatureCollection', features: [] };

  const lons = pts.map((d) => d.lon);
  const lats = pts.map((d) => d.lat);
  const padLon = Math.max((Math.max(...lons) - Math.min(...lons)) * 0.2, 0.01);
  const padLat = Math.max((Math.max(...lats) - Math.min(...lats)) * 0.2, 0.01);
  const x0 = Math.min(...lons) - padLon;
  const x1 = Math.max(...lons) + padLon;
  const y0 = Math.min(...lats) - padLat;
  const y1 = Math.max(...lats) + padLat;
  const cols = pts.length > 1 ? 2 : 1;
  const rows = pts.length > 2 ? 2 : 1;
  const cw = (x1 - x0) / cols;
  const ch = (y1 - y0) / rows;
  // A small gap between neighbouring zones so each reads as its own area.
  const gx = cw * 0.03;
  const gy = ch * 0.03;

  const features: ZoneFeature[] = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const minLon = x0 + c * cw + gx;
      const maxLon = x0 + (c + 1) * cw - gx;
      const maxLat = y1 - r * ch - gy;
      const minLat = y1 - (r + 1) * ch + gy;
      const inside = pts.filter(
        (d) => d.lon >= x0 + c * cw && d.lon < x0 + (c + 1) * cw + 1e-9 && d.lat <= y1 - r * ch && d.lat > y1 - (r + 1) * ch - 1e-9,
      );
      const worst = inside.map((d) => d.p.status).sort((a, b) => STATUS_ORDER[a] - STATUS_ORDER[b])[0] as Status | undefined;
      const letter = LETTERS[r * cols + c];
      features.push({
        type: 'Feature',
        geometry: {
          type: 'Polygon',
          coordinates: [
            [
              [minLon, minLat],
              [maxLon, minLat],
              [maxLon, maxLat],
              [minLon, maxLat],
              [minLon, minLat],
            ],
          ],
        },
        properties: {
          zone_id: `preview-${letter}`,
          name: `Zone ${letter}`,
          status: worst ?? 'empty',
          confidence: null,
          reasons: inside.flatMap((d) => (d.p.reasons ?? []).map((reason) => `${d.p.name || d.p.device_id}: ${reason}`)),
          area_ha: areaHa(minLon, minLat, maxLon, maxLat),
          device_ids: inside.map((d) => d.p.device_id),
          assessed_at: null,
        },
      });
    }
  }
  return { type: 'FeatureCollection', features };
}
