"""Optional llama-server client with safe fallback.

If HUNAR_LM_SERVER_URL is not set, or the server is down, callers use
the proven HunarML v1 path. The app never breaks because the model
server is unavailable.
"""
import os

from tools.postprocess import clean_model_text


def llama_reply(prompt, verified=None):
    base_url = os.environ.get("HUNAR_LM_SERVER_URL", "").strip()
    if not base_url:
        return None
    try:
        from hunar_lm.serve.client import LlamaServerClient, ModelUnavailable
    except Exception:
        return None
    try:
        text = LlamaServerClient(base_url=base_url, timeout=10).complete(prompt, max_tokens=220)
    except Exception:
        return None
    cleaned = clean_model_text(text, verified or {})
    return cleaned or None
