# Gemma QLoRA guide

Sir approved the Gemma path on 2026-11-30. Hunar still runs locally
with no external AI APIs; Gemma is trained on Kaggle, then served as a
local model.

## Beginner map

Run **1 notebook**: `hunar_lm/kaggle/gemma_qlora.ipynb`.

- Cell 1 builds the Hunar roadmap dataset and SFT samples.
- Cell 2 installs training libraries.
- Cell 3 loads Gemma 2B in 4-bit.
- Cell 4 adds QLoRA adapters.
- Cell 5 trains on Hunar roadmap samples.
- Cell 6 saves the adapter and tests one roadmap answer.

The `.py` files run automatically inside the notebook. Done state:
`/kaggle/working/hunar-gemma-qlora` exists and Cell 6 prints a roadmap
answer.

## Before Cell 3

Accept the Gemma licence on Hugging Face, then add a Kaggle secret
named `HF_TOKEN`. Without that secret, Cell 3 cannot download Gemma.

## Data

- `hunar_lm/data/gemma_roadmap_dataset.jsonl`: 100 roadmap entries with
  goal, phase, module, and topic descriptions plus video/doc links.
- `hunar_lm/data/gemma_sft_samples.jsonl`: 400 chat samples. Selected
  resources are placed in context so the model learns to copy verified
  links instead of inventing them.

## Honest limits

QLoRA training, GGUF export, and T450 speed are not proven until the
Kaggle run and laptop benchmark are done. Hunar's Python planner,
retrieval, and validators still own roadmap truth at runtime.
