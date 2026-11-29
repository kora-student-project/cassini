// UI strings. English only for now; all interface text lives here.
// Wording rule: say what it means and what to do, in everyday words. Codes and raw values
// live only under "Technical details".
import type { Status } from './api';

type ZoneStatus = Status | 'empty';
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

const en = {
  lang: 'en',
  title: 'Peat Fire Watch',
  app: {
    name: 'Peat Fire Watch',
    tagline: 'Where peat may catch fire: risk from Copernicus satellites, checked by ground sensors',
  },
  nav: { map: 'Map', alerts: 'Alerts', alertsOpen: (n: number) => `Alerts (${n} open)` },
  loading: 'Loading…',
  fetchFailed: 'Could not load data',
  networkError: 'no connection to the server',
  lastUpdate: 'Showing data from',
  checkServer: (url: string) => `Check that the server is running at ${url}.`,
  ago: { s: (n: number) => `${n} s ago`, min: (n: number) => `${n} min ago`, h: (n: number) => `${n} h ago` },
  simulated: 'simulated',
  // Status names say what is going on and what to do about it.
  status: {
    suspect: 'Possible fire: check on site',
    watch: 'Drying out: keep watching',
    ok: 'Normal',
    offline: 'No data from sensor',
  } as Record<Status, string>,
  map: {
    label: 'Map of zones and sensors',
    close: 'Close',
    legendToggle: 'What the symbols mean',
    legendHotspot: 'Satellite saw heat here',
    disclaimer: 'This shows where fire is likely, not a confirmed fire. Sources: Copernicus Sentinel-1, -2, -3, -5P and ERA5; bog outlines from OpenStreetMap.',
  },
  layers: {
    title: 'Map layer',
    names: {
      map: 'Street map',
      moisture: 'Surface moisture (Sentinel-2 SWIR)',
      relief: 'Relief (Copernicus DEM)',
    } as Record<'map' | 'moisture' | 'relief', string>,
    peat: 'Peatlands (Global Peatland Map 2.0)',
    peatDominated: 'Peat dominated',
    peatMosaic: 'Peat in soil mosaic',
    peatNote: 'About 1 km grid. © Greifswald Mire Centre (2022), CC BY-NC-SA 4.0.',
    zoomIn: 'Zoom in to see this layer.',
    noAccess: 'Satellite layers need Copernicus access on the server.',
    dry: 'dry',
    wet: 'wet',
    low: 'low (about 90 m)',
    high: 'high (250 m and more)',
    moistureNote: 'Moisture index NDMI from near-infrared and short-wave infrared bands; newest cloud-free Sentinel-2 image of the last 45 days. White gaps: clouds in every image.',
    reliefNote: 'Height above sea level, Copernicus DEM GLO-90 (90 m). Peat forms in the lowest, flattest places.',
  },
  zones: {
    none: 'No zones to show.',
    headline: (c: Record<ZoneStatus, number>) =>
      c.suspect > 0
        ? `${plural(c.suspect, 'zone is', 'zones are')} at high fire risk: check on site`
        : c.watch > 0
          ? `No high fire risk. ${plural(c.watch, 'zone is', 'zones are')} drying out`
          : c.offline > 0
            ? `No fire risk seen. ${plural(c.offline, 'zone has', 'zones have')} no data`
            : 'Fire risk is low in all zones',
    whatToDo: 'What to do',
    todo: {
      suspect: (place: string, coords: string) =>
        `Send a crew to check the peat for smouldering${place ? ` at ${place}` : ''}. Coordinates: ${coords}.`,
      watch: () => 'Keep watching. Check on site if it gets drier or warmer.',
      offline: () => 'Check that the sensors have power and Wi-Fi.',
    } as Partial<Record<ZoneStatus, (device: string, coords: string) => string>>,
    noSensorsIn: 'No sensors in this zone.',
    details: 'Details',
    detailsFor: (name: string) => `Details for ${name}`,
    showOnMap: 'Show the zone on the map and open its details',
    status: {
      suspect: 'High fire risk: check on site',
      watch: 'Elevated fire risk: peat is drying',
      ok: 'Low fire risk',
      offline: 'No data',
      empty: 'No data',
    } as Record<ZoneStatus, string>,
    sensors: 'Ground sensors',
  },
  risk: {
    title: 'Fire risk from satellites',
    zoneTitle: (zone: string) => `Fire risk of ${zone} from satellites`,
    indicator: {
      moisture: 'Dry peat (Sentinel-2)',
      radar: 'Dry peat by radar (Sentinel-1)',
      gas: 'Carbon monoxide (Sentinel-5P)',
      methane: 'Methane (Sentinel-5P)',
      heat: 'Night heat (Sentinel-3)',
      weather: 'Dry weather (ERA5)',
    } as Record<'moisture' | 'radar' | 'gas' | 'methane' | 'heat' | 'weather', string>,
    images: 'Latest images over this bog',
    imageSat: { 'sentinel-2': 'Sentinel-2 (moisture)', 'sentinel-1': 'Sentinel-1 (radar)', 'sentinel-3-night': 'Sentinel-3 (night heat)', 'sentinel-5p': 'Sentinel-5P (gas)' } as Record<string, string>,
    imageLine: (latest: string, cloud: number | null | undefined, clear: string | null | undefined) =>
      `${latest}${cloud != null ? `, ${Math.round(cloud)} % cloud` : ''}${clear && clear !== latest ? `; last clear ${clear}` : ''}`,
    noImage: 'none in the period',
    yes: 'yes',
    no: 'no',
    source: (source: string, at: string) => `${source}. Analysed ${at}.`,
    rewetting: 'Rewetting',
    rewettingPriority: { high: 'High priority: raise the water level', medium: 'Medium priority: plan rewetting', low: 'Low priority: no rewetting needed now' } as Record<'high' | 'medium' | 'low', string>,
    rewettingAction: 'Block or close drainage ditches to keep water in the peat.',
    rewettingSigns: (water: string, sat: string, rain: string) => `Water in the peat: ${water}. Satellites: ${sat}. Rain (30 days): ${rain}.`,
    lowWater: (v: number) => `${Math.round(v)} %, low`,
    okWater: (v: number) => `${Math.round(v)} %, normal`,
    noData: 'no data',
    dry: 'dry surface',
    notDry: 'not dry',
    rain: (v: number, dry: boolean) => `${Math.round(v)} mm${dry ? ', dry' : ''}`,
    placement: 'Where to add a sensor',
    placementHint: (dryness: boolean) =>
      dryness ? 'Driest spots inside the bog, far from existing sensors (Sentinel-2 moisture 60 %, distance 40 %).' : 'Spots inside the bog farthest from existing sensors. Dryness needs Copernicus access.',
    placementSpot: (n: number, coords: string, ndmi: number | null) => `Spot ${n}: ${coords}${ndmi != null ? `, moisture index ${ndmi.toFixed(2)}` : ''}`,
    exampleNote: 'Demo mode: satellite values are examples until Copernicus access is set up.',
  },
  device: {
    notFound: 'Sensor not found',
    notFoundText: (id: string) => `There is no sensor with the ID ${id}.`,
    back: 'Back to map',
    simulatedTag: 'simulated sensor',
    noMessages: 'This sensor has not sent anything yet.',
    copy: 'Copy coordinates',
    copied: 'Copied',
    now: 'Right now',
    water: 'Water in the peat',
    airTemp: 'Air temperature',
    airHumidity: 'Air humidity',
    lastMessage: 'Last message from the sensor',
    online: 'Online',
    offline: 'Offline',
    verdict: {
      water: (fired: boolean, limit: string) => (fired ? `Dry: below ${limit} %` : `Normal (dry below ${limit} %)`),
      temp: (fired: boolean, limit: string) => (fired ? `Hot: above ${limit} °C` : `Normal (hot above ${limit} °C)`),
      humidity: (fired: boolean, limit: string) => (fired ? `Dry air: below ${limit} %` : `Normal (dry air below ${limit} %)`),
    },
    footnote: 'Limits are demo values, not calibrated yet. This shows risk, not a confirmed fire.',
    history: 'How it changed',
    periods: [
      [1, 'Last hour'],
      [6, '6 hours'],
      [24, '24 hours'],
    ] as [number, string][],
    noReadings: 'No readings in this period.',
    minMax: (caption: string, min: string, max: string, unit: string) => `${caption}: lowest ${min}, highest ${max} ${unit}`,
    line: {
      water: (v: string) => `Dashed line: dry below ${v} %`,
      temp: (v: string) => `Dashed line: hot above ${v} °C`,
      humidity: (v: string) => `Dashed line: dry air below ${v} %`,
    },
    space: 'From space',
    hotspot: (distance: string, age: string, source: string) => `${source} saw heat ${distance} m from this sensor, ${age}.`,
    noHotspot: 'No satellite saw heat near this sensor in the last 24 hours.',
    firmsOff: 'Heat detections are off: no NASA FIRMS key is set on the server.',
    spaceCaveat: 'Satellites can miss fire under the ground or under clouds.',
    cached: 'Satellite data comes from a saved copy and may be out of date.',
    technical: 'Technical details',
    technicalHint: 'Signal codes, thresholds, raw sensor values and GPS details for engineers.',
    signal: 'Signal',
    description: 'Meaning',
    fired: 'Triggered',
    value: 'Value',
    threshold: 'Threshold',
    yes: 'yes',
    no: 'no',
    adc: 'Water sensor, raw ADC value',
    battery: 'Battery, V',
    position: 'Position',
    gnssQuality: 'Position fix',
    gnssQualityText: (q: number) => (q === 2 ? 'corrected by EGNOS (SBAS)' : q === 1 ? 'GNSS only, no EGNOS correction' : q === 0 ? 'no fix' : `type ${q}`),
    satellitesUsed: 'Satellites used',
    galileo: 'Galileo',
    galileoText: (enabled: boolean | null | undefined, inView: number | null | undefined) =>
      enabled ? `enabled${inView != null ? `, ${inView} in view` : ''}` : enabled === false ? 'not supported by this receiver (NEO-6M is GPS-only)' : 'unknown',
    egnos: 'EGNOS',
    egnosText: (enabled: boolean | null | undefined) => (enabled ? 'enabled' : enabled === false ? 'not accepted by the receiver' : 'unknown'),
    gps: 'GPS fix',
    configured: 'configured position, no GPS fix',
    received: 'Received',
    lastPass: 'Last satellite pass',
    cloud: 'Cloud cover',
    source: 'Source',
    limitations: 'Limitations',
    signals: {
      C_DRY: 'The peat is dry (water level below the limit)',
      I_HEAT: 'The air is hot (temperature above the limit)',
      I_LOW_HUMIDITY: 'The air is dry (humidity below the limit)',
      I_HOTSPOT: 'A satellite saw heat within the distance limit',
    } as Record<string, string>,
  },
  alerts: {
    title: 'Alerts',
    intro: 'Times when a sensor showed drying peat or possible fire in the last 24 hours. Open alerts are still going on.',
    open: (n: number, total: number) => `Open now: ${n} of ${total}`,
    none: 'No alerts in the last 24 hours.',
    sensor: 'Sensor',
    status: 'What it showed',
    opened: 'Started',
    closed: 'Ended',
    stillOpen: 'still going on',
    description: 'Why',
  },
};

export type Strings = typeof en;

const t: Strings = en;
document.documentElement.lang = t.lang;
document.title = t.title;

/** UI strings (English). Kept in one place so another language can be added later. */
export const strings = (): Strings => t;
export const useT = (): Strings => t;
