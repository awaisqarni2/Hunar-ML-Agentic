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
