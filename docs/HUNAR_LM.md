# Hunar-LM

Hunar-LM is trained from random weights with Hunar's own byte-BPE tokenizer. It is the voice and router, not the encyclopedia: Python retrieves evidence, verifies links, computes numbers, orders roadmap structure, and validates every JSON output.

Confirmed build: `main_125m` is a 16-layer Llama-style model with hidden size 768, 16k byte-BPE vocab, context 1024, tied embeddings, and about 113M parameters. `fallback_70m` is the smoke-test fallback. The target is 1.8-2.5B unique pretraining tokens, 8k+ bilingual SFT samples, and Q8_0 GGUF for llama.cpp.

Local status: code, 100-roadmap KB, planner, SFT generation, notebooks, and tests are in place. Full pretraining/SFT runs on Kaggle; GGUF export and T450 speed numbers must be measured on the target laptop before they are claimed.
