"""Serializers for DailyTask + CheckIn.
What they do: turn tasks/check-ins into JSON and validate updates.
Receives: model instances / PATCH JSON. Returns: validated JSON dicts.
"""
from rest_framework import serializers

from .models import CheckIn, DailyTask


class DailyTaskSerializer(serializers.ModelSerializer):
    """DailyTask JSON: title, date, minutes, day_index, status, verification."""

    class Meta:
        model = DailyTask
        fields = ["id", "title", "date", "minutes", "est_minutes",
                  "actual_minutes", "day_index", "assigned_day",
                  "completed_at", "status",
                  "completion_method", "verification_score",
                  "verification_feedback", "milestone"]


class DailyTaskCreateSerializer(serializers.ModelSerializer):
    """Validates POST /tasks/ — title, date, minutes, optional milestone.

    SRS §3.2.6: only today's tasks and future tasks can be added —
    a past date is refused with a 400.
    """

    class Meta:
        model = DailyTask
        fields = ["title", "date", "minutes", "milestone"]

    def validate_date(self, value):
        """Refuse a past date (only today or a future day can be added)."""
        from datetime import date as _date

        if value < _date.today():
            raise serializers.ValidationError(
                "Only today's tasks and future tasks can be added.")
        return value


class CheckInSerializer(serializers.ModelSerializer):
    """CheckIn JSON: date range, reason, choice, status, recommendations."""

    class Meta:
        model = CheckIn
        fields = ["id", "date_from", "date_to", "reason", "choice",
                  "status", "recommendations"]


class CheckInResolveSerializer(serializers.Serializer):
    """Validates POST /checkin/<id>/resolve/."""

    done_task_ids = serializers.ListField(child=serializers.IntegerField(),
                                          required=False, default=list)
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    choice = serializers.ChoiceField(choices=["CarryOver", "AssignAgain"],
                                     required=False, allow_null=True, default=None)
