import type { ZoneSatellite } from '../api';
import { formatTime } from '../format';
import { useT } from '../i18n';

const day = (iso: string) => iso.slice(0, 10);

/** The satellite signs of peat fire risk for a zone, each in one sentence. */
export function SatelliteRisk({ s }: { s: ZoneSatellite }) {
  const t = useT();
  return (
    <div className="sat-risk">
      <p className="label">{t.risk.title}</p>
      <ul className="indicators">
        {s.indicators.map((i) => (
          <li key={i.key} className={i.fired ? 'is-fired' : undefined}>
            <span className="indicator-name">
              {t.risk.indicator[i.key]}: {i.fired ? t.risk.yes : t.risk.no}
            </span>
            <span className="indicator-text">{i.text}</span>
          </li>
        ))}
      </ul>
      {s.images && s.images.length > 0 && (
        <>
          <p className="label">{t.risk.images}</p>
          <ul className="images small">
            {s.images.map((im) => (
              <li key={im.satellite}>
                {t.risk.imageSat[im.satellite] ?? im.satellite}: {im.latest ? t.risk.imageLine(day(im.latest), im.cloud_cover_pct, im.latest_clear ? day(im.latest_clear) : null) : t.risk.noImage}
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="small">{t.risk.source(s.source_text, formatTime(s.assessed_at))}</p>
    </div>
  );
}
