// Development-only test server that imitates the backend API on :8000 so the UI can be tried without it.
// Not part of the app; run with: npm run test-server. Node built-ins only.
// It has no /api/v1/zones endpoint (like the real backend today), so the UI shows its beta zone preview.
import http from 'node:http';

const t0 = Date.now();
const iso = (ms) => new Date(ms).toISOString();
const phase = () => ['ok', 'watch', 'suspect'][Math.floor((Date.now() - t0) / 20000) % 3];
const labels = {
  ok: 'No signs detected',
  watch: 'Elevated attention',
  suspect: 'Possible peat burning (needs checking)',
  offline: 'No data from device',
};
const reasons = {
  ok: [],
  watch: ['Water level below the dryness threshold'],
  suspect: ['Water level below the dryness threshold', 'Air temperature rising'],
  offline: ['No readings for more than 10 minutes'],
};

const devs = () => [
  { device_id: 'node-01', name: 'Node 01', lat: 50.3815, lon: 31.3012, status: phase(), sim: true, age: 12 },
  { device_id: 'node-02', name: 'Node 02', lat: 50.3702, lon: 31.3245, status: 'ok', sim: false, age: 30 },
  { device_id: 'node-03', name: 'Node 03', lat: 50.3588, lon: 31.2898, status: 'offline', sim: false, age: 1500 },
  { device_id: 'node-04', name: 'Node 04', lat: 50.3934, lon: 31.3361, status: 'watch', sim: true, age: 8 },
  { device_id: 'node-05', name: 'Node 05', lat: 50.3655, lon: 31.3402, status: 'ok', sim: true, age: 21 },
];

const assess = (d) => ({
  device_id: d.device_id,
  name: d.name,
  is_simulated: d.sim,
  status: d.status,
  status_label: labels[d.status],
  confidence: d.status === 'suspect' ? 0.7 : 0.4,
  reasons: reasons[d.status],
  signals: {
    C_DRY: { fired: d.status === 'watch' || d.status === 'suspect', value: 28.4, threshold: 35 },
    I_HEAT: { fired: d.status === 'suspect', value: 39.1, threshold: 35 },
  },
  disclaimer: 'Assessment from limited data; not a confirmation of fire.',
  assessed_at: iso(Date.now() - 5000),
});

const routes = {
  '/api/v1/assessments/geojson': () => ({
    type: 'FeatureCollection',
    features: [
      ...devs().map((d) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [d.lon, d.lat] },
        properties: {
          device_id: d.device_id,
          name: d.name,
          status: d.status,
          status_label: labels[d.status],
          confidence: d.status === 'suspect' ? 0.7 : 0.6,
          reasons: reasons[d.status],
          age_seconds: d.age,
          is_simulated: d.sim,
        },
      })),
      {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [31.309, 50.377] },
        properties: { kind: 'satellite_hotspot', acquired_at: iso(Date.now() - 3 * 3.6e6), age_hours: 3, source: 'VIIRS' },
      },
    ],
  }),
  '/api/v1/alerts': () => [
    { id: 1, device_id: 'node-01', device_name: 'Node 01', level: 'suspect', opened_at: iso(Date.now() - 6e5), closed_at: null, acknowledged: false, description: 'Heat anomaly' },
    { id: 2, device_id: 'node-04', device_name: 'Node 04', level: 'watch', opened_at: iso(Date.now() - 9e6), closed_at: iso(Date.now() - 3e6), acknowledged: true, description: 'Low water level' },
  ],
};

http
  .createServer((req, res) => {
    const u = new URL(req.url, 'http://x');
    res.setHeader('Access-Control-Allow-Origin', '*');
    res.setHeader('Content-Type', 'application/json');
    const send = (code, body) => {
      res.statusCode = code;
      res.end(JSON.stringify(body));
    };
    if (routes[u.pathname]) return send(200, routes[u.pathname]());
    const m = u.pathname.match(/^\/api\/v1\/devices\/([^/]+)\/(\w+)$/);
    const d = m && devs().find((x) => x.device_id === m[1]);
    if (!d) return send(404, { detail: 'Not found' });
    if (m[2] === 'assessment') return send(200, assess(d));
    if (m[2] === 'latest')
      return send(200, {
        received_at: iso(Date.now() - d.age * 1000),
        age_seconds: d.age,
        air_temp_c: 24.3,
        air_humidity_pct: 41,
        water_raw: 2810,
        water_level_pct: 31.5,
        lat: d.lat,
        lon: d.lon,
        gps_fix: false,
        battery_v: null,
        is_simulated: d.sim,
      });
    if (m[2] === 'readings') {
      const from = Date.parse(u.searchParams.get('from'));
      const out = [];
      for (let t = from; t < Date.now(); t += Math.max(10000, (Date.now() - from) / 360)) {
        if (t > Date.now() - 25 * 60e3 && t < Date.now() - 18 * 60e3) continue; // a gap, to show broken lines
        const h = (Date.now() - t) / 3.6e6;
        out.push({ received_at: iso(t), air_temp_c: 22 + 3 * Math.sin(h * 2), air_humidity_pct: 50 - 5 * Math.sin(h * 2), water_level_pct: 30 + h * 1.5 });
      }
      return send(200, out.slice(0, 360));
    }
    if (m[2] === 'satellite') {
      if (d.device_id === 'node-03') return send(503, { detail: 'Satellite service unavailable' });
      return send(
        200,
        d.device_id === 'node-02'
          ? { hotspots: [], coverage: { last_hotspot_pass_age_h: 14, cloud_cover_pct: 70 }, freshness: 'fresh', stale_cache: true }
          : {
              hotspots: [
                {
                  distance_m: 640,
                  acquired_at: iso(Date.now() - 3 * 3.6e6),
                  age_hours: 3,
                  source: 'VIIRS (NASA FIRMS)',
                  limitations: '~375 m resolution; clouds hide fire.',
                },
              ],
              coverage: { last_hotspot_pass_age_h: 3, cloud_cover_pct: 12 },
              freshness: 'fresh',
              stale_cache: false,
            },
      );
    }
    send(404, { detail: 'Not found' });
  })
  .listen(8000, () => console.log('Test API on http://localhost:8000 (node-01 cycles ok → watch → suspect every 20 s)'));
