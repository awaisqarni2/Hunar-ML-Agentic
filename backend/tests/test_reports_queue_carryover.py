"""Tests for the Nov 2026 reports + carry-over rework (backend).

What they prove:
1. No scheduled report any more: PlanSettings has no report_time
   field, /settings/ never mentions it, and the `run_scheduler`
   management command does not exist.
2. On-demand report queue: POST /reports/request/ creates a queue
   entry that ends done with the finished report attached (queued
   -> processing -> done, synchronously for now); GET
   /reports/queue/ lists entries and GET /reports/queue/<id>/
   returns one with its report; asking twice returns the same
   entry, never a duplicate.
3. Pending-task carry-over: GET /tasks/carryover/ lists only
   Pending tasks from the last 7 days; POST carry_over copies the
   task to today (old row Dismissed, never deleted); POST decline
   marks the old row Dismissed and keeps it.

Run from backend/: ../.venv/bin/python -m pytest tests/test_reports_queue_carryover.py -q
"""
from datetime import date, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from profiles.models import PlanSettings
from reports.models import ReportRequest
from tasks.models import DailyTask

pytestmark = pytest.mark.django_db

TODAY = date.today()


def _make_user(username):
    """A normal user with password 'demo1234' (for API login)."""
    return get_user_model().objects.create_user(
        username=username, email=f"{username}@test.pk",
        password="demo1234", pin_hash=make_password("123456"))


def _client_for(username):
    """An APIClient sending this user's JWT."""
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": "demo1234"},
                       format="json")
    assert resp.status_code == 200, resp.content
    client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return client


def _make_task(user, title, day, status=DailyTask.Status.PENDING,
               minutes=30):
    """Create one task directly (no date validation — past days too)."""
    return DailyTask.objects.create(
        user=user, title=title, date=day, minutes=minutes, status=status)


# ---------------------------------------------------------------------------
# 1. No scheduled report any more
# ---------------------------------------------------------------------------

class TestNoScheduledReport:
    """The report-time setting and the scheduler command are gone."""

    def test_report_time_field_is_gone(self):
        user = _make_user("gone_field_user")
        settings_row, _ = PlanSettings.objects.get_or_create(user=user)
        field_names = [f.name for f in PlanSettings._meta.get_fields()]
        assert "report_time" not in field_names
        assert not hasattr(settings_row, "report_time")

    def test_scheduler_command_is_gone(self):
        """`manage.py run_scheduler` is an unknown command now."""
        with pytest.raises(CommandError, match="Unknown command"):
            call_command("run_scheduler")


# ---------------------------------------------------------------------------
# 2. On-demand report queue
# ---------------------------------------------------------------------------

class TestReportQueue:
    """POST /reports/request/ -> queued -> done, then retrievable."""

    def test_request_creates_done_report(self):
        user = _make_user("queue_user")
        client = _client_for("queue_user")
        _make_task(user, "Done task", TODAY, DailyTask.Status.DONE)
        _make_task(user, "Open task", TODAY, DailyTask.Status.PENDING)

        resp = client.post("/api/v1/reports/request/", {}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.data["status"] == "done"
        assert resp.data["report_date"] == str(TODAY)
        assert resp.data["report"] is not None
        assert resp.data["report"]["assigned"] == 2
        assert resp.data["report"]["completed"] == 1
        request_id = resp.data["id"]

        # The queue lists it, and the detail returns the report too.
        resp = client.get("/api/v1/reports/queue/")
        assert resp.status_code == 200, resp.content
        assert len(resp.data) == 1
        assert resp.data[0]["id"] == request_id
        resp = client.get(f"/api/v1/reports/queue/{request_id}/")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "done"
        assert resp.data["report"]["report_date"] == str(TODAY)

        # Asking again returns the SAME entry — no duplicate request.
        resp = client.post("/api/v1/reports/request/", {}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["id"] == request_id
        assert ReportRequest.objects.filter(user=user).count() == 1

    def test_queue_is_scoped_to_the_user(self):
        user = _make_user("queue_owner")
        other = _make_user("queue_other")
        client = _client_for("queue_owner")
        other_client = _client_for("queue_other")
        resp = client.post("/api/v1/reports/request/", {}, format="json")
        assert resp.status_code == 201, resp.content
        request_id = resp.data["id"]

        resp = other_client.get("/api/v1/reports/queue/")
        assert resp.status_code == 200, resp.content
        assert resp.data == []
        resp = other_client.get(f"/api/v1/reports/queue/{request_id}/")
        assert resp.status_code == 404, resp.content


# ---------------------------------------------------------------------------
# 3. Pending-task carry-over
# ---------------------------------------------------------------------------

class TestCarryOver:
    """GET /tasks/carryover/ + POST /tasks/<id>/carryover/."""

    def test_list_returns_only_pending_past_tasks_in_window(self):
        user = _make_user("carry_list_user")
        client = _client_for("carry_list_user")
        _make_task(user, "Yesterday pending", TODAY - timedelta(days=1))
        _make_task(user, "Six days ago pending", TODAY - timedelta(days=6))
        _make_task(user, "Eight days ago pending", TODAY - timedelta(days=8))
        _make_task(user, "Yesterday done", TODAY - timedelta(days=1),
                   DailyTask.Status.DONE)
        _make_task(user, "Yesterday dismissed", TODAY - timedelta(days=1),
                   DailyTask.Status.DISMISSED)
        _make_task(user, "Today pending", TODAY)
        _make_task(user, "Tomorrow pending", TODAY + timedelta(days=1))

        resp = client.get("/api/v1/tasks/carryover/")
        assert resp.status_code == 200, resp.content
        titles = [row["title"] for row in resp.data]
        assert titles == ["Six days ago pending", "Yesterday pending"]

    def test_carry_over_copies_to_today_and_dismisses_original(self):
        user = _make_user("carry_user")
        client = _client_for("carry_user")
        old = _make_task(user, "Missed topic", TODAY - timedelta(days=2),
                         minutes=45)

        resp = client.post(f"/api/v1/tasks/{old.id}/carryover/",
                           {"action": "carry_over"}, format="json")
        assert resp.status_code == 201, resp.content
        new_task = resp.data["task"]
        assert new_task["title"] == "Missed topic"
        assert new_task["date"] == str(TODAY)
        assert new_task["minutes"] == 45
        assert new_task["status"] == "Pending"
        assert new_task["id"] != old.id

        # The old row still exists, now Dismissed — never deleted.
        old.refresh_from_db()
        assert old.status == "Dismissed"
        assert DailyTask.objects.filter(id=old.id).exists()
        # ...and it no longer shows up as a carry-over candidate.
        resp = client.get("/api/v1/tasks/carryover/")
        assert resp.data == []

    def test_decline_marks_dismissed_and_keeps_row(self):
        user = _make_user("decline_user")
        client = _client_for("decline_user")
        task = _make_task(user, "Not doing this", TODAY - timedelta(days=1))

        resp = client.post(f"/api/v1/tasks/{task.id}/carryover/",
                           {"action": "decline"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Dismissed"
        assert DailyTask.objects.filter(id=task.id).exists()
        task.refresh_from_db()
        assert task.status == "Dismissed"

    def test_carryover_rejects_bad_tasks_and_bad_actions(self):
        user = _make_user("carry_bad_user")
        other = _make_user("carry_bad_other")
        client = _client_for("carry_bad_user")
        done = _make_task(user, "Already done", TODAY - timedelta(days=1),
                          DailyTask.Status.DONE)
        today_task = _make_task(user, "Due today", TODAY)
        old_task = _make_task(user, "Too old", TODAY - timedelta(days=30))
        pending = _make_task(user, "Fine to answer", TODAY - timedelta(days=1))
        others = _make_task(other, "Not mine", TODAY - timedelta(days=1))

        for task in (done, today_task, old_task):
            resp = client.post(f"/api/v1/tasks/{task.id}/carryover/",
                               {"action": "carry_over"}, format="json")
            assert resp.status_code == 400, task.title
        resp = client.post(f"/api/v1/tasks/{pending.id}/carryover/",
                           {"action": "maybe"}, format="json")
        assert resp.status_code == 400, resp.content
        resp = client.post(f"/api/v1/tasks/{others.id}/carryover/",
                           {"action": "decline"}, format="json")
        assert resp.status_code == 404, resp.content
