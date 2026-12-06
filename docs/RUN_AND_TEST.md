# Hunar — Run & Test Cheat Sheet

## 1. Run Locally (Windows PowerShell)

Backend dependencies live in `backend\.venv` (Python 3.14, managed with `uv`). Django automatically reads `backend\.env` at startup (`backend/config/settings.py`), so you do **not** need to export env vars manually.

### Backend (Terminal 1)
```powershell
Copy-Item backend\.env.example backend\.env -Force
Set-Location backend
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Verify Django health & model status:
- `GET http://127.0.0.1:8000/api/v1/health/` → `{"status": "ok"}`
- `GET http://127.0.0.1:8000/api/v1/system/model-status/` (authenticated) → active AI engine (`kaggle_tunnel` / `local_ollama` / `fallback`), latency, and Hybrid RAG counts.

### Frontend (Terminal 2)
```powershell
Set-Location frontend
npm.cmd install
npm.cmd run dev          # http://localhost:5173
```
*(Note: use `npm.cmd` on Windows machines where PowerShell `.ps1` script execution is restricted.)*

### Demo Accounts (Created by `seed_demo`)
| Role | Username / Password | 6-Digit PIN |
| :--- | :--- | :--- |
| Demo Learner | `ayesha` / `demo1234` | `123456` |
| Admin Dashboard (`/admin`) | `admin` / `admin123` | `123456` |

---

## 2. Connecting Fine-Tuned Hunar-Qwen (Kaggle Cell 11 or Offline Ollama)

Edit `backend/.env`:
```env
# Kaggle Cell 11 Cloudflare Tunnel URL (or http://localhost:11434 for offline Ollama)
HUNAR_QWEN_BASE_URL=https://your-tunnel-id.trycloudflare.com
HUNAR_QWEN_MODEL=hunar-qwen-3b
HUNAR_QWEN_TIMEOUT=60
```
Restart `manage.py runserver`. Leave `HUNAR_QWEN_BASE_URL=` blank to run 100% locally via the built-in `HunarML + Hybrid RAG` fallback.

*(Optional PostgreSQL via Docker: `docker compose up -d` and set `DATABASE_URL=postgres://hunar:hunar-dev-only@127.0.0.1:5432/hunar` in `backend/.env`.)*

---

## 3. Useful Management & Data Pipeline Commands

```powershell
# Rebuild cleaned scraped docs + 5,400-sample bilingual Qwen dataset
.\backend\.venv\Scripts\python.exe -m hunar_lm.scraper.web_scraper
.\backend\.venv\Scripts\python.exe -m hunar_lm.data.build_qwen_dataset

# Django checks, migrations & demo helpers
Set-Location backend
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py simulate_days ayesha 3
```

---

## 4. Automated Test & Build Verification

Run the core AI/Qwen, Mastery, and Backend test suites (all tests use deterministic offline mocks — never paid external APIs):

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/test_premium_hunar_system.py tests/test_qwen_pipeline.py tests/test_hunar_ml.py -v
```

Run the full backend test suite and frontend production build check:

```powershell
# Full backend test suite
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/ -q

# Frontend production bundle (Vite)
Set-Location ..\frontend
npm.cmd run build
```
