"""App config for the LLM Provider Manager."""
from django.apps import AppConfig


class LlmProvidersConfig(AppConfig):
    """Registers the llm_providers app (models, admin, API)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "llm_providers"
    verbose_name = "LLM Providers"
