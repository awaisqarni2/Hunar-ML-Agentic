# Hunar — File Map (what each file does)

Read this when you open the code and wonder where something lives.
Every file also has a short comment at the top saying what it does.
Rule of thumb: the browser never talks to the LLM, Python does all
the maths, and the LLM only writes words.

## Backend (`backend/`, Django 5.2 + DRF, SQLite by default)

### `config/`
- `settings.py` — Django settings: installed apps, database
  (SQLite by default, Postgres when `DATABASE_URL` is set), JWT,
  CORS, `SECRET_KEY` (also the seed for encrypting saved LLM keys).
- `urls.py` — the root routes: Django admin at `/admin/`, every app
  under `/api/v1/`.

### `accounts/` — login, PIN, who you are
- `models.py` — `User` (username, role User/Admin, `pin_hash`,
  lockout fields, dormant `plan` field).
- `views.py` — register, login, refresh, set/change/reset PIN,
  PIN verify (5 wrong = locked 5 minutes).
- `tokens.py` — the access token carries the `unlocked` claim.
- `permissions.py` — `IsUnlocked`: a data endpoint refuses a
  session whose token has no `unlocked=true` (403, "PIN locked").
- `serializers.py`, `urls.py`, `admin.py` — API shapes, routes,
  Django-admin listing.
- `management/commands/seed_demo.py` — creates `admin` / `admin123`
  and `ayesha` / `demo1234`, both PIN `123456`, plus a demo roadmap.

### `profiles/` — the user's profile and CV
- `models.py` — `Profile` (goal, level, skills, education,
  `edited_fields`: fields the user typed by hand, which chat must
  never overwrite) and `PlanSettings` (daily minutes default 60,
  working days Mon–Sat, timezone Asia/Karachi). There is no
  report time any more: `PlanSettings.report_time` was deleted
  in Nov 2026 (migration `profiles/0003_remove_report_time.py`)
  — reports are requested on demand from the Dashboard instead.
- `views.py` — `GET/PATCH profile/`, `GET/PATCH settings/`,
  `POST profile/cv/` (PDF only, max 5 MB; scanned PDFs get a clear
  error instead of an empty profile).

### `roadmaps/` — roadmaps, milestones, versions, uploads
- `models.py` — `Roadmap` (title, goal, days, version, status
  Active/Archived, style, `build_mode` standard/customised,
  `standard_key`, 3-line `description`, sources, `updated_at`
  auto_now), `Milestone`
  (items JSON, `mistakes_to_avoid`, `effective_way`, cached
  `details` JSON), `PendingRoadmapRequest` (a build waiting on the
  user's answers: goal, days, minutes, `awaiting` stage,
  `other_goals`; new interview builds record style `"custom"` —
  there is no style question any more),
  `StandardRoadmap` (one reusable template the admin manages;
  source vendored / uploaded / agent-built),
  `RoadmapGeneration` (one queued roadmap build: user, goal,
  status queued / processing / done / failed, `current_step`,
  `steps` JSON `[{label, status}]`, `roadmap` FK nullable,
  `error`; migration `0009_roadmap_updated_at_roadmapgeneration.py`).
- `migrations/0009_roadmap_updated_at_roadmapgeneration.py` —
  `updated_at` on `Roadmap` + the `RoadmapGeneration` table.
- `migrations/0008_pending_other_goals.py` — `other_goals` on the
  pending request, and the `agent` source choice on
  `StandardRoadmap`.
- `views.py` — list/active/pending, build (`POST roadmaps/`),
  update/replan, activate, milestone details
  (`POST .../milestones/<index>/details/`), topic and sub-topic
  read/status/add/edit/delete, upload a custom roadmap file, plus
  the generate queue: `POST /roadmaps/generate/` (builds
  synchronously in the request, 202 with the generation row;
  throttled 5/hour per user, POST only), `GET /roadmaps/generate/`
  (list), `GET /roadmaps/generate/<id>/`,
  `GET /roadmaps/generate/latest/` (404 when none), and
  `PATCH /roadmaps/<id>/progress/` (mark one module's tasks
  Done/Pending, returns `overall_progress`).
- `serializers.py` — the nested shape: roadmap → milestones →
  days → topics → sub-topics (days are derived, there is no Day
  model — see `tasks/services.py`), plus the new `phases` field
  (phase → modules → topics/resources/days, read by the Roadmap
  page), `updated_at`, `estimated_duration_weeks`
  (ceil(total_days/7)), `overall_progress` (0..1 from real
  `DailyTask` rows), and `RoadmapGenerationSerializer` /
  `RoadmapGenerateSerializer` / `RoadmapProgressSerializer`.
- `versions.py` — `new_version_from`: every edit saves a NEW
  roadmap version and archives the old one; the old row is never
  overwritten.
- `upload.py` — parse an uploaded PDF/`.txt` roadmap into a plan.
- `seed.py` — make one `StandardRoadmap` row per vendored snapshot
  (13 keys); idempotent, never overwrites an admin edit.
- `migrations/0007_standardroadmap.py` — the `StandardRoadmap`
  table, seeded from the 9 curated templates + 13 snapshots.

### `tasks/` — daily tasks and check-ins
- `models.py` — `DailyTask` (status only Pending / Done /
  Dismissed), `CheckIn` (missed days: Carry Over or Assign Again).
- `services.py` — `assign_tasks` (plain-Python task assignment),
  `roadmap_day_plan` (which topic belongs to which day),
  `allocate_spans` (each milestone's share of days, in proportion
  to its minutes — this is what stops topics vanishing from the
  day view), `plan_schedule`.
- `views.py` — list/add/edit/delete/complete tasks,
  `GET tasks/week/` (7 days of tasks; the Today page reads it
  for today's tasks — the "This week" strip on the page is gone),
  `GET tasks/carryover/` + `POST tasks/<id>/carryover/` (pending
  tasks from the last 7 days: carry over copies one to today,
  decline marks it Dismissed), check-in pending/resolve.

### `reports/` — daily reports, the on-demand queue, weak-performance rule
- `models.py` — `DailyReport` (one row per user per date) and
  `ReportRequest` (one on-demand report request: status queued /
  processing / done / failed, linked to the finished report once
  done; migration `reports/0002_reportrequest.py`).
- `services.py` — `generate_daily_report` (numbers in Python,
  summary by LLM if one answers, else a template) and
  `evaluate_performance` (weak = under the threshold for
  `weak_window_days`; replans the roadmap after a 3-day cooldown).
- `views.py` — list/get/generate reports, `GET progress/`,
  `POST reports/request/` (ask for today's report — returns the
  queued request, or the finished one if it exists),
  `GET reports/queue/` + `GET reports/queue/<id>/` (poll the
  request until it is done). There is no scheduled report any
  more: no report time, no `run_scheduler` command (deleted
  Nov 2026).

### `chat/` — messages, sessions, conversation state
- `models.py` — `ChatSession` (one named, pinnable conversation;
  messages belong to a session), `Message` (one turn),
  `AgentLog` (agent events — intent/tool/error, never chat text),
  `ConversationState` (sticky routing: which agent is talking and
  what it waits for; one row per user), `PendingAction` (an
  unanswered "are you sure?" for a destructive chat command).
- `views.py` — `POST chat/` (send a message; `session_id` picks
  the conversation, omitted = the default session; every reply
  carries `suggestions`, 2–3 follow-ups — see
  `agents/supervisor.py: suggestions_for_reply`),
  `GET chat/messages/`, `GET/POST chat/sessions/`,
  `GET/PATCH/DELETE chat/sessions/<id>/` (rename, pin, delete).
- `migrations/0004_chat_sessions.py` — the `ChatSession` table.
  `migrations/0005_conversationstate.py` — `ConversationState`.

### `admin_dashboard/` — the custom Admin Dashboard API
- `models.py` — `SystemSetting` (weak-performance thresholds,
  default daily minutes — the old default report time is gone).
- `views.py` — users, analytics, logs, settings (staff-only).
- `roadmaps_admin.py` — the admin roadmaps library:
  `GET /admin/roadmaps/?search=&page=&user_page=` (10 rows per
  page per section — standards and user roadmaps paginate
  separately, so both lists stay visible; search matches key,
  title, keywords, or owner), `POST /admin/roadmaps/upload/`
  (PDF/`.txt`, max 5 MB), `GET/PATCH/DELETE
  /admin/roadmaps/<key>/`, `GET/PATCH/DELETE
  /admin/roadmaps/users/<id>/` (admin JSON edit of a user
  roadmap — validated against the phases/modules schema, saved
  as a new version; delete dismisses its Pending tasks, Done
  tasks stay as history), and `POST /admin/roadmaps/build/`
  ("Build with agent": the Roadmap agent researches a goal and
  stores it as a `StandardRoadmap` with source `"agent"`).
  Vendored rows can only be deactivated, never deleted; only
  uploaded or agent-built rows delete. Admin-only
  (`IsAdminRole`).
- `serializers.py`, `urls.py`, `admin.py` — shapes, routes, listing.

### `llm_providers/` — the LLM Provider Manager
- `catalog.py` — plain data: providers (Groq, Gemini, OpenAI,
  Anthropic), their models, key format, and the recommended pick
  per job. Also `clean_key()` (strips spaces/invisible characters
  from a pasted key) and `key_format_error()`. Edit this file only
  to add a provider or model.
- `models.py` — `LLMProviderConfig` (provider, label, encrypted
  key, reasoning + general model, priority, active, last test
  result) and `LLMSettings` (the two role picks + auto-failover).
- `crypto.py` — Fernet encryption (key derived from Django's
  `SECRET_KEY`); `looks_like_masked_key` spots a display value
  such as `gsk_...8f2a` or `****`.
- `services.py` — `ordered_configs(role)` (the admin's pick first,
  then the rest by priority), `test_provider_config` (one live
  "Say OK" call per job the config is used for: chat + roadmaps).
- `serializers.py` — the masked-key guard: a masked-looking value
  sent back on edit is dropped, never stored over the real key; a
  blank key on create stores nothing. Model names are checked
  against the catalog on save — a typo or invented name (like the
  old `gemini-4-hydrogen`) is a 400 naming the recommended pick.
- `views.py`, `urls.py`, `permissions.py` — admin-only API
  (`/admin/llm-providers/`, `/admin/llm-catalog/`,
  `/admin/llm-settings/`).

### `agents/` — the three agents + the engine
- `graph.py` — the chat graph: a real LangGraph `StateGraph`
  (nodes supervisor → roadmap / tracker / settings → respond)
  with a Postgres checkpointer when `DATABASE_URL` is Postgres, a
  SQLite checkpointer otherwise, and a plain-function fallback
  that runs the same nodes in the same order when LangGraph is
  missing. `run_chat(user, text, session=None)` is the entry point.
- `supervisor.py` — keyword intent classification (ROADMAP /
  PROFILE / PROGRESS / SETTINGS / TASKS / GENERAL), the LLM
  second-opinion classifier, Urdu detection, and `decide_route()`
  (sticky routing + the onboarding gate). Also the v2 guard
  `is_role_topic_question()`: "what does a data analyst do?" is a
  GENERAL question, never a roadmap request. `suggestions_for_reply`
  (with `fallback_suggestions`): every reply carries 2–3 short
  follow-ups — the LLM's own `SUGGESTIONS:` line when it wrote
  one, else a fixed list per intent. The Supervisor's prompt keeps
  answers brief by default (a few sentences; long answers only
  when the user asks for detail) and ends with the answer, not
  with questions.
- `roadmap.py` — the Roadmap agent: the build interview (mode →
  skills/minutes — there is NO style question any more; a new
  interview build is recorded with style `"custom"`),
  Replace-old-roadmap / Keep-old confirmation (one roadmap per
  user: "Replace old roadmap" archives the old one and builds the
  new one, "Keep old" builds nothing — there is no "keep both"
  any more), roadmap edits as new versions, CV confirmation.
  `_finish_setup` builds through `generate_roadmap_for_user`
  (the one pipeline chat and the API share), which tracks the
  build on a `RoadmapGeneration` row.
- `tracker.py` — the Tracker agent: today's tasks and progress
  from the database (numbers in Python), verification
  (consent first, one question, 0–100 score), and the weak /
  slipping / on-track check with a handoff that only runs after
  the user says yes.
- `profile_intake.py` — profile onboarding (used to be the
  Portfolio agent's job; the Portfolio agent was removed in the
  v2 spec on 24 Nov 2026 — see `docs/CHAT_FLOW.md`): pull goal /
  level / skills out of chat text, merge without overwriting
  hand-edited fields, ask the next missing question.
- `contract.py` — `AgentResponse`: the one JSON shape every agent
  returns inside the agent layer (`agent`, `status`, `message`,
  `awaiting`, `handoff`, `state_changes`). The builder refuses
  bad agent/status names instead of building a broken reply.
- `conversation.py` — the database store behind sticky routing
  (`ConversationState`): get/set the active agent, what it waits
  for, a pending handoff, and the 3-day "don't ask again" after
  the user declines a roadmap update.
- `actions.py` — the `ACTIONS` registry: the 31 chat commands
  (rename/add/delete/reorder milestones, topics, sub-topics;
  tasks; profile; settings; reports; check-in; admin-only
  actions), called by the SmartLocal pattern parser or by LLM
  tool calling — both call the same `run_action`. Destructive
  actions ask first (stored in `PendingAction`). `_refresh_tasks`
  rebuilds the next 7 days of tasks from the Active roadmap after
  an edit, so Today follows the roadmap at once.
- `roadmap_engine.py` — `build_roadmap`: templates (9 curated
  roles in `TEMPLATES`), RAG grounding from the vendored
  snapshots, the LLM draft for goals with no template, style
  handling (Detailed / 80/20 / Custom — still honoured for a
  stored style; new interview builds record `"custom"`),
  validation, saving, and `research_milestone_topics` (the
  Milestone Details guide). `research_roadmap` researches a goal
  in the priority order in `docs/ROADMAP_BUILD.md` §2 — a good
  roadmap already in the database first, then Tavily
  (`knowledge/tavily.py`), then live roadmap.sh + job listings —
  and records what was used (each marked used / failed /
  missing); the vendored snapshots are no longer a research
  source. `draft_phases_plan` drafts the roadmap as validated
  phases JSON (max 2 retries on validation errors) and
  `phases_to_template` maps phases → milestones/items (minutes
  clamped 60–480); the no-template branch of `build_roadmap`
  tries the phases draft first and falls back to the old
  `_draft_llm_plan`. `generate_roadmap_for_user` is the ONE
  pipeline chat and the API share: it creates a
  `RoadmapGeneration` row, walks it through "Searching the web"
  → "Reading sources" → "Building roadmap", and ends it done
  (roadmap linked) or failed (plain error) — never stuck in
  processing. A stored template older than
  `STORED_ROADMAP_MAX_AGE_DAYS = 90` days must be re-validated
  before it is used again. Days carry `practice_session` +
  `interview_questions` + `resources`, built from the day's own
  topics — a day with no topics carries empty fields, never an
  invented practice session.
- `roadmap_schema.py` — the ONE definition of a valid roadmap
  plan: plain dataclasses (`RoadmapPlan` / `RoadmapPhase` /
  `RoadmapModule` / `RoadmapResource`, no Pydantic),
  `validate_roadmap_json(data, allowed_urls)` → `(ok, errors,
  cleaned)` (3–6 modules/phase, 4–10 topics/module, ≥2
  resources/module, no empty fields, no placeholder text, no
  duplicate modules, difficulty/resource-type enums, every
  resource URL http(s) and in the researched URL set), and
  `roadmap_json_schema()` returning the same shape as JSON
  Schema for the frontend.
- `llm.py` — the provider router: `ask_llm(prompt,
  role="reasoning" | "general")` tries configs in order, fails
  over on 429/bad key/overload, logs the switch, and returns
  `None` when every provider fails. Every provider call sends a
  browser `User-Agent` (plain `Python-urllib` was blocked by
  Cloudflare). A 400 is `"auth"` only when the body says the key
  is bad, otherwise `"bad_request"` (a retired model, a malformed
  request) — never retried, never blamed on the key.
- `tools.py` — the tools specialists call (get/update profile,
  save roadmap, today's tasks, mark task status, progress,
  settings). Every tool takes `user_id` first, injected by the
  server — the LLM never supplies it.
- `_models.py` — lazy model lookup, so importing the agents never
  needs Django settings configured yet.
- `prompts/` — `supervisor.md`, `roadmap.md`, `tracker.md`: the
  system prompts. (There is no `portfolio.md` any more — the
  Portfolio agent was removed.)

### `knowledge/` — the RAG library (vendored roadmap.sh data)
- `roadmaps/*.json` — 13 snapshots (frontend, backend,
  data_analyst, ui_ux, devops, ai_engineer, ml_engineer,
  data_science, cyber_security, full_stack, android, qa,
  technical_writer). See `backend/knowledge/README.md` for the
  file shape and the hard video rule. They are reference data
  only now — a build does not research from them (see
  `docs/ROADMAP_BUILD.md` §2).
- `retrieve.py` — `find_roadmap`, `search_nodes`,
  `grounding_text`, `video_url_for_topic`, `fuzzy_goal_score`
  (typo-tolerant matching: ≥ 0.80, and 0.15 clear of the
  runner-up).
- `live_fetch.py` — live research for the Roadmap agent (online,
  honest, never raises): `fetch_roadmap_sh` (the live roadmap.sh
  JSON for a goal) and `fetch_job_requirements` (requirements
  text from public LinkedIn / Indeed search pages). A failed
  fetch returns `None` and the caller falls back to the next
  source — a dead network never breaks a build.
- `tavily.py` — Tavily web research for the Roadmap agent
  (online, honest, never raises): `research_with_tavily(goal)`
  runs 5 varied search queries (5 results each, the fifth
  asking what employers want — job requirements and skills),
  de-dupes by domain, extracts up to 8 pages, and returns
  `{sources, sources_used}` (kind `"tavily"`, status used /
  failed / missing). The key comes from `TAVILY_API_KEY` in the
  environment only, backend only; no key → status `"missing"`
  and the build goes on without it. urllib only, 10s timeout,
  no new dependency.
- `refresh.py` — re-download the snapshots by hand.
  `MANIFEST.json` — what was vendored, from where, when.

### `tests/` — the test suite
One file per area (`test_api.py`, `test_agents.py`,
`test_agents_v2.py`, `test_llm_providers.py`,
`test_chat_sessions.py`, `test_admin_roadmaps.py`,
`test_rag_actions.py`, `test_router_general_questions.py`,
`test_day_overflow.py`, `test_qa_dedupe.py`,
`test_roadmap_customisation.py`, `test_srs_v11.py`, and the
Nov 2026 rework files `test_roadmap_rework.py`,
`test_supervisor_suggestions.py`,
`test_reports_queue_carryover.py`,
`test_roadmap_solidity_audit.py` (68 tests collected across the
four, by `--collect-only` — not a run), plus the v3 roadmap
files `test_roadmap_agent_v3.py` (schema, phases draft and
mapping, the generate service) and
`test_roadmap_generate_api.py` (the generate/progress endpoints
and the throttle).
Tests use SmartLocal / a fake LLM only — never a real API key.
Run: `cd backend && ../.venv/bin/python -m pytest tests/ -q`
(see `docs/RUN_AND_TEST.md` for the last recorded count).

## Frontend (`frontend/`, React + Vite, plain CSS)

- `src/main.jsx` — entry point. `src/App.jsx` — routes: every
  user page goes through the `HunarCareerCoach` shell; `/admin`
  is the separate `AdminPage`; `/llm-providers` redirects to
  `/admin?tab=llm-providers`.
- `src/api.js` — the axios client: base URL from `VITE_API_URL`
  (default `http://localhost:8000/api/v1`), tokens, refresh, and
  403 → PIN screen.
- `src/auth.js` — refresh token in `localStorage`, access token
  (with the `unlocked` claim) in `sessionStorage`.
- `src/index.css` — all the styling, hand-written (no Tailwind).
  Design tokens: background `#070C14`, rail `#0A1220`, card
  `#0F1A2E`, emerald `#10B981` = done, blue `#2563EB` = not done,
  amber = missed. Font: Plus Jakarta Sans.
- `src/components/HunarCareerCoach.jsx` — the app shell: auth
  flow, tab switching, chat state, chat sessions
  (`GET /chat/sessions/`), and the "AI unavailable" / "Offline"
  badge on a reply (`llm_error` / `offline` from the API).
- `src/components/NavigationRail.jsx` — the slim icon rail
  (desktop) and, below the 768px breakpoint, the hamburger button
  + left drawer with the same nav items (names shown on small
  screens only). "Lock Hunar" lives in the rail's user-profile
  menu (and in the drawer footer).
- `src/components/ChatSessionsPopup.jsx` — the conversation list
  on the rail chat icon: New chat on top, rename / pin / delete
  on hover. It only renders — the shell owns the data.
- `src/components/AssistantWidget.jsx` — the small "AI Assistant"
  button.
- `src/components/InputDock.jsx` — the chat composer (fixed at
  the bottom, no hint text, no chip buttons; + opens the file
  picker directly).
- `src/components/CheckinModal.jsx` — the missed-days check-in
  pop-up (Carry Over / Assign Again).
- `src/components/CarryOverPopup.jsx` — the pending-task pop-up
  on the Today page: pending tasks from the last 7 days, one by
  one, "add to today" (copies the task) or decline.
- `src/components/AuthGateway.jsx` — the login / register card.
- `src/components/roadmap/` — the Roadmap page's own components
  (dark-only, no new dependencies): `RoadmapHeader.jsx` (title,
  goal, inline editors, overall progress), `PhaseNav.jsx`
  (jump links to each phase — sticky sidebar on desktop,
  horizontal stepper below 768px), `PhaseSection.jsx` (one
  section per phase = one milestone, with its module cards and
  the milestone edit controls), `ModuleCard.jsx` (one module =
  one milestone item: difficulty badge, hours, topic chips with
  done state, resources, outcomes, project, a done checkbox via
  `PATCH /roadmaps/<id>/progress/`, expandable to the day view),
  `ResourceList.jsx` (a module's resources, free/paid mark),
  `ProgressBar.jsx` (one labelled bar, reused by header, phases
  and modules), `RoadmapSkeleton.jsx` (loading placeholder).
- `src/pages/` — one file per screen: `ChatView.jsx` (follow-up
  suggestion buttons under the latest assistant reply only —
  they hide when the user sends a new message),
  `RoadmapView.jsx` (phases → modules layout from the roadmap's
  `phases` field — see `components/roadmap/` below; the day view
  lives inside each module card, `TopicPanel.jsx` still opens
  from a topic, Timeline / Graph toggle kept, inline
  goal/title/description edits kept, "New roadmap" opens Chat;
  while a generation is running it polls
  `GET /roadmaps/generate/latest/` every 2 seconds and shows
  the three steps with the current one highlighted; no upload
  card and no version-history card — new roadmaps are built in
  Chat; no "My roadmaps" list and no "Set active" — the page
  always shows the Active roadmap),
  `RoadmapGraph.jsx`,
  `TodayView.jsx` (today's tasks from `GET /tasks/week/`; the
  "This week" 7-day strip and the "Your goal" card are gone),
  `DashboardView.jsx` ("Your Progress" at the bottom — the old
  Skills & Progress page, moved here — plus a "Request report"
  button that posts to `/reports/request/`),
  `SettingsView.jsx`, `PinLock.jsx` (6 digit
  boxes, keyboard-first), `AdminDashboard.jsx` (Overview, Users,
  Analytics, Agent Logs, LLM Providers, System Settings tabs),
  `AdminRoadmaps.jsx` (the Roadmaps tab: list/search, upload,
  edit, deactivate/delete, "Build with agent" form),
  `LLMProviders.jsx` (the LLM Providers
  tab), `AdminPage.jsx` (the `/admin` page outside the shell),
  `TopicPanel.jsx` (topic video/docs/sub-topics + AI Tutor chat;
  never shows a provider or model name). There is no
  `ProgressView.jsx` any more — the Skills & Progress page was
  deleted in Nov 2026 and its content moved into the Dashboard.

## What is NOT in the tree any more (do not go looking for it)

- `backend/jobs/` and `backend/billing/` — deleted 23 Nov 2026.
  Builds are synchronous; there is no billing at all.
- `backend/agents/portfolio.py` and `agents/prompts/portfolio.md`
  — the Portfolio agent, removed 24 Nov 2026 (v2 spec).
- `frontend/src/pages/ProgressView.jsx` — the Skills & Progress
  page, deleted Nov 2026 (its content is the "Your Progress"
  section at the bottom of the Dashboard now; the `/progress`
  route and the rail entry are gone too).
- `backend/reports/management/commands/run_scheduler.py` — the
  scheduled-report command, deleted Nov 2026 with the report
  time itself (reports are on demand now — see `reports/` above).
- `frontend/src/pages/StandardsLibrary.jsx` — the Roadmap page's
  standards section, removed 23 Nov 2026 (chat still builds
  standard roadmaps; `GET /roadmaps/standard/` still serves the
  library).
- `frontend/src/components/Layout.jsx` — the old sidebar; the
  shell is `HunarCareerCoach.jsx` + `NavigationRail.jsx` now.
- `backend/src/` — a stray empty `uv init` leftover
  (`backend/src/backend/__init__.py` prints "Hello from backend!");
  it is not part of the app — ignore it.
