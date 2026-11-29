"""Roadmap solidity audit regressions (Nov 2026).

Each test proves one gap the audit found, in plain words:

(a) A big topic split across 3+ days never stacks " (continued)"
    onto its own title, and the Roadmap day view shows ALL of its
    minutes — before the fix, the 3rd part onwards read "X
    (continued) (continued)", the day view dropped those parts
    (their minutes vanished and working days looked empty), and
    the topic panel missed them.
(b) A topic the user fully finished never comes back as a new
    Pending task when tasks are reassigned — before the fix, the
    Done minutes of a 3rd+ split part counted under "X
    (continued)" instead of "X", so the item looked unfinished.
(c) Editing a milestone on the Roadmap page rebuilds Today's
    tasks at once: the new topics are scheduled and the old ones
    are gone (before the fix the week view kept the old titles,
    because it only refreshes when its window is empty).
(d) Switching back to an archived roadmap (activate) rebuilds
    Today's tasks from that roadmap — before the fix the tasks
    still pointed at the other roadmap's milestones.
(e) A day with no topics (a non-working day) says so honestly:
    no invented "0 minutes" practice session, no invented
    interview question. A day WITH topics is never empty.
(f) The offline Milestone Details guide agrees with the day view:
    the same topics, in the same order, every one with sub-topics.
(g) One roadmap per user, after a replace: exactly one Active
    roadmap, and Today's tasks point at its milestones.

No real API key is used: builds run on the offline SmartLocal
engine (the LLM is never called for a curated template).
"""
from datetime import date as _date

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.roadmap_engine import (
    build_roadmap,
    day_content,
    milestone_topics_fallback,
)
from roadmaps.models import Milestone, Roadmap
from tasks.models import DailyTask
from tasks.services import (
    _base_title,
    assign_tasks,
    plan_schedule,
    roadmap_day_plan,
)
from tests.test_agents import make_user, set_goal

pytestmark = pytest.mark.django_db(transaction=True)


def _logged_in_client(user):
    """Log the user in (password demo1234 + PIN 123456)."""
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
    authed.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return authed


def _build_frontend(user):
    """A Frontend roadmap at 120 minutes a day (a real user choice).

    At 120 minutes a day the template items (225-465 minutes each)
    split across 2-4 days each — the shape that used to stack
    " (continued)" and lose parts from the day view.
    """
    set_goal(user, "Frontend Developer", daily_minutes=120)
    return build_roadmap(user, goal="Frontend Developer", days=84)


# ---------------------------------------------------------------------------
# (a) Split parts: one suffix only, and no minutes lost from the day view.
# ---------------------------------------------------------------------------

def test_split_item_never_stacks_continued_suffix():
    """plan_schedule: a 330-minute item at 60/day splits cleanly."""
    schedule = plan_schedule(
        [{"title": "Big topic", "minutes": 330, "milestone": None}],
        60, {0, 1, 2, 3, 4, 5}, _date(2026, 11, 24), 16,
        allow_overflow=True)
    titles = [title for _day, title, _mins, _ms in schedule]
    # Every part after the first reads exactly "Big topic
    # (continued)" — never "(continued) (continued)".
    assert titles[0] == "Big topic"
    assert all(title == "Big topic (continued)" for title in titles[1:])
    assert sum(mins for _d, _t, mins, _m in schedule) == 330


def test_base_title_strips_stacked_suffixes():
    """Legacy rows ("X (continued) (continued)") still count as X."""
    assert _base_title("X (continued) (continued)") == "X"
    assert _base_title("X (continued)") == "X"
    assert _base_title("X") == "X"


def test_day_plan_shows_every_items_minutes():
    """The day view carries every minute of every item, once each."""
    user = make_user("solidity_day_plan")
    roadmap = _build_frontend(user)
    plan = roadmap_day_plan(user, roadmap)
    for milestone in Milestone.objects.filter(
            roadmap=roadmap).order_by("order"):
        stored = sum(int(item.get("minutes") or 0)
                     for item in (milestone.items or []))
        shown = sum(entry["minutes"]
                    for day in plan.get(milestone.id, [])
                    for entry in day["topics"])
        assert shown == stored, (
            f"{milestone.title}: day view shows {shown} of "
            f"{stored} stored minutes")
        # Every item appears on a day, in its own milestone.
        shown_titles = {entry["title"]
                        for day in plan.get(milestone.id, [])
                        for entry in day["topics"]}
        stored_titles = {item.get("title")
                         for item in (milestone.items or [])}
        assert shown_titles == stored_titles


def test_no_task_title_stacks_continued():
    """A real build never creates a double-continued task title."""
    user = make_user("solidity_titles")
    _build_frontend(user)
    titles = DailyTask.objects.filter(user=user).values_list(
        "title", flat=True)
    assert not [t for t in titles if t.count("(continued)") >= 2]


# ---------------------------------------------------------------------------
# (b) A finished split item never comes back.
# ---------------------------------------------------------------------------

def test_finished_split_item_is_not_reassigned():
    """A 6-part item, fully Done, never comes back as Pending.

    One 330-minute item at 60 minutes a day splits into 6 parts
    (60 + 60 + 60 + 60 + 60 + 30), all inside the first 7-day
    window. Mark every part Done and reassign: nothing may come
    back. Before the fix, the Done minutes of the 3rd part onwards
    counted under "X (continued)" instead of "X", so the item
    looked 210 minutes unfinished and was scheduled again.
    """
    from agents.tools import save_roadmap

    user = make_user("solidity_done")
    set_goal(user, "Solo Goal", daily_minutes=60)
    save_roadmap(user.id, {
        "title": "Solo Goal Roadmap",
        "total_days": 14,
        "milestones": [{
            "title": "Only milestone",
            "description": "One big topic.",
            "items": [{"title": "Big topic", "description": "Big.",
                       "minutes": 330, "video_title": "",
                       "video_channel": "", "doc_title": "",
                       "doc_url": "", "practice": "Practise it."}],
        }],
        "sources": {},
    })
    assign_tasks(user, days_ahead=7)
    parts = DailyTask.objects.filter(user=user)
    assert parts.count() == 6, list(parts.values_list("title", "minutes"))
    assert sum(parts.values_list("minutes", flat=True)) == 330
    parts.update(status="Done")
    created = assign_tasks(user, days_ahead=7)
    assert created == 0
    assert not DailyTask.objects.filter(
        user=user, status="Pending").exists()


# ---------------------------------------------------------------------------
# (c) + (d) Editing / activating a roadmap rebuilds Today's tasks.
# ---------------------------------------------------------------------------

def test_milestone_edit_refreshes_today_tasks():
    """PATCH a milestone's items: Today shows the new topics at once."""
    user = make_user("solidity_edit")
    roadmap = _build_frontend(user)
    client = _logged_in_client(user)
    milestone = Milestone.objects.filter(
        roadmap=roadmap).order_by("order").first()
    resp = client.patch(
        f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}/",
        {"items": [
            {"title": "Brand new topic A", "description": "x",
             "minutes": 60},
            {"title": "Brand new topic B", "description": "y",
             "minutes": 60}]},
        format="json")
    assert resp.status_code == 200, resp.content
    week = client.get("/api/v1/tasks/week/")
    assert week.status_code == 200, week.content
    titles = [task["title"] for day in week.data["days"]
              for task in day["tasks"]]
    assert any("Brand new topic" in title for title in titles), titles
    assert not any("How the internet works" in title
                   for title in titles), titles


def test_activate_old_roadmap_refreshes_today_tasks():
    """Activating the archived roadmap re-points Today's tasks at it."""
    user = make_user("solidity_activate")
    roadmap_a = _build_frontend(user)
    roadmap_b = build_roadmap(user, goal="Backend Developer", days=84)
    assert Roadmap.objects.filter(user=user, status="Active").count() == 1
    client = _logged_in_client(user)
    resp = client.post(
        f"/api/v1/roadmaps/{roadmap_a.id}/activate/", {}, format="json")
    assert resp.status_code == 200, resp.content
    assert Roadmap.objects.filter(user=user, status="Active").count() == 1
    active = Roadmap.objects.filter(user=user, status="Active").first()
    assert active.id == roadmap_a.id
    # Every Pending task now belongs to the re-activated roadmap.
    roadmap_ids = set(DailyTask.objects.filter(
        user=user, status="Pending").values_list(
        "milestone__roadmap_id", flat=True))
    assert roadmap_ids == {roadmap_a.id}, roadmap_ids
    assert roadmap_b.id not in roadmap_ids


def test_roadmap_title_edit_refreshes_task_milestones():
    """A hand edit (new version) moves tasks onto the new milestones."""
    user = make_user("solidity_title_edit")
    roadmap = _build_frontend(user)
    client = _logged_in_client(user)
    resp = client.patch(f"/api/v1/roadmaps/{roadmap.id}/",
                        {"title": "My Frontend Roadmap"}, format="json")
    assert resp.status_code == 200, resp.content
    new_roadmap = Roadmap.objects.filter(
        user=user, status="Active").first()
    roadmap_ids = set(DailyTask.objects.filter(
        user=user, status="Pending").values_list(
        "milestone__roadmap_id", flat=True))
    assert roadmap_ids == {new_roadmap.id}, roadmap_ids


# ---------------------------------------------------------------------------
# (e) A topic-less day is honest; a day with topics is never empty.
# ---------------------------------------------------------------------------

def test_empty_day_content_is_honest_not_invented():
    """day_content([]) invents no 0-minute session or question."""
    content = day_content([])
    assert content["practice_session"] == ""
    assert content["interview_questions"] == []
    assert content["resources"] == []


def test_topic_day_content_is_never_empty():
    """day_content([item]) still carries all four parts offline."""
    item = {"title": "HTML structure", "description": "Tags.",
            "minutes": 240, "video_title": "HTML Course",
            "video_channel": "freeCodeCamp.org",
            "doc_title": "MDN HTML basics",
            "doc_url": "https://developer.mozilla.org/en-US/docs/"
                       "Learn/HTML",
            "practice": "Build a personal profile page."}
    content = day_content([item])
    assert content["practice_session"]
    assert "Build a personal profile page" in content["practice_session"]
    assert len(content["interview_questions"]) == 3
    assert content["resources"]


def test_built_roadmap_topic_days_are_never_empty():
    """Every day that HAS topics carries practice, questions, resources."""
    user = make_user("solidity_day_content")
    roadmap = _build_frontend(user)
    client = _logged_in_client(user)
    resp = client.get("/api/v1/roadmaps/active/")
    assert resp.status_code == 200, resp.content
    for milestone in resp.data["milestones"]:
        for day in milestone["days"]:
            if not day["topics"]:
                # A topic-less day (a non-working day): honest
                # empties, never an invented 0-minute session.
                assert day["practice_session"] == "", day
                assert day["interview_questions"] == [], day
                assert day["resources"] == [], day
            else:
                assert day["practice_session"], day
                assert day["interview_questions"], day
                assert day["resources"], day


# ---------------------------------------------------------------------------
# (f) Milestone Details (offline fallback) agrees with the day view.
# ---------------------------------------------------------------------------

def test_details_fallback_agrees_with_day_view():
    """The fallback guide lists the day view's topics, in order."""
    user = make_user("solidity_details")
    roadmap = _build_frontend(user)
    plan = roadmap_day_plan(user, roadmap)
    for milestone in Milestone.objects.filter(
            roadmap=roadmap).order_by("order"):
        day_titles = []
        for day in plan.get(milestone.id, []):
            for entry in day["topics"]:
                if entry["title"] not in day_titles:
                    day_titles.append(entry["title"])
        guide = milestone_topics_fallback(milestone)
        sequence_titles = [topic["topic"]
                           for topic in guide["sequence"]]
        assert sequence_titles == day_titles, milestone.title
        assert all(topic["subtopics"]
                   for topic in guide["sequence"])


# ---------------------------------------------------------------------------
# (g) One roadmap per user, and Today's tasks point at it.
# ---------------------------------------------------------------------------

def test_one_active_roadmap_after_replace():
    """A replace leaves exactly one Active roadmap; tasks follow it."""
    user = make_user("solidity_one")
    _build_frontend(user)
    build_roadmap(user, goal="Backend Developer", days=84)
    assert Roadmap.objects.filter(user=user, status="Active").count() == 1
    active = Roadmap.objects.filter(user=user, status="Active").first()
    assert active.title == "Backend Developer Roadmap"
    roadmap_ids = set(DailyTask.objects.filter(
        user=user, status="Pending").values_list(
        "milestone__roadmap_id", flat=True))
    assert roadmap_ids == {active.id}, roadmap_ids
