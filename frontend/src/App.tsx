import { useEffect, useState } from 'react';
import { API_BASE_URL } from './api';
import { formatTime } from './format';
import { useT } from './i18n';
import { MapPage } from './components/MapPage';
import { DevicePage } from './components/DevicePage';
import { AlertsPage } from './components/AlertsPage';

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return hash;
}

function useLastUpdate(): Date | null {
  const [t, setT] = useState<Date | null>(null);
  useEffect(() => {
    const on = () => setT(new Date());
    window.addEventListener('api-ok', on);
    return () => window.removeEventListener('api-ok', on);
  }, []);
  return t;
}

export function App() {
  const t = useT();
  const hash = useHash();
  const updated = useLastUpdate();
  const device = hash.match(/^#\/device\/(.+)$/);
  const page = device ? 'device' : hash === '#/alerts' ? 'alerts' : 'map';

  return (
    <>
      <header className="topbar">
        <nav>
          <a href="#/" aria-current={page === 'map' ? 'page' : undefined}>
            {t.nav.map}
          </a>
          <a href="#/alerts" aria-current={page === 'alerts' ? 'page' : undefined}>
            {t.nav.alerts}
          </a>
        </nav>
        <span className="grow" />
        <div className="meta small">
          <span>
            {t.updated}: {formatTime(updated)}
          </span>
          <span className="mono">{API_BASE_URL}</span>
        </div>
      </header>
      <main className={page === 'map' ? 'full' : undefined}>
        {device ? <DevicePage key={device[1]} id={decodeURIComponent(device[1])} /> : page === 'alerts' ? <AlertsPage /> : <MapPage />}
      </main>
    </>
  );
}
