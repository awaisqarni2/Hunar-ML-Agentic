# Hunar — How a chat message flows (end to end)

One message, from the user's keyboard to the reply on screen.
File names are the real ones — open them as you read.

## The short version

```
User types in ChatView → HunarCareerCoach posts POST /api/v1/chat/
  → chat/views.py checks login + PIN-unlocked, saves the message
  → agents/graph.py: Supervisor classifies, sticky routing applies
  → Roadmap / Tracker / Settings node runs (or the LLM answers a
    general question) → respond step writes the reply
  → the reply comes back in the same response, with the finished
    roadmap when one was built → the shell shows it, and the
    Roadmap / Today pages re-fetch
```

There is no background job: a roadmap build runs inside the
request and the finished roadmap comes back in `roadmap` in the
same response. The build is still tracked on a
`RoadmapGeneration` row (see step 4), and the Roadmap page polls
`GET /api/v1/roadmaps/generate/latest/` every 2 seconds while
that row is queued/processing, so a build started in chat shows
its steps on the Roadmap page too.

## Step by step

### 1. The browser sends it

- The composer is `components/InputDock.jsx` (fixed at the bottom
  of the chat view, no hint text, no chip buttons; + opens the
  file picker directly).
- The shell (`components/HunarCareerCoach.jsx`) posts
  `POST /api/v1/chat/` with `{text, session_id}` through the axios
  client in `src/api.js` (base URL from `VITE_API_URL`, default
  `http://localhost:8000/api/v1`).
- `session_id` names one of the user's own chat sessions. If it is
  missing or names someone else's session, the server quietly uses
  the user's default session — never an error. Messages are kept
  per session, and the conversation list in the rail
  (`components/ChatSessionsPopup.jsx`) is `GET /chat/sessions/`.

### 2. The view checks who you are, then saves the message

`backend/chat/views.py` (`ChatView.post`):

- `IsAuthenticated` + `IsUnlocked` run first. A locked session
  (access token without `unlocked=true`) gets 403 "PIN locked".
- The user message is saved (`Message`, role `user`), attached to
  its session. A still-untitled session takes its title from the
  first message (first 40 characters).
- Then it calls `agents.graph.run_chat(user, text, session=session)`.

### 3. The Supervisor classifies it (and sticky routing applies)

`backend/agents/graph.py` → `node_supervisor`, rules in
`backend/agents/supervisor.py`:

- Keywords first (ROADMAP / PROFILE / PROGRESS / SETTINGS / TASKS /
  GENERAL). Then, only when the keywords say GENERAL or a PROFILE
  message talks about becoming/learning a role, the LLM classifier
  (`classify_intent_llm`, one-word answer) gets a second opinion.
  With no provider it keeps the keyword result — chat works fully
  offline.
- **Sticky routing** (`agents/conversation.py`,
  `ConversationState` in `chat/models.py`): when a specialist asked
  the user a question, the next reply goes back to THAT specialist
  — even after a page refresh. One row per user: `active_agent`
  ("roadmap" / "tracker" / ""), `awaiting` (what it waits for:
  "skills", "cv_confirmation", "handoff_confirmation", …),
  `pending_handoff`, and `handoff_declined_at` (the Tracker must
  not offer a roadmap update again for 3 days after the user said
  no).
- **Two guards added 24 Nov 2026** (the router used to misfire):
  - `is_role_topic_question()`: "What does a data analyst do day
    to day?", "Explain machine learning" — a question ABOUT a role
    is GENERAL by its shape and never reaches the roadmap flow,
    even if the LLM classifier would have said ROADMAP.
  - `_looks_like_setup_answer()`: while a roadmap-choice question
    is pending, a message that is not an answer to it ("What should
    I do today?") is routed normally instead of being swallowed by
    the setup, and the pending question is kept.

### 4. A specialist node runs

The graph is a real LangGraph `StateGraph`
(`supervisor → roadmap / tracker / settings → respond`), with a
plain-function fallback that runs the same nodes in the same order
when LangGraph is missing. There are **three agents, not four**:
the Portfolio agent was removed on 24 Nov 2026 (v2 spec) and its
job — profile onboarding — now belongs to the Roadmap agent
(`agents/profile_intake.py`).

- **Roadmap** (`agents/roadmap.py`): builds roadmaps (see
  `docs/ROADMAP_BUILD.md`), runs the build interview, applies chat
  edits as new roadmap versions, and confirms an uploaded CV.
  When the interview finishes, `_finish_setup` builds through
  `generate_roadmap_for_user` (`agents/roadmap_engine.py`) — the
  ONE pipeline chat and the API share. It creates a
  `RoadmapGeneration` row, walks it through "Searching the web"
  → "Reading sources" → "Building roadmap", and ends it done
  (roadmap linked) or failed (plain error); the finished roadmap
  still comes back in the same chat reply, and the Roadmap page
  also polls `GET /roadmaps/generate/latest/` every 2 seconds
  while the row is queued/processing, showing the three steps
  with the current one highlighted.
- **Tracker** (`agents/tracker.py`): "What should I do today?" and
  "How am I doing?" — numbers come from the database, computed in
  plain Python, never guessed. Verification (consent first, one
  question, 0–100 score) and the weak / slipping / on-track check
  live here. A weak result offers a roadmap update only after the
  user says yes (the handoff goes through the Supervisor).
- **Settings** (`graph.py: node_settings`): profile and settings
  changes from chat.
- **Supervisor actions** (`agents/actions.py`): plain commands
  about things that already exist — "rename milestone 2", "add a
  topic to day 5", "mark task 1 done" — run through the `ACTIONS`
  registry (31 actions). Two calling paths, same functions: the
  SmartLocal pattern parser (no key) or LLM tool calling (with a
  key). Destructive actions ask first ("Delete the 'X' topic?
  Reply yes to confirm."), stored in `PendingAction` so the
  question survives a refresh. Ambiguous references ask ONE
  clarifying question instead of guessing.
- **GENERAL messages** are answered by the admin's configured LLM
  provider for general chat (`agents/llm.py`, role `"general"`),
  with the user's goal, level, skills, active roadmap and last
  ~10 messages as context. The reply itself never names the
  provider or model — that stays in admin logs only. Answers are
  brief by default: a few sentences, and a long answer only when
  the user asks for detail. The reply ends with the answer, not
  with questions — at most one short question, and only when the
  answer truly needs it.

### 5. The provider is called (or not)

`backend/agents/llm.py` (`ask_llm`, role `"reasoning"` or
`"general"`):

- Tries the admin's saved configs in order (the role's pick
  first, then the rest by priority). A 429, a bad key or an
  overload moves to the next config when auto-failover is on; the
  switch is written to `AgentLog` (provider + model + reason,
  never the key). Env keys (`GEMINI_API_KEY` / `GROQ_API_KEY`)
  are still a fallback when no config is saved.
- Every provider call sends a browser `User-Agent` (plain
  `Python-urllib` was blocked by Cloudflare). A 400 is `"auth"`
  only when the body says the key is bad; any other 400 is
  `"bad_request"` (a retired model, a malformed request) — never
  retried, never blamed on the key.
- At most **one LLM call per GENERAL turn**, and history is capped.
- When every provider fails, the caller gets `None` — and the
  reply says so honestly (see step 6). A curated-template or
  vendored roadmap build never calls the provider at all.

### 6. The reply comes back — and says honestly what happened

`POST /chat/` returns:

```json
{ "reply": "...", "roadmap": null, "intent": "GENERAL",
  "answered_by": {"provider": "...", "model": "...", "label": "..."},
  "confirmation": null, "options": null, "suggestions": ["...", "..."],
  "llm_error": false, "offline": false }
```

- `roadmap` is the finished roadmap object when one was built,
  else `null`. There is no `job_id`. The build is also recorded
  as a `RoadmapGeneration` row (see step 4): the Roadmap page
  polls `GET /roadmaps/generate/latest/` every 2 seconds while
  that row is queued/processing and reloads the fresh roadmap
  when it turns done.
- `answered_by` is set only when the LLM answered. The frontend
  deliberately does **not** show it — Hunar never names a model
  or provider in user-facing output.
- `llm_error: true` means a provider was configured but failed:
  the reply is an honest sentence ("the provider rejected the
  saved key…") and the chat shows an amber **"AI unavailable"**
  badge. `offline: true` (grey **"Offline"** badge) means
  genuinely no provider is configured — only then is the canned
  SmartLocal reply the answer.
- `confirmation` is the Replace-old / Keep-old question when the
  user already has an Active roadmap and asked for a new one
  ("Replace old roadmap" archives the old one and builds the new
  one; "Keep old" builds nothing — one roadmap per user, there is
  no "keep both" any more); the request is stored as a
  `PendingRoadmapRequest` and survives a refresh
  (`GET /api/v1/roadmaps/pending/`).
- `options` carries the quick-reply buttons for the interview
  (Industry Standard / Customised). There is no style question
  any more — a new interview build is recorded with style
  `"custom"`.
- `suggestions` is always a list of 2–3 short follow-ups for the
  reply (`agents/supervisor.py: suggestions_for_reply` — the
  LLM's own `SUGGESTIONS:` line when it wrote one, else a fixed
  list per intent). The chat page shows them as buttons UNDER the
  latest assistant reply only; they hide when the user sends a
  new message, and history messages carry none.

After EVERY successful chat reply the shell bumps a `dataVersion`
counter, and the Today and Roadmap pages re-fetch quietly — so a
chat edit (which returns `roadmap: null`, because the edit saved a
new version with a new id) still shows up on the page at once.

### 7. Memory

`run_chat` saves profile facts (goal / level / skills) from EVERY
message before routing — not only from profile questions — so a
later "build my roadmap" uses them without the user repeating
them. Hand-edited profile fields (`Profile.edited_fields`) are
never overwritten by chat. The classifier also sees the previous
user message, so follow-ups work ("make it 8 weeks" edits a
pending roadmap request instead of starting a build).
