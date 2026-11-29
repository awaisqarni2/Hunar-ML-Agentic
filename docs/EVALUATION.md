# Evaluation

Measured locally on 2026-11-29 from the current code. Unmeasured model
numbers are marked pending; they must not be claimed until Kaggle and
T450 runs exist.

## KB coverage (measured)

- Roles: 42
- Modules: 401
- Topics: 1517
- Average modules per role: 9.55
- Roman Urdu topic titles different from English: 0.0%
- Roman Urdu fallback fields awaiting review: 443

## Pending real measurements

- Hunar-LM held-out perplexity, schema-valid rate, groundedness,
  refusal-when-unknown, and tool-call accuracy: pending Kaggle SFT.
- Roman Urdu native eval set and human fluency ratings: pending team
  review.
- Video precision@1 / any-good@3 on hand-labelled topics: pending
  labelled set.
- T450 first-token latency, tokens/s for Q8 vs Q4, RAM, and roadmap
  build time: pending target-laptop run.

## Local metric helpers

`hunar_lm/model/eval.py` computes schema-valid rate, invented-URL
rate, placeholder correctness, and KB coverage from real inputs.
