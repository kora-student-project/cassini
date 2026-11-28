import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import {
  apiOrigin,
  api,
  isDevice,
  type DeviceProps,
  type Feature,
  type FeatureCollection,
  type HotspotProps,
  type Status,
  type ZoneFeature,
  type ZoneProps,
} from '../api';
import { usePoll } from '../usePoll';
import { formatAge, formatConfidence } from '../format';
import { useT, type Strings } from '../i18n';
import { Fetched } from './Fetched';
import { STATUS_ORDER, StatusTag, markerSize, markerSvg, statusLabel } from './StatusMarker';

type ZoneStatus = ZoneProps['status'];
const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] };
const ZONE_ORDER: ZoneStatus[] = ['suspect', 'watch', 'offline', 'ok', 'empty'];
const zoneRank = (s: ZoneStatus) => ZONE_ORDER.indexOf(s);

export const deviceName = (t: Strings, p: { device_id?: string; name?: string; is_simulated?: boolean }) =>
  `${p.name || p.device_id || '—'}${p.is_simulated ? ` (${t.simulated})` : ''}`;

const escapeHtml = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);

/** Zones are shaded black: the more serious the status, the darker the fill and heavier the outline. */
function zoneStyle(status: ZoneStatus, selected: boolean): L.PathOptions {
  const base: Record<ZoneStatus, L.PathOptions> = {
    suspect: { weight: 3, fillOpacity: 0.32 },
    watch: { weight: 2, fillOpacity: 0.16 },
    ok: { weight: 1.5, fillOpacity: 0.04 },
    offline: { weight: 1.5, fillOpacity: 0.04, dashArray: '6 6' },
    empty: { weight: 1.5, fillOpacity: 0, dashArray: '2 6', color: '#666' },
  };
  const s = base[status];
  return { color: '#000', fillColor: '#000', ...s, weight: (s.weight ?? 1.5) + (selected ? 2 : 0) };
}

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
}

const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function LeafletMap({ devices, hotspots, zones, selectedId, focus, onSelect }: MapProps) {
  const t = useT();
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const fitted = useRef(false);
  const bounds = useRef<L.LatLngBounds | null>(null);
  const userMoved = useRef(false);
  const drawn = useRef('');

  useEffect(() => {
    const m = L.map(el.current!, {
      zoomControl: false,
      zoomAnimation: false,
      fadeAnimation: false,
      markerZoomAnimation: false,
      boxZoom: false,
      // Draw zones one full screen beyond each edge (Leaflet's default is 10 %), so they are
      // not cut off while the map is dragged or zoomed before it redraws at the end of the move.
      renderer: L.svg({ padding: 1 }),
    });
    m.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(m);
    m.setView([49, 31.5], 6);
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
      all.push(...latlngs);
      (p.device_ids ?? []).forEach((id) => zoneOfDevice.set(id, p.zone_id));
      const poly = L.polygon(latlngs, zoneStyle(p.status, selected)).on('click', () => onSelect(p.zone_id)).addTo(g);
      L.marker(poly.getBounds().getCenter(), {
        icon: L.divIcon({ className: '', html: `<span class="zone-name${selected ? ' is-selected' : ''}">${escapeHtml(p.name)}</span>`, iconSize: [0, 0] }),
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

    for (const f of hotspots) {
      if (!f.geometry) continue;
      const [lon, lat] = f.geometry.coordinates;
      L.marker([lat, lon], { icon: L.divIcon({ className: 'mk', html: markerSvg('hotspot'), iconSize: [12, 12], iconAnchor: [6, 6] }), interactive: false, keyboard: false }).addTo(g);
    }

    if (!fitted.current && all.length > 0) {
      fitted.current = true;
      bounds.current = L.latLngBounds(all);
      m.fitBounds(bounds.current, { padding: [32, 32], maxZoom: 14, animate: false });
    }
  }, [devices, hotspots, zones, selectedId, onSelect, t]);

  // Fit the map to the zone picked in the list.
  useEffect(() => {
    const m = map.current;
    const z = focus && zones.find((x) => x.properties.zone_id === focus.id);
    if (!m || !z) return;
    userMoved.current = true;
    const target = L.latLngBounds(ringLatLngs(z));
    const opts = { padding: [24, 24] as L.PointTuple, maxZoom: 15 };
    if (reducedMotion()) m.fitBounds(target, { ...opts, animate: false });
    else m.flyToBounds(target, { ...opts, duration: 0.6 });
    // Only a new click should move the map, not a data refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus]);

  return <div ref={el} className="map" role="region" aria-label={t.zones.mapLabel} />;
}

/** How many zones are in each status: the first thing a dispatcher reads. */
function Summary({ zones }: { zones: ZoneFeature[] }) {
  const t = useT();
  return (
    <section className="summary" aria-labelledby="summary-title">
      <h1 id="summary-title" className="large">
        {t.zones.summary}
      </h1>
      <ul>
        {ZONE_ORDER.map((s) => {
          const n = zones.filter((z) => z.properties.status === s).length;
          if (s === 'empty' && n === 0) return null;
          return (
            <li key={s} className={`status-${zoneMarker(s)}${n === 0 ? ' zero' : ''}`}>
              <span className="status-marker" dangerouslySetInnerHTML={{ __html: markerSvg(zoneMarker(s)) }} />
              <span className="count">{n}</span>
              <span className="status-label">{t.zones.status[s]}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Zone details opened in place, directly under the clicked zone, so the list never jumps. */
function Details({ z, devices }: { z: ZoneProps; devices: DeviceProps[] }) {
  const t = useT();
  const inZone = devices
    .filter((d) => (z.device_ids ?? []).includes(d.device_id))
    .sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status]);
  return (
    <>
      {z.reasons && z.reasons.length > 0 && (
        <ul>
          {z.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      )}
      <h3>{t.zones.devicesIn}</h3>
      {inZone.length === 0 ? (
        <p className="small">{t.zones.noDevicesIn}</p>
      ) : (
        <ul className="zone-devices">
          {inZone.map((d) => (
            <li key={d.device_id}>
              <span className="zd-name">{deviceName(t, d)}</span>
              <span className="small zd-age">{formatAge(d.age_seconds)}</span>
              <StatusTag status={d.status} />
              <a className="btn" href={`#/device/${encodeURIComponent(d.device_id)}`} aria-label={t.zones.detailsFor(deviceName(t, d))}>
                {t.zones.details}
              </a>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function MapPage() {
  const t = useT();
  const q = usePoll(api.geojson, 15_000, 'geojson');
  const zq = usePoll(api.zones, 30_000, 'zones');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [focus, setFocus] = useState<MapProps['focus']>(null);
  const rows = useRef(new Map<string, HTMLTableRowElement>());

  // Derived only when new data arrives, so the map is not redrawn on unrelated re-renders.
  const { deviceFeatures, hotspots, devices } = useMemo(() => {
    const fc = q.data ?? EMPTY;
    const deviceFeatures = fc.features.filter((f): f is Feature<DeviceProps> => isDevice(f.properties));
    return {
      deviceFeatures,
      hotspots: fc.features.filter((f): f is Feature<HotspotProps> => !isDevice(f.properties)),
      devices: deviceFeatures.map((f) => f.properties),
    };
  }, [q.data]);
  const zones = useMemo(
    () =>
      (zq.data?.features ?? [])
        .slice()
        .sort((a, b) => zoneRank(a.properties.status) - zoneRank(b.properties.status) || a.properties.name.localeCompare(b.properties.name)),
    [zq.data],
  );

  // Placeholder zones carry no confidence; hide the column instead of repeating "—".
  const hasConfidence = zones.some((z) => z.properties.confidence != null);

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

  return (
    <div className="map-layout">
      <div className="map-wrap">
        <LeafletMap devices={deviceFeatures} hotspots={hotspots} zones={zones} selectedId={selectedId} focus={focus} onSelect={fromMap} />
      </div>
      <div className="side">
        {q.data && <Summary zones={zones} />}
        <Fetched q={q} hint={t.checkServer(apiOrigin())}>
          {() =>
            zones.length === 0 ? (
              <p>{t.zones.none}</p>
            ) : (
              <div className="table-wrap">
                <table className="stack rows">
                  <thead>
                    <tr>
                      <th>{t.zones.zone}</th>
                      <th>{t.zones.statusCol}</th>
                      <th>{t.zones.devices}</th>
                      <th>{t.zones.area}</th>
                      {hasConfidence && <th>{t.zones.confidence}</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {zones.map(({ properties: z }) => {
                      const selected = z.zone_id === selectedId;
                      return (
                        <Fragment key={z.zone_id}>
                          <tr
                            ref={(el) => {
                              if (el) rows.current.set(z.zone_id, el);
                              else rows.current.delete(z.zone_id);
                            }}
                            className={`clickable${selected ? ' is-selected' : ''}`}
                            tabIndex={0}
                            aria-expanded={selected}
                            title={t.zones.showOnMap}
                            onClick={() => fromList(z.zone_id)}
                            onKeyDown={(e) => e.key === 'Enter' && fromList(z.zone_id)}
                          >
                            <td className="c-title" data-label={t.zones.zone}>
                              {z.name}
                            </td>
                            <td className="c-status" data-label={t.zones.statusCol}>
                              <StatusTag status={zoneMarker(z.status)} label={t.zones.status[z.status]} />
                            </td>
                            <td className="c-aside num" data-label={t.zones.devices}>
                              {t.zones.count(z.device_ids?.length ?? 0)}
                            </td>
                            <td className="num" data-label={t.zones.area}>
                              {z.area_ha == null ? '—' : t.zones.ha(z.area_ha)}
                            </td>
                            {hasConfidence && (
                              <td className="num" data-label={t.zones.confidence}>
                                {formatConfidence(z.confidence)}
                              </td>
                            )}
                          </tr>
                          {selected && (
                            <tr className="row-details">
                              <td colSpan={hasConfidence ? 5 : 4}>
                                <Details z={z} devices={devices} />
                                <div className="row-actions">
                                  <button onClick={() => setSelectedId(null)}>{t.map.close}</button>
                                </div>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )
          }
        </Fetched>
        <p className="small disclaimer">{t.map.disclaimer}</p>
      </div>
    </div>
  );
}
