"""App config for reports.
What it does: registers the reports app with Django.
"""
from django.apps import AppConfig


class ReportsConfig(AppConfig):
    """Django app config for the reports app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "reports"
