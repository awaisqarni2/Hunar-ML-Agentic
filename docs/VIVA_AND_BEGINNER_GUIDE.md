# Hunar — Beginner Code Walkthrough & FYP Viva Defense Guide

Welcome! If you want to understand **every piece of how Hunar works**—even if you did not write every single file by hand—and defend it confidently in front of your Final Year Project (FYP) examiners, read this guide from top to bottom.

---

## Part 1: Zero-Jargon Project Map (What Every Folder Does)

Imagine Hunar is a **smart coaching institute** with 5 departments:

| Folder / File | Plain-English Role | Real Tech Inside |
| :--- | :--- | :--- |
| **`frontend/`** | **The Reception & Classroom Screen.** Everything the student sees and clicks in the browser. | React 19, Vite, Axios (`src/api.js`), `ChatView.jsx`, `RoadmapView.jsx`, `TopicExplainDrawer.jsx`, `DashboardView.jsx`. |
| **`backend/`** | **The Brain & Record-Keeper.** Handles login/PIN security, saves student progress in the database, runs agents, and grades quizzes accurately in Python. | Django 5.2, DRF, SimpleJWT, SQLite (or Postgres), `roadmaps/mastery.py`, `agents/`. |
| **`hunar_lm/`** | **The AI Factory & Knowledge Library.** Scrapes official websites, builds our 5,400 training examples, evaluates Base vs. Fine-Tuned models, and talks to our Qwen server. | `scraper/web_scraper.py`, `data/build_qwen_dataset.py`, `eval/eval_hunar_qwen.py`, `serve/qwen_client.py`. |
| **`model.ipynb`** *(also `model.py`)* | **The Kaggle Training Lab & Viva Server.** Trains `Qwen2.5-3B` on free Kaggle T4 GPU (Cells 1–10) and starts the live Cloudflare tunnel on Viva day (Cell 11). | Unsloth 4-bit QLoRA, SFTTrainer, `Q4_K_M` GGUF export, Hugging Face Hub, FastAPI + `cloudflared`. |
| **`docs/`** | **Manuals & Architecture Specs.** Diagrams, setup steps, and viva explanations. | Markdown guides & Mermaid flowcharts. |

> **Golden Rule to Remember in Viva:**
> *We never trust a 3B LLM to do math, check URLs, or invent progress percentages.*
> **AI handles language, coaching, and planning; Python handles grading, URL filtering, and database truth.**

---

## Part 2: Life of a Request (3 Visual Flows to Memorize)

### Flow A — Student Sends a Bilingual Chat Message (with Tool Calling)

```mermaid
sequenceDiagram
    participant U as Student (Browser)
    participant FE as React ChatView
    participant BE as Django chat/views.py
    participant AG as agents/graph.py + qwen_agent_runtime.py
    participant RAG as hunar_ml/rag.py
    participant QW as Hunar-Qwen2.5-3B (Kaggle/Ollama)
    participant DB as SQLite / Postgres

    U->>FE: "Meri Python strong hai, ML Engineer roadmap banao (60 min/day)"
    FE->>BE: POST /api/v1/chat/ (with JWT token)
    BE->>AG: Route to run_qwen_agent_turn()
    AG->>RAG: Fetch matching verified skills & context
    AG->>QW: ChatML prompt + 9 available tool schemas
    QW-->>AG: <tool_call> {"name": "update_user_profile", ...} </tool_call>
    AG->>DB: Execute deterministic Python tool (update Profile)
    AG->>QW: Return tool result to model
    QW-->>AG: Clean Roman Urdu coaching reply
    AG->>DB: Clean URLs via postprocess.py + save ChatMessage
    BE-->>FE: JSON response
    FE-->>U: Display reply + updated roadmap status
```

**Where to inspect this in code:**
1. [backend/agents/graph.py](backend/agents/graph.py) — checks `qwen_base_url()` and invokes `run_qwen_agent_turn()`.
2. [backend/agents/qwen_agent_runtime.py](backend/agents/qwen_agent_runtime.py) — runs up to multi-step tool loop (`<tool_call>` -> Python execution -> final reply).
3. [backend/tools/tool_registry.py](backend/tools/tool_registry.py) — defines the 9 Hunar tools and validates arguments safely.

---

### Flow B — Student Generates a 2-Stage Personalized Roadmap

```mermaid
flowchart LR
    P["User Profile<br/>Goal: ML Engineer<br/>Known: [Python]<br/>Weak: [Probability]"] --> S1["Stage 1 Blueprint<br/>qwen_roadmap_builder.py"]
    R["Hybrid RAG (BM25 + TF-IDF + RRF)<br/>verified_kb_v3.json + 114 scraped docs"] --> S1
    S1 -->|"Qwen generates compact JSON<br/>timeout=75s"| G["URL Guard + Schema Check<br/>Drops any URL not in RAG"]
    G --> DB["Saved in Roadmap & Milestone tables<br/>skipped_skills=[{skill:'Python'}]"]
    DB --> UI["RoadmapView.jsx<br/>Shows Phases -> Modules -> Topics"]
    UI -->|"User clicks a Topic"| S2["Stage 2 Workspace<br/>TopicExplainView + TopicExplainDrawer.jsx"]
    S2 --> WS["YouTube Video + Explanation + Code +<br/>Read · Practice · 3-MCQ Quiz · Project"]
```

**Why 2 Stages instead of generating everything in 1 huge prompt?**
- Generating an entire 84-day curriculum *with* full explanations and quizzes in a single LLM call takes >15,000 tokens, causing timeouts and broken JSON.
- **Stage 1** builds only the lightweight structure (`Phases → Modules → Topics`, ~20s on T4) and skips skills the learner already knows.
- **Stage 2** generates rich **Learning Objectives + Code + 4 Activities + 3 MCQs** just-in-time whenever a student opens a topic (and caches it in `TopicLessonCache`!).

---

### Flow C — Quiz Grading, Mastery Gate (<70%) & Remediation Loop

1. Student opens any topic in **`TopicExplainDrawer.jsx`**, completes `Read` / `Practice` / `Project` (`POST /api/v1/roadmaps/<id>/activities/progress/`), and submits the 3-MCQ Quiz (`POST /api/v1/roadmaps/<id>/quizzes/submit/`).
2. **`backend/roadmaps/mastery.py`** (`grade_and_record_quiz`) checks every answer deterministically in Python against `correct_index`.
3. **Two outcomes:**
   - **Score ≥ 70%:** `AssessmentAttempt` saved (`passed=True`), `TopicActivityProgress(quiz)` becomes `completed`, and `SkillMastery.status` rises toward `mastered` (`>=80`).
   - **Score < 70%:** `TopicActivityProgress(quiz)` becomes **`needs_review`**, `SkillMastery.status` becomes **`needs_review`**, missed concepts are saved into `SkillMastery.weak_concepts` **and** automatically appended to `Profile.identified_weaknesses`!
4. Next time the student opens **`RoadmapView.jsx`** or **`DashboardView.jsx`**, **`GET /api/v1/roadmaps/<id>/mastery/`** highlights the **`Needs Review`** remediation button right at the top.

---

## Part 3: Plain-English AI & Engineering Glossary

| Term | Plain-English Meaning (How to Explain It in Viva) |
| :--- | :--- |
| **QLoRA (4-bit Quantized LoRA)** | Instead of retraining all 3 billion weights (which needs an expensive server GPU), we freeze the 4-bit base model and train tiny adapter layers (`~0.96%` of weights = `29.9M` params). That lets us fine-tune Qwen2.5-3B on **one free Kaggle T4 GPU**. |
| **Unsloth** | A GPU optimization library that patches Qwen2.5 layers so QLoRA trains **~2x faster** with much less VRAM (`15.6 GB` T4 easily handles `max_seq_length=2560`). |
| **`train_on_responses_only`** | Masks user prompts and system instructions during loss calculation so the model is graded **only on its assistant answers and `<tool_call>` tags**, giving cleaner JSON and much lower validation loss. |
| **NEFTune (`alpha=5`)** | Adds tiny random noise to token embeddings during training so a fine-tuned model does not memorize exact phrasing and stays flexible on unseen user questions. |
| **Hybrid RAG (BM25 + TF-IDF + RRF)** | Standard keyword search misses wording variations, while pure embeddings can be slow/heavy locally. **BM25** catches exact technical words (`PyTorch`, `ROC-AUC`), **word + char-3gram TF-IDF** catches typos and Roman Urdu variants (`banna`, `seekhna`), and **Reciprocal Rank Fusion (RRF)** merges both rankings without requiring external vector APIs. |
| **`<tool_call>` (Hermes ChatML Format)** | A special structured JSON block emitted by the LLM when it wants Python to run a real backend action (like updating the student's profile or checking today's tasks) instead of guessing an answer. |
| **Completion % vs. Skill Mastery %** | **Completion %** = weighted effort of required activities finished (`read=1.0`, `practice=1.5`, `quiz=1.5`). **Skill Mastery %** = weighted rolling average of actual graded quiz scores (`0.65 * latest + 0.35 * previous`). You can click 100% of checkboxes and still have 0% mastery until you pass quizzes! |
| **GGUF (`Q4_K_M`) & Ollama** | A compressed single-file format (`~2 GB`) exported by Kaggle Cell 9 using `llama.cpp` so the fine-tuned model can run **100% offline on CPU** if university Wi-Fi fails. |

---

## Part 4: Top 15 FYP Viva Questions & Ready-to-Speak Answers

1. **Q: Why did you fine-tune `Qwen2.5-3B-Instruct` instead of just calling OpenAI/Gemini APIs?**
   > Commercial APIs cost money, depend on internet availability, and failed our zero-shot benchmark on our domain (`0.000` tool-call accuracy and `0.821` URL accuracy on Base Qwen2.5-3B). Fine-tuning our own 3B open-source model with QLoRA raised all 7 benchmark metrics to **`1.000`**, eliminated hallucinated URLs, enabled authentic **Roman Urdu** coaching, and works both on Kaggle Free Tier and offline via GGUF.

2. **Q: How many samples are in your dataset and how did you prevent data contamination or garbage text?**
   > We built **`5,400`** validated ChatML examples (**4,590 train / 405 val / 405 test**) across 100 career tracks (`4,500` English + `900` Roman Urdu). Every URL comes from **`114` politely scraped official docs & Wikipedia pages**, cleaned by `hunar_lm/scraper/cleaner.py` (which strips HTML/ARIA noise and template artifacts like `@currentYear@`), and our validator checks **0 validation errors** before training starts.

3. **Q: What were your actual training results?**
   > On a Kaggle Tesla T4 GPU (`287` steps, ~`48.6` minutes), training loss dropped smoothly from `0.0176` to **`0.0062`**, and validation loss dropped cleanly from `0.0272` to **`0.0165`** (proving no overfitting). On our 56-sample stratified held-out benchmark, `tool_call_accuracy`, `json_schema_validity`, `zero_hallucinated_url_rate`, `profile_personalization_rate`, `roadmap_completeness_rate`, and `roman_urdu_match_rate` all improved from `0.000` (or `0.821` for URLs) to **`1.000`**.

4. **Q: How do you guarantee the AI does not hallucinate fake links or broken YouTube/doc URLs?**
   > Two layers: first, the prompt injects only candidate URLs retrieved by **Hybrid RAG** (`verified_kb_v3.json` + `scraped_web_knowledge.jsonl`). Second, deterministic Python post-processing (`backend/tools/postprocess.py` and `qwen_roadmap_builder.py`) strips any URL that is not in the RAG candidate allowlist before saving or returning it to React.

5. **Q: How does Hunar actually personalize a roadmap instead of giving everyone the same template?**
   > `build_qwen_custom_template()` feeds the user's `Profile` (`goal`, `level`, `daily_minutes`, `skills`, `identified_weaknesses`) into Hunar-Qwen along with RAG modules. The model outputs explicit `skipped_skills` with reasons (e.g., skipping `Python` if already known) and weights modules toward `identified_weaknesses`.

6. **Q: Why do you have a 5-level hierarchy and 2-stage roadmap generation?**
   > A 3B model generates much higher-quality JSON when tasks are decoupled. **Stage 1** creates the lightweight curriculum skeleton (`Goal → Roadmap → Phases → Modules → Topics`), while **Stage 2** generates detailed `learning_objectives`, code examples, and `4` activities (`read`, `practice`, `quiz`, `project`) on-demand when a topic is opened (`TopicExplainView` + `TopicLessonCache`).

7. **Q: Explain how Completion % differs from Skill Mastery % in your database.**
   > They are stored in separate models in `backend/roadmaps/models.py`: `TopicActivityProgress` tracks effort (`read`, `practice`, `quiz`, `project` weighted `1.0`, `1.5`, `1.5`, `2.0`), while `AssessmentAttempt` and `SkillMastery` track verified quiz scores (`0–100`) using an exponential recency blend (`0.65 * latest + 0.35 * previous`).

8. **Q: What happens when a student fails a quiz (<70%)?**
   > `grade_and_record_quiz()` in `backend/roadmaps/mastery.py` marks the quiz activity and `SkillMastery` row as **`needs_review`**, records missed concepts, appends them to `Profile.identified_weaknesses`, and surfaces a **`Needs Review`** remediation CTA at the top of `RoadmapView` and `DashboardView`.

9. **Q: How does Hybrid RAG work without an external vector database like Pinecone?**
   > `backend/hunar_ml/rag.py` runs an in-process pure-Python `BM25Index` plus scikit-learn/Python word & char-3gram TF-IDF cosine similarity, merges them with Reciprocal Rank Fusion (`RRF`), and expands common tech abbreviations (`ml`, `k8s`, `oop`, `dsa`) plus Roman Urdu terms (`banna`, `seekhna`, `samjhao`).

10. **Q: How do you scrape websites safely and legally?**
    > `hunar_lm/scraper/web_scraper.py` checks `robots.txt` per domain, throttles requests politely, caches pages in SQLite (`scrape_cache.sqlite3` / `live_scrape_cache.sqlite3`), extracts clean visible text/code while stripping scripts/nav/ARIA clutter, and saves source attribution in `sources_manifest.json`.

11. **Q: How does Roman Urdu work if Qwen2.5 was mostly trained on English/Chinese?**
    > We curated `900` natural Roman Urdu coaching, greeting, and remediation examples (`qwen_sft_train.jsonl`) and trained with `train_on_responses_only` + NEFTune. Our qualitative Viva test showed natural responses like *"Wa alaikum assalam! Aap ka Probability quiz score 54% hai... dubara revise karein"* in **1.76 seconds**.

12. **Q: How does authentication & security work in the web app?**
    > Django REST Framework uses `SimpleJWT` (`access` 60 min + `refresh` 7 days) plus a custom `unlocked` token claim enforced by `IsUnlocked` permission (`accounts/permissions.py`) after a 6-digit PIN check (with 5-attempt lockout for 5 minutes). Every user query filters strictly by `user=request.user` (returning 404 cross-user).

13. **Q: What happens if Kaggle GPU or internet disconnects mid-viva?**
    > Two safety nets! First, we exported a quantized **`Q4_K_M` GGUF** model (`Modelfile`) to run locally on CPU via Ollama (`HUNAR_QWEN_BASE_URL=http://localhost:11434`). Second, if no model server is reachable at all, `llama_client.py` + `qwen_agent_runtime.py` + `generator.py` fall back seamlessly to local `HunarML v1 + Hybrid RAG` with zero crashes, and the Dashboard badge displays the active engine clearly.

14. **Q: How is multi-agent orchestration implemented?**
    > `backend/agents/graph.py` coordinates LangGraph workflow nodes alongside `qwen_agent_runtime.py` (which executes `<tool_call>` actions against `tools/tool_registry.py`), `roadmap_engine.py` / `qwen_roadmap_builder.py` (curriculum builder), and `tracker.py` (carry-over & schedule re-planning).

15. **Q: How did you verify that the system works end-to-end?**
    > Besides Kaggle's `1.000` held-out benchmark, our Django backend has automated `pytest` suites covering dataset integrity, RAG retrieval, `<tool_call>` execution, URL hallucination stripping, normalized quiz grading & `<70%` remediation, and system health endpoints—plus Vite production build verification on React.

---

## Part 5: 5-Minute Live Viva Demo Script

1. **Before entering the Viva room (2 minutes):**
   - Run **Cell 11** of [model.ipynb](model.ipynb) on Kaggle GPU, copy `HUNAR_QWEN_BASE_URL=...` into `backend/.env`, start Django (`manage.py runserver`) and React (`npm.cmd run dev`).
   - Open `http://localhost:5173`, log in as `ayesha` (`demo1234`, PIN `123456`).
2. **Minute 1 — Show the Dashboard & Engine Proof:**
   - Point out the green **`Hunar-Qwen2.5-3B (Kaggle GPU)`** pill and show **Completion % vs. Skill Mastery %**.
3. **Minute 2 — Bilingual Roman Urdu + Tool Calling:**
   - In **Chat**, type in Roman Urdu: *"Assalam o alaikum, mujhe ML Engineer banna hai, meri Python strong hai lekin Probability mein 54% aaye hain, roadmap adjust karo."*
   - Show Hunar updating the profile via tool call and replying in professional Roman Urdu.
4. **Minute 3 — Personalized Roadmap Skipping Known Skills:**
   - Open **Roadmap**, show the 4-phase structure, `skipped_skills` (`Python` skipped), and **Effort Completion vs. Verified Skill Mastery** bar.
5. **Minute 4 — Topic Workspace & Mastery Gate (`<70%` → Remediation):**
   - Click a topic (`TopicExplainDrawer`) -> show the YouTube walkthrough, easy explanation, code block, verified doc link, and 4 activities -> intentionally fail the 3-MCQ quiz -> point out **`Needs Review ⚠`**, missed concepts, and Dashboard weak-concept sync.
6. **Minute 5 — Pass Quiz (≥70%) & Show Kaggle Evaluation Charts:**
   - Retake the quiz with correct answers -> watch Mastery turn **`Mastered ✓`** -> show the Kaggle `loss_curve.png` and `benchmark_comparison.png` (`0.000 → 1.000`).
