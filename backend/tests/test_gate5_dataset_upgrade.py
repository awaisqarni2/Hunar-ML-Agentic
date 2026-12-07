"""Gate 5 dataset upgrade, validator, unseen-goals, and eval-harness verification tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from hunar_lm.data.build_qwen_dataset import (
    STATS_JSON,
    TEST_JSONL,
    TOOL_ALLOWED_ARGS,
    TRAIN_JSONL,
    VAL_JSONL,
    VERIFIED_KB_JSON,
    validate_dataset,
)
from hunar_lm.data.gate5_validators import (
    THINK_TAG_RE,
    URL_RE,
    strip_think_blocks,
    validate_module_overview,
    validate_module_topics,
    validate_outline_brief,
    validate_placeholder_integrity,
    validate_topic_mcq,
    validate_topic_teach,
)
from hunar_lm.eval.eval_hunar_qwen import evaluate_predictions, score_prediction

ROOT = Path(__file__).resolve().parents[2]
UNSEEN_GOALS_JSON = ROOT / "hunar_lm" / "eval" / "unseen_goals.json"

GATE5_TASK_TYPES = (
    "outline_brief",
    "module_overview",
    "module_topics",
    "topic_teach",
    "topic_mcq",
    "topic_reexplain",
    "tool_sequence",
    "coaching_chat",
)


def test_gate5_validators_accept_valid_and_catch_every_violation():
    assert strip_think_blocks("<think>hidden chain</think>Clean answer.") == "Clean answer."

    ctx = "[ctx:c1] Python list comprehensions filter iterables concisely.\n[[video:v1]] [[doc:d1]]"

    # Placeholder & <think> & raw URL checks
    assert validate_placeholder_integrity("Read [[doc:d1]] and watch [[video:v1]].", ctx) == []
    assert validate_placeholder_integrity("<think>oops</think>Read [[doc:d1]].", ctx)
    assert validate_placeholder_integrity("Visit https://evil.example.com and [[doc:d1]].", ctx)
    assert validate_placeholder_integrity("Watch [[video:v999]].", ctx)

    # outline_brief checks (must NOT have 'topics', prereqs must point backward, >=2 sentences)
    valid_outline = {
        "title": "Python Outline",
        "goal": "Python Developer",
        "level": "Beginner",
        "daily_minutes": 60,
        "target_days": 84,
        "skipped_skills": [],
        "phases": [
            {
                "id": "p1",
                "title": "Foundations",
                "objective": "Learn core syntax",
                "outcome": "Write clean CLI scripts",
                "checkpoint_project": "CLI Budget Tracker",
                "modules": [
                    {
                        "id": "m1",
                        "title": "Core Python",
                        "brief_explanation": "Learn core Python syntax cleanly. Build reusable functions afterward.",
                        "difficulty": "beginner",
                        "est_hours": 10,
                        "prerequisites": [],
                        "must_have": True,
                    },
                    {
                        "id": "m2",
                        "title": "OOP & Testing",
                        "brief_explanation": "Structure code using classes and pytest checks. Ship modular code afterward.",
                        "difficulty": "intermediate",
                        "est_hours": 10,
                        "prerequisites": ["m1"],
                        "must_have": True,
                    },
                ],
            }
        ],
    }
    assert validate_outline_brief(valid_outline, ctx) == []

    bad_outline_topics = copy.deepcopy(valid_outline)
    bad_outline_topics["phases"][0]["modules"][0]["topics"] = [{"title": "Variables"}]
    assert validate_outline_brief(bad_outline_topics, ctx)

    bad_outline_prereq = copy.deepcopy(valid_outline)
    bad_outline_prereq["phases"][0]["modules"][0]["prerequisites"] = ["m2"]
    assert validate_outline_brief(bad_outline_prereq, ctx)

    # module_overview check
    assert validate_module_overview(
        {
            "status": "grounded",
            "module_id": "m1",
            "what_is_it": "Core syntax.",
            "how_to_learn": "Practice drills.",
            "prerequisites_note": "None.",
            "source_chunk_ids": ["c1"],
        },
        {"c1"},
        ctx,
    ) == []
    assert validate_module_overview(
        {
            "status": "grounded",
            "module_id": "m1",
            "what_is_it": "Core syntax.",
            "how_to_learn": "Practice drills.",
            "prerequisites_note": "None.",
            "source_chunk_ids": ["c_missing"],
        },
        {"c1"},
        ctx,
    )

    # module_topics checks (vague title, minutes out of bounds, level regression)
    valid_topics = {
        "status": "grounded",
        "module_id": "m1",
        "topics": [
            {
                "id": f"t{i}",
                "title": f"Python Concept {i}",
                "search_query": f"Python Concept {i}",
                "details": "Detailed subskills",
                "est_minutes": 60,
                "type": "practice" if i == 6 else "learn",
                "level": "beginner" if i <= 2 else ("intermediate" if i <= 4 else "advanced"),
                "keywords": ["python", "syntax", f"step{i}"],
                "prerequisite_topic_ids": [f"t{i-1}"] if i > 1 else [],
                "source_chunk_ids": ["c1"],
                "completion_criteria": "Explain and implement cleanly.",
            }
            for i in range(1, 7)
        ],
        "module_project": "Build CLI tool",
        "self_check": "Score >= 70%",
        "outcomes": ["Clean scripts"],
        "video_placeholders": ["[[video:v1]]"],
        "doc_placeholders": ["[[doc:d1]]"],
    }
    assert validate_module_topics(valid_topics, {"c1"}, {"[[video:v1]]", "[[doc:d1]]"}, expected_est_hours=6, context_text=ctx) == []

    bad_vague = copy.deepcopy(valid_topics)
    bad_vague["topics"][0]["title"] = "Miscellaneous"
    assert validate_module_topics(bad_vague, {"c1"}, {"[[video:v1]]", "[[doc:d1]]"}, expected_est_hours=6)

    bad_minutes = copy.deepcopy(valid_topics)
    assert validate_module_topics(bad_minutes, {"c1"}, {"[[video:v1]]", "[[doc:d1]]"}, expected_est_hours=20)

    # topic_teach offline note check
    teach_body = (
        "What it is: List comprehensions.\nWhy it matters: Clean code.\nWorked Example: [x for x in nums].\n"
        "Common Mistake: Nested bloat.\nNext Step: Practice.\nRecommended: [[video:v1]] [[doc:d1]].\n"
        "Follow-up Suggestions: Quiz me\nOffline: based on stored data as of 2026-12-01."
    )
    assert validate_topic_teach(teach_body, {"[[video:v1]]", "[[doc:d1]]"}, is_offline=True, context_text=ctx) == []
    assert validate_topic_teach(teach_body.replace("Offline: based on stored data as of 2026-12-01.", ""), {"[[video:v1]]", "[[doc:d1]]"}, is_offline=True, context_text=ctx)

    # topic_mcq exact 3 check + context grounding
    valid_mcq = {
        "topic_title": "List Comprehensions",
        "mcqs": [
            {
                "question": f"Question {i} on list comprehensions?",
                "options": [
                    "Filter python iterables concisely with comprehensions",
                    "Write infinite global loops everywhere",
                    "Delete Python runtime interpreters manually",
                    "Avoid testing iterable boundaries completely",
                ],
                "correct_index": 0,
                "explanation": "List comprehensions filter iterables concisely in Python.",
                "source_chunk_id": "c1",
            }
            for i in range(1, 4)
        ],
    }
    assert validate_topic_mcq(valid_mcq, ctx, {"c1"}) == []

    bad_mcq_len = copy.deepcopy(valid_mcq)
    bad_mcq_len["mcqs"] = bad_mcq_len["mcqs"][:2]
    assert validate_topic_mcq(bad_mcq_len, ctx, {"c1"})

    bad_mcq_ungrounded = copy.deepcopy(valid_mcq)
    bad_mcq_ungrounded["mcqs"][0]["options"][0] = "Zebra flamingo quantum saxophone"
    bad_mcq_ungrounded["mcqs"][0]["explanation"] = "Completely unrelated astrophysics telemetry."
    assert validate_topic_mcq(bad_mcq_ungrounded, ctx, {"c1"})


def test_gate5_dataset_splits_tools_placeholders_and_ratios():
    stats = json.loads(STATS_JSON.read_text(encoding="utf-8"))
    assert stats["total_samples"] >= 10000
    assert stats["validation"]["error_count"] == 0
    assert stats["leakage_check"]["passed"] is True
    assert stats["language_counts"].get("ur_rom", 0) == 0
    assert len(TOOL_ALLOWED_ARGS) >= 19
    assert stats["gate5_summary"]["rag_abstention_pct"] >= 20.0

    for split_name in ("train", "val", "test"):
        split_counts = stats["per_split_task_counts"][split_name]
        for task_name in GATE5_TASK_TYPES:
            assert split_counts.get(task_name, 0) > 0, f"{task_name} missing from {split_name}"
        rag_sum = split_counts.get("rag_qa", 0) + split_counts.get("rag_abstention", 0)
        assert (split_counts.get("rag_abstention", 0) / rag_sum) >= 0.20

    test_rows = [json.loads(line) for line in TEST_JSONL.read_text(encoding="utf-8").splitlines() if line.strip()]
    gate = validate_dataset(test_rows)
    assert gate["error_count"] == 0

    for row in test_rows:
        for msg in row["messages"]:
            assert not THINK_TAG_RE.search(msg["content"]), "Disallowed <think> tag leaked into test split"
            if msg["role"] == "assistant" and row["task_type"] in GATE5_TASK_TYPES:
                assert not URL_RE.findall(msg["content"]), f"Raw URL leaked into Gate 5 assistant turn ({row['task_type']})"


def test_gate5_unseen_goals_suite_has_30_plus_and_no_kb_overlap():
    assert UNSEEN_GOALS_JSON.exists()
    unseen = json.loads(UNSEEN_GOALS_JSON.read_text(encoding="utf-8"))
    assert len(unseen) >= 30

    kb = json.loads(VERIFIED_KB_JSON.read_text(encoding="utf-8"))
    kb_ids = {r["id"].lower() for r in kb["roadmaps"]}
    kb_titles = {
        (r["title"]["en"] if isinstance(r["title"], dict) else r["title"]).strip().lower()
        for r in kb["roadmaps"]
    }

    seen_ids = set()
    for item in unseen:
        assert item["id"] not in seen_ids
        seen_ids.add(item["id"])
        assert item["id"].lower() not in kb_ids
        assert item["goal"].strip().lower() not in kb_titles
        assert "[ctx:c1]" in item["context_pack"]
        assert "[[video:v1]]" in item["context_pack"]
        assert len(item["reference_keywords"]) >= 4


def test_gate5_eval_harness_scores_new_tasks():
    test_rows = [json.loads(line) for line in TEST_JSONL.read_text(encoding="utf-8").splitlines() if line.strip()]
    subset = []
    for t in ("outline_brief", "module_overview", "module_topics", "topic_teach", "topic_mcq", "tool_sequence"):
        match = next(r for r in test_rows if r["task_type"] == t)
        subset.append(match)

    # Check exact single-row scoring against ground truth assistant responses
    for row in subset:
        scored = score_prediction(row, row["messages"][-1]["content"])
        assert scored["think_tag_free"] is True
        if "json_schema_ok" in scored:
            assert scored["json_schema_ok"] is True
        if "teach_ok" in scored:
            assert scored["teach_ok"] is True
        if "mcq_ok" in scored:
            assert scored["mcq_ok"] is True

    # Aggregate evaluation pass on non-multi-turn Gate 5 items
    single_turn_subset = [r for r in subset if r["task_type"] != "tool_sequence"]
    ref_map = {r["messages"][1]["content"]: r["messages"][-1]["content"] for r in single_turn_subset}

    report = evaluate_predictions(
        single_turn_subset,
        lambda msgs: (ref_map[msgs[-1]["content"]], 0.05, 120),
    )
    assert report["think_tag_free_rate"] == 1.0
    assert report["placeholder_integrity_rate"] == 1.0
    assert report["json_schema_validity"] == 1.0
    assert report["teach_lesson_rate"] == 1.0
    assert report["mcq_validity_rate"] == 1.0
