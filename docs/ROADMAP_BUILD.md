# Hunar — How a roadmap is built

A roadmap is the product's whole point: a goal, split into
milestones, each milestone into its main topics, each topic into
every sub-topic to cover in order — so a learner can self-study
without guessing what comes next. The engine is
`backend/agents/roadmap_engine.py` (`build_roadmap`); the chat
interview around it is `backend/agents/roadmap.py`. The one
pipeline both chat and the API share is
`generate_roadmap_for_user` in the same engine file (see §3).

## 1. The interview (chat asks before it builds)

Chat never builds from a bare "make me a roadmap" without asking
two things first. The pending request is stored as a
`PendingRoadmapRequest` row, so the interview survives a refresh
(`GET /api/v1/roadmaps/pending/`).

1. **Mode** — "Industry Standard or Customised?" Standard builds
   the curated template for the goal exactly as it is. Customised
   builds around the user's skills and minutes a day.
2. **Skills + minutes a day** (Customised only, and only what is
   not already known) — skills come from the Profile (settings,
   conversation, or an uploaded CV); if none are known, chat asks.

There is NO style question any more (Nov 2026): Detailed / 80/20
/ Custom is never asked in the interview, and a new interview
build is simply recorded with style `"custom"`. The engine still
honours a stored style (see §4) for roadmaps built other ways.

If the user already has an Active roadmap, chat asks **"Replace
old roadmap" or "Keep old"?** before building. "Replace old
roadmap" archives the old one and builds the new one; "Keep old"
builds nothing. One roadmap per user — there is no "keep both"
any more, and no way to switch between two Active roadmaps.

## 2. Where the content comes from (research priority order)

Research runs in a fixed order (Tavily-first, decided 24 Nov
2026 — fresh web research on EVERY build, even when a good
roadmap already exists):

1. **Tavily (the live web).** `knowledge/tavily.py:
   research_with_tavily(goal_text)` runs 5 varied search
   queries for the goal (the roadmap itself, the skills
   employers ask for, learning-path resources, a beginner
   guide, and a job-requirements query — "<goal> job
   requirements skills employers want 2026" — so the draft
   covers the skills employers name, not only the skills a
   tutorial names), asks for 5 results per query, de-dupes by
   domain so five pages from one site do not count as five
   sources, and extracts the full text of up to 8 pages. The
   draft merges overlapping advice across the sources,
   resolves conflicts by favouring recommendations that recur
   across sources, and cross-checks each claim against more
   than one source. At least 5 distinct sources are the aim —
   when fewer are found, that shortfall is recorded plainly
   in `sources_used` and the build goes on with what exists;
   a source is never invented to reach five. It uses urllib
   only (browser User-Agent, 10-second timeout — no new
   dependency) and never raises: no `TAVILY_API_KEY` gives a
   `sources_used` entry with status `"missing"`; an HTTP
   error, a 429, a timeout or bad JSON gives status
   `"failed"`. The key comes from the environment only,
   backend only — it is never logged, never sent to the
   client, never stored anywhere else. A missing key never
   blocks a build: the build falls through to step 3 with a
   clear note, and the roadmap is still built.
2. **roadmap.sh (live) + job listings.** Only after Tavily:
   `knowledge/live_fetch.py: fetch_roadmap_sh` pulls the
   public JSON the roadmap.sh site itself serves
   (`https://roadmap.sh/<slug>.json`), and
   `fetch_job_requirements` reads requirements text from public
   LinkedIn / Indeed search pages for the goal.
3. **Our own stored roadmaps — FALLBACK / SUPPLEMENTARY
   ONLY.** An agent-built `StandardRoadmap` row (source
   `"agent"`), or a user Roadmap built by the current engine,
   is still looked up and returned, so the draft can
   cross-check against it — but it NEVER replaces fresh web
   research and NEVER causes the Tavily calls to be skipped.
   A stored roadmap is never the reason a build has no web
   research in it.

The vendored snapshots (`backend/knowledge/roadmaps/*.json`) are
**no longer a research source** in this order — they stay in the
repo as reference data, but a build does not research from them.
Every source tried is recorded in `sources_used`, each marked
used / failed / missing, so the build can say honestly what the
web contributed.

Only real fetched content is ever used: a failed fetch falls
back to the next source, so a dead network never breaks a build.
The sources the build used are recorded on the roadmap
(`sources`), so the Roadmap page can show where the plan came
from. The API sends them as a flat list of `{kind, url, status,
detail}` entries (flattened by the serializer from whatever shape
was stored), and the page renders each one as "kind — status —
detail" with the URL as a link — never as raw JSON. A stored template older than
`STORED_ROADMAP_MAX_AGE_DAYS = 90` days is stale — it must be
re-validated before it is used again (and a stale stored row is
never a reason to skip the fresh Tavily research above).

## 2b. The phases schema — the one definition of a valid plan

The LLM does not draft free text any more. It drafts JSON in one
fixed shape, defined once in `backend/agents/roadmap_schema.py`
(plain dataclasses, no Pydantic) and shared by the LLM prompt,
the validator, the database storage and the frontend:

```
roadmap_title, goal, summary, estimated_duration_weeks,
sources [{title, url}],
phases [{phase_number, title, description, duration_weeks,
         modules [{module_number, title, description,
                    estimated_hours,
                    difficulty beginner|intermediate|advanced,
                    prerequisites [], topics [],
                    resources [{title, url,
                                type video|article|course|docs|book|project,
                                is_free}],
                    outcomes [], project (optional)}]}]
```

`validate_roadmap_json(data, allowed_urls)` returns
`(ok, errors, cleaned)` and enforces every rule, each with a
plain error string:

- Phases non-empty; **3–6 modules per phase**; **4–10 topics per
  module**; **at least 2 resources per module**.
- No empty fields: titles, descriptions, summary, topics and
  resource entries must all be non-blank.
- No placeholder text: "lorem", "TODO", "example.com",
  "placeholder", "xxx" anywhere.
- No duplicate module titles across the whole roadmap.
- `difficulty` in beginner / intermediate / advanced;
  resource `type` in video / article / course / docs / book /
  project.
- Every resource URL is http(s), **and** when `allowed_urls` is
  given it must be one of the URLs the research actually found —
  a resource the research never found is an invented link and is
  rejected, never silently kept. `roadmap_json_schema()` returns
  the same shape as JSON Schema for the frontend.

`draft_phases_plan(goal_text, days, research, skills, job_notes,
level, hours_per_week)` (`roadmap_engine.py`) asks the LLM
(role `"reasoning"`) to draft in that shape, grounded on the
Tavily content, the vendored grounding text and the job notes —
and the model may use only researched URLs. On a validation
failure it re-prompts once per failure with the error list, **max
2 retries total**, then gives up and returns `None` — it never
raises. `phases_to_template(phases, goal_text)` maps the
validated phases onto the template shape the rest of the engine
already understands: phase → milestone, module → item, with the
module's detail carried along as extra keys on the item
(`difficulty`, `prerequisites`, `outcomes`, `project`,
`resources`, `estimated_hours`). A module's estimated hours
become item minutes, clamped to **60–480** per item.

## 3. The one pipeline — chat and the API share it

`generate_roadmap_for_user(user, *, goal, days, daily_minutes,
level, hours_per_week, reason, ease, style,
custom_requirements, build_mode, standard_key)`
(`roadmap_engine.py`) is the ONE pipeline every build goes
through. It creates a `RoadmapGeneration` row (see §3b) and walks
it through three steps — **"Searching the web" → "Reading
sources" → "Building roadmap"** — then calls `build_roadmap`
with the research result. When the build finishes, the row is
`done` with the roadmap linked; when it fails, the row is
`failed` with the plain error and the `ValueError` is raised to
the caller — a row is never left stuck in `processing` (a
`finally` clause closes it as failed even if the tracking code
itself breaks). Chat's `_finish_setup` (`agents/roadmap.py`)
calls this service, and so does `POST /roadmaps/generate/`.

`build_roadmap(user, goal, days, ...)` runs **synchronously** in
the request that asked for it and returns the finished `Roadmap`
row (or raises a plain-words `ValueError`, which the view turns
into a 400). It gained optional `research=None` / `level` /
`hours_per_week` arguments:

- **Pick the plan** — a matching template or stored roadmap
  first; otherwise the phases draft (§2b) comes first, and only
  if it returns `None` does the engine fall back to the older
  template-shaped LLM draft (`_draft_llm_plan`). A goal with no
  template, no stored roadmap AND no provider fails with the
  real provider reason in plain words — never silently with
  another goal's roadmap.
- **Personalise** — scale/split items so the total minutes fit
  `days × daily_minutes × working days`. Milestone dates are set
  in proportion to each milestone's minutes (`allocate_spans` in
  `tasks/services.py`).
- **Apply the style** — Detailed leaves the plan alone; 80/20
  keeps the first 20% of each milestone's items; Custom keeps only
  items matching the focus words. (The style is a stored field:
  new interview builds record `"custom"`, so this step usually
  leaves the plan alone.)
- **Enrich from the snapshots** — a template item whose title
  shares words with a vendored topic gets that topic's real
  sub-topics. Enriching never appends items and never changes
  titles, order, minutes or item count.
- **Validate** (`validate_plan`) — at least 1 milestone, minutes
  fit the budget, no duplicate topics.
- **Save + assign** — the new version is saved (the old Active
  roadmap is archived), and `assign_tasks` assigns the next 7
  days of tasks. Every build, replace or replan re-assigns
  today's tasks from the new roadmap.
- **Description** — exactly 3 lines: what it is + length; ground
  covered; style + practice. Editable by hand (PATCH).

A curated-template or stored-roadmap build **never calls the
provider at all** — the LLM is only asked when no template and
no stored roadmap match, so a dead provider cannot break a
template build.

## 3b. The generation queue (RoadmapGeneration)

`RoadmapGeneration` (`roadmaps/models.py`, migration
`roadmaps/0009_roadmap_updated_at_roadmapgeneration.py`) is one
row per build request: `user`, `goal`, `status` queued /
processing / done / failed, `current_step`, `steps` JSON
(`[{label, status}]` — status pending / active / done),
`roadmap` (nullable FK, set when done), `error` (plain text when
failed), `created_at`, `updated_at`. `Roadmap` also gained
`updated_at` (`auto_now`) in the same migration.

The API (`roadmaps/views.py`, `roadmaps/urls.py` — all rows
filtered by `request.user`):

- `POST /roadmaps/generate/` `{goal, days?, daily_minutes?,
  level?, hours_per_week?}` — creates the row and builds
  **synchronously in the request** (there is no worker yet, same
  pattern as the ReportRequest queue); returns **202** with the
  generation row. `days` is 7–364 (default 84), `daily_minutes`
  15–480 (default 60), `hours_per_week` 1–168 (optional). A
  failed build returns 400 with the plain error plus the failed
  row. Throttled: at most **5 builds per user per hour**
  (`GenerateRoadmapThrottle`, POST only — listing the queue is
  free).
- `GET /roadmaps/generate/` — the user's rows, newest first.
- `GET /roadmaps/generate/<id>/` — one row, owner only (404
  otherwise).
- `GET /roadmaps/generate/latest/` — the newest row, or **404**
  when the user has never generated one.

The Roadmap page polls `GET /roadmaps/generate/latest/` every
**2 seconds** while the newest row is queued/processing, shows
the three steps with the current one highlighted, and reloads
the fresh roadmap when the row turns done (see §7).

## 4. Days, topics, sub-topics — the five levels

Roadmap → Milestone → Day → Topic → Sub-topic. **Days are
derived; there is no Day model.** `roadmap_day_plan` in
`tasks/services.py` lays each milestone's items over its date
range with the same splitter `assign_tasks` uses, so the Roadmap
page and the task list always agree about which topic belongs to
which day. The invariant: **every item appears on exactly one day
inside its own milestone's span** — if a milestone's minutes still
cannot fit its span, its last items land on the span's last
working day, over-full, instead of vanishing.

`GET /api/v1/roadmaps/<id>/` returns the nested shape: milestones
→ `days` → topics → sub-topics, with each topic's status from the
user's real tasks (Done only when every task for the topic is
Done). A sub-topic shares its topic's status. Each day also
carries `practice_session` + `interview_questions` + `resources`,
built from that day's own topics and shown in the day view and
the topic panel — a day with no topics carries empty fields,
never an invented practice session. A topic split across days
keeps exactly one " (continued)" on its later parts; the suffix
never stacks.

**Durations stay in days** (SRS rule). `estimated_duration_weeks`
on the roadmap is a display conversion only: `ceil(total_days /
7)` (84 days → 12 weeks). A phase's `duration_weeks` is likewise
derived from its days.

**Video rule (hard):** only a vendored link with kind `"video"`
and a `youtube.com/watch` URL is ever embedded as `video_url`.
Everything else gets `video_url: null` and the panel shows a
YouTube search link. Nothing ever invents a video URL.

## 5. Milestone Details (the self-study guide)

Each milestone has a **Details** button:
`POST /api/v1/roadmaps/<id>/milestones/<index>/details/` asks the
configured LLM (reasoning role) to research that milestone into
sequenced study topics, falls back offline to the milestone's own
items when no provider answers, and caches the result on the
milestone so a second click is instant. The guide keeps four
sections — WHY THIS MATTERS, YOUR SELF-STUDY SEQUENCE — FOLLOW IT
IN THIS ORDER, MISTAKES TO AVOID, THE EFFECTIVE WAY TO COVER IT —
and the sequence splits the milestone into its main topics, then
lists ALL the sub-topics of each topic in order, with videos and
docs only as supporting material under each topic. Every milestone
also carries `mistakes_to_avoid` / `effective_way` on the Roadmap
page itself.

## 6. Editing — every edit saves a new version

On the Roadmap page or in chat (Supervisor actions like "rename
milestone 2" or "add a topic to day 5"), you can change the goal,
title, milestone headings/content/items/durations, and add/delete/
reorder anything down to sub-topics. Every edit saves a **new
roadmap version** (reason "User Request") and archives the old one
— the old row is never overwritten (`roadmaps/versions.py`).
Chat edits return `roadmap: null`; the frontend re-fetches after
every chat reply, so the page shows the new version at once.
Page edits (and activating a roadmap) also rebuild the next 7
days of tasks from the new version, so Today follows the Active
roadmap at once — the same refresh the chat actions do
(`agents/actions.py: _refresh_tasks`).
"Add a topic to day 5" replies with the day the topic actually
landed on (the day plan is minute-derived, so it may differ from
the day asked for).

## 7. The Roadmap page (phases layout)

`frontend/src/pages/RoadmapView.jsx` renders the roadmap as
**phases → modules**, from the new `phases` field on the roadmap
serializer (see §8). The page is built from
`frontend/src/components/roadmap/`:

- `RoadmapHeader.jsx` — title, goal, inline title/description
  editors, overall progress.
- `PhaseNav.jsx` — jump links to each phase (sticky sidebar on
  desktop, horizontal stepper below 768px).
- `PhaseSection.jsx` — one section per phase (phase = one
  milestone): number, title, description, duration in weeks +
  days, phase progress, its module cards, and the milestone edit
  controls.
- `ModuleCard.jsx` — one module (module = one milestone item):
  title, description, difficulty badge, estimated hours, topics
  as chips with their done state, resources, outcomes, project
  block (only when non-empty), and a checkbox that toggles the
  whole module done via `PATCH /roadmaps/<id>/progress/` (see
  §8). Expanding a card shows the **day view inside it** — the
  same day layout the page has always used (topics, practice
  session, interview questions, resources) — and clicking a
  topic still opens the existing `TopicPanel.jsx`.
- `ResourceList.jsx` — a module's resources, with the free/paid
  mark.
- `ProgressBar.jsx` — one labelled progress bar, reused by the
  header, every phase and every module.
- `RoadmapSkeleton.jsx` — the loading placeholder.

Kept from before: the Timeline / Graph toggle, the day view
(inside each module card now), the TopicPanel, inline goal /
title / description edits, and "New roadmap" still opens Chat.
Dark-only, no new dependencies. While a generation is running,
the page shows the generation card (goal + the three steps, the
current one highlighted) and polls
`GET /roadmaps/generate/latest/` every 2 seconds until the row
is done or failed.

## 8. Module completion — progress comes from real tasks

The serializer (`roadmaps/serializers.py`) adds to the roadmap:

- `updated_at`, `estimated_duration_weeks` (`ceil(total_days /
  7)`), `overall_progress` (0..1 — done items / all items, from
  the user's real `DailyTask` rows; an item counts as Done only
  when its tasks exist and every one is Done).
- `phases`: one phase per milestone, in order — `phase_number`,
  `title`, `description`, `duration_weeks`,
  `duration_days`, `progress`, and `modules` with
  `module_number`, `title`, `description`, `estimated_hours`,
  `difficulty`, `prerequisites`, `topics` (the item's sub-topic
  titles), `resources` (`{title, url, type, is_free}`),
  `outcomes`, `project`, `done`, `progress`, and `days` (the
  same shape as the existing day objects — the days holding that
  module's topic). A resource is marked free (`is_free: true`)
  only for `youtube.com` / `youtu.be` / `roadmap.sh` hosts —
  Hunar does not guess about other sites' paywalls.

`PATCH /roadmaps/<id>/progress/` `{milestone_id, item_index,
done}` marks the module's real tasks Done (or back to Pending —
tasks are never deleted here) and returns `overall_progress`,
recomputed through the serializer itself so the number can never
drift from the one the page shows. An out-of-range item index is
a 400; a roadmap or milestone that is not the user's is a 404.

## 9. Uploads — two kinds

- **A user's own roadmap file** (`POST /api/v1/roadmaps/upload/`,
  PDF or `.txt`, max 5 MB): built exactly as written (source
  Uploaded), then the Roadmap Agent recommends additions/updates —
  each applied only if the user accepts it
  (`POST .../recommendations/ {index, accept}`).
- **An admin template upload** (`POST /api/v1/admin/roadmaps/upload/`,
  admin-only): the file becomes a reusable `StandardRoadmap` other
  users can pick. The admin library (`AdminRoadmaps.jsx` tab in
  the Admin Dashboard) lists every roadmap in the system: the
  stored rows (with search, edit in place, and delete for
  uploaded and agent-built rows — a vendored row can only be
  deactivated) plus, in a separate read-only section, every
  user Roadmap (owner, title/goal, version, status, days,
  created date, newest first). The vendored
  snapshot files are NOT listed there: migration 0010 deleted
  the vendored rows, and the snapshots are reference data, not
  library entries — so a standard build for a vendored-only goal
  (Full-Stack, Android, QA, Technical Writer) refuses with a
  plain error instead of building from a snapshot. Uploads feed
  `GET /roadmaps/standard/` and Standard/Customised builds.
- **An admin agent build** (`POST /api/v1/admin/roadmaps/build/`,
  admin-only, "Build with agent" form in the same tab): the admin
  names a goal (and days, keywords, or an existing key to rebuild)
  and the Roadmap agent researches it (§2) and stores the
  finished plan as a `StandardRoadmap` with source `"agent"`.
  The reply also lists the research sources actually used, so the
  admin can see what the template was built from.


---

## 10. v4 Upgrade: Asynchronous 9-Stage Deep-Reasoning Pipeline & Date-Free Scheduling (27 Nov 2026)

Roadmap generation now supports a full **9-stage LangGraph deep-reasoning subgraph** (`backend/agents/deep_roadmap_pipeline.py`) backed by an in-process `ThreadPoolExecutor(max_workers=2)` worker (`backend/roadmaps/worker.py`) and `python manage.py run_roadmap_worker`:

1. **10 Live Progress Steps** written to `RoadmapGeneration.steps` (with `status`, `note`, `percent`, and live `notes` preview):
   `Understanding your goal` → `Mapping required skills` → `Searching the web` → `Reading sources` → `Learning from successful people` → `Ordering & prioritising` → `Building phases & modules` → `Reviewing my own plan` → `Scheduling days` → `Done`.
2. **Success-Path Learning (`ProvenPath`)**: Tavily parallel queries include real-person career-switch stories, interviews, and hiring-manager advice. Extracted patterns (`common_sequence`, `typical_duration_range`, `must_have_projects`, `frequent_mistakes`, `differentiators`, `evidence[{source_url, claim}]`, `confidence`) are verified strictly against fetched research URLs—no fabricated people or links.
3. **Self-Critique Loop**: Up to 2 skeptical reviewer iterations (`role="reasoning"`) identify missing skills, ordering issues, or duplicates, apply structured patches, and record a concise `reasoning_summary`.
4. **Pure-Python Date-Free Day Scheduler (`backend/agents/scheduler.py`)**: Topologically orders prerequisites, packs tasks into `Day 1`, `Day 2`, … without ever exceeding `daily_minutes`, splits oversized tasks (`Part 1/2`), adds a spaced review day every ~6 learning days and a checkpoint project day at each phase end, and emits **zero calendar dates** on the roadmap UI.
5. **SSE + Cancel + Crash Recovery**: `GET /api/v1/roadmaps/generate/<id>/stream/` streams live progress (with 2s polling fallback), `POST /api/v1/roadmaps/generate/<id>/cancel/` aborts cleanly between stages, and `RoadmapsConfig.ready()` recovers stuck `processing` rows on server restart.
