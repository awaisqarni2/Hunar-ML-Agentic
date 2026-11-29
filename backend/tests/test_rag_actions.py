"""Tests for the RAG roadmap knowledge + hierarchy API + chat actions.

What they test (Nov 2026 upgrades, backend only):
(a) RAG retrieval: find_roadmap + search_nodes return real vendored
    roadmap.sh content; a build with NO key uses vendored topics in
    order (Full-Stack has no curated template, so it proves the
    offline vendored path); the description is exactly 3 lines.
(b) Hierarchy API: GET /roadmaps/<id>/ returns Roadmap -> Milestone
    -> Day -> Topic -> Sub-topic; topic + sub-topic panel endpoints.
(c) Edit endpoints: add/rename/delete/reorder topic + sub-topic,
    milestone add/delete, roadmap description edit — each a new
    version; cross-user edits are 404.
(d) Supervisor actions: rename/add/delete topic (delete asks for
    confirmation first), mark task done, set goal, change daily
    minutes, multi-part command, ambiguous reference asks one
    question (then acts on the answer), non-admin admin-action
    refused, destructive asks confirmation first.

No real API key is ever used: the LLM is never called here (no
provider is configured in tests, so the pattern parser runs), and
all builds run on the offline SmartLocal engine + vendored files.
"""
import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.actions import parse_command, run_action
from agents.graph import run_chat
from agents.roadmap_engine import build_description, build_roadmap
from knowledge.retrieve import (
    find_roadmap,
    grounding_text,
    list_roadmaps,
    roadmap_topics_in_order,
    search_nodes,
)
from roadmaps.models import Milestone, Roadmap
from tasks.models import DailyTask
from tests.test_agents import make_user, set_goal, set_skills

pytestmark = pytest.mark.django_db(transaction=True)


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


def _build_frontend(user):
    """A real Frontend roadmap for the user (offline engine)."""
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    return build_roadmap(user, goal="Frontend Developer")


def _milestones(roadmap):
    """The roadmap's milestones in order."""
    return list(Milestone.objects.filter(roadmap=roadmap)
                .order_by("order", "id"))


# ---------------------------------------------------------------------------
# (a) RAG retrieval
# ---------------------------------------------------------------------------

def test_find_roadmap_returns_vendored_frontend():
    """find_roadmap lines a goal up with its vendored roadmap.sh file."""
    snapshot = find_roadmap("Frontend Developer")
    assert snapshot is not None
    assert snapshot["key"] == "frontend"
    assert snapshot["source_url"] == "https://roadmap.sh/frontend"
    topics = [t["title"] for t in snapshot["topics"]]
    assert topics[0] == "Internet"  # roadmap.sh order, not ours
    assert "HTML" in topics and "JavaScript" in topics
    assert len(topics) >= 20


def test_find_roadmap_covers_extra_roles_and_unknown_is_none():
    """Full-Stack / QA / Android / Technical Writer are vendored too."""
    assert find_roadmap("Full Stack Developer")["key"] == "full_stack"
    assert find_roadmap("QA Engineer")["key"] == "qa"
    assert find_roadmap("Android Developer")["key"] == "android"
    assert find_roadmap("Technical Writer")["key"] == "technical_writer"
    assert find_roadmap("Underwater Basket Weaving") is None
    assert find_roadmap("") is None


def test_search_nodes_ranks_vendored_content():
    """search_nodes ranks real roadmap.sh nodes for a query."""
    ranked = search_nodes("frontend", "HTTP", limit=3)
    assert ranked, "HTTP should match a vendored node"
    assert ranked[0]["topic"] == "Internet"
    assert "What is HTTP?" in ranked[0]["subtopics"]
    react = search_nodes("frontend", "React hooks", limit=3)
    assert react and "React" in react[0]["topic"]
    assert search_nodes("frontend", "zzzzqqq", limit=3) == []
    assert search_nodes("nope", "HTTP") == []


def test_grounding_text_is_vendored_order():
    """grounding_text hands the LLM vendored topics, in order."""
    text = grounding_text("Frontend Developer", limit=3)
    lines = text.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("Internet")
    assert grounding_text("Underwater Basket Weaving") == ""


def test_offline_build_uses_vendored_topics_in_order():
    """A goal with no template builds offline from vendored topics.

    Full-Stack has NO curated template, so without the vendored
    snapshot this build would need an LLM (and fail with no key).
    The built roadmap's first items must be the vendored topics,
    in roadmap.sh order — not a swapped-in Frontend plan.
    """
    user = make_user("fullstack")
    set_skills(user, [])
    vendored = roadmap_topics_in_order("Full Stack Developer")
    assert vendored, "the vendored Full-Stack roadmap must exist"
    roadmap = build_roadmap(user, goal="Full Stack Developer")
    assert roadmap.title == "Full Stack Developer Roadmap"
    first_items = [item["title"]
                   for item in _milestones(roadmap)[0].items]
    expected = [node["topic"] for node in vendored[:6]]
    assert first_items == expected
    assert roadmap.description.count("\n") == 2  # exactly 3 lines


def test_build_description_is_exactly_three_lines():
    """build_description writes 3 lines, no more, no fewer."""
    from agents.roadmap_engine import personalise_plan, TEMPLATES

    plan = personalise_plan(TEMPLATES["frontend"], 84, 60,
                            ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
    text = build_description("Frontend Developer", 84, "detailed", plan)
    lines = text.split("\n")
    assert len(lines) == 3
    assert "Frontend Developer" in lines[0] and "84 days" in lines[0]
    assert "Detailed" in lines[2]


def test_list_roadmaps_counts_vendored_set():
    """The vendored set is the 9 templates + 4 extra roles."""
    keys = [row["key"] for row in list_roadmaps()]
    assert len(keys) == 13
    for key in ("frontend", "backend", "data_analyst", "ui_ux",
                "devops", "ai_engineer", "ml_engineer", "data_science",
                "cyber_security", "full_stack", "android", "qa",
                "technical_writer"):
        assert key in keys


# ---------------------------------------------------------------------------
# (b) Hierarchy API
# ---------------------------------------------------------------------------

def test_nested_roadmap_api_five_levels():
    """GET /roadmaps/<id>/ nests Roadmap -> Milestone -> Day -> Topic."""
    user = make_user("nested")
    roadmap = _build_frontend(user)
    client = _logged_in_client(user)
    resp = client.get(f"/api/v1/roadmaps/{roadmap.id}/")
    assert resp.status_code == 200, resp.content
    data = resp.data
    assert data["description"].count("\n") == 2  # exactly 3 lines
    assert data["goal"] == "Frontend Developer"
    assert data["total_days"] == 84
    milestone = data["milestones"][0]
    assert milestone["items"], "flat items stay for old readers"
    assert milestone["days"], "days are nested per milestone"
    day = milestone["days"][0]
    assert day["day_number"] == 1
    assert day["date"]
    assert day["topics"], "day 1 has topics"
    topic = day["topics"][0]
    assert topic["index"] == 0
    assert topic["base_title"] == milestone["items"][0]["title"]
    assert topic["status"] in ("Done", "Learning")
    assert "video_url" in topic and "practice" in topic
    sub = topic["subtopics"][0]
    assert {"index", "title", "description", "status"} <= set(sub)
    # Days run in order, without gaps, across the whole roadmap.
    numbers = [d["day_number"] for m in data["milestones"]
               for d in m["days"]]
    assert numbers == list(range(1, len(numbers) + 1))


def test_day_plan_matches_todays_tasks():
    """The day layout and the task list agree about day 1's topics."""
    user = make_user("daytasks")
    roadmap = _build_frontend(user)
    client = _logged_in_client(user)
    resp = client.get(f"/api/v1/roadmaps/{roadmap.id}/")
    day1_titles = [t.get("base_title") or t["title"] for t in
                   resp.data["milestones"][0]["days"][0]["topics"]]
    today = [row.title for row in DailyTask.objects.filter(
        user=user, status="Pending").order_by("date", "id")]
    for title in day1_titles:
        assert title in today or title + " (continued)" in today


def test_topic_and_subtopic_panel():
    """Topic endpoint serves sub-topics; sub-topic endpoint serves one."""
    user = make_user("panel")
    roadmap = _build_frontend(user)
    milestone = _milestones(roadmap)[0]
    client = _logged_in_client(user)
    base = (f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
            f"/topics/0/")
    resp = client.get(base)
    assert resp.status_code == 200, resp.content
    assert resp.data["topic"] == milestone.items[0]["title"]
    assert resp.data["sub_topics"], "sub-topics ride on the topic"
    assert resp.data["video"]["url"] is None or \
        resp.data["video"]["url"].startswith("https://")
    assert resp.data["video"]["search_url"].startswith(
        "https://www.youtube.com/results")
    first_sub = resp.data["sub_topics"][0]
    # Addressed by day too.
    resp = client.get(base + "?day=1")
    assert resp.status_code == 200, resp.content
    assert resp.data["day_number"] == 1
    assert resp.data["date"]
    resp = client.get(base + "?day=999")
    assert resp.status_code == 400
    # One sub-topic, with the topic's video/docs/practice + status.
    sub = client.get(base + "subtopics/0/")
    assert sub.status_code == 200, sub.content
    assert sub.data["subtopic"] == first_sub
    assert sub.data["topic"] == milestone.items[0]["title"]
    assert sub.data["status"] in ("Done", "Learning")
    assert "practice" in sub.data and "video" in sub.data
    assert client.get(base + "subtopics/99/").status_code == 404


# ---------------------------------------------------------------------------
# (c) Edit endpoints
# ---------------------------------------------------------------------------

def test_add_rename_reorder_delete_topic_bumps_version():
    """Topic add/rename/reorder/delete each save a new version.

    Every edit saves a NEW roadmap row (new id, new milestone ids),
    so each call below uses the id the previous reply returned —
    that is the contract the frontend builds to.
    """
    user = make_user("edits")
    roadmap = _build_frontend(user)
    milestone = _milestones(roadmap)[0]
    client = _logged_in_client(user)
    rid = roadmap.id
    version = roadmap.version
    # Add a topic to day 1.
    resp = client.post(
        f"/api/v1/roadmaps/{rid}/milestones/{milestone.id}/days/1/topics/",
        {"title": "State Management", "minutes": 60,
         "subtopics": ["Props", "State"]}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["version"] == version + 1
    rid = resp.data["id"]
    new_milestone = next(m for m in resp.data["milestones"]
                         if m["title"] == milestone.title)
    assert new_milestone["items"][-1]["title"] == "State Management"
    assert new_milestone["items"][-1]["subtopics"] == ["Props", "State"]
    # Rename it (its index is the last one).
    index = len(new_milestone["items"]) - 1
    resp = client.patch(
        f"/api/v1/roadmaps/{rid}/milestones/{new_milestone['id']}/"
        f"topics/{index}/",
        {"title": "State Management in React"}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 2
    rid = resp.data["id"]
    renamed = next(m for m in resp.data["milestones"]
                   if m["title"] == milestone.title)
    assert renamed["items"][index]["title"] == "State Management in React"
    # Move it to the front of its milestone.
    resp = client.patch(
        f"/api/v1/roadmaps/{rid}/milestones/{renamed['id']}/"
        f"topics/{index}/",
        {"order": 0}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 3
    rid = resp.data["id"]
    moved = next(m for m in resp.data["milestones"]
                 if m["title"] == milestone.title)
    assert moved["items"][0]["title"] == "State Management in React"
    # Delete it again.
    resp = client.delete(
        f"/api/v1/roadmaps/{rid}/milestones/{moved['id']}/topics/0/")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 4
    gone = next(m for m in resp.data["milestones"]
                if m["title"] == milestone.title)
    assert "State Management in React" not in [
        item["title"] for item in gone["items"]]
    # The old versions are archived, never overwritten.
    assert Roadmap.objects.filter(
        id=roadmap.id, status="Archived").exists()


def test_subtopic_add_rename_delete():
    """Sub-topic add/rename/delete each save a new version."""
    user = make_user("subedits")
    roadmap = _build_frontend(user)
    milestone = _milestones(roadmap)[0]
    client = _logged_in_client(user)
    rid = roadmap.id
    mid = milestone.id
    version = roadmap.version
    resp = client.post(
        f"/api/v1/roadmaps/{rid}/milestones/{mid}/topics/0/subtopics/",
        {"title": "My New Sub-topic"}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["version"] == version + 1
    rid = resp.data["id"]
    m0 = resp.data["milestones"][0]
    mid = m0["id"]
    subs = m0["items"][0]["subtopics"]
    assert subs[-1] == "My New Sub-topic"
    index = len(subs) - 1
    resp = client.patch(
        f"/api/v1/roadmaps/{rid}/milestones/{mid}/topics/0/"
        f"subtopics/{index}/",
        {"title": "Renamed Sub"}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 2
    rid = resp.data["id"]
    mid = resp.data["milestones"][0]["id"]
    assert resp.data["milestones"][0]["items"][0]["subtopics"][index] \
        == "Renamed Sub"
    resp = client.delete(
        f"/api/v1/roadmaps/{rid}/milestones/{mid}/topics/0/"
        f"subtopics/{index}/")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 3
    assert "Renamed Sub" not in \
        resp.data["milestones"][0]["items"][0]["subtopics"]


def test_milestone_add_delete_and_description_edit():
    """Milestone add/delete + roadmap description edit, versioned."""
    user = make_user("miledits")
    roadmap = _build_frontend(user)
    client = _logged_in_client(user)
    rid = roadmap.id
    version = roadmap.version
    resp = client.post(f"/api/v1/roadmaps/{rid}/milestones/",
                       {"title": "Extra Milestone", "duration_days": 7},
                       format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["version"] == version + 1
    rid = resp.data["id"]
    added = next(m for m in resp.data["milestones"]
                 if m["title"] == "Extra Milestone")
    resp = client.patch(f"/api/v1/roadmaps/{rid}/",
                        {"description": "Line one.\nLine two.\n"
                                        "Line three."},
                        format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["description"] == ("Line one.\nLine two.\n"
                                        "Line three.")
    assert resp.data["version"] == version + 2
    rid = resp.data["id"]
    added = next(m for m in resp.data["milestones"]
                 if m["title"] == "Extra Milestone")
    resp = client.delete(
        f"/api/v1/roadmaps/{rid}/milestones/{added['id']}/")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 3
    assert "Extra Milestone" not in [m["title"]
                                     for m in resp.data["milestones"]]
    # Milestone rename + reorder via PATCH.
    rid = resp.data["id"]
    first = resp.data["milestones"][0]
    resp = client.patch(
        f"/api/v1/roadmaps/{rid}/milestones/{first['id']}/",
        {"title": "Renamed Milestone"}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["version"] == version + 4
    assert resp.data["milestones"][0]["title"] == "Renamed Milestone"


def test_cross_user_edit_is_404():
    """Another user's roadmap cannot be edited (404, not 403)."""
    user = make_user("owner")
    other = make_user("intruder")
    roadmap = _build_frontend(user)
    milestone = _milestones(roadmap)[0]
    client = _logged_in_client(other)
    resp = client.patch(
        f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}/",
        {"title": "Hacked"}, format="json")
    assert resp.status_code == 404
    resp = client.get(
        f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}"
        f"/topics/0/subtopics/0/")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# (d) Supervisor actions (through chat, and directly)
# ---------------------------------------------------------------------------

def test_chat_rename_topic():
    """'rename the second topic to X' renames it, in plain words."""
    user = make_user("chatrename")
    roadmap = _build_frontend(user)
    second_before = _milestones(roadmap)[0].items[1]["title"]
    assert second_before != "Python Foundations"
    result = run_chat(user, "rename the second topic to Python Foundations")
    assert "Renamed" in result["reply"]
    assert "Python Foundations" in result["reply"]
    assert second_before in result["reply"]
    fresh = Roadmap.objects.get(id=roadmap.id)
    assert fresh.status == "Archived"  # a new version was saved
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    assert _milestones(active)[0].items[1]["title"] == "Python Foundations"


def test_chat_add_topic_and_mark_tasks_done():
    """Add a topic to a day, then mark today's tasks done — both land."""
    user = make_user("chatadd")
    _build_frontend(user)
    result = run_chat(user, "add topic 'State Management' to day 2")
    assert "Added" in result["reply"] and "State Management" in result["reply"]
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    titles = [item["title"] for m in _milestones(active)
              for item in m.items]
    assert "State Management" in titles
    result = run_chat(user, "mark today's tasks done")
    assert "Marked" in result["reply"] and "done" in result["reply"]
    from datetime import date as _date

    assert not DailyTask.objects.filter(
        user=user, date=_date.today(), status="Pending").exists()


def test_chat_delete_topic_asks_confirmation_first():
    """Delete asks first, does nothing until 'yes', then deletes."""
    user = make_user("chatdelete")
    roadmap = _build_frontend(user)
    second = _milestones(roadmap)[0].items[1]["title"]
    result = run_chat(user, "delete the second topic")
    assert "Delete the" in result["reply"] and "Reply yes" in result["reply"]
    assert second in result["reply"]
    # Still there: nothing was deleted by the question.
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    assert active.id == roadmap.id
    result = run_chat(user, "yes")
    assert "Deleted" in result["reply"] and second in result["reply"]
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    titles = [item["title"] for m in _milestones(active)
              for item in m.items]
    assert second not in titles


def test_chat_delete_cancelled_by_no():
    """'no' to a delete confirmation cancels it, plainly."""
    user = make_user("chatno")
    roadmap = _build_frontend(user)
    run_chat(user, "delete the second topic")
    result = run_chat(user, "no")
    assert "won't do that" in result["reply"]
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    assert active.id == roadmap.id


def test_chat_set_goal_and_daily_minutes():
    """Set goal + daily minutes through chat, read back from the DB."""
    user = make_user("chatsettings")
    _build_frontend(user)
    result = run_chat(user, "set my goal to Backend Developer")
    assert "Backend Developer" in result["reply"]
    from profiles.models import Profile, PlanSettings

    assert Profile.objects.get(user=user).goal == "Backend Developer"
    result = run_chat(user, "set daily minutes to 90")
    assert "90" in result["reply"]
    assert PlanSettings.objects.get(user=user).daily_minutes == 90


def test_chat_multipart_command():
    """'add X and mark today's tasks done' runs each part in order."""
    user = make_user("chatmulti")
    _build_frontend(user)
    result = run_chat(
        user, "add topic 'Testing Basics' to day 3 and mark today's "
              "tasks done")
    assert "Testing Basics" in result["reply"]
    assert "Marked" in result["reply"]
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    titles = [item["title"] for m in _milestones(active)
              for item in m.items]
    assert "Testing Basics" in titles
    from datetime import date as _date

    assert not DailyTask.objects.filter(
        user=user, date=_date.today(), status="Pending").exists()


def test_chat_ambiguous_reference_asks_then_acts():
    """'rename that milestone' asks ONE question, then acts on '2'."""
    user = make_user("chatambig")
    _build_frontend(user)
    result = run_chat(user, "rename that milestone to New Name")
    assert "Which milestone" in result["reply"]
    result = run_chat(user, "milestone 2")
    assert "Renamed" in result["reply"] and "New Name" in result["reply"]
    active = Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()
    assert _milestones(active)[1].title == "New Name"


def test_chat_show_goal_and_tasks():
    """Read-only actions return the real data as the reply."""
    user = make_user("chatshow")
    _build_frontend(user)
    set_goal(user, "Backend Developer")
    result = run_chat(user, "what is my goal")
    assert "Backend Developer" in result["reply"]
    result = run_chat(user, "show my tasks")
    assert "Today's tasks" in result["reply"]


def test_non_admin_admin_action_refused():
    """A non-admin asking for users gets a plain refusal, no data."""
    user = make_user("chatnonadmin")
    result = run_action(user, "admin_list_users", {})
    assert result["ok"] is False
    assert result["message"] == "Only an admin can do that."
    parsed = parse_command(user, "list users")
    assert parsed == {"action": "admin_list_users", "params": {}}
    result = run_chat(user, "list users")
    assert result["reply"] == "Only an admin can do that."


def test_admin_can_list_users():
    """An admin asking for users gets the list (staff flag)."""
    user = make_user("chatadmin")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    result = run_action(user, "admin_list_users", {})
    assert result["ok"] is True
    assert "chatadmin" in result["message"]


def test_destructive_roadmap_delete_asks_first():
    """Deleting a roadmap asks first and only deletes on 'yes'."""
    user = make_user("chatdelroad")
    _build_frontend(user)
    result = run_action(user, "delete_roadmap", {})
    assert result.get("confirm") is not None
    assert "Reply yes" in result["confirm"]["question"]
    assert Roadmap.objects.filter(user=user).exists()
    result = run_action(user, "delete_roadmap", {}, confirmed=True)
    assert result["ok"] is True and "Deleted" in result["message"]
    assert not Roadmap.objects.filter(user=user).exists()


def test_parse_command_ignores_build_asks_and_tutor():
    """Build asks and tutor questions are NOT action commands."""
    user = make_user("chatparse")
    assert parse_command(user, "build me a frontend roadmap") is None
    assert parse_command(
        user, "About the topic 'HTTP' in my Frontend Developer "
              "roadmap: explain DNS") is None
    assert parse_command(user, "hello, how are you?") is None
    assert parse_command(user, "rename milestone 2 to X") == {
        "action": "rename_milestone",
        "params": {"milestone_ref": "2", "new_title": "X"}}
