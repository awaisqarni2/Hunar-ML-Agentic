#!/usr/bin/env bash
# Runs on every codespace start: migrates, seeds demo data once,
# then starts the backend (8000) and frontend (5173).
# Plain words: if there is no database yet, build it and add the
# demo accounts; then start both servers in the background.
set -e
cd "$(dirname "$0")/.."

# --- codespace setup (only inside a codespace) ---------------------------
# Detection: GitHub sets CODESPACES=true in every codespace; the name
# alone is NOT reliable here (it was empty when this script ran under
# the devcontainer lifecycle, so the old check silently took the
# local branch and the browser could not reach the API at all).
# The frontend uses a RELATIVE api url (/api/v1) in a codespace: the
# browser calls the app's own origin and Vite proxies /api to Django
# (see frontend/vite.config.js) — no CORS setup, no forwarded URL to
# guess, nothing that can go stale. Direct API access (health checks,
# curl) still needs the forwarded hosts allowed, so those stay too.
if [ "$CODESPACES" = "true" ] || [ -n "$CODESPACE_NAME" ]; then
  export ALLOWED_HOSTS="localhost,127.0.0.1,.app.github.dev"
  if [ -n "$CODESPACE_NAME" ]; then
    export CORS_ALLOWED_ORIGINS="https://${CODESPACE_NAME}-5173.app.github.dev"
  fi
  echo "VITE_API_URL=/api/v1" > frontend/.env
  echo "codespace detected: frontend will use the /api proxy"
else
  export ALLOWED_HOSTS="${ALLOWED_HOSTS:-localhost,127.0.0.1}"
  export CORS_ALLOWED_ORIGINS="${CORS_ALLOWED_ORIGINS:-http://localhost:5173,http://127.0.0.1:5173}"
fi

# --- find the backend python ------------------------------------------------
# `uv sync` puts it at backend/.venv in a fresh codespace; a repo-root
# .venv works too. Fail loudly if neither exists (run setup.sh first).
if [ -x backend/.venv/bin/python ]; then
  PY="$PWD/backend/.venv/bin/python"
elif [ -x .venv/bin/python ]; then
  PY="$PWD/.venv/bin/python"
else
  echo "no backend venv found — run bash .devcontainer/setup.sh first"
  exit 1
fi

# --- database: build it once, then only migrate ---------------------------
cd backend
if [ ! -f db.sqlite3 ]; then
  echo "--- first start: migrate + seed demo data ---"
  "$PY" manage.py migrate --run-syncdb --noinput
  "$PY" manage.py seed_demo
else
  "$PY" manage.py migrate --run-syncdb --noinput
fi

# --- servers (restart any left running) -----------------------------------
# setsid detaches each server into its own session: plain nohup was
# not enough — when the devcontainer lifecycle shell exited, Vite
# (npm's child, not nohup'd itself) got killed with its process
# group while Django survived. Vite is also run directly, not via
# `npm run dev`, for the same reason: npm is a wrapper, and only the
# process nohup/setsid actually starts is protected.
pkill -f "manage.py runserver" 2>/dev/null || true
pkill -f "vite.*--port 5173" 2>/dev/null || true
sleep 1
start_backend() {
  echo "--- starting backend on :8000 ---"
  setsid nohup "$PY" manage.py runserver 0.0.0.0:8000 \
    > /tmp/hunar-backend.log 2>&1 < /dev/null &
}
start_frontend() {
  echo "--- starting frontend on :5173 ---"
  setsid nohup ./node_modules/.bin/vite --host 0.0.0.0 --port 5173 \
    > /tmp/hunar-frontend.log 2>&1 < /dev/null &
}
# (Still in backend/ after the migrate step above.)
start_backend
cd ../frontend
start_frontend
cd ..

# --- wait until both answer (one retry if a server died) -------------------
for attempt in 1 2; do
  for i in $(seq 1 30); do
    if curl -sf http://127.0.0.1:8000/api/v1/health/ >/dev/null 2>&1 \
       && curl -sf http://127.0.0.1:5173/ >/dev/null 2>&1; then
      echo "--- Hunar is up: backend :8000, frontend :5173 ---"
      exit 0
    fi
    sleep 2
  done
  echo "--- attempt $attempt timed out; restarting any server that is down ---"
  curl -sf http://127.0.0.1:8000/api/v1/health/ >/dev/null 2>&1 \
    || (cd backend && start_backend && cd ..)
  curl -sf http://127.0.0.1:5173/ >/dev/null 2>&1 \
    || (cd frontend && start_frontend && cd ..)
done
echo "--- start check timed out; see /tmp/hunar-backend.log and /tmp/hunar-frontend.log ---"
exit 1
