"""Kaggle training-loop tests that run without torch."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_lm.data.build_pretrain_corpus import kb_texts
from hunar_lm.model.train_pretrain import make_batches, pack_sequences
from hunar_lm.model.train_sft import assistant_only_labels, format_sft_text, sft_rows
from hunar_lm.tokenizer.train_tokenizer import fertility, train_bpe
from knowledge.kb_build import build_kb


def test_packing_batches_and_resume_position():
    rows = pack_sequences(list(range(20)), 5)
    assert rows == [list(range(i, i + 5)) for i in range(0, 20, 5)]
    step, batch = next(make_batches(rows, 2, start_step=3))
    assert step == 3 and batch[0] == rows[2]


def test_sft_masks_non_assistant_tokens():
    assert assistant_only_labels([1, 2, 3], 2) == [-100, -100, 3]
    sample = {"language_tag": "<|lang:en|>", "system": "s", "user": "u", "assistant": "a", "topic": "t"}
    assert "<|assistant|>a" in format_sft_text(sample)
    assert sft_rows([sample], lambda text: [1, 2, 3, 4])


def test_tokenizer_fertility_and_kb_texts():
    tokenizer = train_bpe(["python loops seekhna hai"], vocab_size=80)
    assert fertility(["python loops"], tokenizer) > 0
    assert kb_texts(build_kb()[0])


def test_kaggle_notebooks_are_real_not_scaffolds():
    for name in ("pretrain.ipynb", "sft.ipynb"):
        notebook = json.loads((ROOT / "hunar_lm/kaggle" / name).read_text())
        text = json.dumps(notebook)
        assert "training notebook scaffold" not in text
        assert "train_" in text
