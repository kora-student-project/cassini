import { api, type Alert, type Status } from '../api';
import { usePoll } from '../usePoll';
import { formatTime } from '../format';
import { useT, type Strings } from '../i18n';
import { Fetched } from './Fetched';

const isOpen = (a: Alert) => !a.closed_at;

/** English label when the level is a status code, otherwise the level as returned. */
function levelLabel(t: Strings, a: Alert): string {
  return (a.level && t.status[a.level as Status]) || a.level || '—';
}

export function AlertsPage() {
  const t = useT();
  const s = t.alerts;
  const q = usePoll(api.alerts, 30_000, 'alerts');
  return (
    <>
      <h1 className="large">{s.title}</h1>
      <Fetched q={q}>
        {(alerts) => {
          const rows = [...alerts].sort(
            (a, b) => Number(isOpen(b)) - Number(isOpen(a)) || Date.parse(b.opened_at ?? '') - Date.parse(a.opened_at ?? ''),
          );
          if (rows.length === 0) return <p>{s.none}</p>;
          return (
            <>
              <p className="small">{s.open(rows.filter(isOpen).length, rows.length)}</p>
              <div className="table-wrap">
                <table className="stack">
                  <thead>
                    <tr>
                      <th>{s.device}</th>
                      <th>{s.level}</th>
                      <th>{s.opened}</th>
                      <th>{s.closed}</th>
                      <th>{s.acknowledged}</th>
                      <th>{s.description}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((a, i) => (
                      <tr key={a.id ?? i} className={isOpen(a) ? 'is-open' : undefined}>
                        <td data-label={s.device}>
                          {a.device_id ? <a href={`#/device/${encodeURIComponent(a.device_id)}`}>{a.device_name || a.device_id}</a> : '—'}
                        </td>
                        <td data-label={s.level}>{levelLabel(t, a)}</td>
                        <td className="num" data-label={s.opened}>
                          {formatTime(a.opened_at)}
                        </td>
                        <td className="num" data-label={s.closed}>
                          {formatTime(a.closed_at)}
                        </td>
                        <td data-label={s.acknowledged}>{a.acknowledged || a.acknowledged_at ? t.yes : t.no}</td>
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
    </>
  );
}
