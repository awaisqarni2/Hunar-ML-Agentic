"""Tests for admin roadmap management (Nov 2026, Item 1).

What they prove, end to end (no real key, no network):
(a) The admin list shows STORED rows only: after the vendored
    rows are deleted (migration 0010), none of the 13 vendored
    keys appears in the list — the snapshot files are not
    library entries and are never re-added from
    knowledge.retrieve.list_roadmaps(). The stored list is then
    empty, but a real user roadmap still shows up under
    "user_roadmaps" (see (g)).
(b) An admin uploads a .txt template -> 201, it appears in the
    admin list AND in GET /roadmaps/standard/, and a standard
    build with standard_key=<new> builds it as-is.
(c) find_roadmap finds an uploaded template by its keywords, and
    search works on its topics.
(d) Deactivation hides a template from the standard library and
    from matching; re-activation brings it back.
(e) Deleting a vendored key is refused (400); deleting an uploaded
    row works (204) and removes it everywhere.
(f) A normal (non-admin) user gets 403 on every /admin/roadmaps/*
    route; bad uploads (duplicate key, wrong file type, empty
    plan) are 400s; a PATCH with invalid milestones is a 400.
(g) GET /admin/roadmaps/ also lists every user's Roadmap under
    "user_roadmaps" — owner, title/goal, version, status, days,
    created date, newest first, kind "user" — while standard
    rows stay under "roadmaps" with kind "standard"; ?search=
    filters both lists (title/goal or owner for the user list).

Run from backend/:  ../.venv/bin/python -m pytest tests/test_admin_roadmaps.py -v
"""
import pytest
from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from agents.roadmap_engine import match_template
from knowledge.retrieve import find_roadmap, search_nodes
from roadmaps.models import Roadmap, StandardRoadmap
from tests.test_agents import make_user

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _seeded_standard_roadmaps(db):
    """Re-seed the stored templates for every test in this file.

    The migration seeds them on a fresh database, but
    pytest-django rolls those rows back with the first
    transaction=True test (see roadmaps/seed.py) — so each test
    re-seeds here, inside its own transaction, where the rows
    stay visible. Idempotent: rows that already exist are kept.
    """
    from roadmaps.seed import seed_standard_roadmaps

    seed_standard_roadmaps()

# A small template file: two milestones, four topics. Headings are
# milestones ("# ..."), bullets underneath are their topics.
QUANTUM_TEXT = (
    "# Quantum Basics\n"
    "- Qubits and superposition (45 min)\n"
    "- Quantum gates\n"
    "# Quantum Algorithms\n"
    "- Grover's search (60 min)\n"
    "- Shor's algorithm\n"
)
QUANTUM_KEY = "quantum-computing"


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


def _upload(admin, key=QUANTUM_KEY, text=QUANTUM_TEXT,
            title="Quantum Computing", keywords="quantum computing"):
    """Upload a template file as the admin; return the response."""
    upload = SimpleUploadedFile("quantum.txt", text.encode("utf-8"),
                                content_type="text/plain")
    return admin.post("/api/v1/admin/roadmaps/upload/",
                      {"file": upload, "key": key, "title": title,
                       "keywords": keywords},
                      format="multipart")


def _standard_keys(client):
    """The keys GET /roadmaps/standard/ currently lists."""
    resp = client.get("/api/v1/roadmaps/standard/")
    assert resp.status_code == 200, resp.content
    return {entry["key"] for entry in resp.data["standards"]}


def _admin_list_all(admin):
    """Every page of the admin list, merged into one dict.

    The admin list paginates each section at 10 rows a page
    (?page=N for standards, ?user_page=N for user roadmaps), so
    a test that needs the WHOLE list — the 13 seeded templates
    plus an upload is 14 rows — must walk the pages instead of
    reading page 1. Returns {"roadmaps": [...],
    "user_roadmaps": [...]} with every row from every page.
    """
    roadmaps, user_roadmaps = [], []
    page = 1
    while True:
        resp = admin.get(f"/api/v1/admin/roadmaps/?page={page}")
        assert resp.status_code == 200, resp.content
        roadmaps += resp.data["roadmaps"]
        if page >= resp.data["standard_total_pages"]:
            break
        page += 1
    page = 1
    while True:
        resp = admin.get(
            f"/api/v1/admin/roadmaps/?user_page={page}")
        assert resp.status_code == 200, resp.content
        user_roadmaps += resp.data["user_roadmaps"]
        if page >= resp.data["user_total_pages"]:
            break
        page += 1
    return {"roadmaps": roadmaps, "user_roadmaps": user_roadmaps}


class TestSeededVendoredRows:
    """The admin list shows stored rows only — never the snapshots.

    The fixture above re-seeds the 13 vendored rows (that is how
    the tests see a pre-migration database). Once those rows are
    deleted — what migration 0010 did in production — none of the
    13 keys may appear in the admin list any more: the list used
    to re-add every vendored key with no stored row from
    knowledge.retrieve.list_roadmaps(), so all 13 still showed
    as "Vendored • Active" after the deletion. The 9 curated
    keys still exist as hardcoded templates, so they stay in
    GET /roadmaps/standard/; the 4 vendored-only keys leave the
    standard library too.
    """

    def test_deleted_vendored_rows_never_appear_in_admin_list(self):
        from django.core.management import call_command

        from agents.roadmap_engine import standard_library

        admin = _admin_client()
        user = _user_client()
        # One real user roadmap exists — it must survive the
        # vendored deletion and show up under "user_roadmaps".
        from django.contrib.auth import get_user_model

        owner = get_user_model().objects.get(username="ayesha")
        Roadmap.objects.create(user=owner, title="Data Analyst",
                               total_days=84, version=1,
                               status="Active")
        # Sanity: the seeded rows are there before the deletion.
        # (The whole list: 13 seeded rows is two pages.)
        listed = _admin_list_all(admin)
        assert {row["key"] for row in listed["roadmaps"]} >= {
            "frontend", "qa"}
        # Delete the vendored rows, exactly as migration 0010 did.
        call_command("delete_vendored_roadmaps")
        assert StandardRoadmap.objects.filter(
            source="vendored").count() == 0
        # The admin list is now empty of vendored keys — the
        # snapshot files are not re-added as list entries.
        listed = _admin_list_all(admin)
        by_key = {row["key"]: row for row in listed["roadmaps"]}
        for key in ("frontend", "backend", "data_analyst", "ui_ux",
                    "devops", "ai_engineer", "ml_engineer",
                    "data_science", "cyber_security", "full_stack",
                    "android", "qa", "technical_writer"):
            assert key not in by_key, key
        # The stored list is empty — but the user roadmap is
        # still listed, under "user_roadmaps", not "roadmaps".
        assert listed["roadmaps"] == []
        assert [row["title"]
                for row in listed["user_roadmaps"]] == \
            ["Data Analyst"]
        assert listed["user_roadmaps"][0]["owner"] == "ayesha"
        assert listed["user_roadmaps"][0]["kind"] == "user"
        assert listed["user_roadmaps"][0]["version"] == 1
        assert listed["user_roadmaps"][0]["status"] == "Active"
        # The standard library keeps the 9 hardcoded templates
        # but loses the 4 vendored-only keys.
        library_keys = {entry["key"] for entry in standard_library()}
        for key in ("full_stack", "android", "qa",
                    "technical_writer"):
            assert key not in library_keys, key
        for key in ("frontend", "backend", "data_analyst", "ui_ux",
                    "devops", "ai_engineer", "ml_engineer",
                    "data_science", "cyber_security"):
            assert key in library_keys, key
        # And the user-facing endpoint agrees (no stored rows to
        # add, so it is exactly the 9 hardcoded templates).
        assert _standard_keys(user) == {
            "frontend", "backend", "data_analyst", "ui_ux",
            "devops", "ai_engineer", "ml_engineer",
            "data_science", "cyber_security"}


class TestUserRoadmapsInAdminList:
    """GET /admin/roadmaps/ lists every user's roadmap too.

    The admin page shows ALL roadmaps in the system: stored
    templates under "roadmaps" (kind "standard") and every user's
    own Roadmap under "user_roadmaps" (kind "user", newest
    first). The two lists are separate keys, so the frontend can
    label them apart — and a user roadmap is never a template
    entry, so it never shows up under "roadmaps".
    """

    def _make_roadmap(self, username, title, version=1,
                      status="Active", days=84):
        """Create a user roadmap row straight in the database."""
        user = make_user(username)
        return Roadmap.objects.create(
            user=user, title=title, total_days=days,
            version=version, status=status)

    def test_user_roadmaps_appear_with_owner_version_status(self):
        admin = _admin_client()
        self._make_roadmap("ayesha", "Data Analyst", version=1)
        self._make_roadmap("bilal", "AI Engineer", version=2,
                           status="Archived", days=60)
        resp = admin.get("/api/v1/admin/roadmaps/")
        assert resp.status_code == 200, resp.content
        listed = resp.data["user_roadmaps"]
        assert len(listed) == 2
        # Newest first: Bilal's roadmap was created second.
        assert listed[0]["title"] == "AI Engineer"
        assert listed[0]["goal"] == "AI Engineer"
        assert listed[0]["owner"] == "bilal"
        assert listed[0]["kind"] == "user"
        assert listed[0]["version"] == 2
        assert listed[0]["status"] == "Archived"
        assert listed[0]["total_days"] == 60
        assert listed[0]["created_at"]
        assert listed[1]["title"] == "Data Analyst"
        assert listed[1]["goal"] == "Data Analyst"
        assert listed[1]["owner"] == "ayesha"
        assert listed[1]["kind"] == "user"
        assert listed[1]["version"] == 1
        assert listed[1]["status"] == "Active"
        assert listed[1]["total_days"] == 84
        assert listed[1]["created_at"]

    def test_standard_rows_still_listed_under_roadmaps(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        self._make_roadmap("ayesha", "Data Analyst")
        # The whole list: 13 seeded rows + the upload is two pages.
        listed = _admin_list_all(admin)
        by_key = {row["key"]: row for row in listed["roadmaps"]}
        assert QUANTUM_KEY in by_key
        assert by_key[QUANTUM_KEY]["kind"] == "standard"
        assert by_key[QUANTUM_KEY]["usage"] == 0
        # The user roadmap is in its own list, not in "roadmaps".
        assert len(listed["user_roadmaps"]) == 1
        assert listed["user_roadmaps"][0]["title"] == "Data Analyst"
        assert listed["user_roadmaps"][0]["kind"] == "user"
        assert "Data Analyst" not in {
            row["title"] for row in listed["roadmaps"]}

    def test_search_filters_both_lists(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        # A goal no template matches, so the title search can only
        # hit the user roadmap (the seeded "data_analyst" template
        # would match a "Data Analyst" title search too).
        self._make_roadmap("ayesha", "Marine Biology")
        # "quantum" matches only the uploaded template.
        resp = admin.get("/api/v1/admin/roadmaps/?search=quantum")
        assert resp.status_code == 200, resp.content
        assert {row["key"] for row in resp.data["roadmaps"]} == \
            {QUANTUM_KEY}
        assert resp.data["user_roadmaps"] == []
        # "marine" matches only the user roadmap.
        resp = admin.get("/api/v1/admin/roadmaps/?search=marine")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmaps"] == []
        assert [row["title"]
                for row in resp.data["user_roadmaps"]] == \
            ["Marine Biology"]
        # An owner username matches their roadmap, not templates.
        resp = admin.get("/api/v1/admin/roadmaps/?search=ayesha")
        assert resp.status_code == 200, resp.content
        assert resp.data["roadmaps"] == []
        assert [row["owner"]
                for row in resp.data["user_roadmaps"]] == ["ayesha"]

    def test_non_admin_cannot_see_user_roadmaps(self):
        _admin_client()
        self._make_roadmap("ayesha", "Data Analyst")
        user = _user_client("ayesha2")
        assert user.get("/api/v1/admin/roadmaps/").status_code == 403


class TestAdminUpload:
    """Upload -> list -> standard library -> standard build."""

    def test_upload_appears_in_list_and_standard_library(self):
        admin = _admin_client()
        resp = _upload(admin)
        assert resp.status_code == 201, resp.content
        assert resp.data["key"] == QUANTUM_KEY
        assert resp.data["source"] == "uploaded"
        assert resp.data["is_active"] is True
        assert resp.data["topics"] == 4
        assert resp.data["uploaded_by"] == "admin"
        assert resp.data["original_filename"] == "quantum.txt"
        # The admin list shows it, with its keywords.
        # (The whole list: 13 seeded rows + the upload is two pages.)
        listed = _admin_list_all(admin)
        by_key = {row["key"]: row for row in listed["roadmaps"]}
        assert QUANTUM_KEY in by_key
        assert "quantum computing" in by_key[QUANTUM_KEY]["keywords"]
        # And any logged-in user sees it in the standard library.
        user = _user_client()
        assert QUANTUM_KEY in _standard_keys(user)
        entry = next(e for e in user.get(
            "/api/v1/roadmaps/standard/").data["standards"]
            if e["key"] == QUANTUM_KEY)
        assert entry["title"] == "Quantum Computing Roadmap"
        assert entry["milestone_count"] == 2
        assert entry["topic_count"] == 4

    def test_standard_build_from_uploaded_template(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        client = _user_client()
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Quantum Computing",
                            "build_mode": "standard",
                            "standard_key": QUANTUM_KEY},
                           format="json")
        assert resp.status_code == 201, resp.content
        roadmap = Roadmap.objects.get(id=resp.data["id"])
        assert roadmap.standard_key == QUANTUM_KEY
        assert roadmap.build_mode == "standard"
        assert roadmap.total_days == 84
        titles = [item["title"] for milestone in roadmap.milestones.all()
                  for item in (milestone.items or [])]
        assert "Qubits and superposition" in titles
        assert "Grover's search" in titles
        # The admin list now shows one use of the template.
        # (The whole list: 13 seeded rows + the upload is two pages.)
        listed = _admin_list_all(admin)
        by_key = {row["key"]: row for row in listed["roadmaps"]}
        assert by_key[QUANTUM_KEY]["usage"] == 1

    def test_find_roadmap_finds_uploaded_by_keyword(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        snapshot = find_roadmap("Quantum Computing")
        assert snapshot is not None
        assert snapshot["key"] == QUANTUM_KEY
        assert snapshot["topics"][0]["title"] == "Qubits and superposition"
        ranked = search_nodes(QUANTUM_KEY, "Grover", limit=3)
        assert ranked and ranked[0]["topic"] == "Grover's search"
        # And the engine matches the goal to the uploaded template.
        key, _template = match_template("Quantum Computing")
        assert key == QUANTUM_KEY

    def test_upload_validation(self):
        admin = _admin_client()
        # A duplicate key is refused.
        assert _upload(admin).status_code == 201
        assert _upload(admin).status_code == 400
        # A bad key is refused.
        bad = SimpleUploadedFile("q.txt", QUANTUM_TEXT.encode("utf-8"),
                                 content_type="text/plain")
        resp = admin.post("/api/v1/admin/roadmaps/upload/",
                          {"file": bad, "key": "Bad Key!",
                           "title": "Bad"},
                          format="multipart")
        assert resp.status_code == 400
        # Only PDF / .txt files are accepted.
        bad = SimpleUploadedFile("q.md", QUANTUM_TEXT.encode("utf-8"),
                                 content_type="text/plain")
        resp = admin.post("/api/v1/admin/roadmaps/upload/",
                          {"file": bad, "key": "quantum-md",
                           "title": "MD"},
                          format="multipart")
        assert resp.status_code == 400
        # A file with no headings has no plan in it.
        bad = SimpleUploadedFile("empty.txt", b"just some words\n",
                                 content_type="text/plain")
        resp = admin.post("/api/v1/admin/roadmaps/upload/",
                          {"file": bad, "key": "quantum-empty",
                           "title": "Empty"},
                          format="multipart")
        assert resp.status_code == 400


class TestAdminEditDeactivateDelete:
    """PATCH edits in place; deactivation hides; vendored never deletes."""

    def test_deactivation_hides_template(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        user = _user_client()
        assert QUANTUM_KEY in _standard_keys(user)
        resp = admin.patch(f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/",
                           {"is_active": False}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["is_active"] is False
        assert QUANTUM_KEY not in _standard_keys(user)
        assert match_template("Quantum Computing") == (None, None)
        assert find_roadmap("Quantum Computing") is None
        # Re-activation brings it straight back.
        resp = admin.patch(f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/",
                           {"is_active": True}, format="json")
        assert resp.status_code == 200
        assert QUANTUM_KEY in _standard_keys(user)

    def test_deactivating_a_vendored_key_hides_it_too(self):
        admin = _admin_client()
        user = _user_client()
        assert "frontend" in _standard_keys(user)
        resp = admin.patch("/api/v1/admin/roadmaps/frontend/",
                           {"is_active": False}, format="json")
        assert resp.status_code == 200, resp.content
        assert "frontend" not in _standard_keys(user)

    def test_patch_edits_title_keywords_and_milestones(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        resp = admin.patch(f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/",
                           {"title": "Quantum Computing Pro",
                            "keywords": "quantum, qubits"},
                           format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["title"] == "Quantum Computing Pro"
        assert resp.data["keywords"] == ["quantum", "qubits"]
        # Milestones can be edited too — but an invalid plan is a 400.
        bad = admin.patch(f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/",
                          {"milestones": [{"title": "Empty",
                                           "items": []}]},
                          format="json")
        assert bad.status_code == 400
        detail = admin.get(f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/")
        assert detail.status_code == 200
        assert detail.data["title"] == "Quantum Computing Pro"
        assert len(detail.data["milestones"]) == 2
        assert detail.data["milestones"][0]["items"][0]["title"] == \
            "Qubits and superposition"

    def test_delete_vendored_key_is_refused(self):
        admin = _admin_client()
        resp = admin.delete("/api/v1/admin/roadmaps/frontend/")
        assert resp.status_code == 400, resp.content
        assert "deactivate" in resp.data["detail"].lower()
        assert StandardRoadmap.objects.filter(key="frontend").exists()

    def test_delete_uploaded_row_works(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        user = _user_client()
        assert QUANTUM_KEY in _standard_keys(user)
        resp = admin.delete(f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/")
        assert resp.status_code == 204, resp.content
        assert not StandardRoadmap.objects.filter(
            key=QUANTUM_KEY).exists()
        assert QUANTUM_KEY not in _standard_keys(user)
        assert admin.get(
            f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/").status_code == 404

    def test_detail_404_for_unknown_key(self):
        admin = _admin_client()
        assert admin.get(
            "/api/v1/admin/roadmaps/no-such-key/").status_code == 404


class TestNonAdminForbidden:
    """A normal user gets 403 on every admin roadmaps route."""

    def test_non_admin_403_everywhere(self):
        admin = _admin_client()
        assert _upload(admin).status_code == 201
        user = _user_client("ayesha2")
        assert user.get("/api/v1/admin/roadmaps/").status_code == 403
        assert _upload(user).status_code == 403
        assert user.get(
            f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/").status_code == 403
        assert user.patch(
            f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/",
            {"title": "Hacked"}, format="json").status_code == 403
        assert user.delete(
            f"/api/v1/admin/roadmaps/{QUANTUM_KEY}/").status_code == 403
        # ... and the uploaded template is still there afterwards.
        assert StandardRoadmap.objects.filter(key=QUANTUM_KEY).exists()
