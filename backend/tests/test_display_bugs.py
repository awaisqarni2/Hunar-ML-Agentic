"""Regression tests for three display bugs fixed 24 Nov 2026.

Bug 1 — Roadmap page printed literal code (RoadmapView.jsx):
    the day-topic ternary ``topics.length === 0 ? (`` sat as bare
    text inside a JSX fragment, so React printed the code itself
    above the topic list. The fix wrapped it in braces:
    ``{topics.length === 0 ? (`` ... ``)}``. These tests pin that:
    every occurrence of the ternary must sit inside a ``{...}``
    JSX expression, never as a bare text line.

Bug 2 — Tracker/LLM replies printed raw ``**`` markers (markdown.js,
    ChatView.jsx, AssistantWidget.jsx):
    a Tracker reply such as ``**Python for AI** (60 min)`` showed
    its asterisks on screen. The fix added the tiny
    ``renderMarkdown()`` helper (escape HTML first, then turn
    `` `code` ``, ``**bold**``, ``*italics*`` and ``* `` bullets
    into real formatting) and wired it into the assistant bubbles
    in ChatView and AssistantWidget. User messages stay plain text.
    The helper is run for real through node (no re-implementation
    of it in Python — that would test a copy, not the real file).

Bug 3 — Dashboard flashed empty states and "Day ? of 84"
    (DashboardView.jsx): while data was still loading the page
    briefly showed "No tasks for today yet" / "No roadmap yet" /
    "No reports yet" and a "Day ? of 84" placeholder. The fix
    gates every empty state on ``loading`` and only builds the day
    label when a real ``currentDay`` exists.

Run from backend/:
    ../.venv/bin/python -m pytest tests/test_display_bugs.py -v

These tests only read frontend source files and run node; they
need no database and no Django test client.
"""
import json
import subprocess
from pathlib import Path

import pytest

# Repo root is two levels up from this file: backend/tests/ -> hunar/.
ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"

# Node is at a fixed path on this machine (v24).
NODE = "/usr/bin/node"

ROADMAP_VIEW = FRONTEND / "src" / "pages" / "RoadmapView.jsx"
CHAT_VIEW = FRONTEND / "src" / "pages" / "ChatView.jsx"
ASSISTANT_WIDGET = FRONTEND / "src" / "components" / "AssistantWidget.jsx"
DASHBOARD_VIEW = FRONTEND / "src" / "pages" / "DashboardView.jsx"
MARKDOWN_HELPER = FRONTEND / "src" / "markdown.js"


def _read(path):
    """Read a frontend source file as text (fails loudly if missing)."""
    assert path.is_file(), f"expected frontend file is missing: {path}"
    return path.read_text(encoding="utf-8")


def _render_markdown_via_node(text):
    """Run the REAL renderMarkdown() from markdown.js through node.

    The frontend package is "type": "module", so node can import
    the .js file directly as ESM. The input travels in argv (no
    shell involved) and the rendered HTML comes back on stdout.
    """
    node = Path(NODE)
    assert node.is_file(), f"node not found at {NODE}"
    assert MARKDOWN_HELPER.is_file(), f"markdown helper missing: {MARKDOWN_HELPER}"
    # json.dumps quotes the path safely for the -e snippet.
    script = (
        "import { renderMarkdown } from "
        + json.dumps(str(MARKDOWN_HELPER))
        + "; process.stdout.write(renderMarkdown(process.argv[1]));"
    )
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script, text],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"node failed: {result.stderr.strip()}"
    return result.stdout


# ---------------------------------------------------------------------------
# Bug 1: Roadmap day-topic ternary must be a JSX expression, not bare text
# ---------------------------------------------------------------------------

def test_roadmap_ternary_is_inside_braces():
    """The ternary appears wrapped in braces: {topics.length === 0 ? ("""
    source = _read(ROADMAP_VIEW)
    assert "{topics.length === 0 ? (" in source


def test_roadmap_ternary_is_never_a_bare_text_line():
    """No line is exactly the bare ternary (that is what React printed)."""
    source = _read(ROADMAP_VIEW)
    for line in source.splitlines():
        assert line.strip() != "topics.length === 0 ? (", (
            "bare ternary found as a text node in RoadmapView.jsx — "
            "it must be wrapped in braces: {topics.length === 0 ? ("
        )


def test_every_ternary_occurrence_is_inside_braces():
    """Every occurrence of the ternary sits inside a { ... } expression."""
    source = _read(ROADMAP_VIEW)
    occurrences = [
        line for line in source.splitlines() if "topics.length === 0 ? (" in line
    ]
    assert occurrences, "ternary not found at all in RoadmapView.jsx"
    for line in occurrences:
        # Inside braces: the stripped line starts with "{".
        assert line.strip().startswith("{"), (
            f"ternary outside braces in RoadmapView.jsx: {line.strip()!r}"
        )


# ---------------------------------------------------------------------------
# Bug 2: renderMarkdown() — run the real helper through node
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        # Bold: the exact Tracker wording that used to show its **.
        ("**Python for AI** (60 min)", "<strong>Python for AI</strong> (60 min)"),
        # Italics.
        ("*italic*", "<em>italic</em>"),
        # Inline code.
        ("Run `python --version` first", "Run <code>python --version</code> first"),
        # Plain text with no markers comes back unchanged.
        ("Hello, just plain text.", "Hello, just plain text."),
    ],
)
def test_render_markdown_cases(text, expected):
    assert _render_markdown_via_node(text) == expected


def test_render_markdown_bold_leaves_no_markers():
    """A bold Tracker line renders with no ** left anywhere."""
    output = _render_markdown_via_node("**Python for AI** (60 min)")
    assert "**" not in output
    assert "<strong>Python for AI</strong> (60 min)" == output


def test_render_markdown_bullet_keeps_bold():
    """A '* ' bullet line becomes a bullet with its bold intact."""
    output = _render_markdown_via_node("* **Task** (60 min)")
    assert output.startswith("• "), f"expected a bullet line, got: {output!r}"
    assert "<strong>Task</strong> (60 min)" in output
    assert "**" not in output


def test_render_markdown_escapes_html():
    """Injected HTML is escaped, never passed through raw."""
    output = _render_markdown_via_node("<script>alert(1)</script>")
    assert "<script>" not in output
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in output


def test_render_markdown_escapes_ampersand_and_quotes():
    """Escaping covers & and quotes too, not just angle brackets."""
    output = _render_markdown_via_node('Fish & Chips "today"')
    assert output == "Fish &amp; Chips &quot;today&quot;"


# ---------------------------------------------------------------------------
# Bug 2 (wiring): the chat surfaces must actually use renderMarkdown()
# ---------------------------------------------------------------------------

def test_chatview_assistant_bubble_uses_render_markdown():
    """ChatView renders assistant bubbles through renderMarkdown()."""
    source = _read(CHAT_VIEW)
    assert "import { renderMarkdown } from '../markdown.js';" in source
    assert (
        "dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.text) }}"
        in source
    )


def test_chatview_user_messages_stay_plain_text():
    """ChatView still renders the user's own messages as plain text.

    The user branch (``msg.sender === 'user'``) renders
    ``{msg.text}`` in a plain <p>; it must come before the assistant
    branch that uses renderMarkdown — the two must not be swapped.
    """
    source = _read(CHAT_VIEW)
    plain = '<p className="text-sm whitespace-pre-wrap">{msg.text}</p>'
    assert plain in source, "plain-text user bubble missing from ChatView.jsx"
    assert "if (msg.sender === 'user')" in source
    assert source.index(plain) < source.index("renderMarkdown(msg.text)"), (
        "plain user bubble must be in the user branch, before the "
        "assistant branch that uses renderMarkdown"
    )


def test_assistant_widget_uses_render_markdown():
    """AssistantWidget renders assistant messages through renderMarkdown().

    It used to put raw ``msg.text`` into dangerouslySetInnerHTML,
    so any markdown (or HTML) in a reply went straight to the page.
    """
    source = _read(ASSISTANT_WIDGET)
    assert "import { renderMarkdown } from '../markdown.js';" in source
    assert (
        "dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.text) }}"
        in source
    )
    # Its user branch still renders plain text.
    assert '<p className="whitespace-pre-wrap">{msg.text}</p>' in source


# ---------------------------------------------------------------------------
# Bug 3: Dashboard must not flash empty states or "Day ? of 84"
# ---------------------------------------------------------------------------

def test_dashboard_has_no_day_question_placeholder():
    """The day label never falls back to '?' for a missing current day."""
    source = _read(DASHBOARD_VIEW)
    assert "Day ${currentDay || '?'}" not in source
    assert "|| '?'" not in source
    # The label is only built when a real current day exists.
    assert (
        "const dayLabel = totalDays && currentDay ? `Day ${currentDay} of ${totalDays}` : null;"
        in source
    )


@pytest.mark.parametrize(
    "empty_state",
    [
        "No tasks for today yet",
        "No roadmap yet",
        "No reports yet",
        # Also fixed in the same change, same rule:
        "No daily data yet",
        "No milestone data yet",
    ],
)
def test_dashboard_empty_state_is_gated_on_loading(empty_state):
    """Each empty state only renders once loading is finished.

    The JSX that renders the string must mention ``loading`` —
    either ``!loading && ...`` or a ``loading ? 'Loading…' : ...``
    ternary — within a few lines above the string itself.
    """
    source = _read(DASHBOARD_VIEW)
    lines = source.splitlines()
    matches = [i for i, line in enumerate(lines) if empty_state in line]
    assert matches, f"{empty_state!r} not found in DashboardView.jsx"
    for i in matches:
        # The gate sits on the same line (ternary) or a few lines
        # above it (the {!loading && ...} block opener).
        window = "\n".join(lines[max(0, i - 5) : i + 1])
        assert "loading" in window, (
            f"{empty_state!r} in DashboardView.jsx is not gated on "
            f"loading (no 'loading' in the lines around line {i + 1})"
        )
