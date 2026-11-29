"""App config for tasks.
What it does: registers the tasks app with Django.
"""
from django.apps import AppConfig


class TasksConfig(AppConfig):
    """Django app config for the tasks app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "tasks"
