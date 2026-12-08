"""Gate G2 tests: Prompt Audit, Single Registry (hunar_lm/prompts), .md Sync, and Runtime Parity."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from hunar_lm.data.gate5_builders import SYSTEM_QWEN3_CORE
from hunar_lm.eval.eval_hunar_qwen import DEFAULT_SYSTEM_PROMPT
from hunar_lm.model.qlora_config import STANDALONE_DEMO_CASES, STANDALONE_SYSTEM_PROMPT
from hunar_lm.prompts import (
    AGENT_DOC_SPECS,
    COMPACT_MAX_TOKENS,
    PROMPT_REGISTRY,
    REQUIRED_SECTION_HEADINGS,
    V2_TOOL_NAMES,
    assert_prompt_matches_registry,
    estimate_tokens,
    get_prompt,
    get_system_prompt_for_task,
    render_agent_markdown,
)

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_MD_DIR = ROOT / "backend" / "agents" / "prompts"


def test_g2_compact_core_prompt_under_350_tokens_and_v2_rules_present():
    core = get_prompt("core", compact=True)
    toks = estimate_tokens(core)
    assert toks <= COMPACT_MAX_TOKENS, f"Compact core prompt exceeded {COMPACT_MAX_TOKENS} est tokens: {toks}"

    for tool_name in V2_TOOL_NAMES:
        assert tool_name in core, f"Missing tool name in core compact prompt: {tool_name}"

    low = core.lower()
    assert "i understand you want" in low
    assert "is that right?" in low
    assert "[[video:<id>]]" in core
    assert "[[doc:<id>]]" in core
    assert "never output raw urls" in low
    assert "never calendar dates" in low
    assert "offline: based on stored data as of" in low
    assert "don't have reliable information" in low


def test_g2_full_prompts_follow_required_8_section_structure():
    for pid, spec in PROMPT_REGISTRY.items():
        if pid == "core":
            continue
        full_txt = get_prompt(pid, compact=False)
        last_idx = -1
        for heading in REQUIRED_SECTION_HEADINGS:
            marker = f"\n{heading}\n" if not full_txt.startswith(heading + "\n") else heading + "\n"
            idx = full_txt.find(heading)
            assert idx > last_idx, f"Prompt '{pid}' missing or out-of-order heading '{heading}' ({spec.full_filename})"
            last_idx = idx


def test_g2_agent_markdown_files_match_registry_byte_for_byte():
    for doc_key in AGENT_DOC_SPECS:
        md_path = PROMPTS_MD_DIR / f"{doc_key}.md"
        assert md_path.exists(), f"Missing generated doc: {md_path}"
        actual = md_path.read_text(encoding="utf-8")
        expected = render_agent_markdown(doc_key)
        assert actual == expected, f"Prompt markdown drifted from registry: {md_path}"


def test_g2_runtime_builders_eval_and_audit_doc_match_registry():
    core = get_prompt("core", compact=True)
    assert SYSTEM_QWEN3_CORE == core
    assert STANDALONE_SYSTEM_PROMPT == core
    assert DEFAULT_SYSTEM_PROMPT == core
    for case in STANDALONE_DEMO_CASES:
        assert case["messages"][0]["content"] == core

    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

    from agents.roadmap import ROADMAP_COMPACT_PROMPT, ROADMAP_MODULE_DETAILS_PROMPT, ROADMAP_PROMPT
    from agents.supervisor import SUPERVISOR_COMPACT_PROMPT, SUPERVISOR_PROMPT
    from agents.tracker import TRACKER_COMPACT_PROMPT, TRACKER_PROMPT

    assert SUPERVISOR_COMPACT_PROMPT == core
    assert ROADMAP_COMPACT_PROMPT == core
    assert TRACKER_COMPACT_PROMPT == core
    assert SUPERVISOR_PROMPT == get_prompt("supervisor", compact=False)
    assert ROADMAP_PROMPT == get_prompt("roadmap_outline", compact=False)
    assert ROADMAP_MODULE_DETAILS_PROMPT == get_prompt("roadmap_module_details", compact=False)
    assert TRACKER_PROMPT == get_prompt("tracker", compact=False)

    assert_prompt_matches_registry(core, "outline_brief")
    assert_prompt_matches_registry(ROADMAP_PROMPT, "outline_brief")
    with pytest.raises(ValueError, match="System prompt drift"):
        assert_prompt_matches_registry("You are some random outdated bot prompt.", "outline_brief")

    audit_doc = ROOT / "docs" / "PROMPT_AUDIT.md"
    assert audit_doc.exists()
    audit_txt = audit_doc.read_text(encoding="utf-8")
    assert "SUPERVISOR_PROMPT" in audit_txt
    assert "ROADMAP_PROMPT" in audit_txt
    assert "TRACKER_PROMPT" in audit_txt
    assert "core_compact.txt" in audit_txt or "registry.py" in audit_txt
