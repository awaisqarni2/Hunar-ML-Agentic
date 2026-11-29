"""Admin Dashboard app config (SRS §3.2.9, §3.2.10)."""
from django.apps import AppConfig


class AdminDashboardConfig(AppConfig):
    """Registers the admin_dashboard app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "admin_dashboard"
