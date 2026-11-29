"""End-to-end API walkthrough — the "full functionality test".

What it does: one scripted user journey through the REAL API, in
order, each step asserting its expected status + payload:
register -> login -> PIN verify -> general chat -> roadmap build in
chat (synchronous: the reply carries the finished roadmap, no
polling) -> tasks for today -> mark a task done ->
progress -> generate the daily report -> missed-day check-in ->
change a setting (report time) via chat -> admin login -> admin LLM
provider test (faked provider call).

No real API key or network is used: general chat is faked to the
offline reply, and the provider Test button is faked at the HTTP
layer (the same fake the provider tests use) so it proves the
endpoint + wiring, not a live provider.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_e2e_walkthrough.py -q
"""
from datetime import date, timedelta

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from tasks.models import DailyTask

pytestmark = pytest.mark.django_db(transaction=True)

TODAY = date.today()


class TestEndToEndWalkthrough:
    """One user, one journey, every step asserted."""

    def test_full_walkthrough(self, monkeypatch):
        # No provider anywhere in this walkthrough: general chat
        # falls back to the canned offline reply, and the roadmap
        # build uses the SmartLocal engine. (A real LLM call needs
        # the user's real key on their own machine.)
        def no_llm(prompt, system=None, role="general", http_post=None,
                   fast=False):
            return None, None, None, None

        monkeypatch.setattr("agents.llm.ask_llm_with_source", no_llm)
        client = APIClient()

        # 1. Register — a brand-new account.
        resp = client.post("/api/v1/auth/register/", {
            "name": "Ayesha", "email": "e2e@hunar.local",
            "username": "e2e_ayesha", "password": "demo1234",
            "pin": "123456", "pin2": "123456"}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["username"] == "e2e_ayesha"

        # 2. Login — returns the access token.
        resp = client.post("/api/v1/auth/login/",
                           {"username": "e2e_ayesha", "password": "demo1234"},
                           format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["access"]
        authed = APIClient()
        authed.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")

        # 3. PIN verify — unlocks the session, returns a fresh token.
        resp = authed.post("/api/v1/pin/verify/", {"pin": "123456"},
                           format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["access"]
        authed.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        from django.contrib.auth import get_user_model
        from profiles.models import PlanSettings

        e2e_user = get_user_model().objects.get(username="e2e_ayesha")
        settings_row, _ = PlanSettings.objects.get_or_create(user=e2e_user)
        settings_row.working_days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        settings_row.save(update_fields=["working_days"])

        # 4. General chat — a plain question, answered (offline) at once.
        resp = authed.post("/api/v1/chat/",
                           {"text": "hello, how are you?"}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["intent"] == "GENERAL"
        assert resp.data["roadmap"] is None
        assert "I can help with your learning plan" in resp.data["reply"]

        # 5. Roadmap build in chat — plain words, no magic phrase.
        # The chat asks the mode first ("Industry Standard or
        # Customised?") — "Customised" keeps the skills-first flow —
        # then for skills (a fresh user knows none)...
        resp = authed.post(
            "/api/v1/chat/",
            {"text": "create a frontend developer roadmap in 12 weeks"},
            format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["intent"] == "ROADMAP"
        assert resp.data["roadmap"] is None
        assert resp.data["options"] == ["Industry Standard", "Customised"]
        resp = authed.post(
            "/api/v1/chat/", {"text": "Customised"}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["roadmap"] is None
        assert "skills" in resp.data["reply"]
        # ...then for the daily minutes (a fresh user has none set)...
        resp = authed.post(
            "/api/v1/chat/", {"text": "I know HTML and CSS"},
            format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["roadmap"] is None
        assert "minutes a day" in resp.data["reply"]
        resp = authed.post(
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

        # 5b. The roadmap is there for the Roadmap tab to show.
        active = authed.get("/api/v1/roadmaps/active/")
        assert active.status_code == 200, active.content
        assert active.data["title"] == "Frontend Developer Roadmap"
        assert len(active.data["milestones"]) >= 4

        # 6. Tasks for today — the build assigned the next 7 days.
        resp = authed.get(
            f"/api/v1/tasks/?from={TODAY.isoformat()}&to={(TODAY + timedelta(days=7)).isoformat()}")
        assert resp.status_code == 200, resp.content
        assert len(resp.data) >= 1
        task_id = resp.data[0]["id"]

        # 7. Mark a task done.
        resp = authed.post(f"/api/v1/tasks/{task_id}/complete/",
                           {"method": "Chat"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Done"

        # 8. Progress — the done task shows up in the numbers.
        resp = authed.get("/api/v1/progress/")
        assert resp.status_code == 200, resp.content
        assert resp.data["streak"] >= 1
        assert resp.data["completion_rate_7d"] > 0
        assert "roadmap_percent" in resp.data

        # 9. Generate the daily report — numbers match today's tasks.
        resp = authed.post("/api/v1/reports/generate/", {}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["assigned"] >= 1
        assert resp.data["completed"] >= 1
        assert resp.data["summary"]
        report_date = resp.data["report_date"]

        # 9b. The report can be read back by date.
        resp = authed.get(f"/api/v1/reports/{report_date}/")
        assert resp.status_code == 200, resp.content
        assert resp.data["completed"] >= 1

        # 10. Missed-day check-in — a task left Pending yesterday.
        user = User.objects.get(username="e2e_ayesha")
        DailyTask.objects.create(
            user=user, title="Yesterday's unfinished topic",
            date=TODAY - timedelta(days=1), minutes=45,
            status=DailyTask.Status.PENDING)
        resp = authed.get("/api/v1/checkin/pending/")
        assert resp.status_code == 200, resp.content
        assert len(resp.data) >= 1
        checkin_id = resp.data[0]["id"]
        resp = authed.post(f"/api/v1/checkin/{checkin_id}/resolve/",
                           {"choice": "CarryOver", "done_task_ids": [],
                            "reason": "fell behind"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Done"
        assert resp.data["choice"] == "CarryOver"

        # 11. Change a setting — daily minutes to 90.
        # NOTE (Nov 2026): the old step 11 changed the report time
        # via chat; the scheduled report (and its setting) is gone,
        # so this step now changes daily minutes instead.
        resp = authed.patch("/api/v1/settings/",
                            {"daily_minutes": 90}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["daily_minutes"] == 90
        assert "report_time" not in resp.data
        resp = authed.get("/api/v1/settings/")
        assert resp.status_code == 200, resp.content
        assert resp.data["daily_minutes"] == 90

        # 12. Admin login + LLM provider test (faked provider call).
        User.objects.create_user(
            username="admin", email="admin@hunar.local",
            password="admin123", role="Admin",
            pin_hash=make_password("123456"),
            is_staff=True, is_superuser=True)
        resp = client.post("/api/v1/auth/login/",
                           {"username": "admin", "password": "admin123"},
                           format="json")
        assert resp.status_code == 200, resp.content
        admin = APIClient()
        admin.credentials(
            HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        resp = admin.post("/api/v1/admin/llm-providers/", {
            "label": "Groq main", "provider": "groq",
            "api_key": "gsk_testkey12345678", "priority": 5,
            "reasoning_model": "openai/gpt-oss-20b",
            "general_model": "openai/gpt-oss-20b",
            "is_active": True}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["masked_key"]  # the full key never comes back
        assert "gsk_testkey12345678" not in str(resp.data)
        config_id = resp.data["id"]

        def fake_post(url, payload, headers, http_post=None):
            # The provider "answers" Say OK — no real network.
            return {"choices": [{"message": {"content": "OK"}}]}

        monkeypatch.setattr("agents.llm._post_json", fake_post)
        resp = admin.post(
            f"/api/v1/admin/llm-providers/{config_id}/test/", {},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "ok"
        assert resp.data["checked"] == "live"
        assert "Successfully integrated" in resp.data["detail"]
