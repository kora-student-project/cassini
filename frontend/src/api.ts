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
  status: Status | 'empty';
  confidence?: number | string | null;
  reasons?: string[];
  area_ha?: number | null;
  device_ids?: string[];
  assessed_at?: string | null;
  copernicus?: CopernicusAssessment | null;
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

export interface CopernicusMetrics {
  moisture?: {
    mean_ndmi?: number | null;
    min_ndmi?: number | null;
    max_ndmi?: number | null;
    sample_count_s2?: number;
    mean_vv_db?: number | null;
    sample_count_s1?: number;
    deficit_score?: number | null;
    status?: string | null;
    is_dry_risk?: boolean;
  };
  gas?: {
    co_current_mol_m2?: number | null;
    co_baseline_30d_mol_m2?: number | null;
    co_anomaly_pct?: number | null;
    has_gas_anomaly?: boolean;
    anomaly_level?: string | null;
  };
  thermal?: {
    zone_brightness_temp_k?: number | null;
    background_brightness_temp_k?: number | null;
    delta_temp_k?: number | null;
    has_thermal_spike?: boolean;
    thermal_level?: string | null;
  };
}

export interface CopernicusAssessment {
  zone_id: string;
  name: string;
  status: Status;
  confidence?: number | null;
  action_required?: string | null;
  assessed_at?: string | null;
  reasons?: string[];
  signals?: Record<string, any>;
  satellite_metrics?: CopernicusMetrics;
  data_source?: string;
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
  stale_cache?: boolean;
  copernicus?: CopernicusAssessment | null;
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
  alerts: () => get<Alert[] | { alerts: Alert[] }>('/alerts?state=all').then((r) => (Array.isArray(r) ? r : r.alerts ?? [])),
};

/** Signals may come as an object keyed by id or as an array; normalise to an array. */
export function signalList(s: Assessment['signals']): Signal[] {
  if (!s) return [];
  if (Array.isArray(s)) return s;
  return Object.entries(s).map(([k, v]) => ({ id: k, ...v }));
}

export const isDevice = (p: DeviceProps | HotspotProps): p is DeviceProps => (p as HotspotProps).kind !== 'satellite_hotspot';
