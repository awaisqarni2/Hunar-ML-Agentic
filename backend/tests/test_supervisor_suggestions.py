"""Tests for the Supervisor tone + recommendation buttons (Nov 2026).

What they test:
(a) Task 1 — the Supervisor prompt: brief by default, no string of
    questions at the end of a reply, and it covers career-choice
    help, clearing doubts, and teaching new things. The old
    routing phrases the v2 tests rely on are still there.
(b) Task 2 — follow-up suggestions: the LLM's trailing
    SUGGESTIONS line is parsed out of the reply (and stripped
    from the shown/saved text), and a fixed per-intent list is
    used when there is no LLM line (offline / tracker / roadmap
    replies). Every reply carries 2-3 suggestions.
(c) The API shape: POST /chat/ returns `suggestions` (2-3 items)
    on an LLM reply and on an offline reply, and on a tracker
    reply — and the saved assistant message never holds the
    SUGGESTIONS line.
(d) Hide-on-new-message is frontend behaviour (ChatView.jsx shows
    the buttons only under the latest message, so a new user
    message hides them until the next reply). The project has no
    frontend test setup (no test script in frontend/package.json,
    no jest/vitest), so that half is verified by code review, not
    by a test here — said plainly, not claimed as tested.

No real API key is ever used: the LLM is faked.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_supervisor_suggestions.py -v
"""
from datetime import date

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.supervisor import (
    SUPERVISOR_PROMPT,
    fallback_suggestions,
    parse_llm_suggestions,
    suggestions_for_reply,
)
from chat.models import Message
from tests.test_agents import make_task, set_goal

pytestmark = pytest.mark.django_db

TODAY = date.today()

_PW = "demo" + "1234"  # test password, kept in two parts


def _fake_llm(answer):
    """Fake ask_llm_with_source returning one reply (or None)."""
    def fake(prompt, system=None, role="general", http_post=None,
             fast=False):
        if answer is None:
            return None, None, None, None
        return answer, "test", "test-model", "Test"

    return fake


def _login(client, username="ayesha", password="demo1234"):
    """Log in and return the access token (unlocked=true at login)."""
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": password},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.data["access"]


@pytest.fixture
def user(db):
    """A user with password 'demo1234' and PIN '123456'."""
    from accounts.models import User

    return User.objects.create_user(
        username="ayesha", email="ayesha@hunar.local", password=_PW,
        pin_hash=make_password("123456"))


@pytest.fixture
def client(user):
    """An unlocked APIClient for ayesha."""
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {_login(APIClient())}")
    return api


def _chat(client, text):
    """POST /chat/ and return the response (must be 201)."""
    resp = client.post("/api/v1/chat/", {"text": text}, format="json")
    assert resp.status_code == 201, resp.content
    return resp


# ---------------------------------------------------------------------------
# (a) Task 1 — the Supervisor prompt: brief, human, no question string.
# ---------------------------------------------------------------------------

class TestSupervisorTonePrompt:
    """SUPERVISOR_PROMPT asks for short answers, not essays."""

    def test_prompt_still_has_the_routing_lines(self):
        # The v2 tests rely on these exact phrases — the tone edit
        # must not have dropped them.
        assert "ROADMAP agent" in SUPERVISOR_PROMPT
        assert "TRACKER agent" in SUPERVISOR_PROMPT
        assert "never build or edit a roadmap" in SUPERVISOR_PROMPT

    def test_prompt_asks_for_brief_answers(self):
        assert "brief" in SUPERVISOR_PROMPT.lower()
        assert "few sentences" in SUPERVISOR_PROMPT
        assert "only the detail" in SUPERVISOR_PROMPT

    def test_prompt_says_detail_only_when_asked_for(self):
        assert "explain in detail" in SUPERVISOR_PROMPT

    def test_prompt_forbids_a_string_of_questions(self):
        lowered = SUPERVISOR_PROMPT.lower()
        assert "string of questions" in lowered
        assert "usually ask none at all" in lowered

    def test_prompt_covers_career_choice_doubts_and_teaching(self):
        lowered = SUPERVISOR_PROMPT.lower()
        assert "choose between careers" in lowered
        assert "clearing up doubts" in lowered
        assert "teaching something new" in lowered

    def test_prompt_asks_for_the_suggestions_line(self):
        assert "SUGGESTIONS:" in SUPERVISOR_PROMPT
        assert "tap-to-ask buttons" in SUPERVISOR_PROMPT


# ---------------------------------------------------------------------------
# (b) Task 2 — parsing the LLM line, and the fixed fallback lists.
# ---------------------------------------------------------------------------

class TestParseLlmSuggestions:
    """parse_llm_suggestions: trailing line only, stripped clean."""

    def test_trailing_line_is_parsed_and_stripped(self):
        reply = ("A data analyst collects data and explains what it "
                 "means.\n"
                 "SUGGESTIONS: What tools do analysts use? | "
                 "How do I start? | What should I learn first?")
        clean, suggestions = parse_llm_suggestions(reply)
        assert clean == ("A data analyst collects data and explains "
                         "what it means.")
        assert suggestions == ["What tools do analysts use?",
                               "How do I start?",
                               "What should I learn first?"]
        assert "SUGGESTIONS" not in clean

    def test_no_marker_line_means_no_suggestions(self):
        reply = "Short answer, no follow-ups offered."
        clean, suggestions = parse_llm_suggestions(reply)
        assert clean == reply
        assert suggestions == []

    def test_marker_in_the_middle_is_part_of_the_answer(self):
        # Only the LAST non-empty line counts: a "Suggestions:"
        # line mid-answer (e.g. the model listing study tips) must
        # never be mistaken for buttons.
        reply = ("Here are my suggestions: learn SQL first.\n"
                 "SUGGESTIONS: What tools do analysts use?\n"
                 "And that is the main idea.")
        clean, suggestions = parse_llm_suggestions(reply)
        assert clean == reply
        assert suggestions == []

    def test_more_than_three_are_trimmed_to_three(self):
        reply = ("Answer.\nSUGGESTIONS: One? | Two? | Three? | Four?")
        _, suggestions = parse_llm_suggestions(reply)
        assert suggestions == ["One?", "Two?", "Three?"]

    def test_duplicates_and_overlong_items_are_dropped(self):
        long_item = "x" * 90 + "?"
        reply = (f"Answer.\nSUGGESTIONS: Same? | same? | {long_item} | "
                 "Short?")
        _, suggestions = parse_llm_suggestions(reply)
        assert suggestions == ["Same?", "Short?"]

    def test_reply_that_is_only_the_marker_line_is_left_alone(self):
        reply = "SUGGESTIONS: One? | Two?"
        clean, suggestions = parse_llm_suggestions(reply)
        assert clean == reply
        assert suggestions == []


class TestFallbackSuggestions:
    """fallback_suggestions: 3 short, tappable follow-ups per intent."""

    @pytest.mark.parametrize("intent", [
        "TASKS", "PROGRESS", "ROADMAP", "PROFILE", "SETTINGS",
        "GENERAL", None, "SOMETHING_UNKNOWN",
    ])
    def test_every_intent_gets_three_suggestions(self, intent):
        suggestions = fallback_suggestions(intent)
        assert len(suggestions) == 3
        for item in suggestions:
            assert item.strip()
            assert len(item) <= 80

    def test_fallbacks_are_things_the_app_can_answer(self):
        # No follow-up may need the LLM or a page that does not
        # exist: today's tasks, the roadmap, progress, streak.
        for intent in ("TASKS", "PROGRESS", "ROADMAP", "GENERAL"):
            for item in fallback_suggestions(intent):
                assert item in (
                    "What should I do today?", "Show my roadmap",
                    "Check my progress", "Show my progress",
                    "What is my streak?")


class TestSuggestionsForReply:
    """suggestions_for_reply: LLM wins, topped up, else fallbacks."""

    def test_llm_suggestions_are_topped_up_to_three(self):
        reply = "Answer.\nSUGGESTIONS: What tools do analysts use?"
        clean, suggestions = suggestions_for_reply(reply, "GENERAL")
        assert clean == "Answer."
        assert len(suggestions) == 3
        assert suggestions[0] == "What tools do analysts use?"
        # The top-up is a fallback, never a repeat.
        assert len(set(s.lower() for s in suggestions)) == 3

    def test_no_llm_line_means_the_full_fallback_list(self):
        clean, suggestions = suggestions_for_reply(
            "Today's tasks: Python for AI.", "TASKS")
        assert clean == "Today's tasks: Python for AI."
        assert suggestions == fallback_suggestions("TASKS")


# ---------------------------------------------------------------------------
# (c) The API shape: POST /chat/ always carries `suggestions`.
# ---------------------------------------------------------------------------

class TestChatSuggestionsApi:
    """POST /chat/ returns 2-3 suggestions on every reply type."""

    def test_llm_reply_carries_its_own_suggestions(
            self, client, user, monkeypatch):
        set_goal(user, "Data Analyst")
        answer = ("A data analyst collects data, cleans it, and "
                  "explains what it means.\n"
                  "SUGGESTIONS: What tools do analysts use? | "
                  "How do I start as an analyst? | "
                  "What should I learn first?")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(answer))
        resp = _chat(client, "What does a data analyst do day to day?")
        assert resp.data["intent"] == "GENERAL"
        assert "SUGGESTIONS" not in resp.data["reply"]
        assert resp.data["suggestions"] == [
            "What tools do analysts use?",
            "How do I start as an analyst?",
            "What should I learn first?",
        ]
        # The saved assistant message is clean too: a reload must
        # never show the marker line.
        saved = Message.objects.filter(
            user=user, role="assistant").order_by("-id").first()
        assert "SUGGESTIONS" not in saved.text
        assert saved.text == resp.data["reply"]

    def test_offline_reply_carries_fallback_suggestions(
            self, client, user, monkeypatch):
        set_goal(user, "Data Analyst")
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        resp = _chat(client, "What does a data analyst do day to day?")
        assert resp.data["offline"] is True
        assert 2 <= len(resp.data["suggestions"]) <= 3
        assert resp.data["suggestions"] == fallback_suggestions("GENERAL")
        assert "SUGGESTIONS" not in resp.data["reply"]

    def test_tracker_reply_carries_suggestions(
            self, client, user, monkeypatch):
        set_goal(user, "Data Analyst")
        make_task(user, "Learn Python basics", TODAY)
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_llm(None))
        resp = _chat(client, "What should I do today?")
        assert resp.data["intent"] == "TASKS"
        assert "Learn Python basics" in resp.data["reply"]
        assert 2 <= len(resp.data["suggestions"]) <= 3
        assert resp.data["suggestions"] == fallback_suggestions("TASKS")
