# Hunar-Qwen2.5 Training & Viva Deployment Guide

This guide explains how to train your custom **Hunar-Qwen2.5** model on **Kaggle Free Tier (`GPU T4 x2`)**, evaluate **Base vs. Fine-Tuned** performance for your BSIT Final Year Project viva, and serve it live for free (or offline on a ThinkPad T450).

---

## 1. Local Artifacts Already Prepared

| File | Purpose |
| :--- | :--- |
| `hunar_lm/scraper/web_scraper.py` | Polite `robots.txt`-respecting scraper (114 verified official docs & Wikipedia pages) + KB v3 cleaner |
| `hunar_lm/data/scraped_web_knowledge.jsonl` | Verified scraped documents used by both Hybrid RAG and training data |
| `hunar_lm/data/verified_kb_v3.json` | 100 cleaned roadmaps with 5-level hierarchy (`Goal -> Phase -> Module -> Topic -> Activity`) |
| `hunar_lm/data/qwen_sft_train.jsonl` | 4,294 bilingual multi-task ChatML + `<tool_call>` training samples |
| `hunar_lm/data/qwen_sft_val.jsonl` | 378 stratified validation samples |
| `hunar_lm/data/qwen_sft_test.jsonl` | 378 held-out stratified test samples |
| `model.ipynb` (also `hunar_lm/kaggle/hunar_qwen_qlora.ipynb`) | Turnkey Kaggle QLoRA training + Base-vs-FT evaluation + GGUF export + Viva Cloudflare Tunnel |

---

## 2. Step-by-Step: Train on Kaggle Free (`GPU T4 x2`)

1. **Upload `model.ipynb` to Kaggle** (no manual dataset upload needed — Cell 3 automatically clones `https://github.com/awaisqarni2/Hunar-ML-Agentic.git` and pulls the latest `main` commit).
   *(Optional fallback: you can also upload `qwen_sft_train.jsonl`, `qwen_sft_val.jsonl`, and `qwen_sft_test.jsonl` as a Kaggle Dataset if you want offline/pinned files.)*
2. **In Notebook Settings:**
   - **Accelerator:** `GPU T4 x2` (Cell 1 pins `CUDA_VISIBLE_DEVICES="0"` for stable QLoRA)
   - **Internet:** `ON` (needed to clone GitHub, download `unsloth/Qwen2.5-3B-Instruct-bnb-4bit`, and launch `cloudflared`; no Hugging Face token needed since Qwen2.5 is Apache-2.0!)
3. **Click Run All** (Cells 1 to 9):
   - Total runtime for `MODEL_SIZE = "3b"` (2 epochs, ~4,700 samples): **~30–45 minutes** (well inside Kaggle's 12-hour session & 30 hrs/week quota).
   - **Save outputs for your FYP thesis/presentation:**
     - `/kaggle/working/hunar_qwen_loss_curve.png`
     - `/kaggle/working/eval_comparison.png` & `eval_comparison.json`
     - `/kaggle/working/hunar_qwen_gguf/unsloth.Q4_K_M.gguf` (download for offline ThinkPad T450 fallback!)

---

## 3. Viva Day Deployment Options

### Option A (Recommended): Free Kaggle GPU + Cloudflare Quick Tunnel
1. Open your trained Kaggle notebook (or load `/kaggle/working/hunar_qwen_lora`) and run **Cell 10**.
2. Cell 10 launches FastAPI (`/v1/chat/completions`, `/v1/models`, `/health`) and `cloudflared` and prints:
   ```text
   HUNAR_QWEN_BASE_URL=https://<random-words>.trycloudflare.com
   ```
3. Paste that line into `backend/.env` and start Django:
   ```powershell
   .\.venv\Scripts\python.exe manage.py runserver
   ```
4. Hunar's backend (`backend/hunar_ml/generator.py` and `backend/agents/qwen_agent_runtime.py`) will now route chat, tool calling, RAG grounding, and roadmap coaching directly through your fine-tuned Qwen model!

### Option B (Offline Fallback): ThinkPad T450 CPU
If internet is unavailable during the viva:
1. Download `unsloth.Q4_K_M.gguf` and `Modelfile` from Kaggle Cell 8.
2. Run locally with **Ollama** (`ollama create hunar-qwen -f Modelfile && ollama serve`) or **llama.cpp** (`llama-server -m unsloth.Q4_K_M.gguf --port 8080 -c 3072`).
3. Set `HUNAR_QWEN_BASE_URL=http://127.0.0.1:8080` (or `http://127.0.0.1:11434` for Ollama).
4. If no model server is running at all, unset `HUNAR_QWEN_BASE_URL` and Hunar automatically falls back to `hunar-ml-v1` with zero errors.
