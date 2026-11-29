"""Tests for goal understanding (Bugs 1 & 2, Nov 2026).

What they test:
  Bug 1 — the goal the user NAMES wins over the profile goal: a user
  whose profile says "Backend Developer" asking for an "AI engineer
  roadmap" gets an AI Engineer roadmap, never a Backend one. New
  curated templates (AI Engineer, ML Engineer, Data Science, Cyber
  Security) exist and validate. A goal with no template is drafted
  by the LLM when one answers, and with no LLM the chat asks ONE
  clarifying question naming the goal back and builds NOTHING.
  Bug 2 — a message naming a goal + "roadmap" is a BUILD even with
  no build verb ("AI engineer roadmap", "open AI engineer roadmap");
  only "show me my roadmap" (no goal named) is a view.
No real API key is ever used: the LLM is faked.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_goal_understanding.py -q
"""
import json
import time

import pytest
from django.contrib.auth.hashers import make_password  # noqa: F401  (kept for parity)
from roadmaps.models import Roadmap

from agents.graph import run_chat
from agents.roadmap import (
    _extract_named_goal,
    _is_view_request,
    parse_roadmap_request,
)
from agents.roadmap_engine import (
    TEMPLATES,
    _draft_llm_plan,
    build_roadmap,
    get_template,
    personalise_plan,
    validate_plan,
)
from tests.test_agents import (
    drive_roadmap_setup,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db

# One small fake LLM plan: 5 milestones, 2 items each, wrapped in
# chatty text on purpose (the engine must cut the JSON object out),
# with one bad doc link (must be dropped, never saved) and one
# repeated item title (must be de-duplicated so validation passes).
_FAKE_PLAN = {
    "title": "Quantum Computing Roadmap",
    "milestones": [
        {"title": "Qubits and linear algebra", "description": "The basics.",
         "items": [
             {"title": "Qubits and superposition", "description": "What a qubit is.",
              "minutes": 240, "video_title": "Qubits Explained",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Simulate one qubit in Python."},
             {"title": "Linear algebra for qubits", "description": "Vectors and matrices.",
              "minutes": 240, "video_title": "Linear Algebra Tutorial",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "not-a-link",
              "practice": "Multiply two small matrices by hand."},
         ]},
        {"title": "Quantum gates", "description": "Build circuits.",
         "items": [
             {"title": "Single-qubit gates", "description": "X, H and Z gates.",
              "minutes": 240, "video_title": "Quantum Gates Tutorial",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Build a circuit with 3 gates."},
             {"title": "Qubits and superposition", "description": "Same title, second use.",
              "minutes": 240, "video_title": "Superposition Again",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Explain superposition in plain words."},
         ]},
        {"title": "Algorithms", "description": "Famous algorithms.",
         "items": [
             {"title": "Grover search", "description": "Search faster.",
              "minutes": 300, "video_title": "Grover Explained",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Run Grover on a simulator."},
             {"title": "Shor factoring", "description": "Factor numbers.",
              "minutes": 300, "video_title": "Shor Explained",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Explain why Shor matters for security."},
         ]},
        {"title": "Programming quantum computers", "description": "Write real code.",
         "items": [
             {"title": "Qiskit basics", "description": "Circuits in code.",
              "minutes": 300, "video_title": "Qiskit Tutorial",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Submit a job to a simulator."},
             {"title": "Debugging quantum circuits", "description": "Read the output.",
              "minutes": 240, "video_title": "Debugging Circuits",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Fix a circuit that gives the wrong answer."},
         ]},
        {"title": "Portfolio and job prep", "description": "Show your work.",
         "items": [
             {"title": "Capstone: a quantum project", "description": "One full project.",
              "minutes": 480, "video_title": "Quantum Project",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Publish a quantum project with a README."},
             {"title": "CV and interview practice", "description": "Tell your story.",
              "minutes": 240, "video_title": "Quantum Interview Prep",
              "video_channel": "freeCodeCamp.org",
              "doc_title": "Qiskit Textbook",
              "doc_url": "https://qiskit.org/learn",
              "practice": "Answer 10 quantum interview questions aloud."},
         ]},
    ],
}


def _fake_llm_plan(prompt, system=None, role="general", http_post=None,
                   fast=False):
    """Fake ask_llm_with_source: classifier prompts get ROADMAP,
    roadmap-draft prompts get the fake plan wrapped in chatty text."""
    if "Classify this chat message" in (prompt or ""):
        return "ROADMAP", "gemini", "gemini-2.5-flash", "Gemini test"
    wrapped = "Here is your plan:\n" + json.dumps(_FAKE_PLAN) + \
        "\nHope this helps!"
    return wrapped, "gemini", "gemini-2.5-flash", "Gemini test"


def _fake_llm_none(prompt, system=None, role="general", http_post=None,
                   fast=False):
    """Fake ask_llm_with_source: no provider answers at all."""
    return None, None, None, None




# ---------------------------------------------------------------------------
# (1) Bug 1: the NAMED goal wins over the profile goal.
# ---------------------------------------------------------------------------

class TestNamedGoalWins:
    """parse + chat: "AI engineer roadmap" means AI Engineer."""

    def test_parse_extracts_named_goal_not_profile(self):
        user = make_user("parse_user")
        profile = set_goal(user, "Backend Developer")
        request = parse_roadmap_request(
            "create AI engineer roadmap", profile)
        assert request["goal"] == "AI Engineer"
        assert request["days"] == 84

    def test_parse_ignores_my_roadmap_and_learn_python(self):
        user = make_user("parse_edge_user")
        profile = set_goal(user, "Backend Developer")
        # "my roadmap" names no goal -> the profile goal stands.
        assert parse_roadmap_request(
            "make my roadmap", profile)["goal"] == "Backend Developer"
        # "learn python" names a skill, not a career goal -> profile.
        assert parse_roadmap_request(
            "help me learn python", profile)["goal"] == "Backend Developer"
        # "roadmap for X" and "become an X" name the goal too.
        assert parse_roadmap_request(
            "roadmap for cyber security", profile)["goal"] == "Cyber Security"
        assert parse_roadmap_request(
            "I want to become an AI engineer",
            profile)["goal"] == "AI Engineer"

    def test_extract_named_goal(self):
        assert _extract_named_goal("AI engineer roadmap") == "AI Engineer"
        assert _extract_named_goal(
            "open AI engineer roadmap") == "AI Engineer"
        assert _extract_named_goal("make my roadmap") == ""
        assert _extract_named_goal("show me my roadmap") == ""
        assert _extract_named_goal("learn machine learning") == \
            "Machine Learning"
        assert _extract_named_goal("learn python") == ""

    @pytest.mark.django_db(transaction=True)
    def test_chat_builds_named_goal_not_profile_goal(self, monkeypatch):
        user = make_user("named_goal_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_none)
        result = drive_roadmap_setup(user, "create AI engineer roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert "AI Engineer" in result["reply"]
        assert "Backend Developer" not in result["reply"]
        assert Roadmap.objects.filter(
            user=user, title="AI Engineer Roadmap").exists()
        assert not Roadmap.objects.filter(
            user=user, title="Backend Developer Roadmap").exists()


# ---------------------------------------------------------------------------
# (2) The new templates exist, validate, and get picked.
# ---------------------------------------------------------------------------

class TestNewTemplates:
    """AI / ML / Data Science / Cyber Security templates are complete."""

    NEW_ROLES = {
        "ai_engineer": ("AI Engineer Roadmap",
                        ["ai engineer", "become an ai engineer"]),
        "ml_engineer": ("ML Engineer Roadmap",
                        ["machine learning engineer", "ml engineer"]),
        "data_science": ("Data Science Roadmap",
                         ["data science", "become a data scientist"]),
        "cyber_security": ("Cyber Security Roadmap",
                           ["cyber security", "cybersecurity expert"]),
    }
    ITEM_KEYS = ("title", "description", "minutes", "video_title",
                 "video_channel", "doc_title", "doc_url", "practice")

    def test_all_new_templates_exist_and_are_well_formed(self):
        for key in self.NEW_ROLES:
            assert key in TEMPLATES, key
            template = TEMPLATES[key]
            # Milestones/items grew with the roadmap.sh coverage fill
            # (Nov 2026): up to 7 milestones, up to 5 items each.
            assert 5 <= len(template["milestones"]) <= 7, key
            assert template["sources"]["roadmap_sh"].startswith("https://")
            assert template["sources"]["job_posts_counted"] > 0
            assert template["sources"]["youtube_channels"]
            for milestone in template["milestones"]:
                assert 2 <= len(milestone["items"]) <= 5, key
                for item in milestone["items"]:
                    for field in self.ITEM_KEYS:
                        assert item.get(field), (key, field)
                    assert item["minutes"] > 0
                    assert item["doc_url"].startswith("https://")

    def test_new_templates_validate_after_personalise(self):
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
        for key in self.NEW_ROLES:
            plan = personalise_plan(TEMPLATES[key], days=84,
                                     daily_minutes=120, working_days=days)
            budget = 84 * 120 * len(days) // 7
            assert plan["total_minutes"] == budget, key
            ok, errors = validate_plan(plan, budget)
            assert ok, (key, errors)

    def test_get_template_picks_each_new_template(self):
        for key, (_title, phrases) in self.NEW_ROLES.items():
            for phrase in phrases:
                assert get_template(phrase)[0] == key, phrase

    def test_data_science_wins_over_data_analyst(self):
        assert get_template("build me a plan for data science")[0] == \
            "data_science"
        assert get_template("I want to be a Data Analyst")[0] == \
            "data_analyst"


# ---------------------------------------------------------------------------
# (3) Unknown goal + faked LLM -> a valid LLM-drafted plan builds.
# ---------------------------------------------------------------------------

class TestLLMDraftedPlan:
    """An unknown goal is drafted by the LLM, validated, then saved."""

    def test_draft_parses_chatty_json_and_drops_bad_links(self, monkeypatch):
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_plan)
        template = _draft_llm_plan("Quantum Computing", 84)
        assert template is not None
        assert template["title"] == "Quantum Computing Roadmap"
        assert len(template["milestones"]) == 5
        # The bad "not-a-link" doc URL was replaced, never saved.
        urls = [item["doc_url"] for m in template["milestones"]
                for item in m["items"]]
        assert all(url.startswith("https://") for url in urls)
        # The repeated item title was de-duplicated.
        titles = [item["title"] for m in template["milestones"]
                  for item in m["items"]]
        assert len(titles) == len(set(titles))
        # The drafted plan personalises + validates like a template.
        plan = personalise_plan(template, days=84, daily_minutes=120,
                                working_days=["Mon", "Tue", "Wed", "Thu",
                                              "Fri", "Sat"])
        ok, errors = validate_plan(plan, 84 * 120 * 6 // 7)
        assert ok, errors

    def test_engine_builds_llm_plan_and_marks_it_drafted(self, monkeypatch):
        user = make_user("llm_build_user")
        set_goal(user, "Backend Developer")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_plan)
        roadmap = build_roadmap(user, goal="Quantum Computing")
        assert roadmap is not None
        assert roadmap.title == "Quantum Computing Roadmap"
        assert "LLM-drafted" in roadmap.change_summary

    @pytest.mark.django_db(transaction=True)
    def test_chat_builds_unknown_goal_with_llm(self, monkeypatch):
        user = make_user("llm_chat_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_plan)
        monkeypatch.setattr("agents.llm.llm_available", lambda: True)
        result = drive_roadmap_setup(
            user, "create quantum computing roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert Roadmap.objects.filter(
            user=user, title="Quantum Computing Roadmap").exists()


# ---------------------------------------------------------------------------
# (4) Unknown goal + NO LLM -> one clarifying question, NO build.
# ---------------------------------------------------------------------------

@pytest.mark.django_db(transaction=True)
class TestNoLLMAsksClarifyingQuestion:
    """No provider, no template: ask, don't build the wrong roadmap."""

    def test_clarifying_question_names_the_goal(self, monkeypatch):
        user = make_user("nollm_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_none)
        monkeypatch.setattr("agents.llm.llm_available", lambda: False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        result = drive_roadmap_setup(
            user, "create quantum computing roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        assert result["confirmation"] is None
        assert "Quantum Computing" in result["reply"]
        assert "how many days" in result["reply"]
        assert "Backend Developer" not in result["reply"]
        assert Roadmap.objects.filter(user=user).count() == 0
        assert not Roadmap.objects.filter(user=user).exists()

    def test_engine_raises_plainly_when_llm_silent(self, monkeypatch):
        user = make_user("nollm_engine_user")
        set_goal(user, "Backend Developer")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_none)
        # No template + no LLM: the synchronous build raises a
        # plain-English ValueError instead of returning None.
        with pytest.raises(ValueError) as excinfo:
            build_roadmap(user, goal="Quantum Computing")
        assert "Quantum Computing" in str(excinfo.value)
        assert not Roadmap.objects.filter(user=user).exists()


# ---------------------------------------------------------------------------
# (5) Bug 2: a named goal + "roadmap" is a BUILD, not a view.
# ---------------------------------------------------------------------------

class TestNamedGoalIsABuildNotAView:
    """View is only "show my roadmap" with NO goal named."""

    def test_bare_and_open_goal_roadmaps_are_builds(self):
        assert _is_view_request("AI engineer roadmap") is False
        assert _is_view_request("open AI engineer roadmap") is False
        assert _is_view_request("open cyber security roadmap") is False

    def test_show_my_roadmap_is_still_a_view(self):
        assert _is_view_request("show me my roadmap") is True
        assert _is_view_request("view my roadmap") is True
        assert _is_view_request("open my roadmap") is True
        assert _is_view_request("see the roadmap") is True

    @pytest.mark.django_db(transaction=True)
    def test_open_goal_roadmap_builds_it_in_chat(self, monkeypatch):
        user = make_user("open_build_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_none)
        result = drive_roadmap_setup(user, "open AI engineer roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert Roadmap.objects.filter(
            user=user, title="AI Engineer Roadmap").exists()
