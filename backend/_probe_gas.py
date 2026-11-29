import json
import sys
import urllib.request

sys.path.insert(0, r"C:\projects\FIRESIGHT\firmware\cassini\backend")
import copernicus_service as c

geom = {
    "type": "Polygon",
    "coordinates": [[[31.262, 50.365], [31.275, 50.350], [31.300, 50.355], [31.290, 50.378], [31.268, 50.385], [31.262, 50.365]]],
}
token = c.get_access_token()
script = """//VERSION=3
function setup() {
  return {
    input: [{bands: ["CO", "dataMask"]}],
    output: [{id: "co", bands: 1, sampleType: "FLOAT32"}, {id: "dataMask", bands: 1}]
  };
}
function evaluatePixel(s) {
  let ok = s.dataMask == 1 && s.CO > 0.005 && s.CO < 0.5;
  return {co: [ok ? s.CO : NaN], dataMask: [ok ? 1 : 0]};
}
"""
payload = {
    "input": {
        "bounds": {"geometry": geom, "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
        "data": [{"type": "sentinel-5p-l2"}],
    },
    "aggregation": {
        "timeRange": {"from": "2026-10-20T00:00:00Z", "to": "2026-11-29T00:00:00Z"},
        "aggregationInterval": {"of": "P5D"},
        "evalscript": script,
        "resx": 0.05,
        "resy": 0.05,
    },
}
url = "https://sh.dataspace.copernicus.eu/api/v1/statistics"
req = urllib.request.Request(
    url,
    data=json.dumps(payload).encode(),
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"},
)
try:
    with urllib.request.urlopen(req, timeout=90, context=c._create_ssl_context()) as resp:
        print(resp.read().decode()[:5000])
except Exception as e:
    body = e.read().decode() if hasattr(e, "read") else ""
    print("ERR", e, body[:2000])
