"""Regression tests for the v2 router bug (24 Nov 2026): a question
ABOUT a role was flipped to ROADMAP, and a tracker question was
swallowed while a roadmap setup stage was pending.

What they test:
(a) "What does a data analyst do day to day?" (and "what is machine
    learning?", "explain what a data analyst does") reaches the LLM
    path and does NOT get the mode question — even when the LLM
    classifier is stubbed to answer "ROADMAP" (the deterministic
    question guard must skip the classifier entirely), and when it
    returns None (offline).
(b) With a mode choice pending, "What should I do today?" gets the
    tracker answer AND the PendingRoadmapRequest row still exists.
(c) "build me a data analyst roadmap" still starts the interview
    (mode question with Industry Standard / Customised options),
    and answering "Industry Standard" proceeds (builds, when there
    is no Active roadmap).
(d) "I want to become a data analyst" still starts the interview.
No real API key is ever used: the LLM is faked.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_router_general_questions.py -v
"""
from datetime import date

import pytest

from agents.graph import _looks_like_setup_answer, run_chat
from agents.roadmap import _MODE_QUESTION
from agents.supervisor import is_role_topic_question
from roadmaps.models import PendingRoadmapRequest, Roadmap
from tests.test_agents import (
    drive_roadmap_setup,
    make_task,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db

TODAY = date.today()

# The mode question the user used to see instead of an answer.
MODE_MARKER = "Industry Standard roadmap or a Customised one"


def _fake_llm(answer):
    """Build a fake ask_llm_with_source returning one reply (or None)."""
    def fake(prompt, system=None, role="general", http_post=None,
             fast=False):
        if answer is None:
            return None, None, None, None
        return answer, "test", "test-model", "Test"

    return fake


class _RecordingFake:
    """Fake LLM that records classifier calls and answers chat itself.

    Receives: the word the classifier should answer ("ROADMAP").
    The classifier prompt always starts "Classify this chat message";
    any other prompt is a real chat answer (node_respond / tracker),
    which gets a plain explanation — never the mode question.
    """

    def __init__(self, classifier_answer):
        self.classifier_answer = classifier_answer
        self.classifier_calls = []

    def __call__(self, prompt, system=None, role="general",
                 http_post=None, fast=False):
        if "Classify this chat message" in (prompt or ""):
            self.classifier_calls.append(prompt)
            return (self.classifier_answer, "test", "test-model",
                    "Test")
        return ("A data analyst collects data, cleans it, and explains "
                "what it means so the team can decide what to do next.",
                "test", "test-model", "Test")


# ---------------------------------------------------------------------------
# The guard itself: which shapes are role/topic questions, which are not.
# ---------------------------------------------------------------------------

class TestRoleTopicQuestionGuard:
    """is_role_topic_question: questions about a role/topic only."""

    @pytest.mark.parametrize("text", [
        "What does a data analyst do day to day?",
        "what is machine learning?",
        "explain what a data analyst does",
        "tell me about machine learning",
        "how does machine learning work?",
        "how do data analysts work?",
        "who is a data analyst?",
        "please explain what a data analyst does",
        "can you explain machine learning?",
        "what's machine learning?",
    ])
    def test_role_topic_questions_are_guarded(self, text):
        assert is_role_topic_question(text) is True

    @pytest.mark.parametrize("text", [
        # A statement of intent, not a question: still a roadmap ask.
        "I want to become a data analyst",
        "I want to be a data analyst",
        # A build ask: still a roadmap ask.
        "build me a data analyst roadmap",
        "make me a plan for data science",
        # Questions about the user's own stuff, not about a role.
        "What should I do today?",
        "What is my goal?",
        "what is my progress?",
        # "How do I ..." is the user asking how THEY get somewhere.
        "how do I become a data analyst?",
        "how can I learn python?",
        # Plain statements.
        "Python, HTML, Excel",
        "Detailed",
    ])
    def test_not_role_topic_questions(self, text):
        assert is_role_topic_question(text) is False


# ---------------------------------------------------------------------------
# (a) A question about a role reaches the LLM path, never the mode Q.
# ---------------------------------------------------------------------------

class TestGeneralRoleQuestions:
    """Role/topic questions are answered, not turned into a build."""

    def test_data_analyst_question_despite_classifier_saying_roadmap(
            self, monkeypatch):
        user = make_user("guard_roadmap_user")
        set_goal(user, "Data Analyst")
        fake = _RecordingFake("ROADMAP")
        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake)
        result = run_chat(user, "What does a data analyst do day to day?")
        assert result["intent"] == "GENERAL"
        # The classifier was never even consulted: the deterministic
        # guard skipped it, so its "ROADMAP" answer could not flip
        # the message.
        assert fake.classifier_calls == []
        assert MODE_MARKER not in result["reply"]
        assert _MODE_QUESTION not in result["reply"]
        assert "data analyst" in result["reply"].lower()
        assert result["roadmap"] is None
        assert result["confirmation"] is None

    def test_data_analyst_question_offline(self, monkeypatch):
        user = make_user("guard_offline_user")
        set_goal(user, "Data Analyst")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = run_chat(user, "What does a data analyst do day to day?")
        assert result["intent"] == "GENERAL"
        assert MODE_MARKER not in result["reply"]
        assert result["offline"] is True

    @pytest.mark.parametrize("text", [
        "what is machine learning?",
        "explain what a data analyst does",
    ])
    def test_other_role_topic_questions(self, monkeypatch, text):
        user = make_user("guard_other_user")
        set_goal(user, "Data Analyst")
        fake = _RecordingFake("ROADMAP")
        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake)
        result = run_chat(user, text)
        assert result["intent"] == "GENERAL"
        assert fake.classifier_calls == []
        assert MODE_MARKER not in result["reply"]


# ---------------------------------------------------------------------------
# (b) A tracker question while a mode choice is pending.
# ---------------------------------------------------------------------------

class TestTrackerQuestionWhileSetupPending:
    """'What should I do today?' is answered, pending row kept."""

    def test_today_question_gets_tracker_answer(self, monkeypatch):
        user = make_user("pending_today_user")
        set_goal(user, "Data Analyst")
        make_task(user, "Learn Python basics", TODAY)
        PendingRoadmapRequest.objects.create(
            user=user, goal="Data Analyst", duration_days=84,
            daily_minutes=60, awaiting="mode")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = run_chat(user, "What should I do today?")
        assert result["intent"] == "TASKS"
        assert "Today's tasks:" in result["reply"]
        assert "Learn Python basics" in result["reply"]
        assert MODE_MARKER not in result["reply"]
        # The mode question is still open afterwards: the tracker
        # question did not answer it, and did not delete it.
        assert PendingRoadmapRequest.objects.filter(
            user=user, awaiting="mode").exists()

    def test_role_question_while_mode_pending(self, monkeypatch):
        user = make_user("pending_role_user")
        set_goal(user, "Data Analyst")
        PendingRoadmapRequest.objects.create(
            user=user, goal="Data Analyst", duration_days=84,
            daily_minutes=60, awaiting="mode")
        fake = _RecordingFake("ROADMAP")
        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake)
        result = run_chat(user, "What does a data analyst do day to day?")
        assert result["intent"] == "GENERAL"
        assert MODE_MARKER not in result["reply"]
        assert PendingRoadmapRequest.objects.filter(
            user=user, awaiting="mode").exists()

    def test_mode_answer_still_consumed(self, monkeypatch):
        # The gate must not break the happy path: a real mode answer
        # ("Customised") still goes into the setup, not to chat.
        user = make_user("pending_mode_user")
        set_goal(user, "Data Analyst")
        set_skills(user, ["Python"])
        PendingRoadmapRequest.objects.create(
            user=user, goal="Data Analyst", duration_days=84,
            daily_minutes=60, awaiting="mode")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = run_chat(user, "Customised")
        assert result["intent"] == "ROADMAP"
        # Customised with skills and minutes known builds at once —
        # there is no style question any more, so no "Detailed" step
        # follows; the reply is the built-roadmap reply.
        assert result["roadmap"] is not None
        assert "roadmap is ready" in result["reply"]


# ---------------------------------------------------------------------------
# The setup-answer gate itself, stage by stage.
# ---------------------------------------------------------------------------

class TestLooksLikeSetupAnswer:
    """_looks_like_setup_answer: only real answers enter the setup."""

    def test_mode_stage(self):
        assert _looks_like_setup_answer("mode", "Industry Standard")
        assert _looks_like_setup_answer("mode", "Customised")
        # A new goal named mid-question is still a setup answer
        # (the goal-rename behaviour: "backend developer roadmap"
        # names the goal Backend Developer).
        assert _looks_like_setup_answer(
            "mode", "actually, backend developer roadmap")
        assert not _looks_like_setup_answer(
            "mode", "What should I do today?")
        assert not _looks_like_setup_answer(
            "mode", "What does a data analyst do day to day?")

    def test_minutes_stage(self):
        assert _looks_like_setup_answer("minutes", "60 minutes a day")
        assert _looks_like_setup_answer("minutes", "2 hours a day")
        assert _looks_like_setup_answer("minutes", "60")
        assert not _looks_like_setup_answer(
            "minutes", "What should I do today?")

    def test_skills_and_custom_stages(self):
        # A plain list is setup input.
        assert _looks_like_setup_answer("skills", "Python, HTML")
        assert _looks_like_setup_answer("skills", "none yet")
        assert _looks_like_setup_answer(
            "custom", "56 days, 2 hours a day, focus on React")
        # A tracker / settings question or a role question is not.
        assert not _looks_like_setup_answer(
            "skills", "What should I do today?")
        assert not _looks_like_setup_answer(
            "skills", "show my progress")
        assert not _looks_like_setup_answer(
            "skills", "What does a data analyst do day to day?")
        assert not _looks_like_setup_answer(
            "custom", "change my daily minutes to 90")

    def test_daysmins_stage(self):
        assert _looks_like_setup_answer("daysmins", "56 days")
        assert _looks_like_setup_answer(
            "daysmins", "56 days, 2 hours a day")
        assert not _looks_like_setup_answer(
            "daysmins", "What should I do today?")


# ---------------------------------------------------------------------------
# (c) + (d) Roadmap asks still start the interview.
# ---------------------------------------------------------------------------

class TestRoadmapAsksStillStartInterview:
    """Build asks and 'I want to become ...' still open the mode Q."""

    def test_build_me_a_roadmap_starts_interview(self, monkeypatch):
        user = make_user("build_interview_user")
        set_goal(user, "Data Analyst")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = run_chat(user, "build me a data analyst roadmap")
        assert result["intent"] == "ROADMAP"
        assert MODE_MARKER in result["reply"]
        assert result["options"] == ["Industry Standard", "Customised"]
        assert PendingRoadmapRequest.objects.filter(
            user=user, awaiting="mode").exists()

    def test_industry_standard_answer_proceeds(self, monkeypatch):
        user = make_user("standard_answer_user")
        set_goal(user, "Data Analyst")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        first = run_chat(user, "build me a data analyst roadmap")
        assert MODE_MARKER in first["reply"]
        # No Active roadmap yet, so "Industry Standard" builds it
        # (or asks keep-both-or-replace when one already exists).
        second = run_chat(user, "Industry Standard")
        assert second["intent"] == "ROADMAP"
        assert MODE_MARKER not in second["reply"]
        assert (second["roadmap"] is not None
                or second["confirmation"] is not None)
        if second["roadmap"] is not None:
            assert Roadmap.objects.filter(
                user=user, title="Data Analyst Roadmap").exists()

    def test_become_a_data_analyst_starts_interview(self, monkeypatch):
        user = make_user("become_interview_user")
        set_goal(user, "Data Analyst")
        set_skills(user, ["Python"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm("ROADMAP"))
        result = run_chat(user, "I want to become a data analyst")
        assert result["intent"] == "ROADMAP"
        assert MODE_MARKER in result["reply"]
        assert result["options"] == ["Industry Standard", "Customised"]

    def test_become_via_drive_setup_builds(self, monkeypatch):
        # The full customised flow still works end to end for a
        # "become" ask (the existing helper answers the setup Qs).
        user = make_user("become_drive_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm("ROADMAP"))
        result = drive_roadmap_setup(
            user, "I want to become a frontend developer")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert Roadmap.objects.filter(
            user=user, title="Frontend Developer Roadmap").exists()
