"""Django admin for DailyTask + CheckIn.
What it does: lists tasks/check-ins filterable by status and date.
"""
from django.contrib import admin

from .models import CheckIn, DailyTask


@admin.register(DailyTask)
class DailyTaskAdmin(admin.ModelAdmin):
    """Admin page for daily tasks."""

    list_display = ("title", "user", "date", "status", "minutes", "verification_score")
    search_fields = ("title", "user__username")
    list_filter = ("status", "date")


@admin.register(CheckIn)
class CheckInAdmin(admin.ModelAdmin):
    """Admin page for check-ins."""

    list_display = ("user", "date_from", "date_to", "choice", "status")
    search_fields = ("user__username",)
    list_filter = ("status", "choice")
