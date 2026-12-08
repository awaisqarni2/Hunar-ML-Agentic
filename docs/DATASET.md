# Dataset rules

Allowed: public human-written datasets with recorded licenses, official docs, team scraping that respects robots.txt and site terms, Hunar KB text, and team-written templates.

Not allowed: external AI APIs for runtime or data generation, distilled ChatGPT/Claude output, private user chat text, secrets, PINs, or keys.

Every source added to training must record source name, license, URL or origin, fetch date, and cleaning steps.

## Confirmed 125M corpus

- English: plain FineWeb (ODC-By) and English Wikipedia (CC BY-SA). FineWeb-Edu is excluded because its filter used AI annotations.
- Roman Urdu: CC-100 `ur_rom` after cleaning, Urdu Wikipedia transliterated with the team lexicon/rules, and the Apache-2.0 Roman Urdu sentiment corpus as a small fluency slice.
- Technical: permissive-only Stack slice (MIT/Apache/BSD files only), about 10% of the mix.
- Roadmaps: Hunar KB documents at most 2% of pretraining tokens. The 100 roadmaps are team-written from O*NET/ESCO skill names, official curricula, and job-post skill facts. roadmap.sh is structure inspiration and links only.
- SFT: Hunar KB task variants plus human Dolly-15k and OASST1 English subsets. Alpaca, Self-Instruct, ShareGPT, and synthetic textbook sets are excluded.

## Hunar-Qwen3-1.7B English-Only SFT Split & Anti-Leakage Rules (2026-12-07, F1/F3)

- **Scope:** English-only v1 (`LANG_ROMAN_URDU=false`) over the Top 100 Skills KB (`hunar_lm/data/verified_kb_v3.json`, `version: 4.0`) + robots-respecting web/Wikipedia scrapes (`hunar_lm/data/scraped_web_knowledge.jsonl`, `144` verified docs).
- **Strict By-Roadmap Split:** `78` train / `10` val / `12` test held-out roadmaps (including the entire `Cybersecurity` category plus held-out tracks across Engineering, AI/MLOps, Product, Supply Chain, SEO, Enterprise Sales, Public Speaking, and UX Design).
- **Retrieval Isolation:** Train samples use ONLY `train` roadmaps and non-held-out docs; zero held-out KB text or held-out docs appear in the train pool.
- **Exact & MinHash Prompt Deduplication:** Cross-split exact duplicates and MinHash/Jaccard (`>= 0.85`) near-duplicate user prompts are removed (`val` against `train`; `test` against `train` + `val`).
- **Hard Build Gate:** `build_qwen_dataset.py` fails immediately if `assert_no_leakage` finds any track overlap, held-out KB leakage, exact overlap, or MinHash near-duplicate overlap. Per-split task counts and leakage counts are saved to `hunar_lm/data/dataset_stats.json`.

## Hunar V2 Unstructured-Context SFT Release (2026-12-08, Gate G6)

- **Total Validated Samples:** `24,049` English-only (`en: 24,049`, `ur_rom: 0`, `general_mentor_coding: 752`), split strictly by roadmap (`train: 20,532`, `val: 1,704`, `test: 1,813` across `147` unique tracks including `12` held-out test tracks and `10` held-out val tracks).
- **Web & Scraped Corpus Sources:** `169` split-isolated records in `hunar_lm/data/tavily_corpus/raw_corpus.jsonl` (`144` existing Wikipedia/technical doc scrapes `CC BY-SA`/permissive + `18` `ddgs` search snippets + `7` empty queries) covering `45` roadmaps and `213` unique URLs. Tavily's LLM-generated `answer` field is NEVER requested (`include_answer=False`) or stored.
- **Train/Serve Parity Guarantees:** Every sample uses `get_prompt("core", compact=True)` from `hunar_lm/prompts/registry.py` (`prompt_registry_verified: true`) and noisy `[ctx:c1]..[ctx:cN]` context packs formatted through `hunar_lm.rag.context_pack.build_context_pack`.
- **Anti-Overfitting & Grounding (`v2_builders.py`):** Evidence alignment filter (`align_items_to_context`), web boilerplate/truncation/distractor noise augmentation (`augment_raw_results`), `~30%` unseen simulation, `42.11%` `general_qa` abstention, `27.27%` `rag_abstention`, and offline fallback sequences.
- **Deduplication & Token Bounds:** Intra-train MinHash + exact deduplication (`24,470` -> `21,149` before cross-split pass: `3,059` exact, `262` near-dup) followed by cross-split exact & MinHash (`0.85`). Estimated token range: `min=339`, `median=783`, `p95=1,456`, `p99=1,601`, `max=1,807` (real Qwen3 tokenizer overflow check runs in Kaggle Cell 5).
- **Generalization Passage Set (`passage_qa_general`):** `90` post-dedup team-authored technical/QA grounding & abstention examples covering BM25, PostgreSQL B-tree/GIN, HTTP idempotency, TLS 1.3, Git, Docker, CAP, OAuth PKCE, Parquet, CORS, SQLite WAL, A/B testing, WCAG 2.2, and out-of-scope abstention (`100%` self-written, zero external LLM distillation).

