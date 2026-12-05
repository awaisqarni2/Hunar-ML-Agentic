# Hunar — Multi-Agent Career Coach (`Hunar-ML-Agentic`)

**BSIT 7th Semester Final Year Project**

Hunar is an AI-powered **Multi-Agent Career Coach** that understands a learner's profile (current skills, experience level, daily study time, and target role), grounds answers in verified technical documentation using **Hybrid RAG**, calls Hunar backend tools natively (`<tool_call>`), generates personalized learning roadmaps that skip already-known skills, and tracks progress with a clear separation between **Completion %** and **Skill Mastery**.

---

## 1. What We Are Building (and Why We Moved Beyond External APIs)

Earlier prototypes of Hunar relied on external LLM/search APIs (Gemini, Groq, Tavily). For our Final Year Project evaluation, our evaluator asked us to **build, fine-tune, evaluate, and self-host our own model** rather than calling commercial APIs.

Instead of wrapping an external API, **Hunar-ML-Agentic** combines:
1. **Our Own Fine-Tuned Open-Source Model (`Hunar-Qwen2.5`)**: Fine-tuned via 4-bit QLoRA (Unsloth) on Kaggle Free Tier (`GPU T4 x2`) across 5,050 bilingual (**English + Roman Urdu**) agentic examples.
2. **Local Hybrid RAG Intelligence**: Combines BM25 + Word/Char 3-gram TF-IDF Cosine + Reciprocal Rank Fusion (RRF) over **114 freshly scraped, verified web documents** and **100 cleaned career roadmaps**.
3. **Deterministic Python Tools & Progress Engine**: The LLM handles coaching, tool selection, and structured planning; Python owns URL verification, progress math, mastery thresholds, scheduling, and database truth.

> **Core Engineering Principle:** *The model owns intelligence and coaching; Python owns URL verification, math, scheduling, and database truth.*

---

## 2. System Architecture

```mermaid
flowchart TB
    UI["React + Vite UI (frontend/)"] -->|"REST JSON + JWT"| API["Django + DRF Backend (backend/)"]
    API --> ORCH["LangGraph Multi-Agent Orchestrator (backend/agents/)"]

    subgraph MODEL["Self-Hosted AI Model (Zero External Paid APIs)"]
        QWEN["Fine-Tuned Hunar-Qwen2.5-3B<br/>1) Free Kaggle T4 + Cloudflare Tunnel (HUNAR_QWEN_BASE_URL)<br/>2) Offline ThinkPad T450 GGUF Q4_K_M / Ollama<br/>3) Automatic local hunar-ml-v1 fallback"]
    end

    subgraph RAG["Local Hybrid RAG (backend/hunar_ml/rag.py)"]
        KB["114 Verified Scraped Web Docs<br/>+ 100 Cleaned KB Roadmaps"]
        RET["BM25 + Char/Word TF-IDF + RRF"]
        KB --> RET
    end

    subgraph TOOLS["Deterministic Python Tools & State"]
        T1["9 Hunar-Qwen Tools + Legacy Tools (tool_registry.py)"]
        T2["URL Grounding & Placeholder Cleanup (postprocess.py)"]
        DB[("SQLite / Postgres Database")]
    end

    ORCH <-->|"ChatML + <tool_call>"| QWEN
    ORCH <-->|"Verified Snippets & URLs"| RET
    ORCH <--> TOOLS
    TOOLS <--> DB
```

---

## 3. Learning Hierarchy & Completion vs. Skill Mastery

To avoid generating vague topic lists that cannot prove real learning, Hunar structures learning into **5 levels** and generates content in **2 stages** so small self-hosted models (1.5B–7B) stay fast and 100% schema-valid:

```text
Career Goal (e.g., Machine Learning Engineer)
 └─ Roadmap (Stage 1 Blueprint — skips skills the user already knows)
     └─ Phases (Major milestones)
         └─ Modules (Competency areas)
             └─ Topics / Lessons (Stage 2 Just-in-Time Workspace)
                 └─ Learning Activities: Read · Practice · Quiz · Mini-Project
```

### Why Completion % ≠ Skill Mastery
- **Completion %** measures effort across required activities completed.
- **Skill Mastery** comes from diagnostic **quizzes, practice drills, and mini-projects**.
- If a learner scores **below 70%** on a topic quiz, Hunar marks the topic **`Needs Review`**, blocks advancing blindly, and recommends targeted revision + practice first.

---

## 4. How We Are Building the AI Model (5-Step ML Pipeline)

| Step | Module | What It Does |
| :--- | :--- | :--- |
| **1. Verified Web Scraper & KB Cleaner** | [hunar_lm/scraper/web_scraper.py](hunar_lm/scraper/web_scraper.py)<br>[hunar_lm/scraper/cleaner.py](hunar_lm/scraper/cleaner.py) | Respects `robots.txt` with SQLite caching (`scrape_cache.sqlite3`), scrapes **114 / 114** verified Wikipedia & official documentation pages (`Python`, `MDN`, `Django`, `FastAPI`, `React`, `PostgreSQL`, `Docker`, `Kubernetes`, `PyTorch`, `scikit-learn`, `OWASP`, etc.), cleans HTML/ARIA noise and `@currentYear@` template leaks, and builds [verified_kb_v3.json](hunar_lm/data/verified_kb_v3.json) (**100 roadmaps**) + [sources_manifest.json](hunar_lm/data/sources_manifest.json). |
| **2. Hybrid RAG Intelligence** | [backend/hunar_ml/rag.py](backend/hunar_ml/rag.py)<br>[backend/hunar_ml/corpus.py](backend/hunar_ml/corpus.py) | Runs pure-Python `BM25Index` + word/char-3gram TF-IDF cosine similarity fused via Reciprocal Rank Fusion (`RRF`), with query expansion for tech abbreviations (`ml`, `k8s`, `oop`, `dsa`) and Roman Urdu terms (`banna`, `seekhna`, `samjhao`). |
| **3. Multi-Task Bilingual Dataset** | [hunar_lm/data/build_qwen_dataset.py](hunar_lm/data/build_qwen_dataset.py) | Generates **5,050** validated ChatML + Hermes `<tool_call>` examples across **100 tracks** (**4,294 train / 378 val / 378 test**; **4,500 English + 550 Roman Urdu**). Enforces **0 hallucinated URLs**, **100% valid JSON/tool calls**, and **0 dirty text markers**. |
| **4. Kaggle QLoRA Training & Benchmark** | [model.ipynb](model.ipynb)<br>[hunar_lm/eval/eval_hunar_qwen.py](hunar_lm/eval/eval_hunar_qwen.py) | Trains `Qwen2.5-3B-Instruct` (with a 1-line `MODEL_SIZE` toggle for `1.5b` / `3b` / `7b`) on Kaggle Free `GPU T4 x2` using Unsloth 4-bit QLoRA + `train_on_responses_only`. Benchmarks **Base vs. Fine-Tuned** on 6 viva metrics, exports `Q4_K_M` GGUF + Ollama `Modelfile`, and includes **Cell 9** to host a free `trycloudflare.com` API tunnel during our viva. |
| **5. Backend Qwen Runtime & Fallback** | [hunar_lm/serve/qwen_client.py](hunar_lm/serve/qwen_client.py)<br>[backend/agents/qwen_agent_runtime.py](backend/agents/qwen_agent_runtime.py)<br>[backend/hunar_ml/generator.py](backend/hunar_ml/generator.py) | Connects Django to `HUNAR_QWEN_BASE_URL` (supporting OpenAI `/v1/chat/completions`, `llama-server` `/completion`, and `<tool_call>` loops) with strict URL post-processing. When `HUNAR_QWEN_BASE_URL` is unset or unreachable, it falls back seamlessly to local `hunar-ml-v1`. |

### Dataset Breakdown (`hunar_lm/data/dataset_stats.json`)
- **Total Samples:** `5,050` (`0` validation errors)
- `tool_calling`: `1,400` (single-turn & multi-turn tool execution across 9 Hunar tools)
- `roadmap_blueprint`: `1,000` (profile-aware JSON blueprints skipping known skills)
- `topic_workspace`: `750` (explanation, objectives, read/practice/3-MCQ quiz/project)
- `rag_qa`: `562` & `rag_abstention`: `188` (grounded citations + honest refusal when data isn't in context)
- `progress_mastery`: `600` (completion vs. `<70%` mastery adaptation + overdue recovery)
- `roman_urdu_coaching`: `550` (authentic Roman Urdu & code-mixed coaching)

---

## 5. Repository Map (For Teammates)

| Path | What Lives Here |
| :--- | :--- |
| [model.ipynb](model.ipynb) | Main Kaggle training, Base-vs-FT evaluation, GGUF export, and Viva Cloudflare Tunnel notebook (synced with [hunar_lm/kaggle/hunar_qwen_qlora.ipynb](hunar_lm/kaggle/hunar_qwen_qlora.ipynb)) |
| [hunar_lm/scraper/](hunar_lm/scraper/) | Live `robots.txt`-respecting web scraper and KB v3 cleaner |
| [hunar_lm/data/](hunar_lm/data/) | Scraped web knowledge, `verified_kb_v3.json`, dataset builder, and `qwen_sft_{train,val,test}.jsonl` |
| [hunar_lm/eval/](hunar_lm/eval/) | Objective 6-metric Base vs. Fine-Tuned evaluation CLI (`eval_hunar_qwen.py`) |
| [hunar_lm/serve/](hunar_lm/serve/) | `HunarQwenClient` (`qwen_client.py`) and legacy `LlamaServerClient` (`client.py`) |
| [backend/hunar_ml/](backend/hunar_ml/) | Hybrid RAG (`rag.py`), corpus (`corpus.py`), Qwen client hook (`llama_client.py`), and generator (`generator.py`) |
| [backend/agents/](backend/agents/) | LangGraph multi-agent orchestration + `qwen_agent_runtime.py` tool loop |
| [backend/tools/](backend/tools/) | Tool schemas & validator (`tool_registry.py`) and URL grounding guard (`postprocess.py`) |
| [backend/tests/](backend/tests/) | Automated pytest suites (`test_qwen_pipeline.py`, `test_hunar_ml.py`, `test_rag_actions.py`, `test_three_agent_upgrade.py`, etc.) |
| [frontend/](frontend/) | React 19 + Vite workspace UI |
| [docs/QWEN_TRAINING_AND_DEPLOYMENT.md](docs/QWEN_TRAINING_AND_DEPLOYMENT.md) | Step-by-step Kaggle training, Viva Tunnel, and ThinkPad T450 offline setup guide |
| [hunar_codebase_guide.md](hunar_codebase_guide.md) | Beginner-to-pro walkthrough of the Django + React codebase |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Core Django/LangGraph architecture & engineering decisions |

---

## 6. Quick Start Commands (Windows PowerShell)

> Note: The backend Python 3.14 environment is managed under `backend\.venv`.

### A. Refresh Verified Web Knowledge & Rebuild Dataset
```powershell
.\backend\.venv\Scripts\python.exe -m hunar_lm.scraper.web_scraper
.\backend\.venv\Scripts\python.exe -m hunar_lm.data.build_qwen_dataset
```

### B. Run Automated Verification Tests
```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/test_qwen_pipeline.py tests/test_hunar_ml.py tests/test_gemma_dataset.py tests/test_rag_actions.py tests/test_three_agent_upgrade.py -v
```

### C. Run Backend & Frontend Locally
```powershell
# Terminal 1 — Django Backend (set HUNAR_QWEN_BASE_URL in backend/.env when using Kaggle Tunnel or local Ollama/llama-server)
Set-Location backend
.\.venv\Scripts\python.exe manage.py runserver

# Terminal 2 — React + Vite Frontend
Set-Location frontend
npm install
npm run dev
```

### D. Train & Serve Model on Kaggle Free Tier (`GPU T4 x2`)
1. Upload `hunar_lm/data/qwen_sft_train.jsonl`, `qwen_sft_val.jsonl`, and `qwen_sft_test.jsonl` as a Kaggle Dataset.
2. Open [model.ipynb](model.ipynb) on Kaggle, attach the dataset, enable **Accelerator: `GPU T4 x2`** and **Internet: `ON`**, and run Cells 1–8 (~30–45 min).
3. On Viva Day, run **Cell 9** to start the live API and copy the printed `HUNAR_QWEN_BASE_URL=https://....trycloudflare.com` into `backend/.env`.
4. **Offline Backup (ThinkPad T450):** Download `unsloth.Q4_K_M.gguf` + `Modelfile` from Kaggle Cell 8 and serve locally via Ollama or `llama-server` (see [docs/QWEN_TRAINING_AND_DEPLOYMENT.md](docs/QWEN_TRAINING_AND_DEPLOYMENT.md)).

---

## 7. Project Progress Status

- [x] **Phase 1 — Model, Data & Runtime Pipeline (Complete):** Verified web scraper (114 docs), cleaned 5-level KB v3 (100 roadmaps), Hybrid RAG, 5,050-sample bilingual agentic dataset, turnkey Kaggle `model.ipynb`, Base-vs-FT evaluation harness, backend Qwen tool-calling runtime, and 49 passing tests.
- [ ] **Phase 2 — Normalized Mastery DB & UI/UX Upgrade (Up Next):** Normalized Django models (`Phase`, `Module`, `Topic`, `Activity`, `UserActivityProgress`, `AssessmentAttempt`, `SkillMastery`), 2-stage roadmap generation persistence, and upgraded Dashboard (*Next Recommended Activity* hero CTA), Roadmap Explorer, and focused Learning Workspace screens.
