import { useState } from 'react';
import { api, HttpError, signalList, type Assessment, type Latest, type Reading, type Satellite, type Signal } from '../api';
import { usePoll } from '../usePoll';
import { formatAge, formatNum, formatTime, joinLimitations, secondsSince } from '../format';
import { Fetched } from './Fetched';
import { LineChart } from './LineChart';
import { StatusTag } from './StatusMarker';
import { useT } from '../i18n';
import { CopyButton } from './CopyButton';

const sig = (a: Assessment | null, id: string): Signal | undefined => signalList(a?.signals).find((s) => s.id === id);
const limit = (s: Signal | undefined) => (typeof s?.threshold === 'number' ? s.threshold : null);
const coords = (l: Latest | null) => (l?.lat == null || l.lon == null ? null : `${l.lat.toFixed(5)}, ${l.lon.toFixed(5)}`);

/** Who it is, what state it is in, what that means, and what to do. */
function Header({ a, latest, zoneName }: { a: Assessment; latest: Latest | null; zoneName: string | null }) {
  const t = useT();
  const name = a.name || a.device_id || '';
  const at = coords(latest);
  const todo = a.status === 'ok' ? null : t.zones.todo[a.status]?.(name, at ?? '—');
  return (
    <>
      <p className="crumbs small">
        <a href="#/">{t.device.back}</a>
      </p>
      <div className="title-row">
        <h1 className="xlarge">{name}</h1>
        <span className="small">{[zoneName, (a.is_simulated ?? latest?.is_simulated) && t.device.simulatedTag].filter(Boolean).join(', ')}</span>
      </div>
      <p className="status-big">
        <StatusTag status={a.status} />
      </p>
      {a.reasons && a.reasons.length > 0 && <p className="lead">{a.reasons.join(' ')}</p>}
      {todo && (
        <div className="todo">
          <div>
            <p className="label">{t.zones.whatToDo}</p>
            <p className="strong">{todo}</p>
          </div>
          {at && a.status === 'suspect' && <CopyButton text={at} />}
        </div>
      )}
    </>
  );
}

/** Readings with what they mean against the demo limits. */
function Now({ a, l }: { a: Assessment | null; l: Latest }) {
  const t = useT();
  const d = t.device;
  const dry = sig(a, 'C_DRY'), heat = sig(a, 'I_HEAT'), hum = sig(a, 'I_LOW_HUMIDITY');
  const lim = (s: Signal | undefined) => formatNum(limit(s), 0);
  const online = (l.age_seconds ?? Infinity) <= 600;
  const tiles: [string, string, string | null][] = [
    [d.water, `${formatNum(l.water_level_pct, 0)} %`, dry ? d.verdict.water(!!dry.fired, lim(dry)) : null],
    [d.airTemp, `${formatNum(l.air_temp_c)} °C`, heat ? d.verdict.temp(!!heat.fired, lim(heat)) : null],
    [d.airHumidity, `${formatNum(l.air_humidity_pct, 0)} %`, hum ? d.verdict.humidity(!!hum.fired, lim(hum)) : null],
    [d.lastMessage, formatAge(l.age_seconds), online ? d.online : d.offline],
  ];
  return (
    <>
      <div className="tiles">
        {tiles.map(([label, value, verdict]) => (
          <div className="tile" key={label}>
            <p className="small">{label}</p>
            <p className="tile-value num">{value}</p>
            {verdict && <p className="strong">{verdict}</p>}
          </div>
        ))}
      </div>
    </>
  );
}

function Charts({ readings, a }: { readings: Reading[]; a: Assessment | null }) {
  const t = useT();
  const d = t.device;
  const series = (k: 'air_temp_c' | 'air_humidity_pct' | 'water_level_pct') =>
    readings
      .map((r) => ({ t: Date.parse(r.received_at), v: r[k] }))
      .filter((p): p is { t: number; v: number } => !Number.isNaN(p.t) && typeof p.v === 'number')
      .sort((x, y) => x.t - y.t);
  const water = limit(sig(a, 'C_DRY')), heat = limit(sig(a, 'I_HEAT')), hum = limit(sig(a, 'I_LOW_HUMIDITY'));
  return (
    <>
      <LineChart caption={d.water} unit="%" points={series('water_level_pct')} threshold={water} thresholdNote={water == null ? undefined : d.line.water(formatNum(water, 0))} />
      <LineChart caption={d.airTemp} unit="°C" points={series('air_temp_c')} threshold={heat} thresholdNote={heat == null ? undefined : d.line.temp(formatNum(heat, 0))} />
      <LineChart caption={d.airHumidity} unit="%" points={series('air_humidity_pct')} threshold={hum} thresholdNote={hum == null ? undefined : d.line.humidity(formatNum(hum, 0))} />
    </>
  );
}

function Space({ s }: { s: Satellite }) {
  const t = useT();
  const near = (s.hotspots ?? [])[0];
  const cop = s.copernicus;
  return (
    <>
      {s.stale_cache && <p className="strong">{t.device.cached}</p>}
      <p className="lead">
        {near
          ? t.device.hotspot(formatNum(near.distance_m, 0), formatAge(secondsSince(near.acquired_at) ?? (near.age_hours ?? NaN) * 3600), near.source || 'A satellite')
          : t.device.noHotspot}
      </p>
      {cop && (
        <div className="copernicus-box" style={{ marginTop: '1rem', padding: '1rem', background: 'rgba(0,0,0,0.03)', borderRadius: '6px', border: '1px solid rgba(0,0,0,0.1)' }}>
          <h3 className="medium" style={{ margin: '0 0 0.5rem 0' }}>{t.device.copernicusTitle}</h3>
          <p className="small" style={{ margin: '0 0 0.5rem 0' }}><strong>{t.device.source}:</strong> {cop.data_source}</p>
          <ul style={{ margin: '0.5rem 0', paddingLeft: '1.2rem' }}>
            <li>
              <strong>{t.device.copernicusMoisture}:</strong>{' '}
              {cop.satellite_metrics?.moisture?.mean_ndmi != null ? `NDMI = ${cop.satellite_metrics.moisture.mean_ndmi.toFixed(3)} (threshold < 0.10)` : 'No cloud-free scene'}
              {cop.satellite_metrics?.moisture?.mean_vv_db != null ? ` | Radar VV = ${cop.satellite_metrics.moisture.mean_vv_db.toFixed(1)} dB` : ''}
            </li>
            <li>
              <strong>{t.device.copernicusGas}:</strong>{' '}
              {cop.satellite_metrics?.gas?.co_anomaly_pct != null ? `${cop.satellite_metrics.gas.co_anomaly_pct > 0 ? '+' : ''}${cop.satellite_metrics.gas.co_anomaly_pct.toFixed(1)} %` : 'Baseline stable'}
            </li>
            <li>
              <strong>{t.device.copernicusThermal}:</strong>{' '}
              {cop.satellite_metrics?.thermal?.delta_temp_k != null ? `${cop.satellite_metrics.thermal.delta_temp_k > 0 ? '+' : ''}${cop.satellite_metrics.thermal.delta_temp_k.toFixed(1)} K` : 'Baseline stable'}
            </li>
          </ul>
          {cop.action_required && (
            <p className="strong" style={{ marginTop: '0.5rem' }}>
              {t.device.copernicusAction}: {cop.action_required}
            </p>
          )}
        </div>
      )}
      <p className="small" style={{ marginTop: '0.5rem' }}>{t.device.spaceCaveat}</p>
    </>
  );
}

/** Codes, thresholds and raw values, folded away for engineers. */
function Technical({ a, l, s }: { a: Assessment | null; l: Latest | null; s: Satellite | null }) {
  const t = useT();
  const d = t.device;
  const rows: [string, string][] = [];
  if (l) {
    rows.push([d.adc, formatNum(l.water_raw, 0)]);
    if (l.battery_v != null) rows.push([d.battery, formatNum(l.battery_v, 2)]);
    rows.push([d.position, l.lat == null || l.lon == null ? '—' : `${l.lat.toFixed(5)}, ${l.lon.toFixed(5)} (${l.gps_fix ? d.gps : d.configured})`]);
    rows.push([d.received, formatTime(l.received_at)]);
  }
  if (s?.coverage) {
    const c = s.coverage;
    rows.push([d.lastPass, formatAge(c.last_hotspot_pass_age_h == null ? null : c.last_hotspot_pass_age_h * 3600)]);
    rows.push([d.cloud, c.cloud_cover_pct == null ? '—' : `${formatNum(c.cloud_cover_pct, 0)} %`]);
    if (c.source) rows.push([d.source, c.source]);
  }
  const limitations = joinLimitations(s?.hotspots?.[0]?.limitations);
  if (limitations) rows.push([d.limitations, limitations]);
  const signals = signalList(a?.signals);
  return (
    <details className="technical">
      <summary>{d.technical}</summary>
      <p className="small">{d.technicalHint}</p>
      {signals.length > 0 && (
        <div className="table-wrap">
          <table className="stack">
            <thead>
              <tr>
                <th>{d.signal}</th>
                <th>{d.description}</th>
                <th>{d.fired}</th>
                <th>{d.value}</th>
                <th>{d.threshold}</th>
              </tr>
            </thead>
            <tbody>
              {signals.map((x) => (
                <tr key={x.id}>
                  <td className="mono" data-label={d.signal}>
                    {x.id}
                  </td>
                  <td data-label={d.description}>{d.signals[x.id] ?? '—'}</td>
                  <td data-label={d.fired}>{x.fired == null ? '—' : x.fired ? d.yes : d.no}</td>
                  <td className="num" data-label={d.value}>
                    {formatNum(x.value, 2)}
                  </td>
                  <td className="num" data-label={d.threshold}>
                    {formatNum(x.threshold, 2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <tbody>
              {rows.map(([k, v]) => (
                <tr key={k}>
                  <th>{k}</th>
                  <td className="num">{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}

export function DevicePage({ id }: { id: string }) {
  const t = useT();
  const [hours, setHours] = useState(1);
  const assessment = usePoll(() => api.assessment(id), 10_000, `a:${id}`);
  const latest = usePoll(() => api.latest(id), 10_000, `l:${id}`);
  const readings = usePoll(() => api.readings(id, new Date(Date.now() - hours * 3_600_000)), 10_000, `r:${id}:${hours}`);
  const satellite = usePoll(() => api.satellite(id), 10_000, `s:${id}`);
  const zones = usePoll(api.zones, 30_000, 'zones');

  if (assessment.error instanceof HttpError && assessment.error.status === 404) {
    return (
      <div className="device">
        <p className="crumbs small">
          <a href="#/">{t.nav.map}</a>
        </p>
        <h1 className="large">{t.device.notFound}</h1>
        <p className="small">{t.device.notFoundText(id)}</p>
      </div>
    );
  }

  const zoneName = zones.data?.features.find((z) => z.properties.device_ids?.includes(id))?.properties.name ?? null;
  // A sensor that never sent anything answers 404 on /latest: say so in words.
  const noMessages = latest.error instanceof HttpError && latest.error.status === 404;

  return (
    <div className="device">
      <section className="device-head">
        <Fetched q={assessment}>{(a) => <Header a={a} latest={latest.data} zoneName={zoneName} />}</Fetched>
      </section>
      <section>
        <h2 className="section-head large">{t.device.now}</h2>
        {noMessages ? <p>{t.device.noMessages}</p> : <Fetched q={latest}>{(l) => <Now a={assessment.data} l={l} />}</Fetched>}
      </section>
      <section>
        <div className="section-head">
          <h2 className="large">{t.device.history}</h2>
          <div className="periods" role="group" aria-label={t.device.history}>
            {t.device.periods.map(([h, label]) => (
              <button key={h} className={h === hours ? 'is-current' : undefined} aria-pressed={h === hours} onClick={() => setHours(h)}>
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="charts">
          <Fetched q={readings}>{(r) => <Charts readings={r} a={assessment.data} />}</Fetched>
        </div>
      </section>
      <section>
        <h2 className="section-head large">{t.device.space}</h2>
        <Fetched q={satellite}>{(s) => <Space s={s} />}</Fetched>
      </section>
      <section>
        <Technical a={assessment.data} l={latest.data} s={satellite.data} />
        <p className="small disclaimer">{t.device.footnote}</p>
      </section>
    </div>
  );
}
