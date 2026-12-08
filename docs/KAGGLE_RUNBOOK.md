# Hunar V2 — Kaggle QLoRA Training & Evaluation Runbook (`Qwen3-1.7B`)

This runbook lists the exact steps to train **Hunar-Qwen3-1.7B (`MODEL_LABEL = "1.7b"`)** manually on Kaggle using [model.ipynb](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/model.ipynb) synced from `origin/main`.

---

## 1. Before You Upload to Kaggle

- Confirm this repository has been pushed cleanly to GitHub `main` (see the final commit hash reported after Gate G7).
- Do **not** edit `verified_kb_v3.json` or put any Hugging Face / Tavily keys inside notebook cells.

## 2. Kaggle Notebook Setup

1. Open [kaggle.com](https://www.kaggle.com) -> **Create -> New Notebook** -> **File -> Import Notebook** and upload **`model.ipynb`** (ignore `mode-collab.ipynb`).
2. Right sidebar **Session Options**:
   - **Accelerator:** `GPU T4 x2` or `GPU P100`
   - **Internet:** `ON`
   - **Persistence:** Files only (checkpoints also push automatically to Hugging Face every `100` steps)
3. **Add-ons -> Secrets**:
   - Ensure **`HF_FULL_ACCESS`** (a Hugging Face **Write** token) is toggled **ON** for this notebook.

## 3. Configuration Summary (Already Built Into Cell 1–12)

- **Base Model:** `unsloth/Qwen3-1.7B-unsloth-bnb-4bit` (`fp16=True`, `bf16=False`, `enable_thinking=False`, `<think>` stripped)
- **V2 Anti-Overfitting (`L1`, `L6`, `L7`):** `NUM_EPOCHS = 1`, `LEARNING_RATE = 1e-4`, `eval_steps = 100`, `save_steps = 100`, `load_best_model_at_end = True`, `EarlyStoppingCallback(patience=3)`, `padding_free = False`, `NEFTUNE_NOISE_ALPHA = None` (OFF)
- **Dataset Cloned Automatically in Cell 3:** `23,641` V2 English samples (`train=20,168`, `val=1,704`, `test=1,769`), `64` unseen goals (`unseen_goals.json`)

## 4. Run Order & Expected Runtime

1. Click **Run All** (or run Cells `1` through `12` in order).
2. **Expected Runtime on Kaggle T4:**
   - **Cell 5 (Base zero-shot eval on 320 stratified test samples):** ~12–20 min
   - **Cell 6 (1 epoch, `~1,260` optimizer steps at batch `16`, eval every `100` steps + early stopping):** ~2–4 hours (well inside Kaggle's 12h limit; checkpoints save every `100` steps to HF)
   - **Cell 8 (Post-training eval: `320` test + `64` unseen goals @ `1500` tokens + `context_test_report.md`):** ~20–30 min
   - **Cell 9:** Uploads LoRA adapter + tokenizer + reports to **`awais22/hunar-qwen3-1.7b-career-coach-kaggle`** **immediately** BEFORE GGUF export
   - **Cells 10–11:** Exports `Q4_K_M` GGUF via `/tmp` recursive scan (`>= 700 MB` gate) and uploads GGUF + `Modelfile` to Hugging Face
   - **Cell 12:** Standalone HF demo (runs all 6 scenarios with `START_OPTIONAL_TUNNEL = False`)

## 5. What to Send Back After Kaggle Finishes (For Gate G8 Analysis)

After Kaggle completes (check `/kaggle/working/` output files or `viva_reports/` on your HF repo), download/paste or save the output notebook plus these files:
1. `best_checkpoint_summary.json` (best step & `eval_loss` curve)
2. `eval_comparison.json` (baseline vs fine-tuned + `64` unseen goals + `top_failure_reasons` + `truncation_rate`)
3. `context_test_report.md` (12 goals × KB-only / Web-only / KB+Web side-by-side)
4. `finetuned_raw_outputs.jsonl` and `unseen_raw_outputs.jsonl`
5. `hunar_qwen_loss_curve.png` and `eval_comparison.png`
6. Confirmation that `smoke_ok: true` and `Q4_K_M` GGUF size (`>= 700 MB`) uploaded to Hugging Face.
