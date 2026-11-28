#!/usr/bin/env bash
# One command for the demo: installs what is missing, builds the web UI and starts the backend,
# which serves both the UI and the API on port 8000.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x backend/.venv/bin/uvicorn ]; then
  python3 -m venv backend/.venv
  backend/.venv/bin/pip install -q -r backend/requirements.txt
fi

(cd frontend && { [ -d node_modules ] || npm ci; } && npm run build)

IP=$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || true)
echo
echo "Dashboard:            http://localhost:8000"
[ -n "${IP:-}" ] && echo "Phone / ESP8266 (same Wi-Fi): http://$IP:8000   <- put $IP into firmware/peat_node/config.h"
echo "API docs:             http://localhost:8000/docs"
echo
cd backend && exec .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
