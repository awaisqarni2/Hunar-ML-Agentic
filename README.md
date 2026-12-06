# Hunar — Bilingual Multi-Agent AI Career Coach (`Hunar-ML-Agentic`)

**BSIT Final Year Project (FYP) — Self-Hosted QLoRA Model, Hybrid RAG & Diagnostic Mastery Engine**

![Python](https://img.shields.io/badge/Python-3.14-blue)
![Django](https://img.shields.io/badge/Django-5.2%20%2B%20DRF-092E20)
![React](https://img.shields.io/badge/React-19%20%2B%20Vite-61DAFB)
![Model](https://img.shields.io/badge/Model-Qwen2.5--3B%20QLoRA-8A2BE2)
![Dataset](https://img.shields.io/badge/Dataset-8%2C380%20Bilingual%20Samples-10B981)
![Benchmark](https://img.shields.io/badge/Eval-1.000%20Across%207%20Metrics-success)

**Hunar** is a full-stack, self-hosted **Multi-Agent Career Coach & Personalized Learning Platform** built with **Django 5**, **React 19**, **LangGraph**, **Hybrid RAG**, and our own fine-tuned **`Hunar-Qwen2.5-3B`** model. It coaches learners in both **English and Roman Urdu**, personalizes 4-phase career roadmaps by skipping already-known skills, cites only verified scraped URLs, executes backend tools via native `<tool_call>` JSON, and measures true **Skill Mastery (≥70% quiz gate)** separately from simple checklist completion.

---

## 1. What Problem Does Hunar Solve?

Generic AI chatbots (and basic LMS checklists) fail technical learners—especially in Pakistan—in four concrete ways:

| Common Problem | How Hunar Solves It |
| :--- | :--- |
| **1. Hallucinated URLs & Paid API Dependency** | Hunar scrapes official documentation respectfully (`robots.txt`) and uses **Hybrid RAG** (`BM25 + TF-IDF + RRF`) plus a deterministic Python URL guard ([backend/tools/postprocess.py](backend/tools/postprocess.py)). Every suggested link comes from verified sources—never invented—and runs on our own fine-tuned **Qwen2.5-3B** model instead of paid external LLM APIs. |
| **2. One-Size-Fits-All Roadmaps** | Beginners and intermediates waste weeks repeating basics they already know. Hunar reads the learner's profile (`skills`, `level`, `daily_minutes`, `identified_weaknesses`) and builds a **2-Stage Personalized Roadmap** (`Goal → Phases → Modules → Topics → 4 Activities`) that explicitly records `skipped_skills` with reasons. |
| **3. Language Barrier (English-Only Tools)** | Millions of students think and ask questions in **Roman Urdu** (*"Mujhe ML Engineer banna hai, meri Python strong hai lekin Probability mein 54% aaye hain"*). Hunar was fine-tuned on **900 authentic Roman Urdu** + **4,500 English** multi-task coaching examples. |
| **4. "Fake Progress" Checkboxes** | Clicking "Done" on a checklist doesn't mean you learned the skill. Hunar separates **Effort Completion %** from **Verified Skill Mastery %**: every topic opens a **4-Activity Workspace** (`Read`, `Practice`, `3-MCQ Quiz`, `Mini-Project`). Scoring **below 70%** marks the skill **`Needs Review`** and updates `Profile.identified_weaknesses`. |

---

## 2. Core Engineering Principle & Key Capabilities

> **Core Architecture Rule:** *The fine-tuned model owns coaching, tool selection, and structured curriculum design; deterministic Python owns URL verification, quiz grading, weighted mastery math, scheduling, and database truth.*

- **Self-Hosted Fine-Tuned `Hunar-Qwen2.5-3B`:** Trained with Unsloth 4-bit QLoRA + `train_on_responses_only` + NEFTune (`alpha=5`) on Kaggle Tesla T4 GPU. Deployed via free **Cloudflare Quick Tunnel** (`model.ipynb` Cell 11), **Offline `Q4_K_M` GGUF / Ollama** on CPU, or automatic local `hunar-ml-v1` fallback.
- **Native `<tool_call>` Agent Runtime:** Multi-turn tool calling (`update_user_profile`, `search_verified_docs`, `build_custom_roadmap`, `open_topic_workspace`, `submit_quiz_grade`, `get_mastery_report`, `update_task_status`, `replan_schedule`, `get_today_plan`).
- **Polite Web Scraper + Hybrid RAG:** Scrapes **114** official docs & Wikipedia pages (`hunar_lm/scraper/web_scraper.py`) alongside **100** cleaned career tracks (`verified_kb_v3.json`) with SQLite caching and live web research hooks.
- **Interactive 4-Activity Workspace & Mastery UI:** Right-side Topic Drawer (`TopicExplainDrawer.jsx`) integrates YouTube walkthroughs, syntax-highlighted code boxes, verified docs, activity completion buttons, and live graded 3-MCQ quizzes synced to `DashboardView.jsx` and `RoadmapView.jsx`.
- **Live AI Engine Status Indicator:** Backend endpoint `GET /api/v1/system/model-status/` + Dashboard badge shows whether **Kaggle GPU**, **Offline Ollama**, or **Local HunarML + Hybrid RAG** is currently serving requests.

---

## 3. System Architecture

```mermaid
flowchart TB
    UI["React 19 + Vite UI (frontend/)<br/>ChatView · RoadmapView · DashboardView · TopicExplainDrawer"] -->|"REST JSON + JWT + PIN Lock"| API["Django 5.2 + DRF API (backend/)"]
    API -->|"Agentic Orchestration"| ORCH["LangGraph + Qwen Agent Runtime (backend/agents/)"]

    subgraph MODEL["Self-Hosted AI Model (Zero Commercial APIs Required)"]
        QWEN["Fine-Tuned Hunar-Qwen2.5-3B<br/>1) Kaggle T4 GPU + Cloudflare Tunnel (HUNAR_QWEN_BASE_URL)<br/>2) Offline Q4_K_M GGUF / Ollama (http://localhost:11434)<br/>3) Automatic local hunar-ml-v1 fallback"]
    end

    subgraph RAG["Local Hybrid RAG (backend/hunar_ml/rag.py)"]
        KB["114 Verified Scraped Docs + 100 KB Roadmaps + Live Scraper"]
        RET["BM25 + Char/Word TF-IDF + Reciprocal Rank Fusion (RRF)"]
        KB --> RET
    end

    subgraph TOOLS["Deterministic Python Engines & Storage"]
        T1["Tool Registry & Validator (backend/tools/tool_registry.py)"]
        T2["URL Verification & Guard (backend/tools/postprocess.py)"]
        T3["Mastery & Quiz Engine (backend/roadmaps/mastery.py)"]
        DB[("SQLite (default) or PostgreSQL")]
    end

    ORCH <-->|"ChatML + <tool_call>"| QWEN
    ORCH <-->|"Verified Context & URLs"| RET
    ORCH <--> TOOLS
    TOOLS <--> DB
```

---

## 4. Dataset, Training & Verified Kaggle Benchmark Results

### Bilingual Multi-Task Dataset (`hunar_lm/data/dataset_stats.json`)
- **Total Validated Samples:** `8,380` (`7,124` train / `628` validation / `628` held-out test — **0 schema/URL errors**)
- **Languages:** `6,148` English + `2,232` Roman Urdu across `105` career & technical tracks
- **Task Distribution:**
  - `tool_calling`: `1,600` | `roman_urdu_coaching`: `1,580` | `roadmap_blueprint`: `1,400`
  - `bilingual_conversation`: `900` | `general_mentor_coding`: `800` | `topic_workspace`: `750`
  - `progress_mastery`: `600` | `rag_qa`: `562` | `rag_abstention`: `188`

### Tesla T4 QLoRA Training & Benchmark (`model_kaggle_output.ipynb`)
- **Hardware & Cost:** Kaggle Free Tier Tesla T4 (`15.64 GB` VRAM, `$0` API cost)
- **Training Run:** `287` steps (`1` epoch, effective batch size `16`), **48m 38s** total
  - Training Loss: `0.017658` (step 100) → `0.006823` (step 200) → **`0.006182`** (step 287)
  - Validation Loss: `0.027171` (step 100) → `0.017783` (step 200) → **`0.016545`** (step 287)
- **Model Artifacts:** Private Hugging Face Hub repository (`awais22/hunar-qwen2.5-3b-career-coach`) containing LoRA adapter, `Qwen2.5-3B-Instruct.Q4_K_M.gguf`, and Ollama `Modelfile`.

| Benchmark Metric (56 Stratified Test Samples) | Base `Qwen2.5-3B` (Zero-Shot) | `Hunar-Qwen2.5-3B` (Fine-Tuned) | Improvement |
| :--- | :---: | :---: | :---: |
| `tool_call_accuracy` | 0.000 | **1.000** | **+1.000** |
| `json_schema_validity` | 0.000 | **1.000** | **+1.000** |
| `zero_hallucinated_url_rate` | 0.821 | **1.000** | **+0.179** |
| `profile_personalization_rate` | 0.000 | **1.000** | **+1.000** |
| `roadmap_completeness_rate` | 0.000 | **1.000** | **+1.000** |
| `mastery_adaptation_rate` | 1.000 | **1.000** | `+0.000` |
| `roman_urdu_match_rate` | 0.000 | **1.000** | **+1.000** |

---

## 5. How to Run the Project (Step-by-Step)

### Prerequisites
- Python **3.12+** (workspace uses `backend\.venv` Python 3.14 managed via `uv`)
- Node.js **18+** & npm (on Windows PowerShell, use `npm.cmd` if `.ps1` script execution is restricted)
- *(Optional)* Kaggle account for Cell 11 GPU inference, or Ollama for offline CPU inference

### Step 1 — Configure Backend Environment
```powershell
Copy-Item backend\.env.example backend\.env -Force
```
Edit `backend/.env` if connecting to Kaggle GPU or local Ollama (Django loads `backend/.env` automatically at startup):
```env
HUNAR_QWEN_BASE_URL=https://your-tunnel-url.trycloudflare.com
HUNAR_QWEN_MODEL=hunar-qwen-3b
HUNAR_QWEN_TIMEOUT=60
```
*(Leave `HUNAR_QWEN_BASE_URL=` blank to run 100% locally using the built-in `HunarML + Hybrid RAG` fallback.)*

### Step 2 — Run Django Migrations, Demo Seed & Backend Server
```powershell
Set-Location backend
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

### Step 3 — Run React Frontend (New Terminal)
```powershell
Set-Location frontend
npm.cmd install
npm.cmd run dev
```
Open **`http://localhost:5173`** and sign in with demo account **`ayesha` / `demo1234`** (PIN **`123456`**) or admin **`admin` / `admin123`** (PIN **`123456`**).

### Step 4 — Viva Day 2-Minute GPU Startup (No Retraining Needed!)
1. Open [model.ipynb](model.ipynb) on Kaggle (`GPU T4 x2`, `Internet: ON`), set your HF token in **Cell 11** (`hf_token`), and **run ONLY Cell 11**.
2. Copy the printed `HUNAR_QWEN_BASE_URL=https://....trycloudflare.com` into `backend/.env` and restart Django (`runserver`).
3. Confirm the green **Hunar-Qwen2.5-3B (Kaggle GPU)** badge appears on the Hunar Dashboard!

### Step 5 — Offline Backup (If Internet Drops During Viva)
```powershell
ollama create hunar-qwen -f path\to\Modelfile
ollama serve
```
Set `HUNAR_QWEN_BASE_URL=http://localhost:11434` in `backend/.env`.

### Step 6 — Verify Tests & Production Build
```powershell
# Backend automated verification
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/test_premium_hunar_system.py tests/test_qwen_pipeline.py tests/test_hunar_ml.py -v

# Frontend production bundle check
Set-Location ..\frontend
npm.cmd run build
```

---

## 6. Documentation & Beginner Learning Map (Start Here for Viva Prep!)

If you or a teammate are new to parts of this codebase, read the docs in this order:

| Document | Who It Is For & What You Will Learn |
| :--- | :--- |
| **[docs/VIVA_AND_BEGINNER_GUIDE.md](docs/VIVA_AND_BEGINNER_GUIDE.md)** | **START HERE (Beginners & FYP Viva Prep):** Zero-jargon folder map, 3 visual end-to-end request flows, plain-English AI/ML glossary (QLoRA, RRF, `<tool_call>`, GGUF), **Top 15 Viva Questions & Answers**, and a 5-minute live demo script. |
| **[hunar_codebase_guide.md](hunar_codebase_guide.md)** | **Vertical-Slice Code Walkthrough:** Step-by-step guide showing how `React → Django URLs → Views → Agents → Models` fit together without feeling overwhelmed. |
| **[docs/QWEN_TRAINING_AND_DEPLOYMENT.md](docs/QWEN_TRAINING_AND_DEPLOYMENT.md)** | **ML & Kaggle Guide:** How the 5,400-sample dataset is built, how Cells 1–10 train & upload to HF, and how Cell 11 / ThinkPad GGUF run inference. |
| **[docs/RUN_AND_TEST.md](docs/RUN_AND_TEST.md)** | **Developer Cheat Sheet:** Environment variables, demo accounts, `manage.py` helper commands, and `pytest` commands. |
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** & **[docs/FILE_MAP.md](docs/FILE_MAP.md)** | **System Design Reference:** Module boundaries, LangGraph orchestration, two-tier caching, and per-file index. |
| **[docs/SCRAPER.md](docs/SCRAPER.md)** & **[docs/EVALUATION.md](docs/EVALUATION.md)** | **RAG & Eval Specs:** How polite web scraping cleans noise and how the 7 evaluation metrics grade Base vs. Fine-Tuned models. |
