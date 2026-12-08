"""Single versioned source of truth for all Hunar V2 prompts (runtime, dataset builders, eval, notebooks)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROMPT_VERSION = "v2.0"
PROMPTS_DIR = Path(__file__).resolve().parent / "v2"
COMPACT_MAX_TOKENS = 350
REQUIRED_SECTION_HEADINGS = (
    "ROLE",
    "SCOPE",
    "INPUTS",
    "RULES",
    "TOOL POLICY",
    "OUTPUT FORMAT",
    "STYLE",
    "SAFETY",
)

V2_TOOL_NAMES = (
    "kb_lookup",
    "kb_search",
    "web_search",
    "fetch_page",
    "youtube_search_rank",
    "get_module_details",
    "get_topic_lesson",
    "get_today_tasks",
    "tracker_forecast",
    "calculator",
)


@dataclass(frozen=True)
class PromptSpec:
    """Registry descriptor for one Hunar V2 system prompt."""

    prompt_id: str
    version: str
    purpose: str
    full_filename: str
    compact_filename: str = "core_compact.txt"


PROMPT_REGISTRY: dict[str, PromptSpec] = {
    "core": PromptSpec(
        prompt_id="core",
        version=PROMPT_VERSION,
        purpose="Compact unified Qwen3-1.7B system prompt used across training, eval, and inference KV-cache prefix.",
        full_filename="supervisor.txt",
        compact_filename="core_compact.txt",
    ),
    "understand": PromptSpec(
        prompt_id="understand",
        version=PROMPT_VERSION,
        purpose="Understand step: normalise typos, inspect intent/profile gaps, and ask one clarifying question.",
        full_filename="understand.txt",
    ),
    "supervisor": PromptSpec(
        prompt_id="supervisor",
        version=PROMPT_VERSION,
        purpose="Main conversational Supervisor orchestrating triage, grounded QA, and Roadmap/Tracker handoffs.",
        full_filename="supervisor.txt",
    ),
    "roadmap_outline": PromptSpec(
        prompt_id="roadmap_outline",
        version=PROMPT_VERSION,
        purpose="Stage-A fast phase-and-module roadmap outline architect (briefs only, zero dates).",
        full_filename="roadmap_outline.txt",
    ),
    "roadmap_module_details": PromptSpec(
        prompt_id="roadmap_module_details",
        version=PROMPT_VERSION,
        purpose="Stage-B queued per-module deep overview and ordered topic syllabus grounded in web/KB chunks.",
        full_filename="roadmap_module_details.txt",
    ),
    "teacher": PromptSpec(
        prompt_id="teacher",
        version=PROMPT_VERSION,
        purpose="Adaptive topic teacher (Beginner/Intermediate/Advanced) + 3 grounded MCQs + kind re-explanation.",
        full_filename="teacher.txt",
    ),
    "general_qa": PromptSpec(
        prompt_id="general_qa",
        version=PROMPT_VERSION,
        purpose="Grounded QA from KB/RAG and Tavily/ddgs chunks with citations and honest offline/low-info abstention.",
        full_filename="general_qa.txt",
    ),
    "coach_chat": PromptSpec(
        prompt_id="coach_chat",
        version=PROMPT_VERSION,
        purpose="Empathetic study coach for stuck moments, missed days, carry-over choices, and motivation.",
        full_filename="coach_chat.txt",
    ),
    "tracker": PromptSpec(
        prompt_id="tracker",
        version=PROMPT_VERSION,
        purpose="Progress tracker reporting Today tasks, forecast windows, streaks, and consent-first quizzes.",
        full_filename="tracker.txt",
    ),
}

# Dataset task_type -> registry prompt_id mapping
TASK_TO_PROMPT_ID: dict[str, str] = {
    "clarify": "understand",
    "intent_and_tool_plan": "core",
    "tool_calling": "core",
    "tool_sequence": "core",
    "general_qa": "general_qa",
    "rag_qa": "general_qa",
    "rag_abstention": "general_qa",
    "general_mentor_coding": "general_qa",
    "outline_brief": "roadmap_outline",
    "roadmap_blueprint": "roadmap_outline",
    "module_overview": "roadmap_module_details",
    "module_topics": "roadmap_module_details",
    "topic_workspace": "teacher",
    "topic_teach": "teacher",
    "topic_mcq": "teacher",
    "topic_reexplain": "teacher",
    "coaching_chat": "coach_chat",
    "english_conversation": "coach_chat",
    "today_and_progress": "tracker",
    "progress_mastery": "tracker",
    "passage_qa_general": "general_qa",
}

AGENT_DOC_SPECS: dict[str, tuple[str, list[str]]] = {
    "understand": ("Understand & Clarifier Agent Prompt", ["understand"]),
    "supervisor": ("Supervisor Agent Prompt", ["supervisor"]),
    "roadmap": ("Roadmap Agent Prompts (Stage A Outline + Stage B Module Details)", ["roadmap_outline", "roadmap_module_details"]),
    "teacher": ("Topic Teacher & Quiz Coach Prompt", ["teacher"]),
    "general_qa": ("General QA Prompt", ["general_qa"]),
    "tracker": ("Progress Tracker Agent Prompt", ["tracker"]),
}


def estimate_tokens(text: str) -> int:
    """Conservative whitespace/punctuation token estimator (~1.33x word count, capped well under 350)."""
    words = len(str(text or "").split())
    return int(round(words * 1.33))


@lru_cache(maxsize=32)
def _read_prompt_file(filename: str) -> str:
    path = PROMPTS_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Prompt file missing in registry: {path}")
    return path.read_text(encoding="utf-8").strip()


def get_prompt(prompt_id: str = "core", *, compact: bool = True) -> str:
    """Return the exact versioned system prompt text for `prompt_id`."""
    spec = PROMPT_REGISTRY.get(prompt_id)
    if spec is None:
        raise KeyError(f"Unknown prompt_id: {prompt_id!r}")
    fname = spec.compact_filename if compact else spec.full_filename
    return _read_prompt_file(fname)


def get_system_prompt_for_task(task_type: str, *, compact: bool = True) -> str:
    """Return the exact system prompt expected for any training/eval `task_type`."""
    pid = TASK_TO_PROMPT_ID.get(str(task_type or "").strip(), "core")
    if compact:
        return get_prompt("core", compact=True)
    return get_prompt(pid, compact=False)


def render_agent_markdown(doc_key: str) -> str:
    """Render `backend/agents/prompts/<doc_key>.md` directly from the registry."""
    if doc_key not in AGENT_DOC_SPECS:
        raise KeyError(f"Unknown agent prompt doc key: {doc_key!r}")
    title, prompt_ids = AGENT_DOC_SPECS[doc_key]
    lines = [
        f"# {title}",
        "",
        f"> Version: `{PROMPT_VERSION}` — Generated from [hunar_lm/prompts/registry.py](file:///c:/Users/Software%20Engineer/Desktop/Hunar-ML-Agentic/hunar_lm/prompts/registry.py). Do not edit manually.",
        "",
        "## Compact Qwen3-1.7B Core Prompt (Training & Inference)",
        "",
        "```text",
        get_prompt("core", compact=True),
        "```",
        "",
    ]
    for pid in prompt_ids:
        spec = PROMPT_REGISTRY[pid]
        lines.extend(
            [
                f"## Full Reference Prompt: `{pid}`",
                "",
                f"*{spec.purpose}*",
                "",
                "```text",
                get_prompt(pid, compact=False),
                "```",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def assert_prompt_matches_registry(system_text: str, task_type: str | None = None) -> None:
    """Raise ValueError if a sample or runtime system prompt drifts from the registry."""
    actual = str(system_text or "").strip()
    valid_compact = get_prompt("core", compact=True).strip()
    valid_candidates = {valid_compact}
    if task_type and task_type in TASK_TO_PROMPT_ID:
        pid = TASK_TO_PROMPT_ID[task_type]
        valid_candidates.add(get_prompt(pid, compact=False).strip())
    if actual not in valid_candidates:
        raise ValueError(
            f"System prompt drift for task_type={task_type!r}: length={len(actual)} does not match registry {PROMPT_VERSION}."
        )
