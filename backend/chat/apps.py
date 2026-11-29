"""App config for chat.
What it does: registers the chat app with Django.
"""
from django.apps import AppConfig


class ChatConfig(AppConfig):
    """Django app config for the chat app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "chat"
