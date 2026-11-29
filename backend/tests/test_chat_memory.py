"""Tests for chat memory + multi-agent context.

What they test:
(1) a goal stated in ANY message ("my goal is AI Engineer") is
    saved to the Profile at once and used by a later "build my
    roadmap" that names no goal;
(2) the GENERAL LLM system prompt carries the profile goal AND the
    recent conversation, so follow-ups can be answered from memory;
(3) "make it 8 weeks" / "60 minutes a day" edits a pending roadmap
    request instead of building anything, keeping the confirmation open;
(4) the intent classifier with previous-message context still
    returns None safely (fake provider -> keyword intent stands).

No real API key is ever used: the LLM is faked throughout.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_chat_memory.py -q
"""
import time

import pytest
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.supervisor import classify_intent_llm
from chat.models import Message
from profiles.models import Profile
from roadmaps.models import PendingRoadmapRequest, Roadmap
from tests.test_agents import (
    drive_roadmap_setup,
    make_roadmap,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db(transaction=True)




def _fake_llm_none(prompt, system=None, role="general", http_post=None,
                   fast=False):
    """A provider that never answers (no key configured)."""
    return None, None, None, None


class TestGoalRememberedAcrossMessages:
    """(1) A goal from one message is used by a later roadmap build."""

    def test_goal_stated_once_then_build_with_no_goal(self):
        user = make_user("memory_goal_user")
        # Message 1 only states the goal — no roadmap ask in it.
        result = run_chat(user, "my goal is AI Engineer")
        assert result["intent"] == "PROFILE"
        profile = Profile.objects.get(user=user)
        assert profile.goal == "Ai Engineer"
        # Message 2 names no goal at all — the remembered one is used.
        # The chat asks the mode first ("Industry Standard or
        # Customised?") — "Customised" keeps the skills-first flow —
        # then for skills (none are known yet)...
        result = run_chat(user, "build my roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        assert result.get("options") == ["Industry Standard", "Customised"]
        result = run_chat(user, "Customised")
        assert "skills" in result["reply"]
        # ...then for the daily minutes — and then it builds, naming
        # the remembered goal. There is no style question any more:
        # the minutes answer is followed at once by the build, under
        # the goal's canonical template name ("AI Engineer"): the
        # profile still stores the goal as stated ("Ai Engineer",
        # see above), but the reply uses the matched template's own
        # name, so a typo or odd capitalisation in the stored goal
        # never leaks into what the user reads.
        result = run_chat(user, "I know Python")
        assert result["roadmap"] is None
        assert "minutes a day" in result["reply"]
        result = run_chat(user, "60 minutes a day")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert "AI Engineer" in result["reply"]
        assert Roadmap.objects.filter(user=user).exists()

    def test_new_goals_are_recognised(self):
        # "AI Engineer" etc. must be known goals, or the sentence
        # above would fall back to a guessed goal instead.
        from agents.profile_intake import extract_profile_fields

        for sentence, goal in [
            ("my goal is AI Engineer", "Ai Engineer"),
            ("my goal is ML Engineer", "Ml Engineer"),
            ("my goal is machine learning engineer",
             "Machine Learning Engineer"),
            ("my goal is cyber security engineer",
             "Cyber Security Engineer"),
            ("my goal is cyber security", "Cyber Security"),
            ("my goal is data scientist", "Data Scientist"),
            ("my goal is mobile developer", "Mobile Developer"),
        ]:
            assert extract_profile_fields(sentence).get("goal") == goal, sentence


class TestGeneralPromptCarriesMemory:
    """(2) The GENERAL system prompt has the goal + recent messages."""

    def test_system_prompt_has_goal_and_previous_message(self, monkeypatch):
        user = make_user("memory_prompt_user")
        set_goal(user, "Backend Developer")
        # Earlier conversation: the user already said this once.
        Message.objects.create(
            user=user, role=Message.Role.USER,
            text="I am learning Python")
        Message.objects.create(
            user=user, role=Message.Role.ASSISTANT,
            text="Great — Python is a good start.")
        seen = {}

        def fake(prompt, system=None, role="general", http_post=None,
                 fast=False):
            # The intent classifier asks for one word; the chat reply
            # asks for a real answer. Tell them apart by the system.
            if system and "intent classifier" in system:
                seen["classifier_prompt"] = prompt
                return "GENERAL", "gemini", "gemini-2.5-flash", "Gemini test"
            seen["system"] = system
            return ("You told me you are learning Python.",
                    "gemini", "gemini-2.5-flash", "Gemini test")

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake)
        result = run_chat(user, "remind me what I told you earlier")
        assert result["intent"] == "GENERAL"
        assert result["answered_by"] is not None
        system = seen["system"]
        # The profile goal is in the prompt...
        assert "Backend Developer" in system
        # ...and so is what the user said in an earlier message.
        assert "I am learning Python" in system
        # The classifier saw the previous message as context too.
        assert "I am learning Python" in seen["classifier_prompt"]


class TestPendingFollowUpEdits:
    """(3) "make it 56 days" edits the pending request, builds nothing."""

    def _user_with_pending(self, username):
        """A user with an Active roadmap + a pending second request."""
        user = make_user(username)
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        make_roadmap(user)
        result = drive_roadmap_setup(user, "build me a backend roadmap")
        assert result["confirmation"] is not None
        assert result["roadmap"] is None
        # The confirmation question as the last assistant message,
        # exactly as the chat view saves it after a real POST /chat/.
        Message.objects.create(
            user=user, role=Message.Role.ASSISTANT, text=result["reply"])
        return user

    def test_make_it_56_days_updates_pending_no_build(self):
        user = self._user_with_pending("pending_days_user")
        result = run_chat(user, "make it 56 days")
        assert result["roadmap"] is None
        # Still just the one old roadmap: the edit built nothing.
        assert Roadmap.objects.filter(user=user).count() == 1
        pending = PendingRoadmapRequest.objects.get(user=user)
        assert pending.duration_days == 56
        # The confirmation is still open: the reply confirms the new
        # values and asks the replace/keep question again.
        assert result["confirmation"] is not None
        assert "56 days" in result["reply"]
        assert "Keep old" in result["reply"]

    def test_bare_yes_means_replace(self):
        # A bare "yes" to "shall I replace it?" means replace: the
        # new roadmap builds and the old one is archived (one
        # roadmap per user — there is no ambiguous re-ask any more).
        user = self._user_with_pending("pending_yes_user")
        result = run_chat(user, "yes")
        assert result["roadmap"] is not None
        assert result["confirmation"] is None
        assert Roadmap.objects.filter(
            user=user, status=Roadmap.Status.ACTIVE).count() == 1
        assert Roadmap.objects.filter(
            user=user, status=Roadmap.Status.ARCHIVED).count() == 1
        assert not PendingRoadmapRequest.objects.filter(
            user=user).exists()

    def test_make_it_8_weeks_still_converts_to_days(self):
        # A legacy "8 weeks" edit still works: 8 weeks = 56 days.
        user = self._user_with_pending("pending_weeks_user")
        result = run_chat(user, "make it 8 weeks")
        assert result["roadmap"] is None
        pending = PendingRoadmapRequest.objects.get(user=user)
        assert pending.duration_days == 56
        assert "56 days" in result["reply"]

    def test_minutes_a_day_updates_pending_no_build(self):
        user = self._user_with_pending("pending_minutes_user")
        result = run_chat(user, "make it 56 days")
        assert (PendingRoadmapRequest.objects.get(user=user)
                .duration_days == 56)
        result = run_chat(user, "60 minutes a day")
        assert result["roadmap"] is None
        assert Roadmap.objects.filter(user=user).count() == 1
        pending = PendingRoadmapRequest.objects.get(user=user)
        assert pending.duration_days == 56  # the earlier edit is kept
        assert pending.daily_minutes == 60
        assert "60 minutes a day" in result["reply"]

    def test_months_and_hours_are_converted(self):
        user = self._user_with_pending("pending_convert_user")
        result = run_chat(user, "make it 2 months, 2 hours a day")
        assert result["roadmap"] is None
        pending = PendingRoadmapRequest.objects.get(user=user)
        assert pending.duration_days == 56  # 2 months = 56 days
        assert pending.daily_minutes == 120  # 2 hours = 120 minutes


class TestClassifierContextIsNoneSafe:
    """(4) Previous-message context never breaks the None fallback."""

    def test_classifier_none_with_previous_message(self, monkeypatch):
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_none)
        assert classify_intent_llm(
            "hello", previous_message="build me a roadmap") is None
        assert classify_intent_llm("hello") is None

    def test_keyword_intent_stands_when_llm_returns_none(self, monkeypatch):
        user = make_user("memory_fallback_user")
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.full_name = "Ayesha Khan"
        profile.goal = "Frontend Developer"
        profile.level = "Beginner"
        profile.skills = ["Python"]
        profile.save()
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm_none)
        # Keywords say PROFILE ("I want to become..."); the LLM says
        # nothing, so the keyword result stands — with context or not.
        result = run_chat(user, "I want to become a frontend developer")
        assert result["intent"] == "PROFILE"
        assert "Shall I build your roadmap now?" in result["reply"]
