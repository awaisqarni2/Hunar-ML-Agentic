# Product Requirements Document (PRD) — Hunar (`Hunar-ML-Agentic`)

---

## 1. Document Control & Executive Summary

| Field | Value |
| :--- | :--- |
| **Product Name** | **Hunar** — Multi-Agent AI Career Coach & Diagnostic Learning Platform (`Hunar-ML-Agentic`) |
| **Document Version** | `PRD v2.0` (Qwen3-1.7B Offline-First & Outline-First Release) |
| **Date** | `2026-12-07` |
| **Project Context** | BSIT Final Year Project (FYP) |
| **Primary Stack** | Django 5 + Django REST Framework, React 19 + Vite, LangGraph `StateGraph`, Hybrid RAG (`BM25 + TF-IDF + RRF`), `unsloth/Qwen3-1.7B` QLoRA / `Q4_K_M` GGUF |
| **Related Specifications** | [CONTRACT.md](../CONTRACT.md), [docs/ARCHITECTURE.md](ARCHITECTURE.md), [docs/DECISIONS.md](DECISIONS.md), [docs/DATASET.md](DATASET.md) |

### Executive Summary
**Hunar** is a full-stack, offline-capable **Multi-Agent AI Career Coach and Personalized Learning Platform** built with **Django 5**, **React 19**, **LangGraph**, **Hybrid RAG**, and a self-hosted fine-tuned **`Qwen3-1.7B`** language model (`MODEL_LABEL = "1.7b"`). It creates personalized, date-free (`Day 1..N`) career roadmaps across tech, management, marketing & sales, communication, cybersecurity, AI/ML, and design tracks; stages curriculum delivery as a fast **outline first** followed by **on-demand module research and 3-MCQ topic teaching**; grounds every link and video in verified retrieval results; and measures **Verified Skill Mastery** (`>= 70%` diagnostic quiz bar) separately from checklist completion.

### Core Architectural Principle
> **The fine-tuned model is the voice, router, and structure-following coach; deterministic Python owns retrieval, ranking, verified URLs/video metadata, placeholder substitution (`[[video:<id>]]`, `[[doc:<id>]]`), quiz grading, weighted mastery math, scheduling, validation, and database truth.**

---

## 2. Problem Statement & Product Vision

### Problems Solved
1. **Hallucinated Links & Paid API Dependency**
   Generic AI assistants invent broken URLs and depend on external paid APIs (`OpenAI`, `Gemini`, `Groq`, `Tavily`) that fail during offline demos and carry recurring cost (`\$0` API dependency required). Hunar pairs local **Hybrid RAG** (`verified_kb_v3.json` + scraped web knowledge) with deterministic URL validation (`backend/tools/postprocess.py`) and placeholder substitution so the LLM never invents URLs, video titles, or view counts.
2. **Generic, One-Size-Fits-All Roadmaps**
   Learners waste weeks re-studying fundamentals they already know or attempting schedules misaligned with their daily bandwidth. Hunar inspects `Profile` (`goal`, `level`, `skills`, `education`, `identified_weaknesses`) and `PlanSettings` (`daily_minutes`, `working_days`) to skip mastered topics and pace tasks accordingly.
3. **"Fake Progress" Checkboxes**
   Checking off items does not prove competence. Hunar decouples **Completion %** (effort-weighted across topic activities) from **Verified Skill Mastery %** (`>= 70%` diagnostic quiz pass threshold in `backend/roadmaps/mastery.py`), automatically flagging below-threshold topics for review.
4. **Slow Monolithic Curriculum Generation**
   Generating every module's deep reading, links, and quizzes upfront causes high latency on CPU hardware. Following Addendum 3 (`Decision 13`), Hunar stages generation cleanly: fast **`outline_brief`** first, then on-demand **`module_overview` / `module_topics`**, then on-demand **`topic_teach` / `topic_mcq`**.

### Product Vision
Enable any learner — even on an 8 GB RAM CPU laptop with **Wi-Fi OFF** — to converse with an intelligent career coach, generate an evidence-grounded learning roadmap tailored to their profile, study individual topics with verified videos/docs and 3-MCQ verification, track daily tasks, and receive on-demand progress reports.

---

## 3. Target Users & Personas

### Primary Persona — The Goal-Driven Learner
- **Profile:** BSIT/CS students, self-taught developers, and career switchers across engineering, AI/ML, cybersecurity, product/management, marketing/sales, UX design, and communication tracks.
- **Needs:** Clear step-by-step career path tailored to existing skills and `daily_minutes` (default `60`), trustworthy documentation and video walkthroughs, interactive practice/quizzes to prove mastery, and flexible daily task carry-over/replanning when life interrupts.

### Secondary Persona — Platform Administrator / FYP Evaluator
- **Profile:** System administrator or academic evaluator inspecting telemetry, user accounts, agent reliability, LLM engine status, and standard roadmap templates.
- **Needs:** Custom React Admin Dashboard (`/admin`) covering system metrics, user management, event-only `AgentLog` filtering, LLM provider status, weak-performance threshold settings, and standard/user roadmap management — plus verifiable offline demo scripts.

---

## 4. Scope, Non-Goals & Settled Constraints

### In-Scope (v1 Release Target)
- Full JWT + 6-digit PIN-locked authentication (`accounts`, `profiles`).
- Multi-agent conversational coach (`supervisor -> roadmap | tracker | settings -> respond`) built on LangGraph `StateGraph` with plain-function fallback.
- Outline-first roadmap builder + Industry Standard / Customised modes + PDF/`.txt` custom roadmap upload + on-demand module enrichment and topic workspace (`read`, `practice`, `quiz`, `project`).
- Daily task tracker (`Pending` / `Done` / `Dismissed`), 7-day carry-over popup, rolling 14-day pace forecast, Check-In resolution, and weak-performance detection.
- On-demand progress reports (`ReportRequest` queue + synchronous generate helper) and `/api/v1/system/model-status/` telemetry.
- Self-hosted English-only `unsloth/Qwen3-1.7B` (`MODEL_LABEL = "1.7b"`) trained with QLoRA on Kaggle T4/P100 (`model.ipynb`), exported to Hugging Face (`LoRA` + `Q4_K_M` GGUF), served locally via `llama-server` / Ollama with `SmartLocal` fallback.

### Explicit Non-Goals & Settled Removals (`CONTRACT.md` & `docs/DECISIONS.md`)
- **Zero External Commercial AI APIs:** No `OpenAI`, `Anthropic`, `Gemini`, `Groq`, or `Tavily` in runtime or dataset synthesis; existing external provider wrappers stay behind disabled feature flags.
- **English-Only v1 (`Decision 12`):** `LANG_ROMAN_URDU` defaults to `false`; Roman Urdu training and default evaluation metrics are disabled for v1 quality while keeping language detection hooks intact for future expansion.
- **Deleted Modules (must remain `404` / absent):** No `Subscription` / `/billing/` module, no Celery/Redis or `/jobs/` app (`RoadmapGeneration` uses in-process worker + SSE/polling), and no scheduled daily report cron (`PlanSettings.report_time` and `run_scheduler` are deleted; reports are on-demand only).
- **Deferred Workstreams (Priority Overrides):** Colab training (`mode-collab.ipynb`) is deferred in favor of Kaggle-only training (`model.ipynb`). ThinkPad T450 latency/RAM benchmarking (Gate 1) and full Django/frontend Addendum 3 integration (Gates 7–D) are scheduled after Gate 5, Gate 6, and the 10-roadmap Gate 3 pilot.

---

## 5. Functional Requirements

### FR-1: Authentication, 6-Digit PIN Lock & Tenant Isolation
- **Requirement:** Support registration (`name`, `email`, `username`, `password`, `pin`, `pin2`), login returning JWT `refresh` (`localStorage`) and `access` carrying an `unlocked` claim (`sessionStorage`), token refresh, and 6-digit PIN verification/change/reset.
- **Acceptance Criteria:**
  - Every data endpoint enforces `IsAuthenticated + IsUnlocked` (excluding auth, PIN, and health checks) and filters by `request.user`. Cross-user resource access returns `404`.
  - Registration creates `User`, `Profile` (`goal=""`), and `PlanSettings` (`daily_minutes=60`) only — zero demo roadmaps, tasks, chats, or stats.
  - `POST /api/v1/auth/set-pin/` rejects non-6-digit values with `400`; 5 failed PIN attempts lock verification for 5 minutes.

### FR-2: Learner Profile & CV Parsing
- **Requirement:** Manage learner profile (`full_name`, `goal`, `level` in `{Beginner, Intermediate, Advanced}`, `skills` JSON, `education` JSON, `onboarding_status`, `identified_weaknesses`) and PDF CV extraction via `GET/PATCH /api/v1/profile/` and `POST /api/v1/profile/cv/`.
- **Acceptance Criteria:**
  - Accepts PDF files `<= 5 MB`; scanned or textless PDFs return an explicit validation error rather than silently clearing profile fields.

### FR-3: Multi-Agent Conversational Coach & Sessions
- **Requirement:** Provide session-based chat (`GET/POST/PATCH/DELETE /api/v1/chat/sessions/`, `GET /api/v1/chat/messages/`, `POST /api/v1/chat/`, `GET /api/v1/chat/models/`, `POST /api/v1/chat/transcribe/`).
- **Acceptance Criteria:**
  - Orchestration runs a LangGraph `StateGraph` (`supervisor -> roadmap | tracker | settings -> respond`) backed by PostgreSQL checkpointer in deployment or SQLite/in-memory checkpointer offline, falling back cleanly to plain-function nodes if LangGraph is unavailable.
  - Sticky routing persists in `ConversationState`; `user_id` is always server-injected into tools, never read from LLM text.
  - Replies stay concise, attach `2-3` follow-up `suggestions`, handle casual greetings cleanly without attaching unrelated sources, and respond with an explicit offline/abstention notice when model/context evidence is unavailable (`"Hunar is offline... Try Later"` when model unreachable).

### FR-4: Outline-First, On-Demand Roadmap Generation & Editing
- **Requirement:** Support creating, customizing, uploading, viewing, and versioning career roadmaps (`GET/POST /api/v1/roadmaps/`, `/active/`, `/pending/`, `/standard/`, `/upload/`, `/generate/` + SSE stream/cancel, `/personalized/`, `/update/`, `/activate/`, `/milestones/...`).
- **Acceptance Criteria:**
  - Supports **Industry Standard** (curated library templates) and **Customised** (tailored to profile skills and `daily_minutes`) build modes, plus 80/20 / Detailed / Custom styles and single-active-roadmap replacement confirmation (`PendingRoadmapRequest`).
  - Staged Addendum 3 curriculum flow: fast **`outline_brief`** (phases + modules with brief goal-tailored explanations) -> on-demand per-module enrichment (`modules/<item_index>/enrich/`, `milestones/<index>/details/`) -> on-demand per-topic teaching (`topic/explain/`, `topics/<item_index>/`).
  - Uploaded roadmaps (`.pdf` or `.txt`, `<= 5 MB`) preserve uploaded structure first and attach opt-in AI recommendations applied only when `accept=true`.
  - Manual edits save a new version (`Roadmap.version`) and archive the prior version. Roadmap milestones contain relative day numbers (`Day 1..N`) only — zero calendar dates.

### FR-5: Interactive Topic Workspace, Video Panel & Diagnostic Mastery Engine
- **Requirement:** Provide an interactive workspace for each topic (`TopicPanel.jsx`, `roadmaps/mastery.py`, `quizzes/submit/`, `activities/progress/`, `videos/...`).
- **Acceptance Criteria:**
  - Separates **Completion %** (effort-weighted over `read=1.0`, `practice=1.5`, `quiz=1.5` required activities, plus optional `project=2.0`) from **Skill Mastery %** (`MASTERY_PASS_THRESHOLD = 70`).
  - Topic teaching generates crisp explanations, hands-on practice, and `3` context-grounded MCQs; scoring `< 70%` marks the skill as needing review and updates `Profile.identified_weaknesses`.
  - Video links (`[[video:<id>]]`) and documentation links (`[[doc:<id>]]`) come from verified retrieval pools/tools, substituted by Python and playable directly in the topic workspace.

### FR-6: Daily Task Tracker, Carry-Over, Forecasting & Replanning
- **Requirement:** Manage daily execution (`GET/POST /api/v1/tasks/`, `PATCH/DELETE /api/v1/tasks/<id>/`, `/week/`, `/next-day/`, `/carryover/`, `GET /api/v1/tracker/forecast/`, `POST /api/v1/tracker/replan/`, `GET /api/v1/checkin/pending/`, `POST /api/v1/checkin/<id>/resolve/`).
- **Acceptance Criteria:**
  - Task status is strictly `{Pending, Done, Dismissed}`.
  - Unfinished tasks from the past 7 days surface in the Today carry-over popup; accepting creates a new `Pending` task rather than inventing a new status.
  - Tracker owns calendar `start_date` mapping, rolling 14-day completion forecast, confirmed schedule replanning, and Check-In recovery.
  - `evaluate_performance` checks `SystemSetting` thresholds (`weak_window_days`, `weak_threshold`, `weak_cooldown_days`) to trigger synchronous weak-performance adaptation.

### FR-7: On-Demand Progress Analytics, Reports & System Model Status
- **Requirement:** Expose learner progress metrics, on-demand report queueing/generation, and live model/RAG status (`GET /api/v1/roadmaps/<id>/progress/`, `.../mastery/`, `GET /api/v1/reports/`, `POST /api/v1/reports/request/`, `GET /api/v1/reports/queue/<id>/`, `POST /api/v1/reports/generate/`, `GET /api/v1/system/model-status/`).
- **Acceptance Criteria:**
  - Numbers (`completion_rate`, `streak`, `avg_score`, milestone %) are computed deterministically in Python; the model writes summary/coaching tips only (with `summary_type = Basic` template fallback offline).
  - `/api/v1/system/model-status/` accurately reports active engine mode, reachability, model identifier, and local RAG dataset/KB counts.

### FR-8: Local Hybrid RAG, Polite Scraper & URL Verification Guard
- **Requirement:** Provide local offline retrieval and optional live web enrichment (`backend/hunar_ml/rag.py`, `hunar_lm/scraper/`).
- **Acceptance Criteria:**
  - Combines BM25 + TF-IDF + Reciprocal Rank Fusion (RRF) over `verified_kb_v3.json` (`100` roadmaps across Tech, Management, Marketing & Sales, Communication, Design, AI/ML, Cybersecurity) and `144` cleaned scraped docs (`scraped_web_knowledge.jsonl`).
  - Live scraping (`ddgs`, `trafilatura`, `yt-dlp`, `youtube-transcript-api`, RSS) respects `robots.txt`, avoids synthetic/LLM-generated facts, enforces explicit network timeouts on every call, and never blocks offline usage.
  - Post-processor strips any URL absent from verified retrieval/tool results; assistant targets use `[[video:<id>]]` and `[[doc:<id>]]` placeholders instead of raw URLs.

### FR-9: Self-Hosted Model Lifecycle (`Qwen3-1.7B` Kaggle -> Hugging Face -> Local GGUF)
- **Requirement:** Train, evaluate, export, and serve Hunar's dedicated small language model (`unsloth/Qwen3-1.7B` / `unsloth/Qwen3-1.7B-unsloth-bnb-4bit`, `MODEL_LABEL = "1.7b"`).
- **Acceptance Criteria:**
  - Training runs on Kaggle free-tier T4/P100 (`model.ipynb`) with `fp16` (no `bf16`), `enable_thinking=False`, `<think>` stripping, resumable `save_steps`, LoRA + `Q4_K_M` GGUF upload to Hugging Face via Kaggle Secrets (`HF_FULL_ACCESS` — never hardcoded), and a standalone last-cell HF demo.
  - Default runtime serving uses local offline `llama-server` / Ollama (`Q4_K_M` GGUF) with optional remote GPU tunnel mode and automatic `SmartLocal` fallback when the model server is unreachable or returns invalid output.

### FR-10: Custom React Admin Dashboard
- **Requirement:** Serve a dedicated admin interface at `/admin` (login at `/admin/login`) backed by `/api/v1/admin/` (`users`, `analytics`, `logs`, `settings`, `roadmaps`, `llm-providers`).
- **Acceptance Criteria:**
  - Tabs include `Overview`, `Users`, `Analytics`, `Agent Logs`, `LLM Providers`, `System Settings`, and `Roadmaps` (Django `/admin/` remains superuser technical fallback only).
  - Admins cannot delete their own account, cannot delete vendored standard roadmaps (deactivate only), and `AgentLog` views omit passwords, PIN hashes, and raw chat text.

---

## 6. System Architecture, API Surface & Data Model

### High-Level Architecture

```mermaid
flowchart TB
    UI["React 19 + Vite UI (/home, /today, /roadmap, /dashboard, /admin)"] -->|"REST JSON + JWT + PIN Unlocked"| API["Django 5 + DRF API (/api/v1/)"]
    API -->|"LangGraph StateGraph + Fallback"| AGENTS["3-Agent Orchestrator (Supervisor, Roadmap, Tracker)"]

    subgraph MODEL["Self-Hosted Inference (Zero External AI APIs)"]
        LOCAL["Local GGUF Q4_K_M (llama-server or Ollama)"]
        REMOTE["Optional Remote GPU Tunnel (model.ipynb)"]
        FALLBACK["SmartLocal Deterministic Fallback"]
    end

    subgraph RETRIEVAL["Knowledge & Verification Layer"]
        RAG["Hybrid RAG (BM25 + TF-IDF + RRF)"]
        KB["verified_kb_v3.json (100 Tracks) + 144 Scraped Docs"]
        GUARD["Python URL & Placeholder Guard"]
        KB --> RAG
    end

    subgraph CORE["Deterministic Python Engines & DB"]
        TOOLS["Server-Scoped Tool Registry"]
        MASTERY["Mastery & 3-MCQ Grader (70% Bar)"]
        SCHED["Date-Free Day Scheduler & Tracker Forecast"]
        DB[("SQLite Offline Default / PostgreSQL")]
    end

    AGENTS <-->|"ChatML + enable_thinking=False + tool_call"| MODEL
    AGENTS <-->|"Verified Evidence"| RETRIEVAL
    AGENTS --> TOOLS
    TOOLS --> MASTERY
    TOOLS --> SCHED
    MASTERY --> DB
    SCHED --> DB
    API --> DB
```

### Core Data Models
- **Identity & Settings:** `User` (role, `pin_hash`, lockout fields, dormant `plan`), `Profile` (`goal`, `level`, `skills`, `education`, `identified_weaknesses`), `PlanSettings` (`daily_minutes=60`, `working_days`, `timezone`, `language`), `SystemSetting` (`weak_window_days`, `weak_threshold`, `weak_cooldown_days`, `default_daily_minutes`).
- **Curriculum & Mastery:** `Roadmap` (`title`, `total_days`, `version`, `status`, `style`, `build_mode`, `standard_key`), `StandardRoadmap`, `PendingRoadmapRequest`, `RoadmapGeneration`, `Milestone` (items JSON), `TopicActivityProgress`, `AssessmentAttempt`, `SkillMastery`, `TopicLessonCache`.
- **Execution & Conversations:** `DailyTask` (`Pending`/`Done`/`Dismissed`), `DailyReport`, `ReportRequest`, `CheckIn`, `ChatSession`, `Message`, `ConversationState`, `AgentLog` (event telemetry only).

### Grouped REST API Surface (`/api/v1/`)
- **Auth & Profile:** `/auth/register/`, `/auth/login/`, `/auth/refresh/`, `/auth/set-pin/`, `/pin/verify/`, `/pin/change/`, `/pin/reset/`, `/health/`, `/profile/`, `/profile/cv/`.
- **Chat & System:** `/chat/`, `/chat/models/`, `/chat/transcribe/`, `/chat/messages/`, `/chat/sessions/`, `/system/model-status/`.
- **Roadmaps & Mastery:** `/roadmaps/`, `/roadmaps/active/`, `/roadmaps/pending/`, `/roadmaps/standard/`, `/roadmaps/upload/`, `/roadmaps/personalized/`, `/roadmaps/topic/explain/`, `/roadmaps/generate/` (+ `/latest/`, `/<id>/`, `/<id>/stream/`, `/<id>/cancel/`), `/roadmaps/<id>/mastery/`, `/roadmaps/<id>/activities/progress/`, `/roadmaps/<id>/quizzes/submit/`, `/roadmaps/<id>/milestones/...`, `/roadmaps/<id>/videos/...`.
- **Tracker & Reports:** `/tasks/`, `/tasks/carryover/`, `/tracker/forecast/`, `/tracker/replan/`, `/checkin/pending/`, `/reports/`, `/reports/request/`, `/reports/queue/`, `/reports/generate/`.
- **Admin:** `/admin/users/`, `/admin/analytics/`, `/admin/logs/`, `/admin/settings/`, `/admin/roadmaps/`, `/admin/llm-providers/`.

---

## 7. UX / UI Design Specification

- **Routes (`frontend/src/App.jsx`):** `/` & `/home`, `/today`, `/roadmap`, `/dashboard`, `/settings`, `/pin`, `/login`, `/admin/login`, `/admin` (`/llm-providers` redirects to `/admin?tab=llm-providers`).
- **Visual Design Tokens (`frontend/src/index.css`):**
  - Dark UI throughout: background `#070C14`, icon rail `#0A1220`, cards `#0F1A2E`, hover `#14233D`, subtle borders `rgba(255,255,255,0.08)`, font `Plus Jakarta Sans`.
  - Semantic status palette: Emerald `#10B981` (done/mastered), Blue `#2563EB` / `#60A5FA` (active/pending), Amber `#D97706` (missed/needs review).
  - Plain hand-written CSS (no Tailwind, no FullCalendar/Recharts dependencies).
- **Key Workspace Flows:**
  - Slim left navigation rail (`NavigationRail.jsx`) + clean Chat composer (`InputDock.jsx`) with `+` CV/file picker and 2-3 follow-up suggestion pills under the latest reply.
  - Roadmap Timeline & Graph views (`RoadmapView.jsx`, `RoadmapGraph.jsx`) showing `Day 1..N` phases/modules ("Next" label only) and docked `TopicPanel.jsx` with Done/Learning toggle, playable YouTube video, verified docs, 3-MCQ diagnostic quiz, and inline AI Tutor prompt.
  - Today task board with 7-day carry-over modal and Dashboard with "Your Progress" mastery breakdown, model engine badge, and on-demand "Request report" flow.

---

## 8. AI / ML Data Governance & Evaluation Plan

### Current Verified Gate 2 Dataset Baseline (`hunar_lm/data/dataset_stats.json`)
Earlier prototype runs (`Qwen2.5-3B` / `8,380`-sample bilingual build cited in legacy docs) suffered from cross-split track and prompt leakage and bilingual interference (`Decision 11-14`). Gate 2 rebuilt the English-only v1 dataset with strict by-roadmap partitioning, retrieval isolation, exact + MinHash deduplication, and a hard build-time leakage gate:

- **Validated Split Sizes:** `4,477` unique English (`en`: `4,477`, `ur_rom`: `0`) samples — **`3,685` train / `367` val / `425` test**, `0` schema validation errors.
- **Zero-Leakage By-Roadmap Split (`132` unique tracks):** `102` train / `15` val / `15` test tracks (`12` KB `HELD_OUT_TEST_TRACKS` including all 4 `Cybersecurity` tracks + `10` disjoint `HELD_OUT_VAL_TRACKS`).
- **Measured Leakage & Dedup Checks (`leakage_check.passed = true`):**
  - `track_overlap_train_test = 0`, `track_overlap_val_test = 0`
  - `exact_prompt_overlap_train_test = 0`, `exact_prompt_overlap_train_val = 0`
  - `near_dup_prompt_overlap_train_test = 0` (`MinHash Jaccard >= 0.85`; dropped `1,819` exact + `1,596` MinHash in train, `121 / 112` in val, `146 / 139` in test)
  - `held_out_kb_in_train_pool = 0` (scraped docs isolated via `HELD_OUT_TEST_DOC_ALIASES` & `HELD_OUT_VAL_DOC_ALIASES`)
- **Test Split Coverage (`425` samples):** `tool_calling=115`, `progress_mastery=64`, `roadmap_blueprint=60`, `topic_workspace=60`, `english_conversation=45`, `general_mentor_coding=40`, `rag_qa=30`, `rag_abstention=11`.
- **Eval Harness (`hunar_lm/eval/eval_hunar_qwen.py`):** Evaluates `tool_call_accuracy`, `json_schema_validity`, `zero_hallucinated_url_rate`, `profile_personalization_rate`, `mastery_adaptation_rate` (plus schema/placeholder/abstain metrics in upcoming gates). `LANG_ROMAN_URDU` defaults to `false`, omitting `roman_urdu_match_rate` from default reports.

### Pending Measurements (Must Not Be Claimed Until Run)
- **Qwen3-1.7B Base vs. Fine-Tuned Held-Out Test Eval:** **Pending** Gate 5 dataset upgrade and Gate 6 Kaggle QLoRA training.
- **ThinkPad T450 Offline CPU Benchmark (`Q4_K_M`, `Q5`, `Q3`):** Target thresholds (first token `< 1.5s` on 300-token prompt, `>= 20 tok/s`, outline `< 60s` model time, `< 600 MB` model RAM, `< 7 GB` total system RAM) are **Pending** Gate 1 laptop measurement.

---

## 9. Non-Functional Requirements (NFRs)

- **Offline Operability (Viva Requirement):** Full login, chat, roadmap outline, cached/local topic resources, task tracking, quiz grading, and reports must operate cleanly with **Wi-Fi OFF** using local `llama-server` / Ollama or `SmartLocal` fallback.
- **Hardware & Memory Budget:** Target demo laptop is ThinkPad T450 (`i5-5300U`, 2 cores, AVX2, `8 GB` RAM, no GPU). Combined RAM for Django + frontend + local GGUF server + scraper processes must stay `< 7 GB`.
- **Security & Privacy:** Server-side `user_id` binding on all tools; strict JWT + `IsUnlocked` checks; zero tokens/passwords in source files, notebooks, or git history (HF credentials read strictly from Kaggle Secrets / environment variables); `AgentLog` records event types/agents/errors only and never raw user prompts, passwords, or PINs.
- **Reliability & Latency:** Every external network call (scraper, remote inference, HF API) enforces an explicit timeout. `RoadmapsConfig.ready()` runs crash recovery (`recover_stuck_generations`) on startup so interrupted roadmap builds do not hang indefinitely.

---

## 10. Gated Delivery Roadmap & Current Status

| Gate | Scope | Status | Verification Evidence |
| :--- | :--- | :--- | :--- |
| **Gate 2** | F1 by-roadmap split + MinHash dedup + leakage gate, F3 English-only eval default, F6 legacy archive cleanup | **Done** | `build_qwen_dataset` (`4,477` samples, `0` leaks, `0` errors); `manage.py check` (`0` issues); **54/54 pytest tests passing** (`100.37s`) |
| **Gate 5** | Upgrade `build_qwen_dataset.py` for `Qwen3-1.7B`: `outline_brief`, `module_overview`, `module_topics`, `topic_teach`, `topic_mcq` (3 MCQs), `[[video:<id>]]` / `[[doc:<id>]]`, abstain, tool calling, `<think>` stripping | **Next** | Pending implementation & leakage/schema suite |
| **Gate 6** | Kaggle QLoRA notebook (`model.ipynb`) for `unsloth/Qwen3-1.7B`, resumable HF checkpoints, `Q4_K_M` GGUF export, standalone HF last-cell demo | **Planned** | Pending Kaggle T4 run & held-out `test` eval |
| **Gate 3** | Deep research & multi-source curriculum upgrade (10-roadmap pilot first before scaling) | **Planned** | Pending Gate 6 completion |
| **Gate 1 & Gates 7-D** | ThinkPad T450 CPU GGUF benchmark + Django/React integration for staged outline-first & sidebar video workspace | **Deferred** | To be executed after Gate 3 pilot |

---

## 11. Risks, Assumptions & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **1.7B Model Instruction Drift or `<think>` Leakage** | Broken JSON/placeholders or verbose reasoning leakage | Train with `enable_thinking=False`, mask non-assistant tokens, strip `<think>` blocks, and enforce deterministic schema validation + `SmartLocal` fallback. |
| **8 GB T450 RAM Exhaustion Under Load** | OS swap thrashing during live demo | Use `Qwen3-1.7B` `Q4_K_M` GGUF (`< 600 MB`-class footprint vs 4B/7B models), outline-first small prompts, and test `Q3`/`Q5` variants in Gate 1. |
| **Kaggle Session Timeout / Lost Weights** | Interrupted QLoRA training loses progress | Save resumable checkpoints (`save_steps`) and push LoRA + GGUF via `/tmp` staging to Hugging Face using Kaggle Secrets. |
| **Live Web Scraper Blocked or Offline During Viva** | Missing topic docs/videos | Prioritize local SQLite-cached & `verified_kb_v3.json` results first; fall back cleanly to offline KB + abstention without crashing. |
| **Template Memorization / Evaluation Inflation** | Overstated metrics that fail on unseen user goals | Enforce `assert_no_leakage` hard build gate with `12` held-out test tracks, retrieval isolation, and MinHash prompt deduplication. |
