"""Tests for Admin Roadmaps, part 2 (Nov 2026): pagination, search,
admin JSON edit of a user roadmap, admin delete of any roadmap.

What they prove, end to end (no real key, no network):
(a) Pagination: each section paginates on its own page, 10
    rows per page (?page=N for standards, ?user_page=N for user
    roadmaps; "total", per-section totals and page counts in the
    reply). 11 user roadmaps -> page 1 holds 10, page 2 the 1
    remainder; the same for 11 standards; paging one section
    leaves the other on page 1; a page past the end is a graceful
    empty 200, never a 404. The sections deliberately do NOT
    share one slice: with 13 standard templates, a combined page
    1 would be all standards and no user roadmap would be
    visible until page 2.
(b) Search: ?search= matches a title in both sections, an owner
    username for user roadmaps, and an unmatched search returns
    both lists empty (total 0).
(c) JSON edit: GET /admin/roadmaps/users/<id>/ returns the
    roadmap as schema JSON (roadmap_schema.py shape) and that
    JSON passes validate_roadmap_json; PATCH with valid edited
    JSON saves a NEW version (old Archived, version + 1, content
    updated, change note stored); PATCH with invalid JSON and
    PATCH with schema-invalid JSON are both 400 and save nothing;
    a non-admin gets 403.
(d) Delete: an admin DELETE of a user roadmap removes the
    roadmap, dismisses its Pending tasks (never orphans them)
    and leaves Done tasks as history; a non-admin gets 403 and
    the roadmap survives; deleting a standard roadmap never
    deletes user roadmaps built from it.
(e) Legacy shape: a stored roadmap built by the old
    milestones/days pipeline (7 phases of 1 module each,
    1-3 topics and 0-1 resources per module, one item with no
    description and one with 0 minutes) can still be edited —
    a title-only edit and a topic rename both save as a new
    version; the strict validator still rejects that same JSON
    (new generates stay strict — see TestSchemaValidation in
    test_roadmap_agent_v3.py, which proves the strict counts);
    invalid JSON, an empty title, an empty topic, a bad URL
    and a duplicate module title are still 400 and save nothing.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_admin_roadmaps_part2.py -v
"""
import json
from datetime import date

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.roadmap_schema import (validate_roadmap_json,
                                    validate_roadmap_json_for_edit)
from roadmaps.models import Milestone, Roadmap, StandardRoadmap
from tasks.models import DailyTask
from tests.test_agents import make_user

pytestmark = pytest.mark.django_db(transaction=True)


def _make_admin(username="admin"):
    """An admin user (role Admin), password 'admin123', PIN '123456'."""
    from accounts.models import User

    return User.objects.create_user(
        username=username, email=f"{username}@hunar.local",
        password="admin123", role="Admin",
        pin_hash=make_password("123456"),
        is_staff=True, is_superuser=True)


def _token(username, password):
    """Log in and return the unlocked access token."""
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": password},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.data["access"]


def _client(token):
    """Return an APIClient sending this JWT."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def _admin_client():
    """A logged-in admin client."""
    _make_admin()
    return _client(_token("admin", "admin123"))


def _user_client(username="ayesha"):
    """A logged-in normal-user client (profile + settings exist)."""
    user = make_user(username)
    user.set_password("demo1234")
    user.pin_hash = make_password("123456")
    user.save(update_fields=["password", "pin_hash"])
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": "demo1234"},
                       format="json")
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return authed


def _valid_item(title):
    """One roadmap item that round-trips through the schema JSON.

    4 sub-topics (the validator needs 4-10 per module) and 2
    resources (it needs at least 2), a real description and a
    beginner difficulty — the exact fields
    _user_roadmap_to_schema_json reads back into a module.
    """
    return {
        "title": title,
        "description": f"Learn {title} properly, with practice.",
        "minutes": 120,
        "video_title": f"{title} video",
        "video_channel": "",
        "video_url": "https://example.org/video",
        "doc_title": f"{title} docs",
        "doc_url": "https://example.org/docs",
        "practice": f"Practise: {title}.",
        "subtopics": [f"{title} part 1", f"{title} part 2",
                      f"{title} part 3", f"{title} part 4"],
        "difficulty": "beginner",
        "prerequisites": [],
        "outcomes": [f"Can do {title}."],
        "project": "",
        "resources": [
            {"title": f"{title} video", "url": "https://example.org/video",
             "type": "video", "is_free": True},
            {"title": f"{title} docs", "url": "https://example.org/docs",
             "type": "docs", "is_free": True},
        ],
    }


def _make_valid_user_roadmap(username="ayesha", title="Data Analyst"):
    """A user roadmap whose schema JSON passes validation: one
    milestone (one phase) with 3 items (3 modules: the validator
    needs 3-6 per phase), each item valid per _valid_item."""
    user = make_user(username)
    roadmap = Roadmap.objects.create(user=user, title=title,
                                     total_days=84, version=1,
                                     status="Active")
    Milestone.objects.create(
        roadmap=roadmap, title="Foundations",
        description="The basics, first.", order=0,
        items=[_valid_item("Spreadsheets"),
               _valid_item("SQL Basics"),
               _valid_item("Python Basics")])
    return roadmap


def _make_standard(key, title, keywords=None):
    """One stored standard template row, straight in the database."""
    return StandardRoadmap.objects.create(
        key=key, title=title, keywords=keywords or [],
        source="uploaded", is_active=True, milestones=[],
        sources={})


class TestPagination:
    """Each section paginates on its own page, 10 per page.

    The two sections never share one slice: with 13 standard
    templates, page 1 of the standards must not hide the user
    list, and vice versa. ?page=N pages the standard list,
    ?user_page=N pages the user list.
    """

    def test_eleven_user_roadmaps_split_ten_and_one(self):
        admin = _admin_client()
        StandardRoadmap.objects.all().delete()
        for i in range(11):
            user = make_user(f"user{i}")
            Roadmap.objects.create(user=user, title=f"Goal {i}",
                                   total_days=84, version=1,
                                   status="Active")
        resp = admin.get("/api/v1/admin/roadmaps/")
        assert resp.status_code == 200, resp.content
        assert resp.data["user_total"] == 11
        assert resp.data["user_total_pages"] == 2
        assert resp.data["total"] == 11
        assert resp.data["user_page"] == 1
        assert resp.data["page_size"] == 10
        assert len(resp.data["user_roadmaps"]) == 10
        # Page 2 holds the 1 remainder.
        resp = admin.get("/api/v1/admin/roadmaps/?user_page=2")
        assert resp.status_code == 200, resp.content
        assert resp.data["user_total"] == 11
        assert len(resp.data["user_roadmaps"]) == 1

    def test_eleven_standard_roadmaps_split_ten_and_one(self):
        admin = _admin_client()
        StandardRoadmap.objects.all().delete()
        for i in range(11):
            _make_standard(f"key-{i:02d}", f"Standard {i}")
        resp = admin.get("/api/v1/admin/roadmaps/")
        assert resp.status_code == 200, resp.content
        assert resp.data["standard_total"] == 11
        assert resp.data["standard_total_pages"] == 2
        assert len(resp.data["roadmaps"]) == 10
        resp = admin.get("/api/v1/admin/roadmaps/?page=2")
        assert resp.status_code == 200, resp.content
        assert len(resp.data["roadmaps"]) == 1

    def test_sections_paginate_independently(self):
        """11 standard + 11 user: page 2 of one section leaves
        the other section on its page 1 (10 rows)."""
        admin = _admin_client()
        StandardRoadmap.objects.all().delete()
        for i in range(11):
            _make_standard(f"key-{i:02d}", f"Standard {i}")
        for i in range(11):
            user = make_user(f"user{i}")
            Roadmap.objects.create(user=user, title=f"Goal {i}",
                                   total_days=84, version=1,
                                   status="Active")
        resp = admin.get("/api/v1/admin/roadmaps/?page=2")
        assert resp.status_code == 200, resp.content
        assert len(resp.data["roadmaps"]) == 1
        assert len(resp.data["user_roadmaps"]) == 10
        resp = admin.get("/api/v1/admin/roadmaps/?user_page=2")
        assert resp.status_code == 200, resp.content
        assert len(resp.data["roadmaps"]) == 10
        assert len(resp.data["user_roadmaps"]) == 1

    def test_page_past_the_end_is_an_empty_page(self):
        admin = _admin_client()
        StandardRoadmap.objects.all().delete()
        _make_valid_user_roadmap()
        resp = admin.get("/api/v1/admin/roadmaps/?user_page=99")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmaps"] == []
        assert resp.data["user_roadmaps"] == []
        assert resp.data["total"] == 1
        assert resp.data["user_total_pages"] == 1

    def test_bad_page_falls_back_to_page_one(self):
        admin = _admin_client()
        StandardRoadmap.objects.all().delete()
        _make_valid_user_roadmap()
        resp = admin.get("/api/v1/admin/roadmaps/?page=not-a-number")
        assert resp.status_code == 200, resp.content
        assert resp.data["page"] == 1
        assert resp.data["total"] == 1


class TestSearch:
    """?search= filters both sections: title, owner, empty result."""

    def _seed(self):
        StandardRoadmap.objects.all().delete()
        _make_standard("quantum-computing", "Quantum Computing",
                       keywords=["quantum"])
        _make_valid_user_roadmap("ayesha", "Marine Biology")

    def test_search_by_title_matches_both_sections(self):
        admin = _admin_client()
        self._seed()
        resp = admin.get("/api/v1/admin/roadmaps/?search=quantum")
        assert resp.status_code == 200, resp.content
        assert [row["key"] for row in resp.data["roadmaps"]] == \
            ["quantum-computing"]
        assert resp.data["user_roadmaps"] == []
        resp = admin.get("/api/v1/admin/roadmaps/?search=marine")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmaps"] == []
        assert [row["title"] for row in
                resp.data["user_roadmaps"]] == ["Marine Biology"]

    def test_search_by_owner_matches_only_their_roadmap(self):
        admin = _admin_client()
        self._seed()
        resp = admin.get("/api/v1/admin/roadmaps/?search=ayesha")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmaps"] == []
        assert [row["owner"] for row in
                resp.data["user_roadmaps"]] == ["ayesha"]

    def test_search_with_no_match_returns_empty(self):
        admin = _admin_client()
        self._seed()
        resp = admin.get("/api/v1/admin/roadmaps/?search=zzz-no-match")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmaps"] == []
        assert resp.data["user_roadmaps"] == []
        assert resp.data["total"] == 0


class TestAdminJsonEdit:
    """Admin JSON edit of a user roadmap: new version, or a 400."""

    def test_get_returns_schema_json_that_validates(self):
        admin = _admin_client()
        roadmap = _make_valid_user_roadmap()
        resp = admin.get(f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        assert resp.status_code == 200, resp.content
        assert resp.data["owner"] == "ayesha"
        assert resp.data["version"] == 1
        ok, errors, _cleaned = validate_roadmap_json(resp.data["roadmap"])
        assert ok, errors

    def test_valid_json_edit_creates_a_new_version(self):
        admin = _admin_client()
        roadmap = _make_valid_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["roadmap_title"] = "Data Analyst Pro"
        edited["phases"][0]["modules"][0]["title"] = "Spreadsheets Pro"
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited),
             "change_note": "Admin fixed a title."},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["version"] == 2
        assert resp.data["title"] == "Data Analyst Pro"
        assert resp.data["change_summary"] == "Admin fixed a title."
        # The old version is Archived, never overwritten.
        roadmap.refresh_from_db()
        assert roadmap.status == "Archived"
        assert roadmap.version == 1
        new_row = Roadmap.objects.get(id=resp.data["id"])
        assert new_row.status == "Active"
        assert new_row.version == 2
        titles = [item["title"] for milestone in
                  new_row.milestones.all()
                  for item in (milestone.items or [])]
        assert "Spreadsheets Pro" in titles
        assert "SQL Basics" in titles

    def test_invalid_json_is_rejected_and_saves_nothing(self):
        admin = _admin_client()
        roadmap = _make_valid_user_roadmap()
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": "{this is not json"},
            format="json")
        assert resp.status_code == 400, resp.content
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1
        assert roadmap.status == "Active"

    def test_schema_invalid_json_is_rejected_and_saves_nothing(self):
        admin = _admin_client()
        roadmap = _make_valid_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        # A bad difficulty breaks the schema rules.
        edited["phases"][0]["modules"][0]["difficulty"] = "expert"
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 400, resp.content
        assert "difficulty" in resp.data["detail"]
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1

    def test_non_admin_cannot_json_edit(self):
        admin = _admin_client()
        roadmap = _make_valid_user_roadmap()
        user = _user_client("ayesha2")
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        resp = user.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(detail.data["roadmap"])},
            format="json")
        assert resp.status_code == 403
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1

    def test_unknown_user_roadmap_is_404(self):
        admin = _admin_client()
        assert admin.get("/api/v1/admin/roadmaps/users/999999/") \
            .status_code == 404


class TestAdminDelete:
    """Admin delete: user roadmaps dismiss tasks, standards stay apart."""

    def test_delete_user_roadmap_dismisses_pending_tasks(self):
        admin = _admin_client()
        roadmap = _make_valid_user_roadmap()
        milestone = roadmap.milestones.first()
        owner = roadmap.user
        pending = DailyTask.objects.create(
            user=owner, milestone=milestone,
            title="Spreadsheets", date=date.today(),
            minutes=60, status="Pending")
        done = DailyTask.objects.create(
            user=owner, milestone=milestone,
            title="SQL Basics", date=date.today(),
            minutes=60, status="Done")
        resp = admin.delete(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        assert resp.status_code == 204, resp.content
        assert not Roadmap.objects.filter(id=roadmap.id).exists()
        assert not Milestone.objects.filter(roadmap=roadmap).exists()
        # Pending is Dismissed (kept, never orphaned-pending);
        # Done stays Done as completed history.
        pending.refresh_from_db()
        assert pending.status == "Dismissed"
        done.refresh_from_db()
        assert done.status == "Done"

    def test_non_admin_cannot_delete_user_roadmap(self):
        _admin_client()
        roadmap = _make_valid_user_roadmap()
        user = _user_client("ayesha2")
        resp = user.delete(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        assert resp.status_code == 403
        assert Roadmap.objects.filter(id=roadmap.id).exists()

    def test_delete_standard_never_deletes_user_roadmaps(self):
        admin = _admin_client()
        StandardRoadmap.objects.all().delete()
        _make_standard("quantum-computing", "Quantum Computing")
        owner = make_user("ayesha")
        user_roadmap = Roadmap.objects.create(
            user=owner, title="Quantum Computing", total_days=84,
            version=1, status="Active",
            standard_key="quantum-computing")
        resp = admin.delete("/api/v1/admin/roadmaps/quantum-computing/")
        assert resp.status_code == 204, resp.content
        assert not StandardRoadmap.objects.filter(
            key="quantum-computing").exists()
        # The user's own roadmap survives: it holds a copy.
        assert Roadmap.objects.filter(id=user_roadmap.id).exists()

    def test_delete_unknown_user_roadmap_is_404(self):
        admin = _admin_client()
        assert admin.delete("/api/v1/admin/roadmaps/users/999999/") \
            .status_code == 404


def _legacy_item(title, subtopics, resources, description="",
                 minutes=120):
    """One legacy-shaped item: 1-3 sub-topics, 0-1 resources.

    The old milestones/days pipeline stored exactly this: a
    short subtopics list, a single doc link (or none), often no
    description at all, and sometimes 0 minutes. It round-trips
    through _user_roadmap_to_schema_json as one module with the
    same 1-3 topics and 0-1 resources.
    """
    return {
        "title": title,
        "description": description,
        "minutes": minutes,
        "video_title": "",
        "video_channel": "",
        "video_url": "",
        "doc_title": "",
        "doc_url": "",
        "practice": "",
        "subtopics": subtopics,
        "difficulty": "beginner",
        "prerequisites": [],
        "outcomes": [],
        "project": "",
        "resources": resources,
    }


def _one_doc_resource(title):
    """A single docs resource — the most a legacy item has."""
    return [{"title": f"{title} docs",
             "url": "https://example.org/docs",
             "type": "docs", "is_free": True}]


def _make_legacy_user_roadmap(username="ayesha",
                              title="Frontend Developer"):
    """A stored roadmap in the OLD shape: 7 milestones, 1 item
    each (7 phases of 1 module, like the real Frontend
    Developer Version 2) — 1-3 topics and 0-1 resources per
    module, one milestone with no description and one item with
    0 minutes. The strict validator rejects this shape on
    every phase; the edit validator must accept it."""
    user = make_user(username)
    roadmap = Roadmap.objects.create(user=user, title=title,
                                     total_days=84, version=1,
                                     status="Active")
    phases = [
        ("HTML & CSS", "HTML Basics",
         ["Semantic HTML", "Forms"], _one_doc_resource("HTML"),
         "The page structure, first.", 120),
        ("JavaScript Basics", "JS Syntax",
         ["Variables", "Functions", "Arrays"],
         _one_doc_resource("JS"),
         "The language itself.", 120),
        ("Git & GitHub", "Git Basics",
         ["Commits"], _one_doc_resource("Git"),
         "Version control.", 120),
        ("React Basics", "Components",
         ["JSX", "Props"], _one_doc_resource("React"),
         "", 120),  # no description on this milestone
        ("State & Data", "Fetching Data",
         ["Fetch API", "JSON"], _one_doc_resource("Fetch"),
         "Data from the network.", 120),
        ("Testing", "Unit Tests",
         ["A first test"], [],  # no resources on this module
         "Prove it works.", 120),
        ("Build & Deploy", "Deploy",
         ["Build", "Hosting"], _one_doc_resource("Deploy"),
         "Ship it.", 0),  # 0 minutes on this item
    ]
    for order, (milestone_title, item_title, subtopics,
                resources, description, minutes) in enumerate(phases):
        Milestone.objects.create(
            roadmap=roadmap, title=milestone_title,
            description=description, order=order,
            items=[_legacy_item(item_title, subtopics, resources,
                                description=description,
                                minutes=minutes)])
    return roadmap


class TestAdminJsonEditLegacyShape:
    """Admin JSON edit of a LEGACY-shaped user roadmap.

    The stored roadmap was built by the old milestones/days
    pipeline, not by the strict schema draft — so the edit
    validator, not the strict one, must judge it. A title-only
    edit and a small topic rename both save as a new version;
    real mistakes are still 400 and save nothing.
    """

    def test_get_legacy_json_fails_strict_but_passes_edit(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        resp = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        assert resp.status_code == 200, resp.content
        assert len(resp.data["roadmap"]["phases"]) == 7
        # The strict validator still rejects this shape — the
        # new-build counts never loosened (see also
        # TestSchemaValidation in test_roadmap_agent_v3.py).
        ok, errors, _cleaned = validate_roadmap_json(
            resp.data["roadmap"])
        assert ok is False
        assert any("3 to 6 modules" in err for err in errors)
        # The edit validator accepts the stored shape as-is.
        ok, errors, _cleaned = validate_roadmap_json_for_edit(
            resp.data["roadmap"])
        assert ok, errors

    def test_title_only_edit_on_legacy_roadmap_saves_new_version(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["roadmap_title"] = "Frontend Developer Pro"
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["version"] == 2
        assert resp.data["title"] == "Frontend Developer Pro"
        # The old version is Archived, never overwritten.
        roadmap.refresh_from_db()
        assert roadmap.status == "Archived"
        assert roadmap.version == 1
        new_row = Roadmap.objects.get(id=resp.data["id"])
        assert new_row.status == "Active"
        assert new_row.version == 2
        assert new_row.change_reason == "Admin edit"
        # All 7 legacy milestones survived, 1 item each.
        assert new_row.milestones.count() == 7
        titles = [item["title"] for milestone in
                  new_row.milestones.all()
                  for item in (milestone.items or [])]
        assert titles == ["HTML Basics", "JS Syntax",
                          "Git Basics", "Components",
                          "Fetching Data", "Unit Tests", "Deploy"]

    def test_topic_rename_on_legacy_roadmap_saves_new_version(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["phases"][0]["modules"][0]["topics"][0] = \
            "Semantic HTML5"
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["version"] == 2
        new_row = Roadmap.objects.get(id=resp.data["id"])
        first = new_row.milestones.order_by("order").first()
        assert first.items[0]["subtopics"][0] == "Semantic HTML5"

    def test_invalid_json_on_legacy_roadmap_is_rejected(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": "{this is not json"},
            format="json")
        assert resp.status_code == 400, resp.content
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1
        assert roadmap.status == "Active"

    def test_empty_title_on_legacy_roadmap_is_rejected(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["roadmap_title"] = "   "
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 400, resp.content
        assert "must not be empty" in resp.data["detail"]
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1

    def test_empty_topic_on_legacy_roadmap_is_rejected(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["phases"][0]["modules"][0]["topics"][0] = "   "
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 400, resp.content
        assert "must not be empty" in resp.data["detail"]
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1

    def test_bad_resource_url_on_legacy_roadmap_is_rejected(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["phases"][0]["modules"][0]["resources"][0]["url"] = \
            "ftp://files.example.org/guide"
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 400, resp.content
        assert "must start with http" in resp.data["detail"]
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1

    def test_duplicate_module_title_on_legacy_roadmap_is_rejected(self):
        admin = _admin_client()
        roadmap = _make_legacy_user_roadmap()
        detail = admin.get(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/")
        edited = detail.data["roadmap"]
        edited["phases"][1]["modules"][0]["title"] = "HTML Basics"
        resp = admin.patch(
            f"/api/v1/admin/roadmaps/users/{roadmap.id}/",
            {"roadmap_json": json.dumps(edited)},
            format="json")
        assert resp.status_code == 400, resp.content
        assert "Duplicate module title" in resp.data["detail"]
        assert Roadmap.objects.filter(user=roadmap.user).count() == 1
        roadmap.refresh_from_db()
        assert roadmap.version == 1


class TestLegacyEditValidator:
    """The edit validator itself, on a legacy-shaped doc.

    Unit tests (no HTTP): the shape the admin GET returns for a
    legacy roadmap passes, and each integrity rule still bites.
    """

    def _legacy_doc(self):
        """A legacy-shaped doc, as the admin GET returns it."""
        return {
            "roadmap_title": "Frontend Developer",
            "goal": "Frontend Developer",
            "summary": "A 84-day roadmap to learn Frontend "
                       "Developer.",
            "estimated_duration_weeks": 12,
            "sources": [],
            "phases": [
                {"phase_number": 1, "title": "HTML & CSS",
                 "description": "", "duration_weeks": 2,
                 "modules": [
                     {"module_number": 1, "title": "HTML Basics",
                      "description": "", "estimated_hours": 0,
                      "difficulty": "beginner", "prerequisites": [],
                      "topics": ["Semantic HTML"],
                      "resources": [],
                      "outcomes": [], "project": ""}]},
                {"phase_number": 2, "title": "JavaScript Basics",
                 "description": "The language itself.",
                 "duration_weeks": 2,
                 "modules": [
                     {"module_number": 1, "title": "JS Syntax",
                      "description": "The language itself.",
                      "estimated_hours": 2, "difficulty": "beginner",
                      "prerequisites": [],
                      "topics": ["Variables", "Functions"],
                      "resources": [
                          {"title": "JS docs",
                           "url": "https://example.org/docs",
                           "type": "docs", "is_free": True}],
                      "outcomes": [], "project": ""}]},
            ],
        }

    def test_legacy_doc_passes_edit_but_not_strict(self):
        doc = self._legacy_doc()
        ok, errors, cleaned = validate_roadmap_json_for_edit(doc)
        assert ok, errors
        assert cleaned is not None
        assert len(cleaned["phases"]) == 2
        # The same doc is NOT a valid new build.
        ok, _errors, cleaned = validate_roadmap_json(doc)
        assert ok is False
        assert cleaned is None

    def test_placeholder_topic_fails_edit(self):
        doc = self._legacy_doc()
        doc["phases"][0]["modules"][0]["topics"][0] = "Lorem ipsum"
        ok, errors, _cleaned = validate_roadmap_json_for_edit(doc)
        assert ok is False
        assert any("placeholder" in err for err in errors)

    def test_empty_phase_title_fails_edit(self):
        doc = self._legacy_doc()
        doc["phases"][0]["title"] = "   "
        ok, errors, _cleaned = validate_roadmap_json_for_edit(doc)
        assert ok is False
        assert any("must not be empty" in err for err in errors)

    def test_no_topics_fails_edit(self):
        doc = self._legacy_doc()
        doc["phases"][0]["modules"][0]["topics"] = []
        ok, errors, _cleaned = validate_roadmap_json_for_edit(doc)
        assert ok is False
        assert any("at least 1 topic" in err for err in errors)
