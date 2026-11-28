import { strings } from './i18n';

const pad = (n: number) => String(n).padStart(2, '0');

/** Local time as "2026-11-28 14:05:12". */
export function formatTime(v: string | Date | null | undefined): string {
  if (!v) return '—';
  const d = v instanceof Date ? v : new Date(v);
  if (Number.isNaN(d.getTime())) return '—';
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** Short local time for chart axes: "14:05". */
export function formatClock(ms: number): string {
  const d = new Date(ms);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** "12 s ago" / "5 min ago" / "3 h ago" in the current language. */
export function formatAge(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return '—';
  const s = Math.max(0, Math.round(seconds));
  const t = strings().ago;
  if (s < 60) return t.s(s);
  if (s < 3600) return t.min(Math.floor(s / 60));
  return t.h(Math.floor(s / 3600));
}

export function secondsSince(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : (Date.now() - t) / 1000;
}

export function formatNum(v: number | string | null | undefined, digits = 1): string {
  if (v == null || v === '') return '—';
  if (typeof v === 'string') return v;
  return Number.isFinite(v) ? v.toFixed(digits) : '—';
}

/** Confidence: fractions 0..1 are shown as percent, anything else as returned. */
export function formatConfidence(v: number | string | null | undefined): string {
  if (v == null || v === '') return '—';
  if (typeof v === 'number' && v >= 0 && v <= 1) return `${Math.round(v * 100)} %`;
  return String(v);
}

export function joinLimitations(v: string | string[] | null | undefined): string {
  if (!v) return '';
  return Array.isArray(v) ? v.join(' ') : v;
}
