"""Serializers for the custom Admin Dashboard (SRS §3.2.9, §3.2.10).

What they do: turn users, agent-log rows and system settings into
JSON for the dashboard pages. The user serializer never exposes
passwords, PINs or chat text — only account + progress facts.
Receives: model instances / PATCH JSON. Returns: validated JSON dicts.
"""
from rest_framework import serializers

from accounts.models import User
from .models import SystemSetting
from chat.models import AgentLog


class AdminUserSerializer(serializers.ModelSerializer):
    """One user row for the Users page (SRS §3.2.9).

    full_name comes from the Profile; status is Active/Inactive
    from is_active; last_active is last_active_at; roadmap_status
    is the Active roadmap's title (or null); completion_rate is
    Done tasks / all tasks, as a 0–100 number (null when the user
    has no tasks yet).
    """

    full_name = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    last_active = serializers.DateTimeField(source="last_active_at",
                                            read_only=True)
    roadmap_status = serializers.SerializerMethodField()
    completion_rate = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "full_name", "email", "status",
                  "last_active", "roadmap_status", "completion_rate"]

    def get_full_name(self, obj):
        """Return the Profile full name (or the username when empty)."""
        try:
            return obj.profile.full_name or obj.username
        except Exception:
            return obj.username

    def get_status(self, obj):
        """Return 'Active' or 'Inactive' from is_active."""
        return "Active" if obj.is_active else "Inactive"

    def get_roadmap_status(self, obj):
        """Return the Active roadmap's title, or None when there is none."""
        from agents import _models as _agent_models

        roadmap = _agent_models.active_roadmap(obj)
        return roadmap.title if roadmap is not None else None

    def get_completion_rate(self, obj):
        """Return Done / all tasks as 0–100, or None with no tasks."""
        from tasks.models import DailyTask

        total = DailyTask.objects.filter(user=obj).count()
        if total == 0:
            return None
        done = DailyTask.objects.filter(
            user=obj, status=DailyTask.Status.DONE).count()
        return round(100.0 * done / total, 1)


class AdminUserPatchSerializer(serializers.Serializer):
    """Validates PATCH /admin/users/<id>/ — only is_active can change."""

    is_active = serializers.BooleanField()


class AgentLogSerializer(serializers.ModelSerializer):
    """One AgentLog row (SRS §3.2.10). No chat text ever appears here.

    AgentLog.detail never holds chat text by design (see chat/models),
    and this serializer only exposes the log's own fields.
    """

    user = serializers.SerializerMethodField()

    class Meta:
        model = AgentLog
        fields = ["id", "user", "agent", "event_type", "detail",
                  "created_at"]

    def get_user(self, obj):
        """Return the username the log belongs to, or null (system)."""
        return obj.user.username if obj.user is not None else None


class SystemSettingsSerializer(serializers.Serializer):
    """Validates GET/PATCH /admin/settings/ (SRS §3.2.10).

    weak_threshold 1–100, weak_window_days 1–14 (the SRS ranges),
    default_daily_minutes 15–480 (the roadmap form's range).
    There is no report-time setting any more (24 Nov 2026):
    reports are requested on demand from the Dashboard.
    """

    weak_threshold = serializers.IntegerField(min_value=1, max_value=100)
    weak_window_days = serializers.IntegerField(min_value=1, max_value=14)
    default_daily_minutes = serializers.IntegerField(min_value=15,
                                                     max_value=480)
    tavily_api_key = serializers.CharField(
        write_only=True, required=False, allow_blank=True
    )
    clear_tavily_key = serializers.BooleanField(
        write_only=True, required=False, default=False
    )


def system_settings_dict():
    """Read the three SystemSetting rows (with SRS defaults) + Tavily status."""
    from knowledge.tavily import tavily_key_status

    defaults = {
        "weak_threshold": "50",
        "weak_window_days": "3",
        "default_daily_minutes": "60",
    }
    rows = {row.key: row.value for row in SystemSetting.objects.filter(
        key__in=list(defaults))}
    data = {
        "weak_threshold": int(rows.get("weak_threshold",
                                       defaults["weak_threshold"])),
        "weak_window_days": int(rows.get("weak_window_days",
                                         defaults["weak_window_days"])),
        "default_daily_minutes": int(rows.get(
            "default_daily_minutes", defaults["default_daily_minutes"])),
    }
    data.update(tavily_key_status())
    return data
