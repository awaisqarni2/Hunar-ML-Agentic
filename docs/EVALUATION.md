# Evaluation

Measured locally on 2026-11-29 from the current code. Unmeasured model
numbers are marked pending; they must not be claimed until Kaggle and
T450 runs exist.

## KB coverage (measured)

- Roles: 100
- Modules: 1184
- Topics: 4156
- Average modules per role: 11.84
- Roman Urdu topic titles different from English: 66.99%
- Roman Urdu fallback fields awaiting review: 1284
- Stored video links in KB: 6669
- Modules with at least one video: 79.14%
- Topics with at least one video: 77.79%
- SFT roadmap samples generated locally: 8344 valid, 0 rejected

## Pending real measurements

- Hunar-LM held-out perplexity by language, schema-valid rate,
  groundedness, refusal-when-unknown, and tool-call accuracy: pending
  Kaggle SFT.
- Roadmap module precision/recall/F1 against gold profiles: pending
  gold set; helpers exist in `hunar_lm/model/eval.py`.
- Invented-resource rate with `[RES:id]` placeholders: pending model
  outputs; planner substitution strips unknown resources by design.
- Roman Urdu native eval set and human fluency ratings: pending team
  review.
- Video precision@1 / any-good@3 on hand-labelled topics: pending
  labelled set.
- T450 first-token latency, tokens/s for Q8 vs Q4, RAM, and roadmap
  build time: pending target-laptop run.

## Local metric helpers

`hunar_lm/model/eval.py` computes schema-valid rate, invented-URL
rate, invented-resource rate, placeholder correctness, module
precision/recall/F1, language consistency, and KB coverage.
