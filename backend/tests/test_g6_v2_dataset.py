"""Gate G6 tests: V2 dataset (20-35k samples), 9 task types, prompt registry parity, evidence alignment, noise, MinHash."""

from __future__ import annotations

import json
from pathlib import Path
import random

from hunar_lm.data.build_qwen_dataset import (
    STATS_JSON,
    TEST_JSONL,
    TRAIN_JSONL,
    VAL_JSONL,
    validate_dataset,
)
from hunar_lm.data.split_guard import dedupe_intra_split_minhash
from hunar_lm.data.v2_builders import align_items_to_context, augment_raw_results
from hunar_lm.prompts import assert_prompt_matches_registry, get_prompt

ROOT = Path(__file__).resolve().parents[2]


def test_g6_evidence_alignment_noise_augmentation_and_intra_train_minhash():
    chunks = [
        {"id": "c1", "title": "FastAPI Docs", "text": "Pydantic BaseModel validates JSON request payloads and dependency injection."},
        {"id": "c2", "title": "Pytest Guide", "text": "Write API integration tests using TestClient and fixtures."},
    ]
    items = [
        {"title": "Pydantic Request Validation", "details": "Validate JSON payloads with BaseModel"},
        {"title": "Quantum Lattice Surgery Hardware", "details": "Cryogenic microwave qubit calibration"},
    ]
    kept, dropped = align_items_to_context(items, chunks, min_overlap=0.2)
    assert len(kept) == 1 and kept[0]["title"] == "Pydantic Request Validation"
    assert kept[0]["source_chunk_ids"] == ["c1"]
    assert len(dropped) == 1 and dropped[0]["title"] == "Quantum Lattice Surgery Hardware"

    rng = random.Random(7)
    raw = [
        {"title": "Guide A", "url": "https://a.test", "content": "FastAPI async routing tutorial " * 12, "score": 0.9},
        {"title": "Guide B", "url": "https://b.test", "content": "Dependency injection with Depends " * 10, "score": 0.8},
    ]
    distractors = [{"title": "Dist", "url": "https://d.test", "content": "Gardening soil pH chart " * 8, "score": 0.3}]
    noisy = augment_raw_results(raw, distractors, rng, min_results=1, max_results=6)
    assert 1 <= len(noisy) <= 6

    dup_rows = [
        {"task_type": "clarify", "messages": [{"role": "user", "content": "Explain Python list comprehensions, set intersections, tuple unpacking, context managers, generators, exception handling, and mutable dictionary key lookups with crisp production code examples for beginners."}]},
        {"task_type": "clarify", "messages": [{"role": "user", "content": "Explain Python list comprehensions, set intersections, tuple unpacking, context managers, generators, exception handling, and mutable dictionary key lookups with crisp production code examples for beginners."}]},
        {"task_type": "clarify", "messages": [{"role": "user", "content": "Explain Python list comprehensions, set intersections, tuple unpacking, context managers, generators, exception handling, and mutable dictionary key lookups with clear production code examples for beginners."}]},
    ]
    deduped, rep = dedupe_intra_split_minhash(dup_rows, threshold=0.75)
    assert len(deduped) == 1
    assert rep["exact_dropped"] == 1
    assert rep["minhash_dropped"] == 1


def test_g6_v2_dataset_scale_9_tasks_abstention_leakage_and_prompt_registry_equality():
    stats = json.loads(STATS_JSON.read_text(encoding="utf-8"))
    total = stats["total_samples"]
    assert 20000 <= total <= 35000, f"Expected 20k-35k V2 samples, got {total}"
    assert stats["validation"]["error_count"] == 0
    assert stats["leakage_check"]["passed"] is True
    assert stats["language_counts"] == {"en": total}
    assert stats["v2_summary"]["prompt_registry_verified"] is True
    assert stats["v2_summary"]["general_qa_abstention_pct"] >= 20.0
    assert stats["gate5_summary"]["rag_abstention_pct"] >= 20.0
    assert "intra_train_dedupe" in stats["dedupe_report"]

    task_counts = stats["task_counts"]
    required_tasks = (
        "clarify",
        "intent_and_tool_plan",
        "general_qa",
        "outline_brief",
        "module_overview",
        "module_topics",
        "topic_teach",
        "topic_mcq",
        "topic_reexplain",
        "coaching_chat",
        "today_and_progress",
        "passage_qa_general",
    )
    for t in required_tasks:
        assert task_counts.get(t, 0) > 0, f"Missing V2 task_type in dataset: {t}"

    core = get_prompt("core", compact=True)
    for split_path in (TRAIN_JSONL, VAL_JSONL, TEST_JSONL):
        assert split_path.exists()
        rows = [json.loads(line) for line in split_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        # Verify prompt registry exact match on every sample in val/test and stratified slice of train
        check_rows = rows if split_path != TRAIN_JSONL else rows[::5]
        for row in check_rows:
            assert row["messages"][0]["role"] == "system"
            assert row["messages"][0]["content"] == core
            assert_prompt_matches_registry(row["messages"][0]["content"], row["task_type"])

    val_rows = [json.loads(line) for line in VAL_JSONL.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert validate_dataset(val_rows, check_prompt_registry=True)["error_count"] == 0

    runbook = ROOT / "docs" / "KAGGLE_RUNBOOK.md"
    dataset_doc = ROOT / "docs" / "DATASET.md"
    assert runbook.exists() and "HF_FULL_ACCESS" in runbook.read_text(encoding="utf-8")
    dataset_text = dataset_doc.read_text(encoding="utf-8")
    assert f"{total:,}" in dataset_text or str(total) in dataset_text
