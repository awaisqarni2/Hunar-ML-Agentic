# Hunar-LM Data

Sources and licenses are recorded in `docs/DATASET.md`. No external AI API is used for data generation.

- **Current Model Target:** English-only `unsloth/Qwen3-1.7B` (`LANG_ROMAN_URDU=false`, Decision 11–12).
- **Leakage Guard (F1):** `hunar_lm/data/split_guard.py` enforces a strict by-roadmap `train/val/test` split (`78/10/12` roadmaps, holding out the entire `Cybersecurity` domain from `train` and `val`), isolates held-out KB/doc chunks from the training retrieval pool, and applies exact + MinHash near-duplicate prompt deduplication (`Jaccard >= 0.85`).
- Stale Gemma 2B and legacy 125M JSONL dumps are archived in `archive/`.
