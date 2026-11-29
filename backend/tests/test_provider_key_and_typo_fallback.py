"""Regression tests: saved provider key, offline fallback, typo goals.

What they prove (Nov 2026 bug — the user saved a Gemini key in the
Admin Dashboard, yet chat failed to build a roadmap with "no LLM
provider answered", and "But AI Enginer" got "I don't have an
industry-standard template for AI Enginer yet"):
  (a) The provider-key path: the Admin page and the chat/roadmap
      path read the SAME store (LLMProviderConfig); a key saved
      through the admin API is the key sent on the wire (in a
      header, never in the URL); the catalog recommends a Gemini
      model that actually answers; a 404 from the provider is
      reported as "not found" (not retried, not swallowed) and
      logged for the admin; the Test button checks the roadmap
      model as well as the chat model.
  (b) Offline fallback: a standard template build never needs the
      provider at all — a dead provider cannot break it — and a
      goal with no template at all fails with the REAL provider
      reason, not the generic "no LLM provider answered".
  (c) Typo-tolerant matching: "But AI Enginer" builds the AI
      Engineer template; the same tolerance covers the other
      curated templates and the vendored roadmaps; an ambiguous or
      genuinely unknown goal still matches NOTHING (the user is
      asked, never given a different goal's roadmap).
No real API key or network is ever used: the provider is faked.

Run from backend/:  ../.venv/bin/python -m pytest tests/test_provider_key_and_typo_fallback.py -q
"""
import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from agents.graph import run_chat
from agents.llm import (
    ProviderError,
    _post_json,
    ask_llm_with_source,
    last_llm_error,
)
from agents.roadmap_engine import (
    _plain_provider_reason,
    build_roadmap,
    match_template,
)
from chat.models import AgentLog
from knowledge.retrieve import find_roadmap, fuzzy_goal_score
from llm_providers.catalog import recommended_model
from llm_providers.models import LLMProviderConfig
from tests.test_agents import (
    drive_roadmap_setup,
    make_user,
    set_goal,
    set_skills,
)

pytestmark = pytest.mark.django_db

# A fake Gemini key, built from pieces so the value is never one
# long key-shaped literal. It is 39 characters starting with AIza,
# like a real Gemini key, but it is NOT a real key: every live call
# in these tests is faked, so it never leaves the test process.
_FAKE_GEMINI_KEY = "AIza" + "FakeKey" + "ForTest123456789abcdef9f2a"


def _make_admin():
    """An admin user (mirrors test_llm_providers)."""
    user = User(username="admin", email="admin@hunar.local", role="Admin",
                pin_hash=make_password("123456"), is_staff=True,
                is_superuser=True)
    user.set_password("admin123")
    user.save()
    return user


def _admin_client():
    """An APIClient logged in as the admin (unlocked token)."""
    _make_admin()
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": "admin", "password": "admin123"},
                       format="json")
    assert resp.status_code == 200, resp.content
    client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return client


def _gemini_ok_reply(url, payload, headers, http_post=None):
    """Fake Gemini HTTP reply: {"candidates": [... "OK" ...]}."""
    return {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}


def _dead_provider(config, prompt, system=None, role="general",
                   http_post=None):
    """Fake provider that always fails: the model is not there (404)."""
    raise ProviderError("not_found", "HTTP 404: model not found")


# ---------------------------------------------------------------------------
# (a) The provider-key path: same store, key on the wire, real errors.
# ---------------------------------------------------------------------------

class TestProviderKeyPath:
    """The admin-saved key is the key the roadmap path sends."""

    def test_admin_saved_key_is_the_key_chat_sends(self, monkeypatch):
        """Save a key through the admin API; the chat path sends THAT key.

        The admin page writes LLMProviderConfig (encrypted); the
        router reads the same rows. This test proves the round trip
        end to end with a fake HTTP layer: the key arrives in the
        x-goog-api-key header (never in the URL), and the model
        asked for is the catalog's recommended reasoning model.
        """
        client = _admin_client()
        resp = client.post("/api/v1/admin/llm-providers/", {
            "label": "Gemini main", "provider": "gemini",
            "api_key": _FAKE_GEMINI_KEY, "priority": 1,
            "reasoning_model": "", "general_model": "",
        }, format="json")
        assert resp.status_code == 201, resp.content
        config_id = resp.data["id"]
        # The list never shows the full key — only the masked form.
        listed = client.get("/api/v1/admin/llm-providers/")
        assert listed.status_code == 200
        assert _FAKE_GEMINI_KEY not in str(listed.data)
        assert resp.data["masked_key"] == "AIza...9f2a"
        # The stored key decrypts to exactly what was saved.
        config = LLMProviderConfig.objects.get(id=config_id)
        assert config.get_api_key() == _FAKE_GEMINI_KEY
        # The chat path sends that same key, in a header, not a URL.
        seen = {}

        def record(url, payload, headers, http_post=None):
            seen["url"] = url
            seen["headers"] = headers
            return _gemini_ok_reply(url, payload, headers)

        monkeypatch.setattr("agents.llm._post_json", record)
        text, provider, model, label = ask_llm_with_source(
            "Say OK", role="reasoning")
        assert text == "OK"
        assert provider == "gemini"
        assert model == "gemini-4-neon"
        assert seen["headers"]["x-goog-api-key"] == _FAKE_GEMINI_KEY
        assert "key=" not in seen["url"]
        assert _FAKE_GEMINI_KEY not in seen["url"]

    def test_catalog_recommends_a_gemini_model_that_answers(self):
        """Gemini 4 Neon (reasoning) & Hydrogen (general) are recommended,
        and all 6 Gemini 4 / 3.8 / 3.7 models are listed alongside legacy ones.
        """
        assert recommended_model("gemini", "reasoning") == "gemini-4-neon"
        assert recommended_model("gemini", "general") == "gemini-4-hydrogen"
        from llm_providers.catalog import get_provider

        models = {m["id"]: m for m in get_provider("gemini")["models"]}
        for expected in (
            "gemini-4-neon", "gemini-4-carbon", "gemini-4-argon",
            "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.7-flash",
        ):
            assert expected in models, expected
        assert models["gemini-2.5-pro"]["recommended"] is False
        assert models["gemini-3.5-flash"]["recommended"] is False
        assert "404" in models["gemini-2.5-pro"]["note"]

    def test_router_404_is_not_retried_and_is_logged(self, monkeypatch):
        """A 404 is a wrong model, not a flaky network: 1 try, logged.

        The old router mapped 404 to "network", retried it 3 times,
        then returned None with no record anywhere — a saved key
        whose model does not exist looked exactly like "no provider
        at all". Now the failure is recorded (last_llm_error) and
        written to the admin logs (AgentLog, provider + model +
        reason, never the key).
        """
        config = LLMProviderConfig(provider="gemini", label="Gemini main",
                                   priority=1)
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()
        calls = []

        def counting_404(config, prompt, system=None, role="general",
                         http_post=None):
            calls.append(role)
            raise ProviderError("not_found", "HTTP 404: model not found")

        monkeypatch.setattr("agents.llm.call_provider", counting_404)
        text, provider, model, label = ask_llm_with_source(
            "Say OK", role="reasoning")
        assert text is None and provider is None
        assert calls == ["reasoning"]  # tried once — never retried
        error = last_llm_error()
        assert error is not None
        assert error["kind"] == "not_found"
        assert error["provider"] == "gemini"
        assert error["model"] == "gemini-4-neon"
        assert _FAKE_GEMINI_KEY not in str(error)
        assert AgentLog.objects.filter(
            agent="llm-router", event_type="failed").exists()
        logged = AgentLog.objects.filter(
            agent="llm-router", event_type="failed").first()
        assert "gemini-4-neon" in logged.detail
        assert "not_found" in logged.detail
        assert _FAKE_GEMINI_KEY not in logged.detail

    def test_router_400_bad_key_is_auth_not_network(self):
        """A bad key answers HTTP 400 ("API key not valid"), not 401.

        Gemini rejects a bad key with 400, and the old mapping called
        any status that was not 404/429/401/403/5xx "network" — so the
        admin Test button and chat both said the provider "could not
        be reached" when the truth was the key was rejected. A 400
        must map to "auth".
        """
        import io
        import urllib.error

        def bad_key_post(url, payload, headers):
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "API key not valid.",'
                           b' "status": "INVALID_ARGUMENT"}}'))

        with pytest.raises(ProviderError) as excinfo:
            _post_json("https://example.invalid/v1", {}, {},
                       http_post=bad_key_post)
        assert excinfo.value.kind == "auth"
        assert "400" in str(excinfo.value)
        assert "API key not valid" in str(excinfo.value)

    def test_router_auth_failure_tried_once_and_names_the_key(
            self, monkeypatch):
        """A rejected key: tried once, logged, plain reason names it.

        "auth" is never retried by the router (a bad key will not fix
        itself), and the sentence the user sees must say the key was
        rejected — never "could not be reached".
        """
        config = LLMProviderConfig(provider="gemini", label="Gemini main",
                                   priority=1)
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()
        calls = []

        def always_auth(config, prompt, system=None, role="general",
                        http_post=None):
            calls.append(role)
            raise ProviderError("auth", "HTTP 400: API key not valid")

        monkeypatch.setattr("agents.llm.call_provider", always_auth)
        text, provider, model, label = ask_llm_with_source(
            "Say OK", role="reasoning")
        assert text is None and provider is None
        assert calls == ["reasoning"]  # tried once — never retried
        error = last_llm_error()
        assert error is not None and error["kind"] == "auth"
        assert _plain_provider_reason() == (
            "the provider rejected the saved key — check the "
            "key is correct and still active.")

    def test_timeout_is_retried_at_most_once(self, monkeypatch):
        """A model that never answers in time must not burn 3 x 15s."""
        config = LLMProviderConfig(provider="gemini", label="Gemini main",
                                   priority=1)
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()
        calls = []

        def always_timeout(config, prompt, system=None, role="general",
                           http_post=None):
            calls.append(1)
            raise ProviderError("timeout", "timed out")

        monkeypatch.setattr("agents.llm.call_provider", always_timeout)
        monkeypatch.setattr("agents.llm.time.sleep", lambda s: None)
        text, _, _, _ = ask_llm_with_source("Say OK", role="general")
        assert text is None
        assert len(calls) == 2  # one try + one retry, not three tries

    def test_test_button_checks_the_roadmap_model_too(self, monkeypatch):
        """Test used to try only the chat model — roadmaps use another.

        A Gemini config whose chat model answers but whose roadmap
        (reasoning) model 404s must FAIL the test, and the detail
        must say the ROADMAP model failed and why. When both answer,
        the test passes.
        """
        client = _admin_client()
        config = LLMProviderConfig(
            provider="gemini", label="Gemini main", priority=1,
            reasoning_model="gemini-2.5-pro", general_model="")
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()

        def fake_post(url, payload, headers, http_post=None):
            if "gemini-2.5-pro" in url:
                raise ProviderError(
                    "not_found", "HTTP 404: model gemini-2.5-pro not found")
            return _gemini_ok_reply(url, payload, headers)

        monkeypatch.setattr("agents.llm._post_json", fake_post)
        resp = client.post(
            f"/api/v1/admin/llm-providers/{config.id}/test/", {},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "failed"
        assert resp.data["checked"] == "live"
        assert "Successfully integrated" not in resp.data["detail"]
        assert "roadmaps" in resp.data["detail"]
        assert "404" in resp.data["detail"]
        config.refresh_from_db()
        assert config.last_test_status == "failed"
        assert "404" in config.last_error

        # Both models answer: the test passes.
        monkeypatch.setattr("agents.llm._post_json", _gemini_ok_reply)
        resp = client.post(
            f"/api/v1/admin/llm-providers/{config.id}/test/", {},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "ok"
        assert "Successfully integrated" in resp.data["detail"]


# ---------------------------------------------------------------------------
# (b) Offline fallback: a standard roadmap never needs the provider.
# ---------------------------------------------------------------------------

class TestOfflineFallback:
    """A dead provider must not break a standard-template build."""

    def test_broken_provider_cannot_break_template_build(self, monkeypatch):
        """AI Engineer builds from its template with a dead provider.

        The build path is template-first: the LLM is only asked
        when NO template and NO vendored roadmap match. A provider
        that 404s is therefore never even called for this goal —
        and the saved roadmap must not claim an LLM drafted it.
        """
        user = make_user("offline_user")
        set_goal(user, "Backend Developer")
        config = LLMProviderConfig(provider="gemini", label="Gemini main",
                                   priority=1)
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()
        calls = []

        def counting_dead(config, prompt, system=None, role="general",
                          http_post=None):
            calls.append(role)
            raise ProviderError("not_found", "HTTP 404: model not found")

        monkeypatch.setattr("agents.llm.call_provider", counting_dead)
        roadmap = build_roadmap(user, goal="AI Engineer")
        assert roadmap is not None
        assert roadmap.title == "AI Engineer Roadmap"
        assert "LLM-drafted" not in roadmap.change_summary
        assert calls == []  # the provider was never asked

    def test_unknown_goal_with_broken_provider_says_why(self, monkeypatch):
        """No template + dead provider: the REAL reason, not generic.

        "Quantum Computing" has no template and no vendored roadmap,
        so the LLM is the only way — and when it 404s, the error
        must name the real problem (model not found) instead of the
        old generic "no LLM provider answered". No model or provider
        name may leak into the user-facing message.
        """
        user = make_user("broken_key_user")
        set_goal(user, "Backend Developer")
        config = LLMProviderConfig(provider="gemini", label="Gemini main",
                                   priority=1)
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()
        monkeypatch.setattr("agents.llm.call_provider", _dead_provider)
        with pytest.raises(ValueError) as excinfo:
            build_roadmap(user, goal="Quantum Computing")
        message = str(excinfo.value)
        assert "Quantum Computing" in message
        assert "not found" in message
        assert "different model" in message
        assert "no LLM provider answered" not in message
        assert "gemini" not in message.lower()
        assert "2.5-pro" not in message

    def test_chat_standard_flow_with_typo_builds_without_provider(self):
        """The user's exact case, end to end in chat, no provider at all.

        "But AI Enginer roadmap" -> Industry Standard -> the AI
        Engineer standard template builds offline. The old reply
        was "I don't have an industry-standard template for AI
        Enginer yet"; the new reply names the real goal.
        """
        user = make_user("typo_chat_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        result = run_chat(user, "But AI Enginer roadmap")
        assert result["options"] == ["Industry Standard", "Customised"]
        result = run_chat(user, "Industry Standard")
        assert result["roadmap"] is not None
        assert result["roadmap"]["title"] == "AI Engineer Roadmap"
        assert "AI Engineer" in result["reply"]
        assert "But AI Enginer" not in result["reply"]
        assert "don't have an industry-standard template" \
            not in result["reply"]

    def test_chat_customised_typo_builds_when_provider_dead(self, monkeypatch):
        """Customised flow, typo goal, dead provider: template still wins.

        The LLM must never be consulted for a goal whose template
        matches — even typo-tolerantly — so a broken key cannot
        break the build. The reply uses the real goal name.
        """
        user = make_user("typo_dead_user")
        set_goal(user, "Backend Developer")
        set_skills(user, ["Python"])
        config = LLMProviderConfig(provider="gemini", label="Gemini main",
                                   priority=1)
        config.set_api_key(_FAKE_GEMINI_KEY)
        config.save()
        monkeypatch.setattr(
            "agents.llm.ask_llm_with_source",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("provider must not be called here")))
        result = drive_roadmap_setup(user, "But AI Enginer roadmap")
        assert result["roadmap"] is not None
        assert result["roadmap"]["title"] == "AI Engineer Roadmap"
        assert "AI Engineer" in result["reply"]
        assert "But AI Enginer" not in result["reply"]
        assert "Could not build" not in result["reply"]


# ---------------------------------------------------------------------------
# (c) Typo-tolerant goal matching — match clearly, or not at all.
# ---------------------------------------------------------------------------

class TestTypoTolerantMatching:
    """Typos and stray words match; ambiguous goals do not."""

    @pytest.mark.parametrize("goal,key", [
        ("But AI Enginer", "ai_engineer"),
        ("AI Enginer", "ai_engineer"),
        ("please AI Enginer", "ai_engineer"),
        ("Frondend Developer", "frontend"),
        ("Backnd Developer", "backend"),
        ("data scienc", "data_science"),
        ("Data Analist", "data_analyst"),
        ("Cyber Securty", "cyber_security"),
        ("Machine Learning Enginer", "ml_engineer"),
        ("DevOps Enginer", "devops"),
        ("UI UX Desginer", "ui_ux"),
    ])
    def test_match_template_typo_cases(self, goal, key):
        assert match_template(goal)[0] == key, goal

    @pytest.mark.parametrize("goal", [
        "engineer",      # every *-engineer template ties
        "data",          # Data Science and Data Analyst tie
        "AI",            # AI Engineer and Data Science tie on "ai"
        "blockchain developer",  # close to Backend, but not close enough
        "Underwater Basket Weaving",
        "Python Developer",
        "Quantum Computing",
        "",
    ])
    def test_match_template_must_not_match(self, goal):
        assert match_template(goal) == (None, None), goal

    @pytest.mark.parametrize("goal,key", [
        ("But AI Enginer", "ai_engineer"),
        ("Andriod Developer", "android"),
        ("Full Stak Developer", "full_stack"),
        ("QA Enginer", "qa"),
        ("Technical Writter", "technical_writer"),
    ])
    def test_find_roadmap_typo_cases(self, goal, key):
        snapshot = find_roadmap(goal)
        assert snapshot is not None, goal
        assert snapshot.get("key") == key, goal

    @pytest.mark.parametrize("goal", [
        "engineer",
        "blockchain developer",
        "Underwater Basket Weaving",
        "",
    ])
    def test_find_roadmap_must_not_match(self, goal):
        assert find_roadmap(goal) is None, goal

    def test_fuzzy_goal_score_stray_leading_words(self):
        """A stray word at the front never blocks a match."""
        assert fuzzy_goal_score("But AI Enginer", "AI Engineer") >= 0.80
        assert fuzzy_goal_score("please AI Enginer", "AI Engineer") >= 0.80
        assert fuzzy_goal_score("blockchain developer",
                                "Backend Developer") < 0.80

    def test_engine_builds_vendored_typo_goal_offline(self, monkeypatch):
        """A typo'd vendored-only goal builds offline, correctly titled.

        "Andriod Developer" has no curated template, but the Android
        vendored snapshot matches typo-tolerantly — so the build is
        fully offline (the LLM is never asked) and the roadmap is
        titled from the snapshot, not the typo.
        """
        user = make_user("vendored_typo_user")
        set_goal(user, "Backend Developer")
        monkeypatch.setattr(
            "agents.llm.ask_llm_with_source",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("provider must not be called here")))
        roadmap = build_roadmap(user, goal="Andriod Developer")
        assert roadmap is not None
        assert roadmap.title == "Android Developer Roadmap"
        assert "LLM-drafted" not in roadmap.change_summary
