"""Custom Admin Dashboard views (SRS §3.2.9, §3.2.10).

What they do: the real backend for the custom admin dashboard —
list/deactivate/delete users, usage analytics for charts, filtered
agent logs, and the system settings. Every view is admin-only
(logged in + PIN-unlocked + staff). The LLM Providers tab keeps its
own endpoints (llm_providers app, untouched); the Django admin
stays as a technical fallback only.
Receives: admin requests. Returns: JSON. Never returns chat text,
passwords, PINs or API keys.
"""
from datetime import timedelta as _timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from accounts.models import User
from .models import SystemSetting
from chat.models import AgentLog
from reports.models import DailyReport
from tasks.models import DailyTask
from .serializers import (
    AdminUserPatchSerializer,
    AdminUserSerializer,
    AgentLogSerializer,
    SystemSettingsSerializer,
    system_settings_dict,
)

# Every dashboard view needs all three: logged in, PIN-unlocked, staff.
ADMIN_PERMISSIONS = [IsAuthenticated, IsUnlocked, IsAdminUser]

# Event types that count as a failed LLM call / an error in the log.
_ERROR_EVENT_TYPES = ("failover", "error", "failed")


class AdminUsersView(APIView):
    """GET /admin/users/?search=&status= — the Users page (SRS §3.2.9)."""

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """List users, newest first, with search + status filter."""
        users = User.objects.all().order_by("-date_joined")
        search = (request.query_params.get("search") or "").strip()
        if search:
            users = users.filter(
                Q(username__icontains=search)
                | Q(email__icontains=search)
                | Q(profile__full_name__icontains=search))
        status_filter = (request.query_params.get("status") or "").lower()
        if status_filter == "active":
            users = users.filter(is_active=True)
        elif status_filter == "inactive":
            users = users.filter(is_active=False)
        return Response(AdminUserSerializer(users, many=True).data)


class AdminUserDetailView(APIView):
    """PATCH / DELETE /admin/users/<id>/ — one account (SRS §3.2.9).

    PATCH {is_active} deactivates / reactivates the account.
    DELETE removes it. An admin cannot delete or deactivate their
    OWN account — that returns 403, so the dashboard can never
    lock its last admin out.
    """

    permission_classes = ADMIN_PERMISSIONS

    def _get(self, user_id):
        """Return the user or None (so we can answer 404)."""
        return User.objects.filter(id=user_id).first()

    def patch(self, request, user_id):
        """Deactivate / reactivate one account (not your own)."""
        target = self._get(user_id)
        if target is None:
            return Response({"detail": "User not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if target.id == request.user.id:
            return Response(
                {"detail": "You cannot deactivate your own account."},
                status=status.HTTP_403_FORBIDDEN)
        serializer = AdminUserPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target.is_active = serializer.validated_data["is_active"]
        target.save(update_fields=["is_active"])
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="user_deactivated" if not target.is_active
            else "user_reactivated",
            detail=f"user={target.username}")
        return Response(AdminUserSerializer(target).data)

    def delete(self, request, user_id):
        """Delete one account (not your own)."""
        target = self._get(user_id)
        if target is None:
            return Response({"detail": "User not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if target.id == request.user.id:
            return Response(
                {"detail": "You cannot delete your own account."},
                status=status.HTTP_403_FORBIDDEN)
        username = target.username
        target.delete()
        AgentLog.objects.create(
            user=request.user, agent="admin", event_type="user_deleted",
            detail=f"user={username}")
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminAnalyticsView(APIView):
    """GET /admin/analytics/?days=30 — totals + per-day rows (SRS §3.2.10).

    Returns {users, tasks_assigned, tasks_completed, reports_created,
    agent_calls, failed_llm_calls, per_day: [{date, tasks_completed,
    agent_calls}]}. The totals cover the last `days` days (default
    30); `users` is the total account count. failed_llm_calls counts
    AgentLog failover/error rows — the provider switches the router
    logged when a config hit its limit or returned an error.
    """

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """Return the analytics totals + one row per day for charts."""
        try:
            days = int(request.query_params.get("days", 30))
        except (TypeError, ValueError):
            days = 30
        days = max(1, min(365, days))
        today = timezone.localdate()
        start = today - _timedelta(days=days - 1)
        tasks = DailyTask.objects.filter(date__gte=start, date__lte=today)
        tasks_assigned = tasks.count()
        tasks_completed = tasks.filter(
            status=DailyTask.Status.DONE).count()
        reports_created = DailyReport.objects.filter(
            report_date__gte=start, report_date__lte=today).count()
        logs = AgentLog.objects.filter(
            created_at__date__gte=start, created_at__date__lte=today)
        agent_calls = logs.count()
        failed_llm_calls = logs.filter(
            event_type__in=_ERROR_EVENT_TYPES).count()
        per_day = []
        for offset in range(days):
            day = start + _timedelta(days=offset)
            per_day.append({
                "date": day.isoformat(),
                "tasks_completed": tasks.filter(
                    date=day, status=DailyTask.Status.DONE).count(),
                "agent_calls": logs.filter(
                    created_at__date=day).count(),
            })
        return Response({
            "users": User.objects.count(),
            "tasks_assigned": tasks_assigned,
            "tasks_completed": tasks_completed,
            "reports_created": reports_created,
            "agent_calls": agent_calls,
            "failed_llm_calls": failed_llm_calls,
            "per_day": per_day,
        })


class AdminLogsView(APIView):
    """GET /admin/logs/ — the Agent Log, newest first (SRS §3.2.10).

    Filters: ?user=<id or username>&agent=&event_type=&from=YYYY-MM-DD
    &to=YYYY-MM-DD&errors_only=true. Only AgentLog rows are returned —
    never chat text (logs never hold it, and Messages are not listed).
    """

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """List log rows, newest first, with the requested filters."""
        logs = AgentLog.objects.all().order_by("-created_at", "-id")
        user_filter = (request.query_params.get("user") or "").strip()
        if user_filter:
            if user_filter.isdigit():
                logs = logs.filter(user_id=int(user_filter))
            else:
                logs = logs.filter(user__username__icontains=user_filter)
        agent = (request.query_params.get("agent") or "").strip()
        if agent:
            logs = logs.filter(agent__icontains=agent)
        event_type = (request.query_params.get("event_type") or "").strip()
        if event_type:
            logs = logs.filter(event_type__icontains=event_type)
        date_from = request.query_params.get("from")
        if date_from:
            logs = logs.filter(created_at__date__gte=date_from)
        date_to = request.query_params.get("to")
        if date_to:
            logs = logs.filter(created_at__date__lte=date_to)
        if (request.query_params.get("errors_only") or "").lower() in (
                "true", "1", "yes"):
            logs = logs.filter(event_type__in=_ERROR_EVENT_TYPES)
        return Response(AgentLogSerializer(logs[:500], many=True).data)


class AdminSettingsView(APIView):
    """GET/PATCH /admin/settings/ — the System Settings page (SRS §3.2.10).

    {weak_threshold (1–100), weak_window_days (1–14),
    default_daily_minutes (15–480)}.
    Values are stored as SystemSetting rows and read by the
    weak-performance rule (reports/services) and the plan defaults.
    Out-of-range values are refused with a 400; a change is written
    to the Agent Log.
    """

    permission_classes = ADMIN_PERMISSIONS

    def get(self, request):
        """Return the three settings with their SRS defaults."""
        return Response(system_settings_dict())

    def patch(self, request):
        """Validate + save the given settings (partial PATCH is fine)."""
        from knowledge.tavily import _DB_SETTING_KEY, _clean_tavily_key
        from llm_providers.crypto import encrypt_key, looks_like_masked_key

        current = system_settings_dict()
        merged = dict(current)
        merged.update(request.data)
        serializer = SystemSettingsSerializer(data=merged)
        serializer.is_valid(raise_exception=True)
        saved = serializer.validated_data
        for key in ("weak_threshold", "weak_window_days", "default_daily_minutes"):
            if key in request.data:
                SystemSetting.objects.update_or_create(
                    key=key, defaults={"value": str(saved[key])})
        if saved.get("clear_tavily_key"):
            SystemSetting.objects.filter(key=_DB_SETTING_KEY).delete()
        elif "tavily_api_key" in request.data:
            raw_key = _clean_tavily_key(saved.get("tavily_api_key", ""))
            if raw_key and not looks_like_masked_key(raw_key):
                SystemSetting.objects.update_or_create(
                    key=_DB_SETTING_KEY,
                    defaults={"value": encrypt_key(raw_key)},
                )
        log_keys = [k for k in sorted(request.data.keys()) if k != "tavily_api_key"]
        if "tavily_api_key" in request.data:
            log_keys.append("tavily_api_key")
        AgentLog.objects.create(
            user=request.user, agent="admin",
            event_type="settings_update",
            detail=",".join(log_keys))
        return Response(system_settings_dict())


class AdminTavilyTestView(APIView):
    """POST /admin/settings/tavily/test/ — live-test the Tavily API key."""

    permission_classes = ADMIN_PERMISSIONS

    def post(self, request):
        from knowledge.tavily import test_tavily_key
        from llm_providers.crypto import looks_like_masked_key

        pasted = (request.data.get("tavily_api_key") or "").strip()
        if pasted and looks_like_masked_key(pasted):
            pasted = ""
        result = test_tavily_key(pasted or None)
        return Response(result)
