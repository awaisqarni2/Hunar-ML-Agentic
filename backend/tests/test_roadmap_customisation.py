"""Tests for the 4 changes of 20 Nov 2026 (Phase 4, second round).

(a) Style 80/20 builds a shorter plan than Detailed for the same goal.
(b) Chat asks for skills when none are known, and uses saved skills.
(c) Milestone Details: sequenced topics, cached on second call, with an
    offline fallback to the milestone's own items.
(d) After a roadmap build/replan, today's tasks come from the NEW
    roadmap, and GET /tasks/week/ covers 7 days (past, today, upcoming).

No real API key is ever used: the LLM is faked.
"""
import json
import time
from datetime import date, timedelta

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.roadmap_engine import TEMPLATES, apply_style
from agents.tools import save_roadmap
from roadmaps.models import Milestone, PendingRoadmapRequest, Roadmap
from tasks.models import DailyTask
from tests.test_agents import (
    drive_roadmap_setup,
    make_roadmap,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db

TODAY = date.today()




def _logged_in_client(user):
    """Log the given user in (password demo1234, PIN 123456)."""
    user.set_password("demo1234")
    user.pin_hash = make_password("123456")
    user.save(update_fields=["password", "pin_hash"])
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": user.username, "password": "demo1234"},
                       format="json")
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return authed


def _item_count(roadmap):
    """Total study items across all milestones of a roadmap."""
    return sum(len(m["items"]) for m in Milestone.objects.filter(
        roadmap=roadmap).values("items"))


# ---------------------------------------------------------------------------
# (a) 80/20 is shorter than Detailed for the same goal.
# ---------------------------------------------------------------------------

class TestStyleEightyTwenty:
    """apply_style trims; a real build with style=80_20 is shorter."""

    def test_apply_style_keeps_only_the_first_fifth(self):
        template = TEMPLATES["frontend"]
        detailed = apply_style(template, "detailed")
        trimmed = apply_style(template, "80_20")
        detailed_items = sum(len(m["items"]) for m in detailed["milestones"])
        trimmed_items = sum(len(m["items"]) for m in trimmed["milestones"])
        assert trimmed_items < detailed_items
        # Every milestone still has at least one item (never emptied).
        assert all(m["items"] for m in trimmed["milestones"])
        # The kept item is the FIRST one — the foundation topic.
        assert trimmed["milestones"][0]["items"][0]["title"] == \
            template["milestones"][0]["items"][0]["title"]

    def test_engine_build_80_20_shorter_than_detailed(self):
        user_a = make_user("style_a_user")
        set_goal(user_a, "Frontend Developer")
        from agents.roadmap_engine import build_roadmap

        roadmap_a = build_roadmap(user_a, goal="Frontend Developer", style="detailed")
        assert roadmap_a is not None
        assert roadmap_a.style == "detailed"

        user_b = make_user("style_b_user")
        set_goal(user_b, "Frontend Developer")
        roadmap_b = build_roadmap(user_b, goal="Frontend Developer", style="80_20")
        assert roadmap_b is not None
        assert roadmap_b.style == "80_20"
        assert _item_count(roadmap_b) < _item_count(roadmap_a)

    def test_every_milestone_carries_guidance(self):
        """Mistakes to avoid + effective way are stored per milestone."""
        user = make_user("guidance_user")
        roadmap = make_roadmap(user)
        for milestone in Milestone.objects.filter(roadmap=roadmap):
            assert milestone.mistakes_to_avoid, milestone.title
            assert milestone.effective_way, milestone.title
        # ...and the Roadmap API shows them.
        client = _logged_in_client(user)
        resp = client.get("/api/v1/roadmaps/active/")
        assert resp.status_code == 200, resp.content
        for milestone in resp.data["milestones"]:
            assert milestone["mistakes_to_avoid"]
            assert milestone["effective_way"]


# ---------------------------------------------------------------------------
# (b) Skills-first chat: ask when unknown, use them when known.
# ---------------------------------------------------------------------------

@pytest.mark.django_db(transaction=True)
class TestSkillsFirstChat:
    """The setup asks skills, then minutes, then builds — no style
    question any more (24 Nov 2026)."""

    def test_asks_for_skills_when_none_known(self):
        user = make_user("noskills_user")
        set_goal(user, "Frontend Developer")
        # A fresh user has never picked daily minutes: undo the
        # "minutes chosen" flag set_goal() sets, so the flow must
        # ask the minutes question.
        from profiles.models import PlanSettings

        settings = PlanSettings.objects.get(user=user)
        settings.daily_minutes_explicit = False
        settings.save()
        result = run_chat(user, "build me a frontend developer roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is None
        # The mode question comes first now: "Customised" keeps the
        # skills-first flow this test drives.
        assert result.get("options") == ["Industry Standard", "Customised"]
        result = run_chat(user, "Customised")
        assert "skills" in result["reply"]
        assert Roadmap.objects.filter(user=user).count() == 0
        pending = PendingRoadmapRequest.objects.get(user=user)
        assert pending.awaiting == "skills"
        # Answering the skills question moves on to the minutes
        # question (a fresh user has no daily minutes set yet).
        result = run_chat(user, "I know HTML and CSS")
        assert result["roadmap"] is None
        assert "minutes a day" in result["reply"]
        pending.refresh_from_db()
        assert pending.awaiting == "minutes"
        # Answering the minutes question builds at once — there is
        # no style question any more, and no style options are ever
        # offered. The new roadmap is recorded with style "custom".
        result = run_chat(user, "60 minutes a day")
        assert result["roadmap"] is not None
        assert result.get("options") is None
        assert "Detailed" not in result["reply"]
        roadmap = Roadmap.objects.filter(user=user).order_by(
            "-version").first()
        assert roadmap.style == "custom"

    def test_uses_saved_skills_without_asking(self):
        user = make_user("hasskills_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        result = run_chat(user, "build me a frontend developer roadmap")
        # The mode question comes first now: "Customised" keeps the
        # skills-first flow this test drives.
        assert result.get("options") == ["Industry Standard", "Customised"]
        result = run_chat(user, "Customised")
        # No skills question and no style question: with skills and
        # minutes both known, the roadmap builds at once.
        assert "skills" not in result["reply"]
        assert "Detailed" not in result["reply"]
        assert result["roadmap"] is not None
        roadmap = Roadmap.objects.filter(user=user).order_by(
            "-version").first()
        assert roadmap.style == "custom"

    def test_interview_never_asks_a_style_question(self):
        """No reply in the whole interview offers a style choice.

        The style question (Detailed / 80-20 / Custom) was removed
        24 Nov 2026: the interview asks mode, then skills/minutes
        when unknown, then builds. A user with everything known
        goes mode -> build with no other question at all.
        """
        user = make_user("nostyle_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        replies = []
        result = run_chat(user, "build me a frontend developer roadmap")
        replies.append(result)
        result = run_chat(user, "Customised")
        replies.append(result)
        assert result["roadmap"] is not None
        for step in replies:
            assert step.get("options") != [
                "Detailed", "80/20 rule", "Custom requirement"]
            assert "80/20 rule" not in step["reply"]
            assert "Custom requirement" not in step["reply"]


# ---------------------------------------------------------------------------
# (c) Milestone Details: LLM topics, cached; offline fallback.
# ---------------------------------------------------------------------------

def _fake_details_llm(calls):
    """Fake ask_llm_with_source returning a DETAILED guide as JSON.

    Main topics, each with ALL its sub-topics in order — resources
    are only supporting material. The fake answers as a model whose
    name ("gemini-2.5-pro") must NEVER leak into the reply payload.
    """
    guide = {
        "why_it_matters": "HTML and CSS are what every frontend job "
                          "screens for first.",
        "sequence": [
            {"topic": "HTML elements",
             "description": "The building blocks of every page.",
             "subtopics": ["Semantic tags: header, main, footer, article",
                           "Forms and inputs",
                           "Links, images and accessibility basics"],
             "resources": [{"title": "HTML Crash Course",
                            "url": "https://www.youtube.com/watch?"
                                   "v=UB1O30fR-EE", "kind": "video"}]},
            {"topic": "CSS layout",
             "description": "Flexbox and Grid, in that order.",
             "subtopics": ["The box model",
                           "Flexbox rows and columns",
                           "Grid areas and responsive grids"],
             "resources": [{"title": "MDN CSS layout",
                            "url": "https://developer.mozilla.org/en-US/"
                                   "docs/Learn/CSS/CSS_layout",
                            "kind": "doc"}]},
            {"topic": "Responsive design",
             "description": "Make it work on a phone first.",
             "subtopics": ["Media queries",
                           "Fluid units and images",
                           "Mobile-first testing"],
             "resources": [{"title": "Responsive Design",
                            "url": "https://www.youtube.com/watch?"
                                   "v=srvUrASNj0s", "kind": "video"}]},
        ],
        "mistakes_to_avoid": "Skipping semantic tags and jumping "
                             "straight to frameworks.",
        "effective_way": "Build one small page per topic and check "
                         "it on a phone.",
    }

    def fake(prompt, system=None, role="general", http_post=None,
             fast=False):
        calls.append(prompt)
        return json.dumps(guide), "gemini", "gemini-2.5-pro", "Gemini test"

    return fake


# Model/provider names that must NEVER appear in anything Hunar
# shows the user (chat replies, details payloads).
_MODEL_NAMES = ("gemini", "gpt", "groq", "claude", "anthropic",
                "openai", "2.5-pro", "2.5-flash", "Answered by")


def _assert_no_model_name(payload):
    """Fail when any model/provider name leaked into user output."""
    text = json.dumps(payload)
    for name in _MODEL_NAMES:
        assert name.lower() not in text.lower(), name


@pytest.mark.django_db(transaction=True)
class TestMilestoneDetails:
    """POST .../milestones/<index>/details/ researches, then caches."""

    def test_details_return_topics_with_subtopics_and_cache(self, monkeypatch):
        user = make_user("details_user")
        roadmap = make_roadmap(user)
        client = _logged_in_client(user)
        calls = []
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_details_llm(calls))
        url = f"/api/v1/roadmaps/{roadmap.id}/milestones/0/details/"
        resp = client.post(url, {}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["source"] == "llm"
        # The guide is detailed, not generic: every main topic
        # carries its sub-topics, in order, and resources are only
        # supporting material underneath them.
        sequence = resp.data["sequence"]
        assert [t["topic"] for t in sequence] == [
            "HTML elements", "CSS layout", "Responsive design"]
        for topic in sequence:
            assert topic["subtopics"], topic
            assert len(topic["subtopics"]) >= 3
            assert topic["resources"]  # supporting, not the content
        assert resp.data["why_it_matters"]
        assert resp.data["mistakes_to_avoid"]
        assert resp.data["effective_way"]
        _assert_no_model_name(resp.data)
        assert len(calls) == 1
        # Second click: instant, from the cache — no second LLM call.
        resp = client.post(url, {}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["source"] == "cached"
        assert [t["topic"] for t in resp.data["sequence"]] == [
            "HTML elements", "CSS layout", "Responsive design"]
        assert len(calls) == 1
        milestone = Milestone.objects.filter(roadmap=roadmap).order_by(
            "order", "id").first()
        assert milestone.details  # the cache lives on the row

    def test_old_shape_cache_is_regenerated(self, monkeypatch):
        """A cached plain topic list (no sub-topics) is NOT reused.

        Old caches hold the video-only shape: a list of topics with
        no subtopics. The next click must research the detailed
        guide instead of serving the generic list.
        """
        user = make_user("old_shape_user")
        roadmap = make_roadmap(user)
        milestone = Milestone.objects.filter(roadmap=roadmap).order_by(
            "order", "id").first()
        milestone.details = [
            {"title": "HTML elements", "description": "The basics.",
             "resources": [{"title": "HTML Crash Course",
                            "url": "https://www.youtube.com/watch?"
                                   "v=UB1O30fR-EE", "kind": "video"}]}]
        milestone.save(update_fields=["details"])
        client = _logged_in_client(user)
        calls = []
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_details_llm(calls))
        url = f"/api/v1/roadmaps/{roadmap.id}/milestones/0/details/"
        resp = client.post(url, {}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["source"] == "llm"  # regenerated, not cached
        assert len(calls) == 1
        assert all(t["subtopics"] for t in resp.data["sequence"])
        milestone.refresh_from_db()
        assert isinstance(milestone.details, dict)
        assert all(t["subtopics"]
                   for t in milestone.details["sequence"])

    def test_offline_fallback_returns_the_milestones_items(self, monkeypatch):
        user = make_user("offline_details_user")
        roadmap = make_roadmap(user)
        client = _logged_in_client(user)
        monkeypatch.setattr(
            "agents.llm.ask_llm_with_source",
            lambda p, system=None, role="general", http_post=None:
            (None, None, None, None))
        url = f"/api/v1/roadmaps/{roadmap.id}/milestones/0/details/"
        resp = client.post(url, {}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["source"] == "offline"
        milestone = Milestone.objects.filter(roadmap=roadmap).order_by(
            "order", "id").first()
        item_titles = [item["title"] for item in milestone.items]
        sequence = resp.data["sequence"]
        assert [t["topic"] for t in sequence] == item_titles
        # Even offline, every topic lists the sub-topics to cover.
        for topic in sequence:
            assert topic["subtopics"], topic

    def test_wrong_user_or_bad_index_is_404(self):
        user = make_user("details_404_user")
        roadmap = make_roadmap(user)
        client = _logged_in_client(user)
        resp = client.post(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/99/details/",
            {}, format="json")
        assert resp.status_code == 404, resp.content
        other = make_user("details_404_other")
        other_client = _logged_in_client(other)
        resp = other_client.post(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/0/details/",
            {}, format="json")
        assert resp.status_code == 404, resp.content


# ---------------------------------------------------------------------------
# (d) Tasks follow the roadmap; the week view covers 7 days.
# ---------------------------------------------------------------------------

@pytest.mark.django_db(transaction=True)
class TestTasksFollowRoadmapAndWeek:
    """Build/replace/replan refreshes today's tasks; week = 7 days."""

    def _week(self, client):
        resp = client.get("/api/v1/tasks/week/")
        assert resp.status_code == 200, resp.content
        return resp.data["days"]

    def _today_titles(self, client):
        days = self._week(client)
        today = [d for d in days if d["is_today"]]
        assert len(today) == 1
        return [t["title"] for t in today[0]["tasks"]]

    def _active_item_titles(self, client):
        resp = client.get("/api/v1/roadmaps/active/")
        assert resp.status_code == 200, resp.content
        return [item["title"] for m in resp.data["milestones"]
                for item in m["items"]]

    def test_build_then_replace_then_replan_refresh_today(self):
        user = make_user("week_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        client = _logged_in_client(user)
        # 1. Build the frontend roadmap in chat.
        result = drive_roadmap_setup(
            user, "build me a frontend developer roadmap")
        assert result["roadmap"] is not None
        # The week covers 7 days: 3 past, today, 3 upcoming.
        days = self._week(client)
        assert len(days) == 7
        assert [d["date"] for d in days] == [
            (TODAY + timedelta(days=offset)).isoformat()
            for offset in range(-3, 4)]
        # Today's tasks come from the frontend roadmap's items.
        titles = self._today_titles(client)
        assert titles, "today has no tasks after the build"
        assert set(titles) <= set(self._active_item_titles(client))
        # 2. Replace it with a backend roadmap (a new build).
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Backend Developer", "weeks": 12,
                            "daily_minutes": 120}, format="json")
        assert resp.status_code == 201, resp.content
        active = client.get("/api/v1/roadmaps/active/")
        assert active.data["title"] == "Backend Developer Roadmap"
        # Today's tasks are now from the NEW roadmap — no stale
        # frontend tasks left as "today". (The backend roadmap does
        # have one "Basic frontend knowledge: HTML and CSS" item of
        # its own, so the stale check looks for React, which only
        # the frontend roadmap teaches.)
        titles = self._today_titles(client)
        assert titles
        assert set(titles) <= set(self._active_item_titles(client))
        assert not any("React" in t for t in titles)
        # The week still covers 7 days after the replace.
        assert len(self._week(client)) == 7
        # 3. Replan the backend roadmap: today's tasks refresh again
        #    from the rebuilt roadmap.
        roadmap_id = active.data["id"]
        resp = client.post(
            f"/api/v1/roadmaps/{roadmap_id}/update/",
            {"reason_text": "I want more focus on databases"},
            format="json")
        assert resp.status_code == 201, resp.content
        titles = self._today_titles(client)
        assert titles
        assert set(titles) <= set(self._active_item_titles(client))
        assert len(self._week(client)) == 7

    def test_week_assigns_ahead_when_days_move_on(self):
        """A week endpoint with no future tasks assigns them first."""
        user = make_user("week_ahead_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        result = drive_roadmap_setup(
            user, "build me a frontend developer roadmap")
        client = _logged_in_client(user)
        # Wipe the future tasks: the week call must rebuild them.
        DailyTask.objects.filter(
            user=user, status="Pending", date__gte=TODAY).delete()
        days = self._week(client)
        assert len(days) == 7
        future = [d for d in days if d["date"] >= TODAY.isoformat()]
        assert any(d["tasks"] for d in future)


# ---------------------------------------------------------------------------
# (e) Hunar never names the model in its output.
# ---------------------------------------------------------------------------

class TestNeverNamesTheModel:
    """No provider/model name in a chat reply or a details payload.

    The API may still return answered_by for internal use (see
    test_agents.TestGeneralChatUsesLLM), but the text Hunar shows
    the user must never say which model answered or researched it.
    """

    def test_chat_reply_text_never_names_the_model(self, monkeypatch):
        user = make_user("no_model_name_user")
        set_goal(user, "Backend Developer")

        def fake_llm(prompt, system=None, role="general", http_post=None,
                     fast=False):
            return ("Hello! Happy to chat about backend work.",
                    "gemini", "gemini-2.5-flash", "Gemini main")

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_llm)
        result = run_chat(user, "hello, how are you?")
        assert result["intent"] == "GENERAL"
        _assert_no_model_name({"reply": result["reply"]})

    def test_details_payload_never_names_the_model(self, monkeypatch):
        """The researched guide carries no model name either."""
        user = make_user("details_no_model_user")
        roadmap = make_roadmap(user)
        client = _logged_in_client(user)
        calls = []
        monkeypatch.setattr("agents.llm.ask_llm_with_source",
                            _fake_details_llm(calls))
        url = f"/api/v1/roadmaps/{roadmap.id}/milestones/0/details/"
        resp = client.post(url, {}, format="json")
        assert resp.status_code == 200, resp.content
        _assert_no_model_name(resp.data)
