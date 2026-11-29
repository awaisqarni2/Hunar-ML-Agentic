# Hunar — Code Guide (start here)

Read this first when you open the code. It tells you where everything
lives and how a request flows through the system. Every file also has a
2–4 line comment at the top saying what it does.

## The 2-minute explanation (practise this for viva)

"A message arrives → Django checks login + PIN-unlocked → the
Supervisor classifies it → a specialist agent runs, using tools that
can only touch this user → a roadmap build runs synchronously in the
same request and comes back with the reply, tasks are assigned by
plain Python, and the user sees green for done and blue for not done.
Every LLM call is traced in LangSmith when a key is set."

## Repo map

```
hunar/
  CONTRACT.md            # binding build contract — the API, models, rules
  README.md              # setup + demo script (this file's big brother)
  VERIFY.md              # proof it runs, with real command output
  backend/               # Django 5.2 + DRF, SQLite by default
    config/              # settings, urls (all API under /api/v1/)
    accounts/            # User, PIN, JWT (unlocked claim), IsUnlocked
    profiles/            # Profile, PlanSettings, CV upload
    roadmaps/            # Roadmap, Milestone, StandardRoadmap, roadmap API
    tasks/               # DailyTask, CheckIn, assign_tasks service
    reports/             # DailyReport, ReportRequest (on-demand queue),
                         #   report/progress, weak-performance
    chat/                # Message, ChatSession, ConversationState, chat API
    admin_dashboard/     # SystemSetting, admin-only API, roadmaps_admin.py
    agents/              # llm.py (router + failover), graph.py,
                         #   supervisor/roadmap/tracker.py (the 3 agents),
                         #   profile_intake.py (onboarding — was Portfolio),
                         #   contract.py (AgentResponse JSON),
                         #   conversation.py (sticky routing),
                         #   actions.py (31 chat commands),
                         #   roadmap_engine.py, tools.py, prompts/*.md
    knowledge/           # vendored roadmap.sh snapshots (13) + retriever
                         #   + live_fetch.py (live roadmap.sh + job listings)
    llm_providers/       # LLM Provider Manager: catalog.py (providers
                         #   + models + recommendations), models.py
                         #   (LLMProviderConfig, LLMSettings), crypto.py
                         #   (Fernet key encryption), services.py
                         #   (ordered_configs, test_provider_config),
                         #   views.py (admin-only API), admin.py
    tests/               # one file per area (see Testing below)
  frontend/              # React + Vite, plain CSS (no Tailwind)
    src/api.js           # axios client: tokens, refresh, 403->PIN
    src/auth.js          # refresh in localStorage, access in sessionStorage
    src/App.jsx          # routes (all user pages via the shell)
    src/components/      # HunarCareerCoach (the shell), NavigationRail
                         #   (rail + mobile drawer), ChatSessionsPopup,
                         #   InputDock, CheckinModal, CarryOverPopup,
                         #   AuthGateway, AssistantWidget
    src/pages/           # ChatView, RoadmapView, RoadmapGraph, TopicPanel,
                         #   Today, Dashboard, Reports, Settings,
                         #   PinLock, AdminDashboard, AdminRoadmaps,
                         #   LLMProviders, AdminPage (no Progress page any
                         #   more — its content is the "Your Progress"
                         #   section at the bottom of the Dashboard)
  docs/                  # this guide + ARCHITECTURE.md + FILE_MAP.md +
                         #   CHAT_FLOW.md + ROADMAP_BUILD.md + RUN_AND_TEST.md
```

## LLM Provider Manager — how the LLM is chosen

1. The admin adds configs in the React **Admin Dashboard → LLM
   Providers tab** (`pages/AdminDashboard.jsx` embeds
   `pages/LLMProviders.jsx` as a tab; it is NOT a separate page, and
   the sidebar has no LLM Providers entry — `/llm-providers`
   redirects to `/admin?tab=llm-providers`): provider + label +
   encrypted API key + reasoning /
   general model + priority + active. Several configs of ONE provider
   are allowed — the (provider, label) pair is what must be unique.
2. `llm_providers/catalog.py` is the plain-data catalog: what each
   provider is, where its key comes from, key prefix, and models with
   speed/reasoning scores and the recommended pick. To add a provider
   or a model, edit this file only — no other code changes. It also
   holds `clean_key()` (removes all spaces, newlines and invisible
   characters from a pasted key before it is checked or stored) and
   `key_format_error()` (names the first 4 characters actually
   received, so a Gemini key typed `Alza` instead of `AIza` — capital
   I, not lowercase L — is easy to spot). Format checks are prefix-only;
   length alone never rejects a key.
   The **Test button** (`services.test_provider_config`) is decided
   ONLY by live API requests ("Say OK"), one per job the config is
   used for (chat + roadmaps when the models differ): success means
   the detail says "Successfully integrated" and names the provider/model that
   answered; failure is the live error in plain words (key rejected,
   429 = rate limit, network/timeout = unreachable, bad request =
   check the model name and the request, not the key — a 400 counts
   as "key rejected" only when the provider's answer says the key
   is bad). A wrong-looking prefix is only a warning note when the
   live call also fails — it never fails the test by itself. An
   empty key fails at once (nothing to test).
3. `llm_providers/services.ordered_configs(role)` returns the configs
   to try: the admin's pick for that role first, then the rest by
   priority. `LLMSettings` (one row) holds the two picks + auto_failover.
4. `agents/llm.py` is the router. `ask_llm(prompt, role="reasoning" |
   "general")` tries the configs in order; a 429 / bad key / overload
   moves to the next config when auto-failover is on, the switch is
   written to `AgentLog` (provider + model + reason, never the key),
   and the winning config's `usage_count` goes up. All fail -> None,
   and the caller uses SmartLocal. `ask_llm_with_source()` also returns
   (provider, model, label) so the UI can say who answered.
5. Keys: `llm_providers/crypto.py` encrypts with Fernet (key derived
   from `SECRET_KEY`); the API only ever returns `masked_key`.
   **Editing never loses a key**: a masked-looking value sent back
   (`gsk_...8f2a`, `****`, blank) is dropped in `validate()` /
   `update()` and the saved key is kept; a blank key on create
   stores nothing. **Model names are checked on save** (`validate()`):
   a model that is not in the catalog for that provider is a 400
   naming the recommended pick. Env keys (`GEMINI_API_KEY`/`GROQ_API_KEY`)
   are still a fallback when no config is saved.
6. Provider calls: `agents/llm.py: _post_json` sends a browser
   `User-Agent` on every call (plain `Python-urllib` was blocked by
   Cloudflare, 24 Nov 2026), and maps a 400 to `"auth"` only when
   the body says the key is bad — any other 400 is `"bad_request"`.
7. API (all admin-only: IsAuthenticated + IsUnlocked + IsAdminRole):
   `GET/POST /api/v1/admin/llm-providers/`,
   `GET/PATCH/DELETE /api/v1/admin/llm-providers/<id>/`,
   `POST /api/v1/admin/llm-providers/<id>/test/`,
   `GET /api/v1/admin/llm-catalog/`, `GET/PATCH /api/v1/admin/llm-settings/`.

## Request flow (one chat message)

1. React calls `POST /api/v1/chat/` with the access token.
2. `chat/views.py` — `IsAuthenticated + IsUnlocked` run first. A
   locked session gets 403 ("PIN unlock required"). The view saves
   the user message, then calls `agents.graph.run_chat(user, text)`.
   (PIN screen: `pages/PinLock.jsx` is 6 separate digit boxes, and
   the physical keyboard is the main input — type to fill and move
   on, Backspace to go back, arrows to move, paste 6 digits to fill
   all, Enter to submit, 6th digit auto-submits. The on-screen
   keypad is only a touch alternative.)
3. `agents/graph.py` — the Supervisor classifies the intent
   (ROADMAP / PROFILE / PROGRESS / SETTINGS / TASKS / GENERAL) and
   routes to one specialist node, then a Respond step writes the
   reply. There is no magic phrase: keywords run first, then the LLM
   classifier (`agents/supervisor.py: classify_intent_llm`, one-word
   answer) is consulted when the keywords say GENERAL or when a
   PROFILE message talks about becoming/learning a role — with no
   provider it keeps the keyword result. "Show me my roadmap" is a
   view, not a build (short summary, no build), and a yes-like reply
   right after Hunar's "Shall I build your roadmap now?" offer
   starts the build. A GENERAL message is answered by the admin's
   configured LLM provider first (`agents.llm.ask_llm_with_source`,
   role "general", with the user's goal/level/roadmap as context)
   and only falls back to the canned SmartLocal reply when no
   provider answers. Every routing decision is written to `AgentLog`
   (intent only — never chat text).
4. Specialists use `agents/tools.py`. Every tool takes `user_id`
   first (injected by the server). The LLM never supplies it, so no
   prompt can touch another user's data.
5. The assistant message is saved and returned as
   `{reply, roadmap, intent, answered_by, confirmation, options,
   suggestions, llm_error, offline}` — there is no `job_id`. `answered_by` is
   `{"provider", "model", "label"}` when the LLM answered, else
   `None`, and the frontend deliberately does NOT show it (Hunar
   never names a model in user output). `llm_error` is `true` when
   a configured provider failed (the reply says so honestly and
   the chat shows an amber "AI unavailable" badge); `offline` is
   `true` only when no provider is configured at all (grey
   "Offline" badge, canned SmartLocal reply). `confirmation` is
   `None`, or `{"type": "roadmap", "goal",
   "weeks", "question"}` when the user already has an Active
   roadmap and must choose "Replace old roadmap" or "Keep old"
   before a build starts (one roadmap per user — there is no
   "keep both" any more): the request is stored as a
   `PendingRoadmapRequest` row (restorable via
   `GET /api/v1/roadmaps/pending/`), "Replace old roadmap" builds
   synchronously and archives the old one, and "Keep old" builds
   nothing. Every reply also carries `suggestions`, 2–3 short
   follow-ups shown as buttons under the latest reply only.
   `POST /chat/` also takes an optional `session_id` (one of the
   user's own sessions; omitted = the default session).

## Chat memory + Roadmap tab (Bug 3)

`agents/graph.py: run_chat` saves profile facts (goal / level / skills, via `agents/profile_intake.py: extract_profile_fields` + `merge_profile`, which never overwrites a hand-edited field) on EVERY message before routing, `node_respond` puts the profile, the active roadmap summary and the last ~10 chat messages into the GENERAL system prompt, and `node_supervisor` passes the previous user message to `classify_intent_llm` as context — the keyword-first rule and the None fallback are unchanged. A pending roadmap request can be edited in chat ("make it 8 weeks", "60 minutes a day" — months/hours are converted) without starting a build; the confirmation stays open. Goal understanding accepts any goal phrasing: the keyword/template match runs first, the LLM classifier is only a second opinion, and an unrecognised goal falls back to the closest built-in roadmap. "Show me my roadmap" is a view, never a build (see `agents/roadmap.py`). Bug 3 was the Roadmap tab, not the API: it loaded once on mount, turned the 404 from `/roadmaps/active/` into an error banner, and never refetched — now a 404 is the normal empty state, and the tab loads the Active roadmap on mount and after a build finishes (it still fetches `GET /roadmaps/` for its edit flows, but shows no list — the "My roadmaps" list is gone). Builds are synchronous (23 Nov 2026), so there is no mid-build state to poll.

## Skills-first roadmaps, Milestone Details, 7-day week (20 Nov 2026)

Before a roadmap builds, chat runs a setup in `agents/roadmap.py` (`handle_roadmap` / `handle_setup_answer`, state on `PendingRoadmapRequest.awaiting`): skills first — `_skills_known` checks `Profile.skills` (set in Settings, saved from conversation by `extract_profile_fields`, or parsed from an uploaded CV), and if none are known it asks; then minutes a day if not known. There is NO style question any more (Nov 2026): Detailed / 80/20 / Custom is never asked, and a new interview build is recorded with style `"custom"`. The style is still honoured in `agents/roadmap_engine.py` for a stored style: `apply_style` leaves Detailed alone, keeps the first 20% of each milestone's items for 80/20 (the rule is written in the code: curated items run basic → advanced, so the first fifth are the foundations), and keeps only items matching the focus words for Custom. `_draft_llm_plan` also takes skills + style so an LLM-drafted plan skips what you already know and stays focused. The mode question (Industry Standard / Customised) is returned to the frontend as `run_chat`'s `"options"` (quick-reply buttons, restored on load from `GET /roadmaps/pending/`). Every milestone carries `mistakes_to_avoid` / `effective_way` (columns on `Milestone`, filled by `milestone_guidance` in the engine and defaulted in `agents/tools.py: save_roadmap` so no milestone is ever without them) and is shown in `Roadmap.jsx`. Milestone Details is `POST /roadmaps/<id>/milestones/<index>/details/` (`roadmaps/views.py: MilestoneDetailsView`): it calls `research_milestone_topics` (LLM, reasoning role, prompt = milestone + goal + job-market context; offline fallback = the milestone's own items), caches the detailed guide on `Milestone.details`, and the frontend shows a "Researching topics…" state, then the four sections in a modal. The guide shape is `{why_it_matters, sequence: [{topic, description, subtopics: [...], resources: [...]}], mistakes_to_avoid, effective_way}`: `research_milestone_topics` prompts the LLM for main topics with ALL their sub-topics in order (resources only supporting), `_clean_details` drops any topic with no sub-topics, and the offline fallback expands each milestone item into a topic whose sub-topics come from its description/practice/video. `_guide_is_detailed` recognises the new shape, so an old video-only cache (a plain list) is regenerated instead of served. Hunar never names the model in user output: `Chat.jsx` does not keep or render the API's `answered_by`, and the details payload carries no provider/model name (server-side `AgentLog` still keeps it for the admin). The composer has no quick chips (`CHIPS` removed) and the + button calls the hidden file input directly — no attach menu. Milestone headings are bold via `.milestone h3 { font-weight: 700 }`. "Researching topics…" state, then the sequenced topics with resources in a modal. Tasks follow the roadmap because `build_roadmap` calls `assign_tasks(user, days_ahead=7)` after every build/replace/replan, and a replan now rebuilds the roadmap being updated (goal + weeks + style taken from that roadmap by `RoadmapUpdateView`) instead of the profile goal at 12 weeks. Today reads `GET /tasks/week/` for today's tasks (`tasks/views.py: TaskWeekView` — 3 past days, today, 3 upcoming days; it calls `assign_tasks` first when no Pending task exists for the next 7 days, so the list never runs dry). The old "This week" 7-day strip and "Your goal" card on the page are gone (Nov 2026). Pending tasks from the last 7 days appear in the carry-over pop-up instead (`GET /tasks/carryover/`, `components/CarryOverPopup.jsx`). The chat composer is fixed by layout: `.chat-page` is a fixed-height flex column, only `.chat-body` scrolls, and `.composer-wrap` is `position: sticky; bottom: 0` with bottom padding on the list (`frontend/src/index.css`).

## Synchronous builds (23 Nov 2026 — the Job model is deleted)

- There is NO background job system any more: the `Job` model,
  `backend/jobs/`, and the `/jobs/` endpoints were deleted on
  23 Nov 2026. Roadmap builds and report generation run inside
  the request that asked for them — `POST /api/v1/roadmaps/`,
  `POST /api/v1/roadmaps/<id>/update/`, and `POST /api/v1/chat/`
  return the finished roadmap in the same response, and
  `POST /api/v1/reports/generate/` returns the finished report.
- Roadmap builds: `agents/roadmap_engine.build_roadmap(user, goal,
  days, ...)` — same engine as before, but it takes a User (not a
  Job) and returns the Roadmap row. Steps: Reading profile →
  Checking job requirements → Drafting days → Attaching videos →
  Validating → Saving. Then it archives the old Active roadmap
  archives the old Active roadmap, saves the new version, and calls
  `assign_tasks` for the next 7 days. On failure it raises
  ValueError in plain words; the view turns that into a 400.
- `assign_tasks` deletes only future Pending tasks before
  re-assigning, so a re-run never duplicates or touches Done tasks.

## Where each rule lives (so you can change it in viva)

| Rule | File |
|---|---|
| PIN: 5 wrong = lock 5 min | `accounts/views.py`, `accounts/models.py` |
| Unlocked claim on access token only | `accounts/tokens.py` |
| Own-user-only on every endpoint | `accounts/permissions.py` + `filter(user=request.user)` in each view |
| Intent classification | `agents/supervisor.py` |
| LLM intent classifier (one-word answer) | `agents/supervisor.py: classify_intent_llm` |
| Roadmap Replace-old / Keep-old confirmation | `roadmaps/models.py` (`PendingRoadmapRequest`), `agents/roadmap.py` |
| Activate a roadmap | `roadmaps/views.py: RoadmapActivateView` (the endpoint still exists; the Roadmap page no longer offers it — one roadmap per user) |
| Roadmap templates + sources (9 roles + 13 vendored snapshots) | `agents/roadmap_engine.py` (`TEMPLATES`), `backend/knowledge/` |
| Standard roadmaps the admin manages | `roadmaps/models.py` (`StandardRoadmap`), `admin_dashboard/roadmaps_admin.py` |
| Chat sessions (list / rename / pin / delete) | `chat/models.py` (`ChatSession`), `chat/views.py` |
| Sticky routing (which agent is talking) | `chat/models.py` (`ConversationState`), `agents/conversation.py` |
| Provider 400: "auth" only when the body says the key is bad | `agents/llm.py: _post_json` |
| Saved key kept on edit (masked value dropped) | `llm_providers/serializers.py` |
| Model names checked on save | `llm_providers/serializers.py: validate` (catalog) |
| Roadmap validation (≥1 milestone, fits budget, no dupes) | `agents/roadmap_engine.py: validate_plan` |
| Task assignment (carry-over, split, skip non-working days) | `tasks/services.py: assign_tasks` |
| Report numbers + streak | `reports/services.py: generate_daily_report` |
| Weak performance (3 days, 50%, 3-day cooldown) | `reports/services.py: evaluate_performance` — called after every report (`reports/views.py`) and every check-in resolve (`tasks/views.py`) |
| Check-in creation (missed tasks before today) | `tasks/views.py: CheckInPendingView` |
| Plan limits (Free/Pro/Team) | No billing app any more (deleted 23 Nov 2026). `User.plan` is a dormant field; add a gate (e.g. `can_use(user, feature)`) when limits are enforced. |
| Thresholds (weak window/threshold/cooldown) | `SystemSetting` rows in `admin_dashboard/models.py`, seeded in `seed_demo` |
| LLM provider switch / SmartLocal fallback | `agents/llm.py` |

## The agents (a real LangGraph graph, with a plain fallback)

`agents/graph.py` is a real LangGraph `StateGraph` with the
contract's node names (supervisor → roadmap / tracker / settings →
respond). Its memory is a LangGraph checkpointer: Postgres when
`DATABASE_URL` is a Postgres URL, SQLite otherwise — so the demo
still runs with no key and no Postgres. When LangGraph is not
installed, or the checkpointer cannot be reached, the same nodes
run as plain functions in the same order — the reply never depends
on the graph library being there.

There are **three agents, not four** (v2 spec, 24 Nov 2026): the
old Portfolio agent is gone — its job (profile onboarding:
extract fields from chat, ask the next missing question) now
belongs to the ROADMAP agent (`agents/profile_intake.py`, called
from `node_roadmap`). The Supervisor routes with the spec intent
set (`supervisor.decide_route`): sticky routing keeps a specialist
mid-conversation (`ConversationState`, see `agents/conversation.py`),
the onboarding gate sends a user with no goal and no roadmap to
the Roadmap agent first, and handoffs (Tracker → Roadmap update)
only run after the user confirms (`agents/contract.py`
`AgentResponse` JSON). Two router guards added with the fix on
24 Nov 2026: `is_role_topic_question()` — a question ABOUT a role
("What does a data analyst do?") is GENERAL by shape and skips
the LLM classifier entirely; and `_looks_like_setup_answer()` —
while a setup question is pending, a message that is not an answer
to it is routed normally and the pending row is kept. If a
`GEMINI_API_KEY`/`GROQ_API_KEY` is set, `agents/llm.py` calls that
provider (15 s timeout, 2 retries); otherwise it returns `None`
and callers use SmartLocal.

## Chat sessions, admin roadmaps, responsive layout (24 Nov 2026)

- **Chat sessions** — `ChatSession` (`chat/models.py`, migration
  `0004`): one named, pinnable conversation per user; messages
  belong to a session. API: `GET/POST /chat/sessions/`,
  `GET/PATCH/DELETE /chat/sessions/<id>/` (rename, pin, delete).
  The rail chat icon opens the list
  (`components/ChatSessionsPopup.jsx` — it only renders; the
  shell `HunarCareerCoach.jsx` owns the data). `POST /chat/`
  takes an optional `session_id`.
- **Admin roadmaps library** — `StandardRoadmap`
  (`roadmaps/models.py`, migration `0007`): one reusable template
  row (vendored or admin-uploaded). API:
  `GET /admin/roadmaps/?search=`,
  `POST /admin/roadmaps/upload/` (PDF/`.txt`, max 5 MB),
  `GET/PATCH/DELETE /admin/roadmaps/<key>/` — admin-only, vendored
  rows can only be deactivated. Frontend: the Roadmaps tab
  (`pages/AdminRoadmaps.jsx`) in the Admin Dashboard. Uploads feed
  `GET /roadmaps/standard/` and Standard/Customised builds.
- **Responsive layout** — below the 768px breakpoint (`md:` in
  Tailwind terms) the icon rail is hidden and a hamburger button
  fixed top-right opens a left drawer (`w-72`) with the same nav
  items, each with its name, plus Edit Profile / Career Goal /
  Lock Hunar / Log out in the footer. It closes on backdrop,
  hamburger/X, Escape, or a nav pick. Desktop is unchanged.
  All of it lives in `components/NavigationRail.jsx`.

## How to add things

- **A new chat tool:** add a function in `agents/tools.py`
  (first arg `user_id`, only that user's rows), then use it from a
  specialist node. Never let the LLM pass a user id.
- **A new screen:** add a page in `frontend/src/pages/`, a route in
  `src/App.jsx`, a nav link in `src/components/NavigationRail.jsx`, styles
  in `src/index.css`. Keep the tokens: navy `#0F2040`, teal
  `#0E9F8A`, green `#16A34A` done, blue `#2563EB` not done.
- **A new roadmap role:** add one entry to `TEMPLATES` in
  `agents/roadmap_engine.py` (milestones, items with video/doc/
  practice, sources) — no other file changes.
- **A new plan limit:** put it behind one function
  (`can_use(user, feature)`), call it in the view before starting
  a build, and return a plain "upgrade" message — never check limits
  in the frontend alone.

## Testing

```bash
cd backend && ../.venv/bin/python -m pytest tests/ -q
```

Last recorded full run: **504 passed, 0 failed** (24 Nov 2026, rework commit). Re-run before quoting a number — if your run disagrees
with a number in a doc, the run is right and the doc is stale.

`tests/test_api.py` — register/login/PIN lockout, locked session
403, cross-user 404, chat builds a roadmap synchronously.
`tests/test_agents.py` — roadmap templates + validation, task
assignment (split / non-working day / carry-over / re-run),
weak-performance + cooldown, verification scoring, Urdu replies.
`tests/test_agents_v2.py` — the 3-agent spec (sticky routing,
onboarding gate, handoff rules, tracker thresholds).
`tests/test_router_general_questions.py` — role questions reach
the LLM; a pending setup question never swallows other questions.
`tests/test_chat_sessions.py`, `tests/test_admin_roadmaps.py` —
sessions and the admin library.
`tests/test_llm_providers.py`,
`test_provider_masked_key_and_bad_request.py`,
`test_provider_key_and_typo_fallback.py` — masked-key guard, 400
classification, model validation, Test for both jobs.
`tests/test_roadmap_rework.py`, `test_supervisor_suggestions.py`,
`test_reports_queue_carryover.py`,
`test_roadmap_solidity_audit.py` — the Nov 2026 rework (one
roadmap per user, no style question, brief Supervisor answers
with suggestions, the on-demand report queue, the 7-day
carry-over window, the solidity fixes).
Tests use SmartLocal/FakeLLM only — never a real API key.
