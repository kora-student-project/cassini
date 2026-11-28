import type { ReactNode } from 'react';
import type { Polled } from '../usePoll';
import { NetworkError } from '../api';
import { useT } from '../i18n';
import { formatTime } from '../format';

/** Renders a polled section: loading text, last good data, and a one-line error under it. */
export function Fetched<T>({ q, children, hint }: { q: Polled<T>; children: (data: T) => ReactNode; hint?: string }) {
  const t = useT();
  return (
    <>
      {q.data != null ? children(q.data) : !q.error && <p className="small">{t.loading}</p>}
      {q.error && (
        <div className="error" role="status">
          <p>
            {t.fetchFailed}: {q.error instanceof NetworkError ? t.networkError : q.error.message}
          </p>
          {q.updatedAt ? (
            <p className="small">
              {t.lastUpdate}: {formatTime(q.updatedAt)}
            </p>
          ) : (
            hint && <p className="small">{hint}</p>
          )}
        </div>
      )}
    </>
  );
}
