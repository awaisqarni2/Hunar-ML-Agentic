"""Single registry for all Hunar V2 system prompts."""

from hunar_lm.prompts.registry import (
    AGENT_DOC_SPECS,
    COMPACT_MAX_TOKENS,
    PROMPT_REGISTRY,
    PROMPT_VERSION,
    REQUIRED_SECTION_HEADINGS,
    TASK_TO_PROMPT_ID,
    V2_TOOL_NAMES,
    PromptSpec,
    assert_prompt_matches_registry,
    estimate_tokens,
    get_prompt,
    get_system_prompt_for_task,
    render_agent_markdown,
)

__all__ = [
    "AGENT_DOC_SPECS",
    "COMPACT_MAX_TOKENS",
    "PROMPT_REGISTRY",
    "PROMPT_VERSION",
    "REQUIRED_SECTION_HEADINGS",
    "TASK_TO_PROMPT_ID",
    "V2_TOOL_NAMES",
    "PromptSpec",
    "assert_prompt_matches_registry",
    "estimate_tokens",
    "get_prompt",
    "get_system_prompt_for_task",
    "render_agent_markdown",
]
