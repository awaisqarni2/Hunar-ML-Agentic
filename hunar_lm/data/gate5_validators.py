"""Pure-Python validators and sanitization helpers for Gate 5 / Addendum 3 datasets and evals."""

from __future__ import annotations

import re
from typing import Any

URL_RE = re.compile(r"https?://[^\s)\]}\"'>,;]+", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"\[\[(video|doc):([a-zA-Z0-9_.:-]+)\]\]")
CHUNK_ID_RE = re.compile(r"\[ctx:([a-zA-Z0-9_.:-]+)\]")
THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
THINK_TAG_RE = re.compile(r"</?think>", re.IGNORECASE)
CALENDAR_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2})\b",
    re.IGNORECASE,
)

VAGUE_TOPIC_TITLES = {
    "advanced stuff",
    "miscellaneous",
    "other topics",
    "more topics",
    "extra stuff",
    "general overview",
    "stuff to know",
    "misc",
}

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "when",
    "what", "where", "which", "while", "how", "why", "only", "using", "used",
    "use", "make", "more", "some", "each", "over", "than", "then", "also",
    "about", "after", "before", "between", "under", "should", "would", "could",
    "have", "has", "been", "being", "will", "just", "most", "very", "such",
    "they", "them", "their", "there", "these", "those", "here", "does", "not",
    "all", "any", "are", "was", "were", "can", "you", "its", "one", "two",
}

_DIFFICULTY_LEVELS = {"beginner", "intermediate", "advanced"}
_TOPIC_LEVEL_ORDER = {"beginner": 0, "intermediate": 1, "advanced": 2}
_TOPIC_TYPES = {"learn", "practice", "build", "review", "quiz"}


def strip_think_blocks(text: str) -> str:
    """Strip any Qwen3 <think>...</think> blocks and stray think tags."""
    cleaned = THINK_BLOCK_RE.sub("", str(text or ""))
    cleaned = THINK_TAG_RE.sub("", cleaned)
    return cleaned.strip()


def extract_chunk_ids(text: str) -> set[str]:
    """Return all [ctx:<id>] identifiers present in prompt or tool output text."""
    return {m.group(1) for m in CHUNK_ID_RE.finditer(str(text or ""))}


def extract_placeholders(text: str) -> set[str]:
    """Return full [[video:<id>]] and [[doc:<id>]] tokens present in text."""
    return {f"[[{m.group(1)}:{m.group(2)}]]" for m in PLACEHOLDER_RE.finditer(str(text or ""))}


def _norm_title(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{4,}", str(text or "").lower())
        if tok not in _STOPWORDS
    }


def validate_placeholder_integrity(
    assistant_text: str,
    context_text: str,
    *,
    forbid_raw_urls: bool = True,
) -> list[str]:
    """Ensure zero <think> tags, valid placeholders, and zero unallowed raw URLs."""
    errors: list[str] = []
    txt = str(assistant_text or "")
    if THINK_TAG_RE.search(txt):
        errors.append("Assistant output contains disallowed <think> tag")

    if forbid_raw_urls:
        raw_urls = URL_RE.findall(txt)
        if raw_urls:
            errors.append(f"Assistant output contains disallowed raw URLs: {raw_urls[:3]}")

    allowed_placeholders = extract_placeholders(context_text)
    used_placeholders = extract_placeholders(txt)
    unknown = sorted(used_placeholders - allowed_placeholders)
    if unknown:
        errors.append(f"Assistant output uses unknown placeholders: {unknown[:5]}")
    return errors


def validate_outline_brief(obj: Any, context_text: str) -> list[str]:
    """Validate fast Addendum 3 outline_brief JSON (phases -> modules, NO topics yet, NO dates)."""
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["outline_brief must be a JSON object"]

    for req in ("title", "goal", "level", "daily_minutes", "target_days", "skipped_skills", "phases"):
        if req not in obj:
            errors.append(f"outline_brief missing key '{req}'")

    phases = obj.get("phases")
    if not isinstance(phases, list) or not phases:
        errors.append("outline_brief phases must be a non-empty list")
        return errors

    seen_mod_ids: list[str] = []
    seen_mod_id_set: set[str] = set()
    seen_explanations: set[str] = set()

    for p_idx, phase in enumerate(phases):
        if not isinstance(phase, dict):
            errors.append(f"Phase {p_idx} is not a dict")
            continue
        for req in ("id", "title", "objective", "outcome", "checkpoint_project", "modules"):
            if not str(phase.get(req) or "").strip() and req != "modules":
                errors.append(f"Phase {p_idx} missing '{req}'")
        p_title = str(phase.get("title") or "")
        if CALENDAR_DATE_RE.search(p_title):
            errors.append(f"Phase title contains calendar date: {p_title}")
        mods = phase.get("modules")
        if not isinstance(mods, list) or not mods:
            errors.append(f"Phase {p_idx} has empty modules")
            continue
        for mod in mods:
            if not isinstance(mod, dict):
                errors.append(f"Module in phase {p_idx} is not a dict")
                continue
            if "topics" in mod:
                errors.append(f"outline_brief module '{mod.get('id')}' must not include 'topics'")
            mid = str(mod.get("id") or "").strip()
            mtitle = str(mod.get("title") or "").strip()
            brief = str(mod.get("brief_explanation") or "").strip()
            diff = str(mod.get("difficulty") or "").strip().lower()
            est_h = mod.get("est_hours")
            prereqs = mod.get("prerequisites")
            must_have = mod.get("must_have")

            if not mid or mid in seen_mod_id_set:
                errors.append(f"Duplicate or empty module id '{mid}'")
            if not mtitle or CALENDAR_DATE_RE.search(mtitle):
                errors.append(f"Invalid or dated module title '{mtitle}'")
            sentences = [s.strip() for s in re.split(r"[.!?]+", brief) if s.strip()]
            if len(sentences) < 2:
                errors.append(f"Module '{mid}' brief_explanation must have >= 2 sentences")
            norm_brief = _norm_title(brief)
            if norm_brief in seen_explanations:
                errors.append(f"Duplicate brief_explanation on module '{mid}'")
            seen_explanations.add(norm_brief)

            if diff not in _DIFFICULTY_LEVELS:
                errors.append(f"Module '{mid}' invalid difficulty '{diff}'")
            if not isinstance(est_h, (int, float)) or not (1 <= float(est_h) <= 120):
                errors.append(f"Module '{mid}' invalid est_hours '{est_h}'")
            if not isinstance(must_have, bool):
                errors.append(f"Module '{mid}' must_have must be bool")
            if not isinstance(prereqs, list):
                errors.append(f"Module '{mid}' prerequisites must be list")
            else:
                for pre in prereqs:
                    if pre not in seen_mod_id_set:
                        errors.append(f"Module '{mid}' prerequisite '{pre}' does not point to an earlier module")

            seen_mod_id_set.add(mid)
            seen_mod_ids.append(mid)

    errors.extend(validate_placeholder_integrity(json_dumps_safe(obj), context_text, forbid_raw_urls=True))
    return errors


def json_dumps_safe(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)


def validate_module_overview(obj: Any, prompt_chunk_ids: set[str], context_text: str = "") -> list[str]:
    """Validate on-demand module_overview JSON (grounded, partial_context, or abstain)."""
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["module_overview must be a JSON object"]

    status = str(obj.get("status") or "").strip()
    if status == "abstain":
        if not str(obj.get("message") or "").strip():
            errors.append("module_overview abstain requires non-empty message")
        errors.extend(validate_placeholder_integrity(json_dumps_safe(obj), context_text, forbid_raw_urls=True))
        return errors

    if status not in {"grounded", "partial_context"}:
        errors.append(f"module_overview invalid status '{status}'")

    for req in ("module_id", "what_is_it", "how_to_learn", "prerequisites_note"):
        if not str(obj.get(req) or "").strip():
            errors.append(f"module_overview missing '{req}'")
    if status == "partial_context" and not str(obj.get("gaps_note") or "").strip():
        errors.append("module_overview partial_context requires 'gaps_note'")

    src_ids = obj.get("source_chunk_ids")
    if not isinstance(src_ids, list) or not src_ids:
        errors.append("module_overview requires non-empty source_chunk_ids")
    else:
        bad = [cid for cid in src_ids if cid not in prompt_chunk_ids]
        if bad:
            errors.append(f"module_overview unknown source_chunk_ids: {bad}")

    errors.extend(validate_placeholder_integrity(json_dumps_safe(obj), context_text, forbid_raw_urls=True))
    return errors


def validate_module_topics(
    obj: Any,
    prompt_chunk_ids: set[str],
    prompt_placeholders: set[str],
    *,
    expected_est_hours: float | None = None,
    context_text: str = "",
) -> list[str]:
    """Validate on-demand module_topics JSON (order, bounds, minutes, grounding, placeholders)."""
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["module_topics must be a JSON object"]

    status = str(obj.get("status") or "").strip()
    if status == "abstain":
        if not str(obj.get("message") or "").strip():
            errors.append("module_topics abstain requires non-empty message")
        if obj.get("topics") not in ([], None):
            errors.append("module_topics abstain must return empty topics list")
        errors.extend(validate_placeholder_integrity(json_dumps_safe(obj), context_text, forbid_raw_urls=True))
        return errors

    if status not in {"grounded", "partial_context"}:
        errors.append(f"module_topics invalid status '{status}'")

    topics = obj.get("topics")
    if not isinstance(topics, list):
        return errors + ["module_topics 'topics' must be a list"]

    min_topics = 6 if status == "grounded" else 3
    if not (min_topics <= len(topics) <= 14):
        errors.append(f"module_topics count {len(topics)} out of range [{min_topics}, 14] for status '{status}'")

    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    has_practice_or_build = False
    prev_level_rank = 0
    total_minutes = 0

    for idx, top in enumerate(topics):
        if not isinstance(top, dict):
            errors.append(f"Topic {idx} must be a dict")
            continue
        tid = str(top.get("id") or "").strip()
        title = str(top.get("title") or "").strip()
        norm_t = _norm_title(title)
        search_q = str(top.get("search_query") or "").strip()
        details = str(top.get("details") or "").strip()
        est_m = top.get("est_minutes")
        ttype = str(top.get("type") or "").strip().lower()
        tlevel = str(top.get("level") or "").strip().lower()
        keywords = top.get("keywords")
        prereqs = top.get("prerequisite_topic_ids")
        src_ids = top.get("source_chunk_ids")
        crit = str(top.get("completion_criteria") or "").strip()

        if not tid or tid in seen_ids:
            errors.append(f"Duplicate or empty topic id '{tid}'")
        if not title or norm_t in seen_titles or norm_t in VAGUE_TOPIC_TITLES:
            errors.append(f"Invalid, duplicate, or vague topic title '{title}'")
        if CALENDAR_DATE_RE.search(title):
            errors.append(f"Topic title contains calendar date: '{title}'")
        if not search_q:
            errors.append(f"Topic '{tid}' missing search_query")
        if not details:
            errors.append(f"Topic '{tid}' missing details")
        if not isinstance(est_m, (int, float)) or not (5 <= int(est_m) <= 120):
            errors.append(f"Topic '{tid}' est_minutes '{est_m}' out of [5, 120]")
        else:
            total_minutes += int(est_m)
        if ttype not in _TOPIC_TYPES:
            errors.append(f"Topic '{tid}' invalid type '{ttype}'")
        elif ttype in {"practice", "build"}:
            has_practice_or_build = True
        if tlevel not in _TOPIC_LEVEL_ORDER:
            errors.append(f"Topic '{tid}' invalid level '{tlevel}'")
        else:
            rank = _TOPIC_LEVEL_ORDER[tlevel]
            if rank < prev_level_rank:
                errors.append(f"Topic '{tid}' level '{tlevel}' regresses below prior topic level")
            prev_level_rank = rank
        if not isinstance(keywords, list) or not (3 <= len(keywords) <= 6):
            errors.append(f"Topic '{tid}' keywords must have 3-6 entries")
        if not isinstance(prereqs, list):
            errors.append(f"Topic '{tid}' prerequisite_topic_ids must be list")
        else:
            for pre in prereqs:
                if pre not in seen_ids:
                    errors.append(f"Topic '{tid}' prerequisite '{pre}' does not point to an earlier topic")
        if not isinstance(src_ids, list) or not src_ids:
            errors.append(f"Topic '{tid}' missing source_chunk_ids")
        else:
            bad_src = [cid for cid in src_ids if cid not in prompt_chunk_ids]
            if bad_src:
                errors.append(f"Topic '{tid}' references unknown source_chunk_ids: {bad_src}")
        if not crit:
            errors.append(f"Topic '{tid}' missing completion_criteria")

        seen_ids.add(tid)
        seen_titles.add(norm_t)

    if topics and not has_practice_or_build:
        errors.append("module_topics requires at least one 'practice' or 'build' topic")

    if status == "grounded" and expected_est_hours and expected_est_hours > 0:
        expected_min = float(expected_est_hours) * 60.0
        if not (0.7 * expected_min <= total_minutes <= 1.4 * expected_min):
            errors.append(
                f"module_topics total_minutes={total_minutes} outside [0.7x, 1.4x] of expected_min={expected_min:.1f}"
            )

    for req in ("module_project", "self_check"):
        if not str(obj.get(req) or "").strip():
            errors.append(f"module_topics missing '{req}'")
    outcomes = obj.get("outcomes")
    if not isinstance(outcomes, list) or not outcomes:
        errors.append("module_topics requires non-empty outcomes list")

    for bucket_name in ("video_placeholders", "doc_placeholders"):
        bucket = obj.get(bucket_name) or []
        if not isinstance(bucket, list):
            errors.append(f"module_topics '{bucket_name}' must be list")
        else:
            for ph in bucket:
                if ph not in prompt_placeholders:
                    errors.append(f"module_topics '{bucket_name}' unknown placeholder '{ph}'")

    errors.extend(validate_placeholder_integrity(json_dumps_safe(obj), context_text, forbid_raw_urls=True))
    return errors


def validate_topic_teach(
    text: str,
    prompt_placeholders: set[str],
    *,
    is_offline: bool = False,
    context_text: str = "",
) -> list[str]:
    """Validate topic_teach markdown response (sections, offline stamp, placeholders, zero URLs)."""
    errors = validate_placeholder_integrity(
        text,
        context_text or " ".join(sorted(prompt_placeholders)),
        forbid_raw_urls=True,
    )
    low = str(text or "").lower()
    if "couldn't find reliable information" in low or "don't have reliable info" in low:
        return errors

    required_markers = ("what it is", "why it matters", "worked example", "common mistake", "next step", "follow-up")
    for marker in required_markers:
        if marker not in low:
            errors.append(f"topic_teach missing section '{marker}'")
    if is_offline and "offline: based on stored data as of" not in low:
        errors.append("Offline topic_teach response missing required 'Offline: based on stored data as of <date>' note")
    return errors


def validate_topic_mcq(obj: Any, context_text: str, prompt_chunk_ids: set[str]) -> list[str]:
    """Validate topic_mcq 3-question JSON (exact count=3, 4 distinct options, grounded answer)."""
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["topic_mcq must be a JSON object"]
    if not str(obj.get("topic_title") or "").strip():
        errors.append("topic_mcq missing topic_title")

    mcqs = obj.get("mcqs")
    if not isinstance(mcqs, list) or len(mcqs) != 3:
        return errors + [f"topic_mcq must contain exactly 3 questions (got {len(mcqs) if isinstance(mcqs, list) else type(mcqs).__name__})"]

    ctx_tokens = _content_tokens(context_text)
    seen_questions: set[str] = set()

    for idx, q in enumerate(mcqs):
        if not isinstance(q, dict):
            errors.append(f"MCQ {idx} is not a dict")
            continue
        q_text = str(q.get("question") or "").strip()
        norm_q = _norm_title(q_text)
        if not q_text or norm_q in seen_questions:
            errors.append(f"MCQ {idx} empty or duplicate question")
        seen_questions.add(norm_q)

        opts = q.get("options")
        if not isinstance(opts, list) or len(opts) != 4:
            errors.append(f"MCQ {idx} must have exactly 4 options")
            continue
        norm_opts = [_norm_title(o) for o in opts]
        if any(not str(o).strip() for o in opts) or len(set(norm_opts)) != 4:
            errors.append(f"MCQ {idx} options must be 4 distinct non-empty choices")

        c_idx = q.get("correct_index")
        if not isinstance(c_idx, int) or isinstance(c_idx, bool) or not (0 <= c_idx <= 3):
            errors.append(f"MCQ {idx} invalid correct_index '{c_idx}'")
            continue

        expl = str(q.get("explanation") or "").strip()
        if not expl:
            errors.append(f"MCQ {idx} missing explanation")

        src_id = str(q.get("source_chunk_id") or "").strip()
        if prompt_chunk_ids and src_id not in prompt_chunk_ids:
            errors.append(f"MCQ {idx} source_chunk_id '{src_id}' not in prompt chunks")

        ans_tokens = _content_tokens(f"{opts[c_idx]} {expl}")
        if ctx_tokens and len(ans_tokens & ctx_tokens) < 2:
            errors.append(f"MCQ {idx} correct answer/explanation lacks context token overlap")

    errors.extend(validate_placeholder_integrity(json_dumps_safe(obj), context_text, forbid_raw_urls=True))
    return errors
