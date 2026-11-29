"""Tests for the vendored-enrichment matcher (25 Nov 2026).

What they test: _enrich_with_vendored used to attach a whole
foreign sub-topic list on ONE shared word — and the shared word
was often just a filler word. The live Version 5 AI Engineer
roadmap showed it plainly: the "NumPy arrays and Pandas tables"
item (and five other items in the same template) carried the
"AI Safety and Ethics" sub-topics — "Bias and Fairness",
"Building an MCP Server", "Building an MCP Client" and the rest
— because the matcher counted the word "and". The same one-word
rule also gave "Exploratory data analysis" the "Choosing the
Right Model" sub-topics on "model" alone, "TypeScript basics"
the "Learn the Basics" sub-topics on "basics" alone, and most
of the Cyber Security template the "Security Skills and
Knowledge" sub-topics on "and" alone.

The fix (agents/roadmap_engine.py): _topic_match_words drops
stopwords ("and", "the", "what", "basics", "learn", ...), and
_enrich_with_vendored only accepts a match on two shared
meaningful words — or on the one word of a single-word vendored
topic ("HTML", "React", "Python"). An item with no real match
keeps no "subtopics" key, so the Roadmap page derives honest
sub-topics from the item's own description instead of showing
a foreign list (see item_subtopics_list).

No real API key or LLM call is ever used: enrichment reads
only the vendored roadmap.sh files in backend/knowledge/.
"""
import pytest

from agents.roadmap_engine import (
    TEMPLATES,
    _enrich_with_vendored,
    _topic_match_words,
    item_subtopics_list,
)

pytestmark = pytest.mark.django_db

# The sub-topics that belong to the vendored "AI Safety and
# Ethics" node — the foreign list the bug attached to the
# NumPy item (and to five other AI Engineer items).
SAFETY_SUBTOPICS = ["Bias and Fairness", "Building an MCP Server",
                    "Building an MCP Client"]


def _item(template, title):
    """One item of a template, by its title."""
    for milestone in template["milestones"]:
        for item in milestone["items"]:
            if item["title"] == title:
                return item
    raise AssertionError(f"no item {title!r} in the template")


def test_match_words_drop_stopwords():
    """Filler words never count as a match word.

    "and" and "the" are the two that caused the live bug, and
    "basics" / "learn" are the two that matched every "... basics"
    item to "Learn the Basics".
    """
    assert _topic_match_words("NumPy arrays and Pandas tables") == {
        "numpy", "arrays", "pandas", "tables"}
    assert _topic_match_words("How the internet works") == {
        "internet", "works"}
    assert _topic_match_words("TypeScript basics") == {"typescript"}
    assert _topic_match_words("Learn the Basics") == set()


def test_numpy_item_gets_no_safety_subtopics():
    """The reported case: NumPy/Pandas must not show the
    AI Safety and Ethics sub-topics on its days.

    Before the fix the matcher shared only the word "and" with
    "AI Safety and Ethics" and attached its whole list, so the
    Roadmap page listed "Bias and Fairness" and "Building an
    MCP Server" under a NumPy/Pandas topic.
    """
    enriched = _enrich_with_vendored(TEMPLATES["ai_engineer"],
                                     "AI Engineer")
    item = _item(enriched, "NumPy arrays and Pandas tables")
    assert "subtopics" not in item
    # What the day view actually shows for this item comes from
    # its own description, not from a foreign node.
    shown = item_subtopics_list(item)
    for foreign in SAFETY_SUBTOPICS:
        assert foreign not in shown


def test_other_and_victims_get_no_safety_subtopics():
    """Every other AI Engineer item the bug hit on "and" alone
    stays clean too — the fix is in the matcher, not in one
    title.
    """
    enriched = _enrich_with_vendored(TEMPLATES["ai_engineer"],
                                     "AI Engineer")
    for title in (
            "Maths you actually use: vectors and probability",
            "Git and GitHub for AI projects",
            "Classification and regression with scikit-learn",
            "Overfitting and cross-validation",
            "Neural networks and deep learning basics"):
        item = _item(enriched, title)
        assert "subtopics" not in item, title


def test_one_shared_word_is_not_a_match():
    """One shared real word is still not a match when the
    vendored topic has more words: "model" alone must not
    attach "Choosing the Right Model", and "safety" alone
    must not attach "AI Safety and Ethics" (the Safety item
    falls back to its own description instead — honest, and
    it also avoids the vendored Safety node's own MCP
    sub-topics, which belong to the MCP node upstream).
    """
    enriched = _enrich_with_vendored(TEMPLATES["ai_engineer"],
                                     "AI Engineer")
    for title in ("Exploratory data analysis: look before you model",
                  "Fine-tuning a small model",
                  "AI safety: guardrails and responsible AI"):
        item = _item(enriched, title)
        assert "subtopics" not in item, title


def test_real_matches_still_enrich():
    """The fix must keep the matches that are real: two shared
    meaningful words ("Prompt Engineering", "How LLMs Work"),
    and a single-word vendored topic ("HTML") matching that
    one word.
    """
    enriched = _enrich_with_vendored(TEMPLATES["ai_engineer"],
                                     "AI Engineer")
    prompt = _item(enriched,
                   "Prompt engineering: roles, examples, structure")
    assert prompt.get("subtopics", [])[:2] == [
        "What is a Context Layer?", "Role & Behavior"]
    llms = _item(enriched, "How LLMs work: tokens and transformers")
    assert "Fine-tuning" in llms.get("subtopics", [])
    assert "Prompt Engineering" in llms.get("subtopics", [])

    # A single-word vendored topic still matches on that one
    # word: "AI Agents" is one meaningful word ("AI" is too
    # short to count), and "What are Embeddings" is one too
    # ("what"/"are" are stopwords) — both keep their match.
    agents = _item(enriched, "Agents: tools, memory and guardrails")
    assert "Agents Usecases" in agents.get("subtopics", [])
    nlp = _item(enriched, "NLP basics: text, tokens and embeddings")
    assert "Recommendation Systems" in nlp.get("subtopics", [])
