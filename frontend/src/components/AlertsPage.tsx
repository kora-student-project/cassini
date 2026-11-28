import { api, type Alert, type Status } from '../api';
import { usePoll } from '../usePoll';
import { formatTime } from '../format';
import { useT } from '../i18n';
import { Fetched } from './Fetched';
import { StatusTag } from './StatusMarker';

const isOpen = (a: Alert) => !a.closed_at;

export function AlertsPage() {
  const t = useT();
  const s = t.alerts;
  const q = usePoll(api.alerts, 30_000, 'alerts');
  return (
    <div className="device">
      <h1 className="xlarge">{s.title}</h1>
      <p className="lead">{s.intro}</p>
      <Fetched q={q}>
        {(alerts) => {
          const rows = [...alerts].sort(
            (a, b) => Number(isOpen(b)) - Number(isOpen(a)) || Date.parse(b.opened_at ?? '') - Date.parse(a.opened_at ?? ''),
          );
          if (rows.length === 0) return <p>{s.none}</p>;
          return (
            <>
              <p className="strong">{s.open(rows.filter(isOpen).length, rows.length)}</p>
              <div className="table-wrap">
                <table className="stack">
                  <thead>
                    <tr>
                      <th>{s.sensor}</th>
                      <th>{s.status}</th>
                      <th>{s.opened}</th>
                      <th>{s.closed}</th>
                      <th>{s.description}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((a, i) => (
                      <tr key={a.id ?? i} className={isOpen(a) ? 'is-open' : undefined}>
                        <td data-label={s.sensor}>
                          {a.device_id ? <a href={`#/device/${encodeURIComponent(a.device_id)}`}>{a.device_name || a.device_id}</a> : '—'}
                        </td>
                        <td data-label={s.status}>
                          {a.level && a.level in t.status ? <StatusTag status={a.level as Status} /> : a.level || '—'}
                        </td>
                        <td className="num" data-label={s.opened}>
                          {formatTime(a.opened_at)}
                        </td>
                        <td className="num" data-label={s.closed}>
                          {a.closed_at ? formatTime(a.closed_at) : <strong>{s.stillOpen}</strong>}
                        </td>
                        <td data-label={s.description}>{a.description || a.message || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          );
        }}
      </Fetched>
    </div>
  );
}
