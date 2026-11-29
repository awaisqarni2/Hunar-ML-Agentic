"""App config for accounts.
What it does: registers the accounts app with Django.
"""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Django app config for the accounts app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
