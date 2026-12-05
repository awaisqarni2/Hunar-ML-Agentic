"""Local & Kaggle-tunnel Qwen/llama-server client with safe fallback.

If HUNAR_QWEN_BASE_URL (or HUNAR_LM_SERVER_URL) is not set, or the server
is unreachable, callers fall back safely to the proven HunarML v1 path.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from tools.postprocess import clean_model_text

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def qwen_base_url() -> str:
    """Return configured Hunar-Qwen server URL (or legacy HUNAR_LM_SERVER_URL)."""
    return (
        os.environ.get("HUNAR_QWEN_BASE_URL", "").strip()
        or os.environ.get("HUNAR_LM_SERVER_URL", "").strip()
    )


def qwen_model_name() -> str:
    return os.environ.get("HUNAR_QWEN_MODEL", "hunar-qwen-3b").strip() or "hunar-qwen-3b"


def qwen_chat(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.25,
    max_tokens: int = 768,
    verified: dict[str, Any] | None = None,
    timeout: int = 25,
) -> dict[str, Any] | None:
    """Call fine-tuned Hunar-Qwen over HTTP; return None if unavailable."""
    base_url = qwen_base_url()
    if not base_url:
        return None
    try:
        from hunar_lm.serve.qwen_client import HunarQwenClient
    except Exception:
        return None
    try:
        client = HunarQwenClient(base_url=base_url, model=qwen_model_name(), timeout=timeout)
        result = client.chat(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except Exception:
        return None
    if result.get("text"):
        result["text"] = clean_model_text(result["text"], verified or {})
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
