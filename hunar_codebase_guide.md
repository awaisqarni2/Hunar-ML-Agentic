# How to Understand the Hunar Multi-Agent Codebase (Beginner → Pro Guide)

> **2026 Quick Orientation & Reading Order (New Team Members / Viva Prep):**
> 1. Start with **[README.md](README.md)** for the big picture, Tesla T4 QLoRA benchmark results, and setup commands.
> 2. Read **[docs/VIVA_AND_BEGINNER_GUIDE.md](docs/VIVA_AND_BEGINNER_GUIDE.md)** for plain-English explanations of the 5 folders, end-to-end Mermaid diagrams, AI glossary, and Top 15 FYP Viva Questions & Answers.
> 3. For the **new Qwen2.5 + Hybrid RAG + Mastery Engine** additions, inspect:
>    - [backend/hunar_ml/rag.py](backend/hunar_ml/rag.py) & [backend/hunar_ml/llama_client.py](backend/hunar_ml/llama_client.py) (Hybrid RAG + Qwen HTTP & health check)
>    - [backend/agents/qwen_agent_runtime.py](backend/agents/qwen_agent_runtime.py) & [backend/agents/qwen_roadmap_builder.py](backend/agents/qwen_roadmap_builder.py) (`<tool_call>` loop + 2-Stage Roadmap/Workspace builder)
>    - [backend/roadmaps/mastery.py](backend/roadmaps/mastery.py) & [backend/roadmaps/mastery_views.py](backend/roadmaps/mastery_views.py) (Completion % vs. >=70% Skill Mastery + Quiz grading)
>    - [frontend/src/components/roadmap/TopicExplainDrawer.jsx](frontend/src/components/roadmap/TopicExplainDrawer.jsx) (Interactive 4-activity workspace & MCQ quiz UI)

## Part 1: The Professional Way to Understand Any Codebase

Beginners usually make one mistake: **they open `folder 1 → file 1 → line 1` and try to memorize everything.** Senior engineers never do that—even on small projects, it causes overwhelm.

Instead, professionals use the **Vertical Slice Method** (4 rules):

1. **Zoom out first (Architecture before code):** Learn what the big boxes are (Frontend, API, Agents, Database) and how they talk to each other.
2. **Trace ONE user action end-to-end:** Pick one button click (e.g., *"User sends a chat message"* or *"User opens a roadmap"*) and follow it from React → HTTP API → Django View → Agent → Database → back to React.
3. **Read Models & Tests before complex logic:**
   - **Models (`models.py`)** tell you *what data exists* (the nouns of the system).
   - **Tests (`tests/`)** are live, runnable examples of *how the system is supposed to behave*.
4. **Read actively, not passively:** Keep a notebook, draw boxes/arrows, and make one tiny safe change (like printing a log or running one test) to confirm your mental model.

---

## Part 2: Hunar's Big-Picture Architecture

Hunar has **two halves** that talk over JSON HTTP APIs (`http://localhost:5173` ↔ `http://127.0.0.1:8000/api/v1/`):

```mermaid
flowchart LR
    U["User Browser (React + Vite)"] -->|"HTTP JSON (api.js)"| URL["Django URLs (config/urls.py)"]
    URL --> V["Views & Serializers (chat, roadmaps, profiles, tasks, admin_dashboard)"]
    V --> A["Multi-Agent Layer (backend/agents/)"]
    A --> CB["Chat Brain (agents/chat_brain.py)"]
    A --> LLM["LLM Providers (agents/llm.py)"]
    A --> TAV["Tavily + YouTube Transcripts (knowledge/tavily.py)"]
    V --> DB[("SQLite Database (db.sqlite3)")]
    A --> DB
```

- **`frontend/` (React 19 + Vite):** The UI the user clicks on. It never touches the database directly—every action calls `api.js`.
- **`backend/` (Django 5.2 + Django REST Framework):**
  - **Domain apps** (`accounts`, `profiles`, `chat`, `roadmaps`, `tasks`, `reports`, `llm_providers`, `admin_dashboard`): Store data in the database and expose REST API endpoints.
  - **Intelligence layer** (`agents/`, `knowledge/`): Understands user sentiment & intent (`chat_brain.py`), runs live Tavily & YouTube transcript research, calls Gemini/OpenAI/Anthropic, builds/converts roadmaps, and coaches daily progress across multiple parallel tracks.

---

## Part 3: Your 7-Step Guided Tour of Hunar's Code

Follow these steps **in order**. Spend 20–30 minutes per step—don't rush to memorize syntax; focus on *what each file is responsible for*.

### Step 1 — Learn the Map (Entry Points & Routes)
Start where every request enters the app.
- **Backend entry:** [config/urls.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/config/urls.py) — lists every `/api/v1/...` route in the entire backend.
- **Frontend entry:** [App.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/App.jsx) and [HunarCareerCoach.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/components/HunarCareerCoach.jsx) — main workspace shell, tabs, and chat state.
- **API bridge:** [api.js](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/api.js) — every `fetch()` call from React to Django lives here.

> **Mini-exercise:** Open [api.js](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/api.js) and pick any function (like `sendChat` or `getRoadmap`). Find its matching URL in [config/urls.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/config/urls.py).

---

### Step 2 — Understand the Data (Database Models)
Before reading business logic, learn the "nouns" stored in the database:
- **User career profile:** [profiles/models.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/profiles/models.py) (`goal`, `skills`, `about`, `daily_minutes`, `level`, `identified_weaknesses`).
- **Roadmaps, phases, modules, progress:** [roadmaps/models.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/roadmaps/models.py) (`Roadmap` with `is_primary` & `extras`, `Milestone`, `PendingRoadmapRequest` with `brief` & `decision`, `CoreRoadmap`, `UserPersonalizedRoadmap`).
- **Daily tasks & overdue carry-over:** [tasks/models.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/tasks/models.py) (`DailyTask`, `CheckIn`).
- **Chat history:** [chat/models.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/chat/models.py).
- **LLM API keys & models:** [llm_providers/models.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/llm_providers/models.py).

> **Tip:** You only need to read the `class ... (models.Model):` fields—that's the entire blueprint of Hunar's memory.

---

### Step 3 — Trace Vertical Slice #1: "User Sends a Chat Message"
This is the heart of Hunar's 3-agent system. Follow one message from click to reply:
1. **UI:** [ChatView.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/ChatView.jsx) sends the text and renders confirmation buttons (**OK, build** / **No** / **Add as separate roadmap**) and clickable navigation `actions` (**View Roadmap →**, **View Today's Tasks →**).
2. **API View:** [chat/views.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/chat/views.py) receives `POST /api/v1/chat/`, calls `run_chat()`, and returns `{reply, roadmap, confirmation, options, actions, suggestions}`.
3. **Orchestrator & Smart Chat Brain:**
   - [agents/graph.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/graph.py) — LangGraph StateGraph routing every turn.
   - [agents/chat_brain.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/chat_brain.py) — sentiment & underlying-need analysis, live Tavily search grounding, navigation `actions`, and **Roadmap Brief** composition.
   - [agents/supervisor.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/supervisor.py) — intent classifier + formal, warm, brutally honest career-coach persona prompt.
4. **Specialist Agents:**
   - [agents/profile_intake.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/profile_intake.py) & [agents/tools.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/tools.py) — collects & persists user profile details (`update_user_profile_from_intake`).
   - [agents/roadmap.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/roadmap.py) — handles roadmap intake, 3-way confirmation (replace / keep / add parallel track), and converting pasted links/YouTube videos/outlines (`convert_external_to_roadmap`).
   - [agents/tracker.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/tracker.py) — daily tasks, progress stats, and overdue/repeated-skip coach nudges (`_coach_nudge`).

> **Mini-exercise:** Open browser DevTools (`F12` → **Network** tab), send `"show my roadmap"` in Hunar Chat, and inspect the `actions` array in the JSON response.

---

### Step 4 — Trace Vertical Slice #2: "How a Roadmap Is Researched & Built"
Now look at how Hunar builds a verified, day-by-day roadmap:
1. **LLM & Web/YouTube Research Clients:**
   - [agents/llm.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/llm.py) — sends prompts to Gemini/OpenAI/Anthropic/etc.
   - [knowledge/tavily.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/knowledge/tavily.py) — Tavily search (`research_with_tavily`, `quick_search`) and YouTube transcript extraction (`fetch_youtube_transcript`).
2. **Roadmap Engine:**
   - [agents/roadmap_engine.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/roadmap_engine.py) — builds phases → modules → detailed sequential sub-topics (`_ensure_detailed_subtopics`) and roadmap-level `extras` (`_build_roadmap_extras`: recent main goal video, courses, best practices, mistakes to avoid, interview prep, and the Chat Agent's brief).
   - [agents/core_roadmap_agent.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/core_roadmap_agent.py) & [agents/delta_personalization.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/agents/delta_personalization.py) — the Two-Tier engine (shared Core Roadmap cache + per-user delta skill tree).
3. **Day-by-Day Packaging & Multi-Track Task Scheduling:**
   - [roadmaps/serializers.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/roadmaps/serializers.py) — slices 100% of module sub-topics sequentially across days with per-day video, docs, practice exercise, and interview questions.
   - [tasks/services.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/tasks/services.py) & [tasks/views.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/tasks/views.py) — interleaves daily tasks across **all active roadmaps** (primary weighted 2:1) and handles overdue tasks (`carry_over`, `swap` / *Do instead of today*, `decline` / *Skip*).

---

### Step 5 — Trace Vertical Slice #3: "Viewing a Roadmap, Today's Tasks & Clicking a Topic"
See how the responsive frontend renders everything:
- **Roadmap Page & Components:** [RoadmapView.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/RoadmapView.jsx), [RoadmapHeader.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/components/roadmap/RoadmapHeader.jsx), [PhaseNav.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/components/roadmap/PhaseNav.jsx), [PhaseSection.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/components/roadmap/PhaseSection.jsx), [ModuleCard.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/components/roadmap/ModuleCard.jsx), and mobile-first responsive rules in [index.css](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/index.css).
- **Topic Study Brief Drawer (Bottom Sheet on Mobile):** [TopicPanel.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/TopicPanel.jsx) — clicking any topic calls `POST /api/v1/roadmaps/topic/explain/` in [roadmaps/tier_views.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/roadmaps/tier_views.py) for the **Hunar Study Brief** + Tavily study resources.
- **Today's Tasks & Overdue Popup:** [TodayView.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/TodayView.jsx) and [CarryOverPopup.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/components/CarryOverPopup.jsx) (Add to today / Do instead of today / Skip).

---

### Step 6 — Explore the Admin Dashboard
See how admins manage LLM keys, Tavily keys, and all user/core roadmaps:
- **Backend:** [admin_dashboard/views.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/admin_dashboard/views.py) and [admin_dashboard/urls.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/admin_dashboard/urls.py).
- **Frontend:** [AdminDashboard.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/AdminDashboard.jsx), [AdminRoadmaps.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/AdminRoadmaps.jsx), and [LLMProviders.jsx](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/frontend/src/pages/LLMProviders.jsx).

---

### Step 7 — Read the Tests (Your Secret Weapon)
Tests show exact inputs and expected outputs without needing to run the whole UI:
- Start with [test_three_agent_upgrade.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/tests/test_three_agent_upgrade.py) (covers the Chat Brain, action buttons, Roadmap Brief, extras, external conversion, multi-track tasks, and carry-over swap) and [test_two_tier_roadmap_engine.py](file:///c:/Users/Software%20Engineer/Documents/Codes/Hunar-Multi-Agent/backend/tests/test_two_tier_roadmap_engine.py).
- Run a single test from `backend/` in PowerShell:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest tests/test_three_agent_upgrade.py -v
  ```

---

## Part 4: Daily Pro Habits While Reading Code

| Habit | How to do it in VS Code | Why pros do it |
| :--- | :--- | :--- |
| **Jump instead of scrolling** | `Ctrl + Click` (or `F12`) on any function/class name | Follows execution flow like a GPS instead of guessing where things live |
| **Search by feature, not file** | `Ctrl + Shift + F` for a UI label (e.g. `"Topics to cover today"`) | Instantly lands you on the exact component & API behind what you see on screen |
| **Use the Network tab** | Browser `F12` → **Network** → **Fetch/XHR** | Shows the exact URL, request JSON, and response JSON for every click |
| **Ignore boilerplate at first** | Skip CSS, migrations, and helper utilities on your first pass | Keeps your brain focused on *data flow* and *decisions* |
| **Explain it in 3 sentences** | After reading a file, write 1–3 sentences: *"This file takes X, does Y, and returns Z."* | If you can explain it simply, you truly understand it |
