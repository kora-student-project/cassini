import { useEffect, useState } from 'react';
import { api } from './api';
import { useT } from './i18n';
import { usePoll } from './usePoll';
import { MapPage } from './components/MapPage';
import { DevicePage } from './components/DevicePage';
import { AlertsPage } from './components/AlertsPage';
import { UpdatedAgo } from './components/UpdatedAgo';

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return hash;
}

export function App() {
  const t = useT();
  const hash = useHash();
  const alerts = usePoll(api.alerts, 30_000, 'alerts');
  const open = alerts.data?.filter((a) => !a.closed_at).length ?? 0;
  const device = hash.match(/^#\/device\/(.+)$/);
  const page = device ? 'device' : hash === '#/alerts' ? 'alerts' : 'map';

  return (
    <>
      <header className="topbar">
        <a href="#/" className="brand">
          <span className="brand-name">{t.app.name}</span>
          <span className="small">{t.app.tagline}</span>
        </a>
        <nav>
          <a href="#/" aria-current={page === 'map' ? 'page' : undefined}>
            {t.nav.map}
          </a>
          <a href="#/alerts" aria-current={page === 'alerts' ? 'page' : undefined}>
            {open > 0 ? t.nav.alertsOpen(open) : t.nav.alerts}
          </a>
        </nav>
        <span className="grow" />
        <UpdatedAgo />
      </header>
      <main className={page === 'map' ? 'full' : undefined}>
        {device ? <DevicePage key={device[1]} id={decodeURIComponent(device[1])} /> : page === 'alerts' ? <AlertsPage /> : <MapPage />}
      </main>
    </>
  );
}
