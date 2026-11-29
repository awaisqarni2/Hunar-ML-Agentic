# Hunar — Run and test the system

## Run it locally (no API key needed)

```bash
cd backend
python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements.txt
../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py seed_demo
../.venv/bin/python manage.py runserver 127.0.0.1:8000
# check: curl http://127.0.0.1:8000/api/v1/health/  -> {"status":"ok"}

# Frontend — in a second terminal
cd frontend
npm install
npm run dev          # http://localhost:5173
```

The backend is Django 5.2 + DRF with SQLite by default (Postgres
when `DATABASE_URL` is set). There is no Redis, no Celery, no
background job system: roadmap builds and report generation run
synchronously inside the request that asked for them. The frontend
is React + Vite with plain CSS. Its API base comes from
`VITE_API_URL` (default `http://localhost:8000/api/v1`; copy
`frontend/.env.example` to `frontend/.env` to change it).

Demo accounts (created by `seed_demo`, safe to re-run):

| Who | Login | PIN |
|---|---|---|
| Demo user | `ayesha` / `demo1234` | `123456` |
| Admin | `admin` / `admin123` | `123456` |

Admin panel: the custom Admin Dashboard is the React app at
`/admin` (log in as `admin`); Django admin at
`http://127.0.0.1:8000/admin/` is only a superuser fallback.

## Run it in a GitHub Codespace

Open the repo in a Codespace and the app starts by itself — see
`.devcontainer/README.md` for the full notes. In short:
`bash .devcontainer/setup.sh` runs once (installs deps),
`bash .devcontainer/start.sh` runs on every start (migrates,
seeds demo data on first start only, starts Django on 8000 and
Vite on 5173). The script lives at `.devcontainer/start.sh`, not
at the repo root. In the Codespace **Ports panel, set port 5173
to Public** (it defaults to Private, and then the app URL 404s);
port 8000 stays Private. Demo logins are the same as above.

## Useful commands

```bash
cd backend
../.venv/bin/python manage.py seed_demo              # reset demo data
../.venv/bin/python manage.py simulate_days ayesha 3 # move tasks 3 days back
../.venv/bin/python -m pytest tests/ -q              # full backend suite
cd ../frontend && npm run build                      # frontend build check
```

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest tests/ -q
```

Tests use SmartLocal / a fake LLM only — never a real API key.
They cover: register/login/PIN lockout, locked-session 403,
cross-user 404, chat building a roadmap synchronously, the v2
router (role questions reach the LLM; a pending setup question
never swallows other questions), chat sessions, the admin
roadmaps library, RAG retrieval, the day-view overflow rule,
roadmap customisation, the provider rules (masked key kept on
edit, 400 classification, model validation on save), and the
Nov 2026 rework (`test_roadmap_rework.py`,
`test_supervisor_suggestions.py`,
`test_reports_queue_carryover.py`,
`test_roadmap_solidity_audit.py` — one roadmap per user with
"Replace old roadmap" / "Keep old", no style question, brief
Supervisor answers with 2–3 follow-up suggestions, the
on-demand report queue, the 7-day carry-over window, and the
solidity fixes).

**Count:** do not quote a number from memory — run the suite and
read the last line. Last recorded full run: **504 passed,
0 failed** (24 Nov 2026, rework commit). The coordinator re-runs the suite on every change;
if your run disagrees with a number in a doc, the run is right
and the doc is stale — fix the doc.

## Try it (the 10-minute demo)

1. Log in as `ayesha`, enter PIN `123456` (6 digit boxes;
   type on the physical keyboard, Backspace goes back, pasting
   6 digits fills them all, Enter unlocks).
2. Chat: "What should I do today?" — today's tasks, from the
   database.
3. Chat: "What does a data analyst do day to day?" — a real
   answer, not a roadmap prompt (this is the question the old
   router got wrong).
4. Chat: "Make my roadmap to become a backend developer in
   8 weeks" — the interview asks Industry Standard or Customised,
   then skills (only what is not already known); there is no
   style question any more. The finished roadmap comes back in the
   same reply. Open Roadmap: green = done, blue = not done (the
   next item says "Next" only).
5. Roadmap: open a milestone's Details, open a topic — video,
   docs, sub-topics, AI Tutor chat below.
6. Mark a task done on Today, or in chat ("mark task 1 done").
7. Reports: on the Dashboard, press "Request report" — the
   request queues (`POST /reports/request/`) and the finished
   report appears when it is done. There is no scheduled report
   time any more. Missed days: `simulate_days ayesha 3`, then
   open the app — the check-in pop-up appears; choose Carry Over.
   Pending tasks from the last 7 days also appear in the
   carry-over pop-up on the Today page (add one to today, or
   decline it).
8. Admin: open `/admin` as `admin` — Users, Analytics, Agent
   Logs, LLM Providers, System Settings, Roadmaps tabs. Press
   **Test** on a provider config: it makes one live call per job
   the config is used for (chat + roadmaps) and says plainly what
   failed. A live test needs a real key on your own machine.
