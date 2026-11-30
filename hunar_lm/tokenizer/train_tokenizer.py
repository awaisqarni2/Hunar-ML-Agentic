"""Train Hunar's own small BPE tokenizer.

This is a teaching-size BPE trainer: it learns merges from our corpus
only. The Kaggle notebook can train the full 16k vocab; tests use a
tiny vocab so they stay fast.
"""
import json
import re
from collections import Counter
from pathlib import Path

SPECIAL_TOKENS = ["<|system|>", "<|user|>", "<|assistant|>", "<|context|>",
                  "<|tool_call|>", "<|tool_result|>", "<|end|>", "<|pad|>",
                  "<|lang:en|>", "<|lang:ur_rom|>", "<|lang:ur|>"]
_WORD_RE = re.compile(r"\S+")


def _words(text):
    return _WORD_RE.findall(text.lower())


def train_bpe(texts, vocab_size=512):
    """Learn BPE merges from texts and return a JSON-safe tokenizer dict."""
    word_counts = Counter()
    for text in texts:
        word_counts.update(_words(text))
    splits = {word: list(word) + ["</w>"] for word in word_counts}
    merges = []
    vocab = set(SPECIAL_TOKENS)
    for parts in splits.values():
        vocab.update(parts)
    while len(vocab) < vocab_size:
        pairs = Counter()
        for word, parts in splits.items():
            for pair in zip(parts, parts[1:]):
                pairs[pair] += word_counts[word]
        if not pairs:
            break
        best = max(pairs, key=pairs.get)
        merges.append(best)
        vocab.add("".join(best))
        for word, parts in list(splits.items()):
            merged, i = [], 0
            while i < len(parts):
                if i < len(parts) - 1 and (parts[i], parts[i + 1]) == best:
                    merged.append("".join(best)); i += 2
                else:
                    merged.append(parts[i]); i += 1
            splits[word] = merged
    return {"vocab": sorted(vocab), "merges": [list(pair) for pair in merges],
            "special_tokens": SPECIAL_TOKENS}


def encode(text, tokenizer):
    """Encode text by applying merges word by word; unknown chars stay chars."""
    merges = [tuple(pair) for pair in tokenizer.get("merges", [])]
    ids = {token: i for i, token in enumerate(tokenizer["vocab"])}
    out = []
    for word in _words(text):
        parts = list(word) + ["</w>"]
        for pair in merges:
            merged, i = [], 0
            while i < len(parts):
                if i < len(parts) - 1 and (parts[i], parts[i + 1]) == pair:
                    merged.append("".join(pair)); i += 2
                else:
                    merged.append(parts[i]); i += 1
            parts = merged
        out.extend(ids.get(part, ids.get("<|pad|>", 0)) for part in parts)
    return out


def save_tokenizer(tokenizer, path):
    Path(path).write_text(json.dumps(tokenizer, ensure_ascii=False, indent=2), encoding="utf-8")


def fertility(texts, tokenizer):
    """Average tokens per word; Roman Urdu should stay <= 2.2."""
    words = tokens = 0
    for text in texts or []:
        words += max(1, len(_words(text)))
        tokens += len(encode(text, tokenizer))
    return round(tokens / words, 4) if words else 0.0


BYTE_BPE_VOCAB = 16384
FERTILITY_TARGETS = {"en": 1.35, "ur_rom": 1.6}


def train_byte_bpe(texts, vocab_size=BYTE_BPE_VOCAB, path=None):
    """Train the real byte-level BPE tokenizer on Kaggle.

    Byte-level BPE can encode any byte, so misspelled Roman Urdu never
    becomes an unknown token. The pre-tokenizer matches the GPT-2 style
    that llama.cpp understands; no lowercase normalizer is used.
    """
    try:
        from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
    except ImportError as exc:
        raise RuntimeError("Install tokenizers on Kaggle to train byte-BPE") from exc
    tokenizer = Tokenizer(models.BPE())
    tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=True)
    tokenizer.decoder = decoders.ByteLevel()
    trainer = trainers.BpeTrainer(
        vocab_size=int(vocab_size), special_tokens=SPECIAL_TOKENS,
        initial_alphabet=pre_tokenizers.ByteLevel.alphabet(), show_progress=False)
    tokenizer.train_from_iterator((str(text) for text in texts or []), trainer=trainer)
    if path:
        tokenizer.save(str(path))
    return tokenizer


def byte_bpe_encode(tokenizer, text):
    """Encode with a trained byte-BPE tokenizer object."""
    return tokenizer.encode(str(text or ""), add_special_tokens=False).ids


def byte_bpe_fertility(texts, tokenizer):
    """Tokens per word for a byte-BPE tokenizer."""
    words = tokens = 0
    for text in texts or []:
        words += max(1, len(str(text).split()))
        tokens += len(byte_bpe_encode(tokenizer, text))
    return round(tokens / words, 4) if words else 0.0
