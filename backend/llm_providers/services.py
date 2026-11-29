"""Small helpers for the LLM Provider Manager (no HTTP views here).

What they do: order the configs the router should try for a job,
and test one config with a tiny live call.
Receives: a role ('reasoning'/'general') or one config.
Returns: an ordered list of configs, or a test result dict.
"""
from django.utils import timezone

from .catalog import clean_key, key_format_error
from .crypto import looks_like_masked_key
from .models import LLMProviderConfig, LLMSettings


def ordered_configs(role):
    """Return the active configs to try, in order, for one role.

    First: the config the admin picked for this role (if it is active).
    Then: every other active config, by priority (lower first).
    This is what makes failover work: the picked one is tried first,
    and the rest are the ranked backups.
    """
    settings = LLMSettings.get_settings()
    picked = (
        settings.default_reasoning_config if role == "reasoning"
        else settings.default_general_config
    )
    configs = list(
        LLMProviderConfig.objects.filter(is_active=True).order_by("priority", "id")
    )
    # A config whose last Test FAILED is skipped until it is
    # re-tested: retrying a known-bad config on every turn wastes
    # the turn (and, for a 404 model, can never succeed). The Test
    # button clears the failure by setting last_test_status back to
    # "ok" — until then the config is out of the rotation entirely,
    # so a failed pick never blocks the backups either.
    configs = [c for c in configs if c.last_test_status != "failed"]
    ordered = []
    if picked is not None and picked.is_active and picked in configs:
        ordered.append(picked)
    for config in configs:
        if config not in ordered:
            ordered.append(config)
    return ordered


def _plain_live_error(exc):
    """Turn a live-call failure into plain words for the admin.

    Receives: the exception from call_provider (a ProviderError with
    a .kind, or any other error). Returns: one short sentence.
    auth = the provider rejected the key; bad_request = the provider
    refused the request itself (wrong model, malformed request) —
    the key is NOT the problem; 429 = rate limit; network/timeout
    = could not reach the provider at all. Auth is detected by
    kind ONLY: the old code also matched the substrings "400" /
    "401" / "403" in the message, which locked in the old
    mislabelling (a 400 for a retired model was reported as a
    rejected key) — a status code in the message proves nothing
    about the key.
    """
    # ProviderError carries .kind ("auth", "bad_request", "rate_limit",
    # "not_found", "network", "timeout", "overload", "empty"); other
    # errors have no kind.
    kind = getattr(exc, "kind", "") or ""
    message = str(exc)[:200]
    if kind == "auth":
        # No status codes in the sentence: a bad key can be 400
        # ("API key not valid"), 401 or 403, and the advice is the
        # same for all three — the key itself is the problem.
        return ("The provider rejected the key — "
                "check the key is correct and still active.")
    if kind == "bad_request":
        # The request itself was refused — a retired model, a
        # malformed request — so the fix is the model/request,
        # never the key.
        return ("The provider refused the request — check the model "
                "name and the request, not the key.")
    if kind == "not_found" or "404" in message:
        return ("The provider said that model was not found (404) — "
                "pick a different model for this provider.")
    if kind == "rate_limit" or "429" in message or "rate limit" in message.lower():
        return ("The provider rate-limited this key (429) — the key "
                "works, but its limit is reached; try again later or "
                "switch to another provider.")
    if kind == "timeout" or "timed out" in message.lower():
        return ("The provider took too long to answer (timeout) — "
                "try again, or pick a faster model.")
    if kind == "network" or "timed out" in message.lower():
        return ("Could not reach the provider (network/timeout) — "
                "check your connection and try again.")
    if kind == "empty":
        return "The provider answered but with no text — try again."
    if kind == "overload":
        return "The provider is overloaded right now — try again shortly."
    return message or "The provider did not answer."


def _saved_key_problem(config):
    """Return the plain reason the saved key cannot be tested, or None.

    Three key states, told apart BEFORE any network call:
      (i) nothing ever saved (api_key_encrypted is empty) — the
          admin has not added a key yet;
      (ii) something saved but it will not decrypt (decrypts to
          empty, e.g. the SECRET_KEY changed since the key was
          saved) — the saved key could not be read;
      (iii) the saved key IS the masked display value ("gsk_...8f2a"
          or "****") — it was stored by mistake, and it is not a
          real key.
    Returns None when the key looks usable. Never logs or returns
    any part of a real key.
    """
    if not config.api_key_encrypted:
        return "No API key saved for this provider — add a key first."
    decrypted = config.get_api_key()
    if not clean_key(decrypted):
        return ("The saved key could not be read — it may have been "
                "saved under a different server key. Please re-enter "
                "the full key.")
    if looks_like_masked_key(decrypted):
        return ("The saved key looks corrupted — it looks like the "
                "masked display value, not a real key. Please "
                "re-enter the full key once.")
    return None


def test_provider_config(config, http_post=None):
    """Test one config with live API requests. Never raises.

    The test is decided ONLY by live calls ("Say OK" through
    agents.llm.call_provider). A key-format mismatch is NEVER a
    failure by itself — at most it is a short warning note added
    to the detail when the live call also fails. The only instant
    failure is an empty/missing key (there is nothing to test).
    TWO calls are made when the config uses different models for
    chat and for roadmaps: one with role="general" (everyday chat)
    and one with role="reasoning" (roadmap drafts). The old test
    only tried the chat model, so a key could pass the Test button
    and still fail every roadmap build — the roadmap draft uses
    the reasoning model, and for Gemini that used to be a model
    newer keys do not have (404). Both calls must answer for the
    test to pass; when one fails, the detail says plainly which
    job failed and why, so the admin can fix the right model.
    Returns: {"status": "ok"/"failed", "checked": "live",
    "provider": ..., "model": ..., "detail": "..."}.
    On success the detail says "Successfully integrated" plus which
    provider/model answered. `http_post` is only for tests: a fake
    HTTP function. In real use it is None and the real provider is
    called — so a live test needs real network access to the provider.
    Saves last_test_status / last_error / last_tested_at on the config.
    """
    from agents.llm import call_provider

    provider_name = config.get_provider_display()
    model = config.model_for("general") or "default"
    # The saved key itself may be the problem — check it before any
    # network call, and say plainly which state it is in (nothing
    # saved / saved but unreadable / saved but masked). A bad key
    # state fails at once: there is nothing to test.
    key_problem = _saved_key_problem(config)
    if key_problem is not None:
        detail = key_problem
        config.last_test_status = "failed"
        config.last_error = detail[:300]
        config.last_tested_at = timezone.now()
        config.save(update_fields=["last_test_status", "last_error", "last_tested_at"])
        return {"status": "failed", "checked": "live",
                "provider": config.provider, "model": model, "detail": detail}
    # The format check is only a warning now — it never decides the test.
    format_warning = key_format_error(config.provider, config.get_api_key())
    # One live call per job the config is used for. Same model for
    # both jobs means one call (the common case for a fresh config
    # that takes both models from the catalog).
    reasoning_model = config.model_for("reasoning") or "default"
    jobs = [("general", model, "chat")]
    if reasoning_model != model:
        jobs.append(("reasoning", reasoning_model, "roadmaps"))
    failures = []
    answered = []
    for role, job_model, job_name in jobs:
        try:
            text = call_provider(config, "Say OK", role=role,
                                 http_post=http_post)
        except Exception as exc:  # bad key, rate limit, network down...
            text = None
            failures.append((job_name, job_model,
                             _plain_live_error(exc)))
        else:
            if text:
                answered.append((job_name, job_model))
            else:
                failures.append((job_name, job_model,
                                 "The provider answered but with no "
                                 "text — try again."))
    if not failures:
        if len(answered) == 1:
            detail = (f"Successfully integrated — {provider_name} "
                      f"answered via {answered[0][1]}.")
        else:
            detail = (f"Successfully integrated — {provider_name} "
                      f"answered via {answered[0][1]} (chat) and "
                      f"{answered[1][1]} (roadmaps).")
        config.last_test_status = "ok"
        config.last_error = ""
        config.last_tested_at = timezone.now()
        config.save(update_fields=["last_test_status", "last_error", "last_tested_at"])
        return {"status": "ok", "checked": "live",
                "provider": config.provider, "model": model, "detail": detail}
    # At least one job failed: name the job and the real reason, so
    # the admin knows whether chat, roadmaps, or both are broken.
    bits = []
    for job_name, job_model, error in failures:
        bits.append(f"for {job_name} ({job_model}): {error}")
    detail = "The provider did not answer " + "; ".join(bits)
    if format_warning:
        # The key's shape looks unusual — say so, but only as a note:
        # the live result above is what decided the test.
        detail += (" Note: the key does not start with the usual prefix "
                   "for this provider.")
    config.last_test_status = "failed"
    config.last_error = detail[:300]
    config.last_tested_at = timezone.now()
    config.save(update_fields=["last_test_status", "last_error", "last_tested_at"])
    return {"status": "failed", "checked": "live",
            "provider": config.provider, "model": model, "detail": detail}
