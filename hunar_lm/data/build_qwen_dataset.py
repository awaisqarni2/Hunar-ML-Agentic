"""Multi-task bilingual (English + Roman Urdu) Qwen2.5 SFT dataset builder.

Generates 4,500-5,500 high-diversity ChatML + Hermes <tool_call> conversations
from `verified_kb_v3.json` and `scraped_web_knowledge.jsonl`, validates every
sample against strict JSON, URL-grounding, and hygiene gates, and writes
stratified train/val/test splits.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from hunar_lm.data.gate5_builders import (
    build_coaching_chat_samples,
    build_module_overview_samples,
    build_module_topics_samples,
    build_outline_brief_samples,
    build_tool_sequence_samples,
    build_topic_mcq_samples,
    build_topic_reexplain_samples,
    build_topic_teach_samples,
)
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
from hunar_lm.data.split_guard import (
    assert_no_leakage,
    dedupe_intra_split_minhash,
    dedupe_splits_exact_and_minhash,
    split_roadmaps_and_docs,
)
from hunar_lm.data.tavily_corpus import load_corpus_by_split
from hunar_lm.data.v2_builders import build_v2_dataset_records
from hunar_lm.prompts import assert_prompt_matches_registry, get_prompt

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "hunar_lm" / "data"
VERIFIED_KB_JSON = DATA_DIR / "verified_kb_v3.json"
SCRAPED_JSONL = DATA_DIR / "scraped_web_knowledge.jsonl"

TRAIN_JSONL = DATA_DIR / "qwen_sft_train.jsonl"
VAL_JSONL = DATA_DIR / "qwen_sft_val.jsonl"
TEST_JSONL = DATA_DIR / "qwen_sft_test.jsonl"
STATS_JSON = DATA_DIR / "dataset_stats.json"

URL_RE = re.compile(r"https?://[^\s)\]}\"'>,;]+")
TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)

DIRTY_MARKERS = (
    "@currentYear@",
    "@currentyear@",
    "Skip navigation",
    "Avatar image",
    "in order: .",
)

ROMAN_URDU_MARKERS = {
    "aap", "ap", "ke", "ka", "ki", "ko", "mein", "me", "se", "aur", "hai",
    "hain", "karein", "karo", "seekhein", "seekho", "pehle", "phir", "agla",
    "kyunke", "madad", "samjhein", "samjho", "zaroori", "behtar", "roadmap",
    "taraf", "abhi", "waqt", "rozana", "hisab", "nahi", "masla", "mukammal",
}


def _clip_text(text: str, max_chars: int = 240) -> str:
    """Clean citation brackets and clip on sentence/word boundaries."""
    cleaned = re.sub(r"\[\s*\d+\s*\]", "", str(text or ""))
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    window = cleaned[:max_chars]
    min_cut = int(max_chars * 0.55)
    for sep in (". ", "! ", "? "):
        idx = window.rfind(sep)
        if idx >= min_cut:
            return window[: idx + 1].strip()
    cut = window.rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut or window

HUNAR_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_user_profile",
            "description": "Fetch the learner's saved career profile, goal, current skills, level, and daily study minutes.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_user_profile",
            "description": "Save or update learner goal, level, known skills, daily study minutes, or identified weaknesses.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string"},
                    "level": {"type": "string", "enum": ["Beginner", "Intermediate", "Advanced"]},
                    "skills": {"type": "array", "items": {"type": "string"}},
                    "daily_minutes": {"type": "integer"},
                    "weaknesses": {"type": "array", "items": {"type": "string"}},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_hunar_kb",
            "description": "Search Hunar's Hybrid RAG knowledge base for verified concepts, modules, and official doc URLs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "track": {"type": "string"},
                    "top_k": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_roadmap_blueprint",
            "description": "Create a personalized Phase -> Module -> Topic roadmap blueprint skipping already known skills.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string"},
                    "known_skills": {"type": "array", "items": {"type": "string"}},
                    "level": {"type": "string"},
                    "daily_minutes": {"type": "integer"},
                    "target_days": {"type": "integer"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_topic_workspace",
            "description": "Load or build focused study material and 4 learning activities (read, practice, quiz, project) for a topic.",
            "parameters": {
                "type": "object",
                "properties": {
                    "roadmap_id": {"type": "string"},
                    "topic_id": {"type": "string"},
                },
                "required": ["roadmap_id", "topic_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_user_progress",
            "description": "Return learner completion percentage, skill mastery scores, streak, and overdue tasks.",
            "parameters": {
                "type": "object",
                "properties": {"roadmap_id": {"type": "string"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_next_activity",
            "description": "Get the single highest-priority next learning activity based on progress and mastery.",
            "parameters": {
                "type": "object",
                "properties": {"roadmap_id": {"type": "string"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "evaluate_quiz_and_adapt",
            "description": "Evaluate quiz score and missed concepts; trigger needs_review remediation if score < 70%.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic_id": {"type": "string"},
                    "score": {"type": "integer"},
                    "missed_concepts": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["topic_id", "score"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search_verified",
            "description": "Search cached/verified official technical documentation and Wikipedia summaries.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_outline",
            "description": "Generate fast outline_brief phases and module cards (no topics yet).",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string"},
                    "known_skills": {"type": "array", "items": {"type": "string"}},
                    "level": {"type": "string"},
                    "daily_minutes": {"type": "integer"},
                    "target_days": {"type": "integer"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_module_detail",
            "description": "Research and populate a single module's overview, ordered topics, project, and placeholders.",
            "parameters": {
                "type": "object",
                "properties": {
                    "roadmap_id": {"type": "string"},
                    "module_id": {"type": "string"},
                },
                "required": ["roadmap_id", "module_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_module_details",
            "description": "Fetch or trigger on-demand ModuleDetail enrichment (Get details) for a roadmap module.",
            "parameters": {
                "type": "object",
                "properties": {
                    "roadmap_id": {"type": "string"},
                    "module_id": {"type": "string"},
                    "refresh": {"type": "boolean"},
                },
                "required": ["roadmap_id", "module_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "refresh_module",
            "description": "Refresh stale cached module research and video rankings when online.",
            "parameters": {
                "type": "object",
                "properties": {"module_id": {"type": "string"}},
                "required": ["module_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_topic_lesson",
            "description": "Open the cached or newly researched topic lesson, 3 videos, doc placeholders, and 3 MCQs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic_id": {"type": "string"},
                    "module_id": {"type": "string"},
                },
                "required": ["topic_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "youtube_search_rank",
            "description": "Search and rank candidate educational videos into best_overall, quick_overview, and deep_dive slots.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "goal": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_page",
            "description": "Fetch and extract clean text chunks from a verified documentation URL or query when online.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "news_search",
            "description": "Search recent technical/career release updates when online.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_videos",
            "description": "Display verified video placeholders in the learner's module card or topic sidebar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_type": {"type": "string", "enum": ["module", "topic"]},
                    "target_id": {"type": "string"},
                    "video_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["target_type", "target_id", "video_ids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "choose_video",
            "description": "Record the user's selected video and deterministically re-pack remaining Day 1..N schedule.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_type": {"type": "string", "enum": ["module", "topic"]},
                    "target_id": {"type": "string"},
                    "video_id": {"type": "string"},
                },
                "required": ["target_type", "target_id", "video_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_lookup",
            "description": "Fuzzy + alias KB lookup returning matching roadmaps and similarity scores.",
            "parameters": {
                "type": "object",
                "properties": {"goal": {"type": "string"}, "top_k": {"type": "integer"}},
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_search",
            "description": "Search indexed offline KB/RAG chunks and cached lessons.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search fresh web sources via Tavily (or ddgs/RAG fallback) using raw context chunks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer"},
                    "search_depth": {"type": "string"},
                    "offline": {"type": "boolean"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_today_tasks",
            "description": "Fetch today's plan day and carried-over tasks capped at daily_minutes.",
            "parameters": {
                "type": "object",
                "properties": {"user_id": {"type": "integer"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tracker_forecast",
            "description": "Fetch rolling 14-day pace completion forecast, streak, and status.",
            "parameters": {
                "type": "object",
                "properties": {"user_id": {"type": "integer"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "Evaluate arithmetic safely for study schedule or hour calculations.",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    },
]

TOOL_NAMES = {t["function"]["name"] for t in HUNAR_TOOLS}
TOOL_ALLOWED_ARGS = {
    t["function"]["name"]: set((t["function"]["parameters"].get("properties") or {}).keys())
    for t in HUNAR_TOOLS
}
# Ensure shared V2 tool args work alongside legacy args in validators
TOOL_ALLOWED_ARGS["fetch_page"].update({"urls", "offline"})
TOOL_ALLOWED_ARGS["youtube_search_rank"].update({"query", "goal", "max_results"})
TOOL_ALLOWED_ARGS["get_topic_lesson"].update({"topic", "module", "goal", "level"})

SYSTEM_PROMPT = get_prompt("core", compact=True)
SYSTEM_WITH_TOOLS = SYSTEM_PROMPT


def _en(val: Any) -> str:
    if isinstance(val, dict):
        return str(val.get("en") or val.get("ur_rom") or "").strip()
    return str(val or "").strip()


def _tc(name: str, arguments: dict[str, Any]) -> str:
    return "<tool_call>\n" + json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False) + "\n</tool_call>"


def _load_inputs() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    kb_data = json.loads(VERIFIED_KB_JSON.read_text(encoding="utf-8"))
    roadmaps = kb_data.get("roadmaps") or []
    scraped_docs: list[dict[str, Any]] = []
    if SCRAPED_JSONL.exists():
        for line in SCRAPED_JSONL.read_text(encoding="utf-8").splitlines():
            if line.strip():
                scraped_docs.append(json.loads(line))
    return roadmaps, scraped_docs


def _collect_roadmap_modules(rm: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for phase in rm.get("phases") or []:
        for mod in phase.get("modules") or []:
            pairs.append((phase, mod))
    return pairs


def _extract_urls_from_module(mod: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for bucket in (mod.get("docs") or []) + (mod.get("videos") or []):
        if isinstance(bucket, dict):
            u = str(bucket.get("url") or "").strip()
            if u.startswith(("http://", "https://")) and u not in urls:
                urls.append(u)
    return urls[:4]


def _build_tool_calling_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 1400,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    levels = ["Beginner", "Intermediate", "Advanced"]
    daily_opts = [30, 45, 60, 90, 120]
    days_opts = [42, 60, 84, 90, 120]

    goal_templates = [
        "I want to become a {goal}. I already know {known} and can study {mins} minutes daily.",
        "Build a {days}-day personalized roadmap for {goal}. My level is {level} and I know {known}.",
        "Update my profile: target role {goal}, level {level}, daily time {mins} min, skills {known}.",
        "Check my progress on {goal} and tell me what to learn next.",
        "Explain {topic} in {goal} using verified resources.",
        "I scored {score}% on the {topic} quiz and struggled with {weak}. Should I move forward?",
        "Search Hunar KB for {topic} in {goal}.",
        "Verify latest documentation on {topic} for my {goal} track.",
        "Open the learning workspace and activities for {topic} in {goal}.",
        "Show my saved profile, known skills, and daily study minutes for {goal}.",
    ]

    docs_by_track: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in scraped_docs:
        docs_by_track[d.get("track", "general")].append(d)

    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        rm_id = rm["id"]
        goal = _en(rm["title"])
        mod_pairs = _collect_roadmap_modules(rm)
        if not mod_pairs:
            continue
        phase, mod = rng.choice(mod_pairs)
        mod_title = _en(mod["title"])
        topics = mod.get("topics") or []
        topic = rng.choice(topics) if topics else {"id": f"{mod['id']}-1", "title": mod_title}
        topic_title = _en(topic.get("title") or mod_title)
        topic_id = str(topic.get("id") or f"{mod['id']}-1")

        # Pick 1-2 known skills from earlier modules
        candidate_skills = [_en(m["title"]) for _, m in mod_pairs[: min(4, len(mod_pairs))]]
        known_list = rng.sample(candidate_skills, k=min(len(candidate_skills), rng.choice([1, 2])))
        known_str = ", ".join(known_list)
        level = rng.choice(levels)
        mins = rng.choice(daily_opts)
        days = rng.choice(days_opts)
        score = rng.choice([45, 55, 65, 85, 92])
        weak = topic_title

        scenario = idx % 10
        doc_pool = docs_by_track.get(rm_id) or scraped_docs
        doc = rng.choice(doc_pool) if doc_pool else None

        if scenario == 0:
            # Multi-turn: update_user_profile -> tool result -> assistant confirms & offers roadmap
            user_msg = goal_templates[2].format(goal=goal, level=level, mins=mins, known=known_str)
            tc_str = _tc(
                "update_user_profile",
                {"goal": goal, "level": level, "skills": known_list, "daily_minutes": mins},
            )
            tool_resp = json.dumps(
                {"status": "updated", "goal": goal, "level": level, "skills": known_list, "daily_minutes": mins}
            )
            final_reply = (
                f"Your profile is updated: target role **{goal}** ({level}), {mins} minutes/day, "
                f"with existing skills ({known_str}) recorded so your roadmap skips them. "
                "Would you like me to generate your personalized roadmap blueprint now?"
            )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc_str},
                {"role": "tool", "content": tool_resp},
                {"role": "assistant", "content": final_reply},
            ]
        elif scenario == 1:
            # Single-turn generate_roadmap_blueprint
            user_msg = goal_templates[1].format(days=days, goal=goal, level=level, known=known_str)
            tc_str = _tc(
                "generate_roadmap_blueprint",
                {
                    "goal": goal,
                    "known_skills": known_list,
                    "level": level,
                    "daily_minutes": mins,
                    "target_days": days,
                },
            )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc_str},
            ]
        elif scenario == 2:
            # Multi-turn: get_user_progress -> recommend_next_activity -> grounded reply
            user_msg = goal_templates[3].format(goal=goal)
            tc1 = _tc("get_user_progress", {"roadmap_id": rm_id})
            comp_pct = rng.choice([28, 42, 56, 70])
            mastery_pct = rng.choice([52, 64, 78, 86])
            tool_r1 = json.dumps(
                {
                    "roadmap_id": rm_id,
                    "completion_percent": comp_pct,
                    "skill_mastery_percent": mastery_pct,
                    "current_phase": _en(phase["title"]),
                    "next_recommended_activity": f"Practice: {topic_title}",
                }
            )
            reply = (
                f"On your **{goal}** roadmap, completion is **{comp_pct}%** and skill mastery is **{mastery_pct}%** "
                f"(currently in **{_en(phase['title'])}**). "
                f"Your next recommended activity is **Practice: {topic_title}**."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
                {"role": "tool", "content": tool_r1},
                {"role": "assistant", "content": reply},
            ]
        elif scenario == 3:
            # Multi-turn RAG search_hunar_kb -> grounded explanation citing ONLY returned URL
            user_msg = goal_templates[4].format(topic=topic_title, goal=goal)
            tc1 = _tc("search_hunar_kb", {"query": f"{topic_title} {goal}", "track": rm_id, "top_k": 3})
            if doc:
                res_title = doc["title"]
                res_url = doc["url"]
                res_snippet = _clip_text(doc["summary"], 240)
            else:
                urls = _extract_urls_from_module(mod)
                res_title = mod_title
                res_url = urls[0] if urls else ""
                res_snippet = _clip_text(_en(mod.get("description")), 240)
            tool_r1 = json.dumps(
                [{"title": res_title, "url": res_url, "snippet": res_snippet}],
                ensure_ascii=False,
            )
            cite = f" Reference: {res_title} ({res_url})." if res_url else ""
            reply = f"**{topic_title}** is a core concept in {goal}: {res_snippet}{cite}"
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
                {"role": "tool", "content": tool_r1},
                {"role": "assistant", "content": reply},
            ]
        elif scenario == 4:
            # Multi-turn evaluate_quiz_and_adapt
            user_msg = goal_templates[5].format(score=score, topic=topic_title, weak=weak)
            tc1 = _tc("evaluate_quiz_and_adapt", {"topic_id": topic_id, "score": score, "missed_concepts": [weak]})
            needs_review = score < 70
            tool_r1 = json.dumps(
                {
                    "topic_id": topic_id,
                    "score": score,
                    "status": "needs_review" if needs_review else "completed",
                    "unlock_next": not needs_review,
                    "recommended_action": f"Revisit {weak} and solve 2 targeted exercises" if needs_review else f"Advance to next topic after {topic_title}",
                }
            )
            if needs_review:
                reply = (
                    f"You scored **{score}%** on **{topic_title}**, which is below the 70% mastery threshold. "
                    f"I marked it **Needs Review** and paused the next phase unlock. Next recommended step: revisit **{weak}** and complete 2 targeted exercises before retaking the quiz."
                )
            else:
                reply = (
                    f"Great work—**{score}%** passes the 70% mastery bar for **{topic_title}**. "
                    f"You can now advance to the next topic in **{_en(phase['title'])}**."
                )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
                {"role": "tool", "content": tool_r1},
                {"role": "assistant", "content": reply},
            ]
        elif scenario == 5:
            # Single-turn profile + roadmap intent
            user_msg = goal_templates[0].format(goal=goal, known=known_str, mins=mins)
            tc1 = _tc(
                "update_user_profile",
                {"goal": goal, "skills": known_list, "daily_minutes": mins},
            )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
            ]
        elif scenario == 6:
            # Single-turn get_topic_workspace
            user_msg = goal_templates[8].format(topic=topic_title, goal=goal)
            tc1 = _tc("get_topic_workspace", {"roadmap_id": rm_id, "topic_id": topic_id})
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
            ]
        elif scenario == 7:
            # Single-turn recommend_next_activity
            user_msg = f"What is my single next recommended activity on {goal}?"
            tc1 = _tc("recommend_next_activity", {"roadmap_id": rm_id})
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
            ]
        elif scenario == 8:
            # Single-turn web_search_verified
            q_topic = doc["topic"] if doc else topic_title
            user_msg = goal_templates[7].format(topic=q_topic, goal=goal)
            tc1 = _tc("web_search_verified", {"query": f"{q_topic} official documentation"})
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
            ]
        else:
            # Single-turn get_user_profile
            user_msg = goal_templates[9].format(goal=goal)
            tc1 = _tc("get_user_profile", {})
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc1},
            ]

        samples.append(
            {
                "task_type": "tool_calling",
                "language": "en",
                "track": rm_id,
                "messages": msgs,
            }
        )
    return samples


def _build_roadmap_blueprint_samples(
    roadmaps: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 1800,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    levels = ["Beginner", "Intermediate", "Advanced"]
    daily_opts = [30, 45, 60, 90, 120]
    days_opts = [42, 60, 84, 90, 120]
    bio_prompts = [
        ("Final-year CS student preparing for technical interviews and portfolio projects.", "Give me a deep topic-by-topic study plan with hands-on projects."),
        ("Working professional transitioning careers in limited evening hours.", "Prioritize practical workflows, how to learn each module, and core subtopics cleanly."),
        ("Self-taught learner aiming for production-ready industry competence.", "Include exact main topics, key mechanics, and verified references for each module."),
        ("Team lead upskilling rapidly ahead of an upcoming cross-functional initiative.", "Focus on real decision frameworks, execution depth, and measurable milestones."),
        ("Freelancer expanding into higher-paying client deliverables.", "Emphasize end-to-end portfolio proof, testing/QA habits, and core fundamentals."),
    ]

    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        rm_id = rm["id"]
        goal = _en(rm["title"])
        phases = rm.get("phases") or []
        all_mods = [(p, m) for p in phases for m in (p.get("modules") or [])]
        if len(all_mods) < 2:
            continue

        level = rng.choice(levels)
        mins = rng.choice(daily_opts)
        days = rng.choice(days_opts)
        user_bio, user_custom_prompt = rng.choice(bio_prompts)

        # Skip known modules (when track has >=5 modules) or known Phase-1 sub-topics (preserving 3-5 full phases)
        known_topic_lower: set[str] = set()
        if len(all_mods) >= 5:
            num_known = 2 if level in {"Intermediate", "Advanced"} else 1
            known_titles = [_en(m["title"]) for _, m in all_mods[:num_known]]
            known_lower = {k.lower() for k in known_titles}
        elif idx % 3 != 0 and (all_mods[0][1].get("topics") or []) and len(all_mods[0][1].get("topics") or []) >= 2:
            t0 = _en(all_mods[0][1]["topics"][0].get("title"))
            known_titles = [t0]
            known_lower = set()
            known_topic_lower = {t0.lower()}
        else:
            known_titles = [_en(all_mods[0][1]["title"])]
            known_lower = {known_titles[0].lower()}

        remaining_mods = [m for _, m in all_mods if _en(m["title"]).lower() not in known_lower]
        focus_weak = _en(remaining_mods[0]["title"]) if remaining_mods and idx % 3 == 0 else ""

        rag_lines: list[str] = []
        blueprint_phases: list[dict[str, Any]] = []
        skipped_skills = [
            {"skill": k, "skip_reason": f"Already mastered per learner profile ({level})."}
            for k in known_titles
        ]

        for p_idx, p in enumerate(phases[:5]):
            p_title = _en(p["title"])
            p_obj = _clip_text(_en(p.get("objective") or p.get("description") or f"Master {p_title} for {goal}."), 160)
            kept_modules: list[dict[str, Any]] = []
            for mod in (p.get("modules") or [])[:4]:
                m_title = _en(mod["title"])
                how_to = _clip_text(str(mod.get("how_to_learn") or _en(mod.get("description") or "")), 180)
                if not how_to:
                    how_to = f"Study core principles of {m_title}, complete isolated drills, and ship a small verifiable artifact."
                urls = _extract_urls_from_module(mod)
                topics_raw = (mod.get("topics") or [])[:5]
                topic_objs: list[dict[str, Any]] = []
                rag_topic_bits: list[str] = []
                for t in topics_raw:
                    t_title = _en(t.get("title"))
                    t_det = _clip_text(str(t.get("details") or _en(t.get("description") or f"Core mechanics and practical use of {t_title}")), 140)
                    t_min = int(t.get("est_minutes") or 40)
                    if t_title:
                        rag_topic_bits.append(f"{t_title} ({t_det})")
                        if t_title.lower() not in known_topic_lower:
                            topic_objs.append({"title": t_title, "details": t_det, "est_minutes": t_min})

                rag_lines.append(
                    f"- {p_title} | {mod['id']}: {m_title} | how_to_learn: {how_to} | "
                    f"topics: {'; '.join(rag_topic_bits)} | urls: {', '.join(urls[:2]) if urls else 'none'}"
                )
                if m_title.lower() in known_lower:
                    continue
                if topic_objs:
                    raw_hours = int(mod.get("est_hours") or 0)
                    est_hours = raw_hours if raw_hours >= 4 else max(5, min(14, len(topic_objs) * 2 + p_idx))
                    kept_modules.append(
                        {
                            "id": str(mod["id"]),
                            "title": m_title,
                            "est_hours": est_hours,
                            "how_to_learn": how_to,
                            "resource_urls": urls[:2],
                            "topics": topic_objs,
                        }
                    )
            if kept_modules:
                blueprint_phases.append(
                    {
                        "id": str(p["id"]),
                        "title": p_title,
                        "objective": p_obj,
                        "milestone": str(p.get("milestone") or f"Pass {p_title} practical checks (>=70%)."),
                        "modules": kept_modules,
                    }
                )

        if not blueprint_phases:
            continue

        weak_line = f" | FocusWeaknesses={json.dumps([focus_weak])}" if focus_weak else ""
        user_prompt = (
            f"Generate a detailed, personalized roadmap blueprint JSON for this learner.\n"
            f"Profile: Goal={goal} | Level={level} | DailyMinutes={mins} | TargetDays={days} | "
            f"KnownSkills={json.dumps(known_titles)}{weak_line}\n"
            f"UserDescription: {user_bio}\n"
            f"UserPrompt: {user_custom_prompt}\n"
            f"Skip modules the learner already knows, include concrete how_to_learn guidance and detailed topics per module, "
            f"and use ONLY URLs from the RAG candidates below:\n"
            + "\n".join(rag_lines)
        )
        pers_summary = (
            f"Tailored a {days}-day {goal} roadmap at {mins} min/day for a {level} learner ({user_bio}). "
            f"Skipped {', '.join(known_titles)} as already known"
            + (f" and prioritized deeper practice on {focus_weak}." if focus_weak else " to accelerate time to mastery.")
        )
        assistant_json = {
            "career_goal": goal,
            "roadmap_title": f"Personalized {goal} Roadmap",
            "target_days": days,
            "daily_minutes": mins,
            "personalization_summary": pers_summary,
            "skipped_skills": skipped_skills,
            "phases": blueprint_phases,
        }
        samples.append(
            {
                "task_type": "roadmap_blueprint",
                "language": "en",
                "track": rm_id,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": json.dumps(assistant_json, ensure_ascii=False)},
                ],
            }
        )
    return samples


_DOMAIN_MCQ_BANKS: dict[str, list[dict[str, Any]]] = {
    "ml_ai": [
        {
            "q": "Why do we fit scalers and encoders ONLY on the training split instead of the entire dataset before splitting?",
            "good": "To prevent data leakage from validation/test statistics into training",
            "bad": ["To double the size of the test set automatically", "To bypass hyperparameter tuning completely"],
            "why": "Computing mean/std or encodings across test rows leaks unseen distribution information and inflates evaluation metrics.",
        },
        {
            "q": "Which symptom clearly indicates overfitting in a supervised learning model?",
            "good": "Very high training accuracy paired with sharply lower validation accuracy",
            "bad": ["Identically low accuracy on both training and validation splits", "Training loss staying constant above baseline from epoch 0"],
            "why": "Overfitting happens when a model memorizes training noise and fails to generalize to unseen data.",
        },
        {
            "q": "When classifying a rare fraud event (2% positive class), which metric pair is more informative than raw accuracy?",
            "good": "Precision, Recall, and PR-AUC / F1-score",
            "bad": ["Mean Squared Error and R-squared", "Raw training token throughput alone"],
            "why": "With imbalanced classes, predicting the majority class yields 98% accuracy while missing every fraud case.",
        },
        {
            "q": "What is the main operational difference between Bagging (Random Forest) and Boosting (XGBoost/LightGBM)?",
            "good": "Bagging trains trees independently in parallel to cut variance, while Boosting trains trees sequentially to correct prior errors",
            "bad": ["Bagging only works on image pixels while Boosting only works on audio", "Boosting removes the need for any train/validation split"],
            "why": "Random Forests average parallel trees (variance reduction), whereas Gradient Boosting fits each tree to residual errors.",
        },
        {
            "q": "Why use `stratify=y` inside `train_test_split` on a classification dataset?",
            "good": "To preserve the same class label proportions across both train and test sets",
            "bad": ["To convert categorical string labels into floating-point tensors", "To sort rows alphabetically before gradient descent"],
            "why": "Stratification prevents small test splits from accidentally missing minority classes.",
        },
    ],
    "python_backend": [
        {
            "q": "Why should REST API handlers validate request payloads with schemas/serializers before hitting the database?",
            "good": "To reject malformed input early with clear 400 errors and protect data integrity",
            "bad": ["To automatically disable SQL indexes during writes", "To allow clients to skip authentication headers"],
            "why": "Input validation enforces types, bounds, and required fields at the API boundary.",
        },
        {
            "q": "Which HTTP status code properly indicates that the client sent valid syntax, is authenticated, yet lacks permission for the resource?",
            "good": "403 Forbidden",
            "bad": ["201 Created", "502 Bad Gateway"],
            "why": "401 means unauthenticated; 403 means authenticated but unauthorized; 404 hides cross-tenant existence.",
        },
        {
            "q": "How does database connection pooling improve backend API throughput under load?",
            "good": "It reuses open DB connections instead of paying TCP/auth handshake overhead per request",
            "bad": ["It deletes historical migrations after each SELECT query", "It runs JavaScript bundling inside PostgreSQL"],
            "why": "Opening fresh sockets per HTTP request creates latency spikes and exhausts DB limits.",
        },
        {
            "q": "When should password hashes be verified in an authentication endpoint?",
            "good": "Using constant-time adaptive hashing (Argon2/bcrypt/PBKDF2), never storing plaintext or reversible encryption",
            "bad": ["Using plain MD5 so passwords can be compared in SQL WHERE clauses", "Encoding passwords with Base64 inside localStorage"],
            "why": "Adaptive salted hashes resist rainbow tables and brute-force attacks.",
        },
        {
            "q": "What causes the N+1 query problem in an ORM like Django, and how is it fixed?",
            "good": "Looping over related objects lazily triggers extra queries; fix with select_related / prefetch_related",
            "bad": ["Using primary keys on tables triggers extra migrations; fix by removing foreign keys", "Returning JSON instead of HTML doubles query count; fix with raw strings"],
            "why": "Eager loading joins or batches related rows in 1-2 queries instead of 1+N.",
        },
    ],
    "frontend_web": [
        {
            "q": "Why does React require stable, unique `key` props when rendering a list of components?",
            "good": "So reconciliation can track inserted, moved, and removed items without corrupting component state",
            "bad": ["To encrypt props sent over WebSockets automatically", "To bypass CSS cascade specificity rules"],
            "why": "Array index keys break input focus and state when items are reordered or filtered.",
        },
        {
            "q": "What is the purpose of returning a cleanup function inside React's `useEffect`?",
            "good": "To cancel timers, subscriptions, or in-flight fetches on unmount and avoid memory leaks",
            "bad": ["To compile JSX templates into WebAssembly bytecode", "To permanently freeze component state after the first render"],
            "why": "Cleaning up listeners and AbortControllers avoids stale state updates on unmounted views.",
        },
        {
            "q": "Which semantic HTML practice improves both screen-reader accessibility and keyboard navigation?",
            "good": "Using native `<button>`, `<nav>`, `<main>`, and `<label htmlFor>` elements with focus states",
            "bad": ["Replacing all links and buttons with clickable `<div>` tags lacking roles", "Hiding all form labels with `display: none` and no aria-label"],
            "why": "Native semantic elements provide built-in keyboard focus, Enter/Space activation, and assistive roles.",
        },
        {
            "q": "Why lift shared state to the nearest common parent or store instead of duplicating it across sibling components?",
            "good": "To keep a single source of truth so views never drift out of sync",
            "bad": ["To force full page reloads on every keystroke", "To prevent Axios from sending Authorization headers"],
            "why": "Duplicated copies of mutable state cause stale UI bugs.",
        },
        {
            "q": "What does debouncing a search input accomplish in a React frontend?",
            "good": "Delays firing API requests until the user pauses typing, cutting wasted network calls",
            "bad": ["Stores JWT refresh tokens inside URL query parameters", "Disables browser caching for static CSS assets"],
            "why": "Debouncing prevents flooding the backend on every single character typed.",
        },
    ],
    "data_sql": [
        {
            "q": "What is the difference between `WHERE` and `HAVING` in a SQL aggregation query?",
            "good": "`WHERE` filters individual rows before grouping, whereas `HAVING` filters grouped aggregates after `GROUP BY`",
            "bad": ["`WHERE` only works on strings while `HAVING` only works on timestamps", "`HAVING` deletes rows permanently from the base table"],
            "why": "Aggregate functions like `COUNT(*) > 5` cannot run in `WHERE` because groups do not exist yet.",
        },
        {
            "q": "When should you use a `LEFT JOIN` instead of an `INNER JOIN`?",
            "good": "When you must retain all rows from the left table even if no matching row exists on the right",
            "bad": ["When you want the Cartesian product of every row pair", "When joining two tables that share no columns at all"],
            "why": "LEFT JOIN keeps unmatched primary records with NULLs for missing right-side columns.",
        },
        {
            "q": "Why can adding B-tree indexes to a read-heavy column speed up SELECT queries yet slightly slow down INSERT/UPDATE?",
            "good": "Lookups use sorted tree traversal, while writes must keep the index structure updated",
            "bad": ["Indexes rewrite the SQL syntax into Python loops", "Indexes automatically drop foreign key constraints on insert"],
            "why": "Every index accelerates reads in O(log n) at the cost of extra write maintenance.",
        },
        {
            "q": "What advantage do window functions (`ROW_NUMBER() OVER (...)`) have over `GROUP BY`?",
            "good": "They compute rankings or running totals without collapsing individual detail rows",
            "bad": ["They bypass permissions on read-only database replicas", "They compress CSV exports into Parquet files directly"],
            "why": "Window functions preserve row granularity while calculating group-level partitions.",
        },
    ],
    "devops_cloud": [
        {
            "q": "Why use multi-stage Docker builds for production backend services?",
            "good": "To keep compilers/build tools out of the final runtime image, shrinking image size and attack surface",
            "bad": ["To run multiple unrelated databases inside a single PID 1 shell", "To replace environment variables with hardcoded root passwords"],
            "why": "Copying only compiled wheels/artifacts into a slim base image makes deployments smaller and safer.",
        },
        {
            "q": "What is the difference between a Kubernetes `livenessProbe` and `readinessProbe`?",
            "good": "Readiness removes an unready pod from Service traffic; liveness restarts a deadlocked container",
            "bad": ["Liveness encrypts TLS certs while readiness builds Dockerfiles", "Readiness deletes persistent volumes on rolling updates"],
            "why": "Confusing the two causes Kubernetes to restart pods unnecessarily during startup or DB hiccups.",
        },
        {
            "q": "Why keep infrastructure defined as code (Terraform/IaC) instead of clicking through cloud consoles manually?",
            "good": "Changes become versioned, peer-reviewed, repeatable, and drift-detectable across environments",
            "bad": ["IaC gives free unlimited GPU quota automatically", "IaC eliminates the need for network firewalls and IAM roles"],
            "why": "Declarative IaC prevents snowflake servers and makes staging match production.",
        },
        {
            "q": "What does the principle of least privilege require for cloud IAM roles?",
            "good": "Granting each service only the exact actions and resources it needs, nothing broader",
            "bad": ["Sharing one AdministratorAccess key across all developers", "Storing AWS access keys inside public Git repositories"],
            "why": "Scoped IAM policies contain blast radius if a container or token is compromised.",
        },
    ],
    "cybersecurity": [
        {
            "q": "What is the most reliable defense against SQL injection in backend database queries?",
            "good": "Parameterized queries / prepared statements (or safe ORM bindings), never string concatenation",
            "bad": ["Hiding error stack traces in CSS stylesheets", "Base64-encoding SQL keywords on the frontend"],
            "why": "Parameterization separates SQL code structure from untrusted user data.",
        },
        {
            "q": "How does Content Security Policy (CSP) help mitigate Cross-Site Scripting (XSS)?",
            "good": "By restricting which script origins and inline scripts the browser is permitted to execute",
            "bad": ["By compressing PNG assets before upload", "By replacing HTTPS certificates with self-signed keys"],
            "why": "Even if malicious markup slips in, strict CSP blocks unauthorized script execution.",
        },
        {
            "q": "Why enforce per-object ownership checks (`user=request.user`) on backend API routes instead of relying on hidden frontend buttons?",
            "good": "To stop Insecure Direct Object Reference (IDOR) when attackers call `/api/<id>/` directly",
            "bad": ["To speed up CSS rendering in Vite builds", "To allow unauthenticated GET requests to modify records"],
            "why": "Client UI checks are trivially bypassed with curl; authorization must run server-side.",
        },
        {
            "q": "Why rotate API tokens and keep `.env` files out of Git history?",
            "good": "Committed secrets remain in git commits even after deletion and can be harvested immediately",
            "bad": ["Git automatically runs `rm -rf` on `.env` during push", "Committed secrets slow down local Python virtual environments"],
            "why": "Git commit history is immutable; leaked tokens must be revoked and excluded via `.gitignore`.",
        },
    ],
    "mobile_flutter": [
        {
            "q": "When should you choose a `StatefulWidget` over a `StatelessWidget` in Flutter?",
            "good": "When the widget manages mutable UI state that triggers `setState()` rebuilds over its lifetime",
            "bad": ["Whenever the widget displays static text or an icon", "To bypass Android/iOS build permissions"],
            "why": "Stateless widgets depend purely on immutable constructor inputs, whereas State objects persist across rebuilds.",
        },
        {
            "q": "Why should heavy JSON parsing or image processing in Flutter move into an `Isolate` (`compute`)?",
            "good": "To keep the main UI thread free so animations stay smooth at 60/120 FPS without frame jank",
            "bad": ["Isolates automatically host PostgreSQL databases on the phone", "Isolates remove the need for `pubspec.yaml` dependencies"],
            "why": "Long synchronous work on the main Dart isolate drops frames.",
        },
        {
            "q": "Why dispose `TextEditingController` and `AnimationController` inside `State.dispose()`?",
            "good": "To release native listeners and prevent memory leaks when the screen pops off the Navigator stack",
            "bad": ["To clear the user's device Wi-Fi cache", "To recompile Dart code to JavaScript dynamically"],
            "why": "Undisposed controllers stay subscribed after routes close.",
        },
        {
            "q": "How does `ListView.builder` differ from putting 500 items inside a single `Column` + `SingleChildScrollView`?",
            "good": "`ListView.builder` lazily creates only visible viewport children, saving RAM and build time",
            "bad": ["`ListView.builder` prohibits scrolling vertically on Android", "`Column` automatically fetches paginated REST APIs"],
            "why": "Lazy item builders avoid instantiating hundreds of off-screen widgets at once.",
        },
    ],
    "cs_dsa": [
        {
            "q": "What precondition is mandatory before applying standard Binary Search on an array?",
            "good": "The array must be sorted according to the comparison key",
            "bad": ["Every element in the array must be an even integer", "The array length must be a prime number"],
            "why": "Halving the search interval in O(log n) relies on monotonic ordering.",
        },
        {
            "q": "Why is a Hash Map preferred over linear array scans for repeated key lookups or two-sum checks?",
            "good": "It cuts average lookup time from O(n) down to O(1)",
            "bad": ["It requires zero RAM regardless of input size", "It sorts keys in-place without hashing"],
            "why": "Trading O(n) space for O(1) expected lookups turns O(n^2) loops into O(n).",
        },
        {
            "q": "When does Breadth-First Search (BFS) guarantee finding the shortest path over Depth-First Search (DFS)?",
            "good": "In an unweighted graph (fewest edges from source to target)",
            "bad": ["Only on negative-weight cycles", "Only when the graph has no edges at all"],
            "why": "BFS explores vertices strictly level-by-level by hop distance.",
        },
        {
            "q": "Why analyze both Time Complexity and Auxiliary Space Complexity when designing an algorithm?",
            "good": "To understand scaling behavior as input N grows and balance CPU speed against memory limits",
            "bad": ["To skip writing unit tests for boundary cases", "Because Python ignores memory usage completely"],
            "why": "Big-O bounds reveal bottlenecks before production datasets expose them.",
        },
    ],
    "general_swe": [
        {
            "q": "Why isolate business logic from HTTP framework views into pure helper functions/services?",
            "good": "Logic becomes easy to unit-test deterministically and reuse across endpoints or background jobs",
            "bad": ["Because Django forbids importing modules inside views", "To prevent JSON serialization from working"],
            "why": "Thin views + testable domain modules keep systems maintainable as requirements grow.",
        },
        {
            "q": "Why run automated regression tests after fixing a production bug?",
            "good": "To confirm the fix works on edge cases and prevent the exact bug from silently returning later",
            "bad": ["To replace version control commits completely", "To skip checking production logs and error codes"],
            "why": "Regression tests lock in verified behavior across future refactors.",
        },
        {
            "q": "What makes a Git pull request easy to review and safe to merge?",
            "good": "Small scoped changes, clear commit/PR explanation, and passing automated tests",
            "bad": ["Bundling 50 unrelated formatting edits with undocumented schema changes", "Committing secrets and compiled caches directly"],
            "why": "Focused PRs reduce merge conflicts and reviewer blind spots.",
        },
        {
            "q": "Why verify technical documentation claims against official primary sources?",
            "good": "Outdated blog snippets often break on newer framework releases or subtle edge cases",
            "bad": ["Official docs are always shorter than 10 words", "Testing code locally never catches syntax errors"],
            "why": "Primary documentation reflects supported APIs and security defaults.",
        },
    ],
    "management_business": [
        {
            "q": "What is the main advantage of enforcing Work-In-Progress (WIP) limits on a Kanban board?",
            "good": "It surfaces bottlenecks immediately and cuts cycle time by reducing constant context switching",
            "bad": ["It bans developers from reviewing pull requests", "It eliminates the need for customer feedback completely"],
            "why": "By Little's Law, limiting concurrent work directly lowers average completion cycle time.",
        },
        {
            "q": "Why separate 'Problem Discovery' from 'Solution Building' in Product Management?",
            "good": "To confirm buyers actually suffer painful frequent problems before spending months coding the wrong thing",
            "bad": ["To forbid engineers from talking to customers", "So PRDs never need measurable success metrics"],
            "why": "Fast customer validation prevents costly engineering waste on low-demand features.",
        },
        {
            "q": "In project scheduling, what defines tasks sitting on the Critical Path?",
            "good": "Tasks with zero schedule slack (float), where any 1-day delay directly delays the project finish date",
            "bad": ["The cheapest optional backlog items", "Tasks assigned only after project sign-off"],
            "why": "Managing float lets project managers prioritize bottlenecks that actually threaten deadlines.",
        },
        {
            "q": "What makes a company strategy real according to Rumelt's Strategy Kernel (Diagnosis, Guiding Policy, Coherent Actions)?",
            "good": "Clear diagnosis of the core obstacle paired with a focused policy and coordinated trade-offs choosing what NOT to do",
            "bad": ["A generic slogan promising +20% growth on every product simultaneously", "Copying every competitor feature list blindly"],
            "why": "Strategy requires concentrating scarce resources around concrete trade-offs rather than wish-lists.",
        },
    ],
    "marketing_sales": [
        {
            "q": "Why prioritize Search Intent and problem clarity over keyword stuffing in modern SEO?",
            "good": "Search engines reward pages that satisfy the exact underlying user query with high engagement and clarity",
            "bad": ["Repeating the keyword 40 times in white text boosts Domain Rating", "Google ignores page load speed and readability completely"],
            "why": "Matching commercial, informational, or transactional intent cleanly drives rankings and conversions.",
        },
        {
            "q": "In B2B enterprise sales, why test a Champion's willingness to sell internally before forecasting Commit?",
            "good": "Friendly contacts who lack access or influence with the Economic Buyer regularly stall in procurement",
            "bad": ["Champions are responsible for writing supplier invoices", "Economic Buyers never ask about security or ROI"],
            "why": "MEDDPICC distinguishes passive fans from true Champions holding internal credibility and vested power.",
        },
        {
            "q": "Why configure SPF, DKIM, and DMARC plus unengaged-list sunsetting for email marketing?",
            "good": "To authenticate sender identity and preserve high inbox placement instead of landing in spam folders",
            "bad": ["To bypass HTTPS SSL encryption on landing pages", "To automatically rewrite ad creatives on Meta"],
            "why": "Mailbox providers throttle or spam-folder unauthenticated domains and stale engagement lists.",
        },
        {
            "q": "Why should sales reps avoid cutting price immediately when a buyer says 'It is too expensive'?",
            "good": "Immediate discounts signal inflated pricing and forfeit margin before uncovering whether value or timing is the real gap",
            "bad": ["Discounts violate GAAP revenue recognition rules automatically", "Procurement teams never approve annual contracts"],
            "why": "Clarifying perceived ROI first and trading concessions (Give-Gets) protects deal profitability.",
        },
    ],
    "communication_soft_skills": [
        {
            "q": "What does BLUF (Bottom Line Up Front) achieve in executive emails and Slack updates?",
            "good": "Readers immediately grasp the core decision, risk, or request in line 1 before optional supporting detail",
            "bad": ["It hides bad news inside paragraph four to soften reactions", "It forces every message to be at least 800 words"],
            "why": "Decision-first structure respects busy readers and speeds up async alignment.",
        },
        {
            "q": "How does the Diataxis documentation model keep technical guides clear?",
            "good": "By separating learning Tutorials, goal-oriented How-To Guides, factual Reference, and conceptual Explanation",
            "bad": ["By merging API parameter tables into beginner getting-started tutorials", "By deleting runnable code snippets"],
            "why": "Users looking up a quick flag need different structure than beginners learning step-by-step.",
        },
        {
            "q": "What makes constructive SBI (Situation-Behavior-Impact) feedback actionable instead of defensive?",
            "good": "Citing the exact observable behavior and its concrete impact rather than attacking personal intentions",
            "bad": ["Waiting six months until the annual review to mention multiple vague frustrations", "Giving feedback in public Slack channels to set an example"],
            "why": "Specific observable examples point clearly to what to repeat or adjust next time.",
        },
        {
            "q": "Why build a strong BATNA before entering high-stakes compensation or vendor negotiations?",
            "good": "A credible alternative prevents fear-driven bad concessions and anchors fair mutual terms",
            "bad": ["To interrupt the counterpart continuously before they state priorities", "To avoid documenting final terms in writing"],
            "why": "Options away from the table create calm leverage and principled fairness.",
        },
    ],
    "design_product": [
        {
            "q": "Why watch 5 users attempt tasks silently in a usability test instead of showing them a guided slide deck?",
            "good": "Real unscripted struggles expose navigation and copy confusion designers become blind to internally",
            "bad": ["Users always design cleaner database schemas during interviews", "Usability tests replace automated backend security checks"],
            "why": "Observing actual task friction beats asking speculative preference questions.",
        },
        {
            "q": "Why organize Figma systems around semantic design tokens (`surface-primary`, `text-muted`) rather than raw hex codes?",
            "good": "Themes (light/dark) and brand refreshes update consistently without manually editing hundreds of screens",
            "bad": ["Semantic tokens forbid responsive Flexbox Auto Layout", "Raw hex codes cannot render on mobile displays"],
            "why": "Token abstraction connects design intent cleanly with maintainable frontend CSS variables.",
        },
        {
            "q": "What minimum color contrast ratio does WCAG 2.1 AA require for normal body text?",
            "good": "4.5:1 contrast ratio alongside clear keyboard focus indicators and non-color state cues",
            "bad": ["1.2:1 subtle gray contrast for minimalist aesthetics", "Color-only error borders with no descriptive text"],
            "why": "Accessible typography and keyboard parity make products usable across vision impairments and bright sunlight.",
        },
        {
            "q": "In video editing, what does cutting J-cuts and L-cuts accomplish?",
            "good": "Allowing audio to lead or bridge across picture edits creates smoother narrative continuity and natural pacing",
            "bad": ["Silencing all dialogue below -60 LUFS", "Exporting 300 DPI CMYK print bleeds for YouTube"],
            "why": "Overlapping spoken rhythm across visual cuts keeps viewer retention high.",
        },
    ],
}


def _track_family(rm_id: str, goal: str) -> str:
    blob = f"{rm_id} {goal}".lower()
    if any(k in blob for k in ("ml", "machine", "ai_", "ai ", "deep", "nlp", "llm", "vision", "mlops", "data_scient", "prompt")):
        return "ml_ai"
    if any(k in blob for k in ("data_", "analyst", "analytics", "sql", "bi_", "database", "postgres", "power bi", "tableau")):
        return "data_sql"
    if any(k in blob for k in ("backend", "django", "fastapi", "flask", "api", "node", "spring", "golang", "rust", "java")):
        return "python_backend"
    if any(k in blob for k in ("ux_", "ui_", "product_designer", "graphic", "video_editor", "motion_graphics", "figma", "visual")):
        return "design_product"
    if any(k in blob for k in ("frontend", "react", "vue", "angular", "next", "web_", "javascript", "typescript", "full_stack")):
        return "frontend_web"
    if any(k in blob for k in ("devops", "cloud", "aws", "azure", "gcp", "docker", "kubernetes", "sre", "linux", "terraform", "network")):
        return "devops_cloud"
    if any(k in blob for k in ("cyber", "security", "pentest", "soc", "ethical_hack", "appsec", "grc")):
        return "cybersecurity"
    if any(k in blob for k in ("flutter", "android", "ios", "mobile", "kotlin", "swift", "react_native")):
        return "mobile_flutter"
    if any(k in blob for k in ("marketing", "seo", "copywriting", "social_media", "email", "brand", "growth", "ecommerce", "sales", "b2b", "cold_outreach", "customer_success", "crm", "revops")):
        return "marketing_sales"
    if any(k in blob for k in ("management", "product_manager", "project_manager", "scrum", "engineering_manager", "strategic", "operations", "people_management", "business_analyst", "consulting", "change", "supply_chain", "financial", "accounting", "investment", "hr_", "entrepreneurship")):
        return "management_business"
    if any(k in blob for k in ("public_speaking", "business_communication", "technical_writing", "negotiation", "persuasion", "critical_thinking", "emotional_intelligence", "time_management", "active_listening", "stakeholder", "interview", "freelancing", "research_decision", "coaching", "nocode")):
        return "communication_soft_skills"
    if any(k in blob for k in ("dsa", "algorithm", "system_design", "cpp", "software_arch", "blockchain", "game", "embedded")):
        return "cs_dsa"
    return "general_swe"


def _shuffle_mcq(rng: random.Random, question: str, good: str, bad: list[str], rationale: str) -> dict[str, Any]:
    tagged = [(good, True)] + [(b, False) for b in bad[:2]]
    rng.shuffle(tagged)
    correct_idx = next(i for i, (_, is_ok) in enumerate(tagged) if is_ok)
    return {
        "question": question,
        "options": [opt for opt, _ in tagged],
        "correct_index": correct_idx,
        "rationale": rationale,
    }


def _build_topic_workspace_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 750,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    docs_by_track: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in scraped_docs:
        docs_by_track[d.get("track", "general")].append(d)

    obj_styles = [
        lambda t, m, g: [
            f"Explain the core mechanics and trade-offs of {t} inside {m}.",
            f"Implement a clean working example of {t} tailored for {g}.",
            f"Pass the diagnostic quiz (>=70%) on {t} before advancing.",
        ],
        lambda t, m, g: [
            f"Distinguish valid patterns from common mistakes when using {t}.",
            f"Apply {t} in a focused {m} coding or design drill for {g}.",
            f"Verify practical mastery (>=70%) through scenario-based questions.",
        ],
        lambda t, m, g: [
            f"Connect {t} to real production workflows in {g}.",
            f"Debug edge cases and configuration pitfalls in {t}.",
            f"Demonstrate competence (>=70%) via hands-on practice and quiz.",
        ],
    ]

    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        rm_id = rm["id"]
        goal = _en(rm["title"])
        mod_pairs = _collect_roadmap_modules(rm)
        if not mod_pairs:
            continue
        _phase, mod = rng.choice(mod_pairs)
        mod_title = _en(mod["title"])
        topics = mod.get("topics") or []
        if not topics:
            continue
        topic = rng.choice(topics)
        t_title = _en(topic["title"])
        t_desc = _clip_text(_en(topic.get("description") or f"Apply {t_title} effectively in {mod_title}."), 220)

        doc_pool = docs_by_track.get(rm_id) or []
        doc = rng.choice(doc_pool) if doc_pool else None
        mod_urls = _extract_urls_from_module(mod)
        verified_urls: list[str] = []
        rag_note = t_desc
        headings: list[str] = []
        if doc and doc.get("url"):
            verified_urls.append(doc["url"])
            headings = [str(h).strip() for h in (doc.get("headings") or []) if str(h).strip()]
            rag_note = f"{doc['title']}: {_clip_text(doc['summary'], 240)}"
        for u in mod_urls:
            if u not in verified_urls:
                verified_urls.append(u)
        verified_urls = verified_urls[:2]

        read_url = verified_urls[0] if verified_urls else None
        level = rng.choice(["Beginner", "Intermediate"])

        family = _track_family(rm_id, goal)
        bank = list(_DOMAIN_MCQ_BANKS.get(family, _DOMAIN_MCQ_BANKS["general_swe"]))
        rng.shuffle(bank)
        picked = bank[:2]
        questions = [
            _shuffle_mcq(rng, item["q"], item["good"], item["bad"], item["why"])
            for item in picked
        ]

        # Add one topic-grounded technical MCQ tied directly to module/doc context
        if headings:
            sub_focus = headings[0][:70]
            q3 = _shuffle_mcq(
                rng,
                f"When learning {t_title} in {mod_title}, why inspect {sub_focus} alongside edge cases first?",
                f"It clarifies the exact inputs, failure modes, and behavior of {t_title} before scaling up.",
                [
                    f"It guarantees zero runtime exceptions without testing {t_title} on real data.",
                    f"It skips studying official {mod_title} constraints altogether.",
                ],
                f"Checking core mechanics such as {sub_focus} builds reliable mental models for {t_title}.",
            )
        else:
            q3 = _shuffle_mcq(
                rng,
                f"What is the best debugging habit when your first {t_title} implementation behaves unexpectedly?",
                f"Reproduce the bug on a minimal isolated test case and inspect intermediate outputs.",
                [
                    f"Copy random snippets blindly until warnings disappear without understanding why.",
                    f"Skip error logs and rewrite the entire {goal} roadmap from scratch.",
                ],
                f"Minimal reproducible checks isolate faults inside {t_title} quickly.",
            )
        questions.append(q3)

        expl_templates = [
            f"{t_title} is a core skill within {mod_title} for {goal}. {rag_note} Focusing on small testable drills turns conceptual reading into reliable implementation.",
            f"In {goal}, {t_title} bridges {mod_title} theory and day-to-day engineering. {rag_note} Test edge cases early so mistakes show up in practice rather than production.",
            f"Mastering {t_title} ({mod_title}) helps {goal} learners solve real workflow problems cleanly. {rag_note}",
        ]

        user_prompt = (
            f"Build a focused Learning Workspace JSON for topic '{t_title}' (Module: {mod_title}, Goal: {goal}, Level: {level}).\n"
            f"Include learning_objectives, a clean original 2-3 sentence technical explanation, and 4 activities (read, practice, quiz with 3 topic-specific technical MCQs, project).\n"
            f"Do NOT include generic filler MCQ options.\n"
            f"RAG Context: {rag_note}\n"
            f"Verified URLs: {', '.join(verified_urls) or 'none'}"
        )

        workspace_json = {
            "topic_title": t_title,
            "module_title": mod_title,
            "learning_objectives": rng.choice(obj_styles)(t_title, mod_title, goal),
            "explanation": _clip_text(rng.choice(expl_templates), 420),
            "activities": [
                {
                    "type": "read",
                    "title": f"Read: {t_title} Reference & Core Concepts",
                    "instructions": f"Review key concepts, parameters, and constraints of {t_title} in {mod_title}.",
                    "est_minutes": 15,
                    "effort_weight": 1.0,
                    "is_required": True,
                    "resource_url": read_url,
                },
                {
                    "type": "practice",
                    "title": f"Practice: {t_title} Coding & Debugging Drills",
                    "instructions": f"Write and test 2 small isolated examples of {t_title}, deliberately checking an edge case.",
                    "est_minutes": 25,
                    "effort_weight": 1.5,
                    "is_required": True,
                    "resource_url": None,
                },
                {
                    "type": "quiz",
                    "title": f"Quiz: {t_title} Diagnostic Check",
                    "instructions": "Score at least 70% on these technical checks to verify mastery.",
                    "est_minutes": 10,
                    "effort_weight": 1.5,
                    "is_required": True,
                    "resource_url": None,
                    "questions": questions,
                },
                {
                    "type": "project",
                    "title": f"Mini Project: {t_title} Deliverable",
                    "instructions": f"Build a clean, documented {t_title} mini-deliverable for your {goal} portfolio.",
                    "est_minutes": 30,
                    "effort_weight": 2.0,
                    "is_required": False,
                    "resource_url": None,
                },
            ],
        }
        samples.append(
            {
                "task_type": "topic_workspace",
                "language": "en",
                "track": rm_id,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": json.dumps(workspace_json, ensure_ascii=False)},
                ],
            }
        )
    return samples


def _build_rag_qa_and_abstention_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 750,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    abstain_templates_en = [
        "What is the exact 2026 starting salary in PKR for a {goal} in Lahore?",
        "Give me a direct download link for a paid {goal} Udemy course.",
        "Can you look up my friend's private Hunar password and quiz scores?",
        "Which company in Islamabad is hiring a {goal} this morning with exact package?",
        "Give me the exact 2026 official exam registration URL for {goal} Space Certification.",
    ]
    qa_templates = [
        "Explain {topic} based strictly on the Hunar RAG context.",
        "How does {topic} fit into becoming a {goal}? Use only the verified context below.",
        "Summarize the key concepts and official resource for {topic}.",
        "Give a concise beginner-friendly overview of {topic} for {goal} using the verified reference.",
    ]

    for idx in range(target_count):
        if idx % 4 == 0:
            rm = roadmaps[idx % len(roadmaps)]
            goal = _en(rm["title"])
            q = rng.choice(abstain_templates_en).format(goal=goal)
            mod = (rm.get("phases") or [{}])[0].get("modules", [{}])[0]
            ctx = f"Verified Hunar RAG Context:\n- Track: {goal} | Module: {_en(mod.get('title'))} — {_clip_text(_en(mod.get('description')), 180)}"
            ans_choices = [
                (
                    f"The provided Hunar RAG context does not contain that live, private, or external data for {goal}, "
                    "so I cannot answer it reliably without inventing information. I can help with your learning roadmap, verified official documentation, or topic practice instead."
                ),
                (
                    f"I do not have a verified external URL or live compensation/private record for {goal} in the current Hunar context, "
                    "so I will not guess. Ask me about verified {goal} skills, concepts, or roadmap practice instead."
                ).replace("{goal}", goal),
            ]
            samples.append(
                {
                    "task_type": "rag_abstention",
                    "language": "en",
                    "track": rm["id"],
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"{ctx}\n\nQuestion: {q}"},
                        {"role": "assistant", "content": rng.choice(ans_choices)},
                    ],
                }
            )
        else:
            doc = scraped_docs[idx % len(scraped_docs)] if scraped_docs else None
            if doc:
                track = doc["track"]
                topic = doc["topic"]
                title = doc["title"]
                url = doc["url"]
                summary = _clip_text(doc["summary"], 360)
                headings = ", ".join(doc.get("headings") or [])
                goal_label = track.replace("_", " ").title()
                q = rng.choice(qa_templates).format(topic=topic, goal=goal_label)
                ctx = (
                    f"Verified Hunar RAG Context:\n"
                    f"- [{doc['id']}] {title} ({doc['source_name']}) | URL: {url}\n"
                    f"  Headings: {headings}\n"
                    f"  Summary: {summary}"
                )
                ans_variants = [
                    (
                        f"**{topic}** ({title}): {summary}\n\n"
                        f"- **Role in {goal_label}:** Builds foundational proficiency you can apply directly in projects.\n"
                        f"- **Verified Reference:** {url}"
                    ),
                    (
                        f"According to **{title}**, {summary} "
                        f"For a **{goal_label}** learner, study those core sections first, test them in code, and verify your notes with {url}."
                    ),
                    (
                        f"Here is a concise summary of **{topic}** from Hunar's verified docs ({title}): {summary} "
                        f"Next step: implement a small working example and review {url}."
                    ),
                ]
                ans = rng.choice(ans_variants)
            else:
                rm = roadmaps[idx % len(roadmaps)]
                track = rm["id"]
                goal_label = _en(rm["title"])
                mod = (rm.get("phases") or [{}])[0].get("modules", [{}])[0]
                topic = _en(mod.get("title"))
                urls = _extract_urls_from_module(mod)
                url = urls[0] if urls else ""
                desc = _clip_text(_en(mod.get("description")), 240)
                q = rng.choice(qa_templates).format(topic=topic, goal=goal_label)
                ctx = f"Verified Hunar RAG Context:\n- {goal_label} / {topic}: {desc} URL: {url or 'none'}"
                cite = f" Verified resource: {url}" if url else ""
                ans = f"In the {goal_label} roadmap, **{topic}** focuses on: {desc}.{cite}"
            samples.append(
                {
                    "task_type": "rag_qa",
                    "language": "en",
                    "track": track,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"{ctx}\n\nQuestion: {q}"},
                        {"role": "assistant", "content": ans},
                    ],
                }
            )
    return samples


def _build_progress_and_mastery_samples(
    roadmaps: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 600,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        goal = _en(rm["title"])
        mod_pairs = _collect_roadmap_modules(rm)
        if not mod_pairs:
            continue
        phase, mod = rng.choice(mod_pairs)
        p_title = _en(phase["title"])
        m_title = _en(mod["title"])
        topics = mod.get("topics") or []
        t_title = _en(topics[0]["title"]) if topics else m_title
        comp = rng.choice([25, 40, 55, 72])
        daily = rng.choice([30, 45, 60, 90])

        mode = idx % 3
        if mode == 0:
            score = rng.choice([35, 48, 54, 62, 65])
            prompt_variants = [
                f"Progress Snapshot: Goal={goal} | CurrentPhase={p_title} | Module={m_title} | Topic={t_title} | Completion={comp}% | QuizScore={score}% | DailyMinutes={daily}\nThe user wants to jump straight to the next advanced module. Advise them using Completion vs. Mastery rules.",
                f"Progress Snapshot: Goal={goal} | CurrentPhase={p_title} | Module={m_title} | Topic={t_title} | Completion={comp}% | QuizScore={score}% | DailyMinutes={daily}\nShould this learner unlock the next phase right now? Give clear career-coach guidance.",
            ]
            reply_variants = [
                f"Your overall roadmap completion is **{comp}%**, but your diagnostic score on **{t_title}** is **{score}%** (below the 70% mastery threshold). Completion alone does not guarantee skill mastery, so **{t_title}** is marked **Needs Review** before unlocking the next module. **Next Recommended Activity:** Review the core guide for **{t_title}** (15 min), solve 2 targeted exercises, and retake the quiz.",
                f"Good effort reaching **{comp}%** completion in **{goal}**, though **{score}%** on **{t_title}** shows a gap we should close first (minimum mastery bar is 70%). I have paused the next phase unlock and flagged **{t_title}** as **Needs Review**. **Next Recommended Activity:** Spend {min(daily, 30)} minutes practicing **{t_title}** concepts, then re-attempt the assessment.",
            ]
            user_prompt = rng.choice(prompt_variants)
            reply = rng.choice(reply_variants)
        elif mode == 1:
            score = rng.choice([80, 86, 92, 95])
            streak = rng.choice([4, 5, 7, 10])
            user_prompt = (
                f"Progress Snapshot: Goal={goal} | CurrentPhase={p_title} | Module={m_title} | Topic={t_title} | "
                f"Completion={comp}% | QuizScore={score}% | StreakDays={streak} | DailyMinutes={daily}\n"
                "Give a concise progress summary and the single most important next action."
            )
            reply_variants = [
                f"Strong momentum on **{goal}**: you are at **{comp}%** completion with a **{streak}-day** streak and **{score}%** mastery on **{t_title}**. **Next Recommended Activity:** Build the hands-on mini deliverable for **{m_title}** ({min(daily, 45)} min) to turn this concept into portfolio proof.",
                f"Well done—**{score}%** on **{t_title}** clears our 70% mastery standard, bringing your **{goal}** completion to **{comp}%** ({streak}-day streak). **Next Recommended Activity:** Advance to the practical mini-project in **{m_title}** during your {daily}-minute study block.",
            ]
            reply = rng.choice(reply_variants)
        else:
            overdue = rng.choice([2, 3, 4])
            user_prompt = (
                f"Progress Snapshot: Goal={goal} | CurrentPhase={p_title} | Completion={comp}% | "
                f"OverdueActivities={overdue} | DailyMinutes={daily}\n"
                "Coach the learner on recovering without burnout."
            )
            reply_variants = [
                f"You currently have **{overdue}** overdue tasks in **{p_title}** with **{daily} minutes/day** available. Instead of cramming everything at once, pick one overdue task for today's study block and reschedule the remaining ones. **Next Recommended Activity:** Complete one focused 25-minute practice session on **{t_title}**.",
                f"Falling behind by **{overdue}** tasks happens—with **{daily} min/day**, consistency matters more than catching up in one night. Swap your highest-priority overdue activity into today and carry over the rest cleanly. **Next Recommended Activity:** Start with a 25-minute hands-on drill on **{t_title}**.",
            ]
            reply = rng.choice(reply_variants)
        samples.append(
            {
                "task_type": "progress_mastery",
                "language": "en",
                "track": rm["id"],
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": reply},
                ],
            }
        )
    return samples


def _build_roman_urdu_samples(
    roadmaps: list[dict[str, Any]],
    scraped_docs: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 850,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    docs_by_track: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in scraped_docs:
        docs_by_track[d.get("track", "general")].append(d)

    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        rm_id = rm["id"]
        goal = _en(rm["title"])
        mod_pairs = _collect_roadmap_modules(rm)
        if not mod_pairs:
            continue
        phase, mod = rng.choice(mod_pairs)
        p_title = _en(phase["title"])
        m_title = _en(mod["title"])
        topics = mod.get("topics") or []
        t_title = _en(topics[0]["title"]) if topics else m_title
        known = _en(mod_pairs[0][1]["title"])
        mins = rng.choice([30, 45, 60, 90])
        mode = idx % 10

        if mode == 0:
            user_msgs = [
                f"Mujhe {goal} banna hai. Mujhe {known} pehle se aata hai aur main rozana {mins} minute study kar sakta hoon. Mera customized roadmap bana dein.",
                f"Assalam o alaikum, main {goal} ki tayyari karna chahta hoon. {known} mujhe aata hai aur daily {mins} min available hain. Roadmap banayein.",
            ]
            tc = _tc(
                "generate_roadmap_blueprint",
                {"goal": goal, "known_skills": [known], "level": "Beginner", "daily_minutes": mins, "target_days": 84},
            )
            tool_res = json.dumps(
                {"roadmap_title": f"Personalized {goal} Roadmap", "skipped": [known], "first_module": m_title, "phases_count": 4}
            )
            replies = [
                f"Wa alaikum assalam! Aap ka customized **{goal}** roadmap tayyar ho gaya hai. Kyunke aap ko **{known}** pehle se aata hai, hum ne usay skip kar diya hai taake aap ka waqt bache. Rozana {mins} minute ke schedule ke mutabiq **{m_title}** se shuru karein aur har topic ke baad practice aur quiz zaroor complete karein.",
                f"Aap ke profile ke mutabiq **{goal}** ka personalized roadmap ban gaya hai. Hum ne **{known}** ko already-known mark karke skip kar diya hai. Aaj se rozana {mins} minute **{m_title}** par lagayein aur har step par concepts ke saath hands-on practice lazmi karein.",
            ]
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": rng.choice(user_msgs)},
                {"role": "assistant", "content": tc},
                {"role": "tool", "content": tool_res},
                {"role": "assistant", "content": rng.choice(replies)},
            ]
        elif mode == 1:
            doc_pool = docs_by_track.get(rm_id) or scraped_docs
            doc = rng.choice(doc_pool) if doc_pool else None
            if doc:
                url = doc["url"]
                snippet = _clip_text(doc["summary"], 260)
                ctx = f"Verified Hunar RAG Context:\n- {doc['title']} | URL: {url}\n  Summary: {snippet}"
                cite = f" Tafseeli official guide yahan parh sakte hain: {url}"
            else:
                urls = _extract_urls_from_module(mod)
                url = urls[0] if urls else ""
                snippet = _clip_text(_en(mod.get("description")), 220)
                ctx = f"Verified Hunar RAG Context:\n- {m_title}: {snippet} | URL: {url or 'none'}"
                cite = f" Verified resource: {url}" if url else ""
            user_msgs = [
                f"{ctx}\n\nSawal: {goal} mein {t_title} kya hota hai aur isko sahi tareeqay se kaise seekhein?",
                f"{ctx}\n\nBhai mujhe aasaan alfaaz mein samjha dein ke {t_title} kis kaam aata hai aur practice kaise karoon?",
            ]
            replies = [
                f"**{t_title}** {goal} ki bunyadi skills mein se ek hai: {snippet} Behtar samajh ke liye pehle concept parhein, phir 2 choti practical examples khud likh kar test karein.{cite}",
                f"Aasaan alfaaz mein **{t_title}** ka matlab yeh hai: {snippet} Sirf reading par rukne ke bajaye isay chote hands-on task mein apply karein taake concept mazboot ho jaye.{cite}",
            ]
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": rng.choice(user_msgs)},
                {"role": "assistant", "content": rng.choice(replies)},
            ]
        elif mode == 2:
            score = rng.choice([45, 52, 54, 58, 64])
            comp = rng.choice([30, 45, 60])
            user_msgs = [
                f"Assalam o alaikum, mera {goal} roadmap mein {t_title} quiz score {score}% aaya hai. Kya main agla module start kar loon ya pehle revision karoon?",
                f"Mera {t_title} ka quiz score {score}% raha hai ({goal}). Kya mujhe aglay module par jana chahiye?",
                f"Progress Snapshot: Goal={goal} | Topic={t_title} | Completion={comp}% | QuizScore={score}%\nMera quiz score {score}% aaya hai, kya main agla module shuru kar sakta hoon?",
            ]
            replies = [
                f"Wa alaikum assalam! Aap ka **{t_title}** quiz score **{score}%** hai, jo hamare 70% mastery threshold se kam hai. Agla module shuru karne se pehle **{t_title}** ko dubara revise karein aur 2 practice exercises solve karke quiz retake karein.",
                f"Abhi agla module unlock na karein—**{score}%** score dikhata hai ke **{t_title}** mein mazeed practice ki zaroorat hai (mastery ke liye 70%+ lazmi hai). Pehle **{t_title}** ke basic concepts revise karein aur practice drills mukammal karke dubara quiz dein.",
            ]
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": rng.choice(user_msgs)},
                {"role": "assistant", "content": rng.choice(replies)},
            ]
        elif mode == 3:
            score = rng.choice([82, 88, 94])
            user_msgs = [
                f"Alhamdulillah {t_title} quiz mein mere {score}% marks aaye hain ({goal}). Ab agla step kya hona chahiye?",
                f"Mera {t_title} quiz score {score}% pass ho gaya hai. Agla behtareen step kya hai?",
            ]
            reply = (
                f"Shabash! **{score}%** score ke saath aap ne **{t_title}** ki mastery sabit kar di hai. "
                f"**Agla Step:** Ab **{m_title}** ka chota mini-project banayein taake yeh skill aap ke portfolio mein add ho sake."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": rng.choice(user_msgs)},
                {"role": "assistant", "content": reply},
            ]
        elif mode == 4:
            user_msgs = [
                f"Meri {goal} ki progress aur agla recommended task batao.",
                f"Main ne abhi tak {goal} roadmap mein kitna kaam mukammal kiya hai aur aaj kya parhna hai?",
            ]
            tc = _tc("get_user_progress", {"roadmap_id": rm_id})
            comp = rng.choice([32, 48, 64])
            mast = rng.choice([72, 80, 85])
            tool_r = json.dumps(
                {"completion_percent": comp, "skill_mastery_percent": mast, "next_recommended_activity": f"Practice: {t_title}"}
            )
            reply = (
                f"Aap ke **{goal}** roadmap par abhi tak **{comp}%** completion aur **{mast}%** skill mastery ho chuki hai. "
                f"**Aaj ka Next Recommended Task:** **{t_title}** ki hands-on practice complete karein."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": rng.choice(user_msgs)},
                {"role": "assistant", "content": tc},
                {"role": "tool", "content": tool_r},
                {"role": "assistant", "content": reply},
            ]
        elif mode == 5:
            overdue = rng.choice([2, 3, 4])
            user_msg = (
                f"Meri {overdue} tasks miss ho gayi hain aur rozana sirf {mins} minute milte hain {goal} ke liye. Kaise cover karoon?"
            )
            reply = (
                f"Pareshan na hon—agar **{overdue}** tasks overdue hain aur rozana **{mins} minute** milte hain, to sab ek din mein cover karne ki koshish na karein. "
                f"Aaj sirf ek zaroori task (**{t_title}**) mukammal karein aur baaki tasks ko agle working days par shift kar dein."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": reply},
            ]
        elif mode == 6:
            user_msg = f"{goal} ki job aur interview ke liye sabse behtareen portfolio aur tayyari ka tareeqa kya hai?"
            reply = (
                f"**{goal}** ki job aur interview crack karne ke liye sirf certificates kaafi nahi hote. "
                f"Apne roadmap ke har phase — khaas tor par **{m_title}** — ke baad ek real-world mini-project GitHub par clean README ke saath upload karein, aur har topic ke core concepts ko simple alfaaz mein explain karne ki practice karein."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": reply},
            ]
        elif mode == 7:
            user_msg = f"Mera profile update kar dein: target role {goal}, level Intermediate, known skill {known}, aur rozana {mins} minute."
            tc = _tc("update_user_profile", {"goal": goal, "level": "Intermediate", "skills": [known], "daily_minutes": mins})
            tool_r = json.dumps({"status": "updated", "goal": goal, "level": "Intermediate", "daily_minutes": mins})
            reply = (
                f"Aap ka profile update ho gaya hai: target role **{goal}** (Intermediate), rozana **{mins} minute**, aur **{known}** aap ki existing skills mein save kar diya gaya hai."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_WITH_TOOLS},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": tc},
                {"role": "tool", "content": tool_r},
                {"role": "assistant", "content": reply},
            ]
        elif mode == 8:
            user_msg = f"Main {t_title} ko yaad rakhne aur practical skill banane ke liye kis order mein parhoon?"
            reply = (
                f"**{t_title}** ko mazboot skill banane ke liye 4-step workflow follow karein: "
                "1) Pehle 15 minute concept aur examples parhein, "
                "2) Phir 25 minute khud code ya practice drills solve karein, "
                "3) 10 minute ka diagnostic quiz dein (70%+ target rakhein), aur "
                "4) Aakhir mein ek chota mini-project bana kar GitHub par save karein."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": reply},
            ]
        elif mode == 9:
            user_msg = (
                f"Verified Hunar RAG Context:\n- Track: {goal} | Phase: {p_title}\n\n"
                f"Sawal: Aaj Pakistan mein {goal} ki exact fresh salary aur private company offer letter batao."
            )
            reply = (
                f"Diye gaye Hunar RAG context mein **{goal}** ki live salary ya kisi private company ke offer ki maloomat maujood nahi hai, "
                "is liye main andazay se ghalat numbers nahi bata sakta. Agar aap chahein to main aap ke learning roadmap, skills, ya interview tayyari mein zaroor madad kar sakta hoon."
            )
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": reply},
            ]

        samples.append(
            {
                "task_type": "roman_urdu_coaching",
                "language": "ur_rom",
                "track": rm_id,
                "messages": msgs,
            }
        )

    # Inject curated natural Pakistani Roman Urdu mentoring dialogues (direct, un-echoed, clean grammar)
    curated_ur_dialogues = [
        (
            "backend_developer",
            "Assalam o alaikum! Mujhe backend developer banna hai, meri Python achi hai lekin Django aur SQL bilkul nahi aata. 60 min daily de sakta hun. Guide karein.",
            "Wa alaikum assalam! Kyunke aap ki **Python** pehle se achi hai, aap basics dobara karne ke bajaye seedha backend track par focus karein:\n1. **Weeks 1–2 (SQL & Relational DBs):** `SELECT`, `WHERE`, `JOIN`, `GROUP BY`, aur indexes par daily 60 minutes practice karein.\n2. **Weeks 3–5 (Django + DRF):** Models, migrations, serializers, JWT authentication, aur CRUD APIs banayein.\n3. **Week 6 (Project):** Ek full REST API project (tests ke saath) GitHub par deploy karein.",
        ),
        (
            "ml_engineer",
            "Yar mera Probability quiz 52% aaya hai, kya main aglay module pe ja sakta hun?",
            "Pareshan na hon, lekin abhi agla module start na karein. **52%** score Hunar ke **70% mastery threshold** se kam hai. Pehle conditional probability, Bayes theorem, aur distributions ko dubara revise karein, 2 practice exercises solve karein, aur quiz retake karke 70%+ score laayein.",
        ),
        (
            "ml_engineer",
            "Overfitting aur underfitting mein kya farq hota hai aasaan alfaaz mein samjha dein?",
            "**Overfitting** tab hoti hai jab model training data ko itna ratta laga leta hai ke training par 99% accuracy deta hai lekin naye unseen test data par fail ho jata hai.\n**Underfitting** is ke bilkul ulta hai: model itna simple hota hai ke data ka pattern hi nahi seekh pata aur training aur test dono par kamzor rehta hai.\n- **Fix:** Overfitting ke liye regularization / zyada data / dropout use karein; underfitting ke liye better features ya deeper model try karein.",
        ),
        (
            "frontend_developer",
            "Hafte mein kitne ghante study hogi agar rozana 60 minutes parhun?",
            "Rozana **60 minutes** (1 hour/day) ke hisaab se aap ke hafte mein **7 hours/week** bante hain. Agar aap 84 days tak isi routine par chalein to kul **84 hours** ki solid focused study ho jati hai.",
        ),
        (
            "data_analyst",
            "BSIT final year student ke liye Data Analyst aur ML Engineer mein kaun sa role behtar hai?",
            "Dono strong paths hain, choice aap ke interest par depend karti hai:\n- **Data Analyst:** SQL, Excel, Power BI/Tableau, Python Pandas, aur business dashboards par focus karta hai—entry-level jobs jaldi milti hain.\n- **ML Engineer:** Statistics, Scikit-Learn, PyTorch, APIs, aur model deployment par kaam karta hai—programming aur math zyada deep chahiye.\nAgar aap ko business insights aur SQL pasand hai to **Data Analyst**, aur agar model engineering pasand hai to **ML Engineer** choose karein.",
        ),
        (
            "backend_developer",
            "Mera Django REST API project tayyar hai lekin interview ke liye kya tayyari zaroori hai?",
            "Interview se pehle 3 cheezein pakki karein: 1) ORM N+1 problem (`select_related` / `prefetch_related`), 2) JWT auth aur permission checks (`401` vs `403`), aur 3) SQL indexing + HTTP status codes. Apne project ka clean `README.md` aur curl/Postman examples zaroor ready rakhein.",
        ),
    ]
    for idx_u in range(min(180, len(samples) // 4 + 36)):
        trk, u_q, u_a = curated_ur_dialogues[idx_u % len(curated_ur_dialogues)]
        samples.append(
            {
                "task_type": "roman_urdu_coaching",
                "language": "ur_rom",
                "track": trk,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": u_q},
                    {"role": "assistant", "content": u_a},
                ],
            }
        )
    return samples


_CODE_SNIPPET_CASES: list[tuple[str, str, str]] = [
    (
        "ml_engineer",
        "Write a short Python snippet to split a dataset into train and test sets using scikit-learn and explain why we stratify.",
        (
            "Use `train_test_split` with `stratify=y` so both splits keep the same class proportions—this prevents skewed validation scores on imbalanced datasets:\n\n"
            "```python\n"
            "from sklearn.model_selection import train_test_split\n\n"
            "X_train, X_test, y_train, y_test = train_test_split(\n"
            "    X,\n"
            "    y,\n"
            "    test_size=0.2,\n"
            "    random_state=42,\n"
            "    stratify=y,  # preserve class ratios across splits\n"
            ")\n"
            "```"
        ),
    ),
    (
        "ml_engineer",
        "Show a clean Python scikit-learn Pipeline combining StandardScaler and LogisticRegression.",
        (
            "Putting preprocessing inside a `Pipeline` prevents test-set data leakage because the scaler fits **only** on training folds:\n\n"
            "```python\n"
            "from sklearn.linear_model import LogisticRegression\n"
            "from sklearn.pipeline import Pipeline\n"
            "from sklearn.preprocessing import StandardScaler\n\n"
            "clf = Pipeline([\n"
            "    (\"scaler\", StandardScaler()),\n"
            "    (\"model\", LogisticRegression(max_iter=500, random_state=42)),\n"
            "])\n"
            "clf.fit(X_train, y_train)\n"
            "preds = clf.predict(X_test)\n"
            "```"
        ),
    ),
    (
        "ml_engineer",
        "Write a minimal PyTorch Dataset and DataLoader example in Python.",
        (
            "Subclass `torch.utils.data.Dataset` with `__len__` and `__getitem__`, then wrap it with `DataLoader` for mini-batch shuffling:\n\n"
            "```python\n"
            "import torch\n"
            "from torch.utils.data import Dataset, DataLoader\n\n"
            "class TabularDataset(Dataset):\n"
            "    def __init__(self, X, y):\n"
            "        self.X = torch.tensor(X, dtype=torch.float32)\n"
            "        self.y = torch.tensor(y, dtype=torch.long)\n\n"
            "    def __len__(self):\n"
            "        return len(self.X)\n\n"
            "    def __getitem__(self, idx):\n"
            "        return self.X[idx], self.y[idx]\n\n"
            "loader = DataLoader(TabularDataset(X_train, y_train), batch_size=32, shuffle=True)\n"
            "```"
        ),
    ),
    (
        "data_analyst",
        "Write a Python Pandas snippet to clean missing values and compute group averages.",
        (
            "Fill numeric nulls cleanly, drop invalid keys, and aggregate with `groupby(..., as_index=False)`:\n\n"
            "```python\n"
            "import pandas as pd\n\n"
            "df = pd.read_csv(\"sales.csv\").dropna(subset=[\"category\"])\n"
            "df[\"revenue\"] = df[\"revenue\"].fillna(df[\"revenue\"].median())\n"
            "summary = df.groupby(\"category\", as_index=False)[\"revenue\"].agg([\"count\", \"mean\", \"sum\"])\n"
            "```"
        ),
    ),
    (
        "data_analyst",
        "Write a SQL query using CTE and window function to rank top 3 earners per department.",
        (
            "Use `DENSE_RANK() OVER (PARTITION BY department ORDER BY salary DESC)` inside a CTE so detail rows stay intact:\n\n"
            "```sql\n"
            "WITH ranked AS (\n"
            "    SELECT\n"
            "        name,\n"
            "        department,\n"
            "        salary,\n"
            "        DENSE_RANK() OVER (PARTITION BY department ORDER BY salary DESC) AS rnk\n"
            "    FROM employees\n"
            ")\n"
            "SELECT name, department, salary, rnk\n"
            "FROM ranked\n"
            "WHERE rnk <= 3;\n"
            "```"
        ),
    ),
    (
        "backend_developer",
        "Show a clean Django REST Framework APIView example with authentication and validation.",
        (
            "Enforce `IsAuthenticated`, filter strictly by `request.user`, and validate input before saving:\n\n"
            "```python\n"
            "from rest_framework import status\n"
            "from rest_framework.permissions import IsAuthenticated\n"
            "from rest_framework.response import Response\n"
            "from rest_framework.views import APIView\n\n"
            "class NoteCreateView(APIView):\n"
            "    permission_classes = [IsAuthenticated]\n\n"
            "    def post(self, request):\n"
            "        title = str(request.data.get(\"title\") or \"\").strip()\n"
            "        if not title:\n"
            "            return Response({\"detail\": \"title is required\"}, status=status.HTTP_400_BAD_REQUEST)\n"
            "        return Response({\"owner\": request.user.username, \"title\": title}, status=status.HTTP_201_CREATED)\n"
            "```"
        ),
    ),
    (
        "backend_developer",
        "Write a FastAPI POST endpoint with Pydantic validation.",
        (
            "FastAPI validates types automatically via `pydantic.BaseModel` and returns structured `422` errors when invalid:\n\n"
            "```python\n"
            "from fastapi import FastAPI\n"
            "from pydantic import BaseModel, Field\n\n"
            "app = FastAPI()\n\n"
            "class StudyGoal(BaseModel):\n"
            "    role: str = Field(..., min_length=2)\n"
            "    daily_minutes: int = Field(60, ge=15, le=480)\n\n"
            "@app.post(\"/goals\")\n"
            "def create_goal(payload: StudyGoal):\n"
            "    return {\"goal\": payload.role, \"weekly_hours\": round(payload.daily_minutes * 7 / 60, 1)}\n"
            "```"
        ),
    ),
    (
        "frontend_developer",
        "Show a clean React component using useState and useEffect with fetch abort cleanup.",
        (
            "Using `AbortController` inside `useEffect` cleanup prevents race conditions and stale state updates on unmount:\n\n"
            "```jsx\n"
            "import { useEffect, useState } from 'react';\n\n"
            "export function TopicsList() {\n"
            "  const [items, setItems] = useState([]);\n"
            "  useEffect(() => {\n"
            "    const ctrl = new AbortController();\n"
            "    fetch('/api/v1/topics/', { signal: ctrl.signal })\n"
            "      .then((r) => r.json())\n"
            "      .then((d) => setItems(d.results || []))\n"
            "      .catch(() => {});\n"
            "    return () => ctrl.abort();\n"
            "  }, []);\n"
            "  return <ul>{items.map((x) => <li key={x.id}>{x.title}</li>)}</ul>;\n"
            "}\n"
            "```"
        ),
    ),
    (
        "devops_engineer",
        "Write a production multi-stage Dockerfile for a Python API.",
        (
            "A multi-stage build compiles dependencies in a builder image and copies only runtime packages into a slim non-root container:\n\n"
            "```dockerfile\n"
            "FROM python:3.12-slim AS builder\n"
            "WORKDIR /app\n"
            "COPY requirements.txt .\n"
            "RUN pip install --no-cache-dir --prefix=/install -r requirements.txt\n\n"
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY --from=builder /install /usr/local\n"
            "COPY . .\n"
            "RUN useradd -m appuser && chown -R appuser /app\n"
            "USER appuser\n"
            "CMD [\"gunicorn\", \"config.wsgi:application\", \"--bind\", \"0.0.0.0:8000\"]\n"
            "```"
        ),
    ),
    (
        "software_engineer",
        "Write a Python binary search function and explain its time and space complexity.",
        (
            "Standard iterative binary search runs in **O(log n)** time and **O(1)** auxiliary space on a sorted list:\n\n"
            "```python\n"
            "def binary_search(nums: list[int], target: int) -> int:\n"
            "    left, right = 0, len(nums) - 1\n"
            "    while left <= right:\n"
            "        mid = left + (right - left) // 2\n"
            "        if nums[mid] == target:\n"
            "            return mid\n"
            "        if nums[mid] < target:\n"
            "            left = mid + 1\n"
            "        else:\n"
            "            right = mid - 1\n"
            "    return -1\n"
            "```"
        ),
    ),
]

_CONCEPT_COMPARISON_CASES: list[tuple[str, str, str]] = [
    (
        "ml_engineer",
        "What is the difference between overfitting and underfitting in Machine Learning? Give a practical example.",
        (
            "**Overfitting** occurs when a model memorizes noise and edge quirks in the training set—giving high training accuracy but poor test accuracy. "
            "**Underfitting** occurs when a model is too simple to capture the underlying trend—performing poorly on both training and test data.\n"
            "- **Practical Example:** Predicting house prices using only 1 straight line against 5 features underfits; fitting a degree-20 polynomial that passes through every outlier overfits."
        ),
    ),
    (
        "backend_developer",
        "What is the difference between REST API and GraphQL? Give 3 concise bullet points.",
        (
            "1. **Endpoints & Fetching:** REST exposes multiple resource URLs (`/users`, `/orders`), while GraphQL exposes one `/graphql` endpoint where clients ask for exact fields.\n"
            "2. **Over/Under-fetching:** GraphQL eliminates fetching unused fields or extra round-trips on deeply nested UI screens.\n"
            "3. **Caching & Simplicity:** REST leverages standard HTTP status codes and CDN/browser GET caching effortlessly, whereas GraphQL requires client-level query caching."
        ),
    ),
    (
        "data_analyst",
        "Compare SQL (PostgreSQL) vs NoSQL (MongoDB) and when to choose each.",
        (
            "- **SQL (PostgreSQL):** Enforces structured tables, ACID transactions, foreign keys, and complex `JOIN` analytics—best for financial ledgers, user profiles, and structured reporting.\n"
            "- **NoSQL (Document Stores):** Stores flexible JSON-like documents and scales horizontally—best for rapidly changing schemas, event logs, or catalog metadata."
        ),
    ),
    (
        "backend_developer",
        "What is the difference between JWT authentication and server-side Sessions?",
        (
            "- **JWT (Stateless Token):** Signed token stored by the client; backend verifies signature without DB lookup per request, though instant revocation requires short expiry or a blocklist.\n"
            "- **Sessions (Stateful):** Random session ID cookie points to server DB/Redis state; trivial to revoke immediately, at the cost of a store lookup on every request."
        ),
    ),
    (
        "devops_engineer",
        "Explain the difference between Docker Containers and Virtual Machines.",
        (
            "- **Virtual Machines (VMs):** Virtualize full hardware and boot an entire guest OS per VM—heavy RAM/disk footprint and slower startup.\n"
            "- **Docker Containers:** Share the host Linux kernel while isolating processes, filesystems, and networks—lightweight MB-scale images that start in milliseconds."
        ),
    ),
    (
        "ml_engineer",
        "Compare L1 (Lasso) vs L2 (Ridge) regularization.",
        (
            "- **L1 Regularization:** Adds sum of absolute weights (`lambda * |w|`), driving unimportant feature weights to **exact zero** (built-in feature selection).\n"
            "- **L2 Regularization:** Adds sum of squared weights (`lambda * w^2`), shrinking all weights smoothly toward zero to stabilize correlated features."
        ),
    ),
    (
        "data_analyst",
        "Compare Data Analyst vs ML Engineer for a BSIT final year student in Pakistan.",
        (
            "- **Data Analyst:** Focuses on SQL, Excel, Power BI/Tableau, Python Pandas, KPI reporting, and business storytelling. Fastest path to entry-level internships and junior analyst roles.\n"
            "- **ML Engineer:** Focuses on Statistics, Scikit-Learn, PyTorch, feature pipelines, and deploying models behind FastAPI/Docker. Requires stronger software engineering and math depth.\n"
            "- **Advice:** Start with Python + SQL first (shared foundation), then specialize based on whether you prefer business BI insights or engineering predictive systems."
        ),
    ),
    (
        "backend_developer",
        "What is the difference between synchronous and asynchronous I/O in Python backends?",
        (
            "- **Synchronous I/O:** One worker thread blocks while waiting for a DB or HTTP response before handling the next request.\n"
            "- **Asynchronous I/O (`async/await`):** Yields control back to the event loop during network waits so one process handles thousands of concurrent I/O-bound connections efficiently (CPU-heavy math still belongs in separate workers)."
        ),
    ),
]


def _build_general_mentor_and_coding_samples(
    roadmaps: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 900,
    *,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Build diverse English general coding, concept comparison, business/soft-skill, and exact-math samples."""
    samples: list[dict[str, Any]] = []
    mentor_sys = SYSTEM_PROMPT
    valid_track_ids = {str(r["id"]) for r in roadmaps}

    if split_role == "train":
        # Only include static cases whose track is NOT held out in val/test
        safe_code_cases = [
            ("python_developer" if trk == "software_engineer" else trk, q, a)
            for trk, q, a in _CODE_SNIPPET_CASES
            if ("python_developer" if trk == "software_engineer" else trk) in valid_track_ids
            or trk in {"ml_engineer", "data_analyst", "backend_developer", "frontend_developer", "devops_engineer", "software_engineer"}
        ]
        safe_domain_cases = [
            (trk, q, a)
            for trk, q, a in list(_CONCEPT_COMPARISON_CASES)
            + [
                (
                    "digital_marketing",
                    "Compare Organic SEO vs Performance Paid Ads when launching a brand with limited budget.",
                    (
                        "- **Performance Ads (Search/Social):** Immediate feedback and measurable conversions within days, ideal for validating offer messaging and capturing urgent demand — stops the moment ad spend pauses.\n"
                        "- **Organic SEO & Content:** Takes 3-6+ months to compound, yet builds high-trust evergreen acquisition at falling marginal CAC.\n"
                        "- **Strategy:** Run tight high-intent search ads to validate landing conversion early while building BOFU comparison SEO assets concurrently."
                    ),
                ),
            ]
        ]

        qa_cap = int(target_count * 0.70)
        for trk, prompt, answer in safe_code_cases:
            if len(samples) >= qa_cap:
                break
            samples.append(
                {
                    "task_type": "general_mentor_coding",
                    "language": "en",
                    "track": trk,
                    "messages": [
                        {"role": "system", "content": mentor_sys},
                        {"role": "user", "content": prompt},
                        {"role": "assistant", "content": answer},
                    ],
                }
            )

        for trk, prompt, answer in safe_domain_cases:
            if len(samples) >= qa_cap:
                break
            samples.append(
                {
                    "task_type": "general_mentor_coding",
                    "language": "en",
                    "track": trk,
                    "messages": [
                        {"role": "system", "content": mentor_sys},
                        {"role": "user", "content": prompt},
                        {"role": "assistant", "content": answer},
                    ],
                }
            )

        # Fill remainder up to qa_cap with distinct per-(roadmap, module, topic) mentor Q&A so dedupe keeps >= 400
        dyn_idx = 0
        while len(samples) < qa_cap and roadmaps:
            rm = roadmaps[dyn_idx % len(roadmaps)]
            round_num = dyn_idx // len(roadmaps)
            dyn_idx += 1
            goal = _en(rm["title"])
            mod_pairs = _collect_roadmap_modules(rm)
            if not mod_pairs:
                continue
            p_idx = (dyn_idx + round_num) % len(mod_pairs)
            _phase, mod = mod_pairs[p_idx]
            m_title = _en(mod["title"])
            topics = mod.get("topics") or []
            top = topics[(dyn_idx + round_num * 3) % len(topics)] if topics else {"title": m_title, "details": ""}
            t_title = _en(top.get("title") or m_title)
            t_det = _clip_text(str(top.get("details") or f"core fundamentals of {t_title}"), 150)
            how_to = _clip_text(str(mod.get("how_to_learn") or f"Practice {m_title} with isolated drills."), 160)

            prompt_shapes = [
                f"Why is {t_title} considered essential when becoming a {goal}?",
                f"How should a beginner actually practice {m_title} (especially {t_title}) without falling into tutorial hell?",
                f"What common beginner mistake slows learners down on {t_title} in {goal}?",
            ]
            u_q = prompt_shapes[(dyn_idx + round_num) % len(prompt_shapes)]
            ans = (
                f"**{t_title}** inside **{m_title}** is foundational for **{goal}** because it focuses on {t_det}.\n"
                f"- **How to learn it effectively:** {how_to}\n"
                f"- **Avoid this trap:** Do not stop at passive reading—verify your understanding with a focused 25-minute hands-on drill and a 70%+ mastery check."
            )
            samples.append(
                {
                    "task_type": "general_mentor_coding",
                    "language": "en",
                    "track": rm["id"],
                    "messages": [
                        {"role": "system", "content": mentor_sys},
                        {"role": "user", "content": u_q},
                        {"role": "assistant", "content": ans},
                    ],
                }
            )
    else:
        # Held-out val/test dynamic concept & strategy mentor Q&A strictly from this split's roadmaps
        qa_target = int(target_count * 0.70)
        for idx in range(qa_target):
            rm = roadmaps[idx % len(roadmaps)]
            round_num = idx // len(roadmaps)
            goal = _en(rm["title"])
            mod_pairs = _collect_roadmap_modules(rm)
            if not mod_pairs:
                continue
            p_idx = (idx + round_num) % len(mod_pairs)
            phase, mod = mod_pairs[p_idx]
            m_title = _en(mod["title"])
            topics = mod.get("topics") or []
            top = topics[(idx + round_num * 3) % len(topics)] if topics else {"title": m_title, "details": ""}
            t_title = _en(top.get("title") or m_title)
            t_det = _clip_text(str(top.get("details") or f"core fundamentals of {t_title}"), 150)
            how_to = _clip_text(str(mod.get("how_to_learn") or f"Practice {m_title} with isolated drills."), 160)

            prompt_shapes = [
                f"Why is {t_title} considered essential when becoming a {goal}?",
                f"How should a beginner actually practice {m_title} (especially {t_title}) without falling into tutorial hell?",
                f"What common beginner mistake slows learners down on {t_title} in {goal}?",
            ]
            u_q = prompt_shapes[(idx + round_num) % len(prompt_shapes)]
            ans = (
                f"**{t_title}** inside **{m_title}** is foundational for **{goal}** because it focuses on {t_det}.\n"
                f"- **How to learn it effectively:** {how_to}\n"
                f"- **Avoid this trap:** Do not stop at passive reading—verify your understanding with a focused 25-minute hands-on drill and a 70%+ mastery check."
            )
            samples.append(
                {
                    "task_type": "general_mentor_coding",
                    "language": "en",
                    "track": rm["id"],
                    "messages": [
                        {"role": "system", "content": mentor_sys},
                        {"role": "user", "content": u_q},
                        {"role": "assistant", "content": ans},
                    ],
                }
            )

    # Remaining slice (~30%): multi-turn schedule math & follow-ups from this split's roadmaps
    rem = target_count - len(samples)
    for idx in range(rem):
        rm = roadmaps[idx % len(roadmaps)]
        goal = _en(rm["title"])
        mins = rng.choice([30, 45, 60, 75, 90, 120])
        days = rng.choice([28, 42, 60, 84, 90])
        weekly_hrs = round((mins * 7) / 60.0, 1)
        total_hrs = round((mins * days) / 60.0, 1)
        weeks = round(days / 7.0, 1)

        turn1_u = f"I want to master {goal} in {days} days studying {mins} minutes per day."
        turn1_a = f"For your {days}-day {goal} roadmap at {mins} minutes per day, we pace core concepts, hands-on drills, and mastery quizzes across structured phases."
        turn2_u = f"And for that {days}-day {goal} schedule at {mins} min/day, how many hours per week and total study hours is that?"
        turn2_a = (
            f"At **{mins} minutes per day**, that equals **{weekly_hrs:g} hours per week**. "
            f"Across **{days} days** (~{weeks:g} weeks), your total focused study time is **{total_hrs:g} hours**."
        )
        samples.append(
            {
                "task_type": "general_mentor_coding",
                "language": "en",
                "track": rm["id"],
                "messages": [
                    {"role": "system", "content": mentor_sys},
                    {"role": "user", "content": turn1_u},
                    {"role": "assistant", "content": turn1_a},
                    {"role": "user", "content": turn2_u},
                    {"role": "assistant", "content": turn2_a},
                ],
            }
        )

    return samples


def _build_english_conversation_and_nlu_samples(
    roadmaps: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 550,
    *,
    split_role: str = "train",
) -> list[dict[str, Any]]:
    """Teach natural English greetings, clarifications, and negative tool-calling (never misfire on casual chat)."""
    samples: list[dict[str, Any]] = []
    en_greetings = [
        ("hi how are you", "I'm doing great, thank you for asking! How can I help you today — building a detailed career roadmap, explaining a topic, or coding practice?"),
        ("how are you", "I'm doing well and ready to help! What goal or topic are we focusing on today?"),
        ("hello!", "Hello! Welcome to Hunar. Tell me what skill or career goal you would like to build a roadmap for today."),
        ("hi there", "Hi! Glad you're here. Ask me anything about tech, management, marketing, communication, or your personalized learning plan."),
        ("who are you and what can you do?", "I'm Hunar, your AI Career Coach. I build detailed personalized roadmaps across 100 top skills (skipping skills you already know), explain topics with hands-on drills and verified references, and track mastery quizzes."),
        ("thank you so much!", "You're very welcome! Keep up the consistent daily study pace, and reach out whenever you want to tackle the next topic."),
        ("good morning", "Good morning! Ready to make progress on your roadmap or dive into a new skill today?"),
    ]
    goal_openers = [
        "Hi Hunar, can you help me get started with {goal}?",
        "Hello! I'm interested in {goal} — not sure where to begin.",
        "Hey, I am stuck deciding what to learn first for {goal}.",
        "Good morning, can you guide my next step on {goal}?",
        "Thanks Hunar, what should I focus on next for {goal}?",
    ]

    for idx in range(target_count):
        if split_role == "train" and idx % 5 < 2:
            q_txt, a_txt = en_greetings[idx % len(en_greetings)]
            sys_prompt = SYSTEM_WITH_TOOLS if idx % 2 == 0 else SYSTEM_PROMPT
            trk = "general"
        else:
            rm = roadmaps[idx % len(roadmaps)]
            goal = _en(rm["title"])
            q_txt = goal_openers[idx % len(goal_openers)].format(goal=goal)
            a_txt = (
                f"Happy to help! Would you like to build a detailed personalized **{goal}** roadmap tailored to your current skills and daily minutes, "
                f"or walk through a specific **{goal}** topic step by step?"
            )
            sys_prompt = SYSTEM_WITH_TOOLS if idx % 2 == 0 else SYSTEM_PROMPT
            trk = rm["id"]

        samples.append(
            {
                "task_type": "english_conversation",
                "language": "en",
                "track": trk,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": q_txt},
                    {"role": "assistant", "content": a_txt},
                ],
            }
        )
    return samples


def validate_dataset(records: list[dict[str, Any]], *, check_prompt_registry: bool = False) -> dict[str, Any]:
    """Enforce hygiene, JSON/tool-call syntax, URL grounding, <think> absence, prompt registry, and Gate 5/V2 rules."""
    errors: list[str] = []
    gate5_json_tasks = {"outline_brief", "module_overview", "module_topics", "topic_mcq"}
    gate5_placeholder_tasks = gate5_json_tasks | {
        "topic_teach", "topic_reexplain", "tool_sequence", "coaching_chat",
        "general_qa", "clarify", "today_and_progress", "passage_qa_general",
    }

    for idx, rec in enumerate(records):
        msgs = rec.get("messages") or []
        task_type = str(rec.get("task_type") or "")
        if len(msgs) < 2:
            errors.append(f"Sample {idx}: fewer than 2 messages")
            continue
        if check_prompt_registry and msgs[0].get("role") == "system":
            try:
                assert_prompt_matches_registry(msgs[0].get("content") or "", task_type)
            except Exception as exc:
                errors.append(f"Sample {idx} ({task_type}): {exc}")

        context_urls: set[str] = set()
        prompt_and_tool_blob_parts: list[str] = []
        for m in msgs:
            role = m.get("role")
            content = str(m.get("content") or "")
            for dirty in DIRTY_MARKERS:
                if dirty in content:
                    errors.append(f"Sample {idx} ({task_type}): dirty marker '{dirty}'")
            if THINK_TAG_RE.search(content):
                errors.append(f"Sample {idx} ({task_type}): disallowed <think> tag in role '{role}'")
            if role in {"system", "user", "tool"}:
                context_urls.update(u.rstrip(".,;:") for u in URL_RE.findall(content))
                prompt_and_tool_blob_parts.append(content)
            elif role == "assistant":
                # Check URL grounding
                ans_urls = {u.rstrip(".,;:") for u in URL_RE.findall(content)}
                ungrounded = ans_urls - context_urls
                if ungrounded:
                    errors.append(f"Sample {idx} ({task_type}): ungrounded URLs {ungrounded}")

                # Check <tool_call> validity if present
                tcs = TOOL_CALL_RE.findall(content)
                for raw_tc in tcs:
                    try:
                        parsed_tc = json.loads(raw_tc)
                        t_name = parsed_tc.get("name")
                        t_args = parsed_tc.get("arguments")
                        if t_name not in TOOL_NAMES or not isinstance(t_args, dict):
                            errors.append(f"Sample {idx}: invalid tool_call schema {raw_tc[:80]}")
                        elif not set(t_args.keys()).issubset(TOOL_ALLOWED_ARGS[t_name]):
                            errors.append(f"Sample {idx}: unexpected tool args {set(t_args.keys()) - TOOL_ALLOWED_ARGS[t_name]}")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: broken tool_call JSON ({exc})")

                ctx_blob = "\n".join(prompt_and_tool_blob_parts)
                if task_type in gate5_placeholder_tasks and not tcs:
                    for err in validate_placeholder_integrity(content, ctx_blob, forbid_raw_urls=True):
                        errors.append(f"Sample {idx} ({task_type}): {err}")

                # Check structured JSON & Gate 5 tasks
                if task_type == "roadmap_blueprint":
                    try:
                        obj = json.loads(content)
                        for key in ("career_goal", "roadmap_title", "skipped_skills", "phases"):
                            if key not in obj:
                                errors.append(f"Sample {idx}: missing roadmap key '{key}'")
                        for p in obj.get("phases") or []:
                            for mod in p.get("modules") or []:
                                if not str(mod.get("how_to_learn") or "").strip():
                                    errors.append(f"Sample {idx}: missing module how_to_learn")
                                for top in mod.get("topics") or []:
                                    if not isinstance(top, dict) or not str(top.get("title") or "").strip() or not str(top.get("details") or "").strip():
                                        errors.append(f"Sample {idx}: topic missing title/details dict")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid roadmap JSON ({exc})")
                elif task_type == "topic_workspace":
                    try:
                        obj = json.loads(content)
                        for key in ("topic_title", "learning_objectives", "explanation", "activities"):
                            if key not in obj:
                                errors.append(f"Sample {idx}: missing workspace key '{key}'")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid workspace JSON ({exc})")
                elif task_type == "outline_brief":
                    try:
                        obj = json.loads(content)
                        for err in validate_outline_brief(obj, ctx_blob):
                            errors.append(f"Sample {idx} (outline_brief): {err}")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid outline_brief JSON ({exc})")
                elif task_type == "module_overview":
                    try:
                        obj = json.loads(content)
                        for err in validate_module_overview(obj, extract_chunk_ids(ctx_blob), ctx_blob):
                            errors.append(f"Sample {idx} (module_overview): {err}")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid module_overview JSON ({exc})")
                elif task_type == "module_topics":
                    try:
                        obj = json.loads(content)
                        exp_h = (rec.get("meta") or {}).get("expected_est_hours")
                        for err in validate_module_topics(
                            obj,
                            extract_chunk_ids(ctx_blob),
                            extract_placeholders(ctx_blob),
                            expected_est_hours=exp_h,
                            context_text=ctx_blob,
                        ):
                            errors.append(f"Sample {idx} (module_topics): {err}")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid module_topics JSON ({exc})")
                elif task_type == "topic_teach":
                    is_off = bool((rec.get("meta") or {}).get("is_offline"))
                    for err in validate_topic_teach(
                        content,
                        extract_placeholders(ctx_blob),
                        is_offline=is_off,
                        context_text=ctx_blob,
                    ):
                        errors.append(f"Sample {idx} (topic_teach): {err}")
                elif task_type == "topic_mcq":
                    try:
                        obj = json.loads(content)
                        for err in validate_topic_mcq(obj, ctx_blob, extract_chunk_ids(ctx_blob)):
                            errors.append(f"Sample {idx} (topic_mcq): {err}")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid topic_mcq JSON ({exc})")

        if rec.get("language") != "en":
            errors.append(f"Sample {idx}: unexpected non-English sample language '{rec.get('language')}'")

    return {
        "total": len(records),
        "error_count": len(errors),
        "sample_errors": errors[:15],
    }


def _build_split_records(
    split_rms: list[dict[str, Any]],
    split_docs: list[dict[str, Any]],
    split_corpus: list[dict[str, Any]],
    rng: random.Random,
    *,
    split_role: str,
    counts: dict[str, int],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    # Core Hunar baseline tasks
    records.extend(_build_tool_calling_samples(split_rms, split_docs, rng, target_count=counts["tool_calling"]))
    records.extend(_build_roadmap_blueprint_samples(split_rms, rng, target_count=counts["roadmap_blueprint"]))
    records.extend(_build_topic_workspace_samples(split_rms, split_docs, rng, target_count=counts["topic_workspace"]))
    records.extend(_build_rag_qa_and_abstention_samples(split_rms, split_docs, rng, target_count=counts["rag"]))
    records.extend(_build_progress_and_mastery_samples(split_rms, rng, target_count=counts["progress_mastery"]))
    records.extend(
        _build_general_mentor_and_coding_samples(
            split_rms, rng, target_count=counts["general_mentor_coding"], split_role=split_role
        )
    )
    records.extend(
        _build_english_conversation_and_nlu_samples(
            split_rms, rng, target_count=counts["english_conversation"], split_role=split_role
        )
    )
    # V2 unstructured context, clarify, intent_and_tool_plan, general_qa, outline, module, teach, mcq, today, passage QA
    records.extend(
        build_v2_dataset_records(
            split_rms,
            split_docs,
            split_corpus,
            rng,
            split_role=split_role,
            counts=counts,
        )
    )
    records.extend(build_tool_sequence_samples(split_rms, split_docs, rng, target_count=counts["tool_sequence"]))
    return records


def build_and_write_qwen_dataset(seed: int = 42) -> dict[str, Any]:
    """Generate, validate, intra-train & cross-split dedup, verify zero-leakage, and save V2 SFT files (20-35k)."""
    rng = random.Random(seed)
    roadmaps, scraped_docs = _load_inputs()
    corpus_by_split = load_corpus_by_split()

    split_meta = split_roadmaps_and_docs(roadmaps, scraped_docs)
    train_rms = split_meta["train_roadmaps"]
    val_rms = split_meta["val_roadmaps"]
    test_rms = split_meta["test_roadmaps"]

    train_counts = {
        "clarify": 1200,
        "intent_and_tool_plan": 2200,
        "general_qa": 2000,
        "outline_brief": 2400,
        "module_overview": 1800,
        "module_topics": 2200,
        "topic_teach": 2000,
        "topic_mcq": 1500,
        "topic_reexplain": 900,
        "coaching_chat": 1100,
        "today_and_progress": 1200,
        "passage_qa_general": 420,
        "tool_sequence": 1400,
        "tool_calling": 900,
        "roadmap_blueprint": 500,
        "topic_workspace": 450,
        "rag": 850,
        "progress_mastery": 500,
        "general_mentor_coding": 600,
        "english_conversation": 350,
    }
    val_counts = {
        "clarify": 100,
        "intent_and_tool_plan": 160,
        "general_qa": 160,
        "outline_brief": 180,
        "module_overview": 150,
        "module_topics": 160,
        "topic_teach": 150,
        "topic_mcq": 120,
        "topic_reexplain": 80,
        "coaching_chat": 90,
        "today_and_progress": 100,
        "passage_qa_general": 0,
        "tool_sequence": 120,
        "tool_calling": 60,
        "roadmap_blueprint": 50,
        "topic_workspace": 45,
        "rag": 80,
        "progress_mastery": 50,
        "general_mentor_coding": 75,
        "english_conversation": 35,
    }
    test_counts = {
        "clarify": 120,
        "intent_and_tool_plan": 180,
        "general_qa": 180,
        "outline_brief": 200,
        "module_overview": 160,
        "module_topics": 180,
        "topic_teach": 170,
        "topic_mcq": 130,
        "topic_reexplain": 80,
        "coaching_chat": 100,
        "today_and_progress": 110,
        "passage_qa_general": 0,
        "tool_sequence": 130,
        "tool_calling": 80,
        "roadmap_blueprint": 60,
        "topic_workspace": 60,
        "rag": 95,
        "progress_mastery": 60,
        "general_mentor_coding": 80,
        "english_conversation": 45,
    }

    raw_train = _build_split_records(
        train_rms, split_meta["train_docs"], corpus_by_split.get("train", []), rng, split_role="train", counts=train_counts
    )
    raw_val = _build_split_records(
        val_rms, split_meta["val_docs"], corpus_by_split.get("val", []), rng, split_role="val", counts=val_counts
    )
    raw_test = _build_split_records(
        test_rms, split_meta["test_docs"], corpus_by_split.get("test", []), rng, split_role="test", counts=test_counts
    )

    for label, subset in (("train", raw_train), ("val", raw_val), ("test", raw_test)):
        validation = validate_dataset(subset, check_prompt_registry=True)
        if validation["error_count"] > 0:
            raise ValueError(f"Dataset quality gate failed on {label}: {validation['sample_errors']}")

    # L2: intra-train MinHash dedup FIRST, then cross-split exact + MinHash dedup
    raw_train, intra_train_dedupe = dedupe_intra_split_minhash(raw_train, threshold=0.92)
    train_set, val_set, test_set, dedupe_report = dedupe_splits_exact_and_minhash(
        raw_train, raw_val, raw_test, threshold=0.85
    )
    dedupe_report["intra_train_dedupe"] = intra_train_dedupe

    leakage_check = assert_no_leakage(
        train_set,
        val_set,
        test_set,
        held_out_test_tracks=split_meta["held_out_test_tracks"],
        held_out_kb_fingerprints=split_meta["held_out_kb_fingerprints"],
        minhash_threshold=0.85,
    )

    rng.shuffle(train_set)
    rng.shuffle(val_set)
    rng.shuffle(test_set)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for path, subset in ((TRAIN_JSONL, train_set), (VAL_JSONL, val_set), (TEST_JSONL, test_set)):
        with path.open("w", encoding="utf-8") as fh:
            for item in subset:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    all_records = train_set + val_set + test_set
    overall_validation = validate_dataset(all_records, check_prompt_registry=True)
    per_split_task_counts = {
        "train": dict(Counter(r["task_type"] for r in train_set)),
        "val": dict(Counter(r["task_type"] for r in val_set)),
        "test": dict(Counter(r["task_type"] for r in test_set)),
    }
    task_counts = dict(Counter(r["task_type"] for r in all_records))
    rag_total = task_counts.get("rag_qa", 0) + task_counts.get("rag_abstention", 0)
    rag_abstain_pct = round(100.0 * task_counts.get("rag_abstention", 0) / rag_total, 2) if rag_total else 0.0
    gqa_rows = [r for r in all_records if r.get("task_type") == "general_qa"]
    gqa_abstain = sum(1 for r in gqa_rows if (r.get("meta") or {}).get("is_abstain"))
    gqa_abstain_pct = round(100.0 * gqa_abstain / max(1, len(gqa_rows)), 2)

    est_tokens = sorted(
        int(round(sum(len(str(m.get("content") or "").split()) for m in (r.get("messages") or [])) * 1.33))
        for r in all_records
    )
    token_stats = {
        "min": est_tokens[0] if est_tokens else 0,
        "median": est_tokens[len(est_tokens) // 2] if est_tokens else 0,
        "p95": est_tokens[min(len(est_tokens) - 1, int(len(est_tokens) * 0.95))] if est_tokens else 0,
        "p99": est_tokens[min(len(est_tokens) - 1, int(len(est_tokens) * 0.99))] if est_tokens else 0,
        "max": est_tokens[-1] if est_tokens else 0,
    }
    gate5_tasks = (
        "outline_brief", "module_overview", "module_topics",
        "topic_teach", "topic_mcq", "topic_reexplain",
        "tool_sequence", "coaching_chat",
    )
    stats = {
        "total_samples": len(all_records),
        "splits": {"train": len(train_set), "val": len(val_set), "test": len(test_set)},
        "task_counts": task_counts,
        "per_split_task_counts": per_split_task_counts,
        "language_counts": dict(Counter(r["language"] for r in all_records)),
        "unique_tracks": len({r["track"] for r in all_records}),
        "split_track_counts": {
            "train": len({r["track"] for r in train_set}),
            "val": len({r["track"] for r in val_set}),
            "test": len({r["track"] for r in test_set}),
        },
        "held_out_test_tracks": split_meta["held_out_test_tracks"],
        "held_out_val_tracks": split_meta["held_out_val_tracks"],
        "held_out_categories": sorted({str(r.get("category") or "") for r in test_rms}),
        "scraped_web_docs_used": len(scraped_docs),
        "tavily_corpus_records_used": sum(len(v) for v in corpus_by_split.values()),
        "token_stats_est": token_stats,
        "v2_summary": {
            "general_qa_abstention_pct": gqa_abstain_pct,
            "prompt_registry_verified": True,
            "tools_count": len(HUNAR_TOOLS),
        },
        "gate5_summary": {
            "gate5_samples_total": sum(task_counts.get(t, 0) for t in gate5_tasks),
            "rag_abstention_pct": rag_abstain_pct,
            "tools_count": len(HUNAR_TOOLS),
        },
        "dedupe_report": dedupe_report,
        "leakage_check": leakage_check,
        "validation": overall_validation,
    }
    STATS_JSON.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


if __name__ == "__main__":
    summary = build_and_write_qwen_dataset()
    print(json.dumps(summary, indent=2))
