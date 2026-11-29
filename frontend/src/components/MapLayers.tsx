import L from 'leaflet';
import { apiOrigin } from '../api';
import { useT } from '../i18n';

/** What is drawn under the zones: the street map alone, or a satellite layer on top of it. */
export type BaseLayer = 'map' | 'moisture' | 'relief';

/** Satellite layers served as tiles by the backend (rendered by Copernicus Sentinel Hub). */
export const TILE_LAYERS: Record<Exclude<BaseLayer, 'map'>, { minZoom: number; attribution: string }> = {
  moisture: { minZoom: 10, attribution: 'Copernicus Sentinel-2' },
  relief: { minZoom: 6, attribution: 'Copernicus DEM © DLR, Airbus (EU, ESA)' },
};

/** Colour ramps; the same stops as the evalscripts in backend/layers.py. */
const MOISTURE_RAMP = ['#731a0d', '#cc401a', '#f28c26', '#fad94d', '#99cc59', '#339959', '#1a59b3'];
const RELIEF_RAMP = ['#0d594d', '#1a8059', '#4d9e59', '#8cbd61', '#c7d16b', '#edd67a', '#edb361', '#d98c4d', '#b86b40'];
/** Peat colours as they look on the map (PNG alpha × overlay opacity). */
const PEAT_OPACITY = 0.55;
export const PEAT_COLOURS = { dominated: `rgba(120,72,24,${(0.82 * PEAT_OPACITY).toFixed(2)})`, mosaic: `rgba(196,150,80,${(0.67 * PEAT_OPACITY).toFixed(2)})` };

export function tileLayer(layer: Exclude<BaseLayer, 'map'>): L.TileLayer {
  const spec = TILE_LAYERS[layer];
  return L.tileLayer(`${apiOrigin()}/api/v1/tiles/${layer}/{z}/{x}/{y}.png`, {
    minZoom: spec.minZoom,
    maxNativeZoom: 15,
    maxZoom: 19,
    zIndex: 2,
    keepBuffer: 2,
    attribution: spec.attribution,
  });
}

/** Global Peatland Map 2.0, cut to Poland–Ukraine and reprojected (backend/tools/build_peat_layer.py). */
export async function peatOverlay(): Promise<L.ImageOverlay> {
  const meta = (await fetch('/layers/peatland-gpm2.json').then((r) => r.json())) as { bounds: L.LatLngBoundsLiteral; attribution: string };
  return L.imageOverlay('/layers/peatland-gpm2.png', meta.bounds, {
    pane: 'peat',
    attribution: meta.attribution,
    interactive: false,
    // See-through, so the moisture or relief layer under it stays readable.
    opacity: PEAT_OPACITY,
    className: 'peat-layer',
  });
}

interface SwitcherProps {
  base: BaseLayer;
  peat: boolean;
  zoom: number;
  /** false when the server has no Copernicus access: the satellite layers cannot load. */
  copernicus: boolean | undefined;
  onBase: (b: BaseLayer) => void;
  onPeat: (on: boolean) => void;
}

/** Layer choice on the map: one base view, plus the peatland map on top of any of them. */
export function LayerSwitcher({ base, peat, zoom, copernicus, onBase, onPeat }: SwitcherProps) {
  const t = useT();
  const l = t.layers;
  const options: BaseLayer[] = ['map', 'moisture', 'relief'];
  const tooFar = base !== 'map' && zoom < TILE_LAYERS[base].minZoom;
  return (
    <fieldset className="layers">
      <legend>{l.title}</legend>
      {options.map((o) => (
        <label key={o}>
          <input type="radio" name="base-layer" checked={base === o} disabled={o !== 'map' && copernicus === false} onChange={() => onBase(o)} />
          {l.names[o]}
        </label>
      ))}
      <label className="layers-peat">
        <input type="checkbox" checked={peat} onChange={(e) => onPeat(e.target.checked)} />
        {l.peat}
      </label>
      {copernicus === false && <p className="small">{l.noAccess}</p>}
      {tooFar && <p className="small strong">{l.zoomIn}</p>}
    </fieldset>
  );
}

const ramp = (colours: string[]) => ({ background: `linear-gradient(to right, ${colours.join(', ')})` });

/** Key for the active satellite layer and the peatland map. */
export function LayerKey({ base, peat }: { base: BaseLayer; peat: boolean }) {
  const t = useT();
  const l = t.layers;
  if (base === 'map' && !peat) return null;
  return (
    <div className="layer-key">
      {base === 'moisture' && (
        <>
          <p className="label">{l.names.moisture}</p>
          <div className="ramp" style={ramp(MOISTURE_RAMP)} />
          <p className="ramp-ends small">
            <span>{l.dry}</span>
            <span>{l.wet}</span>
          </p>
          <p className="small">{l.moistureNote}</p>
        </>
      )}
      {base === 'relief' && (
        <>
          <p className="label">{l.names.relief}</p>
          <div className="ramp" style={ramp(RELIEF_RAMP)} />
          <p className="ramp-ends small">
            <span>{l.low}</span>
            <span>{l.high}</span>
          </p>
          <p className="small">{l.reliefNote}</p>
        </>
      )}
      {peat && (
        <>
          <p className="label">{l.peat}</p>
          <ul>
            <li>
              <span className="swatch" style={{ background: PEAT_COLOURS.dominated }} />
              {l.peatDominated}
            </li>
            <li>
              <span className="swatch" style={{ background: PEAT_COLOURS.mosaic }} />
              {l.peatMosaic}
            </li>
          </ul>
          <p className="small">{l.peatNote}</p>
        </>
      )}
    </div>
  );
}
