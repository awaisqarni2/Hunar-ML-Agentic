"""Django admin for Profile + PlanSettings.
What it does: lists profiles/settings searchable by username; no secrets.
"""
from django.contrib import admin

from .models import PlanSettings, Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    """Admin page for profiles."""

    list_display = ("user", "full_name", "goal", "level", "onboarding_status")
    search_fields = ("user__username", "full_name", "goal")
    list_filter = ("level", "onboarding_status")


@admin.register(PlanSettings)
class PlanSettingsAdmin(admin.ModelAdmin):
    """Admin page for plan settings."""

    list_display = ("user", "daily_minutes", "timezone", "language")
    search_fields = ("user__username",)
    list_filter = ("timezone", "language")
