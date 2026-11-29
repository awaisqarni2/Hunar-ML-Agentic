"""Serializers for Profile + PlanSettings.
What they do: turn Profile/PlanSettings rows into JSON and back.
Receives: model instances / PATCH JSON. Returns: validated JSON dicts.
"""
from rest_framework import serializers

from .models import PlanSettings, Profile


class ProfileSerializer(serializers.ModelSerializer):
    """Profile JSON: full_name, goal, level, skills, education, status."""

    class Meta:
        model = Profile
        fields = ["full_name", "goal", "level", "skills",
                  "identified_weaknesses", "weekly_hours", "education",
                  "onboarding_status", "edited_fields"]
        read_only_fields = ["edited_fields"]


class PlanSettingsSerializer(serializers.ModelSerializer):
    """PlanSettings JSON: daily minutes (60..1080), cooldown info, working days, tz, lang."""

    daily_minutes = serializers.IntegerField(min_value=60, max_value=1080, required=False)
    can_change_daily_minutes = serializers.SerializerMethodField()
    next_daily_minutes_change_at = serializers.SerializerMethodField()

    class Meta:
        model = PlanSettings
        fields = [
            "daily_minutes", "daily_minutes_updated_at",
            "can_change_daily_minutes", "next_daily_minutes_change_at",
            "working_days", "timezone", "language",
        ]
        read_only_fields = [
            "daily_minutes_updated_at",
            "can_change_daily_minutes",
            "next_daily_minutes_change_at",
        ]

    def get_can_change_daily_minutes(self, obj):
        from datetime import timedelta
        from django.utils import timezone

        last = getattr(obj, "daily_minutes_updated_at", None)
        if last is None:
            return True
        return timezone.now() >= last + timedelta(days=7)

    def get_next_daily_minutes_change_at(self, obj):
        from datetime import timedelta
        from django.utils import timezone

        last = getattr(obj, "daily_minutes_updated_at", None)
        if last is None:
            return None
        nxt = last + timedelta(days=7)
        if timezone.now() >= nxt:
            return None
        return nxt.date().isoformat()
