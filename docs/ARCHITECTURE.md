# Hunar — Architecture

## Layers (one picture, in words)

```
Browser (React + Vite, plain CSS)
   │  REST /api/v1/  +  JWT (access carries `unlocked`)
   ▼
Django + DRF  ── IsAuthenticated + IsUnlocked on every data endpoint
   │  owns identity, data, rules — the LLM never sees a token
   ├─ Agents (agents/graph.py) — a real LangGraph StateGraph:
   │  supervisor → roadmap / tracker / settings → respond
   │  (plain-function fallback runs the same nodes when LangGraph
   │  is missing; memory is a LangGraph checkpointer — Postgres
   │  when DATABASE_URL is Postgres, SQLite otherwise)
   ├─ Synchronous builds — no background jobs; roadmap builds +
   │  report generation run inside the request (23 Nov 2026);
   │  reports are requested on demand, never scheduled (Nov 2026)
   ├─ Services — assign_tasks, generate_daily_report, evaluate_performance
   ├─ Knowledge — 13 vendored roadmap.sh snapshots (RAG, offline)
   └─ SQLite (Postgres via DATABASE_URL) — app data only
        └── SmartLocal engine (no key) or Gemini/Groq (key set)
```

The browser never talks to the LLM. The LLM only writes text and
extracts facts; Python does all maths, dates and rule checks.

## Decisions (and what was rejected)

- **Custom React Admin Dashboard, with Django admin as fallback.**
  The normal admin surface is the React Admin Dashboard (`/admin`:
  Overview, Users, Analytics, Agent Logs, LLM Providers, System
  Settings, Roadmaps tabs) on the custom API under `/api/v1/admin/`.
  Django admin stays only as a superuser technical fallback.
- **Async deep-reasoning roadmap builds, still NO Redis/Celery (27 Nov 2026 override).**
  The old "synchronous builds, no polling" rule is reversed **for roadmap generation only**.
  `POST /api/v1/roadmaps/generate/` (and chat-triggered builds in production) creates a
  DB-backed `RoadmapGeneration` row and dispatches it asynchronously to an in-process
  `ThreadPoolExecutor(max_workers=2)` worker (`roadmaps/worker.py`), with
  `python manage.py run_roadmap_worker` for production deployments. On server startup,
  `RoadmapsConfig.ready()` runs idempotent crash recovery (`recover_stuck_generations`) so
  rows stuck in `processing` never hang forever. Progress streams live over SSE
  (`GET /api/v1/roadmaps/generate/<id>/stream/`) with automatic 2-second polling fallback
  (`GET /api/v1/roadmaps/generate/latest/`) and cancellation (`POST .../cancel/`).
  The builder itself is a 9-stage LangGraph subgraph (`agents/deep_roadmap_pipeline.py`,
  plain-function fallback, Pydantic v2 structured validation with 2 retries) culminating in
  a pure-Python date-free Day Scheduler (`agents/scheduler.py`).
- **Date-free Roadmap vs. Tracker-owned Calendar (27 Nov 2026).**
  Roadmaps contain ONLY relative day numbers (`Day 1`, `Day 2`, …, `Day 1–14`), never
  calendar dates, weekdays, or months. The Tracker (`tasks/forecast.py`) owns `start_date`,
  working-day calendar mapping, rolling 14-day pace forecasting (`GET /api/v1/tracker/forecast/`),
  past-day task completion (`POST /api/v1/tracker/tasks/<id>/complete/`), and confirmed
  day re-assignment (`POST /api/v1/tracker/replan/`).
- **SQLite by default, Postgres by URL.** One less service to run
  for the demo; the models use nothing Postgres-specific.
- **A real LangGraph StateGraph, with a plain-function fallback.**
  The graph is small (five nodes: supervisor → roadmap / tracker /
  settings → respond), but LangGraph is what the SRS asks for, and
  its checkpointer is the agent memory (Postgres in the deployed
  configuration, SQLite offline). If LangGraph is missing or the
  checkpointer cannot start, the same node functions run as plain
  functions in the same order — the reply never depends on the
  library. (An earlier version of this doc said "explicit state
  machine, not LangGraph" — that was true of the old code, not of
  the current code.)
- **Three agents, not four (v2 spec, 24 Nov 2026).** Supervisor,
  Roadmap, Tracker. The Portfolio agent was removed; profile
  onboarding belongs to the Roadmap agent now
  (`agents/profile_intake.py`). Sticky routing lives in a database
  row (`ConversationState`), not in graph memory, so it survives a
  page refresh — see `docs/CHAT_FLOW.md`.
- **SmartLocal instead of "LLM or nothing".** With no key, roadmaps
  come from curated, sourced templates personalised by weeks and
  daily minutes. The system is demonstrable offline; a real key
  upgrades the wording, not the structure.
- **Plain CSS, not Tailwind/FullCalendar/Recharts.** Fewer build
  risks; the calendar and charts are simple divs and match the
  mockups exactly.
- **Compute with code, write with the LLM.** Completion %, streaks,
  dates, thresholds and task assignment are Python. This is what
  makes the system testable and cheap on tokens.
- **Nov 2026 rework: one roadmap, brief chat, on-demand reports.**
  One roadmap per user ("Replace old roadmap" / "Keep old" — no
  "keep both"); the interview never asks a style question (new
  builds record style "custom"); the Supervisor answers briefly
  by default and every reply carries 2–3 follow-up suggestions;
  reports are requested on demand from the Dashboard (no report
  time, no scheduler); the Roadmap page always shows the Active
  roadmap, the Today page shows today's tasks only, and the old
  Skills & Progress page lives as "Your Progress" on the
  Dashboard. Pending tasks from the last 7 days can be carried
  over to today from a pop-up on the Today page. See
  CONTRACT.md §14.

## Data (one line per model)

User (role, PIN hash, lockout, plan — plan is dormant) 1—1 Profile,
PlanSettings; 1—* Roadmap (one Active) 1—* Milestone (items JSON);
1—* StandardRoadmap (admin-managed templates, vendored or uploaded);
User 1—* DailyTask, DailyReport (unique user+date), ReportRequest
(on-demand report queue: queued/processing/done/failed), CheckIn,
Message, ChatSession (messages belong to a session), AgentLog,
ConversationState (one row per user: sticky routing), PendingAction.
SystemSetting (in admin_dashboard) holds the
weak-performance thresholds. All times stored UTC; displayed in the user's timezone
(default Asia/Karachi).

## Security notes

- Every data endpoint: login + PIN-unlocked + `filter(user=...)`.
  Cross-user access returns 404 (tested).
- Tools receive `user_id` from the server, never from LLM text.
- `AgentLog` stores events (intent, tool, error) — never chat text,
  passwords or PINs. Admin list views hide `password`, `pin_hash`
  and message text.
- CV upload: PDF only, ≤ 5 MB, scanned/no-text PDFs get a clear
  error instead of a silent empty profile.
