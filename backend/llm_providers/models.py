"""Models for the LLM Provider Manager.

What they are: LLMProviderConfig is ONE saved provider account — the
admin can add as many as they like, even several of the SAME provider
("Groq main" + "Groq backup"). LLMSettings is the single row that says
which config is used for reasoning and which for general chat, and
whether Hunar should auto-switch when one hits its limit.
Receives: admin input from the API / Django admin.
Returns: rows the router (agents/llm.py) reads on every LLM call.
The API key is stored ENCRYPTED (see crypto.py) and is never returned
in full — serializers only ever expose mask_key().
"""
from django.db import models

from .crypto import decrypt_key, encrypt_key, mask_key


class LLMProviderConfig(models.Model):
    """One provider account, e.g. "Groq main" or "Gemini backup".

    `provider` is the company (groq/gemini/openai/anthropic) and `label`
    is the admin's own nickname — the pair (provider, label) must be
    unique, so two Groq accounts need different labels. `priority`
    decides the failover order: lower is tried first.
    """

    class Provider(models.TextChoices):
        GROQ = "groq", "Groq"
        GEMINI = "gemini", "Gemini (Google)"
        OPENAI = "openai", "OpenAI (ChatGPT)"
        ANTHROPIC = "anthropic", "Anthropic (Claude)"

    provider = models.CharField(max_length=20, choices=Provider.choices)
    label = models.CharField(
        max_length=80,
        help_text="Your nickname, e.g. 'Groq main' or 'Gemini backup'.",
    )
    # The API key, ENCRYPTED (crypto.encrypt_key). Never read this field
    # directly in a view — use get_api_key() / masked_key instead.
    api_key_encrypted = models.TextField()
    reasoning_model = models.CharField(
        max_length=120, blank=True, default="",
        help_text="Model for hard thinking (roadmaps, planning). Blank = catalog default.",
    )
    general_model = models.CharField(
        max_length=120, blank=True, default="",
        help_text="Model for everyday chat. Blank = catalog default.",
    )
    priority = models.IntegerField(
        default=10,
        help_text="Lower is tried first when Hunar needs to switch providers.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Only active configs are used. Switch off to pause one without deleting it.",
    )
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_status = models.CharField(
        max_length=10, default="never",
        help_text="ok / failed / never — set by the Test button.",
    )
    last_error = models.CharField(
        max_length=300, blank=True, default="",
        help_text="Short reason the last test/call failed. Never contains a key.",
    )
    usage_count = models.IntegerField(
        default=0, help_text="How many LLM calls this config has answered.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # The point of this feature: several configs of ONE provider.
        unique_together = ("provider", "label")
        ordering = ["priority", "provider", "label"]

    def __str__(self):
        """Return label + provider, for admin lists and logs."""
        return f"{self.label} ({self.get_provider_display()})"

    # -- key helpers: the ONLY way code should touch the stored key. --
    def set_api_key(self, plain_key):
        """Encrypt and store a plain API key.

        The key is cleaned first (see catalog.clean_key): any spaces,
        newlines or invisible characters from pasting are removed, so
        a dirty paste can never be stored and fail every later call.
        """
        from .catalog import clean_key

        self.api_key_encrypted = encrypt_key(clean_key(plain_key or ""))

    def get_api_key(self):
        """Decrypt the stored key (server-side use only, never log it)."""
        return decrypt_key(self.api_key_encrypted)

    @property
    def masked_key(self):
        """The key as the API/admin may show it: 'gsk_...8f2a'."""
        return mask_key(self.get_api_key())

    def model_for(self, role):
        """Return the model name to use for a role ('reasoning'/'general').

        Uses the admin's saved model when set, else the catalog's
        recommended model for this provider, else "" (caller falls back).
        """
        from .catalog import recommended_model

        saved = self.reasoning_model if role == "reasoning" else self.general_model
        if saved:
            return saved.strip()
        return recommended_model(self.provider, role) or ""


class LLMSettings(models.Model):
    """The single settings row: which config does what, and failover.

    There is exactly one row (pk=1). get_settings() below creates it
    on first use, so the router never has to handle "no settings yet".
    """

    default_reasoning_config = models.ForeignKey(
        LLMProviderConfig, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="used_for_reasoning",
        help_text="Config used for hard thinking (roadmaps, planning).",
    )
    default_general_config = models.ForeignKey(
        LLMProviderConfig, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="used_for_general",
        help_text="Config used for everyday chat.",
    )
    auto_failover = models.BooleanField(
        default=True,
        help_text="If the selected provider hits its limit, automatically "
                  "switch to the next enabled provider you ranked.",
    )
    failover_note = models.CharField(max_length=300, blank=True, default="")

    def __str__(self):
        """Return a short summary, for the admin list."""
        return "LLM settings"

    @classmethod
    def get_settings(cls):
        """Return the single settings row, creating it if needed."""
        settings_row, _ = cls.objects.get_or_create(pk=1)
        return settings_row
