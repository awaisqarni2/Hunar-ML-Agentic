# Hunar — Phase 3 Build Contract (READ FIRST, all builders)
## SRS v1.1 update (21 Nov 2026)
This contract now follows **Hunar SRS v1.1** (`~/workspace/your_files/hunar-srs/Hunar_SRS_v1.1_Fixed.docx`), the spec shown to the HOD. Where this file and the old Phase 3 text disagreed, SRS v1.1 wins:
- Durations in **days**, never weeks: `Roadmap.total_days` (default 84), milestones in days.
- `PlanSettings.daily_minutes` default **60**, user-changeable.
  (Nov 2026: the scheduled report is gone — `PlanSettings.report_time`
  was deleted, `run_scheduler` with it; reports are requested on demand
  from the Dashboard. See §14.)
- Task status is only **Pending / Done / Dismissed**. Carry-over creates a new Pending task, never a status.
- Agents run on **LangGraph** with the **LangGraph Postgres checkpointer** for agent memory in the deployed configuration (SQLite/in-memory checkpointer only as the offline dev fallback). SmartLocal offline engine still works with no key.
- **Custom Admin Dashboard** (Users, Analytics, Agent Logs, LLM Providers, System Settings) is the normal admin surface; Django admin is only a superuser technical fallback.
- **No subscription anywhere**: the Subscription model and the whole billing app were DELETED on 23 Nov 2026 (user decision — see §10). There is no /billing/ endpoint and no Subscription table. The User.plan field (Free/Pro/Team) still exists on the account row but is dormant and unused.
- Roadmap style is a stored field (Detailed / Important 80/20 / Custom — still honoured when stored), custom roadmap upload with recommendations, manual roadmap editing (page + chat). The style QUESTION in the interview is gone (Nov 2026, §14): new interview builds record style "custom".

This file is the single source of truth for Phase 3. If two parts disagree, this file wins.
Plan: `~/workspace/your_files/hunar-phase1-plan/Hunar_Phase1_Development_Plan_v2.pdf`
UI mockups (HTML sources + PNGs): `~/workspace/ui-mockups/html/*.html` and `~/workspace/your_files/hunar-ui-phase2/*.png`
Repo root for the build: `~/workspace/hunar/` (backend/ + frontend/ + docs/)

## 0. Non-negotiables
- Simple, plain-English code. Short functions, one job each. A 2-4 line comment at the top of every file, agent node, tool and service: what it does, what it receives, what it returns.
- Everything must run with NO API key and NO Redis/Postgres: SQLite by default (Postgres via DATABASE_URL if set), and a built-in SmartLocal engine when no LLM key is set. In the deployed/HOD configuration the database is PostgreSQL and agent memory uses the LangGraph Postgres checkpointer (see §1); the SQLite path is the offline dev fallback only.
- UI must match the user-uploaded dark design (22 Nov 2026, `~/workspace/user/files/hunar_ai_multi_agent_career_coach_ui_ux.html` — the LOOK only; its content is mock data and must never ship). ONE approved change from before still stands: roadmap item label is "Next" alone (NOT "Next • Blue"). Emerald #10B981 = done, Blue #2563EB (text #60A5FA on dark) = not done, amber #D97706 = missed. Full tokens in §9.
- Never invent a different API. Use §3 exactly.

## 1. Stack
- Backend: Python 3.12, Django 5.2, Django REST Framework, djangorestframework-simplejwt, django-cors-headers. No Celery/Redis required to run the demo: there is NO background job system at all (23 Nov 2026 — the Job model and `backend/jobs/` were deleted, see §10). Roadmap builds and report generation run synchronously inside the request that asked for them: SmartLocal builds take seconds, and an LLM build uses the provider with a timeout.
- Frontend: React + Vite, React Router, Axios, hand-written CSS in `frontend/src/index.css` (NO Tailwind — see §9 for why). FullCalendar/Recharts are OPTIONAL — a clean CSS calendar + div bar charts are acceptable and simpler; do not add a library that breaks the build.
- LLM: `backend/agents/llm.py` provider wrapper. If GEMINI_API_KEY (or GROQ_API_KEY) is set, use it via LangChain; otherwise use SmartLocal (rule-based, curated roadmaps — see §4). LangSmith tracing only if LANGSMITH_API_KEY is set, else log locally. Never crash when keys are missing.
- Agents: a real LangGraph `StateGraph` in `backend/agents/graph.py` with node names supervisor -> roadmap / tracker / settings -> respond. (The Portfolio agent was removed 24 Nov 2026 — v2 3-agent spec, see §13; profile onboarding now belongs to the Roadmap agent, `agents/profile_intake.py`.) Agent memory: LangGraph Postgres checkpointer when `DATABASE_URL` is a Postgres URL (`docker-compose.yml` ships a postgres:16 service for this); SQLite/in-memory checkpointer otherwise. If the checkpointer cannot start, the graph falls back to plain-function nodes — never crash.

## 2. Data models (backend, one app per area is fine — keep it simple: accounts, profiles, roadmaps, tasks, reports, chat, admin_dashboard)
User (AbstractUser + role User/Admin, pin_hash, pin_failed_attempts, pin_locked_until, last_active_at, plan Free/Pro/Team — plan field kept dormant, see §2 note)
Profile (user 1-1, full_name, goal, level Beginner/Intermediate/Advanced, skills JSON, education JSON, onboarding_status, edited_fields JSON)
PlanSettings (user 1-1, daily_minutes default 60, working_days JSON default Mon-Sat, timezone default Asia/Karachi, language default en) — no report_time any more (deleted Nov 2026, §14)
Roadmap (user, title, total_days default 84, version int, status Active/Archived, change_reason, change_summary, sources JSON, style Detailed/80_20/Custom, custom_style text, source Generated/Uploaded)
PendingRoadmapRequest (user, goal, duration_days, daily_minutes, style, custom_style_description, other_goals JSON, awaiting, build_mode, standard_key) — no status field; the row is deleted as soon as the user answers the replace question
Milestone (roadmap FK, title, description, order, start_date, end_date, duration_days, items JSON [{title, description, minutes, video_title, video_channel, doc_title, doc_url, practice}], mistakes_to_avoid, effective_way, details JSON)
DailyTask (user, milestone FK nullable, title, date, minutes, status Pending/Done/Dismissed, completion_method Calendar/Chat/Check-In, verification_score int null, verification_feedback)
DailyReport (user, report_date, assigned, completed, completion_rate, avg_score, streak, summary, tip, summary_type AI/Basic, viewed bool; unique user+report_date)
CheckIn (user, date_from, date_to, reason, choice CarryOver/AssignAgain/null, status Pending/Done, recommendations JSON)
Message (user, role user/assistant, text, language en/ur)
AgentLog (user nullable, agent, event_type, detail — NEVER chat text/passwords/PINs)
SystemSetting (key, value) — lives in `backend/admin_dashboard/models.py` (moved there from the deleted billing app, 23 Nov 2026); keys: weak_window_days=3, weak_threshold=50, weak_cooldown_days=3, default_daily_minutes=60 (the old default_report_time key was deleted Nov 2026, §14)
DELETED 23 Nov 2026 (see §10): Job (the whole `backend/jobs/` app) and Subscription (the whole `backend/billing/` app). There is no /jobs/ or /billing/ endpoint and no jobs_job or billing_* table.

## 3. API — base /api/v1/, JSON, JWT (SimpleJWT). Access token carries `unlocked` claim. PIN design (keep exactly):
- POST /api/v1/auth/register/ {name,email,username,password,pin,pin2} -> creates User+Profile+PlanSettings ONLY. Registration asks for a PIN, never for a goal: Profile.goal starts empty (""), and the goal is set later in chat or in Profile/Settings. Registration creates NO demo content: no roadmap, no tasks, no chats, no stats rows.
- POST /api/v1/auth/set-pin/ {pin} -> 200 {"detail": "PIN set."}. Authenticated only. Change-PIN endpoint (registration itself collects the PIN in the form, pin/pin2): exactly 6 digits, stored hashed like every other PIN flow. 5 digits / letters / 7 digits -> 400.
- POST /api/v1/auth/login/ -> {refresh, access(unlocked=true)} ; refresh token in localStorage, access in sessionStorage (frontend)
- POST /api/v1/auth/refresh/
- POST /api/v1/pin/verify/ {pin} -> new access with unlocked=true; 5 wrong -> lock 5 min
- POST /api/v1/pin/change/ , POST /api/v1/pin/reset/ {password, new_pin}
- GET /api/v1/health/
- POST /api/v1/chat/ {text} -> {reply, roadmap|null, intent, answered_by, confirmation, options, suggestions, llm_error, offline} — SYNCHRONOUS (23 Nov 2026): when a roadmap is built, the finished roadmap object comes back in `roadmap` with the reply. There is no job_id and nothing to poll. `suggestions` is always a list of 2–3 short follow-ups (Nov 2026, §14).
- GET /api/v1/chat/messages/
- GET /api/v1/chat/sessions/ ; POST /api/v1/chat/sessions/ ; GET/PATCH/DELETE /api/v1/chat/sessions/<id>/ — chat conversations: list, create, rename/pin, delete (24 Nov 2026). `POST /chat/` takes an optional `session_id`; omitted = the user's default session.
- (DELETED 23 Nov 2026: GET /api/v1/jobs/ and GET /api/v1/jobs/<id>/ — both are 404 now.)
- GET/PATCH /api/v1/profile/ ; POST /api/v1/profile/cv/ (PDF <=5MB, PyMuPDF if available else pdf text fallback; scanned -> clear error)
- GET /api/v1/roadmaps/active/ ; GET /api/v1/roadmaps/ ; POST /api/v1/roadmaps/ {goal,days,daily_minutes,style,custom_style} -> builds SYNCHRONOUSLY and returns the completed roadmap object directly (201, no job_id; legacy `weeks` accepted, converted days = weeks*7); POST /api/v1/roadmaps/<id>/update/ {reason_text} -> rebuilds synchronously and returns the new roadmap version directly (201)
- PATCH /api/v1/roadmaps/<id>/ {title, goal, style} and PATCH /api/v1/roadmaps/<id>/milestones/<milestone_id>/ {title, description, duration_days, items} — a manual edit saves a NEW roadmap version (reason User Request) and archives the old one.
- POST /api/v1/roadmaps/upload/ multipart file (PDF or .txt, max 5 MB) -> {roadmap, recommendations: [{index, text}]} — roadmap built exactly as written (source Uploaded); POST /api/v1/roadmaps/<id>/recommendations/ {index, accept} — a recommendation is applied ONLY when accept is true.
- GET /api/v1/tasks/?from=YYYY-MM-DD&to=YYYY-MM-DD ; POST /api/v1/tasks/ (manual add, today/future only) ; PATCH /api/v1/tasks/<id>/ {status: Pending/Done/Dismissed} ; DELETE /api/v1/tasks/<id>/ (owner only, today/future) ; POST /api/v1/tasks/<id>/complete/ {method} (kept for compat, maps to Done) ; GET /api/v1/tasks/carryover/ + POST /api/v1/tasks/<id>/carryover/ {action: carry_over|decline} — pending tasks from the last 7 days (Nov 2026, §14)
- GET /api/v1/reports/ ; GET /api/v1/reports/<date>/ ; POST /api/v1/reports/generate/ (for demo/testing) -> generates synchronously and returns the completed report directly (201) ; POST /api/v1/reports/request/ + GET /api/v1/reports/queue/ + GET /api/v1/reports/queue/<id>/ — the on-demand report queue (ReportRequest: queued/processing/done/failed; Nov 2026, §14). There is no scheduled report any more.
- GET /api/v1/checkin/pending/ ; POST /api/v1/checkin/<id>/resolve/ {done_task_ids, reason, choice}
- GET/PATCH /api/v1/settings/ (PlanSettings)
- GET /api/v1/progress/ {roadmap_percent, streak, completion_rate_7d, avg_score, per_day:[{date,rate}], per_milestone:[{title,percent}]}
- Admin: custom Admin Dashboard (React, /admin) is the normal admin surface — tabs Overview, Users, Analytics, Agent Logs, LLM Providers, System Settings, Roadmaps. Backend under /api/v1/admin/ (admin-only): GET /api/v1/admin/users/?search=&status=, PATCH /api/v1/admin/users/<id>/ {is_active}, DELETE /api/v1/admin/users/<id>/ (never your own account), GET /api/v1/admin/analytics/?days=30, GET /api/v1/admin/logs/?user=&agent=&event_type=&from=&to=&errors_only=, GET/PATCH /api/v1/admin/settings/ {weak_threshold, weak_window_days, default_daily_minutes}, GET /api/v1/admin/roadmaps/?search=&page=&user_page= (10 per page per section; standard rows + a read-only user-roadmaps section — every user Roadmap, newest first), POST /api/v1/admin/roadmaps/upload/ (PDF/.txt, max 5 MB), POST /api/v1/admin/roadmaps/build/ {goal, days?, key?, keywords?} — the agent researches a goal and stores it as a StandardRoadmap with source "agent" (Nov 2026, §14), GET/PATCH/DELETE /api/v1/admin/roadmaps/<key>/ (vendored rows: deactivate only, never delete; see §13), GET/PATCH/DELETE /api/v1/admin/roadmaps/users/<id>/ (admin JSON edit of a user roadmap — validated against the phases/modules schema, saved as a new version; delete dismisses its Pending tasks, Done tasks stay), plus the existing /api/v1/admin/llm-providers/ (LLM Providers is a tab inside Admin Dashboard, never a top-level nav entry). Django admin at /admin/ (Django) stays only as a superuser technical fallback.
- Every data endpoint: IsAuthenticated + IsUnlocked (except auth/pin/health) + filter by request.user. Cross-user access -> 404.

## 4. Agents & roadmap engine (backend/agents/)
Nodes: supervisor (classify PROFILE/ROADMAP/PROGRESS/GENERAL/SETTINGS/TASKS) -> roadmap | tracker | settings -> respond (user language). (Portfolio was removed 24 Nov 2026 — v2 3-agent spec, see §13.)
Tools (server injects user_id, LLM never supplies it): get_profile, update_profile, save_roadmap, get_today_tasks, mark_task_status, save_verification, get_progress, update_settings.
SmartLocal roadmap builder (works offline): curated templates for at least Frontend Developer, Backend Developer, Data Analyst, UI/UX Designer, DevOps — each with milestones, items, minutes, video (title+channel), doc, practice, sources (roadmap.sh path, job skills counted, YouTube channels, MDN/official docs). Personalise by days + daily_minutes: scale/split items so total minutes fits days*daily_minutes*working_days/7. Validate in Python: >=1 milestone, minutes fit, no duplicate topics. Save as version, archive old, assign next 7 days of tasks. The builder is `agents/roadmap_engine.build_roadmap(user, ...)` — it runs SYNCHRONOUSLY in the calling request and raises ValueError (plain words) when it cannot build; there is no Job to hand it to any more.
Roadmap style: the style is stored on the Roadmap (Detailed / Important 80/20 / Custom) and the builder honours it — Detailed leaves the plan alone, 80/20 keeps the first 20% of each milestone's items, Custom keeps only items matching the focus words — and a later update/replan keeps the same style unless the user asks otherwise. There is NO style question in the interview any more (Nov 2026, §14): chat asks for skills and daily minutes when not known, then builds, and a new interview build is recorded with style "custom". A roadmap uploaded as a file is built exactly as written, then the Roadmap Agent recommends additions/updates — each applied only if the user accepts it.
Manual roadmap edits (Roadmap page or chat: supervisor passes the edit to the Roadmap Agent) change goal, title, milestone headings/content/items/durations in days, and save a new version (reason User Request).
Verification: consent first, then 1 question from the task topic, score 0-100 (SmartLocal: keyword match; LLM: rubric) + feedback.
Daily report: numbers in Python, summary+tip by LLM if available else template (summary_type Basic).
Weak performance: evaluate_performance(user) in Python — last weak_window_days, completion < threshold OR avg score < threshold, cooldown 3 days -> new roadmap version reason "Weak Performance", built synchronously by build_roadmap (no job). The rule values come from SystemSetting rows in admin_dashboard.
Prompts in agents/prompts/*.md. Every LLM call: timeout, max 2 retries, friendly fallback, AgentLog entry, LangSmith trace if configured.

## 5. Frontend (frontend/, Vite)
Pages (match mockups): Login/Register, PIN lock, Chat (home, with Upload CV; clean composer — no hint text, no chip buttons, + opens the file picker directly; every reply carries 2–3 follow-up suggestions as buttons under the latest reply only), Roadmap (green/blue timeline, sources box, Update button, inline editing, custom-roadmap upload with Accept/Decline recommendations; label "Next" only; durations in days; no upload card and no version-history card — new roadmaps are built in Chat, via the "New roadmap" button that opens Chat; always shows the Active roadmap — no "My roadmaps" list, no "Set active"), Today (today's tasks, add/delete tasks, status only Pending/Done/Dismissed, carry-over creates a new Pending task; the "This week" strip and "Your goal" card are gone), Dashboard (with the "Your Progress" section at the bottom and a "Request report" button), Report, Check-in modal, Profile & Settings (daily minutes default 60), Admin Dashboard (Overview, Users, Analytics, Agent Logs, LLM Providers, System Settings, Roadmaps — all real custom pages), plus Django admin link only as a fallback note. (The Skills & Progress page was deleted Nov 2026, §14; there is no scheduled report time any more.)
Auth flow: refresh token localStorage, access+unlocked sessionStorage; if refresh exists but no unlocked access -> PIN screen only.
API base: VITE_API_URL (default http://localhost:8000/api/v1). NO polling: POST /chat/ and POST /roadmaps/ return the finished roadmap in the same response — read `roadmap` from it and refresh roadmap/tasks from that. There is no /jobs/ endpoint to poll (it is 404).
Design tokens (new dark design, 22 Nov 2026 — `frontend/src/index.css`):
background #070C14, rail #0A1220, card #0F1A2E, card hover #14233D, border rgba(255,255,255,0.08), emerald #10B981 (emerald glow rgba(16,185,129,0.2)), user bubble #111E33, AI bubble #0F1929, font Plus Jakarta Sans (300–800, Google Fonts link in `frontend/index.html`). Dark theme throughout. Slim icon rail (w-20, "H." mark, icon nav + hover tooltips, avatar/popover at bottom) replaces the old 248px navy sidebar. Glass panels/docks with backdrop blur. Rounded-2xl cards, emerald gradient buttons (emerald-500 → teal-400, dark text). Emerald = done, blue = not done, amber = missed.

## 6. Scheduler & demo helpers
- Reports are ON DEMAND, not scheduled (Nov 2026, §14): the Dashboard's "Request report" button posts to `POST /api/v1/reports/request/`, which queues a `ReportRequest` (queued/processing/done/failed) and the Dashboard polls `GET /api/v1/reports/queue/<id>/`. The old `run_scheduler` command and the `report_time` setting are DELETED. For the demo, `POST /api/v1/reports/generate/` and `python manage.py simulate_days <username> <days>` (moves tasks/last_active back) must work.
- `python manage.py seed_demo` — creates admin (admin/admin123, PIN 123456) + demo user ayesha (ayesha/demo1234, PIN 123456) with profile, 84-day Frontend roadmap, tasks, some history, one report.
- `python manage.py createsuperuser` must still work.

## 7. Docs & tests (required, not optional)
- README.md (setup <15 min, run backend :8000 + frontend :5173, demo script, accounts), docs/CODE_GUIDE.md (request flow, graph, synchronous build flow, where each rule lives, how to add a tool/screen/plan limit), docs/ARCHITECTURE.md
- pytest: at least PIN lockout, PIN set-pin (exactly 6 digits), assign_tasks (long item, non-working day, carry-over, re-run), weak-performance rule, cross-user 403, roadmap validation, synchronous roadmap build (POST /roadmaps/ and POST /chat/ return the finished roadmap, no job_id), /billing/ + /jobs/ are 404, register creates no goal and no demo content. FakeLLM/SmartLocal in tests — never a real API key.
- .env.example (no real keys). .gitignore (venv, .env, node_modules, __pycache__, db.sqlite3).
- Deliverable at the end: a RUNNING system verified by: backend health + login + PIN + chat + synchronous roadmap build (roadmap object back in the same response) + tasks + report generate + seed_demo, with the exact commands + output in a VERIFY.md file.

## 8. Roadmap-solid update (22 Nov 2026)
- Two ways to build: **Industry Standard** or **Customised**. Chat asks
  "Industry Standard or Customised?" first. Standard builds the curated
  template for the goal exactly as it is; Customised builds around the
  user's skills and daily minutes. (The style question is gone — Nov 2026, §14: new interview builds record style "custom".)
- Standard library: 9 curated templates in `agents/roadmap_engine.py`
  (frontend, backend, data_analyst, ui_ux, devops, ai_engineer,
  ml_engineer, data_science, cyber_security), each with milestones,
  topics, sub-topics, docs and practice. `GET /api/v1/roadmaps/standard/`
  lists them; `POST /api/v1/roadmaps/` takes `build_mode`
  (`standard`|`customised`) + `standard_key`. Roadmaps store `build_mode`
  and `standard_key` (migration 0005).
- Roadmap page: Timeline / Graph toggle. Graph (`RoadmapGraph.jsx`)
  shows milestones as columns left to right with SVG connectors.
  A Standards Library section lists the standard roadmaps to use or
  customise. Clicking a topic opens a docked panel (`TopicPanel.jsx`).
- Topic panel: Done / Learning toggle at the top, topic name, a playable
  YouTube video, free doc resources, sub-topics, practice, and an AI
  Tutor chat below that asks through `POST /api/v1/chat/`.
- Topic endpoints: `GET /api/v1/roadmaps/<id>/milestones/<milestone_id>/topics/<item_index>/`
  returns the topic (video, docs, sub-topics, practice, status, tasks);
  `POST .../topics/<item_index>/status/` takes `{"status": "Done"|"Learning"}`
  and marks that topic's tasks Done / back to Pending.
- Video rule: only a real, checked YouTube URL is ever embedded
  (`video_url`); everything else has `video_url: null` and the panel
  shows a YouTube search link instead. Never guess a video URL.
- Known gap (22 Nov 2026, see VERIFY.md): the tutor chat sends
  "About the topic '...' in my ... roadmap: <question>" to chat, but the
  chat classifier sees the word "roadmap" and starts a roadmap build
  instead of answering. The tutor question never reaches the answer
  path, with or without a live LLM key.
## 9. Dark-design restyle (22 Nov 2026) — look only, no API/route change
- Design source: the user-uploaded single-file prototype
  `~/workspace/user/files/hunar_ai_multi_agent_career_coach_ui_ux.html`
  (Tailwind CDN + Lucide + Google Fonts in the prototype). Only its LOOK
  was copied — its content (AI Engineer, "Day 12", FlashAttention, vLLM,
  fake chats) is mock data and ships nowhere. Every screen stays wired
  to the real API data (demo user ayesha, real roadmaps/tasks/progress).
- Implementation choice: **hand-written CSS, NOT Tailwind.** The frontend
  had no Tailwind and every page already used named CSS classes in
  `index.css`; adding Tailwind to Vite 8 would have meant installing a
  new toolchain dependency and rewriting every className to utilities —
  high churn, high regression risk, for zero user-visible gain. The
  exact design tokens live as CSS variables in `index.css`; no CDN
  scripts run at runtime. Font: Plus Jakarta Sans via a `<link>` in
  `frontend/index.html` (Google Fonts; falls back to system sans offline).
  No new runtime dependency was added.
- Layout: `components/NavigationRail.jsx` is now the slim icon rail — w-20,
  "H." logo mark (click = home), icon nav with hover tooltips, user
  avatar + popover at the bottom (name, goal, email, Edit Profile,
  Career Goal, Lock Hunar, Log out, Django admin fallback link). Routes, auth gate,
  check-in modal and the admin-only nav entry are unchanged.
  Below 768px the rail is hidden and a hamburger button (top right)
  opens a left drawer with the same nav items (24 Nov 2026, §13).
- Auth gateway: `pages/Login.jsx` and `pages/PinLock.jsx` use the
  design's one-card gateway — left branding column ("Your Multi-Agent
  Career Co-Pilot" + generic mini agent status cards) and right Sign In /
  Create Account toggle pills. ADAPTATIONS: (a) login is by USERNAME +
  password, not email — the design's email field is a username field
  (demo accounts ayesha/demo1234, admin/admin123 still work); (b) PIN
  lock is unchanged behaviourally — 6 boxes, type / Backspace / arrows /
  paste / Enter / auto-submit at 6 digits, on-screen keypad kept;
  (c) registration still creates a real account via the real API and
  logs straight in; the design's "Target Role" select was NOT added —
  the register API takes no role; (d) the chat composer stays clean —
  fixed at the bottom, no hint text, no chip buttons above it, + opens
  the file picker directly; (e) emerald = done, blue = not done — the
  design marks the next/not-done item in blue, same as before;
  (f) the design's chat history popover was OMITTED at the time — Hunar
  then had no multi-session chat API (`GET /chat/messages/` was one
  stream), so there was no real history to show; showing the
  prototype's fake chats was never an option. That changed on
  24 Nov 2026 (§13): chat sessions now exist (`ChatSession`,
  `GET /chat/sessions/`), and the rail chat icon opens the real
  conversation list (`ChatSessionsPopup.jsx` — New chat on top,
  rename/pin/delete). Its quick prompts WERE kept as starter cards on
  the empty chat — each one sends a real message through `POST /chat/`.
  The chat header gained a generic "Multi-Agent Active" status pill.
- Per page (all look-only; same endpoints, flows and data): Login /
  Register (gateway, username field, password show/hide); PIN lock
  (gateway, dark 6-box PIN); Chat (glass header, #111E33 user /
  #0F1929 AI bubbles, glass-dock composer, emerald gradient send
  button, real quick-prompt starters, Replace old roadmap / Keep old
  buttons; no style buttons any more); Today (dark task cards, today's tasks, month grid
  with emerald today outline, detail drawer); Roadmap (dark timeline
  + graph view + docked topic panel + standards library, all unchanged
  in behaviour — Standard vs Customised, Replace old roadmap vs Keep
  old, milestone Details, topic Done/Learning, video, docs, AI
  Tutor, upload, inline editing; the Roadmap page always shows the
  Active roadmap (no "My roadmaps" list, no "Set active"); Dashboard
  (dark stat cards, tasks, next milestone, "Your Progress" section
  at the bottom, "Request report" button); Reports (dark
  numbers + lists); Settings (dark profile + sliders, 60 min; no
  report time any more);
  Check-in modal (dark overlay/card); Admin Dashboard (same dark
  aesthetic, all 6 tabs, LLM Providers stays a tab inside it).
- Hunar NEVER names a model/provider in user-facing output — kept
  everywhere, including the new "AI Tutor" and agent labels, which are
  generic ("Hunar", "AI Tutor", "Career Strategist Agent",
  "Technical Mentor Agent"). Provider/model names appear only in the
  admin-only LLM Providers tab, where managing them is the feature.
- The old light-theme tokens (navy #0F2040 sidebar, teal #0E9F8A,
  bg #F1F5F9) are gone from the UI. Old class names in `index.css`
  (`.sidebar`, `.auth-left`, `.auth-card`, …) are kept as harmless
  dark-styled fallbacks where they still exist; no JSX uses them.

## 10. Synchronous builds — Job + Subscription deleted (23 Nov 2026)
- **Decision**: the user chose the careful split for billing and the synchronous replacement for jobs. `backend/billing/` (Subscription model + GET /billing/ + Free-subscription creation on registration) and `backend/jobs/` (Job model + thread runner + GET /jobs/ + GET /jobs/<id>/) are DELETED — removed from INSTALLED_APPS and urls.py, directories removed.
- **SystemSetting split first**: SystemSetting was the only LIVE model in billing (Admin Dashboard System Settings tab + the reports weak-performance rule read/write it). It moved to `backend/admin_dashboard/models.py` BEFORE Subscription was deleted — same two fields (key, value). Migration `admin_dashboard/0002_copy_settings_from_billing` copies any existing billing_systemsetting rows into the new table on old databases, then drops the old billing tables; on a fresh database it does nothing. The two readers were updated: `admin_dashboard/serializers.py` + `views.py` import it from `.models`, and `reports/services.py` reads it via `_models.model("admin_dashboard", "SystemSetting")`.
- **Synchronous replacement (not just deletion)**: roadmap builds and report generation run inside the request that asked for them. `agents/roadmap_engine.build_roadmap(user, goal, days, ...)` replaces `build_roadmap_for_job(job, ...)` — same engine, same arguments, but it takes a User (not a Job), returns the Roadmap row, and raises ValueError in plain words on failure. `reports/services.generate_daily_report` was already synchronous; `evaluate_performance` now replans by calling `build_roadmap` directly. (The `run_scheduler` command named here was itself deleted Nov 2026 with the scheduled report — §14; reports are on demand now.) The chat flow (`agents/roadmap.py` + `agents/graph.py` + `chat/views.py`) builds in the request and returns `{reply, roadmap, intent, ...}` — the "Replace old roadmap" answer builds at once and returns the finished roadmap.
- **Chat Message.job FK deleted too**: `chat/models.py` no longer has a job field, and `chat/migrations/0002_drop_legacy_job` drops the old jobs_job table + chat_message.job_id column (dropping the job_id index first — SQLite refuses DROP COLUMN on an indexed column) on old databases.
- **Register**: no goal, no demo content (see §3). PIN is collected in the register form itself (pin/pin2); change it later with POST /api/v1/auth/set-pin/ (see §3).
- **Auth semantics (unchanged, pinned)**: expired access token -> 401 (SimpleJWT); PIN-locked session (access token without unlocked=true) -> 403 with detail "PIN locked — unlock with your PIN to continue." (the word "lock" is what the frontend keys on); not-an-admin -> 403 with "Admin only." / "You do not have permission to perform this action." (no "lock" in it). GET /api/v1/admin/llm-settings/ is the frontend's admin check: 403 for non-admins (expected, handle once, do not loop), 200 for admins.
- **Migrations**: `admin_dashboard/0001_initial` (SystemSetting table) + `0002_copy_settings_from_billing` (copy + drop old billing tables); `chat/0002_drop_legacy_job` (drop jobs_job + job_id column). `chat/migrations/0001_initial` was edited to drop its ('jobs', '0001_initial') dependency and the job field — the jobs app no longer exists, so the dependency could not stay. Fresh databases never create the deleted tables.

## 11. RAG knowledge base + day-level roadmap + supervisor chat actions (23 Nov 2026)
Verified independently 23 Nov 2026 (see VERIFY.md): backend suite 234 passed, frontend build passes. The day-plan overflow blocker found in that verification (§11.5) is FIXED as of 23 Nov 2026 — read §11.5 for the method before building on the day view.

### 11.1 Roadmap knowledge base (RAG over vendored roadmap.sh data)
- **Decision**: the LLM drafts roadmaps from correct, detailed content, not from memory. The knowledge base is 13 roadmap.sh snapshots VENDORED in the repo (`backend/knowledge/roadmaps/*.json`, manifest `backend/knowledge/MANIFEST.json`, refresh script `backend/knowledge/refresh.py` — re-fetch from `https://roadmap.sh/<slug>.json`, source repo now `nilbuild/developer-roadmap`). No fetch happens at request time; no network, no key needed. Counted from the files 23 Nov 2026: **256 topics, 1,372 sub-topics, 2,513 resource links** (the Phase 1 report's 252 / 1,362 / 2,273 was understated — the manifest agrees with the files). Keys: frontend, backend, data_analyst, ui_ux, devops, ai_engineer, ml_engineer, data_science, cyber_security, full_stack, android, qa, technical_writer. Note the uneven depth: data_science has 10 topics but 0 sub-topics and only 6 links; cyber_security has 6 topics but 291 sub-topics.
- **Retrieval** (`backend/knowledge/retrieve.py`, plain Python, no embeddings): `find_roadmap(goal)` (phrase match, longest phrase first — "data science" must not fall through to "data analyst"), `search_nodes(key, query, limit)` (keyword/BM25-style rank over topic + sub-topic titles, ties keep roadmap.sh order), `roadmap_topics_in_order(goal)`, `grounding_text(goal, query)` (plain lines for an LLM prompt), `video_url_for_topic(goal, topic)`. **Video rule (HARD)**: only a vendored link with kind "video" and a `youtube.com/watch` URL may ever be embedded as `video_url`; everything else gets `video_url: null` and the panel shows a YouTube search link. Nothing ever invents a URL.
- **Wiring into the engine** (`backend/agents/roadmap_engine.py`): `_draft_llm_plan` feeds `grounding_text(goal, limit=10)` into the LLM prompt; `research_milestone_topics` grounds the milestone guide with `grounding_text(goal, query=milestone.title)`. `_enrich_with_vendored(template, goal)` gives every template item whose title shares words with a vendored topic that topic's real sub-topics as an explicit `"subtopics"` list — it NEVER appends items and NEVER changes titles, order, minutes or item count. Goals with a vendored snapshot but NO curated template (Full-Stack, Android, QA, Technical Writer) build straight from the snapshot via `_vendored_template` — vendored topics in order, grouped ~6 per milestone, milestone named after its first topic so no heading is invented — but ONLY as a customised build: a standard build for one of those goals refuses (the vendored rows left the library with migration 0010), and `build_standard_plan` (admin "build with agent") drafts those goals with the LLM instead; a goal with no vendored snapshot and no template goes to the LLM draft, never silently to another goal's roadmap.
- **Description**: `Roadmap.description` is exactly 3 lines (`build_description`, migration `roadmaps/0006_roadmap_description.py`, backfilled for old roadmaps). Line 1: what it is + length; line 2: ground covered; line 3: style + practice. Editable by hand (PATCH).

### 11.2 Five-level hierarchy — Roadmap → Milestone → Day → Topic → Sub-topic
- **Days are DERIVED, there is no Day model.** `backend/tasks/services.py`: `roadmap_day_plan(user, roadmap)` lays out each milestone's items over its date range with the same `plan_schedule()` splitter `assign_tasks()` uses, from the same facts (milestone items + dates + PlanSettings daily minutes + working days). `milestone_for_day(user, roadmap, day_number)` maps a 1-based day number to its milestone. The Roadmap page and the task list therefore always agree about which topic belongs to which day. A day with no topics (non-working day, or past the last item) still appears, with an empty topics list; day_number counts 1..total_days across the whole roadmap, gapless. Missed-day roll-forward (Nov 2026): a past day inside the 7-day carry-over window whose topics are still unfinished is marked `status: "carried"` with `carried_to_day`, and those topics move to the next day in the same milestone (marked `carried`, `carried_from_day`); dates never shift and day numbers stay 1..N — the same rule as the carry-over popup, derived from the same task state, so the two can never conflict.
- **Nested API**: `GET /api/v1/roadmaps/<id>/` returns title, description (3 lines), milestones → `days` → topics → subtopics: each day `{day_number, date, status, carried_to_day, topics: [{index, title, description, minutes, status, carried, carried_from_day, video_title, video_channel, video_url, doc_title, doc_url, practice, subtopics: [{index, title, description, status}]}]}`. Topic status comes from the user's real tasks (Done only when every task for the topic is Done); a sub-topic shares its topic's status — there are no per-sub-topic tasks. `video_url` is a real verified YouTube link only, else null.
- **Panels**: `GET .../milestones/<mid>/topics/<idx>/?day=<n>` and `GET .../topics/<idx>/subtopics/<sidx>/?day=<n>` return the topic/sub-topic with `video: {title, channel, url, search_url}` (search_url always present), docs, sub-topics, practice, status, tasks, plus `day_number`/`date` when `?day=` is given. A sub-topic has no video of its own — it shares its topic's.
- **Frontend** (`RoadmapView.jsx`): milestone → day → topic → sub-topic toggles (chevron ▸/▾, current milestone open by default, toggle state keyed by position not id), reads `m.days`, `day.day_number`, `t.index`, `s.index` — exactly the nested serializer's field names. TopicPanel.jsx: sub-topic panels, clickable sub-topics, `?day=` param, Done/Learning toggle works for sub-topics, iframe only for a real `video.url`, else the search link.

### 11.3 Editing — every edit saves a NEW version
- **Endpoints** (all owner-only, cross-user id → 404; every one returns the NEW roadmap row with NEW ids): PATCH `/roadmaps/<id>/` {title, description, goal, style}; PATCH/DELETE `/roadmaps/<id>/milestones/<mid>/` (+ `order`, 0-based), POST `/roadmaps/<id>/milestones/`; POST `/roadmaps/<id>/milestones/<mid>/days/<day>/topics/` (the day must belong to that milestone, else 400), PATCH/DELETE `.../topics/<idx>/` (+ `order`), POST `.../topics/<idx>/subtopics/`, PATCH/DELETE `.../topics/<idx>/subtopics/<sidx>/`. All save a new version with reason "User Request" (via `roadmaps/versions.py:new_version_from`) and archive the old one — the old row is never overwritten. Verified live 23 Nov 2026: PATCH title id 54 → new id 55, v5 → v6.
- **Frontend rule**: `saveEdit()` in RoadmapView.jsx takes the new roadmap from the reply (`data.id ? data : data.roadmap`) and points the page at it (`setRoadmap(rm)`); it never keeps showing the old id. `window.confirm` before deletes.
- **Chat edits return `roadmap: null`** (`agents/graph.py` — both the `_try_roadmap_edit` path and the `handle_command` action path). The frontend therefore does NOT read a roadmap from a chat-edit reply: `HunarCareerCoach.jsx` bumps a `dataVersion` counter after EVERY successful chat reply, and TodayView/RoadmapView re-fetch quietly on `refreshKey` change. API-level proof 23 Nov 2026: a chat rename moved the Active roadmap id 51 → 52 (v2 → v3) and the new title read back from `GET /roadmaps/active/`.

### 11.4 Supervisor actions — the system, commanded in chat
- **One action layer** (`backend/agents/actions.py`, 31 actions in the `ACTIONS` registry with `ACTION_PARAMS` + `ACTION_DESCRIPTIONS` so the two calling paths can never drift apart): rename/add/delete/reorder milestones; rename/add/delete/move topics (move = to a day number); rename/add/delete sub-topics; roadmap title/description/active/delete; add/delete/mark tasks Done/Dismissed; set profile (goal, level, skills, full name), add skill; change settings (daily minutes 15–480); generate report; submit check-in; admin list users / show system settings (admin-only); read-only shows (tasks, goal, progress, roadmap, settings). Building a NEW roadmap stays on the existing interview flow — actions are for commands about things that already exist.
- **Two calling paths, same functions**: (a) SmartLocal, no key — the `parse_command` pattern parser (tried first, deterministic); (b) a real provider — `try_llm_command` → `ask_llm_with_tools` in `llm.py` (tool/function calling; the model picks ONE action, we run it via `run_action`). Both call `run_action(user, name, params)`; neither re-implements an action. Multi-part commands ("rename X and mark task 1 done") run each part in order. Tutor questions (`About the topic '...'`) and roadmap-build asks are never parsed as commands.
- **Safety**: destructive actions (delete roadmap/milestone/topic, dismiss all of today's tasks) ASK FIRST — one short confirmation question ("Delete the 'X' topic? Reply yes to confirm."), stored in the `chat.PendingAction` row (migration `chat/migrations/0003_pendingaction.py`, survives a refresh); "yes" runs it, "no" cancels it. Ambiguous references ("rename that milestone") ask ONE clarifying question instead of guessing, and the next message answers it. Admin-only actions from a non-admin are refused in chat with exactly "Only an admin can do that." (verified live 23 Nov 2026: `list users` as a non-admin). Every action filters by request.user; every reply is plain words; no model or provider name ever appears in chat output; actions are logged to AgentLog (action name only — never chat text or PINs).

### 11.5 FIXED (23 Nov 2026): the day view no longer drops topics
- **What happened**: `personalise_plan` scaled every item's minutes by `budget / raw_total` so total minutes exactly equal the whole-roadmap budget, then spread milestone dates EVENLY (`span_days = round(days / len(milestones))`) regardless of each milestone's minutes. A milestone whose scaled minutes exceed its span's working-days budget lost its last item(s) from the day view: `roadmap_day_plan` → `plan_schedule` stopped at the span end (`planned_days < days_ahead`) and the overflow item got no day at all. The item still existed in `milestone.items` — but the Roadmap page renders days → topics, so it was invisible there, and the topic panel / status toggle for it were unreachable from the page.
- **Measured before the fix** (23 Nov 2026, throwaway users, live API + in-process builds, 60 minutes a day): Full-Stack 84d — 3 of 19 vendored topics missing from every day (Tailwind CSS, JWT Auth, GitHub Actions; the last item of each 6-item milestone); Frontend 84d — 2 missing (both practice-project topics); Frontend 28d — 1 missing (CSS practice project: portfolio site). Backend 84d and Data Analyst 84d happened to fit (0 missing). Same mechanism for edits: "add topic to day 5" in chat replied "Added … to day 5" and saved the topic into the milestone's items, but when that milestone's span was already full the topic appeared on NO day (verified live: in items of 'HTML and CSS foundations', in day topics: none, day 5 unchanged).
- **The fix — one shared helper, used in three places** (`backend/tasks/services.py`: `allocate_spans` + `_proportional_shares`; the spans are never computed a second way anywhere):
  - Each milestone gets a share of the roadmap's WORKING days in proportion to its minutes (its share of the roadmap's total minutes), by largest remainder — whole working days first, then the leftover days go one each to the milestones with the biggest fractional share — with every milestone getting at least 1 working day when there are enough working days to go round. A span then covers the calendar days from its first working day to its last, so the spans tile the roadmap exactly: gapless, no overlap, day_number counts 1..total_days. When there are fewer working days than milestones (a very short roadmap) the spans fall back to a proportional split of the calendar days, still at least 1 day each.
  - `personalise_plan` (`agents/roadmap_engine.py`) stores the proportional dates at build time. Scaling behaviour, the 3-line description, the 5-level hierarchy, RAG grounding and the Standard vs Customised flow are all unchanged.
  - `roadmap_day_plan` (`tasks/services.py`) RE-DERIVES the spans from the milestones' CURRENT minutes on every read, using the same helper — the stored start/end dates are only the anchor for the roadmap's first day, never trusted for a span. That is what heals roadmaps built BEFORE this fix with no data migration, and what makes an edit show at once: adding a topic changes its milestone's minutes, so the next read re-derives the spans and the topic lands on a day.
  - `new_version_from` (`roadmaps/versions.py`) re-stamps the stored dates the same way after an edit (`_restamp_dates`), so the milestone header on the Roadmap page — which shows the stored dates — always matches the derived day view. One exception: an edit that sets an explicit `duration_days` keeps the stored dates exactly as the patch set them (the user asked for those lengths; the existing test pins this).
- **The invariant**: EVERY item appears on exactly one day inside its own milestone's span, for every build. Rounding can never silently drop an item again, because `plan_schedule` gained an `allow_overflow` flag (default False): `roadmap_day_plan` passes True, so a milestone whose minutes still cannot fit its span (rounding, or a short roadmap) puts its last items on the span's last working day, over-full, instead of dropping them — an over-full day is honest, a missing topic is not. `assign_tasks` keeps the default False, so the 7-day task window is unchanged: items beyond it become due later, never piled onto day 7 as tasks.
- **Measured after the fix** (same six builds, same method): Full-Stack 84d 0 of 19 dropped, Frontend 84d 0 of 28, Frontend 28d 0 of 28, Frontend 14d 0 of 28, Backend 84d 0 of 24, Data Analyst 84d 0 of 16. Full backend suite 255 passed, 0 failed (234 old + 21 new regression tests in `backend/tests/test_day_overflow.py`); frontend build passes. See VERIFY.md §5 (fixed).
- **Known limits (not fixed here)**: an explicit `duration_days` edit changes no minutes, so it moves the stored dates (and the milestone header) but not the day boundaries — the day view is minute-derived, so a duration edit that changes no minutes does not move the day boundaries. The SRS v1.2 draft does not state how milestone dates are spread, so it needed no change for this fix. A 7-day Frontend build is still impossible (28 items at the 15-minute floor need 420 minutes against a 360-minute 7-day budget — the pristine tree rejects it in `validate_plan` too); the shortest honest Frontend case is 14 days. A roadmap with more milestones than days cannot give every milestone its own day; the extra milestones' topics still appear, on the roadmap's last day under their own milestone, rather than vanishing.
- **FIXED alongside it (23 Nov 2026) — QA Engineer could not be built at all**: the vendored `qa.json` lists "Repo Hosting Services" twice, and `validate_plan` rejects duplicate item titles globally, so `POST /roadmaps/` for QA answered 400. Fixed by de-duplicating at conversion time in `_vendored_template` (`agents/roadmap_engine.py`) — never by editing the vendored file, or the next refresh would bring the duplicate back: first occurrence wins, a later one merges its sub-topics (new ones only, in order) and links (new URLs only) into it, so no content is lost; each topic's own sub-topics are de-duplicated too. All 13 snapshots now convert with no duplicate item titles. Live proof: QA 84d builds 201 with 18 items and 18 distinct topics on days, zero dropped. Also fixed the wording the day-overflow verification flagged: chat "add topic to day 5" used to reply "Added … to day 5" while the topic landed on the milestone's last day — `action_add_topic` (`agents/actions.py`) now reads the derived day plan after saving (new helper `_day_of_topic`, matched by milestone position + item index) and names the actual day (live: "Added the 'Live Check Topic' topic to day 27"); the page endpoint's version note no longer promises the requested day either (`roadmaps/views.py`). Tests: `backend/tests/test_qa_dedupe.py` (6 new); full suite 261 passed, 0 failed. See VERIFY.md §6.

## 12. Admin page scroll, provider-key failures, offline fallback, typo goals, Standards section removed (23 Nov 2026)

### 12.1 FIXED — the Admin LLM Providers page would not scroll (Issue 1)
- **Root cause**: `frontend/index.html` put `h-screen overflow-hidden` on `<body>`. The workspace shell (`HunarCareerCoach`) is `h-screen` + `overflow-hidden` itself and scrolls inside its own `#content-container`, so it never needed the body locked — but `/admin` (`AdminPage`) sits OUTSIDE the shell and has no scroll container of its own, so it relies on normal document scrolling. The locked body clipped everything below the fold on the LLM Providers tab: the provider list and the add-provider form were unreachable.
- **Fix**: body class is now `min-h-screen` (no `h-screen`, no `overflow-hidden`). `min-h-screen` keeps the dark background covering short pages while tall pages scroll like a normal web page. The change is guarded by a comment in `index.html` — do NOT put `h-screen` or `overflow-hidden` on `<body>` again.
- **Verified**: frontend build passes; the built `dist/index.html` carries `min-h-screen` and no locked-body class. A live browser scroll check on the real admin page was NOT possible for the verifier (no browser in this session) — the user must open `/admin` and scroll the LLM Providers tab (see VERIFY.md §7).

### 12.2 FIXED — the saved key, the reasoning model, and swallowed provider errors (Issue 2a)
- **What was wrong**: the roadmap draft used the reasoning model `gemini-2.5-pro`, which returns 404 for newer API keys, while the admin Test button only checked the general model — so a key could pass Test and still fail every roadmap build. A 404 was classified as kind `"network"` and retried 3×, then swallowed with no log anywhere, so the failure came back as the generic "no LLM provider answered". The Gemini key was also sent in the URL query string (`?key=...`), which lands in server logs, proxies and error reports.
- **Fix** (`backend/agents/llm.py`, `backend/llm_providers/catalog.py`, `backend/llm_providers/services.py`):
  - 404 is its own kind `"not_found"` — never retried, never called "network". Timeouts are their own kind `"timeout"` (including a timeout wrapped as a URLError) and get at most 1 retry instead of 3.
  - When every config fails, the failure is recorded: `last_llm_error()` holds `{kind, message, provider, model}` (never the key) and an AgentLog `"failed"` row is written (`llm-router`, provider + model + reason, never the key). Before this, a total failure left no record at all.
  - The Gemini key now travels in the `x-goog-api-key` header in both `_call_gemini` and `_call_gemini_with_tools`, never in the URL.
  - The catalog now recommends `gemini-2.5-flash` for BOTH jobs (reasoning and general): live findings in Nov 2026 are that `gemini-2.5-pro` 404s for newer keys and `gemini-3.5-flash` timed out on every call with one live key while `gemini-2.5-flash` answered in seconds. The other two models stay listed, marked not recommended, with notes.
  - The Test button now makes one live call per job the config is used for (chat + roadmaps when the models differ) and names the failing job and the real reason in its detail; both jobs must answer for the test to pass.
- **FIXED after independent verification (23 Nov 2026) — HTTP 400 (invalid key) is now "auth", not "network"**: Google answers an invalid Gemini key with HTTP **400** "API key not valid", and `_post_json` used to map every HTTP error that was not 404 / 429 / 401 / 403 / 5xx to kind `"network"` — so a 400 landed as "network" and the Test button and chat both said the provider "could not be reached" while the provider had explicitly rejected the key. `_post_json` (`agents/llm.py`) now maps 400 / `API_KEY_INVALID` / "API key not valid" to kind `"auth"` (never retried — a bad key will not fix itself — and the plain reason for it already says the key was rejected); `_plain_live_error` (`llm_providers/services.py`) no longer names 401/403 in its sentence, so it stays true for 400 too. Live proof with a fake key against the real Google API: Test detail "The provider rejected the key — check the key is correct and still active."; chat for an unknown goal "… the provider rejected the saved key — check the key is correct and still active." Tests: 2 new in `backend/tests/test_provider_key_and_typo_fallback.py` (faked-400 mapping + router-level auth); full suite 302 passed, 0 failed. See VERIFY.md §7 (discrepancy section, now fixed).
- **Refined 23 Nov 2026 (commit a4fd775):** a 400 is `"auth"` ONLY when the provider's answer says the KEY is bad (Gemini: "API key not valid"). Any other 400 — a retired/unknown model, a malformed request — is its own kind `"bad_request"` ("check the model name and the request, not the key"), never retried. The same commit fixed the key loss on edit (a masked display value sent back is dropped, never stored over the real key) and added model validation on save (a model that is not in the catalog for that provider is a 400 naming the recommended pick). Tests: `backend/tests/test_provider_masked_key_and_bad_request.py`.

### 12.3 FIXED — offline fallback: a dead provider cannot break a template build (Issue 2b)
- **Rule now**: a curated-template or vendored build NEVER calls the provider at all — the LLM is only asked when no template and no vendored roadmap match. A goal with no template at all now fails with the REAL provider reason in plain words (`_plain_provider_reason` in `agents/roadmap_engine.py`, from `last_llm_error()`, no model or provider name in the user-facing text) instead of the generic "no LLM provider answered".
- **`_finish_setup` guard** (`agents/roadmap.py`): the old guard blocked the build whenever no provider was configured and no curated template matched. It now also checks the vendored snapshots (`find_roadmap`), so a vendored-only goal (e.g. Android) builds fully offline with no provider configured; only a goal with no template AND no vendored roadmap AND no provider gets the clarifying question instead of a wrong roadmap.

### 12.4 FIXED — typo-tolerant goal matching (Issue 2c)
- **New scorer** (`backend/knowledge/retrieve.py`): `fuzzy_goal_score` — Damerau-Levenshtein per word (an adjacent letter swap costs 1), exact word = 1.0, one edit = 0.8 (words of 3+ letters only, so "ai" can never fuzzy-match "ui"), two edits = 0.6 (words of 6+ letters only); a goal word scores against its BEST candidate word and the scores are averaged; up to 2 stray LEADING words are dropped ("But AI Enginer" → "AI Enginer"). A goal matches only when the best score is ≥ 0.80 AND beats the runner-up by ≥ 0.15 (`FUZZY_MIN_SCORE` / `FUZZY_MIN_MARGIN`) — so "engineer" alone, "data" alone, "blockchain developer" and "Underwater Basket Weaving" still match nothing and the user is asked instead of being given a different goal's roadmap.
- **Used in both places**: `match_template()` (`agents/roadmap_engine.py`, curated templates) and `find_roadmap()` (`knowledge/retrieve.py`, vendored snapshots) use the same scorer and the same thresholds, so a goal matches the same way everywhere. Once a template or snapshot matches, the goal is normalised to its canonical name (`_canonical_goal_name` — the template/snapshot title without " Roadmap"), so the confirmation question, the roadmap title and the chat reply all say "AI Engineer", never the typo the user typed. New tests: `backend/tests/test_provider_key_and_typo_fallback.py` (39 tests). One existing assertion updated in `backend/tests/test_chat_memory.py` (the reply now uses canonical "AI Engineer" instead of the stored "Ai Engineer").

### 12.5 REMOVED (user's decision, Issue 3) — the 'Standard Roadmaps' section on the Roadmap page
- **Removed**: the section itself from `frontend/src/pages/RoadmapView.jsx` (including its `useStandard` / `customiseStandard` handlers and the `onSwitchTab` / `onSendQuickPrompt` / `onPrefillChat` props, which existed only for that section's "Customise this" button), the whole `frontend/src/pages/StandardsLibrary.jsx` file (deleted), and the orphaned `.std-*` CSS rules from `frontend/src/index.css`.
- **Untouched, by design**: chat still offers Industry Standard vs Customised and still builds standard roadmaps (`build_mode="standard"` in `agents/roadmap.py`), and `GET /api/v1/roadmaps/standard/` still serves the full standards library. Only the Roadmap page's duplicate entry point is gone. (Minor leftover, harmless: `HunarCareerCoach.jsx` still passes the three removed chat props to `<RoadmapView>` — they are now ignored.)
- **No SRS change**: the SRS does not require a standards section on the Roadmap page; chat remains the way to build a standard roadmap.

## 13. Responsive + v2 3-agent spec + provider fixes (24 Nov 2026)

Local commits `3a53f7c`, `cc81bf4`, `8084d1f` (head at the time of
writing; the router fix `8084d1f` was not yet pushed). Last recorded
full run: 438 pytest passed, 0 failed (`8084d1f`); re-run the suite
before quoting a number.

### 13.1 Responsive layout (768px breakpoint, desktop untouched)
- Below 768px the icon rail's top bar is hidden and a hamburger
  icon fixed top-right opens a left drawer (`w-72`) with the same
  nav items as the desktop rail, each with its name (names only on
  small screens), footer with Edit Profile / Career Goal /
  Lock Hunar / Log out. It closes on backdrop, hamburger/X,
  Escape, or a nav pick. The Chat row opens the conversation list
  inside the drawer. Phone-width fixes: assistant popup fits
  390px, PIN boxes 44px, headers/cards wrap, admin forms stack.
  All in `frontend/src/components/NavigationRail.jsx`.

### 13.2 v2 3-agent spec (Portfolio agent removed)
- **Supervisor** (temp 0.5): friendly ChatGPT-like chat, spec
  intent set, sticky routing via the new `ConversationState` model
  (`chat/models.py`, migration `0005`), onboarding gate, handoff
  broker with 3-day decline suppression, context injection.
- **Roadmap agent** (temp 0.4): smart intake (only missing fields,
  max 2–3 per turn), CV confirmation in chat, skill-gap from real
  template milestones, realism check, revision with diff + second
  confirmation, profile card ("show my profile"). It also owns
  profile onboarding now — `backend/agents/portfolio.py` and
  `prompts/portfolio.md` are DELETED.
- **Tracker** (temp 0.3): real LLM voice over database numbers
  only (plain-Python fallback offline), spec thresholds exactly
  (on_track ≥ 75%, slipping 50–74% or 2 days < 50%, weak < 50%
  over 7 days or 3+ days < 50% or 4+ missed in a row), empathetic
  weak flow with handoff only after consent.
- `backend/agents/contract.py` enforces the spec's `AgentResponse`
  JSON inside the agent layer; the chat HTTP shape is unchanged.
  The `ACTIONS` registry (`agents/actions.py`) now holds 31
  actions — `roadmap_revision` was added with this build (the
  count in §11.4 was corrected to 31 with the Nov 2026 rework).
- **Router fix (`8084d1f`):** a question ABOUT a role ("What does
  a data analyst do day to day?") is GENERAL by shape
  (`is_role_topic_question()`) and skips the LLM classifier, so it
  gets a real answer instead of the roadmap-mode question; while a
  setup question is pending, a message that is not an answer to it
  is routed normally and the pending row is kept
  (`_looks_like_setup_answer()`). Real roadmap requests still
  start the interview as before.

### 13.3 Chat sessions
- `ChatSession` model (`chat/models.py`, migration `0004`) +
  `/chat/sessions/` API (list/create/rename/delete/pin), messages
  per session, `ChatSessionsPopup.jsx` on the rail chat icon with
  New chat on top, auto-hides on dock/panel click.

### 13.4 Admin roadmaps library
- `StandardRoadmap` model (`roadmaps/models.py`, migration
  `0007`) + admin API under `admin/roadmaps/`
  (`admin_dashboard/roadmaps_admin.py`, `IsAdminRole`) +
  `AdminRoadmaps.jsx` tab: list/search every roadmap in the
  system — the stored rows (the vendored rows were deleted by
  migration 0010 and the snapshot files are not listed) plus,
  in a separate read-only section, every user Roadmap row
  (owner, title/goal, version, status, days, created, newest
  first); upload
  PDF/`.txt` ≤ 5 MB (reuses upload parsing, validated, no invented
  video URLs), edit in place, delete uploaded only (vendored →
  deactivate). Uploads feed `GET /roadmaps/standard/` and
  Standard/Customised builds and RAG retrieval; vendored files
  stay authoritative for their own keys.

### 13.5 Chat header + Roadmap page cleanup
- `WorkspaceHeader.jsx` deleted; the lock moved to the rail
  user-profile menu as "Lock Hunar". Roadmap page: upload card and
  Version history card removed; "New roadmap" opens Chat with no
  hint text; AI Assistant button shrunk.

### 13.6 Provider fixes
- `backend/agents/llm.py: _post_json` now sends a browser
  User-Agent on every provider call (plain `Python-urllib` was
  Cloudflare-blocked, HTTP 403 error 1010 — `cc81bf4`).
- Provider failure returns an honest sentence with `llm_error:
  true` and an amber "AI unavailable" badge (grey "Offline" only
  when genuinely offline); canned replies are kept only for
  genuinely offline use. One LLM call max per GENERAL turn,
  history capped, axios 90s timeout.
- Model validated against the catalog on save (fake model → 400
  naming the recommended pick); failed-test configs skipped until
  re-tested; router falls through to env keys.
- Groq Test passed in the Codespace 24 Nov 2026 ("Test: ok —
  Successfully integrated — Groq answered via
  openai/gpt-oss-20b (chat) and openai/gpt-oss-120b (roadmaps)").
  The saved Gemini config there still uses the fake model
  `gemini-4-hydrogen` — change it to `gemini-2.5-flash` and check
  the key.
- **Not yet in VERIFY.md:** this section is the record until the
  coordinator adds a verification section for 24 Nov 2026.

## 14. Nov 2026 rework — one roadmap, no style question, on-demand reports (24 Nov 2026)

Local commit: the Nov 2026 rework commit (24 Nov 2026). Last recorded full run:
504 pytest passed, 0 failed (rework commit); re-run the suite before
quoting a number.

### 14.1 One roadmap per user
- The confirmation is **"Replace old roadmap" / "Keep old"**
  everywhere (`agents/graph.py`, `chat/views.py`,
  `ChatView.jsx`, `HunarCareerCoach.jsx`). "Replace old roadmap"
  archives the old roadmap and builds the new one; "Keep old"
  builds nothing. There is no "keep both" any more. (The
  `set_active_roadmap` chat action still exists in the `ACTIONS`
  registry, but the Roadmap page no longer offers "Set active" —
  with one roadmap per user there is nothing to switch between.)
- The Roadmap page always shows the Active roadmap: the
  "My roadmaps" list is gone. (`GET /roadmaps/` is still fetched
  because the page's edit flows refresh it, but nothing on screen
  lists it.) `PendingRoadmapRequest.other_goals` (migration
  `roadmaps/0008_pending_other_goals.py`) holds other goals named
  in the same message — noted in the reply, never built.

### 14.2 No style question
- The interview asks mode, then skills + minutes a day only.
  Detailed / 80-20 / Custom is never asked; a new interview build
  is recorded with style `"custom"`. The style field and the
  engine's `apply_style` stay for stored styles and the API.

### 14.3 Today, Dashboard, Progress
- Today: the "This week" 7-day strip and the "Your goal" card are
  removed. `GET /tasks/week/` is still fetched — today's tasks
  come from it.
- The Skills & Progress page is deleted
  (`frontend/src/pages/ProgressView.jsx`, the `/progress` route,
  the rail entry). Its content is the "Your Progress" section at
  the bottom of the Dashboard (same `GET /progress/` data).
- Pending-task carry-over: `GET /tasks/carryover/` +
  `POST /tasks/<id>/carryover/` (`tasks/views.py`,
  `CARRY_OVER_WINDOW_DAYS = 7`). Carry over copies the task to
  today and marks the old row Dismissed; decline marks it
  Dismissed. `frontend/src/components/CarryOverPopup.jsx` on the
  Today page.

### 14.4 Brief Supervisor, with follow-ups
- The Supervisor answers briefly by default (a few sentences;
  long answers only when the user asks for detail) and ends with
  the answer, not with questions. Every `POST /chat/` reply
  carries `suggestions` (2–3 follow-ups:
  `agents/supervisor.py: suggestions_for_reply` — the LLM's own
  `SUGGESTIONS:` line when it wrote one, else a fixed list per
  intent), shown as buttons under the latest assistant reply only
  (`ChatView.jsx`); they hide when the user sends a new message.

### 14.5 Reports are on demand
- The scheduled report is GONE: `PlanSettings.report_time`
  deleted (migration `profiles/0003_remove_report_time.py`),
  `run_scheduler` command deleted, admin `default_report_time`
  setting deleted. Nothing in the code schedules a report.
- Replacement: the on-demand queue. `ReportRequest`
  (`reports/models.py`, migration `reports/0002_reportrequest.py`)
  with status queued / processing / done / failed;
  `POST /reports/request/`, `GET /reports/queue/`,
  `GET /reports/queue/<id>/`; the Dashboard's "Request report"
  button. Generation still runs synchronously inside the request
  for now — there is no worker yet.

### 14.6 Deep-research Roadmap agent
- `research_roadmap()` (`agents/roadmap_engine.py`) researches a
  goal from every source and records what was used (each marked
  used / failed / missing): the vendored roadmap.sh snapshot,
  live roadmap.sh JSON (`knowledge/live_fetch.py:
  fetch_roadmap_sh`), job-listing text (`fetch_job_requirements`,
  LinkedIn / Indeed search pages), and active `StandardRoadmap`
  rows. A failed fetch falls back to the snapshots; a dead
  network never breaks a build. Sources are recorded on the
  roadmap. YouTube links are verified-only (a real
  `youtube.com/watch` URL from the vendored data, else none).
- Freshness: `STORED_ROADMAP_MAX_AGE_DAYS = 90` — a stored
  template older than 90 days must be re-validated before use.
- Admin "Build with agent": `POST /api/v1/admin/roadmaps/build/`
  (`AdminRoadmapBuildView`, form in `AdminRoadmaps.jsx`) stores
  the researched plan as a `StandardRoadmap` with source
  `"agent"` (migration `0008` adds the `agent` source choice).
- Days carry `practice_session` + `interview_questions` +
  `resources`, built from the day's own topics and shown in the
  day view and the topic panel. A day with no topics carries
  empty fields — never an invented practice session.

### 14.7 Solidity fixes
- A topic split across days keeps exactly one " (continued)" —
  the suffix never stacks ("X (continued) (continued)" is fixed
  on read and on rename).
- Page edits, activation and chat actions rebuild the next 7 days
  of tasks from the Active roadmap (`assign_tasks(...,
  days_ahead=7)` in `roadmaps/views.py` and
  `agents/actions.py: _refresh_tasks`), so Today follows the
  Active roadmap at once.

### 14.8 Tests
- New files: `backend/tests/test_roadmap_rework.py`,
  `test_supervisor_suggestions.py`,
  `test_reports_queue_carryover.py`,
  `test_roadmap_solidity_audit.py` — 68 tests collected across
  the four (`--collect-only`, not a run).

## 15. Roadmap agent v3 — phases schema, generate queue, new Roadmap page (24 Nov 2026)

Local commit: the v3 roadmap commit (24 Nov 2026). Last recorded
full run: 566 pytest passed, 0 failed (verified by a full run,
24 Nov 2026, 9m 27s); re-run the suite before quoting a number.

### 15.1 Research priority order (Tavily-first, decided 24 Nov 2026)
- Research runs in this fixed order — fresh web research on
  EVERY build, even when a good stored roadmap exists:
  1. **Tavily** — attempted first, every time (see §15.2).
  2. **roadmap.sh (live) + job listings** — only after Tavily
     (`knowledge/live_fetch.py: fetch_roadmap_sh` and
     `fetch_job_requirements`).
  3. **Our own stored roadmaps — FALLBACK / SUPPLEMENTARY
     ONLY** — an agent-built `StandardRoadmap` row (source
     `"agent"`), or a user Roadmap built by the current engine.
     Still looked up and returned so the draft can cross-check
     against them, but they NEVER replace fresh web research
     and NEVER cause the Tavily calls to be skipped.
- The vendored snapshots (`backend/knowledge/roadmaps/*.json`)
  are **no longer a research source** in this order. They stay in
  the repo as reference data, but a build does not research from
  them. Every source tried is recorded in `sources_used` (used /
  failed / missing).

### 15.2 Tavily web research
- `backend/knowledge/tavily.py: research_with_tavily(goal_text)`
  — 5 varied search queries per goal (the roadmap itself, the
  skills employers ask for, learning-path resources, a beginner
  guide, and a job-requirements query — "<goal> job requirements
  skills employers want 2026"), 5 results each, de-dupe by
  domain, full-text extract of up to 8 pages. At least 5 distinct
  sources are the aim — fewer are recorded plainly in
  `sources_used`, never padded with an invented source. urllib
  only (browser User-Agent, 10s timeout), no new dependency. Never
  raises: no `TAVILY_API_KEY` → `sources_used` entry status
  `"missing"`; HTTP error / 429 / timeout / bad JSON → status
  `"failed"`. The key comes from `TAVILY_API_KEY` in the
  environment only, backend only — never logged, never sent to
  the client, never committed, never hardcoded. A missing key
  never blocks a build: the build falls through to roadmap.sh +
  job listings with a clear note. Wired into
  `research_roadmap()` (`agents/roadmap_engine.py`) as a new
  `sources_used` kind `"tavily"`, attempted FIRST on every live
  build even when a good stored roadmap exists.

### 15.3 The phases schema (the one definition of a valid plan)
- `backend/agents/roadmap_schema.py` — plain dataclasses, NO
  Pydantic. `validate_roadmap_json(data, allowed_urls)` →
  `(ok, errors, cleaned)`: roadmap_title / goal / summary /
  estimated_duration_weeks / sources `[{title, url}]` / phases
  `[{phase_number, title, description, duration_weeks, modules
  [{module_number, title, description, estimated_hours,
  difficulty beginner|intermediate|advanced, prerequisites[],
  topics[], resources [{title, url, type
  video|article|course|docs|book|project, is_free}], outcomes[],
  project (optional)}]}]`. Rules: 3–6 modules/phase, 4–10
  topics/module, ≥2 resources/module, no empty fields, no
  placeholder text ("lorem", "TODO", "example.com",
  "placeholder", "xxx"), no duplicate module titles, difficulty
  and resource-type enums, every resource URL http(s) and — when
  `allowed_urls` is given — one of the URLs the research actually
  found (an unverified URL is an error, never silently kept).
  `roadmap_json_schema()` returns the same shape as JSON Schema.
  This file is the single shared definition for LLM output,
  validation, DB storage and the frontend.
- `draft_phases_plan(goal_text, days, research, skills,
  job_notes, level, hours_per_week)` (`roadmap_engine.py`):
  prompts from the Tavily content as the PRIMARY grounding
  (merge overlapping advice, resolve conflicts favouring
  recurring recommendations, cross-check claims across
  sources, cover the job-requirements skills the research
  names) + the stored roadmaps as a supplementary cross-check
  only (never copied — "do NOT copy its topics or their
  order") + job notes, the model may use only researched
  URLs, max 2 retries with the validation errors, returns the
  cleaned dict or None, never raises. `phases_to_template(phases, goal_text)` maps
  phase → milestone, module → item (extra keys difficulty /
  prerequisites / outcomes / project / resources /
  estimated_hours ride along on the item); minutes clamp
  60–480. `build_roadmap` gained optional `research=None` /
  `level` / `hours_per_week`; its no-template branch tries the
  phases draft first, falling back to the existing
  `_draft_llm_plan`.

### 15.4 The one pipeline + the generation queue
- `generate_roadmap_for_user(user, *, goal, days, daily_minutes,
  level, hours_per_week, reason, ease, style,
  custom_requirements, build_mode, standard_key)` is the ONE
  pipeline chat and the API share. It creates a
  `RoadmapGeneration` row, walks it through "Searching the web"
  → "Reading sources" → "Building roadmap", calls
  `build_roadmap`, and ends the row done + roadmap linked (or
  failed + plain error, `ValueError` raised, never stuck in
  processing). `agents/roadmap.py: _finish_setup` calls this
  service.
- `RoadmapGeneration` (`roadmaps/models.py`, migration
  `roadmaps/0009_roadmap_updated_at_roadmapgeneration.py`):
  user FK, goal, status queued / processing / done / failed,
  `current_step`, `steps` JSON `[{label, status}]`, `roadmap` FK
  nullable, `error`, `created_at`, `updated_at`. `Roadmap` also
  gained `updated_at` (`auto_now`) in the same migration.
- Endpoints (`roadmaps/views.py`, `roadmaps/urls.py`, all rows
  filtered by `request.user`):
  `POST /roadmaps/generate/` `{goal, days?, daily_minutes?,
  level?, hours_per_week?}` → 202 with the generation row
  (builds synchronously in-request, like the ReportRequest
  pattern — there is no worker yet); `GET /roadmaps/generate/`
  (list); `GET /roadmaps/generate/<id>/`;
  `GET /roadmaps/generate/latest/` (404 when none). Throttle:
  `GenerateRoadmapThrottle`, **5 builds per user per hour**,
  POST only. `days` 7–364 (default 84), `daily_minutes` 15–480
  (default 60), `hours_per_week` 1–168 (optional).
- `PATCH /roadmaps/<id>/progress/` `{milestone_id, item_index,
  done}` marks the module's real tasks Done/Pending (tasks are
  never deleted) and returns `overall_progress`.

### 15.5 Roadmap serializer: phases + progress
- `RoadmapSerializer` gained `updated_at`,
  `estimated_duration_weeks` (`ceil(total_days/7)` — a display
  conversion; durations stay days-canonical), `overall_progress`
  (0..1 from real `DailyTask` rows), and `phases` (phase_number,
  title, description, duration_weeks, duration_days, progress,
  modules `[{module_number, title, description, estimated_hours,
  difficulty, prerequisites, topics, resources [{title, url,
  type, is_free}], outcomes, project, done, progress, days}]` —
  `days` is the same shape as the existing day objects).
  Module done/progress come from real task completion. A
  resource is `is_free: true` only for `youtube.com` / `youtu.be`
  / `roadmap.sh` hosts. Plus `RoadmapGenerationSerializer`,
  `RoadmapGenerateSerializer`, `RoadmapProgressSerializer`.

### 15.6 Roadmap page: phases layout + generation polling
- New `frontend/src/components/roadmap/`: `RoadmapHeader`,
  `PhaseNav`, `PhaseSection`, `ModuleCard`, `ResourceList`,
  `ProgressBar`, `RoadmapSkeleton`. `RoadmapView.jsx` renders
  the phases layout from the `phases` field (phase = one
  milestone, module = one milestone item); the day view is kept
  inside each module card, `TopicPanel` is still used, the
  Timeline/Graph toggle is kept, inline goal/title/description
  edits are kept, "New roadmap" still opens Chat. A module
  checkbox toggles the whole module done via the progress
  endpoint. While a generation is queued/processing the page
  polls `GET /roadmaps/generate/latest/` every **2 seconds** and
  shows the three steps with the current one highlighted, then
  reloads the fresh roadmap when the row turns done. Dark-only,
  no new dependencies.

### 15.7 Tests
- New files: `backend/tests/test_roadmap_agent_v3.py` (schema,
  phases draft and mapping, the generate service) and
  `backend/tests/test_roadmap_generate_api.py` (the
  generate/progress endpoints and the throttle).


---

## 15. Async Deep-Reasoning Roadmap Agent + Dynamic Tracker Forecast (27 Nov 2026)

### Architecture override (reversing §10 for roadmap generation ONLY)
- Roadmap builds are now **ASYNCHRONOUS** in live servers (`settings.ROADMAP_ASYNC_ENABLED`, default `True` outside pytest). Still **NO Redis/Celery**: builds run on the DB-backed `RoadmapGeneration` queue via an in-process `ThreadPoolExecutor(max_workers=2)` (`roadmaps/worker.py`) and a production worker command (`python manage.py run_roadmap_worker`).
- Server startup runs idempotent crash recovery (`RoadmapsConfig.ready()` → `recover_stuck_generations`) so rows stuck in `processing` never hang.
- Chat replies immediately when a roadmap build starts and announces completion in the session once the worker finishes.

### 9-Stage Deep-Reasoning LangGraph Pipeline (`agents/deep_roadmap_pipeline.py`)
Stages (using `role="reasoning"` for 2, 4, 5, 6, 7 with Pydantic v2 schemas and max 2 validation-error retries):
1. Goal Understanding → 2. Competency Decomposition → 3. Parallel Deep Research (Tavily-first, 8–15 queries, >=8 distinct sources, 24h supplementary cache, graceful fallback when Tavily key is missing) → 4. Success-Path Learning (`ProvenPath` aggregated across >=5 independent real accounts, verified source URLs only) → 5. Synthesis & Dependency Ordering → 6. Plan Generation (Phases → Modules → Tasks; unverified URLs converted to Search Suggestions) → 7. Self-Critique Loop (max 2 iterations, patches defects, writes concise `reasoning_summary`) → 8. Deterministic Date-Free Day Scheduler (`agents/scheduler.py`: `Day 1`, `Day 2`, …, review every ~6 learning days, checkpoint at phase end, zero calendar dates) → 9. Validate & Save.

### New / Updated Models & Migrations
- `Roadmap` (`roadmaps.0014`): `proven_path` JSON, `reasoning_summary` text, `confidence` (`high|medium|low`), `start_date` (Tracker-only calendar anchor, never rendered on Roadmap UI).
- `RoadmapGeneration` (`roadmaps.0014`): `percent` (0–100), `notes` JSON, `reasoning_summary`, `cancelled` bool, `params` JSON, `started_at`, `finished_at`, status adds `cancelled`.
- `DailyTask` (`tasks.0003`, `tasks.0004` backfill): `day_index`, `assigned_day`, `est_minutes`, `actual_minutes`, `completed_at`, status adds `Skipped`.

### New API Endpoints (all `/api/v1/`, `IsAuthenticated + IsUnlocked`, owner-scoped, 404 cross-user)
- `POST /roadmaps/generate/` — accepts `goal`, `days?`, `daily_minutes?`, `working_days?`, `start_date?`, `level?`, `hours_per_week?`, `async_mode?`; throttle 5/hour; returns `202` with 10-step `RoadmapGeneration`.
- `GET /roadmaps/generate/<id>/stream/` — SSE live progress stream (`event: progress|done|failed|cancelled`), with polling fallback on `/latest/`.
- `POST /roadmaps/generate/<id>/cancel/` — cancels a queued or running build.
- `GET /roadmaps/<id>/` — includes `proven_path`, `reasoning_summary`, `confidence`, `phase_ranges` (`Day X-Y`), and `module_meta` (`why_this`, `must_have`, `day_range`, atomic `tasks`).
- `GET /tracker/forecast/?daily_minutes=N` — pure-Python rolling 14-day pace forecast (`days_planned_total`, `days_elapsed`, `days_remaining_planned`, `days_remaining_projected`, `projected_finish_date`, `delta_days`, `status`, `completion_percent`, `streak`, `current_pace`, `confidence_band`, `pace_advice`, `needs_replan`).
- `POST /tracker/tasks/<id>/complete/` — completes any day's task (past days included) and updates `completed_at` + forecast.
- `POST /tracker/replan/` — requires `{"confirmed": true}` (400 otherwise); re-assigns remaining tasks across working days without re-running research.
