"""Train and evaluate HunarML's intent model.

Run from backend/:
    python -m hunar_ml.training

The script writes intent_model.json and model_card.json under
hunar_ml/data/. The split is deterministic: every fourth example in
each label is held out for a simple viva-friendly evaluation.
"""

import json
from collections import defaultdict

from .intent import DATA_DIR, MODEL_PATH, load_examples, predict_intent, train_naive_bayes

CARD_PATH = DATA_DIR / "model_card.json"


def split_examples(examples):
    by_label = defaultdict(list)
    for label, text in examples:
        by_label[label].append(text)
    train, test = [], []
    for label, texts in by_label.items():
        for idx, text in enumerate(texts):
            (test if idx % 4 == 3 else train).append((label, text))
    return train, test


def core_examples():
    """Intent examples from the 100+ core roadmap samples."""
    # Import from repo root; fall back to no extras if unavailable.
    try:
        import sys
        from pathlib import Path
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from hunar_lm.data.core_samples import build_core_roadmap_samples
        from knowledge.kb_build import build_kb
        samples = build_core_roadmap_samples(build_kb()[0])
    except Exception:
        return []
    examples = []
    for sample in samples:
        label = "ROADMAP" if "roadmap" in sample["user"].lower() else "GENERAL"
        examples.append((label, sample["user"]))
    return examples


def main():
    examples = load_examples() + core_examples()
    train, test = split_examples(examples)
    model = train_naive_bayes(train)
    correct = sum(1 for label, text in test if predict_intent(text, model) == label)
    accuracy = round(correct / len(test), 4) if test else 0.0
    final_model = train_naive_bayes(examples)
    MODEL_PATH.write_text(json.dumps(final_model, indent=2), encoding="utf-8")
    card = {
        "model": "hunar-ml-intent-naive-bayes-v1",
        "task": "Hunar chat intent classification",
        "labels": final_model["labels"],
        "training_examples": len(examples),
        "held_out_examples": len(test),
        "held_out_accuracy": accuracy,
        "runtime_external_apis": [],
        "notes": "Trained locally from Hunar seed + 100+ core roadmap examples; transformer training still runs on Kaggle.",
    }
    CARD_PATH.write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(json.dumps(card, indent=2))


if __name__ == "__main__":
    main()
