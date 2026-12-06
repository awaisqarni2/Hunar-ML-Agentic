"""Local language component for HunarML.

This is not a general-purpose LLM. It is a small Hunar-domain generator:
classification prompts get classifier answers, Chat Brain prompts get
JSON, tracker prompts get number-safe coaching text, and general chat
answers are grounded in the local corpus. Complex roadmap JSON stages
return None so the existing deterministic pipeline fallbacks build the
plan from HunarML research evidence.
"""

import json
import re

from .corpus import search_corpus
from .intent import classify_chat_brain, classify_intent
from .llama_client import qwen_base_url, qwen_chat, qwen_model_name, qwen_reply
from .rag import extract_verified_urls, format_rag_context, retrieve_rag_evidence

MODEL_ID = "hunar-ml-v1"
PROVIDER_ID = "hunar_ml"
LABEL = "HunarML"


def _extract_message(prompt):
    text = str(prompt or "")
    patterns = [
        r'Current user message:\s*(.+)\s*$',
        r'Message:\s*"([^"]+)"',
        r'The user said:\s*"([^"]+)"',
        r'User message:\s*(.+)\s*$',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1).strip().strip('"')
    return text.strip()


def _extract_previous(prompt):
    match = re.search(r"previous message was:\s*\"([^\"]+)\"", str(prompt or ""), flags=re.IGNORECASE)
    return match.group(1).strip() if match else ""


def _is_classifier_prompt(prompt, system):
    blob = f"{system or ''}\n{prompt or ''}".lower()
    return "classify this chat message" in blob or "intent classifier" in blob


def _is_chat_brain_prompt(prompt, system):
    blob = f"{system or ''}\n{prompt or ''}".lower()
    return "chat brain" in blob and "profile_updates" in blob


def _competency_json(prompt):
    goal_match = re.search(r"Goal:\s*(.+)", str(prompt or ""))
    goal = goal_match.group(1).strip() if goal_match else "the goal"
    sources = search_corpus(f"{goal} skills topics", top_k=6)
    topics = []
    for source in sources:
        title = str(source.get("title") or "")
        if "—" in title:
            topics.append(title.split("—", 1)[1].strip())
    topics = list(dict.fromkeys(topics))[:8] or [f"{goal} fundamentals", f"{goal} applied practice"]
    return json.dumps({
        "hard_skills": topics,
        "tools": ["Git", "Documentation", "Debugging tools"],
        "theory": [f"{goal} core principles", "Best practices and trade-offs"],
        "soft_skills": ["Technical communication", "Problem decomposition"],
        "portfolio_projects": [f"{goal} starter project", f"{goal} capstone project"],
        "credentials_certifications": [],
        "networking": ["Share project write-ups", "Ask for peer feedback"],
        "job_search_skills": ["Resume positioning", "Interview preparation"],
        "unknown_unknowns": [f"Current employer expectations for {goal}"],
        "research_questions": [
            f"What skills do {goal} job posts ask for?",
            f"What projects prove {goal} ability?",
            f"What mistakes slow down {goal} learners?",
        ],
    })


def _proven_path_json(prompt):
    urls = re.findall(r"https?://[^\s)\]]+", str(prompt or ""))
    evidence = [{"source_url": url, "claim": "Source supports structured progression and project practice."} for url in urls[:5]]
    return json.dumps({
        "common_sequence": [
            "Learn core fundamentals before advanced tools",
            "Build progressively harder projects",
            "Review, test, and prepare role-specific evaluations",
        ],
        "typical_duration_range": "3-6 months at 1-2 hours/day",
        "must_have_projects": ["Foundational project", "End-to-end capstone project"],
        "frequent_mistakes": [
            "Watching tutorials without building",
            "Skipping fundamentals",
            "Leaving interview practice until the end",
        ],
        "differentiators": ["Public project write-ups", "Consistent weekly review"],
        "accounts_analyzed": len(evidence),
        "confidence": "high" if len(evidence) >= 5 else ("medium" if len(evidence) >= 2 else "low"),
        "confidence_note": "" if len(evidence) >= 5 else "Evidence is limited to the available local sources.",
        "evidence": evidence,
    })


def _synthesis_json(prompt):
    goal_match = re.search(r"Goal:\s*(.+)", str(prompt or ""))
    goal = goal_match.group(1).strip() if goal_match else "the goal"
    sources = search_corpus(f"{goal} roadmap topics skills", top_k=8)
    skills = []
    seen = set()
    for source in sources:
        title = str(source.get("title") or "")
        skill = title.split("—", 1)[1].strip() if "—" in title else title.strip()
        if skill and skill.lower() not in seen:
            seen.add(skill.lower())
            skills.append(skill)
    if not skills:
        skills = [f"{goal} fundamentals", f"{goal} tools", f"{goal} projects"]
    ordered = []
    for idx, skill in enumerate(skills[:10]):
        ordered.append({
            "title": skill,
            "category": "hard_skill" if idx < 7 else "project",
            "prerequisites": [ordered[-1]["title"]] if ordered else [],
            "must_have": True,
            "priority_score": round(max(0.2, 1.0 - idx * 0.05), 2),
            "already_known": False,
            "why_this": "Appears in local roadmap evidence and supports the goal sequence.",
        })
    return json.dumps({"ordered_skills": ordered, "conflicts_resolved": []})


def _tracker_reply(prompt, system):
    blob = f"{system or ''}\n{prompt or ''}"
    percent = re.search(r"(\d{1,3})\s*%", blob)
    streak = re.search(r"streak[^0-9]{0,20}(\d+)", blob, flags=re.IGNORECASE)
    parts = []
    if percent:
        parts.append(f"You are at {percent.group(1)}% progress.")
    if streak:
        parts.append(f"Your streak is {streak.group(1)} day(s).")
    if not parts:
        parts.append("Your progress is saved from your real task history.")
    parts.append("Keep the next step small: finish today's first pending task, then review what changed.")
    return " ".join(parts)


def _general_reply(message):
    text = str(message or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if any("\u0600" <= ch <= "\u06ff" for ch in text):
        return "وعلیکم السلام۔ میں آپ کے سیکھنے کے منصوبے، آج کے ٹاسکس اور پیش رفت میں مدد کر سکتا ہوں۔"
    if lowered.startswith(("hi", "hello", "hey", "salam")) or "how are you" in lowered:
        return "Hi, I am doing well. I can help with your learning plan, roadmap, today's tasks, or progress."
    sources = search_corpus(text, top_k=4)
    if sources:
        first = sources[0]
        content = " ".join(str(first.get("content") or "").split())
        title = str(first.get("title") or "the roadmap")
        if content:
            return (
                f"From Hunar's local evidence, {title} is the closest match: {content[:260]}. "
                "Start with the fundamentals in that sequence, practise each topic, and build a small project before moving on."
            )
    if "career" in lowered or "become" in lowered or "learn" in lowered:
        return "Pick one clear goal, learn the fundamentals in order, practise daily, and build projects that prove the skill. If you tell me the goal and your daily time, I can turn it into a roadmap."
    return "I can help with career choices, learning topics, roadmaps, tasks, and progress. Ask me a specific question, or tell me a goal and I will guide the next step."


def generate_text(prompt, system=None, role="general", temperature=None):
    """Generate local text for the old ask_llm interface, or None."""
    if not prompt:
        return None
    if _is_classifier_prompt(prompt, system):
        return classify_intent(_extract_message(prompt), _extract_previous(prompt))
    if _is_chat_brain_prompt(prompt, system):
        return json.dumps(classify_chat_brain(_extract_message(prompt)))
    blob = f"{system or ''}\n{prompt or ''}"
    if "hard_skills" in blob and "research_questions" in blob:
        return _competency_json(prompt)
    if "common_sequence" in blob and "must_have_projects" in blob:
        return _proven_path_json(prompt)
    if "ordered_skills" in blob and "conflicts_resolved" in blob:
        return _synthesis_json(prompt)
    if "Generate a complete roadmap JSON" in blob or "Output ONLY valid" in blob and "Core Roadmap" in blob:
        return None
    if "PROGRESS TRACKER" in blob or "Real numbers for this user" in blob:
        return None
    if role == "reasoning" and "ONLY valid JSON" in blob:
        return None
    return _general_reply(_extract_message(prompt))


def generate_with_source(prompt, system=None, role="general", temperature=None):
    """Return (text, provider, model, label) for admin logs only.

    Micro-classification / Chat Brain routing always runs instantaneously
    in local Python so every chat turn doesn't burn 2 remote GPU calls.
    When HUNAR_QWEN_BASE_URL is configured and reachable, fine-tuned
    Hunar-Qwen answers first (with Hybrid RAG grounding). Otherwise falls
    back cleanly to the local HunarML v1 path.
    """
    if prompt and (_is_classifier_prompt(prompt, system) or _is_chat_brain_prompt(prompt, system)):
        fast_text = generate_text(prompt, system=system, role=role, temperature=temperature)
        if fast_text:
            return fast_text, PROVIDER_ID, MODEL_ID, LABEL

    if qwen_base_url() and prompt:
        message = _extract_message(prompt)
        evidence = retrieve_rag_evidence(message or str(prompt), top_k=4)
        rag_block = format_rag_context(evidence)
        verified = {"urls": sorted(extract_verified_urls(evidence))}
        augmented_prompt = f"{rag_block}\n\n{prompt}".strip() if rag_block else prompt
        q_text = qwen_reply(
            augmented_prompt,
            system=system,
            role=role,
            temperature=temperature,
            verified=verified,
        )
        if q_text:
            return q_text, "hunar_qwen", qwen_model_name(), "Hunar-Qwen"

    text = generate_text(prompt, system=system, role=role, temperature=temperature)
    if not text:
        return None, None, None, None
    return text, PROVIDER_ID, MODEL_ID, LABEL


def choose_tool_calls(prompt, tools=None, system=None):
    """Use fine-tuned Hunar-Qwen tool calling when configured, else empty list."""
    if qwen_base_url() and prompt and tools:
        msgs = []
        if system:
            msgs.append({"role": "system", "content": str(system)})
        msgs.append({"role": "user", "content": str(prompt)})
        resp = qwen_chat(msgs, tools=tools, temperature=0.15, max_tokens=384)
        if resp and resp.get("tool_calls"):
            return resp["tool_calls"]
    return []
