# Hunar V2 — Master Execution Plan

Status: Active execution plan (Gates **G0** through **G8**).  
Base Model: `unsloth/Qwen3-1.7B` (`unsloth/Qwen3-1.7B-unsloth-bnb-4bit`, `MODEL_LABEL = "1.7b"`, `enable_thinking=False`, `<think>` stripped, English-only `LANG_ROMAN_URDU = false`).  
Training Platform: Kaggle GPU (`T4` / `P100`) only via [model.ipynb](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/model.ipynb) synced with [hunar_qwen_qlora.ipynb](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/hunar_lm/kaggle/hunar_qwen_qlora.ipynb).  
Edge Target: `Q4_K_M` GGUF running offline on ThinkPad T450 (2 cores, 8 GB RAM, no GPU; `< 600 MB` RAM budget for RAG index + optional tiny embedder).

---

## 1. What Exists Today (Verified Baseline Inventory)

- **Knowledge Base & Datasets (`hunar_lm/data/`):**
  - `verified_kb_v3.json`: 100 structured roadmaps across 10 domains (kept read-only as ground truth).
  - `qwen_sft_train.jsonl` / `qwen_sft_val.jsonl` / `qwen_sft_test.jsonl` & `dataset_stats.json`: 13,868 English samples (11,589 train / 1,059 val / 1,220 test) built by `gate5_builders.py` + `gate5_validators.py` + `split_guard.py`.
  - Uncommitted Gate 3 media layer work: `hunar_lm/scraper/{cache.py, tools.py, link_verifier.py, video_ranker.py, enrich_kb_media.py}`, `verified_kb_v4_media.json`, `gate3_media_coverage_report.json`, and `backend/tests/test_gate3_media_pipeline.py`.
- **Training & Evaluation (`hunar_lm/model/`, `hunar_lm/eval/`, notebooks):**
  - `qlora_config.py`, `train_qlora.py`, `eval_hunar_qwen.py`, `unseen_goals.json` (36 unseen goals), `model.ipynb`, and `hunar_lm/kaggle/hunar_qwen_qlora.ipynb` (11 code cells).
  - **Last Kaggle run findings to fix (`L1`–`L8`):** 2 epochs (`1,450` steps, `178 min`) overfit templated data (train loss `~0.01`, val loss `~0.29–0.34`, best near step `600`, rising afterward); held-out test evaluated only 64 samples; only `1/36` (`2.8%`) unseen-goal outlines passed schema validation; `export_q4_km_gguf_via_tmp` missed Unsloth's `/tmp/*_gguf/` sibling folder and returned `smoke_ok=True` on an empty `gguf_file`; LoRA upload waited behind GGUF export.
- **Serving & Scrapers (`hunar_lm/serve/`, `hunar_lm/scraper/`):**
  - `hunar_lm/serve/qwen_client.py` (`HunarQwenClient`, `parse_qwen_tool_calls`) and `backend/hunar_ml/llama_client.py`.
  - `web_scraper.py`, `cleaner.py`, plus the new media modules (`cache.py`, `tools.py`, `link_verifier.py`, `video_ranker.py`, `enrich_kb_media.py`).
- **Backend Agents & Knowledge (`backend/agents/`, `backend/knowledge/`, `backend/roadmaps/`, `backend/tasks/`):**
  - Agents: `graph.py`, `supervisor.py` (contains `SUPERVISOR_PROMPT` with stale rules such as Gemini/Groq/Roman Urdu), `roadmap.py`, `roadmap_engine.py`, `roadmap_schema.py`, `deep_roadmap_pipeline.py`, `scheduler.py`, `tracker.py` (contains `TRACKER_PROMPT` + exact thresholds), `tools.py`.
  - Agent prompt docs: `backend/agents/prompts/{supervisor.md, roadmap.md, tracker.md}` are stale and out of sync with live inline strings.
  - Knowledge: `backend/knowledge/tavily.py` currently stubs search/extract to `hunar_ml.research` local evidence without real Tavily API support, credit budgeting, or write-through RAG indexing.
  - Roadmaps & Tasks: `backend/roadmaps/{views.py, urls.py, worker.py, models.py}` and `backend/tasks/{forecast.py, services.py, views.py}` already implement JWT + `IsUnlocked`, user scoping, `RoadmapGeneration`, and working-day forecast helpers.
- **Frontend (`frontend/src/pages/`):**
  - `ChatView.jsx`, `RoadmapView.jsx`, `TodayView.jsx`, `TopicPanel.jsx`, `DashboardView.jsx`, `SettingsView.jsx`.

---

## 2. What Changes in Hunar V2

1. **Unified Execution Pipeline (`understand -> plan tools -> retrieve -> context pack -> model -> verify -> reply`):**
   - Python owns retrieval, ranking, schema/URL/chunk verification, deterministic day-splitting (`D1`, `D2` per module + global `day_index`, zero calendar dates), tracker dates, and forecasting math.
   - The `1.7B` model serves purely as the reasoning/writing voice grounded on `[ctx:<id>]` chunks and `[[video:<id>]]` / `[[doc:<id>]]` placeholders.
2. **Understand Step (`G4`):** Python typo fixer (domain glossary + fuzzy/alias matching), compact TF-IDF + Logistic Regression intent router (`< 5 MB`) across `{NEW_ROADMAP, TEACH_TOPIC, GENERAL_QUESTION, FIND_VIDEO, PROGRESS_TODAY, EDIT_ROADMAP, CHAT}` paired with model tool-call second-opinion disagreement handling, `kb_lookup(goal)`, and single-question clarification (`"I understand you want <...>. Is that right?"`) with 2–3 tappable choices.
3. **Single Prompt Registry (`G2`):** Audit all inline + `.md` prompts into `docs/PROMPT_AUDIT.md`; move canonical prompts (compact core `<= ~350` tokens + full reference) into `hunar_lm/prompts/`; synchronize `backend/agents/prompts/*.md` (`understand.md`, `supervisor.md`, `roadmap.md`, `teacher.md`, `general_qa.md`, `tracker.md`) and assert dataset/runtime prompt equality in tests.
4. **Approved Tavily Web Search + Multi-Layer SQLite Cache + Write-Through Offline RAG (`G3`):**
   - HOD-approved Tavily wrapper reading `TAVILY_API_KEY` from environment only; **never** uses Tavily's LLM `answer` field as training target or fact source; enforces daily/monthly credit budget, throttling, backoff, and strict timeouts; falls back cleanly to `ddgs` + `trafilatura` -> RAG/cache -> honest abstention.
   - 4 SQLite cache layers with volatility-based TTLs + hybrid BM25 (plus optional `< 150 MB` CPU embedder) offline RAG index (`< 600 MB` RAM total), `manage.py prewarm_offline`, and `manage.py viva_selftest`.
5. **Unstructured Tavily-Style Corpus & 20–35k V2 Training Dataset (`G5`–`G6`):**
   - Resumable, credit-budgeted corpus collector saving raw responses (`title`, `url`, `content`, `score`, `raw_content`, `fetched_at`) under `hunar_lm/data/tavily_corpus/*.jsonl` + `ddgs`/`trafilatura` fallback.
   - One shared Context-Pack Builder used identically by training, eval, and live serving (`<= ~1,500` context tokens, noisy chunk formatting `[c1]..[cN]`, max `4096` seq length).
   - Evidence-alignment filter (drop unsupported target items or rewrite as partial), noise augmentation, `~30%` unseen simulation, `>= 20%` abstention, offline tool errors, intra-train + cross-split MinHash dedup, whole-domain/roadmap holdouts.
6. **Two-Stage Roadmap, Verification Layer & Tracker UI (`G7`):**
   - Stage A fast outline brief -> Stage B per-module `Get details` + cancellable `Detail all` queue (1 at a time on T450, crash recovery, SSE + polling fallback) -> deterministic Python day-splitter (`Review` every ~6 learning days, phase `Checkpoint`, topic-joined day titles `D1, D2...`, partial re-pack of later modules).
   - Video selection updates `est_minutes = max(duration * 1.3, original)` and triggers scheduler re-pack.
   - React UI updates (outline cards, D1/D2 module details, clickable topic lesson + 3 videos + docs + 3 MCQs, Today page carry-over & forecast, online/offline badge, chat clarification chips).

---

## 3. Target File Inventory (Create vs Extend)

| Gate | Extend Existing Files | Create New Files |
| :--- | :--- | :--- |
| **G0** | `docs/DECISIONS.md` | `docs/PLAN_HUNAR_V2.md` |
| **G1** | `hunar_lm/model/qlora_config.py`, `hunar_lm/model/train_qlora.py`, `hunar_lm/eval/eval_hunar_qwen.py`, `hunar_lm/eval/unseen_goals.json`, `model.ipynb`, `hunar_lm/kaggle/hunar_qwen_qlora.ipynb`, `backend/tests/test_gate6_qlora_pipeline.py`, `backend/tests/test_qwen_pipeline.py` | `backend/tests/test_g1_training_and_eval.py` |
| **G2** | `backend/agents/{supervisor.py, roadmap.py, tracker.py, graph.py}`, `backend/agents/prompts/{supervisor.md, roadmap.md, tracker.md}` | `hunar_lm/prompts/__init__.py`, `hunar_lm/prompts/registry.py`, `hunar_lm/prompts/*.txt`, `backend/agents/prompts/{understand.md, teacher.md, general_qa.md}`, `docs/PROMPT_AUDIT.md`, `backend/tests/test_g2_prompts.py` |
| **G3** | `backend/knowledge/tavily.py`, `backend/knowledge/retrieve.py` | `hunar_lm/rag/{__init__.py, cache.py, index.py, freshness.py}`, `backend/tools/tavily_tool.py`, `backend/roadmaps/management/commands/{prewarm_offline.py, viva_selftest.py}`, `backend/tests/test_g3_tavily_rag_offline.py` |
| **G4** | `backend/agents/{supervisor.py, graph.py, tools.py}` | `hunar_lm/understand/{__init__.py, normalizer.py, router.py, kb_lookup.py, clarifier.py}`, `backend/tests/test_g4_understand.py` |
| **G5** | `hunar_lm/scraper/enrich_kb_media.py`, `docs/SCRAPER.md` | `hunar_lm/data/tavily_corpus/` collector + raw `.jsonl` + coverage report, `hunar_lm/rag/context_pack.py`, enriched 10-roadmap media KB + report, `backend/tests/test_g5_corpus_context.py` |
| **G6** | `hunar_lm/data/{gate5_builders.py, gate5_validators.py, build_qwen_dataset.py, dataset_stats.json}`, `docs/DATASET.md` | `hunar_lm/data/v2_builders.py`, `docs/KAGGLE_RUNBOOK.md`, `backend/tests/test_g6_v2_dataset.py` |
| **G7** | `backend/agents/{roadmap.py, roadmap_engine.py, roadmap_schema.py, scheduler.py, tracker.py, qwen_agent_runtime.py}`, `backend/roadmaps/{views.py, urls.py, worker.py, serializers.py}`, `backend/tasks/{views.py, forecast.py}`, `frontend/src/pages/{ChatView.jsx, RoadmapView.jsx, TodayView.jsx, TopicPanel.jsx}` | `backend/agents/verifier.py`, `backend/tests/test_g7_pipeline_api.py` |
| **G8** | `docs/{ARCHITECTURE.md, HUNAR_LM.md, DECISIONS.md, DATASET.md}` | `docs/EVALUATION_V2.md` (proven vs unproven report) |

---

## 4. Gates & Acceptance Criteria

- **G0 — Plan & Commit:** `docs/PLAN_HUNAR_V2.md` and Decision 15 in `docs/DECISIONS.md` committed cleanly; zero unrequested code edits.
- **G1 — Training Fixes (`L1`–`L8`), GGUF Bug Fix & Honest Eval Harness:**
  - `1` epoch default (`1–2` configurable), `eval_steps=save_steps=100`, `load_best_model_at_end=True` on `eval_loss` with early stopping (`patience=3`), `lr=1e-4`, `padding_free=False` option, `fail_on_seq_overflow=True`, `NEFTune OFF`.
  - GGUF export scans `/tmp` recursively (including `/tmp/*_gguf`), copies `*.Q4_K_M.gguf` to `/kaggle/working`, enforces `smoke_ok=False` when missing or `< 700 MB`, tested in unit tests.
  - Upload order pushes LoRA + tokenizer + reports to HF **before** GGUF export/upload; standalone final demo cell tests all 6 L5 scenarios (`clarify`, `outline_brief`, `module_topics`, `topic_teach_and_mcq`, `general_qa`, `abstain`) with `START_OPTIONAL_TUNNEL=False`.
  - `eval_hunar_qwen.py` supports stratified `>= 300`-sample test eval, `max_new_tokens=1500` for outlines, truncation detection, raw JSONL dump + top failure reasons, `unseen_goals.json` expanded to `>= 60` goals across all 4 categories, and `context_test_report.md` (12 goals x 3 context modes).
- **G2 — Prompt Audit & Single Registry:** `docs/PROMPT_AUDIT.md` completed; `hunar_lm/prompts/` created with compact (`<= ~350` tok) and full prompts; `agents/*.py`, builders, eval, notebook, and `.md` prompt files share one truth verified by equality tests.
- **G3 — Tavily, Fallback Chain, Multi-Layer Cache & Write-Through RAG:** Real Tavily wrapper (`TAVILY_API_KEY` env-only, never `answer`, credit counter, throttles, timeouts) + `ddgs` + RAG/cache fallback; 4 SQLite cache tables; write-through BM25 (+ optional `< 150 MB` embedder) index; freshness detector; `prewarm_offline` & network-blocked `viva_selftest` passing.
- **G4 — Understand Step & Tool Registry:** Typo fixer, `< 5 MB` TF-IDF + Logistic Regression router, `kb_lookup`, second-opinion disagreement rule, clarification replies, and unit tests passing.
- **G5 — Tavily Corpus Collector, Shared Context-Pack Builder & 10-Roadmap Media Layer:** Resumable corpus collected with coverage report; shared deterministic Context-Pack Builder; 10-roadmap media enrichment + coverage report (`verified_kb_v3.json` untouched).
- **G6 — V2 Dataset Builders (`20–35k` samples), Validators & Runbook:** All 9 task types built from unstructured chunks with evidence alignment, noise augmentation, `~30%` unseen simulation, `>= 20%` abstention, intra-train MinHash + cross-split leakage guard passing; pushed to `main` with commit hash + `docs/KAGGLE_RUNBOOK.md`.
- **G7 — V2 Roadmap Pipeline, Verifier, Tracker, API & Frontend:** Two-stage outline -> queued per-module details -> deterministic Python day-splitter (`D1`/`D2` + global `day_index`, zero calendar dates), verifier retries, Today/forecast endpoints, React views, and full Django/queue/API tests green.
- **G8 — Post-Kaggle Analysis & Final Docs:** Failure analysis on Kaggle outputs, tuning/retrain config if needed, updated architecture/dataset/model docs, and a strictly measured **"Proven vs Unproven"** report.

---

## 5. Risks & Mitigations

| Risk | Mitigation |
| :--- | :--- |
| **Overfitting & template memorization on 1.7B** | Default `1` epoch, `lr=1e-4`, `eval_steps=100` early stopping, `load_best_model_at_end`, unstructured Tavily-style chunks, paraphrases, and intra-train MinHash dedup. |
| **Tavily credit exhaustion or TOS/copyright violations** | Strict daily/monthly credit budget tracker stopping before limit, `ddgs` + `trafilatura` fallback, storing only short attributed excerpts (never whole copyrighted articles or Tavily LLM `answer`), and respecting `robots.txt`. |
| **ThinkPad T450 8 GB RAM / `< 600 MB` index ceiling** | Pure-Python/SQLite BM25 default, optional small CPU embedder (`< 150 MB`) gated and budget-checked, single-worker module queue (`max_workers=1`). |
| **Train / Eval / Runtime prompt & context mismatch** | Single prompt registry (`hunar_lm/prompts/`) + single shared Context-Pack Builder tested for exact equality across builders and live agents. |
| **GGUF export / upload failure losing hours of Kaggle work** | Immediate HF LoRA + tokenizer upload before GGUF conversion, recursive `/tmp` search covering `*_gguf`, and strict `>= 700 MB` check. |
| **Secret leakage** | All tokens/keys (`HF_FULL_ACCESS`, `TAVILY_API_KEY`) strictly read from environment/Kaggle Secrets; never committed, logged, or placed in frontend/datasets. |

---

## 6. What We Will NOT Do

- Never train models ourselves or fabricate training/benchmark numbers.
- Never use Qwen3-4B, Qwen2.5, or modify `mode-collab.ipynb` (Kaggle Qwen3-1.7B only).
- Never call OpenAI, Anthropic, Gemini, Groq, or use any LLM-generated text (including Tavily's `answer` field) as training targets.
- Never edit `hunar_lm/data/verified_kb_v3.json` in place.
- Never store or display calendar dates inside roadmaps (dates live exclusively on Tracker/Today).
- Never enable Roman Urdu in default V2 training/eval (`LANG_ROMAN_URDU = false`).
- Never introduce Redis/Celery or break Django JWT/`IsUnlocked`/user-scoped 404 invariants or `SmartLocal` fallback.
