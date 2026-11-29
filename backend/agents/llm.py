"""LLM wrapper + provider router with failover (CONTRACT §1, §4).

What it does: ask_llm() asks a real provider and returns text, or
None so the caller uses the offline SmartLocal engine. Which provider
answers is decided by the admin's LLM Provider Manager configs:
  * role="reasoning" -> the config picked for reasoning (roadmaps, plans)
  * role="general"   -> the config picked for everyday chat
When the picked provider fails with a rate limit (429), a bad key, or
an overload, and auto-failover is on, the next enabled config in
priority order is tried, the switch is logged, and the caller is told
which provider actually answered (for admin logs only — Hunar never
shows a model name to the user).
If every config fails, it returns None — never crashes.
Receives: a prompt (+ optional system text, + a role).
Returns: reply text (ask_llm) or (text, provider, model, label)
(ask_llm_with_source). No Django import happens at module level, so
plain unit tests can import this file without settings configured.
"""
import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid

_TIMEOUT_SECONDS = int(os.environ.get("HUNAR_LLM_TIMEOUT", "45"))
_REASONING_TIMEOUT_SECONDS = int(os.environ.get("HUNAR_REASONING_TIMEOUT", "120"))
_TIMEOUT_TLS = threading.local()
_MAX_RETRIES = 2  # retries after the first try (3 attempts in total)

# Rate-limit backoff (1a, Nov 2026): a 429 means "slow down", not
# "give up at once". The old router failed over the instant a
# config hit a rate limit, with no wait at all — with a single
# saved key that meant the whole call died in milliseconds, and
# the roadmap build then fired its fallback draft at the same
# just-limited key again with no delay either, so a short burst
# of big draft calls tripped the provider's per-minute quota and
# the user saw "API rate limit reached". Now the LAST config in
# the failover order gets one retry after a short sleep (earlier
# configs still fail over at once — a different key may still
# have quota, so there is no reason to wait for it). Bounded: at
# most one extra try and one short sleep per config per call.
_RATE_LIMIT_BACKOFF_SECONDS = 2
_RATE_LIMIT_RETRIES = 1  # one extra try, after the sleep above

# v2 spec section 8 — one temperature per agent, so each agent's
# voice is as steady (or as free) as its job needs:
#   Supervisor 0.5 — warm, natural chat, but still on-rails;
#   Roadmap 0.4    — structured plans, little drift;
#   Tracker 0.3    — short factual reports, almost no drift.
# ask_llm_with_source picks the role default below when the caller
# passes no temperature: role "general" is the Supervisor's chat
# (0.5), role "reasoning" is roadmap drafting (0.4). Tool calls
# (_openai_chat_with_tools and friends) always use 0.3 — a tool
# call must be exact, whichever agent asked for it.
AGENT_TEMPERATURES = {"supervisor": 0.5, "roadmap": 0.4, "tracker": 0.3}
_ROLE_TEMPERATURES = {"general": 0.5, "reasoning": 0.4}
_TOOL_CALL_TEMPERATURE = 0.3


class ProviderError(Exception):
    """One provider call failed. `kind` says why, for failover logic.

    kind is one of: "rate_limit" (429 / quota), "auth" (401/403, or a
    400 whose body says the KEY is bad — the key is bad or rejected),
    "bad_request" (400 for any other reason — a retired model, a
    malformed request; the key is NOT the problem),
    "not_found" (404 — the model or endpoint does not exist for
    this key; retrying the same model can never help),
    "overload" (5xx), "network" (could not reach the provider),
    "timeout" (the provider took too long to answer),
    "empty" (the provider answered but with no text).
    """

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


# --- low-level HTTP: one small POST, errors mapped to ProviderError. ---

def _post_json(url, payload, headers, http_post=None):
    """POST one JSON body and return the decoded reply dict.

    Receives: url, payload dict, headers dict, optional fake `http_post`
    (tests only: a function with the same job). Returns: parsed JSON.
    Raises ProviderError with a kind the router can act on.
    """
    data = json.dumps(payload).encode("utf-8")
    # Send a normal browser User-Agent on every provider call. Python's
    # urllib sends "Python-urllib/3.x" by default, and Groq's front door
    # (Cloudflare) blocks that outright with HTTP 403 error 1010 — the
    # request never reaches Groq at all. Proven live 24 Nov 2026: the
    # same key and request got 403/1010 with the default UA and reached
    # Groq (401 "Invalid API Key") with a browser UA. One line here
    # covers every provider, because all of them go through _post_json.
    headers = dict(headers)
    headers.setdefault(
        "User-Agent",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
    request = urllib.request.Request(url, data=data, headers=headers)
    req_timeout = getattr(_TIMEOUT_TLS, "timeout", None) or _TIMEOUT_SECONDS
    try:
        if http_post is not None:
            return http_post(url, payload, headers)
        with urllib.request.urlopen(request, timeout=req_timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "ignore")
        except Exception:
            body = ""
        text = (body or "").lower()
        if exc.code == 404:
            # 404 is its own kind, not "network": the model (or the
            # endpoint) does not exist for this key. The router must
            # NOT retry it — the same model will 404 again — and the
            # caller must be told the model is wrong, not that the
            # provider "did not answer". (This is what a Gemini
            # reasoning call did for newer keys: the recommended
            # model was not available to them, and the failure came
            # back as a generic "no provider answered".)
            raise ProviderError("not_found", f"HTTP 404: {body[:200]}")
        if exc.code == 429 or "rate limit" in text or "quota" in text:
            raise ProviderError("rate_limit", f"HTTP 429: {body[:200]}")
        if exc.code in (401, 403):
            raise ProviderError("auth", f"HTTP {exc.code}: {body[:200]}")
        if exc.code == 400:
            # A 400 is "auth" ONLY when the body says the KEY is bad
            # (Gemini: "API key not valid"). Any other 400 — a
            # retired/decommissioned model, a malformed request —
            # is "bad_request", its own kind: the old code called
            # EVERY 400 "auth", so the admin was told "the provider
            # rejected the key" when the model was the problem.
            # "bad_request" is never retried by the router either
            # (the same request will fail the same way).
            if any(phrase in text for phrase in (
                    "api_key_invalid", "api key not valid",
                    "invalid api key", "incorrect api key")):
                raise ProviderError("auth", f"HTTP 400: {body[:200]}")
            raise ProviderError("bad_request", f"HTTP 400: {body[:200]}")
        if exc.code >= 500 or "overload" in text:
            raise ProviderError("overload", f"HTTP {exc.code}: {body[:200]}")
        raise ProviderError("network", f"HTTP {exc.code}: {body[:200]}")
    except ProviderError:
        raise
    except TimeoutError as exc:
        raise ProviderError("timeout", str(exc)[:200])
    except (urllib.error.URLError, OSError) as exc:
        # A timeout can also arrive wrapped as a URLError ("timed
        # out") — call it a timeout either way, so the router
        # retries it at most once instead of burning three
        # 15-second attempts on a model that never answers in time.
        message = str(exc)[:200]
        if "timed out" in message.lower():
            raise ProviderError("timeout", message)
        raise ProviderError("network", message)


def _openai_chat(url, key, model, prompt, system, temperature=0.5,
                 http_post=None):
    """Call any OpenAI-compatible chat API (Groq, OpenAI). Returns text."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = {"model": model, "messages": messages,
               "temperature": temperature}
    headers = {"Content-Type": "application/json",
               "Authorization": "Bearer " + key}
    result = _post_json(url, payload, headers, http_post=http_post)
    try:
        text = result["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError("empty", "Provider returned no text.")
    if not text:
        raise ProviderError("empty", "Provider returned no text.")
    return text


def _call_gemini(key, model, prompt, system, temperature=0.5,
                 http_post=None):
    """Ask Gemini. Returns the reply text.

    Handles thinking/reasoning models (e.g. Gemini 4 Neon/Carbon/Argon)
    that return multiple content parts including `thought: True` parts:
    non-thought text parts are preferred and joined cleanly.
    """
    parts = []
    if system:
        parts.append({"text": "System: " + system})
    parts.append({"text": prompt})
    # The key travels in the x-goog-api-key header, NEVER in the
    # URL: a key in a query string lands in server logs, proxies
    # and error reports. (The old code sent ?key=... in the URL.)
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    result = _post_json(url, {"contents": [{"parts": parts}],
                              "generationConfig": {"temperature": temperature}},
                        {"Content-Type": "application/json",
                         "x-goog-api-key": key},
                        http_post=http_post)
    try:
        raw_parts = result["candidates"][0]["content"]["parts"]
        answer_bits = [
            p.get("text", "") for p in raw_parts
            if isinstance(p, dict) and p.get("text") and not p.get("thought")
        ]
        if not answer_bits:
            answer_bits = [
                p.get("text", "") for p in raw_parts
                if isinstance(p, dict) and p.get("text")
            ]
        text = "\n".join(answer_bits).strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError("empty", "Provider returned no text.")
    if not text:
        raise ProviderError("empty", "Provider returned no text.")
    return text


def _call_anthropic(key, model, prompt, system, temperature=0.5,
                    http_post=None):
    """Ask Claude (Anthropic Messages API). Returns the reply text."""
    payload = {
        "model": model,
        "max_tokens": 1024,
        "temperature": temperature,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system:
        payload["system"] = system
    headers = {
        "Content-Type": "application/json",
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
    }
    result = _post_json("https://api.anthropic.com/v1/messages", payload,
                        headers, http_post=http_post)
    try:
        text = "".join(
            block.get("text", "")
            for block in result["content"] if block.get("type") == "text"
        ).strip()
    except (KeyError, TypeError, AttributeError):
        raise ProviderError("empty", "Provider returned no text.")
    if not text:
        raise ProviderError("empty", "Provider returned no text.")
    return text


# --- one call to ONE config (used by the router and the Test button). ---

def call_provider(config, prompt, system=None, role="general",
                  temperature=None, http_post=None,
                  model_override=None, thinking_level=None):
    """Call one provider config once. Returns the reply text.

    Receives: a LLMProviderConfig (or an env-key stand-in with the same
    .provider / .get_api_key() / .model_for(role) shape), the prompt,
    and the role. `model_override` selects an explicit model compatible
    with this provider, and `thinking_level` ("lite"/"medium"/"high")
    tunes reasoning budget & temperature when no explicit override was
    passed. Raises ProviderError on any failure.
    """
    provider = config.provider
    model = (model_override or "").strip() or (
        config.model_for(role) if hasattr(config, "model_for") else ""
    )
    key = config.get_api_key()
    if not key:
        raise ProviderError("auth", "No API key saved for this config.")
    if temperature is None:
        if thinking_level == "lite":
            temperature = 0.35
        elif thinking_level == "high":
            temperature = 0.4
        else:
            temperature = _ROLE_TEMPERATURES.get(role, 0.5)
    prev_timeout = getattr(_TIMEOUT_TLS, "timeout", None)
    _TIMEOUT_TLS.timeout = (
        _REASONING_TIMEOUT_SECONDS
        if (role == "reasoning" or thinking_level == "high")
        else _TIMEOUT_SECONDS
    )
    try:
        if provider == "groq":
            return _openai_chat(
                "https://api.groq.com/openai/v1/chat/completions",
                key, model or "openai/gpt-oss-20b",
                prompt, system, temperature=temperature,
                http_post=http_post)
        if provider == "openai":
            return _openai_chat(
                "https://api.openai.com/v1/chat/completions",
                key, model or "gpt-5-mini",
                prompt, system, temperature=temperature,
                http_post=http_post)
        if provider == "gemini":
            default_gemini = ("gemini-4-neon" if role == "reasoning"
                              else "gemini-4-hydrogen")
            return _call_gemini(key, model or default_gemini,
                                prompt, system, temperature=temperature,
                                http_post=http_post)
        if provider == "anthropic":
            return _call_anthropic(key, model or "claude-haiku-4-5",
                                   prompt, system, temperature=temperature,
                                   http_post=http_post)
        raise ProviderError("network", f"Unknown provider: {provider}")
    finally:
        _TIMEOUT_TLS.timeout = prev_timeout


# --- env-key fallback: the old behaviour, used only when the admin
# has not saved any provider config yet. Keeps old tests working. ---

class _EnvConfig:
    """A tiny stand-in for a LLMProviderConfig, built from an env key."""

    def __init__(self, provider, key, model):
        self.provider = provider
        self._key = key
        self._model = model
        self.label = f"{provider} (env key)"
        self.id = None

    def get_api_key(self):
        return self._key

    def model_for(self, role):
        return self._model


def _env_configs():
    """Configs from GEMINI_API_KEY / GROQ_API_KEY env vars, if set."""
    configs = []
    if os.environ.get("GEMINI_API_KEY"):
        configs.append(_EnvConfig("gemini", os.environ["GEMINI_API_KEY"],
                                  "gemini-2.5-flash"))
    if os.environ.get("GROQ_API_KEY"):
        configs.append(_EnvConfig("groq", os.environ["GROQ_API_KEY"],
                                  "openai/gpt-oss-20b"))
    return configs


def _db_configs(role):
    """Active DB configs in failover order for a role (or [] offline)."""
    try:
        from llm_providers.services import ordered_configs

        return ordered_configs(role)
    except Exception:
        return []


def _auto_failover_on():
    """True unless the admin switched auto-failover off."""
    try:
        from llm_providers.models import LLMSettings

        return LLMSettings.get_settings().auto_failover
    except Exception:
        return True


def _count_usage(config):
    """Count one answered call on a real DB config. Never raises."""
    try:
        if getattr(config, "id", None):
            from django.db.models import F
            from llm_providers.models import LLMProviderConfig

            LLMProviderConfig.objects.filter(id=config.id).update(
                usage_count=F("usage_count") + 1)
    except Exception:
        pass


def llm_available():
    """Return True when any provider can be tried (DB config or env key)."""
    return bool(_db_configs("general") or _env_configs())


# --- the router: try configs in order, fail over, report the winner. ---

def _openai_chat_with_tools(url, key, model, prompt, system, tools,
                            http_post=None):
    """One OpenAI-compatible chat call with tools. Returns (text, calls).

    Receives: the endpoint, key, model, prompt, system text, and a
    tools list [{name, description, parameters}] in the plain shape
    agents/actions.py builds. Returns: (reply text or None, a list
    of {name, arguments} tool calls — [] when the model answered in
    plain words). Raises ProviderError like _openai_chat.
    """
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    # Tool calls always run at _TOOL_CALL_TEMPERATURE (0.3): a tool
    # call must be exact, whichever agent asked for it.
    payload = {"model": model, "messages": messages,
               "temperature": _TOOL_CALL_TEMPERATURE,
               "tools": [{"type": "function",
                          "function": {"name": tool["name"],
                                       "description": tool.get(
                                           "description", ""),
                                       "parameters": tool.get(
                                           "parameters", {})}}
                         for tool in tools]}
    headers = {"Content-Type": "application/json",
               "Authorization": "Bearer " + key}
    result = _post_json(url, payload, headers, http_post=http_post)
    try:
        message = result["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise ProviderError("empty", "Provider returned no text.")
    calls = []
    for call in message.get("tool_calls") or []:
        func = call.get("function") or {}
        try:
            args = json.loads(func.get("arguments") or "{}")
        except (ValueError, TypeError):
            args = {}
        if func.get("name"):
            calls.append({"name": func["name"],
                          "arguments": args if isinstance(args, dict)
                          else {}})
    text = (message.get("content") or "").strip() or None
    return text, calls


def _call_gemini_with_tools(key, model, prompt, system, tools,
                            http_post=None):
    """One Gemini call with function declarations. Returns (text, calls)."""
    parts = []
    if system:
        parts.append({"text": "System: " + system})
    parts.append({"text": prompt})
    # Key in the header, never in the URL — see _call_gemini.
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    payload = {"contents": [{"parts": parts}],
               "tools": [{"functionDeclarations": [
                   {"name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {})}
                   for tool in tools]}]}
    result = _post_json(url, payload,
                        {"Content-Type": "application/json",
                         "x-goog-api-key": key},
                        http_post=http_post)
    try:
        content = result["candidates"][0]["content"]
        returned_parts = content.get("parts") or []
    except (KeyError, IndexError, TypeError):
        raise ProviderError("empty", "Provider returned no text.")
    calls = []
    texts = []
    for part in returned_parts:
        if "functionCall" in part:
            call = part["functionCall"]
            args = call.get("args") or {}
            calls.append({"name": call.get("name"),
                          "arguments": args if isinstance(args, dict)
                          else {}})
        elif "text" in part:
            texts.append(part["text"])
    return ("".join(texts).strip() or None, calls)


def _call_anthropic_with_tools(key, model, prompt, system, tools,
                               http_post=None):
    """One Claude call with tools. Returns (text, calls)."""
    payload = {
        "model": model,
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": prompt}],
        "tools": [{"name": tool["name"],
                   "description": tool.get("description", ""),
                   "input_schema": tool.get("parameters", {})}
                  for tool in tools],
    }
    if system:
        payload["system"] = system
    headers = {
        "Content-Type": "application/json",
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
    }
    result = _post_json("https://api.anthropic.com/v1/messages", payload,
                        headers, http_post=http_post)
    calls = []
    texts = []
    try:
        blocks = result.get("content") or []
    except AttributeError:
        raise ProviderError("empty", "Provider returned no text.")
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            args = block.get("input") or {}
            calls.append({"name": block.get("name"),
                          "arguments": args if isinstance(args, dict)
                          else {}})
        elif block.get("type") == "text":
            texts.append(block.get("text", ""))
    return ("".join(texts).strip() or None, calls)


def call_provider_with_tools(config, prompt, system, tools, role="general",
                             http_post=None):
    """Call one provider config once, with tools. Returns (text, calls).

    Receives: a LLMProviderConfig (or env-key stand-in), the prompt,
    system text, and the tools list. Raises ProviderError on any
    failure — the caller decides whether to try the next config.
    `role` picks the model for the job ("general" for chat, "reasoning"
    for plans) — it used to be hardcoded to "general" here, so a
    reasoning tool call paid for the chat model; the role is now
    passed through from ask_llm_with_tools.
    """
    provider = config.provider
    model = config.model_for(role) if hasattr(config, "model_for") \
        else ""
    key = config.get_api_key()
    if not key:
        raise ProviderError("auth", "No API key saved for this config.")
    if provider == "groq":
        return _openai_chat_with_tools(
            "https://api.groq.com/openai/v1/chat/completions",
            key, model or "openai/gpt-oss-20b", prompt, system, tools,
            http_post=http_post)
    if provider == "openai":
        return _openai_chat_with_tools(
            "https://api.openai.com/v1/chat/completions",
            key, model or "gpt-5-mini", prompt, system, tools,
            http_post=http_post)
    if provider == "gemini":
        return _call_gemini_with_tools(
            key, model or "gemini-2.5-flash", prompt, system, tools,
            http_post=http_post)
    if provider == "anthropic":
        return _call_anthropic_with_tools(
            key, model or "claude-haiku-4-5", prompt, system, tools,
            http_post=http_post)
    raise ProviderError("network", f"Unknown provider: {provider}")


def ask_llm_with_tools(prompt, system=None, tools=None, role="general",
                       http_post=None):
    """Ask the LLM with tools; the model may call one. Returns (text, calls).

    Receives: prompt, system text, a tools list [{name, description,
    parameters}], and the role. Returns: (reply text or None, a list
    of {name, arguments} tool calls — [] when the model answered in
    plain words, or when no provider is configured / all failed).
    Tries configs in failover order like ask_llm_with_source, one
    try each (a tool call is one round trip — no retries). Never
    raises, and never returns a model or provider name to the
    caller (Hunar never shows one to the user). A total failure is
    recorded (see _note_llm_failure) so the chat node can tell a
    provider failure apart from "no provider configured at all".
    """
    if not prompt or not tools:
        return None, []
    # Saved configs first, env keys as the last resort — the same
    # order ask_llm_with_source uses, so a dead saved config can
    # still fall through to an env key instead of giving up.
    attempts = _db_configs(role) + _env_configs()
    if not attempts:
        return None, []
    failover = _auto_failover_on()
    last_error = None
    for config in attempts:
        try:
            text, calls = call_provider_with_tools(
                config, prompt, system, tools, role=role,
                http_post=http_post)
        except ProviderError as exc:
            last_error = exc
            if not failover:
                break
            continue
        except Exception as exc:
            last_error = ProviderError("network", str(exc)[:200])
            if not failover:
                break
            continue
        _count_usage(config)
        return text, calls
    if last_error is not None:
        _note_llm_failure(attempts[-1], last_error, role)
    return None, []


# The last provider failure, for callers that need to say WHY the
# provider did not answer (roadmap_engine turns it into a plain
# user-facing sentence; the admin logs get the full detail). It is
# set when every config fails and cleared on the next success —
# best-effort only, never a substitute for the return value.
_LAST_LLM_ERROR = None

# A counter bumped every time a total provider failure is recorded
# (and only then). Two failures can carry the exact same dict, so a
# caller cannot tell "this turn failed" from "an earlier turn
# failed" by comparing dicts — the stamp is the only reliable test:
# node_respond reads it before and after its LLM call, and a
# changed stamp means THIS call failed (a provider is configured
# but did not answer), while an unchanged stamp means the call
# returned None because no provider is configured at all (genuinely
# offline). Never reset except by a success, which clears the error.
_LLM_ERROR_STAMP = 0


def llm_error_stamp():
    """The failure counter (see _LLM_ERROR_STAMP), for callers."""
    return _LLM_ERROR_STAMP


def _note_llm_failure(config, error, role="general"):
    """Record a total provider failure (and bump the stamp).

    Receives: the last config tried, the ProviderError, the role.
    Sets _LAST_LLM_ERROR (provider/model/reason, never the key),
    bumps _LLM_ERROR_STAMP, and writes the AgentLog "failed" row.
    Callers that need the failure use last_llm_error() + the stamp.
    """
    global _LAST_LLM_ERROR, _LLM_ERROR_STAMP
    _LAST_LLM_ERROR = {
        "kind": getattr(error, "kind", "network"),
        "message": str(error)[:200],
        "provider": config.provider,
        "model": config.model_for(role),
    }
    _LLM_ERROR_STAMP += 1
    _log_llm_failure(config, error, role=role)


def last_llm_error():
    """The last recorded provider failure, or None.

    Returns: a dict {kind, message, provider, model} — the provider
    and model that failed, for admin logs only — or None when the
    last call succeeded (or no call has failed yet). Never contains
    a key. A copy is returned, so callers cannot mutate the record.
    """
    return dict(_LAST_LLM_ERROR) if _LAST_LLM_ERROR else None


def _log_llm_failure(config, error, role="general"):
    """Log a total provider failure (provider/model/reason, never the key).

    Every config failed, so there is no failover to log — without
    this row the failure would vanish entirely (the old code
    returned None and kept no record anywhere, which is how a
    saved key that 404s looked exactly like "no provider at all").
    """
    try:
        from agents._models import log_agent

        kind = getattr(error, "kind", "error") if error else "error"
        detail = (f"{config.provider} "
                  f"({config.model_for(role)}) failed: {kind} — "
                  f"{str(error)[:200]}")
        log_agent(None, "llm-router", "failed", detail)
    except Exception:
        pass


def infer_provider_for_model(model_id):
    """Infer which provider owns `model_id` using the catalog or known prefixes."""
    wanted = (model_id or "").strip()
    if not wanted or wanted.lower() == "auto":
        return None
    try:
        from llm_providers.catalog import PROVIDERS
        for p in PROVIDERS:
            for m in p.get("models", []):
                if m.get("id") == wanted:
                    return p["id"]
    except Exception:
        pass
    low = wanted.lower()
    if low.startswith("gemini"):
        return "gemini"
    if low.startswith("claude"):
        return "anthropic"
    if low.startswith("openai/") or "llama" in low or "mixtral" in low or "qwen" in low:
        return "groq"
    if low.startswith("gpt-") or low.startswith("o1") or low.startswith("o3") or low.startswith("o4"):
        return "openai"
    return None


def _short_model_name(label):
    """Turn a display label like 'Gemini 4 Neon' into 'Neon' or keep concise name."""
    txt = str(label or "").strip()
    if not txt:
        return "Auto"
    for prefix in ("Gemini 4 ", "Gemini 3.8 ", "Gemini 3.7 ", "Gemini 3.5 ", "Gemini 2.5 "):
        if txt.startswith(prefix):
            return txt[len(prefix):].strip() or txt
    return txt


def _brief_model_description(raw_why, best_for):
    """Condense catalog `why` into a crisp 1-line description of what it's best for."""
    text = str(raw_why or "").strip()
    for prefix in (
        "Recommended for reasoning:",
        "Recommended for general chat:",
        "Recommended for general:",
    ):
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix):].strip()
            break
    if not text:
        if best_for == "reasoning":
            return "Deep step-by-step thinking, complex coding & career planning."
        if best_for == "both":
            return "Balanced everyday guidance, coding help & reasoning."
        return "Fast everyday chat, quick answers & study explanations."
    first_sentence = text.split(". ")[0].strip().rstrip(".") + "."
    if len(first_sentence) > 115:
        first_sentence = first_sentence[:112].rstrip() + "…"
    return first_sentence


def list_available_models():
    """Return available models across configured active providers (no keys/secrets)."""
    configs = _db_configs("general") + _db_configs("reasoning") + _env_configs()
    if not configs:
        return []

    active_providers = []
    explicit_models_by_provider = {}
    for cfg in configs:
        prov = getattr(cfg, "provider", None)
        if not prov:
            continue
        if prov not in active_providers:
            active_providers.append(prov)
        bucket = explicit_models_by_provider.setdefault(prov, set())
        for role_name in ("general", "reasoning"):
            m_val = ""
            if hasattr(cfg, "model_for"):
                m_val = (cfg.model_for(role_name) or "").strip()
            if m_val:
                bucket.add(m_val)

    try:
        from llm_providers.catalog import get_provider
    except Exception:
        get_provider = None

    models = []
    seen_ids = set()
    for prov_id in active_providers:
        prov_meta = get_provider(prov_id) if get_provider else None
        explicit_set = explicit_models_by_provider.get(prov_id, set())
        if prov_meta:
            for entry in prov_meta.get("models", []):
                mid = entry.get("id")
                if not mid or mid in seen_ids:
                    continue
                note = str(entry.get("note") or "").lower()
                if ("retired" in note or "legacy" in note) and mid not in explicit_set:
                    continue
                seen_ids.add(mid)
                best_for = entry.get("best_for") or "general"
                category = (
                    "Deeper analysis" if best_for == "reasoning"
                    else ("Balanced" if best_for == "both" else "Everyday help")
                )
                label = entry.get("label") or mid
                models.append({
                    "id": mid,
                    "name": label,
                    "short_name": _short_model_name(label),
                    "provider": prov_id,
                    "provider_name": prov_meta.get("name") or prov_id.title(),
                    "category": category,
                    "best_for": best_for,
                    "description": _brief_model_description(entry.get("why"), best_for),
                })
        for custom_id in sorted(explicit_set):
            if custom_id not in seen_ids:
                seen_ids.add(custom_id)
                models.append({
                    "id": custom_id,
                    "name": custom_id,
                    "short_name": _short_model_name(custom_id),
                    "provider": prov_id,
                    "provider_name": (prov_meta.get("name") if prov_meta else prov_id.title()),
                    "category": "Configured",
                    "best_for": "both",
                    "description": "Custom configured model for your workspace.",
                })
    return models


def ask_llm_with_source(prompt, system=None, role="general", http_post=None,
                        fast=False, temperature=None,
                        model_override=None, thinking_level=None):
    """Ask the LLM with failover. Returns (text, provider, model, label).

    text is None when every provider failed (caller uses SmartLocal).
    Optional `model_override` tries configs matching that model's provider
    first with that exact model, and `thinking_level` ("lite"/"medium"/"high")
    tunes reasoning budget/timeout/temperature while preserving failover.
    """
    global _LAST_LLM_ERROR
    if not prompt:
        return None, None, None, None
    # Saved configs first, env keys last (see docstring).
    attempts = _db_configs(role) + _env_configs()
    if not attempts:
        _LAST_LLM_ERROR = None
        return None, None, None, None
    clean_model = (model_override or "").strip()
    if clean_model.lower() == "auto":
        clean_model = ""
    target_provider = infer_provider_for_model(clean_model) if clean_model else None
    if target_provider:
        matching = [c for c in attempts if getattr(c, "provider", None) == target_provider]
        others = [c for c in attempts if getattr(c, "provider", None) != target_provider]
        if matching:
            attempts = matching + others

    failover = _auto_failover_on()
    first_error = None
    failed_config = None
    failed_error = None
    for position, config in enumerate(attempts):
        use_override = (
            clean_model
            if (clean_model and (not target_provider or getattr(config, "provider", None) == target_provider))
            else None
        )
        for try_no in range(_MAX_RETRIES + 1):
            try:
                provider_kwargs = {"http_post": http_post}
                if temperature is not None:
                    provider_kwargs["temperature"] = temperature
                if use_override:
                    provider_kwargs["model_override"] = use_override
                if thinking_level in ("lite", "medium", "high") and thinking_level != "medium":
                    provider_kwargs["thinking_level"] = thinking_level
                text = call_provider(config, prompt, system=system,
                                     role=role, **provider_kwargs)
            except ProviderError as exc:
                first_error = exc
                failed_config = config
                failed_error = exc
                # A rate limit / bad key / bad request / overload /
                # not-found on THIS config: try the next config (if
                # failover is on). Retrying the same model after a
                # 404 can never help — the model is not there for
                # this key — and a bad request will fail the same
                # way every time. A timeout gets at most one retry:
                # three 15-second attempts on a model that never
                # answers in time kept chat waiting ~45 seconds
                # before falling back. A plain network error gets
                # the normal short retries first. `fast` skips ALL
                # retries (classifier side call — one try is enough).
                if fast:
                    break
                if exc.kind == "rate_limit":
                    # A rate limit on the LAST config: wait a
                    # moment, then try it once more — the quota
                    # window may have passed, and there is no
                    # next config left to fail over to. A rate
                    # limit on any EARLIER config fails over at
                    # once instead (no sleep): the next key may
                    # still have quota. `fast` (the intent
                    # classifier) never waits — see above.
                    is_last = position == len(attempts) - 1
                    if is_last and try_no < _RATE_LIMIT_RETRIES:
                        time.sleep(_RATE_LIMIT_BACKOFF_SECONDS)
                        continue
                    break
                if exc.kind in ("auth", "bad_request",
                                "overload", "not_found"):
                    break
                max_retries = 1 if exc.kind == "timeout" else _MAX_RETRIES
                if try_no < max_retries:
                    time.sleep(1)
                    continue
                break
            except Exception as exc:  # unexpected: treat as a failure
                first_error = ProviderError("network", str(exc)[:200])
                failed_config = config
                failed_error = first_error
                break
            else:
                if text:
                    _LAST_LLM_ERROR = None
                    _trace_llm_call(ok=True)
                    _count_usage(config)
                    if position > 0:
                        _log_failover(config, first_error)
                    model = use_override or config.model_for(role)
                    return text, config.provider, model, getattr(
                        config, "label", config.provider)
                break  # empty reply: do not retry the same provider
        if not failover:
            break
    _trace_llm_call(ok=False)
    if failed_config is not None and failed_error is not None:
        _note_llm_failure(failed_config, failed_error, role=role)
    return None, None, None, None


def _log_failover(config, error):
    """Log a failover switch (provider/model/reason, never the key)."""
    try:
        from agents._models import log_agent

        reason = getattr(error, "kind", "error") if error else "error"
        log_agent(None, "llm-router", "failover",
                  f"switched to {config.provider} "
                  f"({config.model_for('general')}) after {reason}")
    except Exception:
        pass


def ask_llm(prompt, system=None, role="general", http_post=None,
            temperature=None):
    """Ask the LLM, or return None so the caller uses SmartLocal.

    Receives: prompt text, optional system text, role
    ("reasoning" for roadmaps/plans, "general" for everyday chat),
    and an optional temperature override (else the role default:
    general 0.5, reasoning 0.4).
    Returns: reply text, or None when no provider is set or all fail.
    Never raises.
    """
    text, _, _, _ = ask_llm_with_source(prompt, system=system, role=role,
                                        http_post=http_post,
                                        temperature=temperature)
    return text


def _trace_llm_call(ok):
    """Best-effort LangSmith trace for an LLM call. Never raises.

    When LANGSMITH_API_KEY is set, one run is posted to LangSmith.
    When it is not set, nothing happens here (AgentLog is written by
    the caller). Tracing never breaks the reply.
    """
    key = os.environ.get("LANGSMITH_API_KEY")
    if not key:
        return
    try:
        payload = {
            "name": "hunar-llm-call",
            "run_type": "llm",
            "inputs": {"ok": ok},
            "trace_id": os.urandom(16).hex(),
            "dotted_order": "1",
        }
        headers = {"Content-Type": "application/json", "x-api-key": key}
        _post_json("https://api.smith.langchain.com/runs", payload, headers)
    except Exception:
        pass


def _post_multipart(url, headers, fields, file_field, filename, file_bytes,
                    content_type):
    """POST multipart/form-data (for Whisper speech-to-text endpoints)."""
    boundary = f"----HunarBoundary{uuid.uuid4().hex}"
    body = bytearray()
    for k, v in (fields or {}).items():
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
        )
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
    )
    body.extend(file_bytes)
    body.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    req_headers = dict(headers or {})
    req_headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req_headers.setdefault(
        "User-Agent",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    )
    req = urllib.request.Request(url, data=bytes(body), headers=req_headers)
    with urllib.request.urlopen(req, timeout=35) as resp:
        return json.loads(resp.read().decode("utf-8"))


def transcribe_audio(audio_bytes, filename="voice.webm",
                     mime_type="audio/webm", http_post=None):
    """Transcribe recorded audio bytes using an active Gemini, Groq, or OpenAI key.

    Returns clean transcribed text or None on failure / offline. Never raises.
    """
    if not audio_bytes:
        return None
    attempts = _db_configs("general") + _env_configs()
    if not attempts:
        return None

    clean_mime = (mime_type or "audio/webm").split(";")[0].strip() or "audio/webm"
    b64_audio = base64.b64encode(audio_bytes).decode("ascii")
    prompt = (
        "Transcribe the spoken audio accurately into plain text in the speaker's "
        "language (English, Urdu, or Roman Urdu). Return ONLY the transcribed text "
        "with no quotes, labels, or extra commentary."
    )

    for config in attempts:
        provider = getattr(config, "provider", None)
        key = config.get_api_key() if hasattr(config, "get_api_key") else ""
        if not key:
            continue
        try:
            if provider == "gemini":
                model = (
                    config.model_for("general")
                    if hasattr(config, "model_for") else ""
                ) or "gemini-2.5-flash"
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent"
                )
                payload = {
                    "contents": [{
                        "parts": [
                            {"text": prompt},
                            {"inlineData": {"mimeType": clean_mime, "data": b64_audio}},
                        ]
                    }],
                    "generationConfig": {"temperature": 0.1},
                }
                result = _post_json(
                    url, payload,
                    {"Content-Type": "application/json", "x-goog-api-key": key},
                    http_post=http_post,
                )
                parts = result["candidates"][0]["content"]["parts"]
                text = " ".join(
                    p.get("text", "").strip()
                    for p in parts if isinstance(p, dict) and p.get("text") and not p.get("thought")
                ).strip()
                if text:
                    return text
            elif provider in ("groq", "openai"):
                endpoint = (
                    "https://api.groq.com/openai/v1/audio/transcriptions"
                    if provider == "groq"
                    else "https://api.openai.com/v1/audio/transcriptions"
                )
                whisper_model = "whisper-large-v3-turbo" if provider == "groq" else "whisper-1"
                if http_post is not None:
                    result = http_post(
                        endpoint,
                        {"model": whisper_model, "audio_b64": b64_audio},
                        {"Authorization": f"Bearer {key}"},
                    )
                else:
                    result = _post_multipart(
                        endpoint,
                        {"Authorization": f"Bearer {key}"},
                        {"model": whisper_model},
                        "file",
                        filename or "voice.webm",
                        audio_bytes,
                        clean_mime,
                    )
                text = str((result or {}).get("text") or "").strip()
                if text:
                    return text
        except Exception:
            continue
    return None


# Friendly alias used by the report service.
call_llm = ask_llm
