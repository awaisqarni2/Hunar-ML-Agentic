"""Django admin for SystemSetting.
What it does: lists settings searchable by key.
"""
from django.contrib import admin

from .models import SystemSetting


@admin.register(SystemSetting)
class SystemSettingAdmin(admin.ModelAdmin):
    """Admin page for system settings."""

    list_display = ("key", "value")
    search_fields = ("key",)
