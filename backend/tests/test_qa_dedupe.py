"""Tests for the QA duplicate-title fix + the add-topic day wording.

What they test (Nov 2026, after the day-overflow fix):
(a) The vendored QA snapshot lists "Repo Hosting Services" twice,
    and validate_plan rejects duplicate item titles — so QA could
    not be built at all (POST /roadmaps/ answered 400). The fix
    de-duplicates at conversion time in _vendored_template (the
    vendored file itself is never edited, or the next refresh would
    bring the duplicate back): first occurrence wins, later ones
    merge their sub-topics and links into it, so no content is
    lost. Every vendored snapshot must now convert with no
    duplicate item titles, and QA must build end to end.
(b) "Add topic to day 5" used to answer "Added ... to day 5" while
    the topic landed on the milestone's last day (day 8). The chat
    reply must now name the actual day, and the page endpoint's
    version note must not promise the requested day either.

No real API key is ever used: all builds run on the offline
SmartLocal engine + vendored files.
"""
import json
from pathlib import Path

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.actions import run_action
from agents.roadmap_engine import _vendored_template, build_roadmap
from roadmaps.models import Milestone, Roadmap
from tasks.services import roadmap_day_plan
from tests.test_agents import make_user, set_goal, set_skills
from tests.test_rag_actions import _logged_in_client

pytestmark = pytest.mark.django_db(transaction=True)

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge" / "roadmaps"


def _load(slug):
    """One vendored snapshot file, as a dict."""
    return json.loads((KNOWLEDGE_DIR / f"{slug}.json").read_text())


def _item_titles(template):
    """Every item title of a converted template, in order."""
    out = []
    for milestone in template["milestones"]:
        out.extend(item["title"] for item in milestone["items"])
    return out


# ---------------------------------------------------------------------------
# (a) Vendored de-duplication
# ---------------------------------------------------------------------------

def test_qa_snapshot_converts_with_no_duplicate_titles():
    """QA's "Repo Hosting Services" appears twice in qa.json."""
    snapshot = _load("qa")
    raw = [(n.get("title") or "").strip().lower()
           for n in snapshot.get("topics") or []]
    assert raw.count("repo hosting services") == 2
    template = _vendored_template(snapshot, "QA Engineer")
    titles = _item_titles(template)
    lowered = [t.strip().lower() for t in titles]
    assert len(lowered) == len(set(lowered)), "duplicate item title left"
    assert lowered.count("repo hosting services") == 1


def test_qa_duplicate_merges_subtopics_instead_of_dropping_them():
    """The second "Repo Hosting Services" must not lose its content."""
    snapshot = _load("qa")
    merged_subs = []
    for node in snapshot.get("topics") or []:
        if (node.get("title") or "").strip().lower() \
                == "repo hosting services":
            merged_subs.extend(
                (s.get("title") or "").strip() if isinstance(s, dict)
                else str(s) for s in node.get("subtopics") or [])
    template = _vendored_template(snapshot, "QA Engineer")
    kept = [item for milestone in template["milestones"]
            for item in milestone["items"]
            if item["title"].strip().lower() == "repo hosting services"]
    assert len(kept) == 1
    for sub in dict.fromkeys(s for s in merged_subs if s):
        assert sub in kept[0]["subtopics"], f"lost sub-topic: {sub}"


def test_all_vendored_snapshots_convert_without_duplicates():
    """Every snapshot converts clean — not just QA."""
    for path in sorted(KNOWLEDGE_DIR.glob("*.json")):
        snapshot = json.loads(path.read_text())
        template = _vendored_template(snapshot, snapshot.get("title", ""))
        if template is None:
            continue
        titles = [t.strip().lower() for t in _item_titles(template)]
        assert len(titles) == len(set(titles)), \
            f"duplicate item title in {path.name}"
        for milestone in template["milestones"]:
            for item in milestone["items"]:
                subs = [(s or "").strip().lower()
                        for s in item.get("subtopics") or []]
                assert len(subs) == len(set(subs)), \
                    f"duplicate sub-topic in {path.name}: {item['title']}"


def test_qa_engineer_builds_with_zero_dropped_topics():
    """QA builds end to end now, and every item is on a day."""
    user = make_user("qauser")
    set_goal(user, "QA Engineer")
    set_skills(user, [])
    roadmap = build_roadmap(user, goal="QA Engineer")
    assert roadmap is not None
    milestones = list(Milestone.objects.filter(roadmap=roadmap))
    items = sum(len(m.items or []) for m in milestones)
    assert items > 0
    # Count DISTINCT topics (a 180-minute item is split across days
    # and so appears on several — counting raw day entries would
    # over-count). Every item index of every milestone must appear.
    plan = roadmap_day_plan(user, roadmap)
    for milestone in milestones:
        shown = {t.get("item_index")
                 for day in plan.get(milestone.id, [])
                 for t in day.get("topics") or []}
        want = set(range(len(milestone.items or [])))
        assert shown == want, (
            f"milestone '{milestone.title}': missing {want - shown}, "
            f"extra {shown - want}")


# ---------------------------------------------------------------------------
# (b) Add-topic day wording
# ---------------------------------------------------------------------------

def test_chat_add_topic_names_the_actual_day_not_the_requested_one():
    """Ask for day 5; the reply must say the day it really landed on."""
    user = make_user("dayword")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    roadmap = build_roadmap(user, goal="Frontend Developer")
    result = run_action(user, "add_topic",
                        {"title": "Wording Check Topic", "day_number": 5})
    assert result["ok"], result
    new_roadmap = Roadmap.objects.filter(
        user=user, status=Roadmap.Status.ACTIVE) \
        .order_by("-version").first()
    assert new_roadmap is not None and new_roadmap.id != roadmap.id
    days = roadmap_day_plan(user, new_roadmap)
    actual = None
    for day_list in days.values():
        for day in day_list:
            if any(t.get("title") == "Wording Check Topic"
                   for t in day.get("topics") or []):
                actual = day.get("day_number")
                break
        if actual is not None:
            break
    assert actual is not None, "new topic is on no day"
    assert f"day {actual}" in result["message"], result["message"]
    if actual != 5:
        assert "day 5" not in result["message"], result["message"]


def test_page_add_topic_version_note_does_not_promise_the_day():
    """The page endpoint's version note must not claim the day."""
    user = make_user("dayword2")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    roadmap = build_roadmap(user, goal="Frontend Developer")
    client = _logged_in_client(user)
    milestone = Milestone.objects.filter(roadmap=roadmap) \
        .order_by("order", "id").first()
    resp = client.post(
        f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}/"
        f"days/5/topics/",
        {"title": "Page Wording Topic", "minutes": 60}, format="json")
    assert resp.status_code == 201, resp.content
    new_roadmap = Roadmap.objects.get(id=resp.data["id"])
    assert "added to day 5" not in new_roadmap.change_summary
