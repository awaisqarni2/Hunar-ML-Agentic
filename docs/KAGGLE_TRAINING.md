# Kaggle training

Confirmed plan: build the 125M offline model in two notebooks.

1. Open Kaggle, create a notebook, select GPU T4 x2 or P100, and turn Internet on.
2. Run `hunar_lm/kaggle/pretrain.ipynb` top to bottom in smoke mode first.
3. For the real run, add human-written corpus files under `/kaggle/input` as `.txt` or `.jsonl`. Use plain FineWeb/Wikipedia for English, CC-100 `ur_rom` plus transliterated Urdu Wikipedia for Roman Urdu, a permissive technical slice, and Hunar KB documents at most 2% of the mix. Do not use AI-generated or distilled datasets.
4. Check tokenizer fertility: English target <= 1.35, Roman Urdu target <= 1.6.
5. Keep `RUN_MAIN = False` for the 70M smoke run. Set it to `True` only for the long `main_125m` run.
6. Checkpoints save under `/kaggle/working/hunar-checkpoints-125m` and resume from the latest checkpoint.
7. Run `hunar_lm/kaggle/sft.ipynb` after pretraining. It builds 8k+ bilingual SFT samples from the 100-roadmap KB.
8. Convert the SFT HF folder to GGUF Q8_0, then measure first-token latency, tokens/s, RAM, and roadmap build time on the T450 before claiming numbers.
