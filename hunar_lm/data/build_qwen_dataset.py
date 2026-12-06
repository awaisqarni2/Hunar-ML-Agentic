"""Multi-task bilingual (English + Roman Urdu) Qwen2.5 SFT dataset builder.

Generates 4,500-5,500 high-diversity ChatML + Hermes <tool_call> conversations
from `verified_kb_v3.json` and `scraped_web_knowledge.jsonl`, validates every
sample against strict JSON, URL-grounding, and hygiene gates, and writes
stratified train/val/test splits.
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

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
]

TOOL_NAMES = {t["function"]["name"] for t in HUNAR_TOOLS}
TOOL_ALLOWED_ARGS = {
    t["function"]["name"]: set((t["function"]["parameters"].get("properties") or {}).keys())
    for t in HUNAR_TOOLS
}

SYSTEM_PROMPT = (
    "You are Hunar, a Multi-Agent Career Coach. You understand the learner's profile, "
    "retrieve grounded facts from Hunar's Hybrid RAG knowledge base, invoke Hunar tools using "
    "<tool_call>{\"name\": ..., \"arguments\": ...}</tool_call>, build personalized roadmaps "
    "(Phases -> Modules -> Topics -> Activities), and separate completion progress from skill mastery. "
    "Never invent URLs; cite only URLs present in context or tool output. Respond in English or Roman Urdu "
    "to match the user."
)

SYSTEM_WITH_TOOLS = (
    SYSTEM_PROMPT
    + "\nAvailable tools (use ONLY listed argument keys): "
    + "; ".join(
        f"{t['function']['name']}({', '.join((t['function']['parameters'].get('properties') or {}).keys())})"
        for t in HUNAR_TOOLS
    )
)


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
        "What is my current profile and daily study goal?",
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
                res_snippet = doc["summary"][:240]
            else:
                urls = _extract_urls_from_module(mod)
                res_title = mod_title
                res_url = urls[0] if urls else ""
                res_snippet = _en(mod.get("description"))[:240]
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
            user_msg = goal_templates[9]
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
    target_count: int = 1000,
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    levels = ["Beginner", "Intermediate", "Advanced"]
    daily_opts = [30, 45, 60, 90, 120]
    days_opts = [42, 60, 84, 90]

    for idx in range(target_count):
        rm = roadmaps[idx % len(roadmaps)]
        rm_id = rm["id"]
        goal = _en(rm["title"])
        phases = rm.get("phases") or []
        all_mods = [(p, m) for p in phases for m in (p.get("modules") or [])]
        if len(all_mods) < 2:
            continue

        # Choose 1-3 known skills from early modules so personalization skips them!
        num_known = min(len(all_mods) - 1, rng.choice([1, 2]))
        known_mods = all_mods[:num_known]
        known_titles = [_en(m["title"]) for _, m in known_mods]
        known_lower = {k.lower() for k in known_titles}

        level = rng.choice(levels)
        mins = rng.choice(daily_opts)
        days = rng.choice(days_opts)

        # Build RAG candidate summary with verified URLs
        rag_lines: list[str] = []
        blueprint_phases: list[dict[str, Any]] = []
        skipped_skills = [
            {"skill": k, "skip_reason": "Already marked as known in learner profile."}
            for k in known_titles
        ]

        for p_idx, p in enumerate(phases[:5]):
            p_title = _en(p["title"])
            raw_obj = _en(p.get("objective") or p.get("description") or "")
            if not raw_obj or any(g in raw_obj.lower() for g in ("explain the basics", "use the core skills", "complete a realistic", "explain projects")):
                p_obj = f"Master {p_title} concepts and applied workflows for {goal}."[:120]
            else:
                p_obj = raw_obj[:120]
            kept_modules: list[dict[str, Any]] = []
            for mod in (p.get("modules") or [])[:4]:
                m_title = _en(mod["title"])
                urls = _extract_urls_from_module(mod)
                topics_raw = (mod.get("topics") or [])[:5]
                topic_titles = [_en(t.get("title")) for t in topics_raw if _en(t.get("title"))]
                rag_lines.append(
                    f"- {p_title} | {mod['id']}: {m_title} (topics: {', '.join(topic_titles)}; url: {urls[0] if urls else 'none'})"
                )
                if m_title.lower() in known_lower:
                    continue
                if topic_titles:
                    raw_hours = int(mod.get("est_hours") or 0)
                    est_hours = raw_hours if raw_hours >= 4 else max(4, min(12, len(topic_titles) + 2 + p_idx))
                    kept_modules.append(
                        {
                            "id": str(mod["id"]),
                            "title": m_title,
                            "est_hours": est_hours,
                            "resource_urls": urls[:1],
                            "topics": topic_titles,
                        }
                    )
            if kept_modules:
                blueprint_phases.append(
                    {
                        "id": str(p["id"]),
                        "title": p_title,
                        "objective": p_obj,
                        "milestone": f"Pass {p_title} checks (>=70%)",
                        "modules": kept_modules,
                    }
                )

        if not blueprint_phases:
            continue

        user_prompt = (
            f"Generate a personalized 5-level roadmap blueprint JSON for this learner.\n"
            f"Profile: Goal={goal} | Level={level} | DailyMinutes={mins} | TargetDays={days} | KnownSkills={json.dumps(known_titles)}\n"
            f"Skip modules the learner already knows and use ONLY URLs from the RAG candidates below:\n"
            + "\n".join(rag_lines)
        )
        assistant_json = {
            "career_goal": goal,
            "roadmap_title": f"Personalized {goal} Roadmap",
            "target_days": days,
            "daily_minutes": mins,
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
        if not topics:
            continue
        topic = rng.choice(topics)
        t_title = _en(topic["title"])
        t_desc = _en(topic.get("description") or f"Learn and apply {t_title} in {mod_title}.")

        # Ground in scraped doc if available
        doc_pool = docs_by_track.get(rm_id) or []
        doc = rng.choice(doc_pool) if doc_pool else None
        mod_urls = _extract_urls_from_module(mod)
        verified_urls: list[str] = []
        rag_note = t_desc
        if doc and doc.get("url"):
            verified_urls.append(doc["url"])
            rag_note = f"{doc['title']}: {doc['summary'][:260]}"
        for u in mod_urls:
            if u not in verified_urls:
                verified_urls.append(u)
        verified_urls = verified_urls[:2]

        read_url = verified_urls[0] if verified_urls else None
        level = rng.choice(["Beginner", "Intermediate"])

        user_prompt = (
            f"Build a focused Learning Workspace JSON for topic '{t_title}' (Module: {mod_title}, Goal: {goal}, Level: {level}).\n"
            f"Include learning_objectives, explanation, and 4 activities (read, practice, quiz with 3 MCQs, project).\n"
            f"RAG Context: {rag_note}\n"
            f"Verified URLs: {', '.join(verified_urls) or 'none'}"
        )

        workspace_json = {
            "topic_title": t_title,
            "module_title": mod_title,
            "learning_objectives": [
                f"Understand core principles of {t_title}.",
                f"Apply {t_title} in a realistic {goal} task.",
                f"Verify understanding through diagnostic questions.",
            ],
            "explanation": f"{t_title} is part of {mod_title} for {goal}. {rag_note[:300]}",
            "activities": [
                {
                    "type": "read",
                    "title": f"Read: {t_title} Guide",
                    "instructions": f"Study the core definitions and examples of {t_title}.",
                    "est_minutes": 15,
                    "effort_weight": 1.0,
                    "is_required": True,
                    "resource_url": read_url,
                },
                {
                    "type": "practice",
                    "title": f"Practice: {t_title} Exercises",
                    "instructions": f"Solve 3 progressive exercises applying {t_title} inside {mod_title}.",
                    "est_minutes": 25,
                    "effort_weight": 1.5,
                    "is_required": True,
                    "resource_url": None,
                },
                {
                    "type": "quiz",
                    "title": f"Quiz: {t_title} Mastery Check",
                    "instructions": "Score at least 70% to mark skill mastery verified.",
                    "est_minutes": 10,
                    "effort_weight": 1.5,
                    "is_required": True,
                    "resource_url": None,
                    "questions": [
                        {
                            "question": f"What is the primary purpose of {t_title} in {mod_title}?",
                            "options": [
                                f"Solving core {mod_title} problems systematically",
                                "Replacing all version control tools",
                                "Skipping software testing completely",
                            ],
                            "correct_index": 0,
                            "rationale": f"{t_title} directly supports practical problem solving in {mod_title}.",
                        },
                        {
                            "question": f"When applying {t_title} for {goal}, what confirms real skill mastery?",
                            "options": [
                                "Only watching a video passively",
                                "Completing hands-on practice and scoring >=70% on assessment",
                                "Clicking Done without testing",
                            ],
                            "correct_index": 1,
                            "rationale": "Mastery requires verified practice and diagnostic assessment, not passive completion.",
                        },
                        {
                            "question": f"Which sequence best builds durable competence in {t_title}?",
                            "options": [
                                "Concept -> Guided Practice -> Diagnostic Quiz -> Mini Project",
                                "Random advanced frameworks first",
                                "Memorizing terms without practice",
                            ],
                            "correct_index": 0,
                            "rationale": "Structured scaffolding turns concepts into applied skill.",
                        },
                    ],
                },
                {
                    "type": "project",
                    "title": f"Mini Project: {t_title} Deliverable",
                    "instructions": f"Build and document a small {t_title} artifact for your {goal} portfolio.",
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
    ]
    qa_templates = [
        "Explain {topic} based strictly on the Hunar RAG context.",
        "How does {topic} fit into becoming a {goal}? Use only the verified context below.",
        "Summarize the key concepts and official resource for {topic}.",
    ]

    for idx in range(target_count):
        if idx % 4 == 0:
            # Explicit abstention (~25%)
            rm = roadmaps[idx % len(roadmaps)]
            goal = _en(rm["title"])
            q = rng.choice(abstain_templates_en).format(goal=goal)
            mod = (rm.get("phases") or [{}])[0].get("modules", [{}])[0]
            ctx = f"Verified Hunar RAG Context:\n- Track: {goal} | Module: {_en(mod.get('title'))} — {_en(mod.get('description'))[:180]}"
            ans = (
                f"The provided Hunar RAG context does not contain that live, private, or external data for {goal}, "
                "so I cannot answer it reliably without inventing information. I can help with your learning roadmap, verified official documentation, or topic practice instead."
            )
            samples.append(
                {
                    "task_type": "rag_abstention",
                    "language": "en",
                    "track": rm["id"],
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"{ctx}\n\nQuestion: {q}"},
                        {"role": "assistant", "content": ans},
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
                summary = doc["summary"]
                headings = ", ".join(doc.get("headings") or [])
                goal_label = track.replace("_", " ").title()
                q = rng.choice(qa_templates).format(topic=topic, goal=goal_label)
                ctx = (
                    f"Verified Hunar RAG Context:\n"
                    f"- [{doc['id']}] {title} ({doc['source_name']}) | URL: {url}\n"
                    f"  Headings: {headings}\n"
                    f"  Summary: {summary}"
                )
                ans = (
                    f"Based on Hunar's verified knowledge base ({title}): {summary[:420]} "
                    f"To build real mastery in {goal_label}, read the official guide at {url} and follow it with hands-on practice."
                )
            else:
                rm = roadmaps[idx % len(roadmaps)]
                track = rm["id"]
                goal_label = _en(rm["title"])
                mod = (rm.get("phases") or [{}])[0].get("modules", [{}])[0]
                topic = _en(mod.get("title"))
                urls = _extract_urls_from_module(mod)
                url = urls[0] if urls else ""
                desc = _en(mod.get("description"))
                q = rng.choice(qa_templates).format(topic=topic, goal=goal_label)
                ctx = f"Verified Hunar RAG Context:\n- {goal_label} / {topic}: {desc} URL: {url or 'none'}"
                cite = f" Verified resource: {url}" if url else ""
                ans = f"In the {goal_label} roadmap, **{topic}** covers: {desc}.{cite}"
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
                snippet = doc["summary"][:260]
                ctx = f"Verified Hunar RAG Context:\n- {doc['title']} | URL: {url}\n  Summary: {snippet}"
                cite = f" Tafseeli official guide yahan parh sakte hain: {url}"
            else:
                urls = _extract_urls_from_module(mod)
                url = urls[0] if urls else ""
                snippet = _en(mod.get("description"))[:220]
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
        else:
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
    return samples


def validate_dataset(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Enforce hygiene, JSON/tool-call syntax, URL grounding, and Roman Urdu checks."""
    errors: list[str] = []
    for idx, rec in enumerate(records):
        msgs = rec.get("messages") or []
        if len(msgs) < 2:
            errors.append(f"Sample {idx}: fewer than 2 messages")
            continue

        context_urls: set[str] = set()
        for m in msgs:
            role = m.get("role")
            content = str(m.get("content") or "")
            for dirty in DIRTY_MARKERS:
                if dirty in content:
                    errors.append(f"Sample {idx} ({rec.get('task_type')}): dirty marker '{dirty}'")
            if role in {"system", "user", "tool"}:
                context_urls.update(u.rstrip(".,;:") for u in URL_RE.findall(content))
            elif role == "assistant":
                # Check URL grounding
                ans_urls = {u.rstrip(".,;:") for u in URL_RE.findall(content)}
                ungrounded = ans_urls - context_urls
                if ungrounded:
                    errors.append(f"Sample {idx} ({rec.get('task_type')}): ungrounded URLs {ungrounded}")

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

                # Check structured JSON tasks
                if rec.get("task_type") == "roadmap_blueprint":
                    try:
                        obj = json.loads(content)
                        for key in ("career_goal", "roadmap_title", "skipped_skills", "phases"):
                            if key not in obj:
                                errors.append(f"Sample {idx}: missing roadmap key '{key}'")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid roadmap JSON ({exc})")
                elif rec.get("task_type") == "topic_workspace":
                    try:
                        obj = json.loads(content)
                        for key in ("topic_title", "learning_objectives", "explanation", "activities"):
                            if key not in obj:
                                errors.append(f"Sample {idx}: missing workspace key '{key}'")
                    except Exception as exc:
                        errors.append(f"Sample {idx}: invalid workspace JSON ({exc})")

                # Check Roman Urdu authenticity on non-tool-call text turns
                if rec.get("language") == "ur_rom" and not tcs:
                    words = set(re.findall(r"[a-zA-Z]+", content.lower()))
                    if not (words & ROMAN_URDU_MARKERS):
                        errors.append(f"Sample {idx}: Roman Urdu reply lacks Roman Urdu markers")

    return {
        "total": len(records),
        "error_count": len(errors),
        "sample_errors": errors[:15],
    }


def build_and_write_qwen_dataset(seed: int = 42) -> dict[str, Any]:
    """Generate, validate, stratify-split, and save the Hunar-Qwen SFT dataset."""
    rng = random.Random(seed)
    roadmaps, scraped_docs = _load_inputs()

    all_records: list[dict[str, Any]] = []
    all_records.extend(_build_tool_calling_samples(roadmaps, scraped_docs, rng, target_count=1400))
    all_records.extend(_build_roadmap_blueprint_samples(roadmaps, rng, target_count=1000))
    all_records.extend(_build_topic_workspace_samples(roadmaps, scraped_docs, rng, target_count=750))
    all_records.extend(_build_rag_qa_and_abstention_samples(roadmaps, scraped_docs, rng, target_count=750))
    all_records.extend(_build_progress_and_mastery_samples(roadmaps, rng, target_count=600))
    all_records.extend(_build_roman_urdu_samples(roadmaps, scraped_docs, rng, target_count=900))

    validation = validate_dataset(all_records)
    if validation["error_count"] > 0:
        raise ValueError(f"Dataset quality gate failed: {validation['sample_errors']}")

    # Stratified split by task_type: 85% train, 7.5% val, 7.5% test
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in all_records:
        by_task[rec["task_type"]].append(rec)

    train_set: list[dict[str, Any]] = []
    val_set: list[dict[str, Any]] = []
    test_set: list[dict[str, Any]] = []

    for task_type, bucket in sorted(by_task.items()):
        rng.shuffle(bucket)
        n = len(bucket)
        n_val = max(1, int(round(n * 0.075)))
        n_test = max(1, int(round(n * 0.075)))
        val_set.extend(bucket[:n_val])
        test_set.extend(bucket[n_val : n_val + n_test])
        train_set.extend(bucket[n_val + n_test :])

    rng.shuffle(train_set)
    rng.shuffle(val_set)
    rng.shuffle(test_set)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for path, subset in ((TRAIN_JSONL, train_set), (VAL_JSONL, val_set), (TEST_JSONL, test_set)):
        with path.open("w", encoding="utf-8") as fh:
            for item in subset:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    stats = {
        "total_samples": len(all_records),
        "splits": {"train": len(train_set), "val": len(val_set), "test": len(test_set)},
        "task_counts": dict(Counter(r["task_type"] for r in all_records)),
        "language_counts": dict(Counter(r["language"] for r in all_records)),
        "unique_tracks": len({r["track"] for r in all_records}),
        "scraped_web_docs_used": len(scraped_docs),
        "validation": validation,
    }
    STATS_JSON.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


if __name__ == "__main__":
    summary = build_and_write_qwen_dataset()
    print(json.dumps(summary, indent=2))
