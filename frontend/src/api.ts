// All backend access lives here, so an auth header can be added in one place later.

// Empty = same origin: the backend serves this UI, and in development Vite forwards /api to it.
export const API_BASE_URL: string = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '';
/** Where the API lives, for display. */
export const apiOrigin = (): string => API_BASE_URL || window.location.origin;

export type Status = 'ok' | 'watch' | 'suspect' | 'offline';

export interface DeviceProps {
  device_id: string;
  name?: string;
  status: Status;
  confidence?: number | string | null;
  reasons?: string[];
  age_seconds?: number | null;
  is_simulated?: boolean;
}

export interface HotspotProps {
  kind: 'satellite_hotspot';
  acquired_at?: string | null;
  age_hours?: number | null;
  source?: string | null;
}

export interface Feature<P> {
  type: 'Feature';
  geometry: { type: 'Point'; coordinates: [number, number] } | null;
  properties: P;
}

export interface FeatureCollection {
  type: 'FeatureCollection';
  features: Feature<DeviceProps | HotspotProps>[];
}

/**
 * GET /api/v1/zones:
 * a FeatureCollection of Polygon features, one per monitored peatland zone.
 */
export interface ZoneProps {
  zone_id: string;
  name: string;
  /** Country of the peatland, e.g. Ukraine or Poland. */
  country?: string | null;
  status: Status | 'empty';
  confidence?: number | string | null;
  reasons?: string[];
  area_ha?: number | null;
  device_ids?: string[];
  assessed_at?: string | null;
  /** Fire risk from satellites, and what the zone's ground sensors say; status is the worse of the two. */
  satellite_status?: Status | null;
  sensor_status?: Status | 'empty' | null;
  satellite?: ZoneSatellite | null;
  rewetting?: Rewetting | null;
}

export interface ZoneFeature {
  type: 'Feature';
  geometry: { type: 'Polygon'; coordinates: [number, number][][] };
  properties: ZoneProps;
}

export interface ZoneCollection {
  type: 'FeatureCollection';
  features: ZoneFeature[];
}

export interface Signal {
  id: string;
  fired: boolean | null;
  value: number | string | null;
  threshold: number | string | null;
}

export interface Assessment {
  device_id?: string;
  name?: string;
  is_simulated?: boolean;
  status: Status;
  confidence?: number | string | null;
  reasons?: string[];
  signals?: Record<string, Omit<Signal, 'id'>> | Signal[];
  disclaimer?: string | null;
  assessed_at?: string | null;
}

export interface Latest {
  received_at?: string | null;
  age_seconds?: number | null;
  air_temp_c?: number | null;
  air_humidity_pct?: number | null;
  water_raw?: number | null;
  water_level_pct?: number | null;
  lat?: number | null;
  lon?: number | null;
  gps_fix?: boolean | null;
  battery_v?: number | null;
  is_simulated?: boolean;
  /** NMEA GGA fix quality: 1 = GNSS, 2 = differential (SBAS, i.e. EGNOS). */
  gnss_fix_quality?: number | null;
  egnos?: boolean | null;
  satellites_used?: number | null;
  galileo_in_view?: number | null;
  galileo_enabled?: boolean | null;
  sbas_enabled?: boolean | null;
}

export interface Reading {
  received_at: string;
  air_temp_c?: number | null;
  air_humidity_pct?: number | null;
  water_level_pct?: number | null;
}

export interface Hotspot {
  lat?: number;
  lon?: number;
  acquired_at?: string | null;
  age_hours?: number | null;
  distance_m?: number | null;
  source?: string | null;
  limitations?: string | string[] | null;
}

/** One satellite indicator of a zone's peat fire risk, already worded for people. */
export type IndicatorKey = 'moisture' | 'radar' | 'gas' | 'methane' | 'heat' | 'weather';

export interface SatelliteIndicator {
  key: IndicatorKey;
  fired: boolean;
  value: number | null;
  threshold: number;
  unit: string;
  text: string;
}

/** Peat fire risk of a zone from Copernicus satellites (Sentinel-1, -2, -3, -5P). */
export interface ZoneSatellite {
  status: Status;
  assessed_at?: string | null;
  /** live: analysed now; saved: an earlier analysis; example: made-up values (no credentials). */
  source: 'live' | 'saved' | 'example';
  source_text: string;
  indicators: SatelliteIndicator[];
  /** Copernicus ERA5-Land reanalysis for the zone (via Open-Meteo). */
  weather?: { rain_30d_mm?: number | null; max_air_temp_c?: number | null; soil_moisture_m3m3?: number | null; period_from?: string; period_to?: string; source?: string } | null;
  /** Latest images over the zone from the Copernicus STAC catalogue. */
  images?: { satellite: string; latest?: string | null; latest_clear?: string | null; cloud_cover_pct?: number | null; count?: number }[];
  /** Where to add a ground sensor inside the bog (peat mask = zone outline). */
  placement?: {
    suggestions: { lat: number; lon: number; ndmi: number | null; distance_m: number; score: number }[];
    factors: Record<string, 'used' | 'unavailable'>;
    weights: Record<string, number>;
  } | null;
}

/** How urgent it is to raise the water table in a zone. */
export interface Rewetting {
  priority: 'high' | 'medium' | 'low';
  signs: { sensor_water_low: boolean | null; satellite_dry: boolean | null; dry_weather: boolean | null };
  water_level_pct?: number | null;
  rain_30d_mm?: number | null;
  known_signs: number;
}

export interface Satellite {
  hotspots?: Hotspot[];
  coverage?: {
    last_hotspot_pass_age_h?: number | null;
    last_scene_age_h?: number | null;
    cloud_cover_pct?: number | null;
    source?: string | null;
    limitations?: string | string[] | null;
  } | null;
  freshness?: string | null;
  firms_enabled?: boolean;
  stale_cache?: boolean;
  zone_risk?: ZoneSatellite | null;
}

export interface Alert {
  id?: number | string;
  device_id?: string;
  device_name?: string;
  level?: string;
  opened_at?: string | null;
  closed_at?: string | null;
  acknowledged?: boolean | null;
  acknowledged_at?: string | null;
  description?: string | null;
  message?: string | null;
}

/** The request never reached the server (offline, DNS, CORS, server down). */
export class NetworkError extends Error {}

export class HttpError extends Error {
  constructor(public status: number) {
    super(`HTTP ${status}`);
  }
}

async function get<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL.replace(/\/$/, '')}/api/v1${path}`, { headers: { Accept: 'application/json' } });
  } catch {
    throw new NetworkError('network error');
  }
  if (!res.ok) throw new HttpError(res.status);
  const data = (await res.json()) as T;
  window.dispatchEvent(new Event('api-ok'));
  return data;
}

const id = encodeURIComponent;

export const api = {
  geojson: () => get<FeatureCollection>('/assessments/geojson'),
  assessment: (d: string) => get<Assessment>(`/devices/${id(d)}/assessment`),
  latest: (d: string) => get<Latest>(`/devices/${id(d)}/latest`),
  readings: (d: string, from: Date) =>
    get<Reading[] | { readings: Reading[] }>(`/devices/${id(d)}/readings?limit=360&from=${id(from.toISOString())}`).then((r) =>
      Array.isArray(r) ? r : r.readings ?? [],
    ),
  satellite: (d: string) => get<Satellite>(`/devices/${id(d)}/satellite`),
  zones: () => get<ZoneCollection>('/zones'),
  health: () => get<{ ok: boolean; copernicus?: boolean; firms?: boolean }>('/health'),
  alerts: () => get<Alert[] | { alerts: Alert[] }>('/alerts?state=all').then((r) => (Array.isArray(r) ? r : r.alerts ?? [])),
};

/** Signals may come as an object keyed by id or as an array; normalise to an array. */
export function signalList(s: Assessment['signals']): Signal[] {
  if (!s) return [];
  if (Array.isArray(s)) return s;
  return Object.entries(s).map(([k, v]) => ({ id: k, ...v }));
}

export const isDevice = (p: DeviceProps | HotspotProps): p is DeviceProps => (p as HotspotProps).kind !== 'satellite_hotspot';
