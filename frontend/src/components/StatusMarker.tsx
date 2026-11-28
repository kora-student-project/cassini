import type { Status } from '../api';
import { useT, type Strings } from '../i18n';

// Status is shown by shape and text, never by colour.
export const STATUS_ORDER: Record<Status, number> = { suspect: 0, watch: 1, offline: 2, ok: 3 };

/** SVG markup shared by the Leaflet div icons and the React lists. */
export function markerSvg(status: Status | 'hotspot'): string {
  switch (status) {
    case 'suspect':
      return '<svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><rect x="1.5" y="1.5" width="25" height="25" fill="#fff" stroke="#000" stroke-width="3"/><rect x="6" y="6" width="16" height="16" fill="#000"/></svg>';
    case 'watch':
      return '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5.25" fill="#000" stroke="#fff" stroke-width="1.5"/></svg>';
    case 'ok':
      return '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="#fff" stroke="#000" stroke-width="2"/></svg>';
    case 'offline':
      return '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="#fff" stroke="#000" stroke-width="1.5" stroke-dasharray="2 2"/></svg>';
    case 'hotspot':
      return '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M1.5 1.5 L10.5 10.5 M10.5 1.5 L1.5 10.5" stroke="#fff" stroke-width="4"/><path d="M1.5 1.5 L10.5 10.5 M10.5 1.5 L1.5 10.5" stroke="#000" stroke-width="2"/></svg>';
  }
}

export function markerSize(status: Status | 'hotspot'): number {
  return status === 'suspect' ? 28 : 12;
}

/** English label for a status code; the status itself always comes from the API. */
export function statusLabel(t: Strings, status: Status): string {
  return t.status[status] ?? status;
}

/** Marker + label, as used in lists and headers. */
export function StatusTag({ status, label }: { status: Status; label?: string }) {
  const t = useT();
  return (
    <span className={`status status-${status}`}>
      <span className="status-marker" dangerouslySetInnerHTML={{ __html: markerSvg(status) }} />
      <span className="status-label">{label ?? statusLabel(t, status)}</span>
    </span>
  );
}
