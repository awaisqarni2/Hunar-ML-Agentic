"""Gate 2 verification tests: F1 by-roadmap split & leakage gate, F3 English eval, F6 archive hygiene."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_lm.data.build_qwen_dataset import STATS_JSON, TEST_JSONL, TRAIN_JSONL, VAL_JSONL
from hunar_lm.data.split_guard import (
    HELD_OUT_TEST_TRACKS,
    assert_no_leakage,
    dedupe_splits_exact_and_minhash,
    extract_held_out_kb_fingerprints,
)
from hunar_lm.eval.eval_hunar_qwen import evaluate_predictions


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_gate2_zero_leakage_on_written_splits():
    stats = json.loads(STATS_JSON.read_text(encoding="utf-8"))
    lc = stats["leakage_check"]
    assert lc["passed"] is True
    assert lc["held_out_test_track_count"] >= 10
    assert lc["track_overlap_train_test"] == 0
    assert lc["track_overlap_val_test"] == 0
    assert lc["exact_prompt_overlap_train_test"] == 0
    assert lc["exact_prompt_overlap_train_val"] == 0
    assert lc["near_dup_prompt_overlap_train_test"] == 0
    assert lc["held_out_kb_in_train_pool"] == 0
    assert "per_split_task_counts" in stats
    assert set(stats["per_split_task_counts"]) == {"train", "val", "test"}

    tr = _load_jsonl(TRAIN_JSONL)
    va = _load_jsonl(VAL_JSONL)
    te = _load_jsonl(TEST_JSONL)

    kb = json.loads((ROOT / "hunar_lm" / "data" / "verified_kb_v3.json").read_text(encoding="utf-8"))
    held_rms = [r for r in kb["roadmaps"] if r["id"] in set(HELD_OUT_TEST_TRACKS)]
    fps = extract_held_out_kb_fingerprints(held_rms)
    assert len(fps) >= 20

    live_check = assert_no_leakage(
        tr,
        va,
        te,
        held_out_test_tracks=HELD_OUT_TEST_TRACKS,
        held_out_kb_fingerprints=fps,
        minhash_threshold=0.85,
    )
    assert live_check["passed"] is True


def test_gate2_leakage_guard_catches_all_leak_modes():
    sample_a = {
        "task_type": "rag_qa",
        "language": "en",
        "track": "python_developer",
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "Explain Python list comprehensions, set intersections, tuple unpacking, context managers, generators, exception handling, and mutable dictionary key lookups with crisp production code examples for beginners."},
            {"role": "assistant", "content": "List comprehensions build new lists concisely."},
        ],
    }
    sample_test = {
        "task_type": "rag_qa",
        "language": "en",
        "track": "cyber_security",
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "Explain OWASP broken access control and IDOR checks with server validation examples."},
            {"role": "assistant", "content": "Always verify object ownership server side."},
        ],
    }

    # 1. Held-out track leaked into train
    leaked_track_row = copy.deepcopy(sample_test)
    with pytest.raises(ValueError, match="Leakage gate FAILED"):
        assert_no_leakage([sample_a, leaked_track_row], [], [sample_test], held_out_test_tracks={"cyber_security"})

    # 2. Exact prompt duplicate across train & test
    exact_dup_test = copy.deepcopy(sample_a)
    exact_dup_test["track"] = "rust_programmer"
    with pytest.raises(ValueError, match="Leakage gate FAILED"):
        assert_no_leakage([sample_a], [], [exact_dup_test], held_out_test_tracks={"rust_programmer"})

    # 3. Near-duplicate MinHash prompt (1 word tweaked) across train & test
    near_dup_test = copy.deepcopy(sample_a)
    near_dup_test["track"] = "rust_programmer"
    near_dup_test["messages"][1]["content"] = (
        "Explain Python list comprehensions, set intersections, tuple unpacking, context managers, generators, exception handling, and mutable dictionary key lookups with clear production code examples for beginners."
    )
    with pytest.raises(ValueError, match="Leakage gate FAILED"):
        assert_no_leakage([sample_a], [], [near_dup_test], held_out_test_tracks={"rust_programmer"}, minhash_threshold=0.75)

    # 4. dedupe_splits_exact_and_minhash strips the near-dup so assert_no_leakage passes afterwards
    tr_clean, va_clean, te_clean, rep = dedupe_splits_exact_and_minhash([sample_a], [], [near_dup_test], threshold=0.75)
    assert len(tr_clean) == 1
    assert len(te_clean) == 0
    assert rep["test_minhash_dropped"] == 1

    # 5. Held-out KB fingerprint phrase leaked into a train message
    fp = "configure iptables ufw rules network segmentation and owasp threat modeling cleanly"
    leaked_kb_row = copy.deepcopy(sample_a)
    leaked_kb_row["messages"][1]["content"] = f"Context: {fp}. Question: Explain Python."
    with pytest.raises(ValueError, match="Leakage gate FAILED"):
        assert_no_leakage(
            [leaked_kb_row],
            [],
            [sample_test],
            held_out_test_tracks={"cyber_security"},
            held_out_kb_fingerprints=[fp],
        )


def test_gate2_f3_removes_roman_urdu_metric_by_default_and_f6_archive_clean():
    row = {
        "task_type": "rag_qa",
        "language": "en",
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "What is BFS?"},
            {"role": "assistant", "content": "Breadth-First Search traverses level by level."},
        ],
    }
    default_metrics = evaluate_predictions([row], lambda _msgs: ("Breadth-First Search traverses level by level.", 0.1, 10))
    assert "roman_urdu_match_rate" not in default_metrics

    flagged_metrics = evaluate_predictions(
        [row],
        lambda _msgs: ("Breadth-First Search traverses level by level.", 0.1, 10),
        include_roman_urdu=True,
    )
    assert "roman_urdu_match_rate" in flagged_metrics

    assert (ROOT / "archive" / "README.md").exists()
    for stale_name in ("gemma_roadmap_dataset.jsonl", "gemma_sft_samples.jsonl", "sft_roadmap_samples.jsonl"):
        assert not (ROOT / "hunar_lm" / "data" / stale_name).exists()
