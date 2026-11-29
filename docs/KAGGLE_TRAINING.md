# Kaggle training

1. Open Kaggle, create a notebook, select GPU T4.
2. Upload `hunar_lm/kaggle/pretrain.ipynb` and run cells top to bottom.
3. For a real corpus, add a Kaggle dataset with `.txt` or `.jsonl` files under `/kaggle/input`. Without it, the notebook uses KB texts only for smoke testing.
4. Check tokenizer fertility. If Roman Urdu fertility is above 2.2, retrain tokenizer with vocab 24000.
5. Run toy smoke first (100 steps). Then set tokenizer vocab to 16384 and run the mini pretraining line.
6. Checkpoints save in `/kaggle/working/hunar-checkpoints` every 20 minutes and resume automatically.
7. Run `hunar_lm/kaggle/sft.ipynb` after pretraining.
8. Download the checkpoint, convert to GGUF with llama.cpp, and measure speed/RAM on the T450 before claiming numbers.
