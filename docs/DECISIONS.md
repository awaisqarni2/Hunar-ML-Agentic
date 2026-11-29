# Hunar master-spec decisions

Status: confirmed by the user on 29 Nov 2026. This file records build decisions for the from-scratch Hunar-LM direction. It does not replace the SRS; SRS changes stay mistakes-first and are applied only after verification and user instruction.

## Decisions

1. Extend the existing Django/React system. Do not rewrite Hunar from scratch.
2. No external AI APIs at runtime or for data generation. Public human-written datasets and team scraping are allowed. Gemini/Groq/Tavily paths stay behind a feature flag, default OFF.
3. Hunar-LM is trained from random weights with our tokenizer. No fine-tuning of pretrained weights.
4. The model is the voice and router. Python owns retrieval, ranking, URLs, numbers, ordering, scheduling, validation, forecasting, and language detection.
5. The model never writes URLs, video titles, or numbers. It uses placeholders such as [[video:<id>]], [[doc:<id>]], and [[stat:<name>]]; Python substitutes verified values and strips unverified URLs.
6. Task status stays Pending / Done / Dismissed, preserving the settled Hunar SRS rule. The master-spec word "skipped" is treated as dismissed/carry-over behaviour unless the user explicitly overrides this decision.
7. Demo inference target is a ThinkPad T450 CPU machine. Speed targets must be measured, never assumed: first token under 1.5s for a 300-token prompt, at least 20 tokens/s, full offline roadmap under 60s of model time, model process under 600 MB RAM.
8. If the model server is down or output fails validation, Hunar falls back to the proven local path. The app must never break because the transformer is unavailable.
