"""Feature flags for the master-spec build.

Plain rule: external AI/search providers are OFF unless a developer
explicitly turns them on for a controlled test. The normal Hunar
runtime answers locally, so a saved provider label can never cause a
network call by accident.
"""
import os

_TRUE = {"1", "true", "yes", "on"}


def external_ai_enabled():
    """Return True only when HUNAR_EXTERNAL_AI_ENABLED is explicitly on."""
    return os.environ.get("HUNAR_EXTERNAL_AI_ENABLED", "0").strip().lower() in _TRUE


def external_search_enabled():
    """Return True only when HUNAR_EXTERNAL_SEARCH_ENABLED is explicitly on."""
    return os.environ.get("HUNAR_EXTERNAL_SEARCH_ENABLED", "0").strip().lower() in _TRUE
