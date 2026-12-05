"""Local HunarML wrapper with the old LLM interface.

Hunar-ML-Agentic keeps the same function names the agents already call
(``ask_llm``, ``ask_llm_with_source``, ``ask_llm_with_tools``), but the
implementation is local: HunarML intent classification, retrieval over
stored evidence, and small domain generators. No external LLM provider
is called, no API key is needed, and no model/provider name is shown to
users. Provider/model values returned here are for admin logs only.

Legacy provider configs may still exist in the database from the old
Hunar copy. They are treated only as routing labels for compatibility;
``call_provider`` never sends their keys anywhere.
"""

import io
import json
import os
import threading
import time
import urllib.error

from hunar_ml.generator import LABEL, MODEL_ID, PROVIDER_ID, choose_tool_calls, generate_with_source

AGENT_TEMPERATURES = {"supervisor": 0.5, "roadmap": 0.4, "tracker": 0.3}
_ROLE_TEMPERATURES = {"general": 0.5, "reasoning": 0.4}
_TOOL_CALL_TEMPERATURE = 0.3
_TIMEOUT_SECONDS = 45
_REASONING_TIMEOUT_SECONDS = 120
_TIMEOUT_TLS = threading.local()
_LAST_LLM_ERROR = None
_LLM_ERROR_STAMP = 0
_LOCK = threading.Lock()
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


class ProviderError(Exception):
    """Compatibility error type for older provider-era callers/tests."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


class _LocalConfig:
    provider = PROVIDER_ID
    label = LABEL
    id = None

    def model_for(self, role):
        return MODEL_ID

    def get_api_key(self):
        return ""


class _EnvConfig(_LocalConfig):
    def __init__(self, provider):
        self.provider = provider
        self.label = "Env"


def _db_configs(role):
    """Return legacy active configs as routing labels only."""
    try:
        from llm_providers.services import ordered_configs

        return list(ordered_configs(role))
    except Exception:
        return []


def _env_configs():
    """Return a legacy env routing label when an old env key exists."""
    if os.environ.get("GEMINI_API_KEY"):
        return [_EnvConfig("gemini")]
    if os.environ.get("GROQ_API_KEY"):
        return [_EnvConfig("groq")]
    if os.environ.get("OPENAI_API_KEY"):
        return [_EnvConfig("openai")]
    return []


def _auto_failover_on():
    return True


def _count_usage(config):
    try:
        if config is not None and hasattr(config, "usage_count"):
            config.usage_count = int(config.usage_count or 0) + 1
            config.save(update_fields=["usage_count"])
    except Exception:
        return None


def _log_failover(config, error):
    try:
        from chat.models import AgentLog

        AgentLog.objects.create(
            agent="llm-router",
            event_type="failover",
            detail=f"{getattr(config, 'label', 'local')} failed: {getattr(error, 'kind', 'error')}",
        )
    except Exception:
        return None


def _error_kind(status, body):
    text = str(body or "").lower()
    if status == 429:
        return "rate_limit"
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "not_found"
    if status == 400:
        if "api key" in text or "invalid key" in text or "key not valid" in text:
            return "auth"
        return "bad_request"
    if status and status >= 500:
        return "overload"
    return "network"


def _post_json(url, payload, headers, http_post=None):
    """Compatibility helper for tests; runtime code does not use it.

    A fake ``http_post`` may be supplied by tests. Without one, this
    raises instead of making a network call, because external provider
    calls are disabled in this build.
    """
    clean_headers = dict(headers or {})
    clean_headers.setdefault("User-Agent", _BROWSER_USER_AGENT)
    clean_headers.setdefault("Content-Type", "application/json")
    if http_post is None:
        raise ProviderError("network", "External provider calls are disabled in Hunar-ML-Agentic.")
    try:
        return http_post(url, payload, clean_headers)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="ignore")
        except Exception:
            body = ""
        raise ProviderError(_error_kind(exc.code, body), f"HTTP {exc.code}: {body[:200]}") from exc
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError("network", str(exc)[:200]) from exc


def _openai_chat(url, key, model, prompt, system, temperature=0.5, http_post=None):
    """Compatibility shim: answer locally instead of calling a provider."""
    _TIMEOUT_TLS.timeout = _TIMEOUT_SECONDS
    if http_post is not None:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system or ""},
                {"role": "user", "content": prompt or ""},
            ],
            "temperature": temperature,
        }
        data = http_post(url, payload, {"Authorization": "Bearer local"})
        try:
            return data["choices"][0]["message"]["content"]
        except Exception:
            return None
    text, _provider, _model, _label = generate_with_source(
        prompt, system=system, role="general", temperature=temperature
    )
    return text


def llm_available():
    """Return True because the local HunarML component is always available."""
    return True


def llm_error_stamp():
    """Return the local failure stamp (kept for chat failure detection)."""
    return _LLM_ERROR_STAMP


def last_llm_error():
    """Return the last local generation error, if any."""
    return _LAST_LLM_ERROR


def _note_llm_failure(config, error, role="general"):
    global _LAST_LLM_ERROR, _LLM_ERROR_STAMP
    provider = getattr(config, "provider", PROVIDER_ID) or PROVIDER_ID
    try:
        model = config.model_for(role) if config is not None else MODEL_ID
    except Exception:
        model = MODEL_ID
    with _LOCK:
        _LAST_LLM_ERROR = {
            "kind": getattr(error, "kind", "local"),
            "message": str(getattr(error, "message", error))[:200],
            "provider": provider,
            "model": model or MODEL_ID,
            "role": role,
        }
        _LLM_ERROR_STAMP += 1
    try:
        from chat.models import AgentLog

        AgentLog.objects.create(
            agent="llm-router",
            event_type="failed",
            detail=f"{provider} {model or MODEL_ID} {getattr(error, 'kind', 'error')}: {str(getattr(error, 'message', error))[:160]}",
        )
    except Exception:
        pass


def infer_provider_for_model(model_id):
    """Map any old model id to the local provider for compatibility."""
    return PROVIDER_ID if str(model_id or "").strip() else None


def list_available_models():
    """Return local model metadata for admin/chat model pickers."""
    return [
        {
            "id": MODEL_ID,
            "name": "HunarML General",
            "short_name": "HunarML",
            "provider": PROVIDER_ID,
            "provider_name": "HunarML",
            "category": "Local ML",
            "best_for": "general",
            "description": "Local Hunar-domain ML for everyday chat and classification.",
        },
        {
            "id": "hunar-ml-reasoning-v1",
            "name": "HunarML Reasoning",
            "short_name": "HunarML Reasoning",
            "provider": PROVIDER_ID,
            "provider_name": "HunarML",
            "category": "Local ML",
            "best_for": "reasoning",
            "description": "Local Hunar-domain ML for roadmap reasoning and structured planning support.",
        },
        {
            "id": "hunar-ml-tracker-v1",
            "name": "HunarML Tracker",
            "short_name": "HunarML Tracker",
            "provider": PROVIDER_ID,
            "provider_name": "HunarML",
            "category": "Local ML",
            "best_for": "both",
            "description": "Local Hunar-domain ML for progress and task coaching support.",
        },
        {
            "id": "hunar-qwen-3b-ft",
            "name": "Hunar-Qwen2.5-3B (Fine-Tuned)",
            "short_name": "Hunar-Qwen",
            "provider": "hunar_qwen",
            "provider_name": "Hunar-Qwen",
            "category": "Self-Hosted Fine-Tuned LLM",
            "best_for": "both",
            "description": "QLoRA fine-tuned Qwen2.5-3B model with Hybrid RAG, tool calling, and English/Roman Urdu coaching.",
        },
    ]


def call_provider(config, prompt, system=None, role="general", temperature=None, http_post=None, model_override=None, thinking_level=None):
    """Answer through HunarML while keeping the old provider-call shape."""
    _TIMEOUT_TLS.timeout = _REASONING_TIMEOUT_SECONDS if role == "reasoning" else _TIMEOUT_SECONDS
    text, _provider, _model, _label = generate_with_source(
        prompt, system=system, role=role, temperature=temperature
    )
    if not text:
        raise ProviderError("local", "HunarML returned no text for this prompt.")
    return text


def call_provider_with_tools(config, prompt, system, tools, role="general", http_post=None):
    """Return local/Hunar-Qwen text and tool calls in the provider-tool shape."""
    return None, choose_tool_calls(prompt, tools, system=system)


def ask_llm_with_tools(prompt, system=None, tools=None, role="general", http_post=None):
    """Ask Hunar-Qwen / HunarML with tools. Returns (text, calls)."""
    if not prompt or not tools:
        return None, []
    return None, choose_tool_calls(prompt, tools, system=system)


def ask_llm_with_source(prompt, system=None, role="general", http_post=None,
                        fast=False, temperature=None,
                        model_override=None, thinking_level=None):
    """Ask HunarML. Returns (text, provider, model, label)."""
    global _LAST_LLM_ERROR
    if not prompt:
        return None, None, None, None
    attempts = _db_configs(role) + _env_configs() or [_LocalConfig()]
    last_error = None
    last_config = attempts[-1]
    for index, config in enumerate(attempts):
        retried = False
        while True:
            try:
                kwargs = {"system": system, "role": role, "http_post": http_post}
                if temperature is not None:
                    kwargs["temperature"] = temperature
                if model_override:
                    kwargs["model_override"] = model_override
                if thinking_level:
                    kwargs["thinking_level"] = thinking_level
                text = call_provider(config, prompt, **kwargs)
            except TypeError:
                try:
                    text = call_provider(config, prompt, system=system, role=role, http_post=http_post)
                except ProviderError as exc:
                    last_error = exc
                    last_config = config
                    break
            except ProviderError as exc:
                last_error = exc
                last_config = config
                if (exc.kind in ("rate_limit", "timeout")
                        and index == len(attempts) - 1 and not retried and not fast):
                    retried = True
                    time.sleep(2)
                    continue
                break
            except Exception as exc:
                last_error = ProviderError("network", str(exc)[:200])
                last_config = config
                break
            if text:
                _LAST_LLM_ERROR = None
                _count_usage(config)
                provider = getattr(config, "provider", PROVIDER_ID) or PROVIDER_ID
                try:
                    model = config.model_for(role) or MODEL_ID
                except Exception:
                    model = MODEL_ID
                label = getattr(config, "label", LABEL) or LABEL
                return text, provider, model, label
            break
        if last_error is not None and index < len(attempts) - 1:
            _log_failover(config, last_error)
        if fast or not _auto_failover_on():
            break
    if last_error is not None:
        _note_llm_failure(last_config, last_error, role=role)
    return None, None, None, None


def ask_llm(prompt, system=None, role="general", http_post=None, temperature=None):
    """Ask HunarML and return only the reply text."""
    text, _provider, _model, _label = ask_llm_with_source(
        prompt, system=system, role=role, http_post=http_post, temperature=temperature
    )
    return text


def transcribe_audio(audio_bytes, filename="voice.webm", mime_type="audio/webm", http_post=None):
    """Return None: speech transcription is not part of the ML v1 runtime."""
    return None


call_llm = ask_llm
