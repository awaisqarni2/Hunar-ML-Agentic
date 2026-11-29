# Hunar — Frontend

React + Vite, plain CSS (no Tailwind). The app is the dark navy +
emerald design: background `#070C14`, rail `#0A1220`, card
`#0F1A2E`, emerald `#10B981` = done, blue `#2563EB` = not done.
All styling lives in `src/index.css`. Font: Plus Jakarta Sans.

## Run it

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173
npm run build    # production build check
```

The API base comes from `VITE_API_URL` (default
`http://localhost:8000/api/v1`; copy `.env.example` to `.env` to
change it). In a Codespace, `VITE_API_URL=/api/v1` and Vite
proxies `/api` to Django (see `vite.config.js`).

## How it is put together

- `src/main.jsx` — entry point. `src/App.jsx` — routes: every
  user page goes through the `HunarCareerCoach` shell; `/admin`
  is the separate `AdminPage`; `/llm-providers` redirects to
  `/admin?tab=llm-providers`.
- `src/api.js` — the axios client: tokens, refresh, 403 → PIN
  screen. `src/auth.js` — refresh token in `localStorage`,
  access token (with the `unlocked` claim) in `sessionStorage`.
- `src/components/HunarCareerCoach.jsx` — the app shell: auth
  flow, tab switching, chat state, chat sessions
  (`GET /chat/sessions/`), and the "AI unavailable" / "Offline"
  badge on a reply (`llm_error` / `offline` from the API).
- `src/components/NavigationRail.jsx` — the slim icon rail on
  desktop; below the 768px breakpoint a hamburger button fixed
  top-right opens a left drawer with the same nav items (names
  shown on small screens only). "Lock Hunar" lives in the rail's
  user-profile menu (and in the drawer footer).
- `src/components/ChatSessionsPopup.jsx` — the conversation list
  on the rail chat icon: New chat on top, rename / pin / delete
  on hover. It only renders — the shell owns the data.
- `src/components/InputDock.jsx` — the chat composer (fixed at
  the bottom, no hint text, no chip buttons; + opens the file
  picker directly). `src/components/AssistantWidget.jsx` — the
  small "AI Assistant" button. `src/components/CheckinModal.jsx`
  — the missed-days check-in pop-up.
  `src/components/AuthGateway.jsx` — the login / register card.
  `src/components/CarryOverPopup.jsx` — the pending-task pop-up
  on the Today page (carry a task from the last 7 days over to
  today, or decline it).
- `src/pages/` — one file per screen: `ChatView.jsx` (follow-up
  suggestion buttons under the latest assistant reply only),
  `RoadmapView.jsx` (timeline / graph toggle, milestone → day →
  topic → sub-topic toggles, docked `TopicPanel.jsx`, milestone
  Details; no upload card and no version-history card — new
  roadmaps are built in Chat; no "My roadmaps" list, no
  "Set active" — the page always shows the Active roadmap),
  `RoadmapGraph.jsx`,
  `TodayView.jsx` (today's tasks; the "This week" strip and the
  "Your goal" card are gone), `DashboardView.jsx` ("Your
  Progress" at the bottom — the old Skills & Progress page,
  moved here — plus a "Request report" button),
  `SettingsView.jsx`, `PinLock.jsx` (6 digit
  boxes, keyboard-first), `AdminDashboard.jsx` (Overview, Users,
  Analytics, Agent Logs, LLM Providers, System Settings tabs),
  `AdminRoadmaps.jsx` (the Roadmaps tab: list/search, upload,
  edit, deactivate/delete, "Build with agent" form),
  `LLMProviders.jsx` (the LLM Providers
  tab), `AdminPage.jsx` (the `/admin` page outside the shell),
  `TopicPanel.jsx` (topic video/docs/sub-topics + AI Tutor chat).
  There is no `ProgressView.jsx` any more — the Skills &
  Progress page was deleted in Nov 2026.

## Rules the frontend follows

- Hunar never names a model or provider in user-facing output —
  the API's `answered_by` is deliberately never rendered.
- No polling: `POST /chat/` and `POST /roadmaps/` return the
  finished roadmap in the same response. After every successful
  chat reply the shell bumps a `dataVersion` counter and the
  Today / Roadmap pages re-fetch quietly.
- A 404 from `/roadmaps/active/` is the normal empty state (no
  roadmap yet), not an error banner.
- Demo logins: `ayesha` / `demo1234` and `admin` / `admin123`,
  PIN `123456`.
