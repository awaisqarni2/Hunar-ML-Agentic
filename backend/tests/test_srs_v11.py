"""Tests for the Hunar SRS v1.1 alignment (backend).

What they prove, fix by fix:
1. LangGraph: the chat graph is a real StateGraph (not the old
   explicit state machine), and run_chat routes each intent to the
   right node (GENERAL/TASKS/ROADMAP/PROFILE/SETTINGS/PROGRESS).
2. Defaults: PlanSettings.daily_minutes defaults to 60 (not 120);
   the scheduled daily report is gone — no report_time setting
   anywhere (Nov 2026: reports are requested on demand).
3. Days: POST /roadmaps/ takes {goal, days, ...} and stores
   total_days; a legacy `weeks` value still converts (weeks * 7).
4. Provider failover: two configs of one provider can exist, the
   router orders by priority, keys are encrypted (see the 429
   failover test in tests/test_llm_providers.py, run in the suite).
5. No subscription anywhere: the Subscription model and the
   billing app are deleted — /billing/ is 404, and no user-facing
   endpoint mentions subscriptions.
6. No style question (24 Nov 2026 — the user removed it): chat asks
   skills, then daily minutes (when unknown), then builds, recorded
   with style "custom". The Style field stays on the model: the API
   still accepts a style, Custom stores the description on the
   roadmap, and a replan keeps the same style.
7. Tasks: only Pending/Done/Dismissed exist; carry-over creates a
   new Pending task (old row Dismissed); DELETE works for today /
   future, 404 for others' tasks, 400 for past tasks; POST /tasks/
   works for today/future and refuses past dates; upload builds the
   roadmap exactly as written (source Uploaded) with recommendations
   that apply only when accepted; manual PATCH saves a new version;
   "change milestone 2 title to X" works in chat.
8. Admin dashboard: users list/search/deactivate/delete (never your
   own account), analytics totals + per-day rows, filtered logs, and
   validated system settings.

Run from backend/: ../.venv/bin/python -m pytest tests/test_srs_v11.py -q
"""
import time
from datetime import date, timedelta

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.roadmap import parse_roadmap_request
from chat.models import AgentLog
from profiles.models import PlanSettings
from reports.models import DailyReport
from roadmaps.models import Milestone, Roadmap
from tasks.models import DailyTask
from tests.test_agents import (
    make_roadmap,
    make_task,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db(transaction=True)

TODAY = date.today()




def _token(username, password):
    """Log in and return the (unlocked) access token."""
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": password},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.data["access"]


def _client_for(username, password):
    """An APIClient sending this user's JWT."""
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {_token(username, password)}")
    return client


def _make_admin(username="admin"):
    """An admin user (role Admin, staff, superuser)."""
    from django.contrib.auth import get_user_model

    return get_user_model().objects.create_user(
        username=username, email=f"{username}@hunar.local",
        password="admin123", role="Admin",
        pin_hash=make_password("123456"),
        is_staff=True, is_superuser=True)


def _make_user_with_password(username):
    """A normal user with password 'demo1234' (for API login)."""
    from django.contrib.auth import get_user_model

    return get_user_model().objects.create_user(
        username=username, email=f"{username}@test.pk",
        password="demo1234", pin_hash=make_password("123456"))


# ---------------------------------------------------------------------------
# 1. LangGraph + routing
# ---------------------------------------------------------------------------

class TestLangGraphRouting:
    """The graph is a real LangGraph StateGraph; intents route right."""

    def test_graph_is_a_real_state_graph(self):
        import agents.graph as graph_module

        assert graph_module._LANGGRAPH_OK is True
        graph = graph_module._get_graph()
        assert graph is not None
        # A real compiled StateGraph, with the contract's node names.
        # v2: three agents — supervisor, roadmap, tracker (+ settings
        # and respond). The Portfolio agent is removed; profile
        # building belongs to the Roadmap agent now.
        assert set(graph.nodes) >= {
            "supervisor", "roadmap", "tracker",
            "settings", "respond",
        }
        assert "portfolio" not in set(graph.nodes)

    def test_run_chat_routes_each_intent(self):
        user = make_user("route_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        assert run_chat(user, "hello")["intent"] == "GENERAL"
        assert run_chat(user, "what should I do today?")["intent"] == "TASKS"
        assert run_chat(user, "how am I doing?")["intent"] == "PROGRESS"
        assert run_chat(user, "my goal is Backend Developer")["intent"] \
            == "PROFILE"
        result = run_chat(user, "change my daily minutes to 90")
        assert result["intent"] == "SETTINGS"
        assert "90" in result["reply"]

    def test_graph_checkpointer_is_sqlite_without_postgres(self):
        import agents.graph as graph_module

        graph = graph_module._get_graph()
        assert graph is not None
        # No DATABASE_URL in tests -> the SQLite checkpointer.
        assert type(graph.checkpointer).__name__ == "SqliteSaver"


# ---------------------------------------------------------------------------
# 2. Defaults: 60 minutes; no scheduled report any more
# ---------------------------------------------------------------------------

class TestDefaults:
    """PlanSettings defaults to 60 minutes; no report_time exists."""

    def test_daily_minutes_default_is_60(self):
        user = make_user("default_user")
        settings_row, _ = PlanSettings.objects.get_or_create(user=user)
        assert settings_row.daily_minutes == 60
        assert settings_row.daily_minutes_explicit is False

    def test_report_time_setting_is_gone(self):
        """No scheduled report: PlanSettings has no report_time field."""
        user = make_user("report_user")
        settings_row, _ = PlanSettings.objects.get_or_create(user=user)
        field_names = [f.name for f in PlanSettings._meta.get_fields()]
        assert "report_time" not in field_names
        assert not hasattr(settings_row, "report_time")

    def test_settings_api_has_no_report_time(self):
        """GET/PATCH /settings/ never mentions report_time; the old
        field sent by an old client is ignored, not an error."""
        user = _make_user_with_password("settings_user")
        client = _client_for("settings_user", "demo1234")
        resp = client.get("/api/v1/settings/")
        assert resp.status_code == 200, resp.content
        assert "report_time" not in resp.data
        resp = client.patch("/api/v1/settings/",
                            {"report_time": "21:30"}, format="json")
        assert resp.status_code == 200, resp.content
        assert "report_time" not in resp.data


# ---------------------------------------------------------------------------
# 3. Days, not weeks
# ---------------------------------------------------------------------------

class TestDaysNotWeeks:
    """Roadmaps are measured in days; legacy weeks still convert."""

    def test_parse_roadmap_request_returns_days(self):
        assert parse_roadmap_request(
            "build me a frontend roadmap in 84 days")["days"] == 84
        assert parse_roadmap_request(
            "build me a frontend roadmap in 12 weeks")["days"] == 84
        assert parse_roadmap_request(
            "build me a frontend roadmap")["days"] == 84

    def test_post_roadmaps_with_days_builds_84_day_plan(self):
        user = _make_user_with_password("days_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        client = _client_for("days_user", "demo1234")
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Frontend Developer", "days": 84,
                            "daily_minutes": 60, "style": "detailed"},
                           format="json")
        assert resp.status_code == 201, resp.content
        roadmap = Roadmap.objects.get(id=resp.data["id"])
        assert roadmap.total_days == 84
        assert not hasattr(roadmap, "total_weeks")

    def test_post_roadmaps_with_legacy_weeks_converts(self):
        user = _make_user_with_password("weeks_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        client = _client_for("weeks_user", "demo1234")
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Frontend Developer", "weeks": 8,
                            "daily_minutes": 60}, format="json")
        assert resp.status_code == 201, resp.content
        roadmap = Roadmap.objects.get(id=resp.data["id"])
        assert roadmap.total_days == 56  # 8 weeks * 7


# ---------------------------------------------------------------------------
# 4. Provider failover pieces (the 429 path is in test_llm_providers.py)
# ---------------------------------------------------------------------------

class TestProviderManagerPieces:
    """Two configs of one provider, priority order, encrypted keys."""

    def test_two_configs_same_provider_and_priority_order(self):
        from llm_providers.crypto import decrypt_key
        from llm_providers.models import LLMProviderConfig
        from llm_providers.services import ordered_configs

        first = LLMProviderConfig(provider="gemini", label="Gemini main",
                                  priority=2,
                                  reasoning_model="gemini-2.5-flash",
                                  general_model="gemini-2.5-flash")
        first.set_api_key("first-key")
        first.save()
        second = LLMProviderConfig(provider="gemini", label="Gemini backup",
                                   priority=1,
                                   reasoning_model="gemini-2.5-flash",
                                   general_model="gemini-2.5-flash")
        second.set_api_key("second-key")
        second.save()
        assert first.api_key_encrypted != "first-key"  # stored encrypted
        assert decrypt_key(first.api_key_encrypted) == "first-key"
        assert [c.id for c in ordered_configs("general")] == [
            second.id, first.id]  # lowest priority first


# ---------------------------------------------------------------------------
# 5. Subscription stays dormant
# ---------------------------------------------------------------------------

class TestNoSubscription:
    """The Subscription model is gone: /billing/ is 404, no wording."""

    def test_billing_endpoint_is_gone_and_no_ui_wording(self):
        # The billing app is deleted, so GET /billing/ is 404 — and
        # the chat reply and the roadmap/task APIs never mention
        # subscriptions either.
        user = _make_user_with_password("sub_user")
        set_goal(user, "Frontend Developer")
        client = _client_for("sub_user", "demo1234")
        assert client.get("/api/v1/billing/").status_code == 404
        assert not hasattr(user, "subscription")
        result = run_chat(user, "hello")
        assert "subscription" not in result["reply"].lower()
        assert "subscribe" not in result["reply"].lower()


# ---------------------------------------------------------------------------
# 6. No style question: skills -> minutes -> build (style "custom").
#    (24 Nov 2026: the user removed the Detailed / 80-20 / Custom
#    question from the interview. The Style field stays on the model
#    for backwards compatibility — the API still accepts a style,
#    and a replan keeps the stored one — but chat never asks it.)
# ---------------------------------------------------------------------------

class TestStyleFlow:
    """Chat asks skills + minutes, then builds with style "custom"."""

    def test_minutes_question_appears_when_minutes_unknown(self):
        user = make_user("minutes_user")
        # Goal + skills known, but the daily minutes were never
        # chosen (settings still hold the untouched 60 default):
        # the minutes question must come before the build.
        from profiles.models import Profile

        profile, _ = Profile.objects.get_or_create(user=user)
        profile.goal = "Frontend Developer"
        profile.skills = ["HTML"]
        profile.save()
        result = run_chat(user, "build me a frontend developer roadmap")
        # The mode question comes first now: "Customised" keeps the
        # minutes-then-build flow this test drives.
        assert result.get("options") == ["Industry Standard", "Customised"]
        result = run_chat(user, "Customised")
        assert "minutes a day" in result["reply"]
        assert result.get("options") is None
        # No style question any more: the minutes answer builds at
        # once, recorded with style "custom".
        result = run_chat(user, "90 minutes a day")
        assert result["roadmap"] is not None
        roadmap = Roadmap.objects.filter(user=user).order_by(
            "-version").first()
        assert roadmap.style == "custom"

    def test_custom_style_description_is_stored_and_kept(self):
        """The API still accepts style "custom" + requirements.

        Chat never asks for them any more, so this is driven
        through POST /roadmaps/ (the roadmap form): style "custom"
        with the user's own requirements is stored on the roadmap.
        """
        user = make_user("custom_style_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        from tests.test_roadmap_customisation import _logged_in_client

        client = _logged_in_client(user)
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Frontend Developer", "days": 56,
                            "daily_minutes": 60, "style": "custom",
                            "custom_style": "56 days, focus on React "
                                            "and APIs"},
                           format="json")
        assert resp.status_code == 201, resp.content
        roadmap = Roadmap.objects.filter(user=user).order_by(
            "-version").first()
        assert roadmap.style == "custom"
        assert roadmap.total_days == 56
        assert "React" in roadmap.custom_style

    def test_replan_keeps_style(self):
        """A replan keeps the roadmap's stored style (API-level)."""
        user = _make_user_with_password("replan_style_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        client = _client_for("replan_style_user", "demo1234")
        resp = client.post("/api/v1/roadmaps/",
                           {"goal": "Frontend Developer", "days": 84,
                            "daily_minutes": 60, "style": "80_20"},
                           format="json")
        assert resp.status_code == 201, resp.content
        roadmap = Roadmap.objects.filter(user=user).order_by(
            "-version").first()
        assert roadmap.style == "80_20"
        resp = client.post(f"/api/v1/roadmaps/{roadmap.id}/update/",
                           {"reason_text": "make it lighter"},
                           format="json")
        assert resp.status_code == 201, resp.content
        new_roadmap = Roadmap.objects.get(id=resp.data["id"])
        assert new_roadmap.style == "80_20"
        assert new_roadmap.total_days == roadmap.total_days


# ---------------------------------------------------------------------------
# 7. Tasks + custom roadmap + manual edit
# ---------------------------------------------------------------------------

class TestTaskStatuses:
    """Only Pending / Done / Dismissed exist; carry-over is an action."""

    def test_status_choices_are_only_three(self):
        assert [c[0] for c in DailyTask.Status.choices] == [
            "Pending", "Done", "Dismissed"]

    def test_assign_tasks_carries_over_as_new_pending(self):
        user = make_user("carry_user")
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        old = make_task(user, "Yesterday's topic",
                        TODAY - timedelta(days=1), minutes=45)
        from tasks.services import assign_tasks

        assign_tasks(user, days_ahead=7)
        old.refresh_from_db()
        assert old.status == "Dismissed"  # not done on its day
        carried = DailyTask.objects.filter(
            user=user, title="Yesterday's topic",
            status="Pending", date__gte=TODAY)
        assert carried.count() == 1
        assert carried.first().minutes == 45

    def test_checkin_carry_over_marks_dismissed_and_creates_pending(self):
        user = _make_user_with_password("checkin_user")
        set_goal(user, "Frontend Developer")
        old = make_task(user, "Missed topic",
                        TODAY - timedelta(days=2), minutes=30)
        client = _client_for("checkin_user", "demo1234")
        resp = client.get("/api/v1/checkin/pending/")
        assert resp.status_code == 200, resp.content
        checkin_id = resp.data[0]["id"]
        resp = client.post(f"/api/v1/checkin/{checkin_id}/resolve/",
                           {"done_task_ids": [], "reason": "busy",
                            "choice": "CarryOver"}, format="json")
        assert resp.status_code == 200, resp.content
        old.refresh_from_db()
        assert old.status == "Dismissed"
        assert DailyTask.objects.filter(
            user=user, title="Missed topic", status="Pending",
            date=TODAY).count() == 1


class TestTaskAddDelete:
    """POST /tasks/ for today/future; DELETE for today/future only."""

    def test_add_task_today_and_delete_it(self):
        user = _make_user_with_password("taskadd_user")
        client = _client_for("taskadd_user", "demo1234")
        resp = client.post("/api/v1/tasks/",
                           {"title": "Read MDN HTML", "date": TODAY,
                            "minutes": 30}, format="json")
        assert resp.status_code == 201, resp.content
        task_id = resp.data["id"]
        resp = client.delete(f"/api/v1/tasks/{task_id}/")
        assert resp.status_code == 204, resp.content
        assert not DailyTask.objects.filter(id=task_id).exists()

    def test_add_task_in_past_is_refused(self):
        user = _make_user_with_password("taskpast_user")
        client = _client_for("taskpast_user", "demo1234")
        resp = client.post("/api/v1/tasks/",
                           {"title": "Old task",
                            "date": TODAY - timedelta(days=1),
                            "minutes": 30}, format="json")
        assert resp.status_code == 400, resp.content

    def test_delete_other_users_task_is_404(self):
        owner = _make_user_with_password("taskowner_user")
        other = _make_user_with_password("taskother_user")
        task = make_task(owner, "Owner task", TODAY, minutes=30)
        client = _client_for("taskother_user", "demo1234")
        resp = client.delete(f"/api/v1/tasks/{task.id}/")
        assert resp.status_code == 404, resp.content
        assert DailyTask.objects.filter(id=task.id).exists()

    def test_delete_past_task_is_400(self):
        user = _make_user_with_password("taskpastdel_user")
        task = make_task(user, "Past task",
                         TODAY - timedelta(days=1), minutes=30)
        client = _client_for("taskpastdel_user", "demo1234")
        resp = client.delete(f"/api/v1/tasks/{task.id}/")
        assert resp.status_code == 400, resp.content


class TestRoadmapUpload:
    """Upload builds the roadmap exactly as written, with recommendations."""

    UPLOAD_TEXT = (
        "# HTML Basics\n"
        "- Semantic tags (30 min)\n"
        "- Forms and inputs (30 min)\n"
    )

    def _upload(self, client):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return client.post(
            "/api/v1/roadmaps/upload/",
            {"file": SimpleUploadedFile(
                "my-roadmap.txt", self.UPLOAD_TEXT.encode(),
                content_type="text/plain")},
            format="multipart")

    def test_upload_builds_exactly_as_written(self):
        user = _make_user_with_password("upload_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        client = _client_for("upload_user", "demo1234")
        resp = self._upload(client)
        assert resp.status_code == 201, resp.content
        roadmap = resp.data["roadmap"]
        assert roadmap["source"] == "Uploaded"
        assert roadmap["style"] == "custom"
        assert [m["title"] for m in roadmap["milestones"]] == ["HTML Basics"]
        assert [i["title"] for i in roadmap["milestones"][0]["items"]] == [
            "Semantic tags", "Forms and inputs"]
        # Recommendations compare with the goal: JavaScript, Git,
        # React and Portfolio are missing from this one-milestone file.
        assert len(resp.data["recommendations"]) >= 1
        assert all("index" in r and "text" in r
                   for r in resp.data["recommendations"])

    def test_recommendation_accept_applies_reject_does_not(self):
        user = _make_user_with_password("rec_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML"])
        client = _client_for("rec_user", "demo1234")
        resp = self._upload(client)
        assert resp.status_code == 201, resp.content
        roadmap_id = resp.data["roadmap"]["id"]
        recs = resp.data["recommendations"]
        # Reject the first recommendation: nothing changes.
        first = recs[0]
        resp = client.post(
            f"/api/v1/roadmaps/{roadmap_id}/recommendations/",
            {"index": first["index"], "accept": False}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["applied"] is False
        assert Roadmap.objects.filter(user=user).count() == 1
        assert [r["status"] for r in resp.data["recommendations"]
                if r["index"] == first["index"]] == ["rejected"]
        # Accept the next one: a NEW version gains the milestone.
        second = recs[1]
        resp = client.post(
            f"/api/v1/roadmaps/{roadmap_id}/recommendations/",
            {"index": second["index"], "accept": True}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["applied"] is True
        new_roadmap = resp.data["roadmap"]
        assert new_roadmap["version"] == 2
        assert new_roadmap["change_reason"] == "Recommendation accepted"
        assert len(new_roadmap["milestones"]) == 2
        assert Roadmap.objects.filter(
            user=user, status="Archived").count() == 1

    def test_upload_rejects_big_and_wrong_files(self):
        user = _make_user_with_password("uploadbad_user")
        client = _client_for("uploadbad_user", "demo1234")
        from django.core.files.uploadedfile import SimpleUploadedFile

        resp = client.post(
            "/api/v1/roadmaps/upload/",
            {"file": SimpleUploadedFile(
                "plan.pdf", b"x" * (5 * 1024 * 1024 + 1),
                content_type="application/pdf")},
            format="multipart")
        assert resp.status_code == 400, resp.content
        resp = client.post(
            "/api/v1/roadmaps/upload/",
            {"file": SimpleUploadedFile(
                "plan.docx", b"not a roadmap",
                content_type="application/octet-stream")},
            format="multipart")
        assert resp.status_code == 400, resp.content


class TestManualEdit:
    """PATCH roadmap / milestone saves a new version; chat edits work."""

    def test_patch_roadmap_title_creates_new_version(self):
        user = _make_user_with_password("edit_user")
        set_goal(user, "Frontend Developer")
        roadmap = make_roadmap(user)
        client = _client_for("edit_user", "demo1234")
        resp = client.patch(f"/api/v1/roadmaps/{roadmap.id}/",
                            {"title": "My Frontend Plan"}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["title"] == "My Frontend Plan"
        assert resp.data["version"] == 2
        assert resp.data["change_reason"] == "User Request"
        old = Roadmap.objects.get(id=roadmap.id)
        assert old.status == "Archived"

    def test_patch_milestone_title_and_duration(self):
        user = _make_user_with_password("miledit_user")
        set_goal(user, "Frontend Developer")
        roadmap = make_roadmap(user)
        milestone = Milestone.objects.filter(roadmap=roadmap).first()
        client = _client_for("miledit_user", "demo1234")
        resp = client.patch(
            f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}/",
            {"title": "HTML From Zero", "duration_days": 10,
             "items": [{"title": "Tags", "minutes": 60}]},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["version"] == 2
        new_milestone = Milestone.objects.filter(
            roadmap_id=resp.data["id"]).order_by("order").first()
        assert new_milestone.title == "HTML From Zero"
        assert (new_milestone.end_date - new_milestone.start_date).days == 9
        assert new_milestone.items[0]["title"] == "Tags"

    def test_patch_other_users_roadmap_is_404(self):
        owner = _make_user_with_password("editowner_user")
        other = _make_user_with_password("editother_user")
        roadmap = make_roadmap(owner)
        client = _client_for("editother_user", "demo1234")
        resp = client.patch(f"/api/v1/roadmaps/{roadmap.id}/",
                            {"title": "Hacked"}, format="json")
        assert resp.status_code == 404, resp.content

    def test_chat_edit_changes_milestone_title(self):
        user = make_user("chatedit_user")
        set_goal(user, "Frontend Developer")
        roadmap = make_roadmap(user)
        result = run_chat(user, "change milestone 2 title to React Basics")
        assert "React Basics" in result["reply"]
        new_roadmap = Roadmap.objects.filter(
            user=user, status="Active").order_by("-version").first()
        assert new_roadmap.version == roadmap.version + 1
        titles = [m.title for m in Milestone.objects.filter(
            roadmap=new_roadmap).order_by("order")]
        assert titles[1] == "React Basics"
        assert Roadmap.objects.get(id=roadmap.id).status == "Archived"


# ---------------------------------------------------------------------------
# 8. Admin dashboard
# ---------------------------------------------------------------------------

class TestAdminDashboard:
    """Users, analytics, logs and settings — admin only."""

    def _admin_client(self, username="admin"):
        _make_admin(username)
        return _client_for(username, "admin123")

    def test_users_list_search_and_status_filter(self):
        _make_user_with_password("list_user")
        _make_user_with_password("list_inactive")
        from django.contrib.auth import get_user_model

        inactive = get_user_model().objects.get(username="list_inactive")
        inactive.is_active = False
        inactive.save()
        client = self._admin_client()
        resp = client.get("/api/v1/admin/users/")
        assert resp.status_code == 200, resp.content
        names = [row["username"] for row in resp.data]
        assert "list_user" in names and "list_inactive" in names
        row = next(r for r in resp.data if r["username"] == "list_user")
        assert {"id", "username", "full_name", "email", "status",
                "last_active", "roadmap_status",
                "completion_rate"} <= set(row)
        resp = client.get("/api/v1/admin/users/?search=list_user")
        assert [r["username"] for r in resp.data] == ["list_user"]
        resp = client.get("/api/v1/admin/users/?status=inactive")
        assert all(r["status"] == "Inactive" for r in resp.data)
        assert "list_inactive" in [r["username"] for r in resp.data]

    def test_deactivate_reactivate_and_delete_user(self):
        victim = _make_user_with_password("victim_user")
        client = self._admin_client()
        resp = client.patch(f"/api/v1/admin/users/{victim.id}/",
                            {"is_active": False}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "Inactive"
        resp = client.patch(f"/api/v1/admin/users/{victim.id}/",
                            {"is_active": True}, format="json")
        assert resp.data["status"] == "Active"
        resp = client.delete(f"/api/v1/admin/users/{victim.id}/")
        assert resp.status_code == 204, resp.content
        from django.contrib.auth import get_user_model

        assert not get_user_model().objects.filter(
            id=victim.id).exists()

    def test_admin_cannot_delete_or_deactivate_own_account(self):
        admin = _make_admin("selfadmin")
        client = _client_for("selfadmin", "admin123")
        resp = client.delete(f"/api/v1/admin/users/{admin.id}/")
        assert resp.status_code == 403, resp.content
        resp = client.patch(f"/api/v1/admin/users/{admin.id}/",
                            {"is_active": False}, format="json")
        assert resp.status_code == 403, resp.content

    def test_non_admin_gets_403_on_admin_endpoints(self):
        _make_user_with_password("plain_user")
        client = _client_for("plain_user", "demo1234")
        for url in ("/api/v1/admin/users/", "/api/v1/admin/analytics/",
                    "/api/v1/admin/logs/", "/api/v1/admin/settings/",
                    "/api/v1/admin/llm-settings/",
                    "/api/v1/admin/llm-providers/"):
            assert client.get(url).status_code == 403, url

    def test_llm_settings_admin_check_endpoint(self):
        """GET /admin/llm-settings/ is the frontend's admin check.

        Non-admins get 403 (expected — the frontend handles it once,
        it must not loop); an admin gets 200.
        """
        _make_user_with_password("plain_llm_user")
        client = _client_for("plain_llm_user", "demo1234")
        resp = client.get("/api/v1/admin/llm-settings/")
        assert resp.status_code == 403, resp.content
        # ...and a locked session gets a "lock" 403, not "Admin only".
        assert "lock" not in resp.data.get("detail", "").lower()
        admin = self._admin_client()
        assert admin.get("/api/v1/admin/llm-settings/").status_code == 200

    def test_analytics_totals_and_per_day(self):
        user = _make_user_with_password("analytics_user")
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        task = make_task(user, "Done task", TODAY, minutes=30,
                         status="Done")
        DailyReport.objects.create(
            user=user, report_date=TODAY, assigned=1, completed=1,
            completion_rate=100.0, streak=1, summary="ok", tip="ok")
        AgentLog.objects.create(user=user, agent="supervisor",
                                event_type="route", detail="GENERAL")
        AgentLog.objects.create(user=None, agent="llm-router",
                                event_type="failover", detail="429")
        client = self._admin_client()
        resp = client.get("/api/v1/admin/analytics/?days=7")
        assert resp.status_code == 200, resp.content
        assert resp.data["users"] >= 2
        assert resp.data["tasks_assigned"] >= 1
        assert resp.data["tasks_completed"] >= 1
        assert resp.data["reports_created"] >= 1
        assert resp.data["agent_calls"] >= 2
        assert resp.data["failed_llm_calls"] >= 1
        assert len(resp.data["per_day"]) == 7
        today_row = [r for r in resp.data["per_day"]
                     if r["date"] == TODAY.isoformat()][0]
        assert today_row["tasks_completed"] >= 1
        assert today_row["agent_calls"] >= 2

    def test_logs_filters_and_errors_only(self):
        user = _make_user_with_password("logs_user")
        AgentLog.objects.create(user=user, agent="supervisor",
                                event_type="route", detail="GENERAL")
        AgentLog.objects.create(user=None, agent="llm-router",
                                event_type="failover", detail="429")
        client = self._admin_client()
        resp = client.get("/api/v1/admin/logs/")
        assert resp.status_code == 200, resp.content
        assert resp.data[0]["created_at"] >= resp.data[-1]["created_at"]
        resp = client.get("/api/v1/admin/logs/?errors_only=true")
        assert all(r["event_type"] == "failover" for r in resp.data)
        assert len(resp.data) >= 1
        resp = client.get("/api/v1/admin/logs/?agent=supervisor")
        assert all(r["agent"] == "supervisor" for r in resp.data)
        resp = client.get("/api/v1/admin/logs/?user=logs_user")
        assert all(r["user"] == "logs_user" for r in resp.data)

    def test_settings_get_defaults_and_patch_validation(self):
        client = self._admin_client()
        resp = client.get("/api/v1/admin/settings/")
        assert resp.status_code == 200, resp.content
        assert resp.data["weak_threshold"] == 50
        assert resp.data["weak_window_days"] == 3
        assert resp.data["default_daily_minutes"] == 60
        # No report-time setting any more (24 Nov 2026): reports
        # are on demand, so the key must not appear at all.
        assert "default_report_time" not in resp.data
        # Out of range is refused.
        for bad in ({"weak_threshold": 0}, {"weak_threshold": 101},
                    {"weak_window_days": 0}, {"weak_window_days": 15},
                    {"default_daily_minutes": 10}):
            resp = client.patch("/api/v1/admin/settings/", bad,
                                format="json")
            assert resp.status_code == 400, bad
        # A good value saves and is read back.
        resp = client.patch("/api/v1/admin/settings/",
                            {"weak_threshold": 40,
                             "default_daily_minutes": 90},
                            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["weak_threshold"] == 40
        assert resp.data["default_daily_minutes"] == 90
        assert resp.data["weak_window_days"] == 3  # untouched

    def test_llm_providers_tab_still_works(self):
        # The LLM Providers endpoints are unchanged (a tab, not a page).
        client = self._admin_client()
        resp = client.get("/api/v1/admin/llm-providers/")
        assert resp.status_code == 200, resp.content
        resp = client.get("/api/v1/admin/llm-catalog/")
        assert resp.status_code == 200, resp.content
