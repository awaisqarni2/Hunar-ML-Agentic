"""Local & Kaggle-tunnel Qwen/llama-server client with safe fallback.

If HUNAR_QWEN_BASE_URL (or HUNAR_LM_SERVER_URL) is not set, or the server
is unreachable, callers fall back safely to the proven HunarML v1 path.
"""

from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from tools.postprocess import clean_model_text

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _default_qwen_timeout() -> int:
    raw = os.environ.get("HUNAR_QWEN_TIMEOUT", "45").strip()
    try:
        return max(5, int(raw))
    except (TypeError, ValueError):
        return 45


def qwen_base_url() -> str:
    """Return configured Hunar-Qwen server URL (or legacy HUNAR_LM_SERVER_URL)."""
    return (
        os.environ.get("HUNAR_QWEN_BASE_URL", "").strip()
        or os.environ.get("HUNAR_LM_SERVER_URL", "").strip()
    )


def qwen_model_name() -> str:
    return os.environ.get("HUNAR_QWEN_MODEL", "hunar-qwen3-4b").strip() or "hunar-qwen3-4b"


_HEALTH_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HEALTH_TTL_SECONDS = 20.0


def clear_qwen_health_cache() -> None:
    """Reset the cached Qwen health status (used by tests and reconnect flows)."""
    _HEALTH_CACHE.clear()


def mark_qwen_unreachable(base_url: str | None = None) -> None:
    """Cache an unreachable state for _HEALTH_TTL_SECONDS so follow-up calls fail fast."""
    target = (base_url or qwen_base_url()).strip()
    if not target:
        return
    parsed = urlparse(target)
    host = (parsed.hostname or "").lower()
    mode = (
        "kaggle_tunnel"
        if ("trycloudflare.com" in host or "ngrok" in host)
        else ("local_ollama" if host in {"localhost", "127.0.0.1", "0.0.0.0"} else "custom_server")
    )
    _HEALTH_CACHE[target] = (
        time.monotonic(),
        {
            "configured": True,
            "reachable": False,
            "mode": mode,
            "model": qwen_model_name(),
            "host": host or None,
            "latency_ms": None,
            "active_engine": "Hunar offline (Qwen unreachable)",
        },
    )


def qwen_health_status(timeout: float = 6.0, use_cache: bool = True) -> dict[str, Any]:
    """Inspect configured Hunar-Qwen endpoint and probe reachability safely."""
    base_url = qwen_base_url()
    model = qwen_model_name()
    if not base_url:
        return {
            "configured": False,
            "reachable": False,
            "mode": "fallback",
            "model": model,
            "host": None,
            "latency_ms": None,
            "active_engine": "Local HunarML + Hybrid RAG",
        }

    now = time.monotonic()
    if use_cache and base_url in _HEALTH_CACHE:
        cached_at, cached_payload = _HEALTH_CACHE[base_url]
        if (now - cached_at) < _HEALTH_TTL_SECONDS and cached_payload.get("model") == model:
            return dict(cached_payload)

    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if "trycloudflare.com" in host or "ngrok" in host:
        mode = "kaggle_tunnel"
        label = f"{model} (Kaggle GPU)"
    elif host in {"localhost", "127.0.0.1", "0.0.0.0"}:
        mode = "local_ollama"
        label = f"{model} (Local Server)"
    else:
        mode = "custom_server"
        label = f"{model} (Remote Server)"

    root = base_url.rstrip("/")
    reachable = False
    latency_ms: int | None = None
    for suffix in ("/health", "/v1/models"):
        probe_url = f"{root}{suffix}"
        start = time.monotonic()
        try:
            req = urllib.request.Request(
                probe_url,
                headers={"User-Agent": "HunarBackend/1.0"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= getattr(resp, "status", 200) < 400:
                    reachable = True
                    latency_ms = int(round((time.monotonic() - start) * 1000))
                    break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            break
        except Exception:
            break

    payload = {
        "configured": True,
        "reachable": reachable,
        "mode": mode,
        "model": model,
        "host": host or None,
        "latency_ms": latency_ms,
        "active_engine": label if reachable else "Local HunarML + Hybrid RAG (Qwen offline)",
    }
    _HEALTH_CACHE[base_url] = (time.monotonic(), dict(payload))
    return payload


def qwen_chat(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.25,
    max_tokens: int = 768,
    verified: dict[str, Any] | None = None,
    timeout: int | None = None,
) -> dict[str, Any] | None:
    """Call fine-tuned Hunar-Qwen over HTTP; return None if unavailable."""
    base_url = qwen_base_url()
    if not base_url:
        return None
    try:
        from hunar_lm.serve.qwen_client import HunarQwenClient
    except Exception:
        return None
    effective_timeout = _default_qwen_timeout() if timeout is None else max(5, int(timeout))
    try:
        client = HunarQwenClient(base_url=base_url, model=qwen_model_name(), timeout=effective_timeout)
        result = client.chat(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except Exception:
        return None
    if result.get("text") and verified is not None:
        result["text"] = clean_model_text(result["text"], verified)
    return result


def qwen_reply(
    prompt: str,
    *,
    system: str | None = None,
    role: str = "general",
    temperature: float | None = None,
    verified: dict[str, Any] | None = None,
) -> str | None:
    """Single-turn text completion wrapper for Hunar-Qwen."""
    if not qwen_base_url() or not prompt:
        return None
    temp = 0.2 if temperature is None else float(temperature)
    if role == "reasoning" and temperature is None:
        temp = 0.15
    messages: list[dict[str, Any]] = []
    if system:
        messages.append({"role": "system", "content": str(system)})
    messages.append({"role": "user", "content": str(prompt)})
    resp = qwen_chat(messages, temperature=temp, verified=verified)
    if not resp:
        return None
    return resp.get("text") or None


def llama_reply(prompt, verified=None):
    """Legacy llama-server completion helper kept for compatibility."""
    base_url = os.environ.get("HUNAR_LM_SERVER_URL", "").strip()
    if not base_url:
        return None
    try:
        from hunar_lm.serve.client import LlamaServerClient
    except Exception:
        return None
    try:
        text = LlamaServerClient(base_url=base_url, timeout=10).complete(prompt, max_tokens=220)
    except Exception:
        return None
    cleaned = clean_model_text(text, verified or {})
    return cleaned or None
