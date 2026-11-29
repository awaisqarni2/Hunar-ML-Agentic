"""Tests for the roadmap generate queue + phases serializer (Nov 2026).

What they prove:
1. Migration 0009: Roadmap has updated_at (set on create, bumped
   on save) and the RoadmapGeneration queue model exists.
2. POST /roadmaps/generate/ creates a queue row and builds the
   roadmap synchronously (202, row done, roadmap attached); when
   the service raises ValueError the row ends failed with a 400
   and a plain message. Bad input (no goal, days out of range)
   is a 400 too.
3. The POST is throttled: the 6th build in an hour is a 429.
4. PATCH /roadmaps/<id>/progress/ marks one item's tasks Done /
   back to Pending (never deletes them) and returns the fresh
   overall progress; another user's roadmap is a 404 and a bad
   item index is a 400.
5. RoadmapSerializer carries phases (exact keys), overall_progress
   and estimated_duration_weeks; module done/progress follow the
   real task statuses. It also returns sources as a flat list of
   {kind, url, status, detail} objects for every stored shape, so
   the Roadmap page renders readable lines, never raw JSON.
6. GET /roadmaps/generate/ + /latest/ return only the requesting
   user's rows; /latest/ is a 404 when the user has none.

The generation service (agents.roadmap_engine.
generate_roadmap_for_user) is mocked in most tests here — so
those tests prove the queue + endpoints, not the service itself.
One test (test_real_service_builds_exactly_one_row) uses the
REAL service, and proves the view + service leave exactly ONE
queue row per POST.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_roadmap_generate_api.py -v
"""
from datetime import date, timedelta
import json
from unittest.mock import patch

import pytest
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from roadmaps.models import Milestone, Roadmap, RoadmapGeneration
from roadmaps.serializers import RoadmapSerializer
from tasks.models import DailyTask
from tests.test_agents import make_roadmap, make_user

pytestmark = pytest.mark.django_db

TODAY = date.today()


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    """Wipe the throttle cache around every test.

    The generate POST is throttled per user id, and the test DB
    reuses user ids across tests (rolled-back rows) — without
    this, one test's builds would count against the next test's
    user and a 400 check could come back as a 429 instead.
    """
    cache.clear()
    yield
    cache.clear()


def _client_for(user):
    """An APIClient sending this user's JWT (password demo1234)."""
    user.pin_hash = make_password("123456")
    user.save(update_fields=["pin_hash"])
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": user.username, "password": "demo1234"},
                       format="json")
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return authed


def _fake_generate(user, **kwargs):
    """Stand-in for the generation service: build a real roadmap."""
    return make_roadmap(user)


def _make_task(user, title, status=DailyTask.Status.PENDING, day=None,
               milestone=None):
    """Create one DailyTask row directly."""
    return DailyTask.objects.create(
        user=user, milestone=milestone, title=title,
        date=day or TODAY, minutes=60, status=status)


# ---------------------------------------------------------------------------
# 1. Migration 0009: updated_at + RoadmapGeneration
# ---------------------------------------------------------------------------

class TestMigration0009:
    """Roadmap.updated_at exists and moves on save."""

    def test_updated_at_exists_and_changes_on_save(self):
        user = make_user("gen_mig_user")
        roadmap = Roadmap.objects.create(
            user=user, title="Data Analyst Roadmap", total_days=84)
        assert roadmap.updated_at is not None
        assert "updated_at" in [f.name for f in Roadmap._meta.get_fields()]
        # Force the stored value into the past, then save: auto_now
        # must bump it back to (about) now.
        old = timezone.now() - timedelta(days=1)
        Roadmap.objects.filter(id=roadmap.id).update(updated_at=old)
        roadmap.refresh_from_db()
        assert roadmap.updated_at == old
        roadmap.title = "Data Analyst Roadmap v2"
        roadmap.save()
        assert roadmap.updated_at > old

    def test_generation_row_defaults(self):
        user = make_user("gen_row_user")
        row = RoadmapGeneration.objects.create(user=user, goal="Designer")
        assert row.status == "queued"
        assert row.current_step == ""
        assert row.steps == []
        assert row.roadmap is None
        assert row.error == ""
        assert row.created_at is not None
        assert row.updated_at is not None


# ---------------------------------------------------------------------------
# 2. POST /roadmaps/generate/ — happy path, failure, validation
# ---------------------------------------------------------------------------

class TestGenerateEndpoint:
    """The generate queue: 202 on success, 400 on service failure."""

    def test_happy_path_returns_done_row_with_roadmap(self):
        user = make_user("gen_happy_user")
        client = _client_for(user)
        with patch("agents.roadmap_engine.generate_roadmap_for_user",
                   side_effect=_fake_generate, create=True) as mocked:
            resp = client.post("/api/v1/roadmaps/generate/",
                               {"goal": "Data Analyst"}, format="json")
        assert resp.status_code == 202, resp.content
        assert resp.data["status"] == "done"
        assert resp.data["goal"] == "Data Analyst"
        assert resp.data["roadmap"] is not None
        assert resp.data["error"] == ""
        # The service got the goal + the defaults (84 days, 60 min).
        _, kwargs = mocked.call_args
        assert kwargs["goal"] == "Data Analyst"
        assert kwargs["days"] == 84
        assert kwargs["daily_minutes"] == 60
        # The row in the DB agrees with the reply.
        row = RoadmapGeneration.objects.get(id=resp.data["id"])
        assert row.status == "done"
        assert row.roadmap_id == resp.data["roadmap"]

    def test_real_service_builds_exactly_one_row(self, monkeypatch):
        """HTTP level: the view + the real service make ONE row.

        The view creates the queue row and passes it to the
        service, so a POST must not leave a second row behind.
        Live fetches are stubbed to fail (fast, deterministic) —
        the template build for Frontend Developer does not need
        the network, and no Tavily key is set in the test env.
        """
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_roadmap_sh",
            lambda goal: None)
        monkeypatch.setattr(
            "knowledge.live_fetch.fetch_job_requirements",
            lambda goal, limit=10: None)
        user = make_user("gen_real_user")
        client = _client_for(user)
        resp = client.post("/api/v1/roadmaps/generate/",
                           {"goal": "Frontend Developer"}, format="json")
        assert resp.status_code == 202, resp.content
        assert resp.data["status"] == "done"
        assert resp.data["roadmap"] is not None
        # Exactly one row: the view's row IS the service's row.
        rows = list(RoadmapGeneration.objects.filter(user=user))
        assert len(rows) == 1
        assert rows[0].id == resp.data["id"]
        assert rows[0].status == "done"
        assert rows[0].roadmap_id == resp.data["roadmap"]
        assert rows[0].steps
        assert all(step["status"] == "done"
                   for step in rows[0].steps)
        # And GET /latest/ returns that same row, not a second one.
        latest = client.get("/api/v1/roadmaps/generate/latest/")
        assert latest.status_code == 200, latest.content
        assert latest.data["id"] == rows[0].id

    def test_happy_path_passes_options_through(self):
        user = make_user("gen_opts_user")
        client = _client_for(user)
        with patch("agents.roadmap_engine.generate_roadmap_for_user",
                   side_effect=_fake_generate, create=True) as mocked:
            resp = client.post("/api/v1/roadmaps/generate/",
                               {"goal": "Designer", "days": 28,
                                "daily_minutes": 30, "level": "beginner",
                                "hours_per_week": 5}, format="json")
        assert resp.status_code == 202, resp.content
        _, kwargs = mocked.call_args
        assert kwargs["days"] == 28
        assert kwargs["daily_minutes"] == 30
        assert kwargs["level"] == "beginner"
        assert kwargs["hours_per_week"] == 5

    def test_failure_path_returns_400_and_failed_row(self):
        user = make_user("gen_fail_user")
        client = _client_for(user)
        with patch("agents.roadmap_engine.generate_roadmap_for_user",
                   side_effect=ValueError("No template for that goal."),
                   create=True):
            resp = client.post("/api/v1/roadmaps/generate/",
                               {"goal": "Underwater Basket Weaving"},
                               format="json")
        assert resp.status_code == 400, resp.content
        assert "No template for that goal." in resp.data["detail"]
        assert resp.data["generation"]["status"] == "failed"
        row = RoadmapGeneration.objects.get(id=resp.data["generation"]["id"])
        assert row.status == "failed"
        assert row.error == "No template for that goal."
        assert row.roadmap is None

    def test_missing_goal_and_bad_days_are_400(self):
        user = make_user("gen_bad_user")
        client = _client_for(user)
        with patch("agents.roadmap_engine.generate_roadmap_for_user",
                   side_effect=_fake_generate, create=True):
            resp = client.post("/api/v1/roadmaps/generate/", {},
                               format="json")
            assert resp.status_code == 400, resp.content
            resp = client.post("/api/v1/roadmaps/generate/",
                               {"goal": "Designer", "days": 3},
                               format="json")
            assert resp.status_code == 400, resp.content
            resp = client.post("/api/v1/roadmaps/generate/",
                               {"goal": "Designer", "daily_minutes": 5},
                               format="json")
            assert resp.status_code == 400, resp.content
        # No queue rows were created by the rejected requests.
        assert RoadmapGeneration.objects.filter(user=user).count() == 0


# ---------------------------------------------------------------------------
# 3. Throttle: 5 builds an hour, the 6th is a 429
# ---------------------------------------------------------------------------

class TestGenerateThrottle:
    """POST /roadmaps/generate/ allows 5 an hour per user."""

    def test_sixth_post_in_an_hour_is_429(self):
        user = make_user("gen_throttle_user")
        client = _client_for(user)
        with patch("agents.roadmap_engine.generate_roadmap_for_user",
                   side_effect=_fake_generate, create=True):
            codes = []
            for _ in range(6):
                resp = client.post("/api/v1/roadmaps/generate/",
                                   {"goal": "Data Analyst"}, format="json")
                codes.append(resp.status_code)
        assert codes == [202, 202, 202, 202, 202, 429], codes
        # Only the 5 allowed builds made queue rows.
        assert RoadmapGeneration.objects.filter(user=user).count() == 5


# ---------------------------------------------------------------------------
# 4. PATCH /roadmaps/<id>/progress/ — mark one item Done / Pending
# ---------------------------------------------------------------------------

class TestProgressEndpoint:
    """Progress marks the item's real tasks; never deletes them."""

    def test_done_then_pending_moves_tasks_and_progress(self):
        user = make_user("gen_prog_user")
        client = _client_for(user)
        roadmap = make_roadmap(user)
        milestone = roadmap.milestones.order_by("order", "id").first()
        # small_plan: 3 items, all Pending to start with.
        _make_task(user, "HTML structure", milestone=milestone)
        _make_task(user, "CSS layout", milestone=milestone)
        _make_task(user, "JS functions", milestone=milestone)
        url = f"/api/v1/roadmaps/{roadmap.id}/progress/"

        resp = client.patch(url, {"milestone_id": milestone.id,
                                  "item_index": 0, "done": True},
                            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmap_id"] == roadmap.id
        assert resp.data["milestone_id"] == milestone.id
        assert resp.data["item_index"] == 0
        assert resp.data["done"] is True
        # 1 of 3 items Done now.
        assert resp.data["overall_progress"] == pytest.approx(1 / 3)
        assert DailyTask.objects.get(title="HTML structure").status == "Done"
        assert DailyTask.objects.get(title="CSS layout").status == "Pending"

        # Back to Pending: the task stays, only its status moves.
        resp = client.patch(url, {"milestone_id": milestone.id,
                                  "item_index": 0, "done": False},
                            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["overall_progress"] == pytest.approx(0.0)
        task = DailyTask.objects.get(title="HTML structure")
        assert task.status == "Pending"
        assert DailyTask.objects.filter(title="HTML structure").count() == 1

    def test_other_users_roadmap_is_404_and_bad_index_is_400(self):
        user = make_user("gen_prog_owner")
        other = make_user("gen_prog_other")
        client = _client_for(other)
        roadmap = make_roadmap(user)
        milestone = roadmap.milestones.order_by("order", "id").first()

        resp = client.patch(f"/api/v1/roadmaps/{roadmap.id}/progress/",
                            {"milestone_id": milestone.id,
                             "item_index": 0, "done": True}, format="json")
        assert resp.status_code == 404, resp.content

        owner_client = _client_for(user)
        resp = owner_client.patch(
            f"/api/v1/roadmaps/{roadmap.id}/progress/",
            {"milestone_id": milestone.id, "item_index": 99, "done": True},
            format="json")
        assert resp.status_code == 400, resp.content
        resp = owner_client.patch(
            f"/api/v1/roadmaps/{roadmap.id}/progress/",
            {"milestone_id": 999999, "item_index": 0, "done": True},
            format="json")
        assert resp.status_code == 404, resp.content


# ---------------------------------------------------------------------------
# 5. Phases serializer shape (+ the GET roadmap endpoint returns it)
# ---------------------------------------------------------------------------

class TestPhasesSerializer:
    """phases / overall_progress / estimated_duration_weeks."""

    def test_phases_shape_and_progress_follow_tasks(self):
        user = make_user("gen_phase_user")
        roadmap = make_roadmap(user)  # small_plan: 14 days, 2 phases
        first = roadmap.milestones.order_by("order", "id").first()
        _make_task(user, "HTML structure", DailyTask.Status.DONE,
                   milestone=first)
        _make_task(user, "CSS layout", milestone=first)

        data = RoadmapSerializer(roadmap).data
        assert data["estimated_duration_weeks"] == 2  # ceil(14 / 7)
        assert data["overall_progress"] == pytest.approx(1 / 3)
        assert data["updated_at"] is not None

        phases = data["phases"]
        assert len(phases) == 2
        assert set(phases[0].keys()) == {
            "phase_number", "title", "description", "duration_weeks",
            "duration_days", "progress", "modules"}
        assert phases[0]["phase_number"] == 1
        assert phases[1]["phase_number"] == 2
        assert phases[0]["duration_weeks"] == 1  # ceil(7 / 7)
        assert phases[0]["duration_days"] == 7
        # Phase 1 holds 2 items, 1 of them Done.
        assert phases[0]["progress"] == pytest.approx(0.5)
        assert phases[1]["progress"] == pytest.approx(0.0)

        module = phases[0]["modules"][0]
        assert set(module.keys()) == {
            "module_number", "title", "description", "estimated_hours",
            "difficulty", "prerequisites", "topics", "resources",
            "outcomes", "project", "done", "progress", "days"}
        assert module["module_number"] == 1
        assert module["title"] == "HTML structure"
        assert module["estimated_hours"] == pytest.approx(1.0)  # 60 min
        assert module["difficulty"] == "beginner"
        assert module["prerequisites"] == []
        assert module["outcomes"] == []
        assert module["project"] == ""
        assert module["done"] is True
        assert module["progress"] == pytest.approx(1.0)
        assert isinstance(module["topics"], list)
        # The doc link is derived (no stored resources): MDN is not
        # a known-free host, so is_free is False.
        assert {
            "title": "MDN HTML",
            "url": "https://developer.mozilla.org/en-US/docs/Learn/HTML",
            "type": "docs", "is_free": False} in module["resources"]
        # The module's days are get_days() entries carrying it.
        assert len(module["days"]) >= 1
        assert all(any(t["index"] == 0 for t in day["topics"])
                   for day in module["days"])
        assert set(module["days"][0].keys()) == {
            "day_number", "date", "topics", "practice_session",
            "interview_questions", "resources",
            # Missed-day roll-forward (Nov 2026): "status" is
            # "planned" normally, "carried" when the day was
            # missed and its topics moved on (carried_to_day).
            "status", "carried_to_day", "learn_summary", "day_docs", "day_video"}

        second = phases[0]["modules"][1]
        assert second["done"] is False
        assert second["progress"] == pytest.approx(0.0)

    def test_phases_use_stored_module_fields_when_present(self):
        user = make_user("gen_phase_stored_user")
        roadmap = Roadmap.objects.create(
            user=user, title="Custom Roadmap", total_days=7)
        Milestone.objects.create(
            roadmap=roadmap, title="Phase One", order=0,
            items=[{
                "title": "Deep topic", "description": "Hard stuff.",
                "minutes": 90, "estimated_hours": 2.5,
                "difficulty": "advanced",
                "prerequisites": ["Basics"],
                "outcomes": ["Can build X"],
                "project": "Build a small app.",
                "subtopics": ["Part one", "Part two"],
                "resources": [{"title": "Guide",
                               "url": "https://roadmap.sh/frontend",
                               "type": "docs", "is_free": True}],
                "video_title": "Intro", "video_channel": "Acme",
                "video_url": "https://www.youtube.com/watch?v=abc",
            }])
        data = RoadmapSerializer(roadmap).data
        module = data["phases"][0]["modules"][0]
        assert module["estimated_hours"] == pytest.approx(2.5)
        assert module["difficulty"] == "advanced"
        assert module["prerequisites"] == ["Basics"]
        assert module["outcomes"] == ["Can build X"]
        assert module["project"] == "Build a small app."
        assert module["topics"] == ["Part one", "Part two"]
        # Stored resources win over the derived doc/video links.
        assert {
            "title": "Guide", "url": "https://roadmap.sh/frontend",
            "type": "docs", "is_free": True} in module["resources"]
        assert module["done"] is False  # no tasks yet
        assert module["progress"] == pytest.approx(0.0)
        assert data["estimated_duration_weeks"] == 1

    def test_get_roadmap_returns_phases(self):
        user = make_user("gen_phase_get_user")
        client = _client_for(user)
        roadmap = make_roadmap(user)
        resp = client.get(f"/api/v1/roadmaps/{roadmap.id}/")
        assert resp.status_code == 200, resp.content
        assert "phases" in resp.data
        assert "overall_progress" in resp.data
        assert "estimated_duration_weeks" in resp.data
        assert resp.data["estimated_duration_weeks"] == 2


# ---------------------------------------------------------------------------
# 5b. Sources: the API returns readable entries, never raw JSON.
# ---------------------------------------------------------------------------

class TestSourcesSerializer:
    """RoadmapSerializer.sources is a flat list of objects.

    The bug (seen live 24 Nov 2026): the Sources section on the
    Roadmap page printed raw JSON —
    {"kind":"stored roadmap","url":"","status":"missing","detail":
    "no agent-built roadmap for this goal…"} — instead of a
    readable line. Cause: the build stores sources as a DICT
    (roadmap_sh URL, counts, channel/doc names, plus a "research"
    key holding the {kind, url, status, detail} entries), the
    serializer passed that dict through untouched, and the page's
    render fell back to JSON.stringify(entry) for every entry with
    no title. These tests prove the API now sends a flat list of
    {kind, url, status, detail} objects for every stored shape, so
    the page can render "kind — status — detail" with the URL as
    a link — and that a stored JSON string still comes back as
    objects, not as a string the page would print raw.
    """

    # The exact stored shape a real build writes (see
    # agents/roadmap_engine.generate_roadmap_for_user): the
    # template's named sources plus the research entries.
    STORED_SOURCES = {
        "roadmap_sh": "https://roadmap.sh/data-analyst",
        "job_posts_counted": 95,
        "youtube_channels": ["freeCodeCamp.org", "Alex The Analyst"],
        "docs": ["Pandas Docs", "PostgreSQL Docs"],
        "research": [
            {"kind": "stored roadmap", "url": "", "status": "missing",
             "detail": "no agent-built roadmap for this goal"},
            {"kind": "live roadmap.sh",
             "url": "https://roadmap.sh/data-analyst.json",
             "status": "used",
             "detail": "live roadmap.sh (10 topics, updated 2026-11-24)"},
        ],
    }

    def _roadmap_with_sources(self, user, sources):
        roadmap = make_roadmap(user)
        roadmap.sources = sources
        roadmap.save(update_fields=["sources"])
        return roadmap

    def test_stored_dict_becomes_list_of_objects(self):
        user = make_user("gen_sources_dict_user")
        roadmap = self._roadmap_with_sources(
            user, dict(self.STORED_SOURCES))
        data = RoadmapSerializer(roadmap).data
        sources = data["sources"]
        assert isinstance(sources, list), sources
        assert sources, "sources must not come back empty"
        for entry in sources:
            assert isinstance(entry, dict), entry
            assert set(entry) == {"kind", "url", "status", "detail"}
        # The research entries survive intact, as objects.
        by_kind = {entry["kind"]: entry for entry in sources}
        stored = by_kind["stored roadmap"]
        assert stored["status"] == "missing"
        assert stored["detail"] == "no agent-built roadmap for this goal"
        assert stored["url"] == ""
        live = by_kind["live roadmap.sh"]
        assert live["status"] == "used"
        assert live["url"] == "https://roadmap.sh/data-analyst.json"
        # The template's own sources become readable entries too.
        assert by_kind["roadmap.sh"]["url"] == \
            "https://roadmap.sh/data-analyst"
        assert by_kind["job posts counted"]["detail"] == "95"
        assert "freeCodeCamp.org" in by_kind["youtube channels"]["detail"]
        # Nothing in the reply is a JSON string of an entry: the
        # page renders each entry's fields, so no entry's VALUE may
        # itself be a '{"kind":...}' blob (a stringified entry).
        for entry in sources:
            for value in entry.values():
                assert '{"kind"' not in str(value), entry

    def test_json_string_and_plain_strings_become_objects(self):
        user = make_user("gen_sources_string_user")
        # A whole sources value stored as one JSON string.
        roadmap = self._roadmap_with_sources(
            user, json.dumps([{"kind": "tavily", "url": "",
                               "status": "missing",
                               "detail": "no Tavily key set"}]))
        sources = RoadmapSerializer(roadmap).data["sources"]
        assert sources == [{"kind": "tavily", "url": "",
                            "status": "missing",
                            "detail": "no Tavily key set"}]
        # A list mixing a plain URL, a {title, url} entry (LLM
        # drafts) and a JSON string of one research entry.
        roadmap = self._roadmap_with_sources(user, [
            "https://roadmap.sh/frontend",
            {"title": "Python docs",
             "url": "https://docs.python.org/"},
            json.dumps({"kind": "job listings", "url": "",
                        "status": "failed",
                        "detail": "job pages could not be read"}),
        ])
        sources = RoadmapSerializer(roadmap).data["sources"]
        assert isinstance(sources, list)
        assert all(isinstance(entry, dict) for entry in sources)
        assert sources[0]["url"] == "https://roadmap.sh/frontend"
        assert sources[1]["kind"] == "Python docs"
        assert sources[1]["url"] == "https://docs.python.org/"
        assert sources[2]["kind"] == "job listings"
        assert sources[2]["status"] == "failed"
        # As above: no entry's value may be a stringified entry.
        for entry in sources:
            for value in entry.values():
                assert '{"kind"' not in str(value), entry

    def test_api_returns_sources_as_objects(self):
        user = make_user("gen_sources_api_user")
        client = _client_for(user)
        roadmap = self._roadmap_with_sources(
            user, dict(self.STORED_SOURCES))
        resp = client.get(f"/api/v1/roadmaps/{roadmap.id}/")
        assert resp.status_code == 200, resp.content
        sources = resp.data["sources"]
        assert isinstance(sources, list)
        assert all(isinstance(entry, dict) for entry in sources)
        assert all({"kind", "url", "status", "detail"} <= set(entry)
                   for entry in sources)
        kinds = [entry["kind"] for entry in sources]
        assert "stored roadmap" in kinds
        assert "live roadmap.sh" in kinds


# ---------------------------------------------------------------------------
# 6. GET /roadmaps/generate/ + /latest/ — scoped to the requester
# ---------------------------------------------------------------------------

class TestGenerateListLatest:
    """List/latest show only the requesting user's rows."""

    def test_list_and_latest_are_scoped(self):
        user = make_user("gen_list_user")
        other = make_user("gen_list_other")
        client = _client_for(user)
        other_client = _client_for(other)
        first = RoadmapGeneration.objects.create(user=user, goal="First")
        second = RoadmapGeneration.objects.create(user=user, goal="Second")
        RoadmapGeneration.objects.create(user=other, goal="Not mine")

        resp = client.get("/api/v1/roadmaps/generate/")
        assert resp.status_code == 200, resp.content
        assert [row["id"] for row in resp.data] == [second.id, first.id]

        resp = client.get("/api/v1/roadmaps/generate/latest/")
        assert resp.status_code == 200, resp.content
        assert resp.data["id"] == second.id
        assert resp.data["goal"] == "Second"

        resp = client.get(f"/api/v1/roadmaps/generate/{second.id}/")
        assert resp.status_code == 200, resp.content
        assert resp.data["goal"] == "Second"

        resp = other_client.get("/api/v1/roadmaps/generate/")
        assert resp.status_code == 200, resp.content
        assert len(resp.data) == 1
        assert resp.data[0]["goal"] == "Not mine"
        resp = other_client.get(f"/api/v1/roadmaps/generate/{second.id}/")
        assert resp.status_code == 404, resp.content

    def test_latest_is_404_when_user_has_none(self):
        user = make_user("gen_latest_empty_user")
        client = _client_for(user)
        resp = client.get("/api/v1/roadmaps/generate/latest/")
        assert resp.status_code == 404, resp.content
        resp = client.get("/api/v1/roadmaps/generate/")
        assert resp.status_code == 200, resp.content
        assert resp.data == []
