# Hunar Phase 3 — Verification (real runs, 20 Nov 2026)

Everything below was run by the Phase 3 coordinator after the three
builders finished, on this machine, with NO API key, NO Redis and NO
Postgres (SQLite default, SmartLocal engine). The backend server was
stopped again afterwards.

## 1. Tests — 50 passed

```bash
cd ~/workspace/hunar/backend && ~/workspace/hunar/.venv/bin/python -m pytest tests/ -q
# ..................................................  [100%]
# 50 passed in 24.06s
```

(Run three times during integration: 50 passed each time, including
after the two coordinator fixes below.)

## 2. Migrations + system check + seed

```bash
../.venv/bin/python manage.py migrate
# Running migrations: No migrations to apply.
../.venv/bin/python manage.py check
# System check identified no issues (0 silenced).
../.venv/bin/python manage.py seed_demo
# admin: reset
# ayesha: reset
# Demo data ready: admin/admin123 PIN [credential:9b7b8c2e-ee99-4cf5-bada-6f8397ea8f2f], ayesha/demo1234 PIN [credential:e23862ae-36d6-4bf2-a57a-a1d60440c89e]
```

## 3. Backend starts, health works

```bash
../.venv/bin/python manage.py runserver 127.0.0.1:8000
curl -s http://127.0.0.1:8000/api/v1/health/
# {"status":"ok"}
```

## 4. Login + PIN (locked flow included)

```bash
POST /api/v1/auth/login/  {username: ayesha, password: demo1234}  -> 200, refresh + access
POST /api/v1/auth/refresh/                                        -> locked access token
GET  /api/v1/profile/  (locked token)                             -> 403  {"detail": "PIN unlock required."}
POST /api/v1/pin/verify/  {pin: [credential:0a58a4cc-6616-4bc1-aed5-ee66c2617aa7]} (locked token)            -> 200, new unlocked access
GET  /api/v1/profile/  (unlocked token)                           -> 200  full_name "Ayesha", goal "Frontend Developer"
POST /api/v1/pin/verify/  {pin: [credential:4bc4754e-a461-4707-918c-16495925121f]}                          -> 400  "Wrong PIN."
```

## 5. Chat replies

```bash
POST /api/v1/chat/  "What is my plan for today?"
# 201  intent TASKS
# reply: "Today's tasks:\n- HTML Basics (60 min, to do) ..."
POST /api/v1/chat/  "Make my roadmap to become a backend developer in 8 weeks"
# 201  intent ROADMAP, job_id 5
# reply: "On it! I am building your 8-week Backend Developer roadmap..."
# job polled: done 100%
GET  /api/v1/roadmaps/active/
# 200  "Backend Developer Roadmap", total_weeks 8, version 2, 5 milestones
# sources: {"roadmap_sh": "https://roadmap.sh/frontend", "job_posts_counted": 120,
#           "youtube_channels": ["freeCodeCamp.org", "Traversy Media", ...], ...}
```

## 6. Roadmap via API + versions archive correctly

```bash
POST /api/v1/roadmaps/  {goal: "Data Analyst", weeks: 6, daily_minutes: 60}  -> 201 {job_id: 6}
# job done; GET /api/v1/roadmaps/active/ -> "Data Analyst Roadmap", 6 weeks, version 3
GET  /api/v1/roadmaps/
# [("Data Analyst Roadmap", 3, Active), ("Backend Developer Roadmap", 2, Archived),
#  ("Frontend Developer", 1, Archived)]
```

## 7. Tasks list + complete

```bash
GET  /api/v1/tasks/   -> 200, 6 tasks; first: "HTML structure and semantic tags", Pending
POST /api/v1/tasks/<id>/complete/  {method: "Calendar"}  -> 200, status Done
```

## 8. Report generation + progress

```bash
POST /api/v1/reports/generate/  -> 201  report_date 2026-11-20, assigned 1, completed 0, summary_type Basic
GET  /api/v1/progress/           -> 200  roadmap_percent 16.7, streak 1, completion_rate_7d 16.7
```

## 9. Missed-day check-in (after simulate_days)

```bash
../.venv/bin/python manage.py simulate_days ayesha 3
# Moved 8 pending task(s) for ayesha back by 3 day(s).
GET  /api/v1/checkin/pending/
# 200  [(1, '2026-11-17', '2026-11-18', ['Carry over 2 missed task(s) to today, or assign them again as fresh tasks.'])]
GET  /api/v1/checkin/pending/   (second call)  -> 200, still 1 (no duplicate)
POST /api/v1/checkin/1/resolve/  {reason: "Busy at work", choice: "CarryOver"}  -> 200, status Done
GET  /api/v1/checkin/pending/   -> 200, 0 pending
```

## 10. Cross-user isolation + admin page

```bash
PATCH /api/v1/tasks/<ayesha-task-id>/  as admin  -> 404 (as required)
GET  http://127.0.0.1:8000/admin/login/?next=/admin/  -> 200 (Django admin login page)
```

## 11. Frontend

```bash
cd ~/workspace/hunar/frontend && npm run build
# vite v8.3.8 building... ✓ 94 modules transformed.
# dist/assets/index-DD5at-4d.js  366.50 kB │ gzip: 115.14 kB
# ✓ built in 667ms
npx vite preview --port 5173 --host 127.0.0.1
curl http://127.0.0.1:5173/  -> 200, <title>Hunar — Multi-Agent Career Coach</title>
```

Note: `vite preview` without `--host 127.0.0.1` listened on localhost
in a way `curl http://127.0.0.1:5173/` could not reach (returned 000)
while the log said it was listening; with `--host 127.0.0.1` it
served 200. The production build itself is fine; use `npm run dev`
for normal development.

## Fixes the coordinator made during integration (all re-verified above)

1. **Chat roadmap ignored goal/weeks.** `agents/roadmap.py` parsed
   "backend developer in 8 weeks" but never passed it to the Job, so
   the engine silently built the profile goal (Frontend, 12 weeks).
   Fix: stash `goal=…|weeks=…` on the Job's `current_step` at creation
   (`jobs/runner._parse_job_params` reads it). Re-test §5/§6 proves
   Backend 8 weeks and Data Analyst 6 weeks now build correctly.
2. **Check-in was never created.** `GET /checkin/pending/` only listed
   existing CheckIns, so after `simulate_days` it returned `[]`
   forever. Fix: `tasks/views.py` now creates one check-in from
   Pending tasks dated before today (max one pending). Re-test §9.
3. **Weak-performance was never called.** `evaluate_performance`
   existed but nothing invoked it. Fix: it is now called (guarded,
   never breaks the response) after every report generation
   (`reports/views.py`) and every check-in resolve (`tasks/views.py`).
   The rule itself is covered by tests (weak → replan, cooldown,
   strong/no-task negatives).

## Deliberately left out / needs a real key or service to be production-grade

- No real LLM: SmartLocal answers from curated templates. Set
  `GEMINI_API_KEY` or `GROQ_API_KEY` in `backend/.env` for live LLM
  replies; `LANGSMITH_API_KEY` for tracing. Never tested here (no key).
- Thread Jobs, not Celery/Redis; SQLite, not Postgres
  (`DATABASE_URL` switches it). Both are documented swaps.
- No Stripe billing — Subscription model + plan fields exist; live
  payments are Phase 10.
- `Job` has no `params` JSON field — goal/weeks travel in
  `current_step` (see README / CODE_GUIDE). Works, but inelegant.
- Frontend was verified by production build + preview serving the
  page; no click-through test against the live backend was run in
  this session (the pages are wired to the exact CONTRACT §3 API
  and tolerate paginated-or-array responses).

---

## 12. LLM Provider Manager — verified 20 Nov 2026 (new)

All runs below were done by the builder on this machine, no real
provider key. Fake keys (`gsk_testkey...`) were used for the API
checks and deleted from the dev database afterwards.

### 12.1 Tests — 64 passed (50 old + 14 new)

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest tests/ -q
# ................................................................  [100%]
# 64 passed in 36.27s
```

New tests (`tests/test_llm_providers.py`, 14): catalog has >=4
providers each with a recommended reasoning + general model; two
configs of the same provider work; non-admin gets 403 and keys are
masked in every response; router failover (fake 429 on config 1 ->
config 2 answers, usage counted, AgentLog failover row written);
reasoning/general resolve to different configs; Test button with a
bad-format key fails as "format-only" without touching the network.

### 12.2 Live server — admin login + catalog + two Groq configs

```bash
../.venv/bin/python manage.py runserver 127.0.0.1:8002
curl -s http://127.0.0.1:8002/api/v1/health/   # {"status":"ok"}
# admin login -> 200, access token (len 249)
curl -s /api/v1/admin/llm-catalog/ -H "Authorization: Bearer $TOKEN"
# providers: ['groq', 'gemini', 'openai', 'anthropic']
# groq models: ['openai/gpt-oss-120b', 'openai/gpt-oss-20b',
#   'llama-3.3-70b-versatile', 'llama-3.1-8b-instant',
#   'meta-llama/llama-4-maverick-17b-128e-instruct']
POST /api/v1/admin/llm-providers/ {"label":"Groq main","provider":"groq",
  "api_key":"gsk_testkey[credential:af1db3d8-6f88-4d92-ae73-c57e411282cf]78","priority":1,
  "reasoning_model":"openai/gpt-oss-120b","general_model":"openai/gpt-oss-20b"}
# -> 201 {"id":1, "masked_key":"gsk_...5678", "last_test_status":"never", ...}
POST /api/v1/admin/llm-providers/ {"label":"Groq backup","provider":"groq",
  "api_key":"gsk_backupkey87[credential:01f93cf9-b6b7-4d73-821b-97cf3b65a864]","priority":2}
# -> 201 {"id":2, "masked_key":"gsk_...4321", ...}
GET  /api/v1/admin/llm-providers/
# list: [('Groq main', 'gsk_...5678'), ('Groq backup', 'gsk_...4321')]
POST /api/v1/admin/llm-providers/ {"label":"Bad","provider":"groq","api_key":"sk-nope"}
# -> 400 (key format rejected)
```

### 12.3 Test button, permissions, settings, chat still works

```bash
POST /api/v1/admin/llm-providers/1/test/   (fake Groq key, live call)
# -> {"status":"failed", "checked":"live",
#     "detail":"The read operation timed out"}
# Honest failure: the sandbox's outbound call to api.groq.com timed
# out (15s). No real key was available here, so a successful live
# provider call is NOT verified — the admin must test with a real key
# on their own machine. The failover/test logic itself is covered by
# the fake-HTTP unit tests in §12.1.
GET /api/v1/admin/llm-catalog/  as ayesha (non-admin)  -> 403
PATCH /api/v1/admin/llm-settings/
  {"default_reasoning_config":1,"default_general_config":2,"auto_failover":true}
# -> 200, picks saved
POST /api/v1/chat/  as ayesha "What is my plan for today?"
# -> 201 {"reply":"Today's tasks:\n- HTML Basics (60 min, to do)", ...}
# (SmartLocal still answers when no real provider key works.)
# Cleanup: the two fake-key Groq configs were deleted from db.sqlite3.
```

### 12.4 Frontend build

```bash
cd ~/workspace/hunar/frontend && npm run build
# ✓ built in 686ms — dist/assets/index-CFozV6hY.js 379.12 kB
```

The new "LLM Providers" page (sidebar, admin only) was built with
the rest of the app; no live click-through of it was run in this
session — the parent agent does the live-link check with a real key.

### 12.5 Catalog note (checked against provider docs, Nov 2026)

The recommended models differ from the first draft where providers
retired them: Groq retired llama-3.3-70b-versatile / llama-3.1-8b-instant
(Aug 2026) — recommended are now openai/gpt-oss-120b (reasoning) and
openai/gpt-oss-20b (general); Google stopped giving gemini-2.5-flash to
new users — recommended general is gemini-3.5-flash (reasoning stays
gemini-2.5-pro); OpenAI recommended is GPT-5 / GPT-5 mini (gpt-4o kept
as an option); Claude recommended is Sonnet 4.5 / Haiku 4.5. Retired
names stay listed, marked as such, so old configs still display.

## 13. Phase 4 — customisation upgrade (e4104ef) + detail upgrade (d6b0c99), 20 Nov 2026

e4104ef: fixed bottom composer, tasks follow the roadmap, 7-day task
strip, researched Milestone Details, skills-first Detailed / 80-20 /
Custom roadmaps (134 tests at that commit, per the side chat).
d6b0c99: clean composer (chip row removed, + opens the file picker
directly), bold milestone headings, no model names in user-facing
output, Milestone Details rebuilt as main topics with ALL sub-topics
in order under each topic (videos/docs only as supporting material).

Independent re-run by proactivity research, 20 Nov 2026 ~19:47 PKT:

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest -q
# 137 passed in 97.76s
cd ~/workspace/hunar/frontend && npm run build
# ✓ built in 666ms
```

No job-timeout flakes on this run (an earlier full-suite run had
intermittent thread/SQLite flakes under load; the suite passes on
re-run). `git log` confirms HEAD is d6b0c99 with a clean tree and
still NO remote configured — nothing pushed yet.

No-model-names check (same run): "Answered by" / "Researched for you
by" appear nowhere in user-facing rendering (frontend/src, backend
views). They survive only in `backend/agents/llm.py` docstrings
(lines 11, 254) and in a test asserting their absence from output.
Note: those docstrings still describe the chat card showing
"Answered by …" — stale wording; the code no longer displays it.
`ask_llm_with_source` still returns provider/model/label, for admin
logs only.

Honest limit (unchanged): the detailed guides were verified with a
faked provider reply, so whether a live model reliably returns
topics × sub-topics is still to be proven with the user's real key
in the real app. The user was asked to open any milestone's Details
and check whether the sub-topics actually cover what must be learned.

GitHub push still blocked on the user confirming the Muse GitHub App
install with All repositories access (see §12 / memory 2026-11-20).

---

# SRS v1.1 alignment — Verification (21 Nov 2026, coordinator re-run)

The fixed SRS is `~/workspace/your_files/hunar-srs/Hunar_SRS_v1.1_Fixed.docx`.
The system was changed to match it, then verified by the coordinator
(not just by the builders). Baseline before this work: 137 tests.

## 1. Tests — 174 passed, 0 failed

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest tests/ -q
# 174 passed in 466.76s (0:07:46)
# (slow under CPU throttling; an earlier full run took ~140s)
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest tests/test_srs_v11.py -q
# 36 passed in 171.04s   (the 36 new SRS v1.1 tests, fixes 1-8;
#                        run AFTER the coordinator's "Important 80/20" style fix, see §6)
../.venv/bin/python manage.py check && ../.venv/bin/python manage.py makemigrations --check --dry-run
# System check identified no issues (0 silenced); No changes detected.
```

New tests live in `backend/tests/test_srs_v11.py` (36 tests).

## 2. Frontend build — passes

```bash
cd ~/workspace/hunar/frontend && npm run build
# vite v8.3.8 building... ✓ 96 modules transformed.
# dist/assets/index-Zjq3o2iO.js 428.68 kB │ gzip: 129.30 kB
# ✓ built in 1.34s
```

## 3. Live checks (coordinator, server on 127.0.0.1:8000, no LLM key — SmartLocal only)

```bash
curl -s http://127.0.0.1:8000/api/v1/health/   # {"status":"ok"}
# Login ayesha/demo1234 -> 200, PIN [credential:d2340580-7b0c-4d28-8118-2b791fe39a13] unlock -> 200
# GET /settings/ -> daily_minutes=60, report_time=23:00:00 (SRS defaults)
# Chat "I want a roadmap to become a data analyst" -> intent ROADMAP,
#   asks minutes, then style; answering "Important 80/20" starts the
#   build (job done), active roadmap: Frontend Developer Roadmap,
#   total_days=84, style=80_20, version=3
# POST /tasks/ {title, date=today, minutes=30} -> 201 id 104 Pending
# PATCH /tasks/104/ {status: Dismissed} -> 200 Dismissed
# DELETE /tasks/104/ -> 204
# POST /roadmaps/upload/ (.txt, 2 milestones as written) -> 201,
#   roadmap source=Uploaded, total_days=18, 3 recommendations;
#   first: "Your roadmap does not cover 'Spreadsheets and data basics'..."
#   POST /roadmaps/17/recommendations/ {index: 0, accept: false} -> 200, rejected, not applied
# PATCH /roadmaps/<id>/ {title} -> 200, new version, change_reason="User Request"
# Admin admin/admin123 + PIN: GET /admin/users/ -> 200 (2 users);
#   GET /admin/analytics/?days=30 -> 200 {users:2, tasks_assigned:2,
#   tasks_completed:0, reports_created:1, agent_calls:48, failed_llm_calls:0};
#   GET /admin/logs/ -> 200; GET /admin/settings/ -> 200
#   {weak_threshold:50, weak_window_days:3, default_report_time:"23:00",
#    default_daily_minutes:60}; GET /admin/llm-providers/ -> 200 []
# Non-admin GET /admin/users/ -> 403
```

Dev DB was reset afterwards (`python manage.py seed_demo` — admin/ayesha
reset) and the server stopped.

## 4. What changed, per SRS fix

1. **LangGraph + Postgres memory** — `backend/agents/graph.py` is a real
   LangGraph `StateGraph` (supervisor -> portfolio / roadmap / tracker /
   settings -> respond). `_get_checkpointer()` uses `PostgresSaver` when
   `DATABASE_URL` is a Postgres URL, else SQLite/in-memory, else plain
   functions — never crashes. Pinned: langgraph 1.2.24,
   langgraph-checkpoint-postgres 3.2.1, langgraph-checkpoint-sqlite 3.1.3,
   psycopg 3.3.9. `docker-compose.yml` ships postgres:16.
   Postgres proof (builder, embedded PostgreSQL 16.2): checkpointer
   returned `PostgresSaver`, `checkpoints` / `checkpoint_writes` /
   `checkpoint_blobs` tables created, 2 chat turns wrote 4 checkpoint
   rows and 17 writes.
2. **Defaults** — daily_minutes 120 -> 60 (model + migration + seed +
   tests); report time verified 23:00, user-changeable.
3. **Days, never weeks** — `Roadmap.total_weeks` -> `total_days`
   (default 84), `PendingRoadmapRequest.weeks` -> `duration_days`;
   migration converts weeks * 7. Legacy `weeks` in the create-roadmap
   API is still accepted and converted (days = weeks * 7).
4. **Provider failover** — verified only, not rebuilt: multiple configs,
   separate reasoning/general models, encrypted keys, priority order,
   429 failover in `agents/llm.py`, offline fallback. Tests pass.
5. **Subscription** — billing app untouched, Subscription model dormant:
   no user-facing UI, no enforcement, no wording. **Known remaining
   SRS-vs-code difference, for the user to decide (delete vs keep
   dormant).**
6. **Roadmap style flow** — chat asks skills -> minutes -> style
   (Detailed / Important 80/20 / Custom); Custom asks for a
   description, stored as `custom_style_description`; replans keep the
   style. Roadmaps stay sourced (roadmap.sh, official docs,
   professional videos) with sources shown.
7. **Tasks + upload + manual edit** — task status only Pending / Done /
   Dismissed (migration maps Declined/Missed -> Dismissed, CarriedOver
   -> a new Pending task); DELETE `/tasks/<id>/`; POST
   `/roadmaps/upload/` (PDF/.txt, 5 MB) builds the roadmap exactly as
   written (source Uploaded) plus recommendations applied only on
   accept; PATCH roadmap/milestone saves a new version (User Request).
   Chat roadmap edits work (supervisor checks for a roadmap edit
   before intent routing).
8. **Custom Admin Dashboard** — new `backend/admin_dashboard/` under
   `/api/v1/admin/`: real users list/search/filter + deactivate /
   reactivate / delete (self-action -> 403), analytics totals +
   per-day data, Agent Log filtering, system settings (validated).
   Frontend tabs: Overview | Users | Analytics | Agent Logs |
   LLM Providers | System Settings — all real pages, not Django-admin
   links. LLM Providers stays a tab, never a top-level nav entry.
   Django admin stays only as a superuser fallback.

## 5. What is still unproven (who must prove it)

- **docker-compose.yml was never run** — no Docker in this sandbox.
  The Postgres proof used embedded PostgreSQL instead. Someone with
  Docker must run `docker compose up -d` once and confirm the app
  connects with `DATABASE_URL=postgresql://hunar:hunar-dev-only@localhost:5432/hunar`.
- **Live LLM provider failover with a real key** — only faked-provider
  tests. The user must test with a real key (e.g. set a low quota /
  bad key on one config and watch it fail over to the next).
- **Detailed milestone guides with a live model** — pre-existing limit:
  only faked provider replies so far.
- **Live browser check of the new frontend** (admin tabs, upload card,
  inline editing) — the frontend was verified by build only; the
  backend endpoints it calls were verified live by curl above, but no
  one has clicked through them in a browser yet. The user should open
  the app and try: Admin Dashboard tabs, upload a custom roadmap,
  edit a milestone inline.

## 6. Known quirks found during verification (not blockers)

- **Coordinator fix (this run):** the chat "Important 80/20" button
  sent text the backend style map did not recognise, so tapping it
  would have re-asked the style question. Fixed in
  `backend/agents/roadmap.py` (`"important 80/20"` added to
  `_STYLE_BY_LABEL`); proven live in §3 and by the 36-test re-run.
- **Keep-both vs "one Active roadmap":** SRS §3.3.1 says one Active
  roadmap per user, but the keep-both design (since Phase 4) leaves
  two Active rows and `active_roadmap()` picks the newest; "Set
  active" (`POST /roadmaps/<id>/activate/`) switches between them.
  This is the intended keep-both behaviour, documented in
  `agents/tools.py:save_roadmap`, but the SRS wording is in tension
  with it — flag for the next SRS pass.
- One builder note, unexplained: an early Postgres script that called
  `_get_checkpointer()` explicitly before `run_chat` counted 0
  checkpoint rows; the two clean runs (direct graph invoke and the
  production `run_chat` path) both wrote 4 rows / 17 writes. In
  production the function is called exactly once (inside the cached
  `_get_graph()`), so this is not a product-path concern.
- The known intermittent SQLite-lock flake did not appear in the
  final full run (174 passed).

## Roadmap-solid verification — 22 Nov 2026 (uncommitted work, commit 1815c9f + changes)
Checked by hand, no fixes made to code or tests. Servers were already
running (backend :8000, frontend :5173); no restart was needed — the new
endpoints answered and migration 0005_roadmap_build_mode was already
applied. Note: the PIN endpoint is `/api/v1/pin/verify/`, not
`/api/v1/auth/pin/verify/`.

### git status (what changed)
22 tracked files modified + 5 new files: `backend/roadmaps/migrations/0005_roadmap_build_mode.py`,
`backend/tests/test_roadmap_solid.py`, `frontend/src/pages/RoadmapGraph.jsx`,
`frontend/src/pages/StandardsLibrary.jsx`, `frontend/src/pages/TopicPanel.jsx`.
Modified: agents graph/roadmap/roadmap_engine/tools, jobs runner, roadmaps
models/serializers/urls/versions/views, 9 test files, frontend index.css,
Chat.jsx, Roadmap.jsx. 1230 insertions, 228 deletions. Nothing committed.

### Full pytest suite
Command: `cd backend && ../.venv/bin/python -m pytest -q`
Result: **194 passed, 3 failed in 179.03s** (matches the claim exactly).
Failures, all three:
- `tests/test_agents.py::TestRunChat::test_tasks_chat_lists_today` —
  reply was "You have no tasks for today yet. Build your roadmap
  first…", assert 'HTML structure' in reply failed.
- `tests/test_e2e_walkthrough.py::TestEndToEndWalkthrough::test_full_walkthrough` —
  step 6 "Tasks for today", `GET /api/v1/tasks/?from=TODAY&to=TODAY`
  returned `[]`, `assert len(resp.data) >= 1` failed (line 143).
- `tests/test_roadmap_customisation.py::TestTasksFollowRoadmapAndWeek::test_build_then_replace_then_replan_refresh_today` —
  `AssertionError: today has no tasks after the build`.

### Sunday-failure claim: HOLDS
Today is Sunday 22 Nov 2026 (`TZ=Asia/Karachi date` → "Sunday
2026-11-22"). All three failures are the same thing: "today has no
tasks". Mechanism, read in the code (not guessed): `tasks/services.py`
skips non-working days when laying out tasks, and the default working
days are Mon–Sat (`profiles/models.py`: "Fill the default Mon-Sat
working days"). Live proof from check (b): the new roadmap's first
task is dated Monday 2026-11-23 — no task falls on Sunday 22 Nov.
`git diff` on the three test files contains none of the three failing
test bodies (only the shared `drive_roadmap_setup` helper and earlier
steps, updated for the new mode question). No test assertion was
changed by me. These 3 should pass on Monday.

### Frontend build
Command: `cd frontend && npm run build`
Result: pass — `✓ 99 modules transformed`, `✓ built in 1.30s`,
`dist/assets/index-DOiUTTAv.js 441.24 kB`.

### Live checks (demo user ayesha/demo1234, PIN [credential:48978639-c02e-4099-8f24-75294ff28dd1])
Login `POST /api/v1/auth/login/` → access token (unlocked: true);
PIN `POST /api/v1/pin/verify/` `{"pin":"[credential:40cf74d6-68a2-4e84-9138-7ba273568181]"}` → new unlocked token.
(a) `GET /api/v1/roadmaps/standard/` → 9 standards, topic counts match
the claim exactly: frontend 28, backend 24, data_analyst 16, ui_ux 17,
devops 18, ai_engineer 20, ml_engineer 18, data_science 17,
cyber_security 18. Video URLs: 9 items carry one, but only 5 distinct
URLs (`pQN-pnXPaVg`, `PkZNo7MFNFg`, `SWYqp7iY_Tc`, `bMknfKXIFA8`,
`rfscVS0vtbw` — the Python one is reused in 4 templates, the Git one
in 2). "5 real YouTube URLs" means 5 distinct URLs, not 5 items.
(b) Standard build: `POST /api/v1/roadmaps/ {"goal":"Frontend
Developer","build_mode":"standard","standard_key":"frontend"}` →
`{"job_id": 11}`; job 11 done at first poll, `result_id: 23`. Active
roadmap 23: build_mode standard, standard_key frontend, total_days 84,
7 milestones, 28 topics. Old roadmap 22 archived (version 3 now).
(c) Customised build, driven through chat: "build me a backend
developer roadmap" → mode question, options ["Industry Standard",
"Customised"]; "Customised" → style question (skills came from the
profile, no skills question asked); "Detailed" → keep-both/replace
confirmation ("You already have an active roadmap — Frontend Developer
Roadmap (84 days)…"); "Replace old roadmap" → job 12, done, result 24.
Active roadmap 24: Backend Developer Roadmap, build_mode customised,
standard_key 'backend', total_days 84, style detailed, 7 milestones,
24 topics, sources roadmap.sh/backend. The flow works end to end.
(d) Topic endpoint: `GET /api/v1/roadmaps/23/milestones/84/topics/0/`
("How the internet works") → video_url null (no verified video — the
panel shows a YouTube search link instead), doc MDN "How does the
Internet work", sub-topics [Networks, Servers, "What happens when you
type a web address", "Press Enter"], practice, status Learning, tasks
138 (2026-11-23) + 139 (2026-11-24) Pending. A topic WITH a real video:
`GET /api/v1/roadmaps/24/milestones/92/topics/0/` ("Python basics:
values and control flow") → video.url
`https://www.youtube.com/watch?v=rfscVS0vtbw`, channel freeCodeCamp.org.
(e) Status toggle: `POST .../topics/0/status/ {"status":"Done"}` on
roadmap 23 → status Done, both tasks Done, roadmap_percent 0.0 →
22.2, milestone "How the internet works" 22.2%. Restored with
`{"status":"Learning"}` → status Learning, tasks back to Pending,
roadmap_percent back to 0.0. Demo DB left clean on this point.
(f) AI Tutor: FAILED (real bug, see below). `POST /api/v1/chat/`
`{"text": "About the topic 'How the internet works' in my Frontend
Developer roadmap: explain DNS in simple words"}` returned intent
ROADMAP with the mode question ("Do you want the Industry Standard
roadmap or a Customised one?"), options ["Industry Standard",
"Customised"] — no DNS answer at all. This is exactly the text
`TopicPanel.jsx` sends (line 63), so the panel's tutor chat cannot
work as built. Root cause, read in code: `agents/supervisor.py`
`classify_intent` maps any text containing "roadmap" to ROADMAP, and
`agents/graph.py` only asks the LLM classifier when the keyword
intent is GENERAL (or PROFILE + become/learn) — a message with the
word "roadmap" never reaches the LLM, live key or not. No LLM
provider is configured in this demo DB (`LLMProviderConfig` empty),
so this was an offline/SmartLocal run anyway — but the misroute is
keyword-based and would happen with a live key too. Side effect: the
tutor question created PendingRoadmapRequest id 1 (goal Frontend
Developer); I deleted that leftover request before check (c) so the
customised drive started clean — no user data was touched.

### Frontend against the backend
`curl 127.0.0.1:5173/` → 200, `/roadmap` → 200. Built bundle
`dist/assets/index-DOiUTTAv.js` contains "Industry Standard" and
"roadmaps/standard" (component names are minified away, as expected).
Source confirms: `Roadmap.jsx` imports RoadmapGraph, TopicPanel,
StandardsLibrary; Timeline/Graph toggle buttons; `RoadmapGraph.jsx`
renders milestone columns left-to-right with SVG connectors;
`TopicPanel.jsx` embeds YouTube only for a real URL
(`youtubeEmbedUrl`, 11-char video id) else a search link;
`StandardsLibrary.jsx` fetches `GET /roadmaps/standard/`.
NOT proven (no live browser in this check): real YouTube embed
playback, panel layout on screen, Graph rendering by eye.

### SRS v1.2 draft
`~/workspace/your_files/hunar-srs/Hunar_SRS_v1.2_Draft.docx` exists
(2,490,672 bytes, 22 Nov 2026). python-docx is not installed in the
project venv, so I checked the raw `word/document.xml` text instead:
title reads "Version 1.2 — 22 November 2026", version history lists
"1.2 — 22 November 2026", and "subscription" appears 0 times in the
whole document. v1.1 file untouched. Not edited.

### Small wart noticed (not fixed)
In the customised backend roadmap, the "Python basics" item carries
"(Revision — you already know this.)" in its description, and the same
note leaked into the last sub-topic string ("Functions. (Revision —
you already know this.)"). Cosmetic only.

### Demo DB end state
Active roadmap: id 24, customised Backend Developer, 84 days.
Roadmaps 23 (standard Frontend) and 22 archived; 21 archived. Topic
"How the internet works" restored to Learning, its tasks Pending,
roadmap_percent 0.0. No leftover pending roadmap request.

### Still unproven
- AI Tutor chat (FAILED above — needs a backend fix first, then a
  re-check; a live LLM key will not fix it on its own).
- Real YouTube embed playback + panel/Graph layout in a live browser.
- Live-LLM topic videos / detailed guides with a real key; live LLM
  failover between providers (no provider is configured here).
- docker-compose run (no Docker in this sandbox).
- The 3 Sunday-only test failures re-running green on Monday.

## Fix after verification (22 Nov 2026, same day)

Verification found the AI Tutor question was misrouted to the roadmap
builder (any text containing "roadmap" became ROADMAP intent). Fixed in
`backend/agents/supervisor.py`: a message starting with "About the
topic '" is now a topic-tutor question (GENERAL) before the "roadmap"
keyword is checked. TopicPanel message format unchanged. The revision
note leak (Bug 2 above) was also fixed: the note stays on the item
description only, stripped from sub-topics (`roadmap_engine.py`).

Live re-check (ayesha, no LLM key): tutor question
"About the topic 'How the internet works' ... explain DNS in simple
words" -> intent GENERAL, job_id null, no mode question, no roadmap
build. Plain "make me a roadmap to become a backend developer" ->
intent ROADMAP with options ["Industry Standard", "Customised"].
Full pytest after the fix: 198 passed, 3 failed (same 3 Sunday-only
"today has tasks" failures; verified pre-existing by re-running with
the fix stashed). Frontend build still passes.

Honest limit: with no LLM key the tutor reply is the offline canned
GENERAL fallback ("You are learning Backend Developer Roadmap...") —
it does NOT explain DNS. A real tutor answer needs a live provider
key. Known side effect, not fixed: run_chat extracts profile fields
from every message, so the tutor question mentioning "Frontend
Developer" overwrote ayesha's goal (restored afterwards); a follow-up
should skip profile extraction for tutor-prefixed messages.

---

## 10. Dark-design restyle (22 Nov 2026) — look only, no API change

Design source: the user-uploaded prototype
`~/workspace/user/files/hunar_ai_multi_agent_career_coach_ui_ux.html`
(135 KB, Tailwind CDN + Lucide + Google Fonts in the prototype).
Only its LOOK was copied. Implementation: hand-written CSS in
`frontend/src/index.css` (exact tokens as CSS variables), NOT Tailwind —
the frontend had no Tailwind and every page already used named CSS
classes, so a Tailwind install + full className rewrite was high churn
for zero user-visible gain. No CDN scripts at runtime; Plus Jakarta
Sans via a `<link>` in `frontend/index.html`; no new dependency.

### Frontend build — passes

```bash
cd ~/workspace/hunar/frontend && npm run build
# vite v8.3.8 building client environment...
# dist/index.html 0.76 kB, dist/assets/index-*.css 45.30 kB,
# dist/assets/index-*.js 444.44 kB — built in 568ms
```

Built CSS verified to contain the tokens (`#070c14` x10, `#0a1220` x5,
`#0f1a2e` x9, `#10b981` x34, "Plus Jakarta Sans"), and the running Vite
dev server (127.0.0.1:5173) serves the new CSS.

### Full backend pytest — 199 passed, 3 failed (same 3 Sunday-only)

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest tests/ -q
# 3 failed, 199 passed in 164.82s
# FAILED tests/test_agents.py::TestRunChat::test_tasks_chat_lists_today
# FAILED tests/test_e2e_walkthrough.py::TestEndToEndWalkthrough::test_full_walkthrough
# FAILED tests/test_roadmap_customisation.py::TestTasksFollowRoadmapAndWeek::test_build_then_replace_then_replan_refresh_today
```

These are exactly the 3 Sunday-only failures recorded in §9 above
(working days are Mon–Sat, so no tasks fall on Sunday 22 Nov 2026 —
e.g. "today has no tasks after the build"). NOT fixed, NOT touched:
they should pass on Monday. Total went 201 -> 202 because the
uncommitted tutor-fix work (not this restyle) added one regression
test, which passed. No backend file was touched by this restyle.

### Live API checks — ayesha (PIN [credential:df95c202-d36e-434e-a24e-d97faba92604]), real data, 22 Nov 2026

Login + refresh + PIN verify all 200. Profile: Ayesha, goal Backend
Developer. Roadmaps: 4 (1 Active — Backend Developer Roadmap, 7
milestones, 84 days). Tasks today (Sunday): 0 — expected, Sunday is
not a working day. Week strip: 7 days. Progress: roadmap 0.0%,
streak 0, per_day 7, per_milestone 7. Reports: 1. Standards library:
9 standards. Chat history: 46 messages. Settings: 60 min, report
23:00. `POST /chat/` "What should I do today?" answered with real
data ("You have no tasks for today yet…"). Admin as ayesha: 403.
Admin login: 2 users, 0 provider configs, analytics totals live
(users 2, reports 1, agent_calls 80, failed LLM calls 0). Check-in
pending: 0 (so the modal could not be exercised live — its JSX and
CSS changed only in look, same endpoint and payload).

### Live-check limits (honest)

No page was rendered in a live browser: this agent cannot drive a
browser. What was proven: the production build compiles, the dev
server serves the new CSS/HTML, and every page's data endpoints
answer with real data. What was NOT proven: the actual look of any
screen — the rail, the auth gateway, the chat bubbles, the dark
roadmap/graph/topic panel, the admin tabs — as rendered pixels.
The user must open the app on his laptop and look at every page
(Login, PIN, Chat, Today, Roadmap timeline + graph + topic panel,
Dashboard, Progress, Reports, Settings, Admin Dashboard, check-in
when one is pending). Also unproven: Plus Jakarta Sans loading when
offline (falls back to system sans), and the PIN keypad / rail
popover interaction by hand.

---

## Frontend wiring — shell to the real backend (23 Nov 2026, frontend worker)

The shell (`HunarCareerCoach.jsx` + `*View.jsx`) is now wired to the
real API. Design unchanged (dark #070C14 / emerald #10B981, slim icon
rail, Tailwind + Lucide via CDN, `HunarCareerCoach.jsx` shell). No
commit, no push. The backend worker was changing the Django backend
in parallel while this ran (Job model deleted, billing app deleted,
sync roadmap builds landed, `/auth/set-pin/` added) — the frontend is
written to that new contract. Servers were NOT restarted and NOT
killed (backend :8000, frontend :5173, both still up at the end).

### What changed

- **Main wiring.** TodayView loads the real 7-day strip
  (`GET /tasks/week/`) + today's real tasks, with real Done/Dismissed
  toggles (PATCH), add / delete / carry-over. RoadmapView is the old
  `Roadmap.jsx` logic ported into the shell (list, active, milestones,
  items, sources via `normalizeSources`, Timeline/Graph toggle,
  topic panel with Done/Learning + video + docs + AI Tutor, standards
  library, Standard vs Customised flow, upload + recommendations,
  inline editing, version history) — with NO job polling: builds are
  synchronous and `POST /roadmaps/` returns the finished roadmap.
  ChatView shows the real history (`GET /chat/messages/`) plus
  confirmation (Keep both / Replace) and options buttons; sending
  still posts to `POST /chat/`, and the only offline fallback is one
  plain "could not reach the server" message. Dashboard / Progress /
  Settings load real profile, progress, tasks, latest report and
  settings (60 min, 23:00, Asia/Karachi). No 'Awais' / 'Staff AI
  Architect' / 'awais@hunar.ai' defaults anywhere — blank when unknown.
- **Fix 1 — auth errors.** `api.js`: ONE shared in-flight refresh
  (parallel 401s wait on the same promise), retry at most once,
  redirect ONCE on 403 / refresh failure / second 401 (PIN screen when
  logged in, login page when not; a locked 403 keeps the locked token
  so `POST /pin/verify/` can use it directly). The workspace renders
  ONLY when unlocked, so a locked session fires no data calls at all.
  The admin check (`GET /admin/llm-settings/`) runs only after a
  successful profile load and at most once per session (outcome cached
  in sessionStorage). Profile/history loads are ref-guarded against
  StrictMode double-mounts.
- **Fix 2 — register asks for PIN, not goal.** Register form is name +
  email + password only (Target Role select removed). After register
  the new `PinSetup.jsx` screen (same 6-box keyboard behaviour as the
  PIN lock screen) calls exactly `POST /api/v1/auth/set-pin/
  {"pin": "[credential:8f7614d5-ee9c-4e9f-97ea-da4eba6ceb7f]"}`. The goal is set later in chat or Settings.
- **Fix 3 — lock icon.** WorkspaceHeader's notification bell is now a
  lock icon: it clears the access token (`lockSession()`, refresh
  token kept) and shows the PIN screen at once.
- **Fix 4 — separate admin.** `/admin` is now `AdminPage.jsx`, a
  separate page outside the shell reusing `AdminDashboard.jsx` /
  `LLMProviders.jsx` (Users, Analytics, Agent Logs, LLM Providers,
  System Settings). The shell has no admin tab; the rail's admin entry
  navigates to `/admin`. `/llm-providers` redirects to
  `/admin?tab=llm-providers`. Non-admins get the API 403 and are sent
  back to chat.
- **Fix 6 — blank real stats.** New users see empty real states
  everywhere (no tasks, no roadmaps, zeros, empty chat). All mock
  content deleted: `DEFAULT_CHATS`, Day 12 / FlashAttention strings,
  fake stats, `hunar_chats` / `hunar_roadmap_data` /
  `hunar_user_profile` / `hunar_authenticated` localStorage. The old
  unrouted pages (`Chat.jsx`, `Today.jsx`, `Roadmap.jsx`,
  `Dashboard.jsx`, `Progress.jsx`, `Reports.jsx`, `Settings.jsx`,
  `Login.jsx`, `Layout.jsx`) and the shell `AdminView.jsx` were moved
  to recoverable trash (restorable, 30 days) — their logic lives in
  the shell now; `RoadmapGraph.jsx`, `TopicPanel.jsx`,
  `StandardsLibrary.jsx`, `AdminDashboard.jsx`, `LLMProviders.jsx`,
  `PinLock.jsx` (now with an `onUnlocked` callback) are reused.
- **Transitional note.** `HunarCareerCoach.jsx` and `RoadmapView.jsx`
  still contain a small non-polling fallback: if a reply carries a
  `job_id` (old backend only), they show a plain "being built — open
  the Roadmap tab" note. No `/jobs/` call and no polling exists
  anywhere in `frontend/src/`.

### Verification (23 Nov 2026, live servers, no API key)

```bash
cd ~/workspace/hunar/frontend && npm run build
# vite v8.3.8 building... ✓ 103 modules transformed.
# dist/assets/index-DQSDZWb7.js  482.82 kB │ gzip: 142.36 kB
# ✓ built in 1.72s
grep -rn "DEFAULT_CHATS\|FlashAttention\|Day 12\|hunar_chats\|hunar_roadmap_data\|hunar_user_profile\|hunar_authenticated\|awais@hunar\|Staff AI Architect\|jobs/\|/billing\|setInterval" frontend/src/
# NONE — and 0 "FlashAttention"/"Day 12" hits in dist/assets/*.js
curl http://127.0.0.1:5173/ /admin /pin  -> 200 each
```

**Fix 1 — 401 storm, proven with the REAL shipped `api.js`** (Node
harness running the actual interceptor code against the live backend,
browser stubs only for `window`/`sessionStorage`/`localStorage`):

```text
login as ayesha: 200
5 parallel GET /profile/ with a bad access token:
  refreshCount: 1, profileAttempts: 10 (5 + 1 retry each),
  redirects: ["/pin"] (exactly one), outcomes: 403 x5 (locked token)
POST /pin/verify/ {"pin":"[credential:4a7f2914-be66-454a-86ea-1e12adbabb86]"}: 200, refreshCount still 1
GET /profile/ after unlock: 200 {"full_name":"Ayesha","goal":"Backend Developer",...}
```

So: ONE refresh for five parallel 401s, retry-once, exactly one
redirect to the PIN screen, and the PIN unlock works with no further
refresh. (An earlier run showed a second refresh because the first
version of the fix cleared the access token on the lock redirect —
PIN verify then had no token and had to refresh; the fix now KEEPS
the locked token for exactly that call.)

**Fix 2 + Fix 6 — new user, API level** (throwaway user `fxcheck23`,
deleted afterwards with `DELETE /admin/users/5/` -> 204, confirmed
gone):

```text
POST /auth/set-pin/ {"pin":"[credential:376470ab-47cd-495b-9c89-57289f607042]"} -> 200 {"detail":"PIN set."}
refresh -> locked token -> POST /pin/verify/ {"pin":"[credential:c9601f20-0f39-46fc-a80f-d9a0adcf38ba]"} -> 200
GET /profile/  -> {"full_name":"Frontend Check","goal":"","skills":[]}
GET /tasks/week/ -> 7 days, every day tasks: []
GET /roadmaps/ -> []   GET /chat/messages/ -> []   GET /reports/ -> []
GET /progress/ -> roadmap_percent 0.0, streak 0, completion_rate_7d 0.0,
  avg_score null, per_milestone []
GET /settings/ -> daily_minutes 60, report_time 23:00:00,
  timezone Asia/Karachi
```

**Main task — ayesha real data, live:**

```text
GET /tasks/?from=2026-11-23&to=2026-11-23 -> 1 task:
  "How the internet works", 2026-11-23, 60 min, Pending
PATCH /tasks/147/ {"status":"Done"} -> 200, then back to Pending -> 200
GET /roadmaps/ -> 4 roadmaps (24 Backend Developer Roadmap, Active)
GET /chat/messages/ -> 48 messages
POST /chat/ "What should I do today?" -> 201
  {"reply":"Today's tasks:\n- How the internet works (60 min, to do)",
   "roadmap":null,"intent":"TASKS","confirmation":null,"options":null}
POST /chat/ "Make my roadmap to become a data analyst in 14 days" -> 201
  {"reply":"Do you want the Industry Standard roadmap or a Customised one?...",
   "roadmap":null,"intent":"ROADMAP",
   "options":["Industry Standard","Customised"]}   (no job_id anywhere)
"Customised" -> skills question (the setup flow works end to end)
POST /roadmaps/ {"goal":"Data Analyst","days":14,...} -> 201, the
  FINISHED roadmap object directly: {"id":25,"title":"Data Analyst
  Roadmap","total_days":14,"version":1,"status":"Active",
  "style":"detailed",...} — sync builds are live on the backend
GET /admin/llm-settings/ as admin -> 200; as ayesha -> 403
```

### Still unproven / blockers (who must prove or fix them)

- **RESOLVED 23 Nov 2026 — register now collects the PIN in the form (user picked option (b)).**
  The register form in `AuthGateway.jsx` gained Set 6-digit PIN +
  Confirm PIN fields (digits only, must match) and sends
  `pin`/`pin2` with the register request, which is exactly what the
  backend already required — so no backend change was needed. The
  separate `PinSetup.jsx` screen and its `pin-setup` auth step were
  deleted (the `POST /auth/set-pin/` endpoint stays, for changing
  the PIN later). After registration the PIN is already set, so the
  user goes straight in when the token is unlocked, or to the PIN
  lock screen otherwise. Verified live below (new user `regpin23`):
  register with pin/pin2 -> 201 with tokens, profile goal `""`, 0
  roadmaps/tasks/messages/reports.
- **No live browser click-through.** This agent cannot drive a
  browser. Proven: build, all API-level flows above, and the
  interceptor logic with the real shipped code. NOT proven by eye:
  the PIN-setup screen, the header lock icon press + unlock, the
  Today/Roadmap/Dashboard/Progress/Settings pages as rendered pixels,
  the separate `/admin` page layout, and the PIN keypad by hand. The
  user (or parent agent with a browser) must open the app on
  `http://127.0.0.1:5173/` and click through: register a new user
  (after the register blocker is fixed) -> PIN setup -> blank pages;
  log in as ayesha -> Today (real task) / Roadmap (real Backend
  roadmap) / Dashboard / Progress; lock via the header icon -> unlock
  with PIN [credential:c6fb2be9-153f-4759-ad45-6cd73d7d46f5]; open `/admin` as admin and as ayesha.
- The chat roadmap flow was driven only to the skills question (the
  full multi-turn build to a finished roadmap was not driven in chat;
  the same build via direct `POST /roadmaps/` returned the finished
  roadmap synchronously — see above).
- Demo data untouched: ayesha's task 147 was toggled Done and restored
  to Pending; ayesha's roadmaps unchanged (24 still Active). The
  throwaway users (`fxcheck23`, `synctest23`, `chatprobe23`) were all
  deleted via the admin API. One leftover from probing: job 13
  (failed, `ImportError` in the backend's roadmap engine while the
  backend worker was mid-refactor) — it created no roadmap and no
  pending request.

---

## Verification — RAG knowledge base + day-level roadmap + supervisor chat actions (23 Nov 2026, INDEPENDENT)

Run by the verification subagent on this machine, SQLite default, SmartLocal engine (no API key, no Postgres). The backend was already running on 127.0.0.1:8000 (started 04:28); the frontend dev server on 127.0.0.1:5173 had died after the VM restart and was restarted (`npm run dev`, Vite ready in 551 ms). The hosted test-workspace artifact was NOT touched. All live checks used throwaway users (`verifyrag23`, `verifyblank23`, `verifyrag2`, `verifyrag3`, `verifyrag4`, plus in-process `tmpdiag`/`tmpdiag2`), all deleted afterwards via the admin API (DELETE → 204). Demo accounts (ayesha, admin) were not modified.

### 1. Backend suite — 234 passed, 0 failed (independent run, NOT copied)

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest -q
# ........................................................................  [ 30%]
# ........................................................................  [ 61%]
# ........................................................................  [ 92%]
# ..................                                                       [100%]
# 234 passed in 202.04s (0:03:22)
```

Matches the Phase 1 claim of 234 exactly — confirmed by this run, not by copying the number.

### 2. Frontend build + lint

```bash
cd ~/workspace/hunar/frontend && npm run build
# vite v8.3.8 building client environment for production...
# ✓ 102 modules transformed.
# dist/index.html 1.80 kB | dist/assets/index-4p3THKiR.css 45.30 kB | dist/assets/index-ChB2f9fs.js 496.64 kB
# ✓ built in 1.19s — EXIT=0
npm run lint
# Found 24 warnings and 0 errors. — EXIT=0
```

Health + serving: `GET /api/v1/health/` → `{"status":"ok"}`; `GET http://127.0.0.1:5173/` → 200.

### 3. Live checks (throwaway users, real HTTP)

**(a) RAG-backed build — PASS with a correction to the claim.** A Frontend build does NOT contain the vendored roadmap.sh *topic titles* — it uses the curated template's titles, and RAG enriches them with the vendored *sub-topics* underneath (41/41 topics carry sub-topics; 19 sub-topic lists exactly equal a vendored topic's sub-topic list, e.g. 'How the internet works' → ['How does the internet work?', 'What is HTTP?', 'What is Domain Name?', 'What is hosting?'], identical to vendored 'Internet'). The build that really runs on vendored topics in order is a goal with NO curated template: Full-Stack 84d built 16 of the 19 vendored topics in exact roadmap.sh order (a subsequence — see the blocker in §5 for the 3 missing). Full-Stack nested data carries 23 real `video_url` values (e.g. `https://www.youtube.com/watch?v=pQN-pnXPaVg`); Frontend carries 5.

- `POST /roadmaps/ {goal: "Frontend Developer", days: 28, daily_minutes: 60, style: "detailed"}` → 201, id 46, v1, title "Frontend Developer Roadmap".
- `POST /roadmaps/ {goal: "Full Stack Developer", days: 84, ...}` → 201, id 50.

**Count correction:** the Phase 1 report said 252 topics / 1,362 sub-topics / 2,273 links. Counted from the vendored files and the manifest on 23 Nov 2026 the true totals are **256 topics, 1,372 sub-topics, 2,513 links** (13 files; the manifest agrees with the files). Uneven depth is real: data_science has 10 topics, 0 sub-topics, 6 links; cyber_security has 6 topics, 291 sub-topics.

**(b) Nested roadmap API — PASS.** `GET /roadmaps/46/` → title 'Frontend Developer Roadmap', description exactly 3 lines, total_days 28, 7 milestones, days gapless 1..28 (28 days), every topic with `subtopics: [{index, title, description, status}]`. Day 5 of the Frontend build holds ['HTML structure and semantic tags', 'CSS layout: Flexbox and Grid'].

**(c) Topic AND sub-topic panels — PASS.** `GET .../milestones/<id>/topics/0/?day=1` → 200, `video: {title, channel, url, search_url}`. For a topic with a real video: `video.url = 'https://www.youtube.com/watch?v=pQN-pnXPaVg'`, `search_url = 'https://www.youtube.com/results?search_query=HTML+structure+and+semantic+tags+freeCodeCamp.org+tutorial'`, status 'Learning', sub_topics ['Headings', 'Links', 'Images']. Sub-topic panel `.../topics/0/subtopics/0/?day=1` → 200, subtopic 'Headings', same topic video URL, status 'Learning'. No invented URL seen anywhere: every `video_url` checked was either a real `youtube.com/watch` URL or null with a search URL present.

**(d) Chat commands live via POST /chat/ — PASS (with the read-back rule).** Chat-edit replies return `roadmap: null`, so every change below was read back from `GET /roadmaps/active/` (the new id), NOT from the chat reply and NOT from the old id (reading the old id returns the archived version — that first misled the check, then the active endpoint confirmed each change):
- Rename: `rename topic How the internet works to Internet Basics` → 201 "Renamed 'How the internet works' to 'Internet Basics' in your Frontend Developer Roadmap." Read-back: Active id 51 → 52, v2 → v3, 'Internet Basics' present.
- Add: `add topic Verify Chat Topic to day 5` → 201 "Added the 'Verify Chat Topic' topic to day 5 …" Active id 52 → 53, v3 → v4. BUT the topic appeared in NO day's topics (see §5 — the blocker).
- Delete (confirm-first): `delete topic Verify Chat Topic` → 201 "Delete the 'Verify Chat Topic' topic? Reply yes to confirm." (asked first, nothing deleted yet). Then `yes` → 201 "Deleted the 'Verify Chat Topic' topic …" Read-back: Active id 53 → 54, v4 → v5, topic gone.
- Mark task done: `mark task Internet Basics as done` → 201 "Marked 'Internet Basics' as done." Read-back via `GET /tasks/`: status ['Done'] (this also independently proves the rename had landed).
- Set goal: `set my goal to Frontend Developer` → 201 "Done — your goal is now Frontend Developer." Read-back via `GET /profile/`: goal 'Frontend Developer'.
- Daily minutes: `set my daily minutes to 90` → 201 "Done — daily minutes are now 90." Read-back via `GET /settings/`: daily_minutes 90.

**(e) Non-admin admin action refused — PASS.** `list users` as a non-admin → 201 "Only an admin can do that."

**(f) Fresh user starts blank — PASS (twice).** `verifyrag23`: register → login → `GET /profile/` goal `""`, `GET /roadmaps/` 0, `GET /tasks/` 0. `verifyblank23`: goal `""`, 0 roadmaps.

**Direct edit endpoint (new-id rule) — PASS.** `PATCH /roadmaps/54/ {title: "Frontend Dev Roadmap Renamed"}` → 200, old id 54 → new id 55, v5 → v6.

### 4. Cross-checks (code-read + API-proven)

- **Field names**: RoadmapView.jsx reads `m.days`, `day.day_number`, `t.index`, `s.index` — exactly what the nested serializer returns (`days: [{day_number, date, topics: [{index, …, subtopics: [{index, …}]}]}]`). No mismatch.
- **New id after edit**: PATCH returns the new roadmap row directly (`RoadmapSerializer(new_roadmap)`); `saveEdit()` takes `data.id ? data : data.roadmap` and `setRoadmap(rm)` — the page follows the new id. Proven live (54 → 55).
- **Chat refresh counter**: `HunarCareerCoach.jsx` bumps `dataVersion` after EVERY successful chat reply (line 459), before reading `data.reply`; TodayView/RoadmapView re-fetch on `refreshKey` change. `graph.py` returns `roadmap: None` for both the `_try_roadmap_edit` path and the `handle_command` action path — so the counter, not a roadmap field, is what refreshes the pages. Proven at API level (Active id moved 51 → 52 → 53 → 54 across chat commands). No browser is available to this agent, so the re-render itself is unproven by eye (see §6).

### 5. BLOCKER — the day view silently drops topics (NOT fixed)

**Finding.** `personalise_plan` (`agents/roadmap_engine.py`) scales every item's minutes by `budget / raw_total` so total minutes exactly equal the whole-roadmap budget, then spreads milestone dates EVENLY (`span_days = round(days / len(milestones))`) regardless of each milestone's minutes. A milestone whose scaled minutes exceed its span's working-day budget loses its last item(s) from the day view: `roadmap_day_plan` → `plan_schedule` stops at the span end and the overflow item gets no day at all. The item still exists in `milestone.items`, but the Roadmap page renders days → topics, so it is invisible there.

**Measured 23 Nov 2026** (live API + in-process builds, throwaway users):
- Full-Stack 84d: 3 of 19 vendored topics missing from every day — Tailwind CSS, JWT Auth, GitHub Actions (the last item of each 6-item milestone; all 19 ARE in `milestone.items`). Same at 28d.
- Frontend 84d: 2 missing — 'CSS practice project: portfolio site', 'JavaScript practice project: quiz app'. Frontend 28d: 1 missing — 'CSS practice project: portfolio site'.
- Backend 84d, Data Analyst 84d: 0 missing (their milestones happen to fit).
- Root-cause numbers (Full-Stack 84d, in-process): milestone 1 items scaled to 270 + 225×5 = 1,395 min, but its 21-day span holds 18 working days × 60 = 1,080 min; milestone 4 needs 225 min in a 1,080-min span. `plan_schedule` with 6×180-min items from a Monday DOES schedule all 6 — the overflow comes from the scaling, not the splitter.
- Same mechanism for edits: chat "add topic to day 5" replies that it added the topic to day 5 and saves it into the milestone's items, but when that milestone's span is already full the topic appears on NO day (verified live on a Frontend 28d build: topic in items of 'HTML and CSS foundations', in day topics: none, day 5 unchanged).

**Impact.** The day-level Roadmap page shows a roadmap missing real topics — a Full-Stack roadmap with no Tailwind CSS, no JWT Auth, no GitHub Actions. Tasks are NOT lost the same way (`assign_tasks` reads the full item list via `_roadmap_items_in_order`, not the per-milestone day plan), so Today can still schedule a topic the Roadmap page hides — the two pages then disagree.

**Fix direction (needs a decision, NOT landed here).** Spread milestone dates in proportion to each milestone's minutes (working days needed = ceil(minutes / daily_minutes), converted to calendar days, summing to total_days) instead of evenly, so every milestone's span holds its items; then re-run the full suite and rebuild every goal, checking every item appears on a day. A display-side fix (showing unscheduled items somewhere) would hide the scheduling problem instead of fixing it. Until the fix lands, do not claim the day-level Roadmap page shows the whole roadmap. CONTRACT §11.5 records this.

### 6. What is still unproven (and who must prove it)

- **Live browser click-through** (this agent has no browser): the milestone → day → topic → sub-topic toggles, the topic/sub-topic panels, and video playback as rendered pixels, on the user's laptop at http://127.0.0.1:5173/ (log in as ayesha, open the Roadmap tab). API payloads are proven; the rendering is not.
- **Live-LLM tool calling with a real key**: both chat-command paths exist in code and the SmartLocal pattern path is proven live above; the provider path (`ask_llm_with_tools`) was never exercised because no provider key is configured in this environment. The user (or parent agent with the key) must send a freer-phrased command (one the patterns miss) with a real Gemini key and confirm the LLM picks the right action.
- **Whether a live model reliably returns the full detail**: milestone guides were tested in the real system only with a faked provider reply (pre-existing gap, 20 Nov 2026) — still unproven.
- **The day-plan overflow fix** (§5): FIXED 23 Nov 2026 — see the "Day-plan overflow fix" section at the end of this file (255 passed, 0 dropped on all six measured builds).
- **Docker with Postgres / live LLM failover**: still unproven (pre-existing).
- Demo data untouched by this verification: no ayesha/admin data was read or changed; all throwaway users were deleted (DELETE → 204 each).

---

## Day-plan overflow fix — 23 Nov 2026 (CONTRACT §11.5, was a BLOCKER)

Fixed by the backend worker on this machine, SQLite default, SmartLocal engine (no API key, no Postgres). No push to GitHub; the hosted test-workspace artifact was NOT touched. The fix is one shared helper — `allocate_spans` in `backend/tasks/services.py` — used at build time (`personalise_plan`), at read time (`roadmap_day_plan`, which re-derives spans from current minutes, so old roadmaps heal with no migration) and at edit time (`new_version_from` re-stamps stored dates, except when the edit sets an explicit `duration_days`). `plan_schedule` gained `allow_overflow` (default False): the day plan passes True, so a span that still cannot hold its items puts the leftovers on its last working day, over-full, instead of dropping them; `assign_tasks` keeps the default, so the 7-day task window is unchanged.

### 1. Before numbers reproduced first (pristine tree, git stash, 60 min/day)

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python /tmp/repro_overflow.py
# Full Stack Developer 84d: 3 of 19 dropped: ['Tailwind CSS', 'JWT Auth', 'GitHub Actions']
# Frontend Developer 84d: 2 of 28 dropped: ['CSS practice project: portfolio site', 'JavaScript practice project: quiz app']
# Frontend Developer 28d: 1 of 28 dropped: ['CSS practice project: portfolio site']
# Frontend Developer 14d: 0 of 28 dropped: []
# Backend Developer 84d: 0 of 24 dropped: []
# Data Analyst 84d: 0 of 16 dropped: []
```

Exactly the numbers VERIFY.md §5 recorded — the reproduction is real, not copied.

### 2. After numbers (same script, same six builds, fix applied)

```bash
# Full Stack Developer 84d: 0 of 19 dropped: []
# Frontend Developer 84d: 0 of 28 dropped: []
# Frontend Developer 28d: 0 of 28 dropped: []
# Frontend Developer 14d: 0 of 28 dropped: []
# Backend Developer 84d: 0 of 24 dropped: []
# Data Analyst 84d: 0 of 16 dropped: []
```

### 3. Backend suite — 255 passed, 0 failed (was 234)

```bash
cd ~/workspace/hunar/backend && ../.venv/bin/python -m pytest tests/ -q
# 255 passed in 213.86s (0:03:33)
```

The 21 new tests live in `backend/tests/test_day_overflow.py`: `allocate_spans` tiles exactly (gapless, 1..total_days, ≥1 working day per span), is proportional (working-day shares ordered by minutes), splits zero-minute milestones evenly; zero dropped topics for all six measured builds; every topic inside its own milestone's span; day numbers gapless 1..total_days through the nested API (the three missing Full-Stack topics are visible again through the API); an old roadmap with its stored even dates rewritten heals with no rebuild; chat "add topic to day 5" and the page endpoint both land the topic on a day; rename still renames its tasks; delete removes Pending tasks and keeps Done ones; 7-day Data Analyst roadmap (short case) shows every topic; a single 600-minute item at 60/day splits across days and appears; `plan_schedule` still drops overflow by default (task window) and keeps everything with `allow_overflow=True`; `assign_tasks` never exceeds the user's daily budget on any day.

### 4. Frontend build — passes (unchanged, no frontend files touched)

```bash
cd ~/workspace/hunar/frontend && npm run build
# dist/assets/index-4p3THKiR.css 45.30 kB | dist/assets/index-ChB2f9fs.js 496.64 kB
# ✓ built in 1.01s
```

Same bundle hash as the last verification — the fix is backend-only, as required.

### 5. What changed, per file

- `backend/tasks/services.py` — `allocate_spans` + `_proportional_shares` (new, the one shared helper); `plan_schedule(..., allow_overflow=False)` (new flag, default keeps `assign_tasks` identical); `roadmap_day_plan` re-derives spans from current minutes via `allocate_spans` and schedules with `allow_overflow=True`; day-hierarchy comment updated.
- `backend/agents/roadmap_engine.py` — `personalise_plan` stores proportional dates via `allocate_spans` instead of the even spread. Scaling, validation, RAG grounding, styles and the Standard vs Customised flow are untouched.
- `backend/roadmaps/versions.py` — `new_version_from` re-stamps stored dates proportionally after an edit (`_restamp_dates`), unless the edit sets an explicit `duration_days`, which stays exactly as set.
- `backend/tests/test_day_overflow.py` — 21 new regression tests (listed in §3).
- `CONTRACT.md` §11.5 — blocker marked FIXED, with the method, the invariant and the known limits. `VERIFY.md` — this section.

### 6. Known limits found while fixing (not fixed here)

- An explicit `duration_days` edit changes no minutes, so it moves the stored dates (and the milestone header) but not the day boundaries — the day view is minute-derived. The SRS v1.2 draft was checked and does NOT state how milestone dates are spread (no "evenly"/"span"/"start date" anywhere in it), so no SRS change was needed for this fix; SRS v1.1 was not touched.
- A 7-day Frontend build is still impossible (28 items × 15-minute floor = 420 minutes against a 360-minute 7-day budget). Verified on the pristine tree (git stash): it raises the same `validate_plan` error before this fix. The shortest honest Frontend case is 14 days (covered by a test).
- A roadmap with more milestones than days cannot give every milestone its own day; the extra milestones' topics still appear, on the roadmap's last day under their own milestone, rather than vanishing (documented fallback in `roadmap_day_plan`).

### 7. Still unproven (who must prove it)

- **Live browser click-through** (this agent has no browser): the Roadmap page showing the previously-missing topics (Tailwind CSS, JWT Auth, GitHub Actions on the Full-Stack roadmap), the day toggles and the topic panel as rendered pixels, on the user's laptop. API payloads are proven; the rendering is not.
- **Live-LLM tool calling with a real key / detailed guides with a live model / Docker with Postgres / live LLM failover**: still unproven (pre-existing, see §6 of the RAG verification above).
- The dev database was not used for the before/after counts (throwaway SQLite files in /tmp, deleted afterwards); no ayesha/admin data was read or changed. `git log` will show the fix as an unpushed local commit.

---

## 6. QA duplicate-title fix + add-topic day wording (23 Nov 2026, after §5)

### What was wrong

- QA Engineer could not be built at all: `POST /roadmaps/` answered 400, "Duplicate item title: 'Repo Hosting Services'" — the vendored `qa.json` lists that topic twice, and `validate_plan` rejects duplicate item titles globally. Pre-existing (the duplicate check and the snapshot both predate the day-overflow fix); the earlier verification simply never measured QA.
- Chat "add topic to day 5" replied "Added … to day 5" while the topic landed on the milestone's last day (day 8 in the verified case) — the reply over-promised the exact day. Same over-promise in the page endpoint's version note.

### What changed, per file

- `backend/agents/roadmap_engine.py` — `_vendored_template` de-duplicates at conversion time: first occurrence wins; a later duplicate merges its sub-topics (new ones only, in order) and links (new URLs only); each topic's own sub-topics are de-duplicated too. The vendored file is never edited (a refresh would bring the duplicate back).
- `backend/agents/actions.py` — `action_add_topic` reads the derived day plan after saving (new helper `_day_of_topic`, matched by milestone position + item index) and names the actual day in the reply.
- `backend/roadmaps/views.py` — the add-topic version note names the milestone, not the requested day.
- `backend/tests/test_qa_dedupe.py` — 6 new tests (QA converts with no duplicates; duplicate merges sub-topics; all 13 snapshots convert clean; QA builds with zero dropped topics; chat reply names the actual day; page version note does not promise the day).
- `CONTRACT.md` §11.5 — QA fix recorded. No SRS change (no SRS rule states how vendored duplicates are handled or what the add-topic reply says).

### Verification

- **New tests: 6 passed.** Full backend suite: **261 passed, 0 failed** (255 + 6 new). Frontend build passes (627ms).
- **Live, via the real API server (throwaway user, deleted after)**: QA 84d `POST /roadmaps/` → 201 (was 400), 18 items, 18 distinct topics on days, zero dropped. Chat "add topic 'Live Check Topic' to day 5" → 201, reply "Added the 'Live Check Topic' topic to day 27 in your QA Engineer Roadmap." — the actual day, not day 5. (One script bug en route: the day-view API names the field `index`, not `item_index` — the counting was fixed, the code was not.)
- Dev database back to its 2 pre-existing users (admin, ayesha); no demo data changed.

### Still unproven (who must prove it)

- Live browser click-through of the Roadmap page on the user's laptop (API payloads proven; rendered pixels not). Live-LLM paths, Docker/Postgres + failover — still unproven, pre-existing.

---

## 7. Admin scroll + provider-key + typo fixes (23 Nov 2026, INDEPENDENT verification)

### Change set confirmed (git HEAD baa5edd, working tree uncommitted — nothing committed, nothing pushed)

- 12 paths, exactly as claimed, no strays (no `.env`, no binary, no workspace-artifact change):
  - Frontend (4): `frontend/index.html` (body `h-screen overflow-hidden` → `min-h-screen`, with a do-not-revert comment), `frontend/src/pages/RoadmapView.jsx` (Standards section + `useStandard`/`customiseStandard` + 3 chat props removed), `frontend/src/pages/StandardsLibrary.jsx` (deleted, 92 lines), `frontend/src/index.css` (orphaned `.std-*` rules removed).
  - Backend (7 modified): `backend/agents/llm.py`, `backend/agents/roadmap.py`, `backend/agents/roadmap_engine.py`, `backend/knowledge/retrieve.py`, `backend/llm_providers/catalog.py`, `backend/llm_providers/services.py`, `backend/tests/test_chat_memory.py` (1 assertion: reply now uses canonical "AI Engineer").
  - Backend (1 new): `backend/tests/test_provider_key_and_typo_fallback.py` (456 lines, 15 test functions, **39 tests collected** — parametrised cases confirmed by `--collect-only`).
- Spot-read diffs all do what is claimed: 404 → `"not_found"` (break, no retry) and timeout → max 1 retry in `ask_llm_with_source`; key in `x-goog-api-key` header in both Gemini call paths (no `?key=` left in `llm.py`); catalog recommends `gemini-2.5-flash` for both jobs with `gemini-2.5-pro` / `gemini-3.5-flash` marked not recommended; Test calls both roles and names the failing job; `fuzzy_goal_score` thresholds 0.80 / 0.15 with up-to-2 stray leading words dropped; `_finish_setup` checks `find_roadmap` before blocking on no provider; chat Standard vs Customised and `GET /roadmaps/standard/` untouched (endpoint, views and tests still present).

### Test suite + build (run by this verifier, not taken from the workers)

- **Full backend suite: 300 passed, 0 failed** (224.6s). Matches the workers' claim (261 + 39 new).
- **Neighbouring suites** (re-run inside the full run, not separately): the new file's 39 collected tests all pass within the 300.
- **Frontend build: passes** (vite, 955ms, 101 modules). Built `dist/index.html` carries `min-h-screen` and no locked-body class. `git status` after the build shows no extra changes (dist is ignored).

### Live checks (real dev server on a throwaway copy in /tmp, fake keys only, users deleted after)

- **(i) Standard roadmap with a DEAD provider configured: PASS.** Admin API saved a Gemini config with a fake key (`reasoning gemini-2.5-pro`, `general gemini-2.5-flash`) → 201, key masked as `AIza...9f2a`. Then `POST /roadmaps/` (AI Engineer, 84d, standard, `ai_engineer`) → **201 in 0.1s**, title "AI Engineer Roadmap". A provider call would have taken ≥0.5s and left an `llm-router` failure row; no such row exists for that build — the provider was never called.
- **(ii) Chat "But AI Enginer roadmap": PASS.** First reply asked "Industry Standard or Customised?"; answering "Industry Standard" → **roadmap "AI Engineer Roadmap"**, reply "Done — your 84-day AI Engineer roadmap is ready." The typo "But AI Enginer" appears nowhere in the reply. (Note: with no skills pre-set, the flow asked the mode question first — matching the existing test, which pre-sets skills.)
- **(iii) Invalid key through the admin API: PARTIAL — the reason is named, but it is the WRONG reason (discrepancy, see below).** Test button on the dead config → 200, `status: "failed"`, detail names both jobs ("for chat (gemini-2.5-flash): …; for roadmaps (gemini-2.5-pro): …") and does NOT say the generic "no LLM provider answered". BUT both jobs reported **"Could not reach the provider (network/timeout)"**. The same for chat: after driving the Quantum Computing setup to "Keep both", the reply was "I could not build your Quantum Computing roadmap: … **the provider could not be reached**. Add a provider key in the Admin Dashboard and try again." — while a key IS saved.

### Discrepancy found — HTTP 400 (invalid key) is still classified as "network"

- Direct replication proves the truth: the same fake key sent exactly as `llm.py` sends it gets **HTTP 400 "API key not valid. Please pass a valid API key."** from Google in 0.5s (outbound internet works from this VM). The provider WAS reached and explicitly rejected the key.
- But `_post_json` (`backend/agents/llm.py`) maps every HTTP error that is not 404 / 429 / 401 / 403 / 5xx to kind `"network"` — so a 400 becomes "network", `_plain_provider_reason` says "could not be reached", and `_plain_live_error` says "Could not reach the provider (network/timeout)". The admin log DOES hold the truth — the `llm-router` "failed" row reads "gemini (gemini-2.5-pro) failed: network — HTTP 400: … API key not valid …" — but the kind is wrong, so every user-facing sentence misdiagnoses an invalid key as a connectivity problem (and tells the user to add a key that is already saved).
- Scope: this affects the single most common real failure (a bad key → 400). The 404 path the workers fixed is genuinely fixed (proven by their faked-404 tests + the new `"not_found"` code path); the 400 path was never covered by a test. The fix is small — map 400 / `API_KEY_INVALID` to `"auth"` in `_post_json` (and in `_plain_live_error`, which also only checks 401/403) — but it is NOT in this change set. **Do not tell the user the Test button "names the real reason" for a bad key until that lands.** Recorded in `CONTRACT.md` §12.2 as a known gap.
- Minor leftover (harmless, not a bug): `HunarCareerCoach.jsx` still passes `onSwitchTab` / `onSendQuickPrompt` / `onPrefillChat` to `<RoadmapView>`, which no longer accepts them — they are ignored. Worth a tidy-up, not a fix.

### Cleanup

- Throwaway users `verifyadmin`, `verifyuser1`, `verifyuser2` and the dead provider config were deleted from the throwaway copy DB (back to the 2 pre-existing users, admin + ayesha, 0 configs); the dev server on :8123 was stopped and the whole `/tmp/hunar-live` copy removed. The workspace dev database was never used — no workspace data was read or changed. Nothing committed, nothing pushed.

### 400 discrepancy — FIXED after verification (23 Nov 2026, coordinator)

- `_post_json` now maps HTTP 400 / `API_KEY_INVALID` / "API key not valid" to kind `"auth"` (`backend/agents/llm.py`); `_plain_live_error` no longer names 401/403 in its sentence, so it stays true for 400 too (`backend/llm_providers/services.py`).
- 2 new tests in `backend/tests/test_provider_key_and_typo_fallback.py` (faked-400 `_post_json` mapping; router-level auth tried once + plain reason names the key): new file now 41 tests, all pass.
- Live re-check on a throwaway copy DB + dev server (fake key only, against the real Google API): Test detail now "The provider rejected the key — check the key is correct and still active." (was "Could not reach the provider"); chat for Quantum Computing, driven through Customised → Detailed → Keep both, now replies "… the provider rejected the saved key — check the key is correct and still active." (was "the provider could not be reached"). No "could not be reached" and no generic "no LLM provider answered" anywhere in either reply. Copy DB + server removed afterwards; workspace dev DB never touched.

### Still unproven (who must prove it)

- **Live browser scroll on the real admin page** (this verifier has no browser): open `/admin` → LLM Providers tab on the user's laptop and scroll — the API/build evidence proves the class changed, not that the page scrolls in pixels. **User must prove it.**
- **A REAL key end to end in the Codespace**: whether `gemini-2.5-flash` answers a roadmap draft with the user's real key, whether the Test button passes for both jobs with that key, and whether a genuinely unreachable provider (not a bad key) still reports "could not be reached". **User must prove it, with their real key in the Codespace — never share the key.**
- Live browser click-through of the Roadmap page, live-LLM tool calling, Docker/Postgres + failover — still unproven, pre-existing.

---

## 8. 24 Nov 2026 changes — NOT yet verified in this file

This log ends at §7 (23 Nov 2026). The 24 Nov 2026 changes below
are recorded in `CONTRACT.md` §13 and in the git log (local commits
`3a53f7c`, `cc81bf4`, `8084d1f` — head at the time of writing). They
have NOT had a verification section written here yet. Do not quote
this file as proof for them until the coordinator adds one.

- **Responsive layout + v2 3-agent spec** (`3a53f7c`, 401 pytest
  passed at that commit): 768px breakpoint, mobile hamburger
  drawer; Portfolio agent removed, Supervisor/Roadmap/Tracker with
  `ConversationState` sticky routing and `contract.py`
  `AgentResponse`. The mobile drawer passed a live headless check
  at ~383px and a live Codespace check (desktop unchanged); the
  agent side FAILED its live check — a general career question got
  the canned roadmap-choice prompt — which is what the router fix
  below addresses.
- **Browser User-Agent on provider calls** (`cc81bf4`): plain
  `Python-urllib` was Cloudflare-blocked (HTTP 403 error 1010);
  Groq Test then PASSED in the Codespace with the saved key
  ("Test: ok — Successfully integrated — Groq answered via
  openai/gpt-oss-20b (chat) and openai/gpt-oss-120b (roadmaps)").
- **Router fix** (`8084d1f`, 438 pytest passed, 0 failed at that
  commit): role questions reach the LLM; a pending setup question
  no longer swallows other questions. **Not yet verified live in
  the Codespace** — the coordinator must ask a GENERAL question
  that has to go to the LLM (e.g. explain a concept) with a real
  working key.
- **Still open from the 24 Nov live checks:** a real-phone check
  with real data; the saved Gemini config still uses the fake
  model `gemini-4-hydrogen` (change to `gemini-2.5-flash`, check
  the key); live-LLM failover with a real key; Docker with
  Postgres.
