"""Django admin for the LLM Provider Manager.

What it does: lists configs with their models, priority, active flag
and last test result — and the key shown MASKED, never in full.
The admin's own Add (+) button works here, so adding a second Groq
config is one click, exactly like the API's + button.
"""
from django.contrib import admin

from .models import LLMProviderConfig, LLMSettings


@admin.register(LLMProviderConfig)
class LLMProviderConfigAdmin(admin.ModelAdmin):
    """Admin page for one provider config."""

    list_display = ("label", "provider", "reasoning_model", "general_model",
                    "priority", "is_active", "last_test_status", "usage_count")
    search_fields = ("label", "provider")
    list_filter = ("provider", "is_active", "last_test_status")
    # The key field is never shown as a column; in the edit form the
    # admin types a new key into `api_key_encrypted` only if they mean
    # to replace it — normally they use the React admin page instead.
    readonly_fields = ("masked_key_display", "last_tested_at",
                       "last_test_status", "last_error", "usage_count",
                       "created_at", "updated_at")

    def masked_key_display(self, obj):
        """Show the masked key in the edit form (read-only)."""
        return obj.masked_key

    masked_key_display.short_description = "API key (masked)"


@admin.register(LLMSettings)
class LLMSettingsAdmin(admin.ModelAdmin):
    """Admin page for the single settings row."""

    list_display = ("id", "default_reasoning_config",
                    "default_general_config", "auto_failover")
