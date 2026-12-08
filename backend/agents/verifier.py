"""Post-model Python verification layer with error-guided retries (max 2) and safe fallbacks."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any, Callable

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from hunar_lm.data.gate5_validators import (
    URL_RE,
    extract_chunk_ids,
    extract_placeholders,
    strip_think_blocks,
    validate_module_overview,
    validate_module_topics,
    validate_outline_brief,
    validate_placeholder_integrity,
    validate_topic_mcq,
    validate_topic_teach,
)

HONEST_UNRELIABLE_FALLBACK = (
    "I don't have reliable information in the retrieved context; connect to the internet for a better answer."
)


def _extract_json_dict(text: str) -> dict[str, Any] | None:
    raw = strip_think_blocks(text)
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except Exception:
        s, e = raw.find("{"), raw.rfind("}")
        if s != -1 and e > s:
            try:
                obj = json.loads(raw[s : e + 1])
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def verify_model_output(
    task_type: str,
    raw_text: str,
    *,
    context_text: str = "",
    allowed_urls: set[str] | None = None,
    chunk_ids: set[str] | None = None,
    placeholders: set[str] | None = None,
    expected_est_hours: float | None = None,
    is_offline: bool = False,
) -> dict[str, Any]:
    """Validate schema, URLs, placeholders, chunk citations, topic order, and MCQ grounding."""
    cleaned = strip_think_blocks(raw_text)
    cids = set(chunk_ids) if chunk_ids is not None else extract_chunk_ids(context_text)
    ph = set(placeholders) if placeholders is not None else extract_placeholders(context_text)
    urls_allowed = {u.rstrip(".,;:") for u in (allowed_urls or set())}
    urls_allowed.update(u.rstrip(".,;:") for u in URL_RE.findall(context_text or ""))

    errors: list[str] = []

    # Check raw URLs (must not emit any URL outside context/tool results)
    found_urls = {u.rstrip(".,;:") for u in URL_RE.findall(cleaned)}
    bad_urls = sorted(found_urls - urls_allowed)
    if bad_urls:
        errors.append(f"Disallowed URLs not in tool results: {bad_urls[:3]}")

    # Check placeholders against retrieved context
    errors.extend(validate_placeholder_integrity(cleaned, context_text, forbid_raw_urls=False))

    parsed: dict[str, Any] | None = None
    if task_type == "outline_brief":
        parsed = _extract_json_dict(cleaned)
        errors.extend(validate_outline_brief(parsed, context_text))
    elif task_type == "module_overview":
        parsed = _extract_json_dict(cleaned)
        errors.extend(validate_module_overview(parsed, cids, context_text))
    elif task_type == "module_topics":
        parsed = _extract_json_dict(cleaned)
        errors.extend(
            validate_module_topics(
                parsed,
                cids,
                ph,
                expected_est_hours=expected_est_hours,
                context_text=context_text,
            )
        )
    elif task_type == "topic_teach":
        errors.extend(validate_topic_teach(cleaned, ph, is_offline=is_offline, context_text=context_text))
    elif task_type == "topic_mcq":
        parsed = _extract_json_dict(cleaned)
        errors.extend(validate_topic_mcq(parsed, context_text, cids))
    elif task_type == "general_qa":
        if not cleaned.strip():
            errors.append("Empty general_qa answer")
        elif cids and "[ctx:" not in cleaned.lower() and "don't have reliable" not in cleaned.lower():
            errors.append("general_qa answer must cite at least one [ctx:<id>] chunk or abstain honestly")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "cleaned_text": cleaned,
        "parsed": parsed,
    }


def run_verified_generation(
    task_type: str,
    generate_fn: Callable[[list[dict[str, Any]]], str],
    base_messages: list[dict[str, Any]],
    *,
    max_retries: int = 2,
    fallback_fn: Callable[[list[str]], dict[str, Any]] | None = None,
    context_text: str = "",
    allowed_urls: set[str] | None = None,
    chunk_ids: set[str] | None = None,
    placeholders: set[str] | None = None,
    expected_est_hours: float | None = None,
    is_offline: bool = False,
) -> dict[str, Any]:
    """Run model generation + verification; retry up to `max_retries` with validator errors, else fallback."""
    messages = [dict(m) for m in (base_messages or [])]
    attempts = 0
    last_check: dict[str, Any] = {"ok": False, "errors": ["not_run"], "cleaned_text": "", "parsed": None}

    for attempt in range(max_retries + 1):
        attempts = attempt + 1
        raw = generate_fn(messages)
        last_check = verify_model_output(
            task_type,
            raw,
            context_text=context_text,
            allowed_urls=allowed_urls,
            chunk_ids=chunk_ids,
            placeholders=placeholders,
            expected_est_hours=expected_est_hours,
            is_offline=is_offline,
        )
        if last_check["ok"]:
            return {
                "ok": True,
                "used_fallback": False,
                "source": "model",
                "attempts": attempts,
                "errors": [],
                "cleaned_text": last_check["cleaned_text"],
                "parsed": last_check["parsed"],
            }
        if attempt < max_retries:
            err_blob = "; ".join(last_check["errors"][:5])
            messages.append({"role": "assistant", "content": last_check["cleaned_text"]})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Your previous output failed verification: {err_blob}. "
                        "Fix all listed errors strictly using only the provided [ctx:...] chunks and placeholders, and return valid output now."
                    ),
                }
            )

    if fallback_fn is not None:
        fb = fallback_fn(last_check["errors"])
        return {
            "ok": True,
            "used_fallback": True,
            "source": str(fb.get("source") or "stored template"),
            "attempts": attempts,
            "errors": last_check["errors"],
            "cleaned_text": str(fb.get("cleaned_text") or ""),
            "parsed": fb.get("parsed"),
        }

    return {
        "ok": False,
        "used_fallback": True,
        "source": "abstain",
        "attempts": attempts,
        "errors": last_check["errors"],
        "cleaned_text": HONEST_UNRELIABLE_FALLBACK,
        "parsed": None,
    }
