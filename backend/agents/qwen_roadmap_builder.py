"""2-Stage Hunar-Qwen Personalized Roadmap Blueprint & Topic Workspace Builder.

Stage 1 (`build_qwen_custom_template`):
  Uses Hybrid RAG + live-scraped web docs + learner profile (known skills,
  weaknesses, level, daily minutes) to generate a compact, verified
  Phase -> Module -> Topic blueprint via fine-tuned Hunar-Qwen, strictly
  stripping any ungrounded URLs.

Stage 2 (`build_qwen_topic_workspace`):
  Generates or provides a grounded 4-activity Learning Workspace
  (`read`, `practice`, `quiz` with 3 MCQs, `project`) for any clicked topic.
"""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any, Callable

from hunar_ml.llama_client import qwen_base_url, qwen_chat
from hunar_ml.rag import extract_verified_urls, retrieve_with_live_web

_ROOT = Path(__file__).resolve().parents[2]
_VERIFIED_KB_JSON = _ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"


@lru_cache(maxsize=1)
def _load_verified_kb_roadmaps() -> list[dict[str, Any]]:
    if not _VERIFIED_KB_JSON.exists():
        return []
    try:
        data = json.loads(_VERIFIED_KB_JSON.read_text(encoding="utf-8"))
        return list(data.get("roadmaps") or [])
    except Exception:
        return []


def _match_kb_roadmap(goal: str) -> dict[str, Any] | None:
    goal_l = str(goal or "").strip().lower()
    if not goal_l:
        return None
    goal_tokens = set(re.findall(r"[a-z0-9]+", goal_l))
    best_rm = None
    best_score = 0
    for rm in _load_verified_kb_roadmaps():
        rm_id = str(rm.get("id") or "").lower().replace("_", " ")
        title_obj = rm.get("title")
        title_en = (title_obj.get("en", "") if isinstance(title_obj, dict) else str(title_obj or "")).lower()
        aliases = [str(a).lower() for a in (rm.get("aliases") or [])]
        if goal_l == rm_id or goal_l == title_en or goal_l in aliases:
            return rm
        hay_tokens = set(re.findall(r"[a-z0-9]+", f"{rm_id} {title_en} {' '.join(aliases)}"))
        overlap = len(goal_tokens & hay_tokens)
        if overlap > best_score:
            best_score = overlap
            best_rm = rm
    return best_rm if best_score >= 1 else None

SYSTEM_BLUEPRINT_PROMPT = (
    "You are Hunar, a Multi-Agent Career Coach. Build detailed, personalized roadmaps "
    "(Phases -> Modules with how_to_learn -> Detailed Main Topics with title, details, est_minutes) "
    "tailored to the learner's profile, bio, prompt goals, and daily time while skipping already known skills "
    "and citing ONLY verified URLs from the RAG candidates. Output valid JSON only."
)

SYSTEM_WORKSPACE_PROMPT = (
    "You are Hunar, a Multi-Agent Career Coach. Build a focused Learning Workspace JSON "
    "with learning_objectives, explanation, and 4 activities (read, practice, quiz with 3 MCQs, project). "
    "Write a crisp, original 2-3 sentence technical explanation (never copy-paste broken fragments). "
    "For the 3 quiz MCQs, write topic-specific technical questions and plausible technical distractors "
    "(never generic filler options like 'Replacing all version control tools'). "
    "Cite ONLY verified URLs from context. Output valid JSON only."
)


def _clip_clean(text: str, max_chars: int = 220) -> str:
    """Strip citation brackets like `[ 1 ]` and trim cleanly on sentence/word boundaries."""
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


def _extract_json_dict(raw_text: str) -> dict[str, Any] | None:
    raw = str(raw_text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except Exception:
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(raw[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _gather_rag_and_urls(
    query: str,
    *,
    research: dict[str, Any] | None = None,
    top_k: int = 8,
    allow_live_scrape: bool = True,
) -> tuple[list[dict[str, Any]], set[str]]:
    evidence = retrieve_with_live_web(
        query,
        top_k=top_k,
        allow_live_scrape=allow_live_scrape,
    )
    allowed_urls = extract_verified_urls(evidence)
    for src in (research or {}).get("sources") or []:
        if isinstance(src, dict):
            url = str(src.get("url") or "").strip()
            if url.startswith(("http://", "https://")):
                allowed_urls.add(url)
                if len(evidence) < 12:
                    evidence.append(
                        {
                            "id": "research",
                            "title": str(src.get("title") or url),
                            "url": url,
                            "snippet": _clip_clean(str(src.get("content") or ""), 320),
                            "source_name": "Web Research",
                        }
                    )
    return evidence, allowed_urls


def build_qwen_custom_template(
    goal_text: str,
    *,
    profile: Any,
    total_days: int = 84,
    daily_minutes: int = 60,
    user_prompt: str = "",
    research: dict[str, Any] | None = None,
    allow_live_scrape: bool = True,
    chat_fn: Callable[..., dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """Return (template_dict, skipped_skills) built by fine-tuned Hunar-Qwen, or None."""
    active_chat = chat_fn or (qwen_chat if qwen_base_url() else None)
    if active_chat is None:
        return None

    goal = str(goal_text or getattr(profile, "goal", "") or "").strip()
    if not goal:
        return None

    known_skills = list(getattr(profile, "skills", None) or [])
    weaknesses = list(getattr(profile, "identified_weaknesses", None) or [])
    level = str(getattr(profile, "level", "") or "Beginner").strip()
    user_bio = str(getattr(profile, "about", "") or "").strip()
    custom_focus = str(user_prompt or "").strip()

    evidence, allowed_urls = _gather_rag_and_urls(
        f"{goal} roadmap skills modules",
        research=research,
        top_k=10,
        allow_live_scrape=allow_live_scrape,
    )

    rag_lines: list[str] = []
    matched_kb = _match_kb_roadmap(goal)
    if matched_kb:
        for p in (matched_kb.get("phases") or [])[:5]:
            p_title = p["title"].get("en", "") if isinstance(p.get("title"), dict) else str(p.get("title") or "Phase")
            for mod in (p.get("modules") or [])[:4]:
                m_title = mod["title"].get("en", "") if isinstance(mod.get("title"), dict) else str(mod.get("title") or "")
                mod_how = _clip_clean(str(mod.get("how_to_learn") or ""), 160)
                t_parts = []
                for t in (mod.get("topics") or [])[:5]:
                    if isinstance(t, dict):
                        tt = t["title"].get("en", "") if isinstance(t.get("title"), dict) else str(t.get("title") or "")
                        td = _clip_clean(str(t.get("details") or ""), 100)
                        if tt:
                            t_parts.append(f"{tt} ({td})" if td else tt)
                    elif isinstance(t, str) and t.strip():
                        t_parts.append(t.strip())
                mod_urls = [
                    str(r.get("url") or "").strip()
                    for r in (mod.get("docs") or []) + (mod.get("videos") or [])
                    if isinstance(r, dict) and str(r.get("url") or "").startswith(("http://", "https://"))
                ]
                for u in mod_urls[:2]:
                    allowed_urls.add(u)
                how_seg = f" | how_to_learn: {mod_how}" if mod_how else ""
                rag_lines.append(
                    f"- {p_title} | {mod.get('id', 'm')}: {m_title}{how_seg} | "
                    f"topics: {'; '.join(t_parts)} | urls: {', '.join(mod_urls[:2]) if mod_urls else 'none'}"
                )

    for idx, item in enumerate(evidence[:6], start=1):
        url_part = item.get("url") or "none"
        notes = _clip_clean(str(item.get("snippet", "")), 160)
        rag_lines.append(
            f"- Live/RAG {idx} | r{idx}: {item.get('title', 'Skill')} "
            f"(notes: {notes}; url: {url_part})"
        )

    if not rag_lines:
        return None

    weak_note = f" | FocusWeaknesses={json.dumps(weaknesses[:4])}" if weaknesses else ""
    bio_line = f"UserDescription: {user_bio}\n" if user_bio else ""
    focus_line = f"UserPrompt: {custom_focus}\n" if custom_focus else ""
    bp_prompt = (
        "Generate a detailed, personalized roadmap blueprint JSON for this learner.\n"
        f"Profile: Goal={goal} | Level={level} | DailyMinutes={int(daily_minutes)} | "
        f"TargetDays={int(total_days)} | KnownSkills={json.dumps(known_skills)}{weak_note}\n"
        f"{bio_line}{focus_line}"
        "Skip modules the learner already knows, include concrete how_to_learn guidance and detailed topics per module, "
        "and use ONLY URLs from the RAG candidates below:\n"
        + "\n".join(rag_lines)
    )

    chat_messages = [
        {"role": "system", "content": SYSTEM_BLUEPRINT_PROMPT},
        {"role": "user", "content": bp_prompt},
    ]
    if chat_fn is None:
        resp = active_chat(
            chat_messages,
            temperature=0.15,
            max_tokens=2600,
            timeout=110,
        )
    else:
        resp = active_chat(
            chat_messages,
            temperature=0.15,
            max_tokens=2600,
        )
    if not resp or not resp.get("text"):
        return None

    parsed = _extract_json_dict(resp["text"])
    phases = (parsed or {}).get("phases")
    if not isinstance(phases, list) or not phases:
        return None

    # Convert blueprint phases -> modules -> topics into Hunar's Milestone template shape
    known_lower = {str(s).strip().lower() for s in known_skills if str(s).strip()}
    milestones: list[dict[str, Any]] = []
    default_url = next(iter(sorted(allowed_urls)), "")

    for p_idx, phase in enumerate(phases):
        if not isinstance(phase, dict):
            continue
        p_title = str(phase.get("title") or "Phase").strip()
        p_desc = str(phase.get("objective") or f"Master core skills in {p_title}.").strip()
        items: list[dict[str, Any]] = []
        for mod in phase.get("modules") or []:
            if not isinstance(mod, dict):
                continue
            m_title = str(mod.get("title") or "").strip()
            if not m_title or m_title.lower() in known_lower:
                continue
            raw_urls = [
                str(u).strip()
                for u in (mod.get("resource_urls") or [])
                if str(u).strip() in allowed_urls
            ]
            doc_url = raw_urls[0] if raw_urls else default_url
            subtopics = []
            for t in mod.get("topics") or []:
                if isinstance(t, dict) and str(t.get("title") or "").strip():
                    st_entry: dict[str, Any] = {
                        "title": str(t["title"]).strip(),
                        "minutes": max(15, int(t.get("est_minutes") or 30)),
                    }
                    if str(t.get("details") or "").strip():
                        st_entry["details"] = str(t["details"]).strip()
                    subtopics.append(st_entry)
                elif isinstance(t, str) and t.strip():
                    subtopics.append({"title": t.strip(), "minutes": 30})
            raw_hours = int(mod.get("est_hours") or 0)
            est_hours = raw_hours if raw_hours >= 4 else max(4, min(12, len(subtopics) + 3 + p_idx))
            total_mins = max(sum(st["minutes"] for st in subtopics), est_hours * 45)
            mod_how = str(mod.get("how_to_learn") or "").strip()
            items.append(
                {
                    "title": m_title,
                    "description": mod_how or f"Learn and practice {m_title} with structured concepts, drills, and a diagnostic mastery check.",
                    "how_to_learn": mod_how,
                    "minutes": max(60, total_mins),
                    "video_title": f"{m_title} Tutorial",
                    "video_channel": "Verified Study Guide",
                    "doc_title": f"{m_title} Documentation",
                    "doc_url": doc_url,
                    "practice": mod_how or f"Complete guided exercises and a 70%+ mastery quiz on {m_title}.",
                    "subtopics": subtopics or [{"title": f"{m_title} Core Concepts", "minutes": 45}],
                    "activities": ["read", "practice", "quiz", "project"],
                }
            )
        if items:
            milestones.append({"title": p_title, "description": p_desc, "items": items})

    if not milestones:
        return None

    skipped_raw = parsed.get("skipped_skills") if isinstance(parsed.get("skipped_skills"), list) else []
    skipped_skills = [
        item if isinstance(item, dict) else {"skill": str(item), "skip_reason": "Already known in profile."}
        for item in skipped_raw
    ]
    if not skipped_skills and known_skills:
        skipped_skills = [{"skill": s, "skip_reason": "Already known in learner profile."} for s in known_skills]

    template = {
        "title": str(parsed.get("roadmap_title") or f"{goal} Roadmap").strip(),
        "keywords": (goal.lower(),),
        "sources": {
            "rag": "Hunar Hybrid RAG + Live Web Scraper",
            "verified_urls": sorted(allowed_urls)[:8],
        },
        "milestones": milestones,
    }
    return template, skipped_skills


def _fallback_workspace(
    topic: str,
    *,
    milestone: str,
    goal: str,
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    read_url = next((e["url"] for e in evidence if e.get("url")), None)
    snippet = evidence[0]["snippet"] if evidence else f"Core concepts and practical workflow for {topic}."
    ctx_label = milestone or goal or "your track"
    return {
        "topic_title": topic,
        "module_title": milestone or topic,
        "learning_objectives": [
            f"Understand the core mental model and purpose of {topic}.",
            f"Apply {topic} cleanly in a practical {ctx_label} task.",
            f"Pass a diagnostic mastery check (>=70%) on {topic}.",
        ],
        "explanation": f"{topic} inside {ctx_label}: {_clip_clean(snippet, 360)}",
        "activities": [
            {
                "type": "read",
                "title": f"Read: {topic} Guide",
                "instructions": f"Study the definitions, intuition, and official reference for {topic}.",
                "est_minutes": 15,
                "effort_weight": 1.0,
                "is_required": True,
                "resource_url": read_url,
            },
            {
                "type": "practice",
                "title": f"Practice: {topic} Hands-On Drills",
                "instructions": f"Write and test 2-3 small examples using {topic} without copying blindly.",
                "est_minutes": 25,
                "effort_weight": 1.5,
                "is_required": True,
                "resource_url": None,
            },
            {
                "type": "quiz",
                "title": f"Quiz: {topic} Mastery Check",
                "instructions": "Score at least 70% to verify skill mastery before advancing.",
                "est_minutes": 10,
                "effort_weight": 1.5,
                "is_required": True,
                "resource_url": None,
                "questions": [
                    {
                        "question": f"What is the primary goal of applying {topic} in {ctx_label}?",
                        "options": [
                            f"Solving {ctx_label} problems cleanly and reliably",
                            "Skipping testing and validation entirely",
                            "Replacing all documentation with guesswork",
                        ],
                        "correct_index": 0,
                        "rationale": f"{topic} directly powers reliable implementation in {ctx_label}.",
                    },
                    {
                        "question": f"What confirms real skill mastery in {topic}?",
                        "options": [
                            "Clicking Done without practicing",
                            "Completing hands-on drills and scoring >=70% on the assessment",
                            "Only watching a 10-hour video passively",
                        ],
                        "correct_index": 1,
                        "rationale": "Hunar separates completion from skill mastery verified by practice & quiz scores.",
                    },
                    {
                        "question": f"If you score below 70% on {topic}, what should you do next?",
                        "options": [
                            "Jump straight to an unrelated advanced phase",
                            "Ignore weak concepts forever",
                            "Review missed concepts and finish targeted practice first",
                        ],
                        "correct_index": 2,
                        "rationale": "Needs Review remediation closes skill gaps before harder modules.",
                    },
                ],
            },
            {
                "type": "project",
                "title": f"Mini Project: {topic} Deliverable",
                "instructions": f"Build a small verifiable output applying {topic} in {goal or ctx_label}.",
                "est_minutes": 30,
                "effort_weight": 2.0,
                "is_required": False,
                "resource_url": None,
            },
        ],
        "verified_urls": [u for u in (e.get("url") for e in evidence) if u],
        "llm_used": False,
    }


def build_qwen_topic_workspace(
    topic: str,
    *,
    milestone: str = "",
    goal: str = "",
    level: str = "Beginner",
    allow_live_scrape: bool = True,
    chat_fn: Callable[..., dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Build Stage 2 Topic Learning Workspace (objectives + 4 activities + 3-MCQ quiz)."""
    evidence, allowed_urls = _gather_rag_and_urls(
        f"{topic} {milestone} {goal}".strip(),
        top_k=4,
        allow_live_scrape=allow_live_scrape,
    )
    active_chat = chat_fn or (qwen_chat if qwen_base_url() else None)
    if active_chat is not None:
        rag_note = "; ".join(f"{e['title']}: {_clip_clean(e.get('snippet', ''), 180)}" for e in evidence[:2]) or topic
        urls_str = ", ".join(sorted(allowed_urls)[:3]) or "none"
        user_prompt = (
            f"Build a focused Learning Workspace JSON for topic '{topic}' "
            f"(Module: {milestone or topic}, Goal: {goal or 'Career Track'}, Level: {level}).\n"
            f"Include learning_objectives, a clean original 2-3 sentence technical explanation, and 4 activities "
            f"(read, practice, quiz with 3 topic-specific technical MCQs, project).\n"
            f"Do NOT include generic filler MCQ options.\n"
            f"RAG Context: {rag_note}\n"
            f"Verified URLs: {urls_str}"
        )
        ws_messages = [
            {"role": "system", "content": SYSTEM_WORKSPACE_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        if chat_fn is None:
            resp = active_chat(
                ws_messages,
                temperature=0.2,
                max_tokens=1100,
                timeout=60,
            )
        else:
            resp = active_chat(
                ws_messages,
                temperature=0.2,
                max_tokens=1100,
            )
        parsed = _extract_json_dict((resp or {}).get("text") or "")
        if parsed and isinstance(parsed.get("activities"), list) and len(parsed["activities"]) >= 3:
            cleaned_activities = []
            for act in parsed["activities"]:
                if not isinstance(act, dict):
                    continue
                act_copy = dict(act)
                r_url = str(act_copy.get("resource_url") or "").strip()
                if r_url and r_url not in allowed_urls:
                    act_copy["resource_url"] = None
                cleaned_activities.append(act_copy)
            if cleaned_activities:
                return {
                    "topic_title": str(parsed.get("topic_title") or topic),
                    "module_title": str(parsed.get("module_title") or milestone or topic),
                    "learning_objectives": list(parsed.get("learning_objectives") or []),
                    "explanation": _clip_clean(str(parsed.get("explanation") or ""), 650),
                    "activities": cleaned_activities,
                    "verified_urls": sorted(allowed_urls),
                    "llm_used": True,
                }

    return _fallback_workspace(topic, milestone=milestone, goal=goal, evidence=evidence)
