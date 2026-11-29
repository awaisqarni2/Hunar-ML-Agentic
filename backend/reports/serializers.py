"""Serializer for DailyReport.
What it does: turns a daily report row into JSON.
Receives: a DailyReport instance. Returns: its JSON dict.
"""
from rest_framework import serializers

from .models import DailyReport, ReportRequest


class DailyReportSerializer(serializers.ModelSerializer):
    """DailyReport JSON: date, numbers, streak, summary, tip, viewed."""

    class Meta:
        model = DailyReport
        fields = ["id", "report_date", "assigned", "completed",
                  "completion_rate", "avg_score", "streak", "summary",
                  "tip", "summary_type", "viewed"]


class ReportRequestSerializer(serializers.ModelSerializer):
    """ReportRequest JSON: date, queue status, and the finished
    report (nested, once the request is done; null while queued)."""

    report = DailyReportSerializer(read_only=True)

    class Meta:
        model = ReportRequest
        fields = ["id", "report_date", "status", "requested_at",
                  "report"]
