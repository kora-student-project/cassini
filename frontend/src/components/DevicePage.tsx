import { useState } from 'react';
import { api, HttpError, signalList, type Assessment, type Latest, type Reading, type Satellite } from '../api';
import { usePoll } from '../usePoll';
import { formatAge, formatConfidence, formatNum, formatTime, joinLimitations, secondsSince } from '../format';
import { Fetched } from './Fetched';
import { LineChart } from './LineChart';
import { StatusTag } from './StatusMarker';
import { useT, type Strings } from '../i18n';
import { deviceName } from './MapPage';

const PERIODS = [1, 6, 24];

const yesNo = (t: Strings, v: boolean | null | undefined) => (v == null ? '—' : v ? t.yes : t.no);

function Header({ a, latest }: { a: Assessment; latest: Latest | null }) {
  const t = useT();
  const name = deviceName(t, { ...a, is_simulated: a.is_simulated ?? latest?.is_simulated });
  return (
    <>
      <h1 className="large">{name}</h1>
      <StatusTag status={a.status} />
      <dl className="facts">
        <dt>{t.zones.confidence}</dt>
        <dd className="num">{formatConfidence(a.confidence)}</dd>
        <dt>{t.device.assessed}</dt>
        <dd className="num">
          {formatTime(a.assessed_at)}, {formatAge(secondsSince(a.assessed_at))}
        </dd>
      </dl>
    </>
  );
}

function Why({ a }: { a: Assessment }) {
  const t = useT();
  const signals = signalList(a.signals);
  return (
    <>
      {a.reasons && a.reasons.length > 0 ? (
        <ul>
          {a.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      ) : (
        <p>{t.device.noReasons}</p>
      )}
      {signals.length > 0 && (
        <div className="table-wrap">
          <table className="stack">
            <thead>
              <tr>
                <th>{t.device.signal}</th>
                <th>{t.device.description}</th>
                <th>{t.device.fired}</th>
                <th>{t.device.value}</th>
                <th>{t.device.threshold}</th>
              </tr>
            </thead>
            <tbody>
              {signals.map((s) => (
                <tr key={s.id}>
                  <td className="mono" data-label={t.device.signal}>
                    {s.id}
                  </td>
                  <td data-label={t.device.description}>{t.device.signals[s.id] ?? '—'}</td>
                  <td data-label={t.device.fired}>{yesNo(t, s.fired)}</td>
                  <td className="num" data-label={t.device.value}>
                    {formatNum(s.value, 2)}
                  </td>
                  <td className="num" data-label={t.device.threshold}>
                    {formatNum(s.threshold, 2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function LatestTable({ l }: { l: Latest }) {
  const t = useT();
  const d = t.device;
  const pos =
    l.lat == null || l.lon == null
      ? '—'
      : `${l.lat.toFixed(5)}, ${l.lon.toFixed(5)} (${l.gps_fix ? d.gps : d.configured})`;
  const rows: [string, string][] = [
    [`${d.airTemp}, °C`, formatNum(l.air_temp_c)],
    [`${d.airHumidity}, %`, formatNum(l.air_humidity_pct)],
    [`${d.waterLevel}, %`, formatNum(l.water_level_pct)],
    [d.adc, formatNum(l.water_raw, 0)],
    ...(l.battery_v != null ? ([[d.battery, formatNum(l.battery_v, 2)]] as [string, string][]) : []),
    [d.position, pos],
    [d.received, formatTime(l.received_at)],
    ['age_seconds', formatNum(l.age_seconds, 0)],
  ];
  return (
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
  );
}

function Charts({ readings, dryThreshold }: { readings: Reading[]; dryThreshold: number | null }) {
  const t = useT();
  const series = (k: 'air_temp_c' | 'air_humidity_pct' | 'water_level_pct') =>
    readings
      .map((r) => ({ t: Date.parse(r.received_at), v: r[k] }))
      .filter((p): p is { t: number; v: number } => !Number.isNaN(p.t) && typeof p.v === 'number')
      .sort((a, b) => a.t - b.t);
  return (
    <>
      <LineChart caption={t.device.airTemp} unit="°C" points={series('air_temp_c')} />
      <LineChart caption={t.device.airHumidity} unit="%" points={series('air_humidity_pct')} />
      <LineChart caption={t.device.waterLevel} unit="%" points={series('water_level_pct')} threshold={dryThreshold} />
    </>
  );
}

function SatelliteBlock({ s }: { s: Satellite }) {
  const t = useT();
  const d = t.device;
  const hotspots = s.hotspots ?? [];
  const c = s.coverage;
  return (
    <>
      {s.stale_cache && <p className="notice">{d.cached}</p>}
      {hotspots.length === 0 ? (
        <p>{d.noHotspots}</p>
      ) : (
        <div className="table-wrap">
          <table className="stack">
            <thead>
              <tr>
                <th>{d.distance}</th>
                <th>{d.acquired}</th>
                <th>{d.ageH}</th>
                <th>{d.source}</th>
                <th>{d.limitations}</th>
              </tr>
            </thead>
            <tbody>
              {hotspots.map((h, i) => (
                <tr key={i}>
                  <td className="num" data-label={d.distance}>
                    {formatNum(h.distance_m, 0)}
                  </td>
                  <td className="num" data-label={d.acquired}>
                    {formatTime(h.acquired_at)}
                  </td>
                  <td className="num" data-label={d.ageH}>
                    {formatNum(h.age_hours)}
                  </td>
                  <td data-label={d.source}>{h.source || '—'}</td>
                  <td className="small" data-label={d.limitations}>
                    {joinLimitations(h.limitations) || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>{d.coverage}</h2>
      {c ? (
        <>
          <p>
            {d.lastPass}: {formatAge(c.last_hotspot_pass_age_h == null ? null : c.last_hotspot_pass_age_h * 3600)}. {d.freshness}:{' '}
            {s.freshness ? d.freshnessLabels[s.freshness] ?? s.freshness : '—'}. {d.cloud}:{' '}
            {c.cloud_cover_pct == null ? '—' : `${formatNum(c.cloud_cover_pct, 0)} %`}.{c.source && ` ${d.source}: ${c.source}.`}
          </p>
          {c.limitations && <p className="small">{joinLimitations(c.limitations)}</p>}
        </>
      ) : (
        <p>{d.noCoverage}</p>
      )}
    </>
  );
}

export function DevicePage({ id }: { id: string }) {
  const t = useT();
  const [hours, setHours] = useState(1);
  const assessment = usePoll(() => api.assessment(id), 10_000, `a:${id}`);
  const latest = usePoll(() => api.latest(id), 10_000, `l:${id}`);
  const readings = usePoll(() => api.readings(id, new Date(Date.now() - hours * 3_600_000)), 10_000, `r:${id}:${hours}`);
  const satellite = usePoll(() => api.satellite(id), 10_000, `s:${id}`);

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

  const dry = signalList(assessment.data?.signals).find((s) => s.id === 'C_DRY')?.threshold;

  return (
    <div className="device">
      <section className="device-head">
        <p className="crumbs small">
          <a href="#/">{t.nav.map}</a> / {id}
        </p>
        <Fetched q={assessment}>{(a) => <Header a={a} latest={latest.data} />}</Fetched>
      </section>
      <section className="columns">
        <div>
          <h2 className="section-head">{t.device.why}</h2>
          <Fetched q={assessment}>{(a) => <Why a={a} />}</Fetched>
        </div>
        <div>
          <h2 className="section-head">{t.device.latest}</h2>
          <Fetched q={latest}>{(l) => <LatestTable l={l} />}</Fetched>
        </div>
      </section>
      <section>
        <div className="section-head">
          <h2>{t.device.charts}</h2>
          <label>
            {t.device.period}{' '}
            <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
              {PERIODS.map((h) => (
                <option key={h} value={h}>
                  {t.device.hours(h)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="charts">
          <Fetched q={readings}>{(r) => <Charts readings={r} dryThreshold={typeof dry === 'number' ? dry : null} />}</Fetched>
        </div>
      </section>
      <section>
        <h2 className="section-head">{t.device.satellite}</h2>
        <Fetched q={satellite}>{(s) => <SatelliteBlock s={s} />}</Fetched>
      </section>
      <section>
        <Fetched q={assessment}>{(a) => <p className="small">{a.disclaimer || '—'}</p>}</Fetched>
      </section>
    </div>
  );
}
