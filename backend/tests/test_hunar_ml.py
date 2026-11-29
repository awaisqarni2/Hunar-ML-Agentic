"""Tests for the HunarML local ML replacement."""

import json
from pathlib import Path

from agents.llm import ask_llm, ask_llm_with_source, list_available_models, llm_available
from hunar_ml.intent import classify_chat_brain, classify_intent
from hunar_ml.research import deep_research, quick_search, research_goal
from knowledge.tavily import research_with_tavily

BACKEND = Path(__file__).resolve().parents[1]


def test_intent_classifier_keeps_role_questions_general():
    assert classify_intent("What does a data analyst do?") == "GENERAL"
    assert classify_intent("Build me a roadmap to become a data analyst") == "ROADMAP"
    assert classify_intent("What should I do today?") == "TASKS"


def test_chat_brain_shape_is_local_json_ready():
    result = classify_chat_brain("I want to become a data analyst and can study 60 minutes")
    assert result["intent"] == "BUILD_ROADMAP"
    assert result["action"] == "build_roadmap"
    assert result["profile_updates"]["daily_minutes"] == 60


def test_local_llm_answers_without_external_provider():
    assert llm_available() is True
    text, provider, model, label = ask_llm_with_source(
        'Classify this chat message into exactly one word: ROADMAP, TASKS, PROGRESS, PROFILE, SETTINGS, or GENERAL.\nMessage: "What does a data analyst do?"',
        system="You are an intent classifier. Reply with exactly one word.",
        role="general",
        fast=True,
    )
    assert text == "GENERAL"
    assert provider == "hunar_ml"
    assert model == "hunar-ml-v1"
    assert label == "HunarML"
    assert ask_llm("What does a data analyst do?") is not None
    assert list_available_models()[0]["id"] == "hunar-ml-v1"


def test_local_research_returns_real_stored_sources():
    result = research_goal("Data Analyst")
    assert result["sources"]
    assert any("roadmap.sh" in source["url"] for source in result["sources"])
    assert result["sources_used"]

    compat = research_with_tavily("Data Analyst")
    assert compat["sources"]

    quick = quick_search("Data Analyst SQL roadmap", max_results=3)
    assert quick
    assert all(item["url"].startswith(("http://", "https://")) for item in quick)

    deep = deep_research("Data Analyst")
    assert deep["allowed_urls"]
    assert deep["sources"]


def test_runtime_files_have_no_external_ai_endpoints():
    checked = [
        BACKEND / "agents" / "llm.py",
        BACKEND / "knowledge" / "tavily.py",
        BACKEND / "hunar_ml" / "generator.py",
        BACKEND / "hunar_ml" / "research.py",
    ]
    banned = ["api.tavily", "api.groq", "api.openai", "generativelanguage", "api.anthropic"]
    for path in checked:
        text = path.read_text(encoding="utf-8")
        for needle in banned:
            assert needle not in text


def test_training_artifacts_exist_after_training():
    card_path = BACKEND / "hunar_ml" / "data" / "model_card.json"
    model_path = BACKEND / "hunar_ml" / "data" / "intent_model.json"
    assert model_path.exists()
    card = json.loads(card_path.read_text(encoding="utf-8"))
    assert card["runtime_external_apis"] == []
    assert card["held_out_accuracy"] >= 0.5
