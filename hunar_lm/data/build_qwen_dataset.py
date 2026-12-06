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
}


def _track_family(rm_id: str, goal: str) -> str:
    blob = f"{rm_id} {goal}".lower()
    if any(k in blob for k in ("ml", "machine", "ai_", "ai ", "deep", "nlp", "llm", "vision", "mlops", "data_scient")):
        return "ml_ai"
    if any(k in blob for k in ("data_", "analyst", "analytics", "sql", "bi_", "database", "postgres")):
        return "data_sql"
    if any(k in blob for k in ("backend", "django", "fastapi", "flask", "api", "node", "spring", "golang", "rust", "laravel")):
        return "python_backend"
    if any(k in blob for k in ("frontend", "react", "vue", "angular", "next", "web_", "ui", "ux", "javascript", "typescript")):
        return "frontend_web"
    if any(k in blob for k in ("devops", "cloud", "aws", "azure", "gcp", "docker", "kubernetes", "sre", "linux", "terraform")):
        return "devops_cloud"
    if any(k in blob for k in ("cyber", "security", "pentest", "soc", "ethical_hack", "appsec")):
        return "cybersecurity"
    if any(k in blob for k in ("flutter", "android", "ios", "mobile", "kotlin", "swift", "react_native")):
        return "mobile_flutter"
    if any(k in blob for k in ("dsa", "algorithm", "system_design", "cpp", "java", "software_arch")):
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
    target_count: int = 800,
) -> list[dict[str, Any]]:
    """Build diverse general coding, concept comparison, career, and exact-math samples."""
    samples: list[dict[str, Any]] = []
    mentor_sys = (
        "You are Hunar, an expert bilingual (English & Roman Urdu) software & AI career mentor. "
        "Provide clear structured explanations, complete runnable fenced code blocks when code is asked, "
        "accurate schedule arithmetic, and zero invented URLs."
    )

    # 1. Code snippets (~32%)
    code_target = int(target_count * 0.32)
    code_variants = [
        "{prompt}",
        "As a learner preparing for my interviews, {prompt_lower}",
        "{prompt} Keep the code clean and practical.",
    ]
    for idx in range(code_target):
        trk, prompt, answer = _CODE_SNIPPET_CASES[idx % len(_CODE_SNIPPET_CASES)]
        p_lower = prompt[0].lower() + prompt[1:]
        user_msg = rng.choice(code_variants).format(prompt=prompt, prompt_lower=p_lower)
        samples.append(
            {
                "task_type": "general_mentor_coding",
                "language": "en",
                "track": trk,
                "messages": [
                    {"role": "system", "content": mentor_sys},
                    {"role": "user", "content": user_msg},
                    {"role": "assistant", "content": answer},
                ],
            }
        )

    # 2. Concept & career comparisons (~43%)
    comp_target = int(target_count * 0.43)
    for idx in range(comp_target):
        trk, prompt, answer = _CONCEPT_COMPARISON_CASES[idx % len(_CONCEPT_COMPARISON_CASES)]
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

    # 3. Multi-turn schedule math & follow-ups (~25%, exact Python arithmetic)
    rem = target_count - len(samples)
    for idx in range(rem):
        rm = roadmaps[idx % len(roadmaps)]
        goal = _en(rm["title"])
        mins = rng.choice([30, 45, 60, 75, 90, 120])
        days = rng.choice([28, 42, 60, 84, 90])
        weekly_hrs = round((mins * 7) / 60.0, 1)
        total_hrs = round((mins * days) / 60.0, 1)
        weeks = round(days / 7.0, 1)
        is_ur = (idx % 3 == 0)

        if is_ur:
            turn1_u = f"Main {days} days mein {goal} seekhna chahta hoon aur rozana {mins} minutes parh sakta hoon."
            turn1_a = f"Behtareen! {days} days ke {goal} roadmap par rozana {mins} minutes ke hisaab se aap structured practice kar sakte hain."
            turn2_u = "Hafte mein aur poore plan mein kitne ghante lagayenge?"
            turn2_a = (
                f"Rozana **{mins} minutes** ke hisaab se hafte mein **{weekly_hrs:g} hours/week** bante hain. "
                f"Poore **{days} days** (~{weeks:g} weeks) mein aap kul **{total_hrs:g} hours** study kareinge."
            )
            lang = "ur_rom"
        else:
            turn1_u = f"I want to prepare for {goal} in {days} days studying {mins} minutes per day."
            turn1_a = f"For your {days}-day {goal} roadmap at {mins} minutes per day, we pace concepts, coding drills, and quizzes across 4–5 phases."
            turn2_u = "And how many hours per week and total study hours is that?"
            turn2_a = (
                f"At **{mins} minutes per day**, that equals **{weekly_hrs:g} hours per week**. "
                f"Across **{days} days** (~{weeks:g} weeks), your total study investment is **{total_hrs:g} hours**."
            )
            lang = "en"

        samples.append(
            {
                "task_type": "general_mentor_coding",
                "language": lang,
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


def _build_bilingual_conversation_and_nlu_samples(
    roadmaps: list[dict[str, Any]],
    rng: random.Random,
    target_count: int = 900,
) -> list[dict[str, Any]]:
    """Teach exact EN/Roman-Urdu language matching, Pakistani texting NLU, and when NOT to call tools."""
    samples: list[dict[str, Any]] = []
    # (language, track, use_tools_system, user_prompt, assistant_reply)
    en_greetings = [
        ("how are you", "I'm doing great, thank you for asking! How can I help you today — a personalized career roadmap, coding practice, or a concept explanation?"),
        ("how r u today?", "I'm doing well and ready to help! What are we working on today — your roadmap, a coding question, or preparing for an interview?"),
        ("hello!", "Hello! Welcome back to Hunar. Tell me what skill or career goal you'd like to tackle today."),
        ("hi there", "Hi! Glad you're here. Ask me anything about coding, career tracks, or your learning plan."),
        ("who are you and what can you do?", "I'm Hunar, your bilingual AI career coach. I build personalized skill-skipping roadmaps, explain topics with code examples and verified docs, and grade diagnostic topic quizzes."),
        ("thank you so much!", "You're very welcome! Keep up the consistent daily progress, and reach out whenever you get stuck."),
        ("thanks for the help", "Happy to help! Let me know when you're ready for the next topic or quiz."),
    ]
    ur_greetings = [
        ("ap kesy ho", "Alhamdulillah main bilkul theek hoon, shukriya poochne ke liye! Aap batayein aaj main aap ki kya madad karoon — coding concept samjhna hai ya apna roadmap plan karna hai?"),
        ("aap kaise hain?", "Alhamdulillah main theek hoon! Aaj aap kis topic par kaam karna chahte hain — koi programming concept, project advice, ya roadmap?"),
        ("assalam o alaikum", "Wa alaikum assalam! Khush aamdeed. Batayein aaj aap kis skill ya career goal par focus karna chahte hain?"),
        ("aoa bhai kya haal hai", "Wa alaikum assalam! Main bilkul theek hoon, shukriya. Batayein aaj kis topic ya coding masle mein madad chahiye?"),
        ("kia hal h", "Alhamdulillah bilkul theek! Aaj study ya roadmap ke baray mein kya poochhna chahte hain?"),
        ("shukriya madad ke liye", "Koi baat nahi, khushi hui madad karke! Jab bhi kisi topic, code, ya quiz mein help chahiye ho zaroor poochein."),
        ("salam, ap kya kar sakte ho?", "Wa alaikum assalam! Main Hunar hoon, aap ka AI career coach. Main aap ki skills ke mutabiq personalized roadmap bana sakta hoon, English ya Roman Urdu mein coding samjha sakta hoon, aur topic quizzes ke zariye aap ki mastery track kar sakta hoon."),
    ]
    texting_ur_qna = [
        (
            "ml_engineer",
            "mjhe python aata hai ab ml seekhne k liye kia krna chahiye?",
            "Agar aap ko Python basics aate hain to next 3 steps par focus karein: 1) **NumPy & Pandas** se data cleaning aur arrays parhein, 2) **Probability & Linear Algebra** ki intuition clear karein, aur 3) **Scikit-Learn** par regression/classification models train karke evaluation metrics (`F1`, `ROC-AUC`) test karein.",
        ),
        (
            "backend_developer",
            "api aur rest api m kia farq hota h aasan lafzo m btao",
            "**API** ek general interface hota hai jo do software systems ko baat karne deta hai, jabke **REST API** web par HTTP methods (`GET`, `POST`, `PUT`, `DELETE`) aur clean resource URLs (`/users`, `/tasks`) ke rules follow karta hai taake frontend aur backend asaani se communicate karein.",
        ),
        (
            "frontend_developer",
            "react m useEffect kis lye use hota h smjhao?",
            "React mein `useEffect` side effects chalane ke liye use hota hai—jaise component load hone par API se data fetch karna, timers set karna, ya keyboard event listeners lagana. Cleanup function return karne se memory leaks nahi hotay.",
        ),
        (
            "data_analyst",
            "sql m where aur having m kia farq h?",
            "SQL mein `WHERE` grouping se **pehle** individual rows filter karta hai, jabke `HAVING` `GROUP BY` ke **baad** aggregated groups (jaise `COUNT(*) > 5`) par condition lagata hai.",
        ),
        (
            "devops_engineer",
            "docker aur virtual machine m farq kesy yad rkhu?",
            "Aasaan farq yeh hai: **Virtual Machine** poora naya operating system boot karti hai is liye heavy aur slow hoti hai, jabke **Docker Container** host ka Linux kernel share karta hai aur sirf app + dependencies pack karta hai—is liye tez aur lightweight hota hai.",
        ),
        (
            "backend_developer",
            "django orm m select_related kab lagaty hn?",
            "Jab aap ForeignKey ya OneToOne relation par loop chala rahe hon aur har item par extra SQL query na chalani ho (**N+1 problem** se bachne ke liye), tab `.select_related()` use karein taake data ek hi `JOIN` query mein aa jaye.",
        ),
    ]

    for idx in range(target_count):
        bucket = idx % 10
        if bucket in {0, 1, 2}:
            # Casual English greetings + negative tool-calling (teach model NOT to call tools on greetings)
            q_txt, a_txt = en_greetings[idx % len(en_greetings)]
            sys_prompt = SYSTEM_WITH_TOOLS if idx % 2 == 0 else SYSTEM_PROMPT
            samples.append(
                {
                    "task_type": "bilingual_conversation",
                    "language": "en",
                    "track": "general",
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": q_txt},
                        {"role": "assistant", "content": a_txt},
                    ],
                }
            )
        elif bucket in {3, 4, 5}:
            # Casual Pakistani texting Roman Urdu greetings + negative tool-calling
            q_txt, a_txt = ur_greetings[idx % len(ur_greetings)]
            sys_prompt = SYSTEM_WITH_TOOLS if idx % 2 == 0 else SYSTEM_PROMPT
            samples.append(
                {
                    "task_type": "bilingual_conversation",
                    "language": "ur_rom",
                    "track": "general",
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": q_txt},
                        {"role": "assistant", "content": a_txt},
                    ],
                }
            )
        elif bucket in {6, 7, 8}:
            # Messy texting Roman Urdu technical Q&A
            trk, q_txt, a_txt = texting_ur_qna[idx % len(texting_ur_qna)]
            samples.append(
                {
                    "task_type": "bilingual_conversation",
                    "language": "ur_rom",
                    "track": trk,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": q_txt},
                        {"role": "assistant", "content": a_txt},
                    ],
                }
            )
        else:
            # Ambiguous short prompt -> ask clarifying question rather than guessing tools
            rm = roadmaps[idx % len(roadmaps)]
            goal = _en(rm["title"])
            if idx % 20 == 9:
                u_q = "help me please"
                u_a = f"Of course! Are you looking for help with your **{goal}** roadmap, today's study tasks, or a specific coding question?"
                lang = "en"
            else:
                u_q = "mjhe madad chahiye"
                u_a = f"Zaroor! Batayein aap ko **{goal}** roadmap banana hai, aaj ka study task dekhna hai, ya koi topic samajhna hai?"
                lang = "ur_rom"
            samples.append(
                {
                    "task_type": "bilingual_conversation",
                    "language": lang,
                    "track": rm["id"],
                    "messages": [
                        {"role": "system", "content": SYSTEM_WITH_TOOLS},
                        {"role": "user", "content": u_q},
                        {"role": "assistant", "content": u_a},
                    ],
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
    all_records.extend(_build_tool_calling_samples(roadmaps, scraped_docs, rng, target_count=1600))
    all_records.extend(_build_roadmap_blueprint_samples(roadmaps, rng, target_count=1400))
    all_records.extend(_build_topic_workspace_samples(roadmaps, scraped_docs, rng, target_count=750))
    all_records.extend(_build_rag_qa_and_abstention_samples(roadmaps, scraped_docs, rng, target_count=750))
    all_records.extend(_build_progress_and_mastery_samples(roadmaps, rng, target_count=600))
    all_records.extend(_build_roman_urdu_samples(roadmaps, scraped_docs, rng, target_count=1400))
    all_records.extend(_build_general_mentor_and_coding_samples(roadmaps, rng, target_count=800))
    all_records.extend(_build_bilingual_conversation_and_nlu_samples(roadmaps, rng, target_count=900))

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
