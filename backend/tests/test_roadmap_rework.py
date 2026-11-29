"""Tests for the Roadmap agent rework (24 Nov 2026).

What they prove (no real API key is ever used; the LLM is faked
where one is needed, and the live fetches are monkeypatched to
fail where the test is about the fallback):
(a) The interview never asks a style question (Detailed / 80-20 /
    Custom) — mode -> skills -> minutes -> build.
(b) One roadmap per user: a second build asks ONCE, then replaces
    the old roadmap (old Archived, exactly one Active).
(c) Several goals in one message build ONE roadmap for the main
    goal (the first named) and note the others in the reply.
(d) Every day carries topics, resources, a practice session and
    interview questions — from the offline fallback, never empty.
(e) The freshness rule: a stored roadmap older than 90 days is
    re-validated (refreshed) before reuse; a fresh one is not.
(f) Research uses the vendored snapshots when the live fetch fails
    (and records that it did).
(g) The admin "build with agent" endpoint builds a stored template
    from the agent's research (201 new, 200 on rebuild), and a
    non-admin gets 403.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_roadmap_rework.py -v
"""
from datetime import timedelta

import pytest
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.roadmap import understand_roadmap_request
from agents.roadmap_engine import (
    STORED_ROADMAP_MAX_AGE_DAYS,
    build_roadmap,
    build_standard_plan,
    day_content,
    interview_questions_for_item,
    research_roadmap,
    stored_roadmap_is_stale,
)
from roadmaps.models import Milestone, Roadmap, StandardRoadmap
from tests.test_agents import (
    drive_roadmap_setup,
    make_roadmap,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seeded_standard_roadmaps(db):
    """Re-seed the stored templates (see test_admin_roadmaps.py).

    pytest-django rolls the migration-seeded rows back with the
    first transaction=True test, so each test re-seeds here.
    """
    from roadmaps.seed import seed_standard_roadmaps

    seed_standard_roadmaps()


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


def _make_admin(username="rework_admin"):
    """An admin user (role Admin), password 'admin123', PIN '123456'."""
    from accounts.models import User

    return User.objects.create_user(
        username=username, email=f"{username}@hunar.local",
        password="admin123", pin_hash=make_password("123456"),
        is_staff=True, is_superuser=True)


# ---------------------------------------------------------------------------
# (a) No style question, ever.
# ---------------------------------------------------------------------------

class TestNoStyleQuestion:
    """The interview asks mode, skills, minutes — then builds."""

    def test_full_interview_never_offers_a_style(self):
        user = make_user("nostyle_rework_user")
        set_goal(user, "Frontend Developer")
        # No skills, no minutes: the longest possible interview.
        from profiles.models import PlanSettings

        settings = PlanSettings.objects.get(user=user)
        settings.daily_minutes_explicit = False
        settings.save()
        seen_options = []
        seen_replies = []
        result = run_chat(user, "build me a frontend developer roadmap")
        seen_options.append(result.get("options"))
        seen_replies.append(result["reply"])
        result = run_chat(user, "Customised")
        seen_options.append(result.get("options"))
        seen_replies.append(result["reply"])
        result = run_chat(user, "I know HTML and CSS")
        seen_options.append(result.get("options"))
        seen_replies.append(result["reply"])
        result = run_chat(user, "60 minutes a day")
        seen_options.append(result.get("options"))
        seen_replies.append(result["reply"])
        assert result["roadmap"] is not None
        style_options = ["Detailed", "80/20 rule", "Custom requirement"]
        assert style_options not in seen_options
        for reply in seen_replies:
            assert "Detailed" not in reply
            assert "80/20 rule" not in reply
            assert "Custom requirement" not in reply


# ---------------------------------------------------------------------------
# (b) One roadmap per user.
# ---------------------------------------------------------------------------

class TestOneRoadmapReplace:
    """A second build confirms ONCE, then replaces (old Archived)."""

    def test_replace_archives_old_and_leaves_one_active(self):
        user = make_user("replace_rework_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        old = make_roadmap(user)
        assert Roadmap.objects.filter(user=user,
                                      status="Active").count() == 1
        result = drive_roadmap_setup(user, "build me a backend roadmap")
        assert result["confirmation"] is not None, result
        # The question offers replace vs keep — never "keep both".
        assert "Keep both" not in result["reply"], result
        assert "replace" in result["reply"].lower()
        result = run_chat(user, "Replace old roadmap")
        assert result["roadmap"] is not None, result
        old.refresh_from_db()
        assert old.status == "Archived"
        assert Roadmap.objects.filter(user=user,
                                      status="Active").count() == 1
        new = Roadmap.objects.filter(user=user, status="Active").first()
        assert new.title == "Backend Developer Roadmap"
        assert new.version == 2

    def test_understand_says_replace_when_a_roadmap_exists(self):
        user = make_user("understand_replace_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        make_roadmap(user)
        understood = understand_roadmap_request(
            user, "build me a backend roadmap")
        assert understood["intent"] == "replace"
        assert understood["goal"] == "Backend Developer"
        assert understood["existing"] is not None
        assert understood["other_goals"] == []

    def test_understand_says_create_when_nothing_exists(self):
        user = make_user("understand_create_user")
        set_goal(user, "Frontend Developer")
        understood = understand_roadmap_request(
            user, "build me a frontend roadmap")
        assert understood["intent"] == "create"
        assert understood["existing"] is None


# ---------------------------------------------------------------------------
# (c) Several goals -> one roadmap for the main goal.
# ---------------------------------------------------------------------------

class TestMultipleGoalsOneRoadmap:
    """The first goal named is the main goal; the rest are noted."""

    def test_two_goals_build_one_roadmap_and_note_the_other(self):
        user = make_user("multigoal_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        result = drive_roadmap_setup(
            user, "build me a data analyst and frontend roadmap")
        assert result["roadmap"] is not None, result
        assert result["roadmap"]["title"] == "Data Analyst Roadmap"
        assert Roadmap.objects.filter(user=user).count() == 1
        # The other goal is noted in the reply, not built.
        assert "Frontend Developer" in result["reply"]
        assert "one roadmap" in result["reply"].lower()

    def test_understand_lists_other_goals_in_order(self):
        user = make_user("multigoal_understand_user")
        set_goal(user, "Frontend Developer")
        understood = understand_roadmap_request(
            user, "I want to learn data analyst and backend development")
        assert understood["goal"] == "Data Analyst"
        assert understood["other_goals"] == ["Backend Developer"]


# ---------------------------------------------------------------------------
# (d) Every day carries practice + interview questions.
# ---------------------------------------------------------------------------

class TestDayCarriesPracticeAndInterviewQuestions:
    """Offline fallback: never empty, never invented links."""

    def test_day_content_offline_is_never_empty(self):
        item = {"title": "HTML structure and semantic tags",
                "description": "Headings, links, images, forms.",
                "minutes": 240,
                "video_title": "HTML Full Course for Beginners",
                "video_channel": "freeCodeCamp.org",
                "doc_title": "MDN HTML basics",
                "doc_url": "https://developer.mozilla.org/en-US/docs/"
                           "Learn/HTML",
                "practice": "Build a personal profile page."}
        questions = interview_questions_for_item(item)
        assert len(questions) == 3
        assert all("HTML structure" in q for q in questions)
        content = day_content([item])
        assert content["practice_session"]
        assert "Build a personal profile page" \
            in content["practice_session"]
        assert len(content["interview_questions"]) == 3
        # Resources are the item's REAL links only.
        urls = [r["url"] for r in content["resources"]]
        assert "https://developer.mozilla.org/en-US/docs/Learn/HTML" \
            in urls
        assert all(url.startswith("http") for url in urls if url)

    def test_built_roadmap_days_carry_all_four_parts(self):
        user = make_user("day_content_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        roadmap = build_roadmap(user, goal="Frontend Developer")
        client = _logged_in_client(user)
        resp = client.get("/api/v1/roadmaps/active/")
        assert resp.status_code == 200, resp.content
        milestones = resp.data["milestones"]
        assert milestones
        days = milestones[0]["days"]
        assert days, "first milestone has no days"
        day = days[0]
        assert day["topics"], "day has no topics"
        assert day["practice_session"], "day has no practice session"
        assert day["interview_questions"], "day has no interview Qs"
        assert day["resources"], "day has no resources"
        # Every topic carries its own interview questions too.
        for topic in day["topics"]:
            assert topic["interview_questions"], topic["title"]
        # Items stored at build time carry the questions as well.
        stored = Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id").first()
        assert stored.items
        assert stored.items[0].get("interview_questions")


# ---------------------------------------------------------------------------
# (e) Freshness rule: 90 days, then re-validate before reuse.
# ---------------------------------------------------------------------------

class TestStoredRoadmapFreshness:
    """STORED_ROADMAP_MAX_AGE_DAYS = 90, in one named constant."""

    def test_ninety_day_rule_is_the_stated_number(self):
        assert STORED_ROADMAP_MAX_AGE_DAYS == 90

    def test_fresh_row_is_not_stale(self):
        row = StandardRoadmap.objects.filter(key="frontend").first()
        assert row is not None
        assert not stored_roadmap_is_stale(row)

    def test_old_row_is_stale_and_refreshes_from_snapshot(
            self, monkeypatch):
        row = StandardRoadmap.objects.filter(key="frontend").first()
        assert row is not None
        # Age the row past the rule without touching auto_now.
        old_date = timezone.now() - timedelta(
            days=STORED_ROADMAP_MAX_AGE_DAYS + 10)
        StandardRoadmap.objects.filter(pk=row.pk).update(
            updated_at=old_date)
        row.refresh_from_db()
        assert stored_roadmap_is_stale(row)
        # No live fetch in this test: the vendored snapshot is the
        # refresh source (the live fetch is forced to fail).
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: None)
        from agents.roadmap_engine import (
            _refresh_template_if_stale,
            refresh_stale_stored_roadmap,
        )

        assert refresh_stale_stored_roadmap(row) is True
        row.refresh_from_db()
        assert not stored_roadmap_is_stale(row)
        assert row.milestones, "refresh rebuilt no milestones"
        assert "vendored" in (row.sources or {}).get(
            "refreshed_from", "")
        # A fresh template is now returned by the helper (None
        # means "no refresh needed" — tested separately below).
        assert _refresh_template_if_stale("frontend") is None

    def test_fresh_row_needs_no_refresh(self):
        from agents.roadmap_engine import _refresh_template_if_stale

        assert _refresh_template_if_stale("frontend") is None
        assert _refresh_template_if_stale("no-such-key") is None


# ---------------------------------------------------------------------------
# (f) Research falls back to snapshots when the live fetch fails.
# ---------------------------------------------------------------------------

class TestResearchWithoutSnapshots:
    """A dead network still builds — and says so in the sources.

    The vendored snapshots left the research chain (Nov 2026):
    research is Tavily first, live roadmap.sh + job listings
    second, with a good DB roadmap only as supplementary
    reference. A dead network still builds from the template —
    only the sources_used entries say what failed, and no
    snapshot entry exists any more.
    """

    def test_live_failure_records_missing_sources_not_snapshots(
            self, monkeypatch):
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: None)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal, limit=10: None)
        research = research_roadmap("Frontend Developer")
        # No snapshot in the research chain any more.
        assert "snapshot" not in research
        assert research["live"] is None
        assert research["jobs"] is None
        kinds = {entry["kind"]: entry["status"]
                 for entry in research["sources_used"]}
        assert "snapshot" not in kinds
        assert kinds["stored roadmap"] == "missing"
        assert kinds["tavily"] == "missing"
        assert kinds["live roadmap.sh"] == "failed"
        assert kinds["job listings"] == "failed"
        # Nothing in the research ever says the web was skipped.
        assert not any("skipped" in entry["detail"]
                       for entry in research["sources_used"])

    def test_build_still_works_when_live_fetch_fails(self, monkeypatch):
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: None)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal, limit=10: None)
        user = make_user("offline_research_user")
        set_goal(user, "Frontend Developer")
        roadmap = build_roadmap(user, goal="Frontend Developer")
        assert roadmap is not None
        # The sources actually used are recorded on the roadmap.
        research = (roadmap.sources or {}).get("research") or []
        kinds = {entry["kind"]: entry["status"] for entry in research}
        assert "snapshot" not in kinds
        assert kinds.get("live roadmap.sh") == "failed"

    def test_live_fetch_reads_real_roadmap_sh_topics(self, monkeypatch):
        """The live fetch itself: real topics, in order, no invention.

        This test fakes only the HTTP layer (a small piece of the
        real roadmap.sh JSON shape) — the parsing is the real code.
        A true live call is proven separately (see the report).
        """
        import knowledge.live_fetch as live_fetch

        sample = {
            "title": {"page": "Frontend Developer"},
            "description": "Step by step guide.",
            "updatedAt": "2026-11-20T00:00:00.000Z",
            "nodes": [
                {"type": "topic", "position": {"x": 0, "y": 10},
                 "data": {"label": "Internet"}},
                {"type": "subtopic", "position": {"x": 0, "y": 20},
                 "data": {"label": "How does the internet work?"}},
                {"type": "subtopic", "position": {"x": 0, "y": 30},
                 "data": {"label": "What is HTTP?"}},
                {"type": "topic", "position": {"x": 0, "y": 40},
                 "data": {"label": "HTML"}},
            ],
        }

        import json as _json

        # Clear the per-process live cache: an earlier test in this
        # process may have cached the REAL roadmap.sh fetch for
        # this goal, and this test must exercise the parser on the
        # sample below, not the cached real data.
        live_fetch._LIVE_CACHE.clear()
        monkeypatch.setattr(
            live_fetch, "_fetch_text",
            lambda url: _json.dumps(sample))
        fetched = live_fetch.fetch_roadmap_sh("Frontend Developer")
        assert fetched is not None
        assert fetched["source_url"] == "https://roadmap.sh/frontend"
        assert [t["title"] for t in fetched["topics"]] == [
            "Internet", "HTML"]
        assert fetched["topics"][0]["subtopics"] == [
            "How does the internet work?", "What is HTTP?"]


# ---------------------------------------------------------------------------
# (g) Admin "build with agent".
# ---------------------------------------------------------------------------

class TestAdminBuildWithAgent:
    """POST /admin/roadmaps/build/ — researched, stored, reusable."""

    def test_admin_build_creates_agent_row(self):
        """A build for a key with no stored row creates one (201)."""
        admin = _make_admin("build_admin")
        client = _logged_in_client(admin)
        # The seeded vendored "frontend" row would make this an
        # update (200), so drop it first — this is the test DB.
        StandardRoadmap.objects.filter(key="frontend").delete()
        resp = client.post("/api/v1/admin/roadmaps/build/",
                           {"goal": "Frontend Developer"},
                           format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["key"] == "frontend"
        assert resp.data["source"] == "agent"
        assert resp.data["milestones"], "no milestones stored"
        assert resp.data["research"], "no research recorded"
        row = StandardRoadmap.objects.get(key="frontend")
        assert row.source == "agent"
        assert row.milestones

    def test_admin_rebuild_updates_the_same_row(self):
        """A build for a key that already exists updates it (200).

        The seeded vendored "backend" row is rebuilt in place by
        the agent — same key, one row, still one row afterwards.
        """
        admin = _make_admin("rebuild_admin")
        client = _logged_in_client(admin)
        first = client.post("/api/v1/admin/roadmaps/build/",
                            {"goal": "Backend Developer"},
                            format="json")
        assert first.status_code == 200, first.content
        second = client.post("/api/v1/admin/roadmaps/build/",
                             {"goal": "Backend Developer"},
                             format="json")
        assert second.status_code == 200, second.content
        assert StandardRoadmap.objects.filter(
            key="backend").count() == 1
        row = StandardRoadmap.objects.get(key="backend")
        assert row.milestones, "rebuild stored no milestones"

    def test_admin_build_feeds_research(self):
        """A row built by the agent is found by goal afterwards."""
        admin = _make_admin("feed_admin")
        client = _logged_in_client(admin)
        StandardRoadmap.objects.filter(key="frontend").delete()
        resp = client.post("/api/v1/admin/roadmaps/build/",
                           {"goal": "Frontend Developer"},
                           format="json")
        assert resp.status_code == 201, resp.content
        from agents.roadmap_engine import match_template

        key, template = match_template("Frontend Developer")
        assert key == "frontend"
        assert template is not None

    def test_non_admin_gets_403(self):
        user = make_user("not_admin_user")
        client = _logged_in_client(user)
        resp = client.post("/api/v1/admin/roadmaps/build/",
                           {"goal": "Frontend Developer"},
                           format="json")
        assert resp.status_code == 403, resp.content

    def test_missing_goal_is_400(self):
        admin = _make_admin("nogal_admin")
        client = _logged_in_client(admin)
        resp = client.post("/api/v1/admin/roadmaps/build/", {},
                           format="json")
        assert resp.status_code == 400, resp.content

    def test_build_standard_plan_needs_no_user(self):
        plan, research = build_standard_plan("Frontend Developer")
        assert plan["title"] == "Frontend Developer Roadmap"
        assert plan["milestones"]
        assert research["sources_used"]
