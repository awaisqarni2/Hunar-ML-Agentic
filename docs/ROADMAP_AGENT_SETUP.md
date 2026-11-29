# Hunar — Roadmap Agent setup + end-to-end test

How to set up the v3 Roadmap agent (phases schema, Tavily
research, generate queue) and how to test it end to end. Plain
words throughout — if a step below disagrees with what you see
on screen, the screen is right and this file is stale.

## 1. What the agent needs

### Tavily key — connected and verified working

- **Status (24 Nov 2026): the Tavily key is connected and
  verified working.** A real call was tested the same day:
  `search --query "AI engineer roadmap 2026" --max-results 5`
  returned 5 real results in 3.47s, relevance scores 0.80–0.85,
  plus an AI-generated answer. Auth is an `Authorization:
  Bearer` header, host `api.tavily.com`.
- **But read this carefully: the stored credential is for
  Muse's own calls only.** The Codespace backend will NOT
  automatically have the key. When the build is pushed and run
  in the Codespace, `TAVILY_API_KEY` must be set in the
  Codespace environment (the parent agent handles that with the
  user at push time). Until it is set there, the backend runs
  without Tavily and falls back gracefully (see below).
- The backend code reads the key from the environment only:
  `os.environ["TAVILY_API_KEY"]` in
  `backend/knowledge/tavily.py`. It is never in client code,
  never in the frontend, never committed, never hardcoded, never
  logged, never sent to the client.
- How to set it (pick one):
  - In a Codespace: Codespace secrets / environment settings, so
    the backend process sees it — or export it in the shell
    before starting the backend:
    `export TAVILY_API_KEY="tvly-..."` then start the server.
  - Locally: put it in `backend/.env` (that file is git-ignored
    — check `.gitignore` before you trust that) or export it in
    the shell the same way.
  - After setting it, **restart the backend** — a running server
    does not pick up a new environment variable.
- How to tell it is working: build a roadmap for a goal with no
  good roadmap in the database (see §4) and check the
  generation row / the roadmap's `sources` — a Tavily entry
  with status `"used"` means the key worked. No key gives a
  `"missing"` entry instead, and the build goes on with
  roadmap.sh + job listings.

### LLM keys — as today, nothing new

- The admin's saved provider configs (Admin Dashboard → LLM
  Providers tab) are tried first; `GEMINI_API_KEY` /
  `GROQ_API_KEY` environment variables are the fallback when no
  config is saved. Same rules as before: keys are encrypted at
  rest, shown masked only, and a model name is checked against
  the catalog on save. The phases draft asks with role
  `"reasoning"`; general chat asks with role `"general"`.
- With no LLM key at all, template and stored-roadmap builds
  still work (they never call a provider). Only a goal with no
  template and no stored roadmap needs the LLM — without one,
  the build fails with the real reason in plain words.

### Database — SQLite by default

- No change: SQLite by default, Postgres only when
  `DATABASE_URL` is set to a Postgres URL. The generate queue
  (`RoadmapGeneration`) is a normal Django model, so it lives
  wherever the rest of the data lives — no Redis, no worker, no
  extra service.

### Research priority order (Tavily-first, decided 24 Nov 2026)

A build researches in this fixed order — fresh web research on
EVERY build, even when a good roadmap already exists (see
`docs/ROADMAP_BUILD.md` §2):

1. **Tavily** — attempted first, every time; needs the key above.
   5 varied queries (including a job-requirements query), at
   least 5 distinct sources.
2. **roadmap.sh (live) + job listings** — only after Tavily.
3. **Our own stored roadmaps — FALLBACK / SUPPLEMENTARY ONLY**
   — an agent-built `StandardRoadmap` row (source `"agent"`),
   or a user Roadmap built by the current engine. Still looked
   up for cross-checking, but never a reason to skip the web
   research above.

The vendored snapshots are no longer a research source. The old
rough stored standard-roadmap rows were deleted from the
database by migration 0010; user roadmaps (for example Ayesha's
AI Engineer roadmap) and user-uploaded roadmaps are kept.

## 2. Before you test — start the app

```bash
# Backend (Django, SQLite by default)
cd backend
../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py seed_demo   # demo accounts, idempotent
../.venv/bin/python manage.py runserver 127.0.0.1:8000

# Frontend — in a second terminal
cd frontend
npm install
npm run dev          # http://localhost:5173
```

Log in as `ayesha` / `demo1234`, PIN `123456`. (In a Codespace,
port 5173 must be Public; 8000 stays Private. See
`docs/RUN_AND_TEST.md` for the Codespace notes.)

## 3. End-to-end test — goal "AI Engineer"

Run the steps in order. Each step says what you should see; if
you see something else, stop and note it — do not work around
it.

### Step 1 — Chat build

1. Open Chat. If Ayesha already has an Active roadmap, the
   build will ask "Replace old roadmap" / "Keep old" — pick
   **Replace old roadmap** (this is a test; the old roadmap is
   archived, not deleted).
2. Send: `Build me a roadmap to become an AI Engineer in 12 weeks`
3. Answer the interview: pick **Customised**, give skills only
   if asked (only what is not already known), give minutes a day
   only if asked. There is no style question.
4. **Expect:** the finished roadmap comes back in the same reply
   (no polling in chat), with a short summary. Open the Roadmap
   page — it shows the new AI Engineer roadmap.

### Step 2 — The new Roadmap page

1. **Expect:** phases, one section per phase (phase = one
   milestone), each with its module cards (module = one
   milestone item). Each module shows its title, description,
   difficulty badge, estimated hours, topics as chips,
   resources, outcomes, and a project block when it has one.
2. Expand a module card. **Expect:** the day view inside it —
   topics, practice session, interview questions, resources —
   the same day layout as before. Click a topic: the TopicPanel
   still opens (video, docs, sub-topics, AI Tutor).
3. Tick a module's checkbox. **Expect:** the module marks done
   at once, the phase progress bar and the header progress move,
   and a refresh keeps it done (it is stored on the real tasks,
   via `PATCH /roadmaps/<id>/progress/`).
4. Check the header: overall progress, inline title/description
   editing still works, the Timeline / Graph toggle still works,
   "New roadmap" still opens Chat.
5. While a build is running (start one from step 3, then switch
   to this page): **expect** a "Building your roadmap" card with
   the three steps — Searching the web, Reading sources,
   Building roadmap — the current one highlighted, refreshing
   every 2 seconds until it finishes and the fresh roadmap loads.

### Step 3 — POST /roadmaps/generate/ + polling

With a logged-in, PIN-unlocked session (use the browser's
network tab, or `curl` with the access token):

```bash
# Start a build (202, with the generation row)
curl -X POST http://127.0.0.1:8000/api/v1/roadmaps/generate/ \
  -H "Authorization: Bearer <access-token>" \
  -H "Content-Type: application/json" \
  -d '{"goal": "AI Engineer", "days": 84, "daily_minutes": 60}'

# Poll the newest row until it is done (or failed)
curl http://127.0.0.1:8000/api/v1/roadmaps/generate/latest/ \
  -H "Authorization: Bearer <access-token>"
```

- **Expect:** POST returns **202** with the generation row
  (`status`, `current_step`, `steps`, `goal`, `roadmap: null`
  until done). Polling `latest/` shows the steps moving
  (pending → active → done) and ends with `status: "done"` and
  the built roadmap's id in `roadmap`.
- `GET /roadmaps/generate/` lists your rows, newest first;
  `GET /roadmaps/generate/<id>/` returns one row. Another
  user's row is a 404, never a leak.
- **Throttle check:** start 6 builds within an hour as the same
  user. **Expect:** the 6th POST is throttled (429) — the limit
  is 5 builds per user per hour, POST only; listing the queue is
  never throttled.
- **Failure check:** stop the LLM (no provider configured) and
  build a goal with no template and no stored roadmap (for
  example "Underwater Basket Weaving"). **Expect:** a 400 with
  the plain reason, and the generation row ends `failed` with
  the same plain error — never stuck in `processing`.

### Step 4 — The admin build path

1. Log in as `admin` / `admin123`, PIN `123456`. Open the Admin
   Dashboard → Roadmaps tab.
2. Use **"Build with agent"**: goal `AI Engineer`, days 84.
3. **Expect:** the researched plan is stored as a
   `StandardRoadmap` with source `"agent"`, and the reply lists
   the research sources actually used — so you can see whether
   Tavily, roadmap.sh or the job listings contributed.
4. Now build the same goal again as `ayesha` in chat.
   **Expect:** the build researches the web AGAIN with Tavily
   (Tavily-first — a stored row never short-circuits research)
   and uses the agent-built row only as a supplementary
   cross-check; its `sources_used` lists the fresh Tavily
   entries first.

### Step 5 — With and without TAVILY_API_KEY

Run the step-3 build twice and compare the generation rows'
`sources_used` (visible on the roadmap's `sources` and in the
admin build reply):

| | With the key set | Without the key |
|---|---|---|
| Tavily entry | status `"used"`, real sources listed | status `"missing"`, detail "no Tavily key configured" |
| Build result | Roadmap built from Tavily + roadmap.sh + jobs | Roadmap still builds, from roadmap.sh + job listings |
| Anything blocked? | No | No — a missing key never blocks a build |

- **Expect:** the only difference is the research sources, never
  whether the build succeeds. If the build fails without the
  key, that is a bug — report it, do not "fix" it by adding a
  key.
- **Expect:** no key value ever appears in a log line, an error
  message, a response, or the frontend. If you see one, stop —
  that is a security bug.

### Step 6 — What is still unproven

- **Tavily itself is proven:** the key is connected and a real
  call was tested 24 Nov 2026 (5 results in 3.47s for "AI
  engineer roadmap 2026", scores 0.80–0.85, plus an
  AI-generated answer). What is NOT yet proven is the **live
  end-to-end path in the app**: a real build in the Codespace
  with `TAVILY_API_KEY` set in the Codespace environment,
  showing a `"used"` Tavily entry and resources that came from
  the live web. That needs the key set in the Codespace (see
  §1) and a step-3 build run there — do not call the Tavily
  path done until that has happened.
- The DB-first reuse (step 1 of the priority order) is proven
  only once step 4's second build demonstrably reuses the
  agent-built row instead of researching again.
- Live LLM behaviour with a real key (the phases draft, its
  validation retries, and the fallback to the old draft) is
  still unproven without a real provider key in the environment
  the build runs in — the tests use a fake LLM only.


---

## 4. v4 Async Deep-Reasoning Worker, SSE & Tracker Forecast E2E Steps (27 Nov 2026)

### Production worker (optional alongside Django runserver)
No Redis or Celery is required. In development, Django runs builds in an in-process `ThreadPoolExecutor(max_workers=2)`. In production, you can also run the standalone DB-backed worker:
```bash
cd backend
../.venv/bin/python manage.py run_roadmap_worker           # continuous loop
../.venv/bin/python manage.py run_roadmap_worker --once    # drain queued rows and exit
```

### Async Build + SSE + Cancel E2E Check
```bash
# 1) Start async deep-reasoning build -> HTTP 202 immediately (status: "queued", 10 steps)
curl -X POST http://127.0.0.1:8000/api/v1/roadmaps/generate/ \
  -H "Authorization: Bearer <access-token>" \
  -H "Content-Type: application/json" \
  -d '{"goal": "Become a Pilot", "daily_minutes": 60, "async_mode": true}'

# 2) Watch live SSE progress (or poll /roadmaps/generate/latest/)
curl -N http://127.0.0.1:8000/api/v1/roadmaps/generate/<id>/stream/ \
  -H "Authorization: Bearer <access-token>"

# 3) Cancel an in-progress build
curl -X POST http://127.0.0.1:8000/api/v1/roadmaps/generate/<id>/cancel/ \
  -H "Authorization: Bearer <access-token>"
```

### Tracker Forecast, Past-Day Completion & Confirmed Re-plan E2E Check
```bash
# Dynamic goal-completion forecast (optional ?daily_minutes=N for pace slider)
curl "http://127.0.0.1:8000/api/v1/tracker/forecast/?daily_minutes=90" \
  -H "Authorization: Bearer <access-token>"

# Complete any earlier day's unfinished task
curl -X POST http://127.0.0.1:8000/api/v1/tracker/tasks/<task_id>/complete/ \
  -H "Authorization: Bearer <access-token>" \
  -H "Content-Type: application/json" \
  -d '{"actual_minutes": 45}'

# Confirmed Re-plan (day assignment only, no new research; requires confirmed: true)
curl -X POST http://127.0.0.1:8000/api/v1/tracker/replan/ \
  -H "Authorization: Bearer <access-token>" \
  -H "Content-Type: application/json" \
  -d '{"confirmed": true, "daily_minutes": 90}'
```

### Still unproven live (Codespace / real keys)
- Live 9-stage reasoning quality & latency with a real reasoning LLM key + real `TAVILY_API_KEY` across diverse non-tech goals (e.g., "become a pilot"); automated tests verify the complete pipeline with deterministic fake LLM + fake Tavily doubles.
