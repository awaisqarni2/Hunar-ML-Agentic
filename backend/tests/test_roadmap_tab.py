"""Regression tests for Bug 3: the Roadmap tab never updated.

What happened (verified at API level): POST /chat/ "create a
frontend developer roadmap in 12 weeks" built the roadmap fine —
/roadmaps/active/ returned it with milestones, and /roadmaps/
listed it. The bug was the FRONTEND: Roadmap.jsx loaded once on
mount, so opening the tab while the build was still running got a
404 from /roadmaps/active/, showed an error banner, kept
roadmap=null, and never refetched.

These tests pin down the API side of that contract, so the frontend
fix has something solid to rely on:
(a) the full flow — chat ask -> the reply carries the finished
    roadmap, and the active roadmap returns WITH milestones, and
    the list shows it;
(b) with no roadmap yet, /roadmaps/active/ is 404 (the normal
    empty state the tab must treat as "no roadmap yet", not an
    error) — and the old /jobs/ polling endpoint is gone (404),
    because builds now run synchronously inside the request.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_roadmap_tab.py -q
"""
import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from tests.test_agents import make_user

pytestmark = pytest.mark.django_db(transaction=True)


def _logged_in_client(user):
    """Log the given user in (password demo1234) and return a client."""
    user.set_password("demo1234")
    user.pin_hash = make_password("123456")
    user.save(update_fields=["password", "pin_hash"])
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": user.username, "password": "demo1234"},
                       format="json")
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return authed


class TestRoadmapTabFlow:
    """Chat ask -> finished roadmap in the reply -> the tab shows it."""

    def test_chat_build_then_active_has_milestones(self):
        user = make_user("tab_user")
        client = _logged_in_client(user)
        # The exact Bug 3 repro: a plain-words roadmap ask in chat.
        # The chat asks the mode first ("Industry Standard or
        # Customised?") — "Customised" keeps the skills-first flow —
        # then for skills (none are known yet)...
        resp = client.post(
            "/api/v1/chat/",
            {"text": "create a frontend developer roadmap in 12 weeks"},
            format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["intent"] == "ROADMAP"
        assert resp.data["roadmap"] is None
        assert resp.data["options"] == ["Industry Standard", "Customised"]
        resp = client.post(
            "/api/v1/chat/", {"text": "Customised"}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["roadmap"] is None
        assert "skills" in resp.data["reply"]
        # ...then for the daily minutes (a fresh user has none set)...
        resp = client.post(
            "/api/v1/chat/", {"text": "I know HTML and CSS"},
            format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["roadmap"] is None
        assert "minutes a day" in resp.data["reply"]
        resp = client.post(
            "/api/v1/chat/", {"text": "60 minutes a day"},
            format="json")
        assert resp.status_code == 201, resp.content
        # No style question any more: the minutes answer builds at
        # once — in this same request, and the reply carries the
        # finished roadmap (no polling any more).
        assert resp.data["intent"] == "ROADMAP"
        assert resp.data["roadmap"] is not None
        assert resp.data["roadmap"]["title"] == "Frontend Developer Roadmap"
        assert len(resp.data["roadmap"]["milestones"]) >= 4
        # What the Roadmap tab reads: the active roadmap, WITH milestones.
        active = client.get("/api/v1/roadmaps/active/")
        assert active.status_code == 200, active.content
        assert active.data["title"] == "Frontend Developer Roadmap"
        assert active.data["total_days"] == 84  # "12 weeks" in days
        assert len(active.data["milestones"]) >= 4
        assert active.data["milestones"][0]["items"]
        # And the "My roadmaps" list shows the same roadmap.
        listed = client.get("/api/v1/roadmaps/")
        assert listed.status_code == 200, listed.content
        ids = [row["id"] for row in listed.data]
        assert active.data["id"] in ids

    def test_active_is_404_with_no_roadmap_and_jobs_is_gone(self):
        """No roadmap yet: active is 404 (normal empty state).

        This is the state the old tab mishandled: it turned this 404
        into an error banner and never looked again. The tab must
        treat 404 as "no roadmap yet", not an error. And there is
        nothing to poll any more: builds run synchronously, so
        /jobs/ is gone (404).
        """
        user = make_user("tab_empty_user")
        client = _logged_in_client(user)
        active = client.get("/api/v1/roadmaps/active/")
        assert active.status_code == 404, active.content
        assert client.get("/api/v1/jobs/").status_code == 404
        assert client.get("/api/v1/jobs/1/").status_code == 404
