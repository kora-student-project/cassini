import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import L from 'leaflet';
import {
  apiOrigin,
  api,
  isDevice,
  type DeviceProps,
  type Feature,
  type FeatureCollection,
  type HotspotProps,
  type Rewetting,
  type Status,
  type ZoneFeature,
  type ZoneProps,
} from '../api';
import { usePoll } from '../usePoll';
import { useT, type Strings } from '../i18n';
import { Fetched } from './Fetched';
import { SatelliteRisk } from './SatelliteRisk';
import { LayerKey, LayerSwitcher, peatOverlay, tileLayer, type BaseLayer } from './MapLayers';
import { RED, STATUS_ORDER, StatusTag, YELLOW, markerSize, markerSvg, statusLabel } from './StatusMarker';

type ZoneStatus = ZoneProps['status'];
const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] };
const ZONE_ORDER: ZoneStatus[] = ['suspect', 'watch', 'offline', 'ok', 'empty'];
const zoneRank = (s: ZoneStatus) => ZONE_ORDER.indexOf(s);

export const deviceName = (t: Strings, p: { device_id?: string; name?: string; is_simulated?: boolean }) =>
  `${p.name || p.device_id || '—'}${p.is_simulated ? ` (${t.simulated})` : ''}`;

const escapeHtml = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);

/** Zone colours: red = fire risk is critical, act now; yellow = less critical, watch closely. */
function zoneStyle(status: ZoneStatus, selected: boolean): L.PathOptions {
  const base: Record<ZoneStatus, L.PathOptions> = {
    suspect: { color: RED, fillColor: RED, weight: 3, fillOpacity: 0.45 },
    watch: { color: '#b88a00', fillColor: YELLOW, weight: 2.5, fillOpacity: 0.45 },
    ok: { color: '#000', fillColor: '#000', weight: 1.5, fillOpacity: 0.05 },
    offline: { color: '#000', fillColor: '#000', weight: 1.5, fillOpacity: 0.05, dashArray: '6 6' },
    empty: { color: '#000', weight: 2, fillOpacity: 0, dashArray: '4 4' },
  };
  const s = base[status];
  return { ...s, weight: (s.weight ?? 1.5) + (selected ? 2 : 0) };
}

/** Numbered circle for a suggested sensor spot. */
const suggestSvg = (n: number) =>
  `<svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8.5" fill="#fff" stroke="#000" stroke-width="2" stroke-dasharray="3 2"/><text x="10" y="14" text-anchor="middle" font-size="11" font-weight="bold" font-family="system-ui, sans-serif">${n}</text></svg>`;

const zoneMarker = (s: ZoneStatus): Status => (s === 'empty' ? 'offline' : s);

const ringLatLngs = (z: ZoneFeature) => z.geometry.coordinates[0].map(([lon, lat]) => [lat, lon] as L.LatLngTuple);

interface MapProps {
  devices: Feature<DeviceProps>[];
  hotspots: Feature<HotspotProps>[];
  zones: ZoneFeature[];
  selectedId: string | null;
  /** Bumped on each list click so the map moves to that zone, even if it is already selected. */
  focus: { id: string; n: number } | null;
  onSelect: (zoneId: string) => void;
  /** Satellite layer under the zones, and whether the peatland map is shown. */
  base: BaseLayer;
  peat: boolean;
  onZoom: (zoom: number) => void;
}

const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function LeafletMap({ devices, hotspots, zones, selectedId, focus, onSelect, base, peat, onZoom }: MapProps) {
  const t = useT();
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const fitted = useRef(false);
  const bounds = useRef<L.LatLngBounds | null>(null);
  const userMoved = useRef(false);
  const drawn = useRef('');
  const satLayer = useRef<L.TileLayer | null>(null);
  const peatLayer = useRef<L.ImageOverlay | null>(null);

  useEffect(() => {
    const still = reducedMotion();
    const m = L.map(el.current!, {
      zoomControl: false,
      // Animated zoom and fading tiles, unless the user asked the system for less motion.
      zoomAnimation: !still,
      fadeAnimation: !still,
      markerZoomAnimation: !still,
      // Fast zoom: a full level per +/- key or wheel notch, trackpads need little scrolling.
      zoomSnap: 0.5,
      zoomDelta: 1,
      wheelPxPerZoomLevel: 30,
      wheelDebounceTime: 10,
      inertiaDeceleration: 3400,
      boxZoom: false,
      // Draw zones one full screen beyond each edge (Leaflet's default is 10 %), so they are
      // not cut off while the map is dragged or zoomed before it redraws at the end of the move.
      renderer: L.svg({ padding: 1 }),
    });
    m.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      // Keep more tiles around, so panning back and zooming show the map at once instead of blank squares.
      keepBuffer: 4,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(m);
    m.setView([49, 31.5], 6);
    // Peatland map: above the street and satellite tiles, below the zones; it never takes clicks.
    const pane = m.createPane('peat');
    pane.style.zIndex = '350';
    pane.style.pointerEvents = 'none';
    m.on('zoomend', () => onZoom(m.getZoom()));
    map.current = m;
    layer.current = L.layerGroup().addTo(m);
    // Keep the map sized to its container; re-fit to the content until the user pans or zooms.
    const touched = () => (userMoved.current = true);
    for (const ev of ['wheel', 'mousedown', 'touchstart', 'keydown']) el.current!.addEventListener(ev, touched, { passive: true });
    const ro = new ResizeObserver(() => {
      m.invalidateSize();
      if (!userMoved.current && bounds.current) m.fitBounds(bounds.current, { padding: [32, 32], maxZoom: 14, animate: false });
    });
    ro.observe(el.current!);
    return () => {
      ro.disconnect();
      // Leaflet finishes wheel zooms and zoom animations on timers it does not cancel on remove():
      // drop the pending wheel zoom and end a running animation now, so no timer touches a removed map.
      const lm = m as unknown as { scrollWheelZoom: { _timer?: number }; _animatingZoom?: boolean; _onZoomTransitionEnd: () => void };
      clearTimeout(lm.scrollWheelZoom._timer);
      if (lm._animatingZoom) lm._onZoomTransitionEnd();
      m.stop();
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    const g = layer.current;
    if (!m || !g) return;
    // Redraw only when something on the map changed: a rebuild every poll drops keyboard focus.
    const sig = JSON.stringify([
      selectedId,
      devices.map((f) => [f.properties.device_id, f.properties.status, f.properties.name, f.properties.is_simulated, f.geometry?.coordinates]),
      hotspots.map((f) => f.geometry?.coordinates),
      zones.map((z) => [z.properties.zone_id, z.properties.status, z.properties.name, z.geometry.coordinates]),
      zones.find((z) => z.properties.zone_id === selectedId)?.properties.satellite?.placement?.suggestions.map((p) => [p.lat, p.lon]),
    ]);
    if (sig === drawn.current) return;
    drawn.current = sig;
    g.clearLayers();
    const all: L.LatLngTuple[] = [];

    // Zones first, so device markers sit on top of them.
    const zoneOfDevice = new Map<string, string>();
    for (const z of [...zones].sort((a, b) => zoneRank(b.properties.status) - zoneRank(a.properties.status))) {
      const p = z.properties;
      const selected = p.zone_id === selectedId;
      const latlngs = ringLatLngs(z);
      // Open on the zones that have ground sensors; zones in other countries are one click away.
      if ((p.device_ids ?? []).length > 0) all.push(...latlngs);
      (p.device_ids ?? []).forEach((id) => zoneOfDevice.set(id, p.zone_id));
      const poly = L.polygon(latlngs, zoneStyle(p.status, selected)).on('click', () => onSelect(p.zone_id)).addTo(g);
      L.marker(poly.getBounds().getCenter(), {
        icon: L.divIcon({ className: '', html: `<span class="zone-label${selected ? ' is-selected' : ''}">${escapeHtml(p.name)}</span>`, iconSize: [0, 0] }),
        interactive: false,
        keyboard: false,
      }).addTo(g);
    }

    for (const f of devices) {
      if (!f.geometry) continue;
      const [lon, lat] = f.geometry.coordinates;
      all.push([lat, lon]);
      const p = f.properties;
      const s = markerSize(p.status);
      const zoneId = zoneOfDevice.get(p.device_id);
      L.marker([lat, lon], {
        icon: L.divIcon({ className: 'mk', html: markerSvg(p.status), iconSize: [s, s], iconAnchor: [s / 2, s / 2] }),
        title: `${deviceName(t, p)}: ${statusLabel(t, p.status)}`,
        keyboard: !!zoneId,
        interactive: !!zoneId,
        zIndexOffset: 100 * (3 - STATUS_ORDER[p.status]),
      })
        .on('click', () => zoneId && onSelect(zoneId))
        .addTo(g);
    }

    // Suggested spots for a new sensor in the selected zone: a "+" in a circle.
    const picked = zones.find((z) => z.properties.zone_id === selectedId)?.properties.satellite?.placement?.suggestions ?? [];
    picked.forEach((p, i) => {
      L.marker([p.lat, p.lon], {
        icon: L.divIcon({ className: 'mk', html: suggestSvg(i + 1), iconSize: [20, 20], iconAnchor: [10, 10] }),
        title: t.risk.placementSpot(i + 1, `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`, p.ndmi),
        interactive: false,
        keyboard: false,
      }).addTo(g);
    });

    for (const f of hotspots) {
      if (!f.geometry) continue;
      const [lon, lat] = f.geometry.coordinates;
      L.marker([lat, lon], { icon: L.divIcon({ className: 'mk', html: markerSvg('hotspot'), iconSize: [12, 12], iconAnchor: [6, 6] }), interactive: false, keyboard: false }).addTo(g);
    }

    if (!fitted.current && all.length > 0) {
      fitted.current = true;
      bounds.current = L.latLngBounds(all);
      m.fitBounds(bounds.current, { padding: [32, 32], maxZoom: 14, animate: false });
      onZoom(m.getZoom());
    }
  }, [devices, hotspots, zones, selectedId, onSelect, t]);

  // Satellite layer: swap the tile layer when the choice changes.
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    satLayer.current?.remove();
    satLayer.current = base === 'map' ? null : tileLayer(base).addTo(m);
  }, [base]);

  // Peatland map on or off (loaded once, on first use).
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    let cancelled = false;
    if (peat) {
      if (peatLayer.current) peatLayer.current.addTo(m);
      else
        peatOverlay()
          .then((o) => {
            peatLayer.current = o;
            if (!cancelled && map.current) o.addTo(map.current);
          })
          .catch(() => undefined);
    } else peatLayer.current?.remove();
    return () => {
      cancelled = true;
    };
  }, [peat]);

  // Fit the map to the zone picked in the list.
  useEffect(() => {
    const m = map.current;
    const z = focus && zones.find((x) => x.properties.zone_id === focus.id);
    if (!m || !z) return;
    userMoved.current = true;
    const target = L.latLngBounds(ringLatLngs(z));
    const opts = { padding: [24, 24] as L.PointTuple, maxZoom: 15 };
    if (reducedMotion()) m.fitBounds(target, { ...opts, animate: false });
    else m.fitBounds(target, { ...opts, animate: true, duration: 0.3 });
    // Only a new click should move the map, not a data refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus]);

  return <div ref={el} className="map" role="region" aria-label={t.map.label} />;
}

/** Map key. Open on wide screens; a one-line toggle on phones, where the map is small. */
function Legend({ children }: { children?: ReactNode }) {
  const t = useT();
  const [open] = useState(() => window.matchMedia('(min-width: 801px)').matches);
  const items: [Status | 'hotspot', string][] = [
    ['suspect', t.status.suspect],
    ['watch', t.status.watch],
    ['ok', t.status.ok],
    ['offline', t.status.offline],
    ['hotspot', t.map.legendHotspot],
  ];
  return (
    <details className="legend" open={open}>
      <summary>{t.map.legendToggle}</summary>
      <ul>
        {items.map(([k, label]) => (
          <li key={k}>
            <span className="status-marker" dangerouslySetInnerHTML={{ __html: markerSvg(k) }} />
            {label}
          </li>
        ))}
      </ul>
      {children}
    </details>
  );
}

interface ZoneItemProps {
  z: ZoneProps;
  /** The zone outline as [lon, lat] points. */
  ring: [number, number][];
  devices: Feature<DeviceProps>[];
  selected: boolean;
  onSelect: () => void;
  onClose: () => void;
  rowRef: (el: HTMLButtonElement | null) => void;
}

/** One zone: marker, name and status on a row; what to do and its sensors open under it. */
function ZoneItem({ z, ring, devices, selected, onSelect, onClose, rowRef }: ZoneItemProps) {
  const t = useT();
  const inZone = devices
    .filter((f) => (z.device_ids ?? []).includes(f.properties.device_id))
    .sort((a, b) => STATUS_ORDER[a.properties.status] - STATUS_ORDER[b.properties.status]);
  const [reason] = z.status === 'ok' ? [] : z.reasons ?? [];
  const worst = inZone[0];
  // Send the crew to the sensor that raised the alarm, otherwise to the middle of the zone.
  const center = ring.length ? [ring.reduce((s, p) => s + p[1], 0) / ring.length, ring.reduce((s, p) => s + p[0], 0) / ring.length] : null;
  const bySensor = worst?.geometry && worst.properties.status === z.status;
  const at = bySensor ? `${worst.geometry!.coordinates[1].toFixed(5)}, ${worst.geometry!.coordinates[0].toFixed(5)}` : center ? `${center[0].toFixed(5)}, ${center[1].toFixed(5)}` : '—';
  const todo = t.zones.todo[z.status]?.(bySensor ? worst.properties.name || worst.properties.device_id : '', at);
  return (
    <li className={`zone zone-${z.status}${selected ? ' is-selected' : ''}`}>
      <button ref={rowRef} className="zone-row" aria-expanded={selected} title={t.zones.showOnMap} onClick={onSelect}>
        <span className="status-marker" dangerouslySetInnerHTML={{ __html: markerSvg(zoneMarker(z.status)) }} />
        <span className="zone-main">
          <span className="zone-name">
            {z.name}
            {z.country && <span className="zone-country">{z.country}</span>}
          </span>
          <span className="zone-status">{t.zones.status[z.status]}</span>
          {reason && <span className="zone-reason">{reason}</span>}
        </span>
      </button>
      {selected && (
        <div className="zone-details">
          {z.satellite && <SatelliteRisk s={z.satellite} />}
          {z.rewetting && <RewettingBlock r={z.rewetting} />}
          {z.satellite?.placement && <PlacementBlock p={z.satellite.placement} />}
          {todo && (
            <>
              <p className="label">{t.zones.whatToDo}</p>
              <p className="strong">{todo}</p>
            </>
          )}
          <p className="label">{t.zones.sensors}</p>
          {inZone.length === 0 ? (
            <p className="small">{t.zones.noSensorsIn}</p>
          ) : (
            <ul className="zone-devices">
              {inZone.map(({ properties: d }) => (
                <li key={d.device_id}>
                  <StatusTag status={d.status} label={deviceName(t, d)} />
                  <a className="btn" href={`#/device/${encodeURIComponent(d.device_id)}`} aria-label={t.zones.detailsFor(deviceName(t, d))}>
                    {t.zones.details}
                  </a>
                </li>
              ))}
            </ul>
          )}
          <button onClick={onClose}>{t.map.close}</button>
        </div>
      )}
    </li>
  );
}

function RewettingBlock({ r }: { r: Rewetting }) {
  const t = useT();
  const water = r.water_level_pct == null ? t.risk.noData : r.signs.sensor_water_low ? t.risk.lowWater(r.water_level_pct) : t.risk.okWater(r.water_level_pct);
  const sat = r.signs.satellite_dry == null ? t.risk.noData : r.signs.satellite_dry ? t.risk.dry : t.risk.notDry;
  const rain = r.rain_30d_mm == null ? t.risk.noData : t.risk.rain(r.rain_30d_mm, !!r.signs.dry_weather);
  return (
    <div className={`rewetting rewetting-${r.priority}`}>
      <p className="label">{t.risk.rewetting}</p>
      <p className="strong">{t.risk.rewettingPriority[r.priority]}</p>
      {r.priority !== 'low' && <p>{t.risk.rewettingAction}</p>}
      <p className="small">{t.risk.rewettingSigns(water, sat, rain)}</p>
    </div>
  );
}

function PlacementBlock({ p }: { p: NonNullable<NonNullable<ZoneProps['satellite']>['placement']> }) {
  const t = useT();
  if (p.suggestions.length === 0) return null;
  return (
    <div className="placement">
      <p className="label">{t.risk.placement}</p>
      <ol className="small">
        {p.suggestions.map((s, i) => (
          <li key={i}>{t.risk.placementSpot(i + 1, `${s.lat.toFixed(5)}, ${s.lon.toFixed(5)}`, s.ndmi)}</li>
        ))}
      </ol>
      <p className="small">{t.risk.placementHint(p.factors.dryness === 'used')}</p>
    </div>
  );
}

export function MapPage() {
  const t = useT();
  const q = usePoll(api.geojson, 15_000, 'geojson');
  const zq = usePoll(api.zones, 30_000, 'zones');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [focus, setFocus] = useState<MapProps['focus']>(null);
  const [base, setBase] = useState<BaseLayer>('map');
  const [peat, setPeat] = useState(false);
  const [zoom, setZoom] = useState(10);
  const [copernicus, setCopernicus] = useState<boolean | undefined>(undefined);
  useEffect(() => {
    api.health().then((h) => setCopernicus(h.copernicus !== false)).catch(() => undefined);
  }, []);
  const rows = useRef(new Map<string, HTMLButtonElement>());

  // Derived only when new data arrives, so the map is not redrawn on unrelated re-renders.
  const { deviceFeatures, hotspots } = useMemo(() => {
    const fc = q.data ?? EMPTY;
    return {
      deviceFeatures: fc.features.filter((f): f is Feature<DeviceProps> => isDevice(f.properties)),
      hotspots: fc.features.filter((f): f is Feature<HotspotProps> => !isDevice(f.properties)),
    };
  }, [q.data]);
  const zones = useMemo(
    () =>
      (zq.data?.features ?? [])
        .slice()
        .sort((a, b) => zoneRank(a.properties.status) - zoneRank(b.properties.status) || a.properties.name.localeCompare(b.properties.name)),
    [zq.data],
  );

  // Map click on a zone or one of its devices: open the zone in the list and bring its row into view.
  const fromMap = useCallback((id: string) => {
    setSelectedId(id);
    requestAnimationFrame(() => rows.current.get(id)?.scrollIntoView({ block: 'nearest' }));
  }, []);
  // List click: open the details in place and fit the map to the zone.
  const fromList = (id: string) => {
    setSelectedId(id);
    setFocus((f) => ({ id, n: (f?.n ?? 0) + 1 }));
  };

  const counts = Object.fromEntries(ZONE_ORDER.map((s) => [s, zones.filter((z) => z.properties.status === s).length])) as Record<ZoneStatus, number>;

  return (
    <div className="map-layout">
      <div className="map-wrap">
        <LeafletMap
          devices={deviceFeatures}
          hotspots={hotspots}
          zones={zones}
          selectedId={selectedId}
          focus={focus}
          onSelect={fromMap}
          base={base}
          peat={peat}
          onZoom={setZoom}
        />
        <LayerSwitcher base={base} peat={peat} zoom={zoom} copernicus={copernicus} onBase={setBase} onPeat={setPeat} />
        <Legend>
          <LayerKey base={base} peat={peat} />
        </Legend>
      </div>
      <div className="side">
        <Fetched q={zq} hint={t.checkServer(apiOrigin())}>
          {() =>
            zones.length === 0 ? (
              <p>{t.zones.none}</p>
            ) : (
              <>
                <h1 className="xlarge headline">{t.zones.headline(counts)}</h1>
                {zones.some((z) => z.properties.satellite?.source === 'example') && <p className="strong">{t.risk.exampleNote}</p>}
                <ul className="zones">
                  {zones.map(({ properties: z, geometry }) => (
                    <ZoneItem
                      key={z.zone_id}
                      z={z}
                      ring={geometry.coordinates[0]}
                      devices={deviceFeatures}
                      selected={z.zone_id === selectedId}
                      onSelect={() => fromList(z.zone_id)}
                      onClose={() => setSelectedId(null)}
                      rowRef={(el) => {
                        if (el) rows.current.set(z.zone_id, el);
                        else rows.current.delete(z.zone_id);
                      }}
                    />
                  ))}
                </ul>
              </>
            )
          }
        </Fetched>
        <p className="small disclaimer">{t.map.disclaimer}</p>
      </div>
    </div>
  );
}
