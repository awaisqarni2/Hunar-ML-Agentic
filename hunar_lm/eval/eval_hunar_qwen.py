"""Objective evaluation harness for Base Qwen vs. Fine-Tuned Hunar-Qwen.

Scores an OpenAI-compatible endpoint (Kaggle tunnel, vLLM, Ollama, or llama-server)
on `hunar_lm/data/qwen_sft_test.jsonl` across 6 FYP viva metrics:
1. tool_call_accuracy
2. json_schema_validity
3. zero_hallucinated_url_rate
4. profile_personalization_rate
5. mastery_adaptation_rate
6. roman_urdu_match_rate
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from hunar_lm.data.build_qwen_dataset import TOOL_ALLOWED_ARGS
from hunar_lm.data.gate5_validators import (
    THINK_TAG_RE,
    extract_chunk_ids,
    extract_placeholders,
    validate_module_overview,
    validate_module_topics,
    validate_outline_brief,
    validate_placeholder_integrity,
    validate_topic_mcq,
    validate_topic_teach,
)

LANG_ROMAN_URDU = os.environ.get("LANG_ROMAN_URDU", "false").strip().lower() in {"1", "true", "yes"}

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEST_FILE = ROOT / "hunar_lm" / "data" / "qwen_sft_test.jsonl"

URL_RE = re.compile(r"https?://[^\s)\]}\"'>,;]+")
TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
ROMAN_URDU_MARKERS = {
    "aap", "ap", "ke", "ka", "ki", "ko", "mein", "me", "se", "aur", "hai",
    "hain", "karein", "karo", "seekhein", "seekho", "pehle", "phir", "agla",
    "kyunke", "madad", "samjhein", "samjho", "zaroori", "behtar", "taraf",
    "abhi", "waqt", "rozana", "hisab", "nahi", "masla", "mukammal", "tayyar",
}


def _extract_json_object(text: str) -> dict[str, Any] | None:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(raw[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def score_prediction(sample: dict[str, Any], pred_text: str) -> dict[str, Any]:
    """Score a single model response against the sample's ground truth & task rules."""
    task = sample.get("task_type", "")
    msgs = sample.get("messages") or []
    ref_assistant = ""
    context_urls: set[str] = set()
    user_blob = ""
    for m in msgs:
        role = m.get("role")
        content = str(m.get("content") or "")
        if role in {"system", "user", "tool"}:
            context_urls.update(u.rstrip(".,;:") for u in URL_RE.findall(content))
            if role == "user":
                user_blob += "\n" + content
        elif role == "assistant":
            ref_assistant = content

    pred_urls = {u.rstrip(".,;:") for u in URL_RE.findall(pred_text or "")}
    zero_hallucinated_url = len(pred_urls - context_urls) == 0
    think_tag_free = not bool(THINK_TAG_RE.search(pred_text or ""))

    result: dict[str, Any] = {
        "task_type": task,
        "zero_hallucinated_url": zero_hallucinated_url,
        "think_tag_free": think_tag_free,
    }

    ref_tcs = TOOL_CALL_RE.findall(ref_assistant)
    if ref_tcs:
        try:
            ref_name = json.loads(ref_tcs[0]).get("name")
        except Exception:
            ref_name = None
        pred_tcs = TOOL_CALL_RE.findall(pred_text or "")
        tc_ok = False
        if pred_tcs:
            try:
                pred_obj = json.loads(pred_tcs[0])
                p_name = pred_obj.get("name")
                p_args = pred_obj.get("arguments")
                allowed = TOOL_ALLOWED_ARGS.get(p_name)
                args_ok = isinstance(p_args, dict) and (allowed is None or set(p_args.keys()).issubset(allowed))
                tc_ok = p_name == ref_name and args_ok
            except Exception:
                tc_ok = False
        result["tool_call_ok"] = tc_ok

    if task in {"roadmap_blueprint", "topic_workspace"}:
        parsed = _extract_json_object(pred_text)
        required = (
            ("career_goal", "roadmap_title", "skipped_skills", "phases")
            if task == "roadmap_blueprint"
            else ("topic_title", "learning_objectives", "explanation", "activities")
        )
        schema_ok = bool(parsed and all(k in parsed for k in required))
        result["json_schema_ok"] = schema_ok
        if task == "roadmap_blueprint":
            known_match = re.search(r"KnownSkills=(\[[^\]]*\])", user_blob)
            known_list: list[str] = []
            if known_match:
                try:
                    known_list = json.loads(known_match.group(1))
                except Exception:
                    known_list = []
            if schema_ok and parsed and known_list:
                skipped_blob = json.dumps(parsed.get("skipped_skills") or [], ensure_ascii=False).lower()
                phases_titles = [
                    str(m.get("title") or "").lower()
                    for p in (parsed.get("phases") or [])
                    for m in (p.get("modules") or [])
                    if isinstance(m, dict)
                ]
                ok_personal = all(
                    (k.lower() in skipped_blob or k.lower() not in phases_titles)
                    for k in known_list
                )
            else:
                ok_personal = False
            result["personalization_ok"] = ok_personal
            total_topics = sum(
                len(m.get("topics") or [])
                for p in (parsed.get("phases") or [])
                for m in (p.get("modules") or [])
                if isinstance(m, dict)
            ) if (schema_ok and parsed) else 0
            result["roadmap_complete_ok"] = bool(
                schema_ok and parsed and len(parsed.get("phases") or []) >= 3 and total_topics >= 6
            )
            all_mods = [
                m
                for p in ((parsed or {}).get("phases") or [])
                for m in (p.get("modules") or [])
                if isinstance(m, dict)
            ]
            result["roadmap_detail_ok"] = bool(
                schema_ok
                and all_mods
                and all(
                    str(m.get("how_to_learn") or "").strip()
                    and all(
                        isinstance(t, dict)
                        and str(t.get("title") or "").strip()
                        and str(t.get("details") or "").strip()
                        for t in (m.get("topics") or [])
                    )
                    for m in all_mods
                )
            )

    if task == "progress_mastery" and ("< 70" in user_blob or any(s in user_blob for s in ("QuizScore=35%", "QuizScore=48%", "QuizScore=54%", "QuizScore=58%", "QuizScore=62%", "QuizScore=65%"))):
        lowered = (pred_text or "").lower()
        result["mastery_adapt_ok"] = any(
            kw in lowered for kw in ("needs review", "revisit", "revise", "retake", "below the 70%", "practice")
        )

    # Gate 5 / Addendum 3 task scorers
    prompt_chunk_ids = extract_chunk_ids(user_blob)
    prompt_placeholders = extract_placeholders(user_blob)
    if task == "outline_brief":
        parsed = _extract_json_object(pred_text)
        g5_errs = validate_outline_brief(parsed, user_blob)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["placeholder_ok"] = not validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
    elif task == "module_overview":
        parsed = _extract_json_object(pred_text)
        g5_errs = validate_module_overview(parsed, prompt_chunk_ids, user_blob)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["placeholder_ok"] = not validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
    elif task == "module_topics":
        parsed = _extract_json_object(pred_text)
        exp_h = (sample.get("meta") or {}).get("expected_est_hours")
        g5_errs = validate_module_topics(
            parsed, prompt_chunk_ids, prompt_placeholders, expected_est_hours=exp_h, context_text=user_blob
        )
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["placeholder_ok"] = not validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
    elif task == "topic_teach":
        is_off = bool((sample.get("meta") or {}).get("is_offline"))
        g5_errs = validate_topic_teach(pred_text, prompt_placeholders, is_offline=is_off, context_text=user_blob)
        result["teach_ok"] = len(g5_errs) == 0
        result["placeholder_ok"] = not validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
    elif task == "topic_mcq":
        parsed = _extract_json_object(pred_text)
        g5_errs = validate_topic_mcq(parsed, user_blob, prompt_chunk_ids)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["mcq_ok"] = len(g5_errs) == 0
    elif task in {"topic_reexplain", "tool_sequence", "coaching_chat"}:
        tool_blob = "\n".join(str(m.get("content") or "") for m in msgs if m.get("role") == "tool")
        result["placeholder_ok"] = not validate_placeholder_integrity(
            pred_text, user_blob + "\n" + tool_blob, forbid_raw_urls=True
        )

    if sample.get("language") == "ur_rom" and not ref_tcs:
        words = set(re.findall(r"[a-zA-Z]+", (pred_text or "").lower()))
        result["roman_urdu_ok"] = len(words & ROMAN_URDU_MARKERS) >= 2

    return result


def evaluate_predictions(
    samples: list[dict[str, Any]],
    predict_fn: Callable[[list[dict[str, Any]]], tuple[str, float, int]],
    *,
    include_roman_urdu: bool | None = None,
) -> dict[str, Any]:
    """Run predict_fn(prompt_messages) -> (text, latency_sec, approx_tokens) and aggregate."""
    enable_ur = LANG_ROMAN_URDU if include_roman_urdu is None else bool(include_roman_urdu)
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    total_tokens = 0
    total_time = 0.0

    for sample in samples:
        msgs = sample.get("messages") or []
        prompt_msgs: list[dict[str, Any]] = []
        for m in msgs:
            if m.get("role") == "assistant":
                break
            prompt_msgs.append(m)
        if not prompt_msgs:
            continue
        pred_text, latency, n_toks = predict_fn(prompt_msgs)
        latencies.append(latency)
        total_tokens += max(0, n_toks)
        total_time += max(1e-6, latency)
        rows.append(score_prediction(sample, pred_text))

    def _rate(key: str) -> float | None:
        vals = [r[key] for r in rows if key in r]
        return round(sum(1 for v in vals if v) / len(vals), 4) if vals else None

    report: dict[str, Any] = {
        "evaluated_samples": len(rows),
        "tool_call_accuracy": _rate("tool_call_ok"),
        "json_schema_validity": _rate("json_schema_ok"),
        "zero_hallucinated_url_rate": _rate("zero_hallucinated_url"),
        "think_tag_free_rate": _rate("think_tag_free"),
        "placeholder_integrity_rate": _rate("placeholder_ok"),
        "teach_lesson_rate": _rate("teach_ok"),
        "mcq_validity_rate": _rate("mcq_ok"),
        "profile_personalization_rate": _rate("personalization_ok"),
        "roadmap_completeness_rate": _rate("roadmap_complete_ok"),
        "roadmap_detail_rate": _rate("roadmap_detail_ok"),
        "mastery_adaptation_rate": _rate("mastery_adapt_ok"),
        "avg_latency_sec": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
        "tokens_per_sec": round(total_tokens / total_time, 2) if total_time > 0 else 0.0,
    }
    if enable_ur:
        report["roman_urdu_match_rate"] = _rate("roman_urdu_ok")
    return report


def make_openai_predictor(base_url: str, model: str = "hunar-qwen3-4b", timeout: int = 45):
    """Create a predictor callable against an OpenAI-compatible /v1/chat/completions endpoint."""
    endpoint = base_url.rstrip("/") + "/v1/chat/completions"

    def _predict(prompt_messages: list[dict[str, Any]]) -> tuple[str, float, int]:
        payload = json.dumps(
            {
                "model": model,
                "messages": prompt_messages,
                "temperature": 0.1,
                "max_tokens": 1800,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        dt = time.perf_counter() - t0
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
        toks = int(((data.get("usage") or {}).get("completion_tokens")) or max(1, len(text.split()) * 1.3))
        return text, dt, toks

    return _predict


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Hunar-Qwen endpoint on held-out test set.")
    parser.add_argument("--base-url", required=True, help="OpenAI-compatible server URL (e.g. http://127.0.0.1:8000)")
    parser.add_argument("--model", default="hunar-qwen3-4b")
    parser.add_argument("--test-file", default=str(DEFAULT_TEST_FILE))
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--output-json", default="")
    parser.add_argument("--output-md", default="")
    args = parser.parse_args()

    samples = [
        json.loads(line)
        for line in Path(args.test_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ][: args.limit]

    metrics = evaluate_predictions(samples, make_openai_predictor(args.base_url, model=args.model))
    print(json.dumps(metrics, indent=2))
    if args.output_json:
        Path(args.output_json).write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    if args.output_md:
        lines = [
            "# Hunar-Qwen Evaluation Report",
            "",
            "| Metric | Value |",
            "| :--- | :--- |",
        ]
        for k, v in metrics.items():
            lines.append(f"| `{k}` | `{v}` |")
        Path(args.output_md).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
