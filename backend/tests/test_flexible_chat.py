"""Tests for flexible chat (no magic phrase) + roadmap confirmation.

What they test: (a) natural phrasings route to ROADMAP without the
exact phrase "make my roadmap" — via the LLM classifier and via the
keyword path; (b) a second roadmap request with an Active roadmap
returns the replace confirmation and builds nothing, then
"Replace old roadmap" archives the old one and builds the new one
(one roadmap per user — no "keep both" any more; answering "Keep
both" keeps the current roadmap and builds nothing); the pending
question survives (GET /roadmaps/pending/) and the activate
endpoint switches the Active roadmap; (c) chat with no provider
still falls back to the canned reply, which holds no magic phrase.
No real API key is ever used: the LLM classifier is faked.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_flexible_chat.py -v
"""
import time

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.supervisor import classify_intent, classify_intent_llm
from roadmaps.models import PendingRoadmapRequest, Roadmap
from tests.test_agents import (
    drive_roadmap_setup,
    make_roadmap,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db


def _fake_llm(answer):
    """Build a fake ask_llm_with_source returning one reply (or None)."""
    def fake(prompt, system=None, role="general", http_post=None,
             fast=False):
        if answer is None:
            return None, None, None, None
        return answer, "gemini", "gemini-2.5-flash", "Gemini test"

    return fake


# ---------------------------------------------------------------------------
# (a) The LLM classifier itself: defensive parsing, never raises.
# ---------------------------------------------------------------------------

class TestLLMClassifier:
    """classify_intent_llm parses one word, or returns None."""

    def test_returns_the_word_the_llm_gave(self, monkeypatch):
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm("ROADMAP"))
        assert classify_intent_llm("I want to become a designer") == "ROADMAP"

    def test_finds_the_word_inside_a_chatty_reply(self, monkeypatch):
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm("I think this is a TASKS request."))
        assert classify_intent_llm("what should I do today?") == "TASKS"

    def test_no_valid_word_returns_none(self, monkeypatch):
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm("hello there, how can I help?"))
        assert classify_intent_llm("hello") is None

    def test_no_provider_returns_none(self, monkeypatch):
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        assert classify_intent_llm("hello") is None

    def test_llm_error_returns_none_not_raise(self, monkeypatch):
        def boom(prompt, system=None, role="general", http_post=None,
                 fast=False):
            raise RuntimeError("provider down")

        monkeypatch.setattr("agents.llm.ask_llm_with_source", boom)
        assert classify_intent_llm("hello") is None


# ---------------------------------------------------------------------------
# (a) Natural phrasings route to ROADMAP (thread needs committed data).
# ---------------------------------------------------------------------------

@pytest.mark.django_db(transaction=True)
class TestNaturalPhrasings:
    """run_chat routes plain-words roadmap asks without a magic phrase."""


    def test_become_frontend_via_llm_classifier(self, monkeypatch):
        user = make_user("become_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm("ROADMAP"))
        # The setup (mode, then minutes when needed) is
        # answered inside the helper — no style question any more.
        result = drive_roadmap_setup(
            user, "I want to become a frontend developer")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert result["confirmation"] is None
        assert Roadmap.objects.filter(
            user=user, title="Frontend Developer Roadmap").exists()

    def test_build_plan_for_data_science_keyword_path(self, monkeypatch):
        user = make_user("plan_user")
        set_skills(user, ["Python"])

        def no_llm(prompt, system=None, role="general", http_post=None):
            raise AssertionError("LLM should not be needed here")

        monkeypatch.setattr("agents.llm.ask_llm_with_source", no_llm)
        result = drive_roadmap_setup(
            user, "build me a plan for data science")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None
        assert Roadmap.objects.filter(
            user=user, title="Data Science Roadmap").exists()

    def test_learn_python_keyword_path(self, monkeypatch):
        user = make_user("learn_user")
        set_goal(user, "Backend Developer")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = drive_roadmap_setup(user, "help me learn python")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None

    def test_llm_none_falls_back_to_keyword_profile(self, monkeypatch):
        user = make_user("fallback_user")
        # A complete profile, so the profile node offers the roadmap.
        from profiles.models import Profile

        profile, _ = Profile.objects.get_or_create(user=user)
        profile.full_name = "Ayesha Khan"
        profile.goal = "Frontend Developer"
        profile.level = "Beginner"
        profile.skills = ["Python"]
        profile.save()
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = run_chat(user, "I want to become a frontend developer")
        # No provider -> the keyword result (PROFILE) stands.
        assert result["intent"] == "PROFILE"
        assert "Shall I build your roadmap now?" in result["reply"]
        assert "make my roadmap" not in result["reply"]

    def test_yes_after_profile_offer_starts_build(self, monkeypatch):
        user = make_user("yes_user")
        from chat.models import Message
        from profiles.models import Profile

        profile, _ = Profile.objects.get_or_create(user=user)
        profile.full_name = "Ayesha Khan"
        profile.goal = "Frontend Developer"
        profile.level = "Beginner"
        profile.skills = ["Python"]
        profile.save()
        Message.objects.create(
            user=user, role=Message.Role.ASSISTANT,
            text="Thanks! Your profile is complete — goal: Frontend "
                 "Developer, level: Beginner. "
                 "Shall I build your roadmap now?")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        result = drive_roadmap_setup(user, "yes")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None

    def test_show_roadmap_is_a_view_not_a_build(self):
        user = make_user("view_user")
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        # One roadmap exists already; viewing it must not build another.
        assert Roadmap.objects.filter(user=user).count() == 1
        result = run_chat(user, "show me my roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        assert "Frontend Developer Roadmap" in result["reply"]
        assert "% done" in result["reply"]
        assert Roadmap.objects.filter(user=user).count() == 1

    def test_show_roadmap_with_none_offers_a_build(self):
        user = make_user("noview_user")
        result = run_chat(user, "show me my roadmap")
        assert result["roadmap"] is None
        assert "don't have a roadmap yet" in result["reply"]

    def test_unclear_goal_asks_one_question(self):
        user = make_user("unclear_user")
        # No profile goal and no named goal in the text.
        result = run_chat(user, "make my roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        assert result["confirmation"] is None
        assert result["reply"] == (
            "Which goal do you want a roadmap for? For example: AI "
            "Engineer, Frontend Developer, Data Analyst, "
            "Cyber Security…")


# ---------------------------------------------------------------------------
# (b) Roadmap confirmation: keep both vs replace.
# ---------------------------------------------------------------------------

@pytest.mark.django_db(transaction=True)
class TestRoadmapConfirmation:
    """Second build asks first; answers build the right way."""


    def _user_with_roadmap(self, username):
        user = make_user(username)
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        old = make_roadmap(user)
        return user, old

    def _ask_second_roadmap(self, user):
        # The setup (mode, then minutes when needed) is
        # answered inside the helper — no style question any more.
        result = drive_roadmap_setup(user, "build me a backend roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        assert result["confirmation"] is not None
        assert result["confirmation"]["type"] == "roadmap"
        assert result["confirmation"]["goal"] == "Backend Developer"
        assert result["confirmation"]["days"] == 84
        assert result["confirmation"]["weeks"] == 12  # legacy alias
        assert result["confirmation"]["question"] in result["reply"]
        # Still just the old roadmap: the second one is not built yet.
        assert Roadmap.objects.filter(user=user).count() == 1
        pending = PendingRoadmapRequest.objects.filter(user=user).first()
        assert pending is not None
        assert pending.goal == "Backend Developer"
        return result

    def test_second_request_returns_confirmation_no_build(self):
        user, _old = self._user_with_roadmap("confirm_user")
        self._ask_second_roadmap(user)

    def test_keep_current_builds_nothing(self):
        """"Keep both" now means keep the current roadmap: no build.

        One roadmap per user (24 Nov 2026): there is no "keep both"
        any more. Answering with the old "Keep both" wording (still
        shown by graph.py's re-ask copy) reads as "keep the one you
        have" — the pending row is deleted, the old roadmap stays
        Active, and nothing is built.
        """
        user, old = self._user_with_roadmap("keep_user")
        self._ask_second_roadmap(user)
        result = run_chat(user, "Keep both")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        assert result["confirmation"] is None
        assert PendingRoadmapRequest.objects.filter(user=user).count() == 0
        old.refresh_from_db()
        assert old.status == "Active"  # the old roadmap stays Active
        assert Roadmap.objects.filter(user=user).count() == 1

    def test_replace_old_archives_old_roadmap(self):
        user, old = self._user_with_roadmap("replace_user")
        self._ask_second_roadmap(user)
        result = run_chat(user, "Replace old roadmap")
        assert result["roadmap"] is not None
        assert PendingRoadmapRequest.objects.filter(user=user).count() == 0
        old.refresh_from_db()
        assert old.status == "Archived"
        new = Roadmap.objects.filter(user=user).order_by("-version").first()
        assert new.version == 2
        assert new.status == "Active"

    def test_unrelated_message_keeps_pending(self):
        user, _old = self._user_with_roadmap("unrelated_user")
        self._ask_second_roadmap(user)
        result = run_chat(user, "what should I do today?")
        assert result["intent"] == "TASKS"
        assert PendingRoadmapRequest.objects.filter(user=user).count() == 1
        # The pending answer still works afterwards.
        result = run_chat(user, "Replace old roadmap")
        assert result["roadmap"] is not None

    def test_no_active_roadmap_builds_immediately(self):
        user = make_user("first_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        result = drive_roadmap_setup(user, "build me a backend roadmap")
        assert result["roadmap"] is not None
        assert result["confirmation"] is None


@pytest.mark.django_db(transaction=True)
class TestConfirmationApi:
    """POST /chat/ returns confirmation; pending + activate endpoints.

    The "Replace old roadmap" answer builds the roadmap
    synchronously, in that same request, and the reply carries the
    finished roadmap — there is no thread to wait for any more.
    """

    def _logged_in_client(self, user):
        """Log the given user in (password demo1234, PIN 123456)."""
        user.set_password("demo1234")
        user.pin_hash = make_password("123456")
        user.save(update_fields=["password", "pin_hash"])
        client = APIClient()
        resp = client.post("/api/v1/auth/login/",
                           {"username": user.username,
                            "password": "demo1234"},
                           format="json")
        assert resp.status_code == 200, resp.content
        authed = APIClient()
        authed.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        return authed

    def test_chat_confirmation_pending_and_activate(self):
        user = make_user("api_confirm_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        old = make_roadmap(user)
        client = self._logged_in_client(user)
        # Second roadmap request over chat -> the mode question first.
        resp = client.post("/api/v1/chat/",
                           {"text": "build me a backend roadmap"},
                           format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["intent"] == "ROADMAP"
        assert resp.data["roadmap"] is None
        assert resp.data["options"] == ["Industry Standard", "Customised"]
        # "Customised" drives the setup (skills + minutes are both
        # known, so no further question) and the replace
        # confirmation follows at once — there is no style question
        # any more, so no style buttons are offered.
        resp = client.post("/api/v1/chat/", {"text": "Customised"},
                           format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["roadmap"] is None
        assert resp.data["options"] is None
        assert resp.data["confirmation"]["type"] == "roadmap"
        assert resp.data["confirmation"]["goal"] == "Backend Developer"
        assert resp.data["confirmation"]["days"] == 84
        # The pending question survives (a refresh can restore it).
        pending_resp = client.get("/api/v1/roadmaps/pending/")
        assert pending_resp.status_code == 200, pending_resp.content
        assert pending_resp.data["pending"]["goal"] == "Backend Developer"
        assert pending_resp.data["pending"]["duration_days"] == 84
        # Answer "Replace old roadmap" in chat -> the roadmap builds.
        resp = client.post("/api/v1/chat/", {"text": "Replace old roadmap"},
                           format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["roadmap"] is not None
        assert resp.data["confirmation"] is None
        # The build already ran in the request: the reply carries
        # the finished roadmap, and the old roadmap is archived —
        # one roadmap per user, no "keep both" any more.
        assert resp.data["roadmap"]["title"] == "Backend Developer Roadmap"
        assert client.get("/api/v1/roadmaps/pending/").data["pending"] is None
        # One Active roadmap now; activate the old one to switch back.
        new = Roadmap.objects.filter(user=user).order_by("-version").first()
        assert new.id != old.id
        old.refresh_from_db()
        assert old.status == "Archived"
        resp = client.post(f"/api/v1/roadmaps/{old.id}/activate/", {},
                           format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Active"
        new.refresh_from_db()
        assert new.status == "Archived"
        active = client.get("/api/v1/roadmaps/active/")
        assert active.status_code == 200, active.content
        assert active.data["id"] == old.id
        # Someone else's roadmap id is a 404, not a switch.
        other = make_user("api_other_user")
        other_roadmap = make_roadmap(other)
        resp = client.post(
            f"/api/v1/roadmaps/{other_roadmap.id}/activate/", {},
            format="json")
        assert resp.status_code == 404, resp.content


# ---------------------------------------------------------------------------
# (c) No provider -> canned reply, with no magic phrase in it.
# ---------------------------------------------------------------------------

class TestCannedFallbackNoMagicPhrase:
    """Offline chat still works, and never quotes a magic phrase."""

    def test_general_fallback_has_no_magic_phrase(self, monkeypatch):
        user = make_user("canned_user")
        set_goal(user, "Backend Developer")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        result = run_chat(user, "hello, how are you?")
        assert result["intent"] == "GENERAL"
        assert result["answered_by"] is None
        assert "I can help with your learning plan" in result["reply"]
        assert "make my roadmap" not in result["reply"]

    def test_profile_complete_offer_has_no_magic_phrase(self):
        user = make_user("offer_user")
        from profiles.models import Profile

        profile, _ = Profile.objects.get_or_create(user=user)
        profile.full_name = "Ayesha Khan"
        profile.goal = "Frontend Developer"
        profile.level = "Beginner"
        profile.skills = ["Python"]
        profile.save()
        result = run_chat(user, "my goal is Data Analyst")
        assert "Shall I build your roadmap now?" in result["reply"]
        assert "make my roadmap" not in result["reply"]

    def test_no_tasks_reply_has_no_magic_phrase(self):
        user = make_user("notasks_user")
        result = run_chat(user, "what should I do today?")
        # v2 spec: a user with no goal and no roadmap is guided to
        # the Roadmap agent first (onboarding gate) instead of
        # getting a task list — and the reply still names no magic
        # phrase the user would have to type.
        assert result["intent"] == "ROADMAP"
        assert "don't have a roadmap yet" in result["reply"]
        assert "make my roadmap" not in result["reply"]

    def test_keyword_classifier_still_routes(self):
        assert classify_intent("make my roadmap") == "ROADMAP"
        assert classify_intent("build me a plan for data science") == "ROADMAP"
        assert classify_intent("help me learn python") == "ROADMAP"
