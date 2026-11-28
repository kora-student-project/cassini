import { useEffect, useRef, useState } from 'react';
import { formatClock, formatNum } from '../format';
import { useT } from '../i18n';

interface Props {
  caption: string;
  unit: string;
  points: { t: number; v: number }[];
  threshold?: number | null;
  /** One line explaining the dashed threshold line, in the reader's words. */
  thresholdNote?: string;
}

const H = 160;
const PAD = { l: 48, r: 8, t: 8, b: 20 };

/** Splits points where the gap exceeds 3x the median sampling interval, so gaps are not interpolated. */
function segments(points: Props['points']): Props['points'][] {
  if (points.length < 2) return [points];
  const d = points.slice(1).map((p, i) => p.t - points[i].t).sort((a, b) => a - b);
  const limit = 3 * d[Math.floor(d.length / 2)];
  const out: Props['points'][] = [[points[0]]];
  for (let i = 1; i < points.length; i++) {
    if (points[i].t - points[i - 1].t > limit) out.push([]);
    out[out.length - 1].push(points[i]);
  }
  return out;
}

/** Draws in real pixels (not a scaled viewBox) so text stays 12px at any width. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(640);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.floor(e.contentRect.width))));
    ro.observe(ref.current!);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

export function LineChart(props: Props) {
  const [ref, W] = useWidth();
  return (
    <figure className="chart" ref={ref}>
      <Chart {...props} W={W} />
    </figure>
  );
}

function Chart({ caption, unit, points, threshold, thresholdNote, W }: Props & { W: number }) {
  const t = useT();
  if (points.length === 0) {
    return (
      <>
        <figcaption>{caption}</figcaption>
        <p className="small">{t.device.noReadings}</p>
      </>
    );
  }
  const values = points.map((p) => p.v);
  const lo = Math.min(...values, threshold ?? Infinity);
  const hi = Math.max(...values, threshold ?? -Infinity);
  const span = hi - lo || 1;
  const t0 = points[0].t;
  const t1 = points[points.length - 1].t;
  const x = (t: number) => PAD.l + ((t - t0) / (t1 - t0 || 1)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / span) * (H - PAD.t - PAD.b);
  const yMin = Math.min(...values);
  const yMax = Math.max(...values);

  return (
    <>
      <figcaption>
        {caption}, {unit}
      </figcaption>
      <svg width={W} height={H} role="img" aria-label={t.device.minMax(caption, formatNum(yMin), formatNum(yMax), unit)}>
        {[yMin, yMax].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} stroke="#666" strokeWidth="1" />
            <text x={PAD.l - 4} y={y(v) + 4} textAnchor="end">
              {formatNum(v)}
            </text>
          </g>
        ))}
        {threshold != null && (
          <line x1={PAD.l} x2={W - PAD.r} y1={y(threshold)} y2={y(threshold)} stroke="#000" strokeWidth="1" strokeDasharray="6 4" />
        )}
        {segments(points).map((seg, i) =>
          seg.length === 1 ? (
            <rect key={i} x={x(seg[0].t) - 1} y={y(seg[0].v) - 1} width="2" height="2" fill="#000" />
          ) : (
            <polyline key={i} points={seg.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ')} fill="none" stroke="#000" strokeWidth="1.5" />
          ),
        )}
        <text x={PAD.l} y={H - 4}>
          {formatClock(t0)}
        </text>
        <text x={W - PAD.r} y={H - 4} textAnchor="end">
          {formatClock(t1)}
        </text>
      </svg>
      {thresholdNote && <p className="small">{thresholdNote}</p>}
    </>
  );
}
