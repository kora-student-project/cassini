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
    tagline: 'Early warning for smouldering peat, from ground sensors and satellites',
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
    disclaimer: 'This shows risk, not a confirmed fire.',
  },
  zones: {
    none: 'No zones to show.',
    headline: (c: Record<ZoneStatus, number>) =>
      c.suspect > 0
        ? `${plural(c.suspect, 'zone needs', 'zones need')} a field check now`
        : c.watch > 0
          ? `No fire signs. ${plural(c.watch, 'zone is', 'zones are')} drying out`
          : c.offline > 0
            ? `No fire signs. ${plural(c.offline, 'zone has', 'zones have')} no data`
            : 'All zones are normal',
    whatToDo: 'What to do',
    todo: {
      suspect: (device: string, coords: string) => `Send a crew to ${device} to check for smouldering. Coordinates: ${coords}.`,
      watch: () => 'Keep watching. Check the zone if it gets drier or hotter.',
      offline: () => 'Check that the sensors have power and Wi-Fi.',
    } as Partial<Record<ZoneStatus, (device: string, coords: string) => string>>,
    noSensorsIn: 'No sensors in this zone.',
    details: 'Details',
    detailsFor: (name: string) => `Details for ${name}`,
    showOnMap: 'Show the zone on the map and open its details',
    status: {
      suspect: 'Possible fire: check on site',
      watch: 'Drying out: keep watching',
      ok: 'Normal',
      offline: 'No data from sensors',
      empty: 'No sensors in this zone',
    } as Record<ZoneStatus, string>,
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
    space: 'From space (Copernicus & VIIRS)',
    hotspot: (distance: string, age: string, source: string) => `${source} saw heat ${distance} m from this sensor, ${age}.`,
    noHotspot: 'No satellite saw heat near this sensor in the last 24 hours.',
    spaceCaveat: 'Satellites can miss fire under the ground or under clouds.',
    cached: 'Satellite data comes from a saved copy and may be out of date.',
    copernicusTitle: 'Copernicus Sentinel Multi-Satellite Risk Analysis',
    copernicusMoisture: 'Moisture deficit (Sentinel-2 NDMI + Sentinel-1 VV)',
    copernicusGas: 'Gas anomaly (Sentinel-5P CO 30-day baseline deviation)',
    copernicusThermal: 'Thermal surface trend (Sentinel-3 SLSTR delta K)',
    copernicusAction: 'Recommended action',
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
      SATELLITE_NDMI_DEFICIT: 'Sentinel-2 NDMI: peat moisture deficit (< 0.10)',
      SATELLITE_GAS_ANOMALY: 'Sentinel-5P CO: smouldering gas anomaly (>= +20%)',
      SATELLITE_THERMAL_TREND: 'Sentinel-3 SLSTR: surface thermal anomaly (>= +2.5 K)',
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
