# Gemma QLoRA guide

Sir approved the Gemma path on 2026-11-30. Hunar still runs locally
with no external AI APIs; Gemma is trained on Kaggle, then served as a
local model.

## Beginner map

Run **1 notebook**: `hunar_lm/kaggle/gemma_qlora.ipynb`.

- Cell 1 builds the Hunar roadmap dataset and SFT samples.
- Cell 2 installs training libraries.
- Cell 3 loads Gemma 2B in 4-bit on one visible GPU.
- Cell 4 adds QLoRA adapters.
- Cell 5 checks token lengths and trains with `max_length=2048`.
- Cell 6 saves the adapter and tests one roadmap answer with Hunar KB
  context, invented-link count, and garbled-token check.
- Cell 7 merges the adapter into Gemma.
- Cell 8 exports `/kaggle/working/hunar-gemma-q8.gguf`.
- Cell 9 optionally exports Q4_K_M for the T450.

The `.py` files run automatically inside the notebook. Done state:
Cell 6 prints a clean roadmap answer and
`/kaggle/working/hunar-gemma-q8.gguf` exists.

## Before Cell 3

Accept the Gemma licence on Hugging Face, then add a Kaggle secret
named `HF_TOKEN`. Without that secret, Cell 3 cannot download Gemma.

## Data

- `hunar_lm/data/gemma_roadmap_dataset.jsonl`: Dataset v2 with 100
  roadmaps, 4–5 phases each, complete module topic lists, projects,
  assessments, and stricter video/doc relevance.
- `hunar_lm/data/gemma_sft_samples.jsonl`: 989 aligned chat samples.
  Roadmap, phase, module, JSON, Roman Urdu, and abstention answers use
  only modules and links present in their context.

## Honest limits

The first Kaggle run completed but Cell 6 was garbled, so it is only
pipeline proof. The fixed notebook still needs a clean Kaggle rerun,
GGUF export, and T450 benchmark before it is the final viva model.
Hunar's Python planner, retrieval, and validators still own roadmap
truth at runtime.
