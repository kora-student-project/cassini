import { useEffect, useState } from 'react';
import { useT } from '../i18n';
import { formatAge } from '../format';

/** "Live. Updated 3 s ago": ticks on its own so the rest of the page does not re-render every second. */
export function UpdatedAgo() {
  const t = useT();
  const [last, setLast] = useState<number | null>(null);
  const [, tick] = useState(0);
  useEffect(() => {
    const ok = () => setLast(Date.now());
    window.addEventListener('api-ok', ok);
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => {
      window.removeEventListener('api-ok', ok);
      clearInterval(timer);
    };
  }, []);
  return <span className="small">{last == null ? t.loading : t.live(formatAge((Date.now() - last) / 1000))}</span>;
}
