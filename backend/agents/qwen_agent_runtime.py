"""Multi-step agentic runtime loop for fine-tuned Hunar-Qwen2.5.

Connects:
- Hybrid RAG intelligence (`hunar_ml.rag`)
- Validated deterministic tools (`tools.tool_registry` + callbacks)
- Hunar-Qwen client (`hunar_lm.serve.qwen_client`)
- URL grounding post-processor (`tools.postprocess`)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

from hunar_ml.llama_client import (
    _default_qwen_timeout,
    mark_qwen_unreachable,
    qwen_base_url,
    qwen_health_status,
    qwen_model_name,
)
from hunar_ml.rag import (
    extract_verified_urls,
    filter_relevant_evidence,
    format_rag_context,
    retrieve_with_live_web,
)
from tools.postprocess import clean_model_text
from tools.tool_registry import validate_tool_call

import os
import re

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from hunar_lm.data.build_qwen_dataset import HUNAR_TOOLS, SYSTEM_PROMPT  # noqa: E402
from hunar_lm.serve.qwen_client import HunarQwenClient, QwenUnavailable  # noqa: E402

_ROMAN_URDU_MARKERS = {
    "assalam", "walaikum", "salam", "aoa", "wslm", "mujhe", "mjhe", "mera", "meri", "mere",
    "kya", "kia", "kaise", "kesy", "kaisy", "kese", "karoon", "karun", "karo", "krna",
    "banna", "bnado", "seekhna", "seekhni", "parh", "parhna", "aata", "nahi", "nhi",
    "haan", "yar", "yaar", "bhai", "samjhao", "smjhao", "samjha", "guide", "karein",
    "aglay", "aaya", "gaya", "sakta", "chahiye", "kaun", "kahan", "kitna", "kitne",
    "ghante", "hafte", "rozana", "aur", "lekin", "bilkul", "ap", "aap", "ho", "hai",
    "hain", "hal", "haal", "theek", "thik", "shukriya", "btao", "batao", "farq",
    "hota", "hoti",
}

_TOOL_INTENT_PATTERNS = (
    r"\b(?:update|set|change|save)\b.*\b(?:profile|goal|skill|skills|minutes|level|time)\b",
    r"\b(?:build|create|generate|make|rebuild|adjust)\b.*\b(?:roadmap|plan|curriculum|schedule)\b",
    r"\b(?:my\s+progress|today'?s?\s+tasks?|what\s+should\s+i\s+(?:study|do)\s+today|streak|mastery|replan|next\s+activity)\b",
    r"\b(?:quiz|score|scored|failed|fail|pass|passed|marks)\b|\b\d{1,3}\s*%",
    r"\b(?:url|urls|link|links|official\s+(?:docs|documentation|website|site|exam|registration|page)|resource\s+link)\b",
)

_CODE_REQUEST_RE = re.compile(
    r"\b(?:write\s+(?:a|an|me)?\s*(?:short\s+)?(?:python|js|javascript|sql|bash|code|function|script|snippet)|"
    r"code\s+example|python\s+(?:snippet|code|script)|javascript\s+snippet|sql\s+query|"
    r"implement\b.*\bin\s+(?:python|javascript|sql)|show\s+me\s+(?:the\s+)?code)\b",
    re.IGNORECASE,
)

_SCHEDULE_MATH_RE = re.compile(
    r"\b(?:how\s+many\s+hours\s+(?:per|a)\s+week|hours\s*(?:/|per|a)\s*week|"
    r"total\s+(?:study\s+)?hours|how\s+many\s+total\s+hours|"
    r"kitne\s+ghante|hafte\s+mein\s+kitne|rozana\s+kitne\s+ghante)\b",
    re.IGNORECASE,
)

_GREETING_PHRASE = (
    r"(?:"
    r"hi+|hello+|hey+|hlo+|yo+|sup+|greetings|"
    r"how\s+(?:are|r)\s+(?:you|u)(?:\s+today|\s+doing)?|"
    r"how(?:'s|\s+is)\s+it\s+going|"
    r"what(?:'s|\s+is)\s+up|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|"
    r"good\s+(?:morning|afternoon|evening|night)|"
    r"thanks?(?:\s+you|\s+a\s+lot)?|thank\s+you(?:\s+so\s+much)?|"
    r"bye+|goodbye|see\s+you|"
    r"salam+|as+alam(?:\s*o\s*alaikum|\s*u\s*alaikum|\s*alaikum)?|aoa|wslm|wa\s*alaikum(?:\s+assalam)?|"
    r"(?:ap|aap)\s+(?:kesy|kaisy|kaise|kese)\s+(?:ho|hain|hen|h)|"
    r"(?:kesy|kaisy|kaise|kese)\s+(?:ho|hain|hen)|"
    r"(?:kya|kia)\s+(?:haal|hal)(?:\s+(?:hai|h|hain|chaal))?|"
    r"(?:sab\s+)?(?:theek|thik)\s+(?:ho|hai|hain)|"
    r"shukriya|jazakallah|allah\s+hafiz|khuda\s+hafiz"
    r")"
)
_GREETING_ADDRESS = r"(?:\s+(?:hunar|there|bhai|yaar|yar|sir|bro|friend))?"
_CASUAL_GREETING_TURN_RE = re.compile(
    rf"^\s*{_GREETING_PHRASE}{_GREETING_ADDRESS}(?:[\s,!?.-]+{_GREETING_PHRASE}{_GREETING_ADDRESS}){{0,3}}[\s?!.,]*$",
    re.IGNORECASE,
)


def _is_casual_greeting(text: str) -> bool:
    return bool(_CASUAL_GREETING_TURN_RE.match(str(text or "").strip()))

_ROMAN_URDU_POLISH_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bPareshan na ho raha hai\b", re.IGNORECASE), "Pareshan na hon"),
    (re.compile(r"\bse shabash hai\b", re.IGNORECASE), "ke liye shabash"),
    (
        re.compile(r"\bmastery barabar 70% se kam nahi rakhe\b", re.IGNORECASE),
        "mastery ke liye kam az kam 70% score zaroori hai",
    ),
    (re.compile(r"\bke khudak parhein\b", re.IGNORECASE), "ka focus session parhein"),
    (re.compile(r"\bek thayeen add karke\b", re.IGNORECASE), "saath mila kar"),
]

# Keep MENTOR_SYSTEM_PROMPT purely in English so English queries never trigger Roman Urdu phrasing.
MENTOR_SYSTEM_PROMPT = (
    "You are Hunar, an expert software & AI career mentor.\n"
    "Rules:\n"
    "1. Answer clearly and directly with concise Markdown and properly indented runnable code blocks when code is requested.\n"
    "2. When the user asks for code or a snippet, ALWAYS include a complete runnable fenced code block (```python ... ```) with helpful comments.\n"
    "3. Never invent, guess, or fabricate URLs. Cite ONLY verified URLs explicitly provided in RAG context.\n"
    "4. Use the learner's profile context and conversation history accurately (including daily study time math)."
)

_ROMAN_URDU_STYLE_HINT = (
    "Reply ONLY in natural, polite Pakistani Roman Urdu (keep technical terms in English). "
    "Use natural phrasing like 'Wa alaikum assalam', 'Alhamdulillah main bilkul theek hoon', 'Pareshan na hon', "
    "and 'Aap ko pehle ... seekhna chahiye'. Never repeat the user's question verbatim or invent awkward Urdu words."
)


def _is_roman_urdu(text: str) -> bool:
    tokens = set(re.findall(r"[a-zA-Z]+", str(text or "").lower()))
    return len(tokens & _ROMAN_URDU_MARKERS) >= 2


def _needs_agent_tools(text: str) -> bool:
    msg = str(text or "").strip().lower()
    if not msg:
        return False
    return any(re.search(pat, msg) for pat in _TOOL_INTENT_PATTERNS)


def _is_code_request(text: str) -> bool:
    return bool(_CODE_REQUEST_RE.search(str(text or "")))


def _is_schedule_math_question(text: str) -> bool:
    return bool(_SCHEDULE_MATH_RE.search(str(text or "")))


def _extract_schedule_numbers(
    text: str,
    history: list[dict[str, str]] | None,
    user_profile: dict[str, Any] | None,
) -> tuple[int, int | None]:
    texts = [str(text or "")]
    for turn in reversed(history or []):
        if isinstance(turn, dict) and turn.get("content"):
            texts.append(str(turn["content"]))

    daily_minutes: int | None = None
    target_days: int | None = None
    for blob in texts:
        if daily_minutes is None:
            m_min = re.search(
                r"\b(\d{2,3})\s*(?:min|mins|minutes?)\s*(?:/|per|each|a)?\s*day\b",
                blob,
                re.IGNORECASE,
            )
            if m_min:
                daily_minutes = max(15, min(600, int(m_min.group(1))))
            else:
                m_hr = re.search(
                    r"\b(\d(?:\.\d+)?)\s*(?:hr|hrs|hour|hours)\s*(?:/|per|each|a)?\s*day\b",
                    blob,
                    re.IGNORECASE,
                )
                if m_hr:
                    daily_minutes = max(15, min(600, round(float(m_hr.group(1)) * 60)))
        if target_days is None:
            m_days = re.search(r"\b(\d{1,3})\s*[- ]?days?\b", blob, re.IGNORECASE)
            if m_days:
                target_days = max(1, int(m_days.group(1)))

    if daily_minutes is None:
        daily_minutes = int((user_profile or {}).get("daily_minutes") or 60)
    return daily_minutes, target_days


def _build_schedule_math_reply(
    daily_minutes: int,
    target_days: int | None,
    *,
    roman_urdu: bool = False,
) -> str:
    weekly_hours = round((daily_minutes * 7) / 60.0, 1)
    daily_hours = round(daily_minutes / 60.0, 2)
    if roman_urdu:
        base = (
            f"Rozana **{daily_minutes} minutes** ({daily_hours:g} hours/day) ke hisaab se "
            f"aap ko har week **{weekly_hours:g} hours/week** study karni hogi."
        )
        if target_days:
            weeks = round(target_days / 7.0, 1)
            total_hours = round((daily_minutes * target_days) / 60.0, 1)
            base += f" Poore **{target_days} days** (~{weeks:g} weeks) mein kul **{total_hours:g} hours** bante hain."
        return base

    base = (
        f"At **{daily_minutes} minutes per day** ({daily_hours:g} hours/day), "
        f"that comes out to **{weekly_hours:g} hours per week**."
    )
    if target_days:
        weeks = round(target_days / 7.0, 1)
        total_hours = round((daily_minutes * target_days) / 60.0, 1)
        base += f" Across **{target_days} days** (~{weeks:g} weeks), that equals **{total_hours:g} total study hours**."
    return base


def _polish_roman_urdu(text: str) -> str:
    out = str(text or "")
    for pat, repl in _ROMAN_URDU_POLISH_RULES:
        out = pat.sub(repl, out)
    return out


def _default_tool_executor(
    name: str,
    arguments: dict[str, Any],
    *,
    user_profile: dict[str, Any] | None = None,
    progress_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic Python tool implementations for Hunar-Qwen agent turns."""
    if name in {"search_hunar_kb", "kb_search", "web_search_verified", "web_search"}:
        query = str(arguments.get("query") or "")
        track = arguments.get("track")
        top_k = int(arguments.get("top_k") or 4)
        hits = retrieve_with_live_web(query, track=track, top_k=top_k)
        return {"results": hits}

    if name == "get_user_profile":
        return dict(user_profile or {"goal": "", "level": "Beginner", "skills": [], "daily_minutes": 60})

    if name == "update_user_profile":
        updated = dict(user_profile or {})
        for key in ("goal", "level", "skills", "daily_minutes", "weaknesses"):
            if key in arguments and arguments[key] is not None:
                updated[key] = arguments[key]
        return {"status": "updated", "profile": updated}

    if name in {"get_user_progress", "recommend_next_activity", "tracker_forecast"}:
        snap = dict(progress_snapshot or {"completion_percent": 0, "skill_mastery_percent": 0, "next_recommended_activity": "Start Phase 1"})
        return snap

    if name == "evaluate_quiz_and_adapt":
        score = int(arguments.get("score") or 0)
        topic_id = str(arguments.get("topic_id") or "")
        missed = list(arguments.get("missed_concepts") or [])
        needs_review = score < 70
        return {
            "topic_id": topic_id,
            "score": score,
            "status": "needs_review" if needs_review else "completed",
            "unlock_next": not needs_review,
            "missed_concepts": missed,
            "recommended_action": (
                f"Revisit {', '.join(missed) or topic_id} and complete 2 targeted exercises before retrying."
                if needs_review
                else f"Mastery verified ({score}%). Proceed to the next topic."
            ),
        }

    if name in {"generate_roadmap_blueprint", "build_roadmap"}:
        goal = str(arguments.get("goal") or (user_profile or {}).get("goal") or "Career Goal")
        hits = retrieve_with_live_web(goal, top_k=5)
        return {
            "status": "blueprint_ready",
            "goal": goal,
            "known_skills_skipped": list(arguments.get("known_skills") or []),
            "rag_candidates": hits,
        }

    if name == "get_topic_workspace":
        topic_id = str(arguments.get("topic_id") or "")
        hits = retrieve_with_live_web(topic_id, top_k=3)
        return {"topic_id": topic_id, "rag_resources": hits}

    return {"status": "ok", "tool": name, "arguments": arguments}


def _django_user_context(user) -> tuple[dict[str, Any], dict[str, Any]]:
    from . import _models
    from roadmaps.mastery import compute_roadmap_mastery_summary

    profile_dict: dict[str, Any] = {}
    progress_dict: dict[str, Any] = {}
    try:
        prof = _models.get_profile(user)
        settings_row = _models.get_settings(user)
        profile_dict = {
            "full_name": prof.full_name,
            "goal": prof.goal,
            "level": prof.level,
            "skills": list(prof.skills or []),
            "identified_weaknesses": list(prof.identified_weaknesses or []),
            "daily_minutes": int(settings_row.daily_minutes or 60),
        }
    except Exception:
        profile_dict = {}
    try:
        active = _models.active_roadmap(user)
        if active is not None:
            progress_dict = compute_roadmap_mastery_summary(user, active)
            progress_dict["roadmap_title"] = active.title
    except Exception:
        progress_dict = {}
    return profile_dict, progress_dict


def make_django_tool_executor(user) -> Callable[[str, dict[str, Any]], dict[str, Any]]:
    """Bind authenticated server-side Django DB tools for a user (never trust user_id from LLM)."""
    from . import _models, tools as db_tools
    from .qwen_roadmap_builder import build_qwen_topic_workspace
    from roadmaps.mastery import compute_roadmap_mastery_summary, grade_and_record_quiz

    def _execute(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "get_user_profile":
            data = db_tools.get_profile(user.id)
            data["daily_minutes"] = int(_models.get_settings(user).daily_minutes or 60)
            return data

        if name == "update_user_profile":
            return db_tools.update_user_profile_from_intake(
                user.id,
                goal=arguments.get("goal"),
                level=arguments.get("level"),
                skills=arguments.get("skills"),
                daily_minutes=arguments.get("daily_minutes"),
                identified_weaknesses=arguments.get("weaknesses"),
            )

        if name in {"search_hunar_kb", "kb_search", "web_search_verified", "web_search"}:
            query = str(arguments.get("query") or "")
            track = arguments.get("track")
            top_k = int(arguments.get("top_k") or 4)
            return {"results": retrieve_with_live_web(query, track=track, top_k=top_k)}

        if name in {"get_user_progress", "recommend_next_activity", "tracker_forecast"}:
            active = _models.active_roadmap(user)
            if active is None:
                return {"status": "no_active_roadmap", "message": "No active roadmap found yet."}
            return compute_roadmap_mastery_summary(user, active)

        if name == "evaluate_quiz_and_adapt":
            active = _models.active_roadmap(user)
            topic_ref = str(arguments.get("topic_id") or arguments.get("topic_title") or "Topic")
            score = int(arguments.get("score") or 0)
            missed = list(arguments.get("missed_concepts") or [])
            if active is None:
                return {
                    "topic": topic_ref,
                    "score": score,
                    "needs_review": score < 70,
                    "missed_concepts": missed,
                }
            return grade_and_record_quiz(
                user,
                active,
                topic_title=topic_ref,
                score=score,
                missed_concepts=missed,
            )

        if name in {"generate_roadmap_blueprint", "build_roadmap"}:
            from .roadmap_engine import build_roadmap

            goal = str(arguments.get("goal") or "").strip() or None
            days = arguments.get("target_days")
            if arguments.get("known_skills") or arguments.get("daily_minutes") or arguments.get("level"):
                db_tools.update_user_profile_from_intake(
                    user.id,
                    goal=goal,
                    skills=arguments.get("known_skills"),
                    daily_minutes=arguments.get("daily_minutes"),
                    level=arguments.get("level"),
                )
            rm = build_roadmap(user, days=days, goal=goal, build_mode="customised")
            return {
                "status": "roadmap_built",
                "roadmap_id": rm.id,
                "title": rm.title,
                "total_days": rm.total_days,
                "skipped_skills": (rm.extras or {}).get("skipped_skills", []),
            }

        if name == "get_topic_workspace":
            topic_id = str(arguments.get("topic_id") or arguments.get("topic_title") or "Topic")
            active = _models.active_roadmap(user)
            goal = active.title if active else ""
            level = _models.get_profile(user).level or "Beginner"
            return build_qwen_topic_workspace(topic_id, goal=goal, level=level)

        return _default_tool_executor(name, arguments)

    return _execute


def run_qwen_agent_turn(
    user_message: str,
    *,
    user: Any | None = None,
    user_profile: dict[str, Any] | None = None,
    progress_snapshot: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
    client: Any | None = None,
    tool_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    max_tool_steps: int = 2,
    allow_live_scrape: bool = False,
    force_direct_mentor: bool = False,
) -> dict[str, Any]:
    """Execute one full Hunar-Qwen RAG + tool-calling + grounded-reply turn (no canned bypasses)."""
    live_mode = client is None
    base_url = ""
    active_client = client
    if active_client is None:
        base_url = qwen_base_url()
        if not base_url:
            raise QwenUnavailable("HUNAR_QWEN_BASE_URL is not configured.")
        status = qwen_health_status(timeout=3.0, use_cache=True)
        if not status.get("reachable"):
            raise QwenUnavailable("Hunar-Qwen server is unreachable.")
        active_client = HunarQwenClient(
            base_url=base_url,
            model=qwen_model_name(),
            timeout=_default_qwen_timeout(),
        )

    def _call_chat(msgs: list[dict[str, Any]], *, tools: Any, temperature: float, max_tokens: int) -> dict[str, Any]:
        try:
            return active_client.chat(
                msgs,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except QwenUnavailable:
            if live_mode:
                mark_qwen_unreachable(base_url)
            raise
        except Exception as exc:
            if live_mode:
                mark_qwen_unreachable(base_url)
                raise QwenUnavailable(str(exc)) from exc
            raise

    if user is not None:
        db_prof, db_prog = _django_user_context(user)
        user_profile = user_profile or db_prof
        progress_snapshot = progress_snapshot or db_prog
        if tool_executor is None:
            tool_executor = make_django_tool_executor(user)

    track_hint = str((user_profile or {}).get("goal") or "").lower().replace(" ", "_") or None
    is_urdu = _is_roman_urdu(user_message)

    # Fast real-model greeting path: skip RAG/tools/scraping, tiny prompt, low max_tokens (~1-2s).
    if _is_casual_greeting(user_message):
        goal = str((user_profile or {}).get("goal") or "General").strip() or "General"
        lang_hint = _ROMAN_URDU_STYLE_HINT if is_urdu else "Reply ONLY in clear, natural English."
        sys_msg = (
            f"You are Hunar, a warm, concise AI career mentor. Learner goal: {goal}. "
            f"{lang_hint} Reply naturally in 1-2 friendly sentences."
        )
        messages: list[dict[str, Any]] = [{"role": "system", "content": sys_msg}]
        for turn in (history or [])[-2:]:
            if not isinstance(turn, dict):
                continue
            t_role = "user" if str(turn.get("role") or "").lower() == "user" else "assistant"
            t_content = str(turn.get("content") or "").strip()
            if t_content:
                messages.append({"role": t_role, "content": t_content[:200]})
        messages.append({"role": "user", "content": user_message})
        resp = _call_chat(messages, tools=None, temperature=0.15, max_tokens=110)
        final_text = str((resp or {}).get("text") or "").strip()
        cleaned = clean_model_text(final_text, {"urls": []})
        if is_urdu:
            cleaned = _polish_roman_urdu(cleaned)
        if not cleaned.strip():
            raise QwenUnavailable("Empty reply from Hunar-Qwen.")
        return {
            "reply": cleaned,
            "tool_calls": [],
            "rag_evidence": [],
            "verified_urls": [],
        }

    is_schedule_math = _is_schedule_math_question(user_message)
    evidence = retrieve_with_live_web(
        user_message,
        track=track_hint,
        top_k=4,
        allow_live_scrape=allow_live_scrape,
    )
    relevant_evidence = filter_relevant_evidence(user_message, evidence)

    # When local RAG doesn't have strong matches for a real query, run parallel RAG + live web scraping
    if (
        live_mode
        and not allow_live_scrape
        and len(relevant_evidence) < 2
        and os.environ.get("HUNAR_ML_OFFLINE") != "1"
        and not is_schedule_math
    ):
        live_merged = retrieve_with_live_web(
            user_message,
            track=track_hint,
            top_k=4,
            allow_live_scrape=True,
            live_timeout=3.0,
        )
        relevant_evidence = filter_relevant_evidence(user_message, live_merged) or live_merged[:2]
        evidence = live_merged

    allowed_urls = extract_verified_urls(evidence)
    schedule_note = ""
    if is_schedule_math:
        daily_mins, target_days = _extract_schedule_numbers(user_message, history, user_profile)
        weekly_hours = round((daily_mins * 7) / 60.0, 1)
        schedule_note = (
            f"\nVerified arithmetic reference: daily_minutes={daily_mins}, "
            f"weekly_hours={weekly_hours:g} hours/week"
        )
        if target_days:
            total_hours = round((daily_mins * target_days) / 60.0, 1)
            schedule_note += f", target_days={target_days}, total_hours={total_hours:g} hours"
        schedule_note += ". Use these exact figures in your reply."

    use_agent_tools = (
        (not force_direct_mentor)
        and (not is_schedule_math)
        and ((not live_mode) or _needs_agent_tools(user_message))
    )

    if not use_agent_tools:
        # Direct Mentor Mode: clean structured explanations, runnable code,
        # language-matched English/Roman Urdu, and grounded RAG snippets without slow tool loops.
        prof = user_profile or {}
        daily_mins = int(prof.get("daily_minutes") or 60)
        weekly_hours = round((daily_mins * 7) / 60.0, 1)
        prof_summary = (
            f"Learner context: Goal={prof.get('goal') or 'General'}, "
            f"Level={prof.get('level') or 'Beginner'}, "
            f"Skills={', '.join(prof.get('skills') or []) or 'none'}, "
            f"DailyMinutes={daily_mins} ({weekly_hours:g} hours/week)."
        )
        lang_hint = _ROMAN_URDU_STYLE_HINT if is_urdu else "Reply ONLY in clear, helpful English."
        rag_note = ""
        if relevant_evidence:
            rag_note = "\n" + format_rag_context(relevant_evidence[:3])

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": f"{MENTOR_SYSTEM_PROMPT}\n{prof_summary}{schedule_note}\n{lang_hint}{rag_note}"},
        ]
        for turn in (history or [])[-4:]:
            if not isinstance(turn, dict):
                continue
            t_role = "user" if str(turn.get("role") or "").lower() == "user" else "assistant"
            t_content = str(turn.get("content") or "").strip()
            if t_content:
                messages.append({"role": t_role, "content": t_content[:400]})
        messages.append({"role": "user", "content": user_message})
        is_code = _is_code_request(user_message)
        resp = _call_chat(
            messages,
            tools=None,
            temperature=0.15,
            max_tokens=480 if is_code else 320,
        )
        final_text = str(resp.get("text") or "").strip()
        if is_code and "```" not in final_text:
            code_followup = _call_chat(
                messages
                + [
                    {"role": "assistant", "content": final_text},
                    {
                        "role": "user",
                        "content": "Provide ONLY the complete runnable fenced code block (```python ... ```) for the request above.",
                    },
                ],
                tools=None,
                temperature=0.15,
                max_tokens=400,
            )
            code_snippet = str((code_followup or {}).get("text") or "").strip()
            if code_snippet:
                final_text = f"{final_text}\n\n{code_snippet}".strip()
        cleaned = clean_model_text(final_text, {"urls": sorted(allowed_urls)})
        if is_urdu:
            cleaned = _polish_roman_urdu(cleaned)
        if not cleaned.strip():
            raise QwenUnavailable("Empty reply from Hunar-Qwen.")
        return {
            "reply": cleaned,
            "tool_calls": [],
            "rag_evidence": relevant_evidence,
            "verified_urls": sorted(extract_verified_urls(relevant_evidence)),
        }

    rag_block = format_rag_context(evidence, user_profile=user_profile)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
    ]
    for turn in (history or [])[-4:]:
        if not isinstance(turn, dict):
            continue
        t_role = "user" if str(turn.get("role") or "").lower() == "user" else "assistant"
        t_content = str(turn.get("content") or "").strip()
        if t_content:
            messages.append({"role": t_role, "content": t_content[:400]})
    messages.append(
        {
            "role": "user",
            "content": f"{rag_block}\n\nUser Message: {user_message}".strip(),
        }
    )

    executed_tools: list[dict[str, Any]] = []
    final_text = ""

    for _step in range(max_tool_steps + 1):
        resp = _call_chat(messages, tools=HUNAR_TOOLS, temperature=0.2, max_tokens=512)
        calls = resp.get("tool_calls") or []
        final_text = str(resp.get("text") or "").strip()

        if not calls or _step >= max_tool_steps:
            break

        # Record assistant tool-call turn and execute each validated tool
        tc_blocks = "\n".join(
            "<tool_call>\n" + json.dumps({"name": c["name"], "arguments": c["arguments"]}, ensure_ascii=False) + "\n</tool_call>"
            for c in calls
        )
        messages.append({"role": "assistant", "content": tc_blocks})

        for call in calls:
            t_name = call["name"]
            t_args = call.get("arguments") or {}
            errs = validate_tool_call(t_name, t_args)
            if errs:
                tool_out: dict[str, Any] = {"error": errs}
            elif tool_executor is not None:
                tool_out = tool_executor(t_name, t_args)
            else:
                tool_out = _default_tool_executor(
                    t_name,
                    t_args,
                    user_profile=user_profile,
                    progress_snapshot=progress_snapshot,
                )

            # Collect any URLs returned inside tool outputs into verified set
            for match_url in _extract_urls_from_obj(tool_out):
                allowed_urls.add(match_url)

            executed_tools.append({"name": t_name, "arguments": t_args, "result": tool_out})
            messages.append({"role": "tool", "content": json.dumps(tool_out, ensure_ascii=False)})

    cleaned = clean_model_text(final_text, {"urls": sorted(allowed_urls)})
    if is_urdu:
        cleaned = _polish_roman_urdu(cleaned)
    if not cleaned.strip():
        raise QwenUnavailable("Empty reply from Hunar-Qwen.")
    return {
        "reply": cleaned,
        "tool_calls": executed_tools,
        "rag_evidence": evidence,
        "verified_urls": sorted(allowed_urls),
    }


def _extract_urls_from_obj(obj: Any) -> list[str]:
    text = json.dumps(obj, ensure_ascii=False)
    import re

    return [u.rstrip(".,;:") for u in re.findall(r"https?://[^\s)\]}\"'>,;]+", text)]
