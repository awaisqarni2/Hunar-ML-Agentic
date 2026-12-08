"""Understand step orchestrator + single-question clarifier ("I understand you want ... Is that right?")."""

from __future__ import annotations

import re
from typing import Any

from hunar_lm.understand.kb_lookup import extract_goal_phrase, kb_lookup
from hunar_lm.understand.normalizer import normalize_user_message
from hunar_lm.understand.router import IntentRouter

LOW_CONFIDENCE_THRESHOLD = 0.42
_GREETING_ONLY_RE = re.compile(r"^(?:hi|hello|hey|assalam|good\s+(?:morning|afternoon|evening)|thanks?|thank\s+you|bye|ok(?:ay)?)[!.\s]*$", re.IGNORECASE)


def understand_message(
    text: str,
    *,
    profile: dict[str, Any] | None = None,
    router: IntentRouter | None = None,
) -> dict[str, Any]:
    """Run normalise -> route -> kb_lookup -> single-question clarification gate before any model/build call."""
    prof = profile or {}
    norm_res = normalize_user_message(text)
    norm_text = norm_res["normalized"]

    r_obj = router or IntentRouter.load()
    route = r_obj.predict(norm_text)
    intent = route["intent"]
    conf = float(route["confidence"])

    if not norm_text or len(norm_text.split()) == 1 and not norm_text.isalpha():
        return {
            "normalized_text": norm_text,
            "corrections": norm_res["corrections"],
            "language": norm_res["language"],
            "intent": "CHAT",
            "confidence": 0.0,
            "kb_matches": [],
            "needs_clarification": True,
            "run_tools": False,
            "clarification_question": "I understand you want help with your learning plan, but your request is unclear. Is that right?",
            "choices": ["Build a personalised roadmap", "Teach me a topic", "Check today's tasks"],
        }

    # Explicit confirmation phrase inside message ("yes confirmed" / user picked a chip) skips re-asking
    low_raw = norm_text.lower()
    is_short_greeting = bool(_GREETING_ONLY_RE.match(norm_text))

    goal_phrase = extract_goal_phrase(norm_text) if intent == "NEW_ROADMAP" else ""
    kb_res = kb_lookup(goal_phrase) if goal_phrase else {"data": {"exists": False, "best_match": None, "matches": []}}
    kb_data = kb_res["data"]
    best_match = kb_data.get("best_match")
    resolved_goal = best_match["title"] if (best_match and best_match["score"] >= 0.7) else goal_phrase

    needs_clarification = False
    question = ""
    choices: list[str] = []

    if not is_short_greeting and conf < LOW_CONFIDENCE_THRESHOLD:
        needs_clarification = True
        snippet = resolved_goal or norm_text[:80]
        question = f"I understand you want help with {snippet}. Is that right?"
        choices = [
            f"Build a roadmap for {resolved_goal or 'this goal'}",
            "Teach me this topic simply",
            "Answer a quick question",
        ]
    elif intent == "NEW_ROADMAP":
        has_level = bool(str(prof.get("level") or "").strip()) or any(
            w in low_raw for w in ("beginner", "intermediate", "advanced")
        )
        has_minutes = bool(prof.get("daily_minutes")) or bool(re.search(r"\b\d{2,3}\s*(?:min|mins|minutes|hour|hours)\b", low_raw))
        is_explicit_confirm = low_raw.startswith(("yes,", "yes ")) and has_level and has_minutes

        vague_goal = (not resolved_goal) or resolved_goal.lower() in {"something", "something new", "anything", "tech", "skill"}
        had_goal_typo = bool(norm_res["corrections"])
        wants_personal = any(w in low_raw for w in ("personal", "personalised", "personalized", "custom", "customised"))

        if not is_explicit_confirm and (vague_goal or had_goal_typo or wants_personal or not (has_level and has_minutes)):
            needs_clarification = True
            if vague_goal:
                question = "I understand you want a personalised learning roadmap, and you need help picking the exact role or skill. Is that right?"
                choices = ["AI Engineer", "Python Developer", "Data Analyst"]
            else:
                question = (
                    f"I understand you want a personalised {resolved_goal} roadmap tailored to your level and daily study time. Is that right?"
                )
                choices = [
                    f"Yes — {resolved_goal} (Beginner, 60 min/day)",
                    f"Yes — {resolved_goal} (Intermediate, 60 min/day)",
                    "Let me change the goal or daily time",
                ]

    return {
        "normalized_text": norm_text,
        "corrections": norm_res["corrections"],
        "language": norm_res["language"],
        "roman_urdu_enabled": norm_res["roman_urdu_enabled"],
        "intent": intent,
        "confidence": conf,
        "scores": route["scores"],
        "resolved_goal": resolved_goal,
        "kb_exists": bool(kb_data.get("exists")),
        "kb_matches": kb_data.get("matches") or [],
        "needs_clarification": needs_clarification,
        "run_tools": not needs_clarification,
        "clarification_question": question,
        "choices": choices,
    }
