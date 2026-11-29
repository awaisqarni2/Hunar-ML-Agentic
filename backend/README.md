# Hunar — Backend (Phase 3)

Django 5.2 + DRF + SimpleJWT. SQLite by default (Postgres via `DATABASE_URL`).
No Celery/Redis required: there is no background job system at all
(23 Nov 2026 — the Job model and `backend/jobs/` were deleted).
Roadmap builds and report generation run synchronously inside the
request that asked for them; the finished roadmap/report comes back
in the same response.

## Setup (< 15 min)

```bash
cd ~/workspace/hunar
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd backend
# No backend/.env.example exists — a .env is optional; defaults work
# with no keys. Set GEMINI_API_KEY / GROQ_API_KEY / DATABASE_URL
# in backend/.env only if you need them.
../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py seed_demo
../.venv/bin/python manage.py runserver 8000
```

Demo accounts (from `seed_demo`): **admin / admin123, PIN 123456**
(staff + superuser) and **ayesha / demo1234, PIN 123456**.

## API (base `/api/v1/`, see `../CONTRACT.md` §3 — it is the source of truth)

Auth: `POST auth/register/`, `POST auth/login/` (access has
`unlocked=true`), `POST auth/refresh/` (new access is **locked** until
the PIN screen), `POST pin/verify/` (5 wrong = lock 5 min),
`POST pin/change/`, `POST pin/reset/`, `GET health/`.
Data endpoints need `IsAuthenticated` + `IsUnlocked` and always filter
by `request.user`; cross-user ids return 404.

Chat: `POST chat/` → `{reply, roadmap, intent, answered_by,
confirmation, options, suggestions, llm_error, offline}` (every
reply carries `suggestions`, 2–3 follow-ups); a ROADMAP build runs
synchronously and the finished roadmap comes back in `roadmap`
(there is no `job_id`). `GET chat/messages/`.
Chat sessions: `GET/POST chat/sessions/`,
`GET/PATCH/DELETE chat/sessions/<id>/` (rename, pin, delete).
Roadmaps: `GET roadmaps/active/`, `GET roadmaps/`, `POST roadmaps/`
→ the completed roadmap object (201), `POST roadmaps/<id>/update/`
→ the new roadmap version (201). `GET roadmaps/standard/` lists
the standard library; `POST roadmaps/upload/` takes a PDF/`.txt`
roadmap file (max 5 MB). Milestone Details:
`POST roadmaps/<id>/milestones/<index>/details/`. Topics:
`GET .../milestones/<id>/topics/<index>/`,
`POST .../topics/<index>/status/`. Tasks: `GET tasks/?from=&to=`,
`GET tasks/week/` (today's tasks come from it — the "This week"
strip on the Today page is gone), `POST tasks/`,
`PATCH tasks/<id>/`, `POST tasks/<id>/complete/`,
`GET tasks/carryover/` + `POST tasks/<id>/carryover/`
(carry over a pending task from the last 7 days, or decline it).
Reports: `GET reports/`, `GET reports/<date>/`, `POST reports/generate/`,
`POST reports/request/` + `GET reports/queue/` +
`GET reports/queue/<id>/` (the on-demand report queue —
there is no scheduled report any more, no report time, no
`run_scheduler`), `GET progress/`. Check-in: `GET checkin/pending/`,
`POST checkin/<id>/resolve/`. Profile/settings: `GET/PATCH profile/`,
`POST profile/cv/` (PDF ≤ 5 MB), `GET/PATCH settings/`. (No billing
endpoint — the billing app was deleted 23 Nov 2026.)
Admin: `GET/PATCH /admin/users/`, `GET /admin/analytics/`,
`GET /admin/logs/`, `GET/PATCH /admin/settings/`,
`GET /admin/roadmaps/`, `POST /admin/roadmaps/upload/`,
`GET/PATCH/DELETE /admin/roadmaps/<key>/`,
`GET/POST /admin/llm-providers/`, `POST /admin/llm-providers/<id>/test/`,
`GET /admin/llm-catalog/`, `GET/PATCH /admin/llm-settings/`
(all admin-only).

## Management commands

- `python manage.py seed_demo` — admin + ayesha + 12-week Frontend roadmap.
- `python manage.py simulate_days <username> <days>` — move Pending
  tasks and `last_active_at` back by N days.
- Reports are on demand, not scheduled (Nov 2026): the Dashboard's
  "Request report" button posts to `POST /reports/request/`; the
  old `run_scheduler` command and the `report_time` setting are
  deleted.

## Notes

- `POST /chat/` has a keyword fallback if the agents module ever fails
  to import, and never crashes.
- `agents/roadmap_engine.py` (`build_roadmap`) raises a plain-English
  ValueError when a build cannot be made; the view turns it into a 400.
- `POST /reports/generate/` uses the basic numbers-only fallback in
  `reports/views.py` if `reports/services.py` ever fails.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest tests/ -v
```

Last recorded full run: **504 passed, 0 failed** (24 Nov 2026, rework commit). Re-run before quoting a number.

Covers: register side-effects (no goal, no demo content), login+PIN
flow, PIN set-pin (exactly 6 digits), PIN lockout after 5 wrong tries,
cross-user 404, chat ROADMAP intent building a roadmap synchronously,
and /billing/ + /jobs/ returning 404.
