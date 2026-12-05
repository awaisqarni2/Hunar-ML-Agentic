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

from hunar_ml.llama_client import qwen_base_url, qwen_model_name
from hunar_ml.rag import extract_verified_urls, format_rag_context, retrieve_with_live_web
from tools.postprocess import clean_model_text
from tools.tool_registry import validate_tool_call

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from hunar_lm.data.build_qwen_dataset import HUNAR_TOOLS, SYSTEM_PROMPT  # noqa: E402
from hunar_lm.serve.qwen_client import HunarQwenClient  # noqa: E402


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
    client: Any | None = None,
    tool_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    max_tool_steps: int = 2,
    allow_live_scrape: bool = True,
) -> dict[str, Any]:
    """Execute one full Hunar-Qwen RAG + tool-calling + grounded-reply turn."""
    active_client = client
    if active_client is None:
        base_url = qwen_base_url()
        if not base_url:
            raise RuntimeError("HUNAR_QWEN_BASE_URL is not configured.")
        active_client = HunarQwenClient(base_url=base_url, model=qwen_model_name(), timeout=30)

    if user is not None:
        db_prof, db_prog = _django_user_context(user)
        user_profile = user_profile or db_prof
        progress_snapshot = progress_snapshot or db_prog
        if tool_executor is None:
            tool_executor = make_django_tool_executor(user)

    track_hint = str((user_profile or {}).get("goal") or "").lower().replace(" ", "_") or None
    evidence = retrieve_with_live_web(
        user_message,
        track=track_hint,
        top_k=4,
        allow_live_scrape=allow_live_scrape,
    )
    allowed_urls = extract_verified_urls(evidence)
    rag_block = format_rag_context(evidence, user_profile=user_profile)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"{rag_block}\n\nUser Message: {user_message}".strip(),
        },
    ]

    executed_tools: list[dict[str, Any]] = []
    final_text = ""

    for _step in range(max_tool_steps + 1):
        resp = active_client.chat(messages, tools=HUNAR_TOOLS, temperature=0.25, max_tokens=768)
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
