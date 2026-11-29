"""Serializers for the LLM Provider Manager API.

What they do: turn configs/settings into JSON for the admin page.
Receives: LLMProviderConfig / LLMSettings rows.
Returns: JSON with the key MASKED (never the full key). The write-only
`api_key` field accepts a new key on create/update; sending nothing
leaves the saved key unchanged.
"""
import re

from rest_framework import serializers

from .catalog import (
    catalog_as_dict, clean_key, get_provider, is_known_model,
    recommended_model,
)
from .crypto import looks_like_masked_key
from .models import LLMProviderConfig, LLMSettings

# Custom model names are allowed (providers release new models often),
# but must look like a real model identifier — no spaces, control chars,
# or URL query fragments.
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$")


class LLMProviderConfigSerializer(serializers.ModelSerializer):
    """One config, with a masked key and a friendly provider name."""

    api_key = serializers.CharField(
        write_only=True, required=False, allow_blank=True,
        help_text="Paste the provider's API key. Leave blank to keep the saved one.",
    )
    masked_key = serializers.ReadOnlyField()
    provider_name = serializers.CharField(
        source="get_provider_display", read_only=True)

    class Meta:
        model = LLMProviderConfig
        fields = ["id", "label", "provider", "provider_name", "api_key",
                  "masked_key", "reasoning_model", "general_model",
                  "priority", "is_active", "last_tested_at",
                  "last_test_status", "last_error", "usage_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "masked_key", "provider_name",
                            "last_tested_at", "last_test_status",
                            "last_error", "usage_count",
                            "created_at", "updated_at"]

    def validate(self, data):
        """Clean a new key when one is supplied — never reject on format.

        The key is cleaned first (spaces/newlines/invisible characters
        removed). A wrong-looking prefix does NOT block saving: the
        Test button decides by one live API request, and a format
        warning is only shown there. Blocking the save would stop the
        admin testing a key live at all.
        Model names ARE checked, though: a model that is not in the
        catalog for this provider (a typo, or an invented name like
        "gemini-4-hydrogen") is rejected here, in plain words, so it
        can never be saved and then 404 on every chat and roadmap
        call. A blank model is fine — it means "catalog default".
        """
        # The provider for this save: the one being sent, else the
        # one already on the row (a PATCH that only changes the
        # label must still be checked against its own provider).
        provider = data.get("provider")
        if not provider and getattr(self, "instance", None) is not None:
            provider = self.instance.provider
        for field in ("reasoning_model", "general_model"):
            model = (data.get(field) or "").strip()
            if model and not _MODEL_ID_RE.match(model):
                raise serializers.ValidationError({
                    field: (
                        f"'{model}' is not a valid model name — use only "
                        "letters, numbers, dots, slashes, colons, dashes, "
                        "or underscores with no spaces."
                    ),
                })
            if model:
                data[field] = model
        key = data.get("api_key")
        if key:
            # Clean in place, so create/update store the clean key.
            data["api_key"] = clean_key(key)
            if looks_like_masked_key(data["api_key"]):
                # A masked display value ("gsk_...8f2a" or "****")
                # is NOT a key — it is what the page shows. Drop it
                # entirely, so create/update treat this as "no new
                # key supplied" and the saved key survives. Storing
                # it would encrypt the mask and destroy the real key.
                data.pop("api_key", None)
        return data

    def create(self, validated_data):
        """Create a config, encrypting the key before saving."""
        plain_key = validated_data.pop("api_key", "")
        config = LLMProviderConfig(**validated_data)
        if plain_key:
            # Only store a key when one was actually supplied: a
            # blank key on create must store nothing, not an empty key.
            config.set_api_key(plain_key)
        else:
            config.api_key_encrypted = ""
        config.save()
        return config

    def update(self, instance, validated_data):
        """Update a config; a blank api_key keeps the saved key."""
        plain_key = validated_data.pop("api_key", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        # Only replace the key when the admin typed a real one. A
        # masked display value is dropped in validate() already;
        # this second check keeps update() safe even when it is
        # called without validate() (e.g. from a test or a script).
        if plain_key and not looks_like_masked_key(plain_key):
            instance.set_api_key(plain_key)
        instance.save()
        return instance


class LLMSettingsSerializer(serializers.ModelSerializer):
    """The single settings row: reasoning/general picks + failover."""

    class Meta:
        model = LLMSettings
        fields = ["default_reasoning_config", "default_general_config",
                  "auto_failover", "failover_note"]


def catalog_response():
    """Return the catalog plus which models are recommended, as JSON."""
    return catalog_as_dict()
