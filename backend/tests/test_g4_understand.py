"""Gate G4 tests: Typo normalizer, <5 MB trained intent router, kb_lookup, clarifier, and 10-tool registry."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from hunar_lm.prompts.registry import V2_TOOL_NAMES
from hunar_lm.understand import (
    ROUTER_INTENTS,
    IntentRouter,
    ToolRegistry,
    kb_lookup,
    normalize_user_message,
    reconcile_intent_and_tool,
    understand_message,
)


def test_g4_typo_normalizer_and_kb_lookup():
    res = normalize_user_message("build personalised roadmap for ai enginer")
    assert "AI Engineer" in res["normalized"]
    assert res["had_typos"] is True
    assert res["language"] == "en"
    assert res["roman_urdu_enabled"] is False

    res2 = normalize_user_message("make a roadmap for kubrnetes devloper")
    assert "kubernetes" in res2["normalized"].lower()
    assert "developer" in res2["normalized"].lower()

    lk = kb_lookup("ai enginer")
    assert lk["ok"] is True
    assert lk["data"]["exists"] is True
    assert lk["data"]["best_match"]["id"] == "ai_engineer"
    assert lk["data"]["best_match"]["score"] >= 0.8

    lk_miss = kb_lookup("nonexistent quantum banana weaving 999")
    assert lk_miss["ok"] is True
    assert lk_miss["data"]["exists"] is False


def test_g4_trained_router_under_5mb_accuracy_and_second_opinion_safety(tmp_path):
    model_path = tmp_path / "router_model.json"
    router = IntentRouter().fit()
    saved = router.save(model_path)
    assert saved.exists()
    assert saved.stat().st_size < 5 * 1024 * 1024  # Strictly < 5 MB (typically < 100 KB)

    reloaded = IntentRouter.load(model_path)
    checks = [
        ("build personalised roadmap for python developer", "NEW_ROADMAP"),
        ("teach me pydantic validation with 3 mcqs", "TEACH_TOPIC"),
        ("what is the latest fastapi version in 2026", "GENERAL_QUESTION"),
        ("find best youtube video on docker compose", "FIND_VIDEO"),
        ("what should i study today and check my streak", "PROGRESS_TODAY"),
        ("edit my roadmap to skip module 1", "EDIT_ROADMAP"),
        ("hello hunar i missed yesterday and feel stuck", "CHAT"),
    ]
    for query, expected_intent in checks:
        pred = reloaded.predict(query)
        assert pred["intent"] == expected_intent, f"Failed on {query!r}: got {pred}"
        assert 0.0 <= pred["confidence"] <= 1.0

    # Disagreement rule takes safer path
    disagree = reconcile_intent_and_tool(
        {"intent": "NEW_ROADMAP", "confidence": 0.65},
        "get_module_details",
    )
    assert disagree["disagreed"] is True
    assert disagree["action"] == "clarify"

    agree = reconcile_intent_and_tool(
        {"intent": "GENERAL_QUESTION", "confidence": 0.85},
        "web_search",
    )
    assert agree["disagreed"] is False and agree["action"] == "allow_tool"


def test_g4_clarifier_never_starts_build_from_ambiguous_or_incomplete_request():
    # Key spec scenario: "build personalised roadmap for ai enginer"
    out = understand_message("build personalised roadmap for ai enginer", profile={})
    assert out["intent"] == "NEW_ROADMAP"
    assert out["resolved_goal"] == "AI Engineer"
    assert out["kb_exists"] is True
    assert out["needs_clarification"] is True
    assert out["run_tools"] is False
    assert out["clarification_question"].startswith("I understand you want ")
    assert out["clarification_question"].endswith("Is that right?")
    assert 2 <= len(out["choices"]) <= 3

    # Vague goal asks one clarifying question
    vague = understand_message("help me learn something", profile={})
    assert vague["needs_clarification"] is True
    assert vague["run_tools"] is False
    assert "Is that right?" in vague["clarification_question"]

    # Confirmed request WITH level + daily_minutes proceeds directly without extra clarification loop
    ready = understand_message(
        "Yes, build my Python Developer roadmap for intermediate level 60 minutes daily",
        profile={"level": "Intermediate", "daily_minutes": 60},
    )
    assert ready["intent"] == "NEW_ROADMAP"
    assert ready["needs_clarification"] is False
    assert ready["run_tools"] is True


def test_g4_unified_10_tool_registry():
    reg = ToolRegistry()
    assert reg.tool_names == V2_TOOL_NAMES
    assert len(reg.tool_names) == 10

    calc = reg.call("calculator", {"expression": "180 / 60"})
    assert calc["ok"] is True and calc["data"]["result"] == 3

    bad = reg.call("calculator", {"wrong": 1})
    assert bad["ok"] is False and "missing_required_arg" in bad["error"]

    lk = reg.call("kb_lookup", {"goal": "frontend dev"})
    assert lk["ok"] is True and lk["data"]["best_match"]["id"] == "frontend_developer"


@pytest.mark.django_db
def test_g4_viva_selftest_includes_understand_pass():
    out = StringIO()
    call_command("viva_selftest", stdout=out)
    text = out.getvalue()
    assert "[PASS] 6_understand_clarification   | intent=NEW_ROADMAP, clarify=True" in text
