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
from collections import Counter, defaultdict
import inspect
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

from hunar_lm.prompts import get_prompt

LANG_ROMAN_URDU = os.environ.get("LANG_ROMAN_URDU", "false").strip().lower() in {"1", "true", "yes"}

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEST_FILE = ROOT / "hunar_lm" / "data" / "qwen_sft_test.jsonl"
DEFAULT_KB_FILE = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"
DEFAULT_UNSEEN_FILE = ROOT / "hunar_lm" / "eval" / "unseen_goals.json"
DEFAULT_EVAL_LIMIT = 320
DEFAULT_OUTLINE_MAX_NEW_TOKENS = 1500
DEFAULT_SYSTEM_PROMPT = get_prompt("core", compact=True)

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


def select_stratified_test_samples(
    samples: list[dict[str, Any]],
    limit: int = DEFAULT_EVAL_LIMIT,
) -> list[dict[str, Any]]:
    """Select an evenly stratified subset across task_type buckets (L3 >= 300 held-out samples)."""
    if limit <= 0 or len(samples) <= limit:
        return list(samples)
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in samples:
        buckets[str(row.get("task_type") or "other")].append(row)
    selected: list[dict[str, Any]] = []
    keys = sorted(buckets.keys())
    idx = 0
    while len(selected) < limit:
        progressed = False
        for k in keys:
            rows = buckets[k]
            if idx < len(rows):
                selected.append(rows[idx])
                progressed = True
                if len(selected) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return selected


def detect_truncation(
    text: str,
    *,
    gen_tokens: int | None = None,
    max_new_tokens: int | None = None,
    expect_json: bool = False,
) -> tuple[bool, str | None]:
    """Detect token-limit hit, unclosed JSON braces, or unclosed markdown fences (L3)."""
    raw = str(text or "")
    if gen_tokens is not None and max_new_tokens is not None and max_new_tokens > 0:
        if int(gen_tokens) >= max(1, int(max_new_tokens) - 2):
            return True, f"hit_max_new_tokens ({gen_tokens}/{max_new_tokens})"
    if raw.count("```") % 2 == 1:
        return True, "unclosed_code_fence"
    if expect_json and _extract_json_object(raw) is None:
        if raw.count("{") > raw.count("}") or raw.count("[") > raw.count("]"):
            return True, "unclosed_json_brackets"
    return False, None


def _call_predict_fn(
    predict_fn: Callable[..., tuple[str, float, int]],
    prompt_msgs: list[dict[str, Any]],
    *,
    max_new_tokens: int | None = None,
) -> tuple[str, float, int]:
    """Invoke predict_fn, passing max_new_tokens when supported by its signature."""
    if max_new_tokens is not None:
        try:
            sig = inspect.signature(predict_fn)
            if "max_new_tokens" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                return predict_fn(prompt_msgs, max_new_tokens=max_new_tokens)
        except Exception:
            pass
    return predict_fn(prompt_msgs)


def score_prediction(
    sample: dict[str, Any],
    pred_text: str,
    *,
    gen_tokens: int | None = None,
    max_new_tokens: int | None = None,
) -> dict[str, Any]:
    """Score a single model response against ground truth, task rules, and error diagnostics."""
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

    errors: list[str] = []
    pred_urls = {u.rstrip(".,;:") for u in URL_RE.findall(pred_text or "")}
    zero_hallucinated_url = len(pred_urls - context_urls) == 0
    if not zero_hallucinated_url:
        errors.append("hallucinated_url")
    think_tag_free = not bool(THINK_TAG_RE.search(pred_text or ""))
    if not think_tag_free:
        errors.append("think_tag_leaked")

    expect_json = task in {
        "roadmap_blueprint",
        "topic_workspace",
        "outline_brief",
        "module_overview",
        "module_topics",
        "topic_mcq",
    }
    truncated, trunc_reason = detect_truncation(
        pred_text,
        gen_tokens=gen_tokens,
        max_new_tokens=max_new_tokens,
        expect_json=expect_json,
    )
    if truncated and trunc_reason:
        errors.append(f"truncated:{trunc_reason}")

    result: dict[str, Any] = {
        "task_type": task,
        "zero_hallucinated_url": zero_hallucinated_url,
        "think_tag_free": think_tag_free,
        "truncated": truncated,
        "errors": errors,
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
        if not tc_ok:
            errors.append(f"tool_call_mismatch(expected={ref_name})")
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
        errors.extend(g5_errs)
        p_errs = validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
        errors.extend(p_errs)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["placeholder_ok"] = not p_errs
    elif task == "module_overview":
        parsed = _extract_json_object(pred_text)
        g5_errs = validate_module_overview(parsed, prompt_chunk_ids, user_blob)
        errors.extend(g5_errs)
        p_errs = validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
        errors.extend(p_errs)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["placeholder_ok"] = not p_errs
    elif task == "module_topics":
        parsed = _extract_json_object(pred_text)
        exp_h = (sample.get("meta") or {}).get("expected_est_hours")
        g5_errs = validate_module_topics(
            parsed, prompt_chunk_ids, prompt_placeholders, expected_est_hours=exp_h, context_text=user_blob
        )
        errors.extend(g5_errs)
        p_errs = validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
        errors.extend(p_errs)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["placeholder_ok"] = not p_errs
    elif task == "topic_teach":
        is_off = bool((sample.get("meta") or {}).get("is_offline"))
        g5_errs = validate_topic_teach(pred_text, prompt_placeholders, is_offline=is_off, context_text=user_blob)
        errors.extend(g5_errs)
        p_errs = validate_placeholder_integrity(pred_text, user_blob, forbid_raw_urls=True)
        errors.extend(p_errs)
        result["teach_ok"] = len(g5_errs) == 0
        result["placeholder_ok"] = not p_errs
    elif task == "topic_mcq":
        parsed = _extract_json_object(pred_text)
        g5_errs = validate_topic_mcq(parsed, user_blob, prompt_chunk_ids)
        errors.extend(g5_errs)
        result["json_schema_ok"] = bool(parsed) and not g5_errs
        result["mcq_ok"] = len(g5_errs) == 0
    elif task in {"topic_reexplain", "tool_sequence", "coaching_chat"}:
        tool_blob = "\n".join(str(m.get("content") or "") for m in msgs if m.get("role") == "tool")
        p_errs = validate_placeholder_integrity(
            pred_text, user_blob + "\n" + tool_blob, forbid_raw_urls=True
        )
        errors.extend(p_errs)
        result["placeholder_ok"] = not p_errs

    if sample.get("language") == "ur_rom" and not ref_tcs:
        words = set(re.findall(r"[a-zA-Z]+", (pred_text or "").lower()))
        result["roman_urdu_ok"] = len(words & ROMAN_URDU_MARKERS) >= 2

    return result


def evaluate_predictions(
    samples: list[dict[str, Any]],
    predict_fn: Callable[..., tuple[str, float, int]],
    *,
    include_roman_urdu: bool | None = None,
    max_new_tokens: int = DEFAULT_OUTLINE_MAX_NEW_TOKENS,
    raw_outputs_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run predict_fn(prompt_messages) -> (text, latency_sec, tokens), log raw outputs & failures, and aggregate."""
    enable_ur = LANG_ROMAN_URDU if include_roman_urdu is None else bool(include_roman_urdu)
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    total_tokens = 0
    total_time = 0.0
    error_counter: Counter[str] = Counter()
    per_task_counts: Counter[str] = Counter()
    per_task_passes: Counter[str] = Counter()
    raw_records: list[dict[str, Any]] = []

    for idx, sample in enumerate(samples):
        msgs = sample.get("messages") or []
        prompt_msgs: list[dict[str, Any]] = []
        for m in msgs:
            if m.get("role") == "assistant":
                break
            prompt_msgs.append(m)
        if not prompt_msgs:
            continue
        pred_text, latency, n_toks = _call_predict_fn(
            predict_fn,
            prompt_msgs,
            max_new_tokens=max_new_tokens,
        )
        latencies.append(latency)
        total_tokens += max(0, n_toks)
        total_time += max(1e-6, latency)

        scored = score_prediction(
            sample,
            pred_text,
            gen_tokens=n_toks,
            max_new_tokens=max_new_tokens,
        )
        rows.append(scored)
        task_name = str(scored.get("task_type") or "other")
        per_task_counts[task_name] += 1
        row_passed = len(scored.get("errors") or []) == 0
        if row_passed:
            per_task_passes[task_name] += 1
        for err in scored.get("errors") or []:
            error_counter[str(err)] += 1

        if raw_outputs_path is not None:
            raw_records.append(
                {
                    "index": idx,
                    "id": sample.get("id", f"sample_{idx}"),
                    "task_type": task_name,
                    "passed": row_passed,
                    "truncated": bool(scored.get("truncated")),
                    "gen_tokens": int(n_toks),
                    "latency_sec": round(float(latency), 3),
                    "errors": list(scored.get("errors") or []),
                    "raw_output": pred_text,
                }
            )

    if raw_outputs_path is not None:
        out_p = Path(raw_outputs_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in raw_records) + ("\n" if raw_records else ""),
            encoding="utf-8",
        )

    def _rate(key: str) -> float | None:
        vals = [r[key] for r in rows if key in r]
        return round(sum(1 for v in vals if v) / len(vals), 4) if vals else None

    per_task_pass_rates = {
        t: round(per_task_passes[t] / per_task_counts[t], 4)
        for t in sorted(per_task_counts)
    }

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
        "truncation_rate": _rate("truncated"),
        "avg_latency_sec": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
        "tokens_per_sec": round(total_tokens / total_time, 2) if total_time > 0 else 0.0,
        "per_task_counts": dict(sorted(per_task_counts.items())),
        "per_task_pass_rates": per_task_pass_rates,
        "top_failure_reasons": [{"reason": k, "count": v} for k, v in error_counter.most_common(10)],
    }
    if enable_ur:
        report["roman_urdu_match_rate"] = _rate("roman_urdu_ok")
    return report


def evaluate_unseen_goals(
    unseen_goals: list[dict[str, Any]],
    predict_fn: Callable[..., tuple[str, float, int]],
    *,
    max_new_tokens: int = DEFAULT_OUTLINE_MAX_NEW_TOKENS,
    raw_outputs_path: str | Path | None = None,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> dict[str, Any]:
    """Evaluate outline_brief generation across >= 60 unseen goals with 1500-token budget & error logs (L3)."""
    passed = 0
    truncated_count = 0
    kw_scores: list[float] = []
    err_counter: Counter[str] = Counter()
    by_category_total: Counter[str] = Counter()
    by_category_passed: Counter[str] = Counter()
    raw_records: list[dict[str, Any]] = []

    for ug in unseen_goals:
        known_txt = ", ".join(ug.get("known_skills") or []) or "None"
        user_prompt = (
            f"Learner Profile: Goal={ug['goal']} | Level={ug.get('level', 'Beginner')} | "
            f"KnownSkills={known_txt} | DailyMinutes={ug.get('daily_minutes', 60)} | "
            f"TargetDays={ug.get('target_days', 56)} | Bio=Independent learner preparing job-ready proof.\n"
            f"Mode: ONLINE\n"
            f"Retrieved Context Pack:\n{ug['context_pack']}\n\n"
            f"Task: Build a fast phase-and-module roadmap outline first (no detailed topic lists yet)."
        )
        msgs = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        raw_out, dt, n_toks = _call_predict_fn(predict_fn, msgs, max_new_tokens=max_new_tokens)
        cleaned = re.sub(r"<think>.*?</think>", "", str(raw_out or ""), flags=re.DOTALL | re.IGNORECASE).strip()
        parsed = _extract_json_object(cleaned)
        errs = validate_outline_brief(parsed, user_prompt)
        errs.extend(validate_placeholder_integrity(cleaned, user_prompt, forbid_raw_urls=True))
        is_trunc, trunc_reason = detect_truncation(
            cleaned,
            gen_tokens=n_toks,
            max_new_tokens=max_new_tokens,
            expect_json=True,
        )
        if is_trunc:
            truncated_count += 1
            if trunc_reason:
                errs.append(f"truncated:{trunc_reason}")

        cat = str(ug.get("category") or "general")
        by_category_total[cat] += 1
        row_ok = len(errs) == 0
        if row_ok:
            passed += 1
            by_category_passed[cat] += 1
        for e in errs:
            err_counter[str(e)] += 1

        kws = ug.get("reference_keywords") or []
        low = cleaned.lower()
        kw_scores.append(sum(1 for k in kws if k.lower() in low) / max(1, len(kws)))

        if raw_outputs_path is not None:
            raw_records.append(
                {
                    "id": ug.get("id"),
                    "category": cat,
                    "goal": ug.get("goal"),
                    "passed": row_ok,
                    "truncated": is_trunc,
                    "gen_tokens": int(n_toks),
                    "latency_sec": round(float(dt), 3),
                    "errors": errs,
                    "raw_output": raw_out,
                }
            )

    if raw_outputs_path is not None:
        out_p = Path(raw_outputs_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in raw_records) + ("\n" if raw_records else ""),
            encoding="utf-8",
        )

    n = max(1, len(unseen_goals))
    return {
        "unseen_goals_count": len(unseen_goals),
        "outline_schema_valid_rate": round(passed / n, 4),
        "truncation_rate": round(truncated_count / n, 4),
        "avg_reference_keyword_coverage": round(sum(kw_scores) / max(1, len(kw_scores)), 4),
        "by_category": {
            c: {
                "count": by_category_total[c],
                "passed": by_category_passed[c],
                "pass_rate": round(by_category_passed[c] / by_category_total[c], 4),
            }
            for c in sorted(by_category_total)
        },
        "top_failure_reasons": [{"reason": k, "count": v} for k, v in err_counter.most_common(10)],
    }


def build_context_test_cases(
    *,
    kb_path: str | Path = DEFAULT_KB_FILE,
    unseen_path: str | Path = DEFAULT_UNSEEN_FILE,
) -> list[dict[str, Any]]:
    """Build 12-goal x 3-mode (KB-only, Web-only, KB+Web) test suite for context_test_report.md (L3)."""
    kb_data = json.loads(Path(kb_path).read_text(encoding="utf-8"))
    unseen_data = json.loads(Path(unseen_path).read_text(encoding="utf-8"))

    by_id = {r["id"]: r for r in kb_data.get("roadmaps", [])}
    in_kb_goals: list[dict[str, Any]] = []
    for rid in ("python_developer", "frontend_developer", "data_analyst", "machine_learning_engineer"):
        row = by_id.get(rid)
        if not row:
            continue
        title = row["title"]["en"] if isinstance(row["title"], dict) else str(row["title"])
        mods = []
        for ph in row.get("phases") or []:
            for m in ph.get("modules") or []:
                m_title = m["title"]["en"] if isinstance(m.get("title"), dict) else str(m.get("title", ""))
                if m_title:
                    mods.append(m_title)
        in_kb_goals.append(
            {
                "goal": title,
                "bucket": "in_kb",
                "kb_context": (
                    f"[ctx:kb1] Verified KB roadmap for {title}. Key modules: " + "; ".join(mods[:6]) + "."
                ),
                "web_context": (
                    f"[ctx:w1] [Career Roadmap Guide - roadmaps.example] Menu | Subscribe... Core employer skills for {title}: "
                    + ", ".join(mods[:4])
                    + " plus testing and real portfolio projects.\n"
                    f"[ctx:w2] [Developer Survey 2026] Teams hiring {title} value practical debugging, docs reading, and end-to-end delivery."
                ),
            }
        )

    close_goals = [
        {
            "goal": "FastAPI Async Microservices Engineer",
            "bucket": "close_to_kb",
            "kb_context": "[ctx:kb1] Related KB modules from Python Developer & Backend Web Developer: REST APIs, Pydantic, PostgreSQL, Docker, Testing.",
            "web_context": (
                "[ctx:w1] [FastAPI Docs] Async endpoints, Dependency Injection, Pydantic v2 validation, and OpenAPI schemas.\n"
                "[ctx:w2] [Production Backend Blog] Use asyncpg pools, Alembic migrations, pytest TestClient, and structured telemetry."
            ),
        },
        {
            "goal": "React TypeScript Design Systems Engineer",
            "bucket": "close_to_kb",
            "kb_context": "[ctx:kb1] Related KB modules from Frontend Web Developer & Design Systems: Accessible React components, CSS tokens, Storybook.",
            "web_context": (
                "[ctx:w1] [Design Systems Handbook] W3C semantic tokens, Radix primitives, WCAG 2.2 keyboard navigation, and visual regression snapshots.\n"
                "[ctx:w2] [Frontend Platform Post] Publish versioned npm UI kits with Rollup/Vite and automated Chromatic checks."
            ),
        },
        {
            "goal": "SQL & BI Analytics Engineering Specialist",
            "bucket": "close_to_kb",
            "kb_context": "[ctx:kb1] Related KB modules from Data Analyst & SQL Databases: Dimensional modeling, window functions, KPI dashboards.",
            "web_context": (
                "[ctx:w1] [Analytics Engineering Guide] Staging/mart layers in dbt, schema tests, documentation lineage, and semantic metrics.\n"
                "[ctx:w2] [Modern BI Post] Partitioned warehouse tables keep self-serve dashboards fast and auditable."
            ),
        },
        {
            "goal": "Applied RAG & LLMOps Evaluation Engineer",
            "bucket": "close_to_kb",
            "kb_context": "[ctx:kb1] Related KB modules from AI Engineer & MLOps Engineer: Embeddings, retrieval chunking, evaluation harnesses, API serving.",
            "web_context": (
                "[ctx:w1] [RAG Engineering Guide] Hybrid BM25 + dense retrieval, metadata filters, citation grounding, and offline latency profiling.\n"
                "[ctx:w2] [LLMOps Notes] Track truncation rates, refusal calibration, and quantized CPU memory budgets."
            ),
        },
    ]

    unseen_goals = [
        {
            "goal": u["goal"],
            "bucket": "not_in_kb",
            "kb_context": "[No direct KB roadmap found for this specialized goal.]",
            "web_context": (
                u["context_pack"].replace("[[doc:d1]]", "").replace("[[video:v1]]", "")
                .replace("[[video:v2]]", "").replace("[[video:v3]]", "").strip()
            ),
        }
        for u in unseen_data[:4]
    ]

    cases: list[dict[str, Any]] = []
    for entry in in_kb_goals[:4] + close_goals + unseen_goals:
        for mode in ("kb_only", "web_only", "kb_plus_web"):
            if mode == "kb_only":
                ctx = entry["kb_context"]
            elif mode == "web_only":
                ctx = entry["web_context"]
            else:
                ctx = f"{entry['kb_context']}\n{entry['web_context']}"
            cases.append(
                {
                    "goal": entry["goal"],
                    "bucket": entry["bucket"],
                    "context_mode": mode,
                    "context_pack": ctx,
                }
            )
    return cases


def generate_context_test_report(
    predict_fn: Callable[..., tuple[str, float, int]],
    *,
    output_md_path: str | Path,
    output_json_path: str | Path | None = None,
    max_new_tokens: int = DEFAULT_OUTLINE_MAX_NEW_TOKENS,
    kb_path: str | Path = DEFAULT_KB_FILE,
    unseen_path: str | Path = DEFAULT_UNSEEN_FILE,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> dict[str, Any]:
    """Run 12 goals across KB-only, Web-only, and KB+Web modes and write side-by-side context_test_report.md (L3)."""
    cases = build_context_test_cases(kb_path=kb_path, unseen_path=unseen_path)
    grouped: dict[str, dict[str, Any]] = {}
    mode_stats: Counter[str] = Counter()
    mode_pass: Counter[str] = Counter()

    for case in cases:
        prompt_text = (
            f"Learner Profile: Goal={case['goal']} | Level=Intermediate | KnownSkills=None | "
            f"DailyMinutes=60 | TargetDays=56 | Bio=Self-paced learner preparing job-ready skills.\n"
            f"Mode: ONLINE\n"
            f"Retrieved Context Pack ({case['context_mode']}):\n{case['context_pack']}\n"
            f"Verified Placeholder Resources:\n"
            f"[[doc:d1]]: Core Documentation Reference\n"
            f"[[video:v1]] (slot=best_overall, duration=20m): Core Foundations\n\n"
            f"Task: Build a fast phase-and-module roadmap outline first (no detailed topic lists yet)."
        )
        msgs = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt_text},
        ]
        raw_out, dt, n_toks = _call_predict_fn(predict_fn, msgs, max_new_tokens=max_new_tokens)
        cleaned = re.sub(r"<think>.*?</think>", "", str(raw_out or ""), flags=re.DOTALL | re.IGNORECASE).strip()
        parsed = _extract_json_object(cleaned)
        errs = validate_outline_brief(parsed, prompt_text)
        errs.extend(validate_placeholder_integrity(cleaned, prompt_text, forbid_raw_urls=True))
        is_trunc, trunc_reason = detect_truncation(
            cleaned,
            gen_tokens=n_toks,
            max_new_tokens=max_new_tokens,
            expect_json=True,
        )
        if is_trunc and trunc_reason:
            errs.append(f"truncated:{trunc_reason}")

        mode = case["context_mode"]
        mode_stats[mode] += 1
        passed = len(errs) == 0
        if passed:
            mode_pass[mode] += 1

        bucket_entry = grouped.setdefault(
            case["goal"],
            {"goal": case["goal"], "bucket": case["bucket"], "modes": {}},
        )
        bucket_entry["modes"][mode] = {
            "passed": passed,
            "latency_sec": round(float(dt), 3),
            "gen_tokens": int(n_toks),
            "errors": errs,
            "preview": cleaned[:500].replace("\n", " "),
        }

    lines = [
        "# Hunar Context Mode Side-by-Side Test Report",
        "",
        "Covers 12 goals (4 in KB, 4 close to KB, 4 not in KB) across `kb_only`, `web_only`, and `kb_plus_web`.",
        "",
        "| Context Mode | Runs | Valid Outlines | Pass Rate |",
        "| :--- | :---: | :---: | :---: |",
    ]
    summary_modes: dict[str, Any] = {}
    for mode in ("kb_only", "web_only", "kb_plus_web"):
        total_m = mode_stats[mode]
        pass_m = mode_pass[mode]
        rate_m = round(pass_m / max(1, total_m), 4)
        summary_modes[mode] = {"runs": total_m, "passed": pass_m, "pass_rate": rate_m}
        lines.append(f"| `{mode}` | {total_m} | {pass_m} | {rate_m:.1%} |")

    lines.append("")
    for goal_name, ginfo in grouped.items():
        lines.append(f"## {goal_name} (`{ginfo['bucket']}`)")
        lines.append("")
        lines.append("| Mode | Valid | Tokens | Errors | Output Preview |")
        lines.append("| :--- | :---: | :---: | :--- | :--- |")
        for mode in ("kb_only", "web_only", "kb_plus_web"):
            res = ginfo["modes"].get(mode, {})
            err_str = "; ".join(res.get("errors") or []) or "None"
            prev = (res.get("preview") or "").replace("|", "\\|")[:220]
            lines.append(
                f"| `{mode}` | {'PASS' if res.get('passed') else 'FAIL'} | {res.get('gen_tokens', 0)} | {err_str} | {prev} |"
            )
        lines.append("")

    md_path = Path(output_md_path)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines), encoding="utf-8")

    summary = {"goals_count": len(grouped), "cases_count": len(cases), "modes": summary_modes, "goals": list(grouped.values())}
    if output_json_path is not None:
        jp = Path(output_json_path)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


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
    parser.add_argument("--model", default="hunar-qwen3-1.7b")
    parser.add_argument("--test-file", default=str(DEFAULT_TEST_FILE))
    parser.add_argument("--limit", type=int, default=DEFAULT_EVAL_LIMIT)
    parser.add_argument("--stratified", action="store_true", default=True)
    parser.add_argument("--max-new-tokens", type=int, default=DEFAULT_OUTLINE_MAX_NEW_TOKENS)
    parser.add_argument("--raw-outputs", default="")
    parser.add_argument("--unseen-goals", default="")
    parser.add_argument("--context-report-md", default="")
    parser.add_argument("--output-json", default="")
    parser.add_argument("--output-md", default="")
    args = parser.parse_args()

    all_samples = [
        json.loads(line)
        for line in Path(args.test_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    samples = select_stratified_test_samples(all_samples, limit=args.limit) if args.stratified else all_samples[: args.limit]
    predictor = make_openai_predictor(args.base_url, model=args.model)

    metrics = evaluate_predictions(
        samples,
        predictor,
        max_new_tokens=args.max_new_tokens,
        raw_outputs_path=args.raw_outputs or None,
    )
    if args.unseen_goals:
        ug_list = json.loads(Path(args.unseen_goals).read_text(encoding="utf-8"))
        metrics["unseen_goals"] = evaluate_unseen_goals(
            ug_list,
            predictor,
            max_new_tokens=args.max_new_tokens,
        )
    if args.context_report_md:
        metrics["context_test_report"] = generate_context_test_report(
            predictor,
            output_md_path=args.context_report_md,
            max_new_tokens=args.max_new_tokens,
        )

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
            if isinstance(v, (dict, list)):
                continue
            lines.append(f"| `{k}` | `{v}` |")
        Path(args.output_md).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
