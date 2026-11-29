"""App config for profiles.
What it does: registers the profiles app with Django.
"""
from django.apps import AppConfig


class ProfilesConfig(AppConfig):
    """Django app config for the profiles app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "profiles"
