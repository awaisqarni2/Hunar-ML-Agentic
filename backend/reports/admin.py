"""Django admin for DailyReport.
What it does: lists reports filterable by date and summary type,
plus the on-demand report queue (ReportRequest) by status.
"""
from django.contrib import admin

from .models import DailyReport, ReportRequest


@admin.register(DailyReport)
class DailyReportAdmin(admin.ModelAdmin):
    """Admin page for daily reports."""

    list_display = ("user", "report_date", "assigned", "completed",
                    "completion_rate", "streak", "summary_type", "viewed")
    search_fields = ("user__username",)
    list_filter = ("summary_type", "viewed", "report_date")


@admin.register(ReportRequest)
class ReportRequestAdmin(admin.ModelAdmin):
    """Admin page for on-demand report requests (the queue)."""

    list_display = ("user", "report_date", "status", "requested_at")
    search_fields = ("user__username",)
    list_filter = ("status", "report_date")
