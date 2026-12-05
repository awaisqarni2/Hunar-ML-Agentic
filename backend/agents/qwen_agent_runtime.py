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
from hunar_ml.rag import extract_verified_urls, format_rag_context, retrieve_rag_evidence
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
        hits = retrieve_rag_evidence(query, track=track, top_k=top_k)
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
        hits = retrieve_rag_evidence(goal, top_k=5)
        return {
            "status": "blueprint_ready",
            "goal": goal,
            "known_skills_skipped": list(arguments.get("known_skills") or []),
            "rag_candidates": hits,
        }

    if name == "get_topic_workspace":
        topic_id = str(arguments.get("topic_id") or "")
        hits = retrieve_rag_evidence(topic_id, top_k=3)
        return {"topic_id": topic_id, "rag_resources": hits}

    return {"status": "ok", "tool": name, "arguments": arguments}


def run_qwen_agent_turn(
    user_message: str,
    *,
    user_profile: dict[str, Any] | None = None,
    progress_snapshot: dict[str, Any] | None = None,
    client: Any | None = None,
    tool_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    max_tool_steps: int = 2,
) -> dict[str, Any]:
    """Execute one full Hunar-Qwen RAG + tool-calling + grounded-reply turn."""
    active_client = client
    if active_client is None:
        base_url = qwen_base_url()
        if not base_url:
            raise RuntimeError("HUNAR_QWEN_BASE_URL is not configured.")
        active_client = HunarQwenClient(base_url=base_url, model=qwen_model_name(), timeout=30)

    track_hint = str((user_profile or {}).get("goal") or "").lower().replace(" ", "_") or None
    evidence = retrieve_rag_evidence(user_message, track=track_hint, top_k=4)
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
