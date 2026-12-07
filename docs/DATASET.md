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
