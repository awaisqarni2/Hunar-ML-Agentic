# Hunar in a GitHub Codespace

Open this repo in a Codespace (Code button → Codespaces → Create codespace
on main, or https://codespaces.new/awaisqarni2/Hunar-Multi-Agent) and the app
starts by itself: Django API on port 8000, React app on port 5173.

Demo logins: **ayesha / demo1234** and **admin / admin123**, PIN **123456**.

**First, in the Codespace Ports panel, set port 5173 to Public**
(it defaults to Private, and then the app URL 404s even though the
server is running); port 8000 stays Private.

How it works (plain words):

- `devcontainer.json` — the codespace definition: Python 3.14 + Node 20,
  ports 8000 and 5173 forwarded, setup runs once, servers start on every
  codespace start.
- `setup.sh` — installs backend deps (`uv sync`) and frontend deps
  (`npm ci`). Runs once, when the codespace is created.
- `start.sh` — lives at `.devcontainer/start.sh` (not the repo root);
  migrates the database, seeds demo data on first start only,
  then starts both servers, detached (so they survive the devcontainer
  lifecycle shell exiting). Inside a codespace it writes
  `VITE_API_URL=/api/v1` into `frontend/.env`: the browser calls the app's
  own origin and Vite proxies `/api` to Django (see `vite.config.js`), so
  no CORS setup and no forwarded URL to guess. It also allows the
  forwarded hosts for direct API access. You can also run it by hand
  after a pull: `bash .devcontainer/start.sh` (it restarts any server
  left running first).

Two lessons baked in here (found when the first codespace was built):
- `CODESPACE_NAME` was empty when this script ran under the devcontainer
  lifecycle, so detection now uses `CODESPACES=true` (or the name).
- Vite was started through `npm run dev` under plain `nohup` and died when
  its process group was cleaned up; it now runs directly under `setsid`.
