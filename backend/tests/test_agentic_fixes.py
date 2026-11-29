"""Regression tests for the agentic-backend fixes (Item 5, Nov 2026).

What they prove, one test per fix in the task:
(a) chat reaches the LLM path with a fake provider and returns LLM text.
(b) a provider failure surfaces the honest error flag/message and does
    NOT return a fake normal canned reply.
(c) a model-only-invalid config (fake model) is rejected at save.
(d) "detailed please" / "I want a customised roadmap" are accepted by
    the roadmap interview.
(e) "yes" answers keep-both/replace by asking which one (no guessing).
(f) "add a topic to day 5" does not create a topic titled "to day 5".
Plus: failed configs are skipped by the router, a dead saved config
falls through to an env key, and a genuinely offline reply is labelled
offline instead of looking like a live answer.

No real API key is ever used: the LLM is faked, or call_provider is
made to raise a ProviderError (a 404 for a model that does not exist).
"""
import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from agents.actions import handle_command, looks_command_shaped, parse_command
from agents.graph import run_chat
from agents.llm import ProviderError, ask_llm_with_source
from llm_providers.models import LLMProviderConfig
from llm_providers.serializers import LLMProviderConfigSerializer
from llm_providers.services import ordered_configs
from roadmaps.models import Milestone, PendingRoadmapRequest, Roadmap
from tests.test_agents import (
    drive_roadmap_setup, make_user, set_goal, set_skills,
)
from tests.test_rag_actions import _build_frontend

pytestmark = pytest.mark.django_db


def _fake_llm_ok(prompt, system=None, role="general", http_post=None,
                 fast=False):
    """Fake ask_llm_with_source: classifier prompts get GENERAL, chat
    prompts get one fixed LLM reply (so the test can tell it apart
    from any canned text)."""
    if "Classify this chat message" in (prompt or ""):
        return ("GENERAL", None, None, None)
    return ("Here is your LLM answer.", "groq", "openai/gpt-oss-20b",
            "Groq main")


def _fake_llm_none(prompt, system=None, role="general", http_post=None,
                   fast=False):
    """Fake ask_llm_with_source: no provider answers at all."""
    return (None, None, None, None)


def _all_item_titles(user):
    """Every topic title on every roadmap the user has."""
    titles = []
    for milestone in Milestone.objects.filter(roadmap__user=user):
        for item in (milestone.items or []):
            titles.append(item.get("title", ""))
    return titles


# ---------------------------------------------------------------------------
# (a) Chat reaches the LLM path and returns LLM text.
# ---------------------------------------------------------------------------

def test_chat_returns_llm_text_not_canned_reply(monkeypatch):
    """A GENERAL message with a provider answering returns LLM text.

    The fake provider answers, so the reply must be exactly its
    text, answered_by must be set, and neither the honest-error flag
    nor the offline flag may be set. The message is a plain question
    (not command-shaped), so the action layer's LLM tool call must
    never run for it either — the gate in run_chat skips it.
    """
    user = make_user("llm_chat_user")
    monkeypatch.setattr("agents.llm.ask_llm_with_source", _fake_llm_ok)
    result = run_chat(user, "what is machine learning?")
    assert result["reply"] == "Here is your LLM answer."
    assert result["answered_by"] is not None
    assert result["answered_by"]["provider"] == "groq"
    assert result["llm_error"] is False
    assert result["offline"] is False


# ---------------------------------------------------------------------------
# (b) A provider failure surfaces the honest error, not a canned reply.
# ---------------------------------------------------------------------------

def test_provider_failure_surfaces_honest_error(monkeypatch):
    """A configured provider that 404s gives the honest error.

    One real Groq config is saved (a catalog model, so the save is
    valid) and every provider call raises a 404 ProviderError — the
    fake-model case from the live Codespace. The reply must be the
    plain "could not reach the AI" sentence, llm_error must be True,
    answered_by must be None, and the canned help text ("I can help
    with your learning plan") must NOT appear: the old code returned
    exactly that text with HTTP 201 and no sign anything failed.
    """
    user = make_user("llm_fail_user")
    config = LLMProviderConfig(provider="groq", label="Groq main",
                               priority=1,
                               general_model="openai/gpt-oss-20b",
                               reasoning_model="openai/gpt-oss-120b")
    config.set_api_key("gsk_testkey12345678")
    config.save()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def always_404(cfg, prompt, system=None, role="general",
                   http_post=None):
        raise ProviderError("not_found", "HTTP 404: model not found")

    monkeypatch.setattr("agents.llm.call_provider", always_404)
    result = run_chat(user, "what is machine learning?")
    assert result["llm_error"] is True
    assert result["answered_by"] is None
    assert result["reply"] == (
        "Hunar could not reach the AI just now — please check the "
        "provider settings or try again shortly.")
    assert "I can help with your learning plan" not in result["reply"]
    # No model or provider name leaks into the user-facing reply.
    assert "gpt-oss" not in result["reply"]
    assert "groq" not in result["reply"].lower()


def test_genuinely_offline_reply_is_labelled_offline(monkeypatch):
    """No provider at all: the canned reply is used AND labelled.

    Same question, no config anywhere, the fake provider silent:
    the canned reply is honest here (nothing was configured), but
    the response must say so — offline True, llm_error False,
    answered_by None — so the frontend can show it as an offline
    answer instead of a live one.
    """
    user = make_user("offline_user")
    monkeypatch.setattr("agents.llm.ask_llm_with_source", _fake_llm_none)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    result = run_chat(user, "what is machine learning?")
    assert result["answered_by"] is None
    assert result["llm_error"] is False
    assert result["offline"] is True
    assert result["reply"]  # the canned SmartLocal reply


# ---------------------------------------------------------------------------
# (c) Custom model names work; malformed model names are rejected at save.
# ---------------------------------------------------------------------------

def test_fake_model_rejected_at_save():
    """Malformed model names (spaces/invalid chars) fail plainly; valid
    catalog and custom model IDs save fine.
    """
    bad = LLMProviderConfigSerializer(data={
        "label": "Gemini main", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567890abcdefghij",
        "reasoning_model": "gemini 4 bad name",
        "general_model": "gemini-4-hydrogen"})
    assert not bad.is_valid()
    assert "reasoning_model" in bad.errors

    good_catalog = LLMProviderConfigSerializer(data={
        "label": "Gemini main", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567890abcdefghij",
        "reasoning_model": "gemini-4-neon",
        "general_model": "gemini-4-hydrogen"})
    assert good_catalog.is_valid(), good_catalog.errors

    good_custom = LLMProviderConfigSerializer(data={
        "label": "Gemini custom", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567890abcdefghij",
        "reasoning_model": "gemini-custom-preview-01",
        "general_model": ""})
    assert good_custom.is_valid(), good_custom.errors


def test_fake_model_rejected_via_admin_api(db):
    """Malformed model names return 400; custom model names save (201)."""
    admin = make_user("admin5")
    admin.is_staff = True
    admin.is_superuser = True
    admin.role = "Admin"
    admin.set_password("admin123")
    admin.pin_hash = make_password("123456")
    admin.save()
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": "admin5", "password": "admin123"},
                       format="json")
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    resp = authed.post("/api/v1/admin/llm-providers/", {
        "label": "Gemini bad", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567890abcdefghij",
        "reasoning_model": "bad model name with spaces",
        "general_model": "gemini-4-hydrogen",
        "priority": 5, "is_active": True}, format="json")
    assert resp.status_code == 400, resp.content
    assert "reasoning_model" in resp.data
    assert LLMProviderConfig.objects.count() == 0

    ok_resp = authed.post("/api/v1/admin/llm-providers/", {
        "label": "Gemini custom", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567890abcdefghij",
        "reasoning_model": "gemini-4-carbon",
        "general_model": "my-custom-gemini-model",
        "priority": 5, "is_active": True}, format="json")
    assert ok_resp.status_code == 201, ok_resp.content
    assert ok_resp.data["reasoning_model"] == "gemini-4-carbon"
    assert ok_resp.data["general_model"] == "my-custom-gemini-model"


# ---------------------------------------------------------------------------
# (d) The interview accepts free-form mode answers (no style step).
# ---------------------------------------------------------------------------

def test_interview_accepts_customised_phrase():
    """\"I want a customised roadmap\" works as a mode answer.

    The old exact-dict lookup re-asked the question for the phrase;
    substring matching now reads it as the mode answer, and — with
    skills and minutes already known — the Frontend template builds
    at once. There is no style question any more (24 Nov 2026), so
    no "Detailed" step follows: the roadmap is recorded with style
    "custom".
    """
    user = make_user("interview_user")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    result = run_chat(user, "build me a Frontend Developer roadmap")
    assert "Industry Standard" in (result["options"] or [])
    result = run_chat(user, "I want a customised roadmap")
    assert result["roadmap"] is not None, result
    assert result["roadmap"]["title"] == "Frontend Developer Roadmap"
    roadmap = Roadmap.objects.filter(user=user).order_by(
        "-version").first()
    assert roadmap.style == "custom"


# ---------------------------------------------------------------------------
# (e) "yes" answers the replace confirmation by replacing.
# ---------------------------------------------------------------------------

def test_yes_to_confirmation_means_replace():
    """A bare "yes" to the replace confirmation replaces the roadmap.

    The user already has a Frontend roadmap and asks for an AI
    Engineer one; at the confirmation question ("shall I replace
    it?") a bare "yes" means yes — the new roadmap builds at once
    and the old one is archived (one roadmap per user; there is no
    ambiguous re-ask any more, 24 Nov 2026).
    """
    user = make_user("yes_user")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    _build_frontend(user)
    assert Roadmap.objects.filter(user=user).count() == 1
    result = drive_roadmap_setup(user, "build me an AI Engineer roadmap")
    assert result["confirmation"] is not None, result
    result = run_chat(user, "yes")
    assert result["roadmap"] is not None, result
    assert result["confirmation"] is None
    assert not PendingRoadmapRequest.objects.filter(user=user).exists()
    assert Roadmap.objects.filter(user=user).count() == 2
    old = Roadmap.objects.filter(user=user).order_by("version").first()
    assert old.status == "Archived"
    assert Roadmap.objects.filter(user=user,
                                  status="Active").count() == 1


# ---------------------------------------------------------------------------
# (f) "add a topic to day 5" never creates a topic titled "to day 5".
# ---------------------------------------------------------------------------

def test_add_topic_to_day_five_has_no_title_to_day_five():
    """The bare pattern used to save a topic called \"to day 5\".

    With no title named, the parser must ask what the topic should
    be called — and the chat reply must be that question, with no
    topic titled "to day 5" (or "a topic") created anywhere.
    """
    user = make_user("day5_user")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    _build_frontend(user)
    parsed = parse_command(user, "add a topic to day 5")
    assert parsed is not None and "clarify" in parsed, parsed
    assert "to day 5" not in str(parsed)
    result = run_chat(user, "add a topic to day 5")
    assert "What should the new topic on day 5 be called?" \
        in result["reply"], result
    assert "to day 5" not in _all_item_titles(user)
    assert "a topic" not in _all_item_titles(user)


def test_bare_rename_milestone_asks_for_new_title():
    """Parity with bare \"rename topic\": \"rename milestone 2\" asks.

    The parser returns the rename with the milestone reference and
    no new title; the action then asks what the milestone should be
    called, instead of the message falling through to a canned reply.
    """
    user = make_user("rename_bare_user")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    _build_frontend(user)
    parsed = parse_command(user, "rename milestone 2")
    assert parsed == {"action": "rename_milestone",
                      "params": {"milestone_ref": "2"}}, parsed
    result = run_chat(user, "rename milestone 2")
    assert "What should the milestone be called?" in result["reply"]


def test_unmatched_command_asks_one_clarifying_question(monkeypatch):
    """A command-shaped message the parser misses gets a question.

    Offline (no provider, so the LLM tool call returns None), a
    message like \"rename the thing\" used to fall through to a
    canned GENERAL reply. Now handle_command asks one clarifying
    question instead — while a plain question still gets None and
    flows to normal chat.
    """
    user = make_user("clarify_user")
    set_goal(user, "Frontend Developer")
    set_skills(user, ["HTML"])
    _build_frontend(user)
    monkeypatch.setattr("agents.llm.ask_llm_with_source", _fake_llm_none)
    result = handle_command(user, "rename the thing")
    assert result is not None, "command-shaped but unmatched"
    assert "Could you say a little more" in result[0]
    assert handle_command(user, "what is machine learning?") is None
    assert looks_command_shaped("what is machine learning?") is False
    assert looks_command_shaped("rename milestone 2 to X") is True
    assert looks_command_shaped("build me a roadmap") is False


# ---------------------------------------------------------------------------
# Router: failed configs are skipped, env keys are the last resort.
# ---------------------------------------------------------------------------

def test_failed_config_skipped_until_retested():
    """ordered_configs leaves out a config whose last test failed."""
    good = LLMProviderConfig(provider="groq", label="Groq good",
                             priority=1)
    good.set_api_key("gsk_goodkey12345678")
    good.save()
    bad = LLMProviderConfig(provider="groq", label="Groq bad",
                            priority=2, last_test_status="failed",
                            last_error="The provider did not answer.")
    bad.set_api_key("gsk_badkey12345678")
    bad.save()
    ordered = ordered_configs("general")
    assert [c.id for c in ordered] == [good.id]
    bad.last_test_status = "ok"
    bad.save(update_fields=["last_test_status"])
    assert [c.id for c in ordered_configs("general")] == [
        good.id, bad.id]


def test_dead_saved_config_falls_through_to_env_key(monkeypatch):
    """A dead saved config does not block the env key behind it.

    The saved Groq config 429s; the GEMINI_API_KEY env key answers.
    The old router only tried env keys when NO saved config existed.
    """
    config = LLMProviderConfig(provider="groq", label="Groq main",
                               priority=1,
                               general_model="openai/gpt-oss-20b")
    config.set_api_key("gsk_testkey12345678")
    config.save()
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyEnvKey1234567890abc")

    def fake_call_provider(cfg, prompt, system=None, role="general",
                           http_post=None):
        if getattr(cfg, "id", None) is None:
            return "Hello from the env key"
        raise ProviderError("rate_limit", "HTTP 429: quota reached")

    monkeypatch.setattr("agents.llm.call_provider", fake_call_provider)
    text, provider, model, label = ask_llm_with_source(
        "Say hello", role="general")
    assert text == "Hello from the env key"
    assert provider == "gemini"
