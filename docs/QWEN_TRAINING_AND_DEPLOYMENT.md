# Hunar-Qwen2.5 Training & Viva Deployment Guide

This guide explains how our custom **Hunar-Qwen2.5-3B** model is prepared, trained on **Kaggle Free Tier (`GPU T4 x2`)**, benchmarked against Base `Qwen2.5-3B`, uploaded to a private Hugging Face repository, and served live during the FYP Viva (or offline via Ollama/GGUF).

---

## 1. ML Artifacts in This Repository

| File | Purpose |
| :--- | :--- |
| [hunar_lm/scraper/web_scraper.py](../hunar_lm/scraper/web_scraper.py) | Polite `robots.txt`-respecting scraper (**114** verified official docs & Wikipedia pages) + HTML/ARIA noise cleaner |
| [hunar_lm/data/scraped_web_knowledge.jsonl](../hunar_lm/data/scraped_web_knowledge.jsonl) | Cleaned scraped documents used by Hybrid RAG and training data |
| [hunar_lm/data/verified_kb_v3.json](../hunar_lm/data/verified_kb_v3.json) | **100** cleaned career roadmaps in 5-level hierarchy (`Goal -> Phase -> Module -> Topic -> Activity`) |
| [hunar_lm/data/qwen_sft_train.jsonl](../hunar_lm/data/qwen_sft_train.jsonl) | **7,124** bilingual multi-task ChatML + `<tool_call>` + NLU + general coding training samples |
| [hunar_lm/data/qwen_sft_val.jsonl](../hunar_lm/data/qwen_sft_val.jsonl) | **628** stratified validation samples |
| [hunar_lm/data/qwen_sft_test.jsonl](../hunar_lm/data/qwen_sft_test.jsonl) | **628** held-out stratified test samples |
| [hunar_lm/data/dataset_stats.json](../hunar_lm/data/dataset_stats.json) | Verified dataset manifest (**8,380** total: **6,148 EN + 2,232 Roman Urdu**, **0** validation errors) |
| [model.ipynb](../model.ipynb) *(also [model.py](../model.py) & [hunar_qwen_qlora.ipynb](../hunar_lm/kaggle/hunar_qwen_qlora.ipynb))* | 11-cell Kaggle notebook: QLoRA training, Base-vs-FT evaluation, `Q4_K_M` GGUF export, private HF upload, and standalone Viva server |

---

## 2. Step-by-Step: Train on Kaggle Free (`GPU T4 x2`)

1. **Upload [model.ipynb](../model.ipynb) to Kaggle** — Cell 3 automatically clones `https://github.com/awaisqarni2/Hunar-ML-Agentic.git` (`main`), so no manual dataset ZIP upload is required.
2. **Notebook Settings:**
   - **Accelerator:** `GPU T4 x2` (Cell 1 pins `CUDA_VISIBLE_DEVICES="0"` for stable Unsloth QLoRA).
   - **Internet:** `ON` (needed to clone GitHub, download `unsloth/Qwen2.5-3B-Instruct-bnb-4bit`, upload to Hugging Face, and start `cloudflared`).
3. **Set Your Hugging Face Write Token in Cell 10 & Cell 11:**
   - Because Kaggle's *"Save & Run All (Commit)"* sometimes skips Kaggle Secrets, Cell 10 and Cell 11 put `hf_token = "enter_your_token_here"` right at the top (falling back to `HF_TOKEN_DIRECT` / Kaggle Secrets `HF_FULL_ACCESS` / `HF_WRITE_TOKEN` / `HF_TOKEN` if unchanged).
   - Replace `"enter_your_token_here"` with your token inside your **private Kaggle notebook** before committing, and **never commit a real `hf_...` token back to GitHub**.
4. **Verified Training Outcome (`model_kaggle_output.ipynb`):**
   - Total training time on Tesla T4 (`287` steps, 1 epoch, batch size `2 x 8 = 16`): **`48m 38s`**
   - Training loss: `0.017658` → `0.006823` → **`0.006182`**
   - Validation loss: `0.027171` → `0.017783` → **`0.016545`**
   - Base vs. Fine-Tuned benchmark (56 stratified test samples): **all 7 metrics = `1.000`** (`tool_call_accuracy`, `json_schema_validity`, `zero_hallucinated_url_rate`, `profile_personalization_rate`, `roadmap_completeness_rate`, `mastery_adaptation_rate`, `roman_urdu_match_rate`).
   - Cell 10 uploads LoRA weights, `Qwen2.5-3B-Instruct.Q4_K_M.gguf`, `Modelfile`, `loss_curve.png`, and `benchmark_comparison.png` to your private repo (`awais22/hunar-qwen2.5-3b-career-coach`).

---

## 3. Viva Day Deployment Options

### Option A (Recommended): Standalone Kaggle GPU + Cloudflare Quick Tunnel (Run ONLY Cell 11!)
1. Open [model.ipynb](../model.ipynb) in a fresh Kaggle GPU session (`GPU T4 x2`, `Internet: ON`).
2. Paste your HF token into Cell 11 (`hf_token`), then **run ONLY Cell 11** (skips all training!).
3. Cell 11 downloads your fine-tuned model from your private HF repo, launches the OpenAI-compatible FastAPI server (`/v1/chat/completions`, `/v1/models`, `/health`), opens a `cloudflared` tunnel, and prints:
   ```text
   HUNAR_QWEN_BASE_URL=https://<random-words>.trycloudflare.com
   ```
4. Paste that line into `backend/.env` (Django loads `backend/.env` automatically via `config/settings.py`):
   ```powershell
   Set-Location backend
   .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
   ```
5. Check the green **Hunar-Qwen2.5-3B (Kaggle GPU)** badge on the React Dashboard (powered by `GET /api/v1/system/model-status/`).

### Option B (Offline Fallback): Local GGUF via Ollama / `llama.cpp`
If internet or Kaggle is unavailable during the viva:
1. Download `Qwen2.5-3B-Instruct.Q4_K_M.gguf` and `Modelfile` from your private HF repo (`awais22/hunar-qwen2.5-3b-career-coach`).
2. Serve locally with Ollama or `llama-server`:
   ```powershell
   ollama create hunar-qwen -f Modelfile
   ollama serve
   ```
   *(Or `llama-server -m Qwen2.5-3B-Instruct.Q4_K_M.gguf --port 8080 -c 3072`)*
3. Set `HUNAR_QWEN_BASE_URL=http://127.0.0.1:11434` (or `:8080`) in `backend/.env`.
4. If no model server is reachable at all, Django automatically falls back to **Local HunarML + Hybrid RAG** with zero crashes.
