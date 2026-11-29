"""Tests for the LLM Provider Manager (no real keys, no network).

What they prove: the catalog is complete, two configs of one provider
can exist, non-admins get 403 and never see a full key, the router
fails over from a rate-limited config to the next one (and logs it),
reasoning and general can point at different configs, and the Test
button is decided ONLY by one live API request — a key's format
never fails the test by itself ("Successfully integrated" means the
provider actually answered). Run from backend/:
../.venv/bin/python -m pytest tests/ -q
"""
import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from agents.llm import ProviderError, ask_llm_with_source
from llm_providers.catalog import (
    PROVIDERS, clean_key, get_provider, key_format_error, key_format_ok,
    recommended_model,
)
from llm_providers.crypto import decrypt_key, encrypt_key, mask_key
from llm_providers.models import LLMProviderConfig, LLMSettings
from llm_providers.services import ordered_configs


@pytest.fixture
def admin_user(db):
    """An admin user (role Admin), password 'admin123', PIN '123456'."""
    return User.objects.create_user(
        username="admin", email="admin@hunar.local", password="admin123",
        role="Admin", pin_hash=make_password("123456"),
        is_staff=True, is_superuser=True)


@pytest.fixture
def normal_user(db):
    """A normal user, password 'demo1234', PIN '123456'."""
    return User.objects.create_user(
        username="ayesha", email="ayesha@hunar.local", password="demo1234",
        pin_hash=make_password("123456"))


def _token(username, password):
    """Log in and return the unlocked access token."""
    client = APIClient()
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": password},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.data["access"]


def _client(token):
    """Return an APIClient sending this JWT."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def _make_config(provider="groq", label="Groq main", key="gsk_testkey12345678",
                 priority=10, reasoning_model="", general_model=""):
    """Create one config in the DB (key encrypted on save)."""
    config = LLMProviderConfig(
        provider=provider, label=label, priority=priority,
        reasoning_model=reasoning_model, general_model=general_model)
    config.set_api_key(key)
    config.save()
    return config


# --- catalog ---

def test_catalog_has_four_providers_with_recommendations():
    """Every provider has a recommended reasoning AND general model."""
    assert len(PROVIDERS) >= 4
    for provider in PROVIDERS:
        reasoning = recommended_model(provider["id"], "reasoning")
        general = recommended_model(provider["id"], "general")
        assert reasoning, f"{provider['id']} has no recommended reasoning model"
        assert general, f"{provider['id']} has no recommended general model"
        assert get_provider(provider["id"])["key_prefix"]
        assert provider["key_url"].startswith("https://")


def test_key_format_check():
    """The prefix check accepts real-looking keys and rejects others."""
    assert key_format_ok("groq", "gsk_abc123")
    assert not key_format_ok("groq", "sk-abc123")
    assert key_format_ok("gemini", "AIzaSyABC")
    assert not key_format_ok("anthropic", "sk-abc")


def test_key_encryption_round_trip_and_masking():
    """A key encrypts, decrypts back, and masks to first/last 4 chars."""
    encrypted = encrypt_key("gsk_secret12345678")
    assert encrypted != "gsk_secret12345678"  # never stored in plain text
    assert decrypt_key(encrypted) == "gsk_secret12345678"
    assert mask_key("gsk_secret12345678") == "gsk_...5678"
    assert mask_key("") == ""


# --- creating configs: two of the SAME provider must work ---

def test_two_configs_same_provider_allowed(db, admin_user):
    """The point of the feature: 'Groq main' + 'Groq backup' both exist."""
    _make_config(label="Groq main", priority=1)
    _make_config(label="Groq backup", priority=2)
    assert LLMProviderConfig.objects.filter(provider="groq").count() == 2


def test_create_config_via_api(db, admin_user):
    """The + button: POST creates a config; the key comes back masked."""
    client = _client(_token("admin", "admin123"))
    resp = client.post("/api/v1/admin/llm-providers/", {
        "label": "Gemini main", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567890", "priority": 5,
        "reasoning_model": "gemini-2.5-pro", "general_model": "gemini-3.5-flash",
        "is_active": True}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["masked_key"].startswith("AIza")
    assert "AIzaSyTestKey1234567890" not in str(resp.data)
    assert "api_key" not in resp.data  # write-only: never echoed back


def test_wrong_prefix_key_saved_and_decided_by_live_test(db, admin_user):
    """Saving never rejects on format — only the live Test decides.

    A Groq config with an OpenAI-looking key saves fine (201); whether
    it works is decided by one live API request, not by its prefix.
    """
    client = _client(_token("admin", "admin123"))
    resp = client.post("/api/v1/admin/llm-providers/", {
        "label": "Groq wrong", "provider": "groq", "api_key": "sk-nope",
        "priority": 1}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["masked_key"] == "****"  # 7-char key is too short to mask


# --- permissions + masking ---

def test_non_admin_cannot_list_or_create(db, admin_user, normal_user):
    """A normal logged-in user gets 403 on the provider list and create."""
    client = _client(_token("ayesha", "demo1234"))
    assert client.get("/api/v1/admin/llm-providers/").status_code == 403
    assert client.get("/api/v1/admin/llm-catalog/").status_code == 403
    assert client.get("/api/v1/admin/llm-settings/").status_code == 403
    resp = client.post("/api/v1/admin/llm-providers/", {
        "label": "Sneaky", "provider": "groq", "api_key": "gsk_x",
        "priority": 1}, format="json")
    assert resp.status_code == 403


def test_keys_masked_in_every_response(db, admin_user):
    """Even the admin never sees a full key in any list/detail response."""
    config = _make_config(key="gsk_supersecretkey9999")
    client = _client(_token("admin", "admin123"))
    for url in ["/api/v1/admin/llm-providers/",
                f"/api/v1/admin/llm-providers/{config.id}/"]:
        resp = client.get(url)
        assert resp.status_code == 200, resp.content
        assert "gsk_supersecretkey9999" not in resp.content.decode()
        assert "gsk_...9999" in resp.content.decode()


# --- reasoning vs general: different configs ---

def test_reasoning_and_general_can_point_at_different_configs(db):
    """The admin can pick Gemini for reasoning and Groq for chat."""
    reasoning_cfg = _make_config(provider="gemini", label="Gemini main",
                                 key="AIzaSyReasoningKey123", priority=1)
    general_cfg = _make_config(provider="groq", label="Groq main",
                               key="gsk_generalkey1234", priority=2)
    settings = LLMSettings.get_settings()
    settings.default_reasoning_config = reasoning_cfg
    settings.default_general_config = general_cfg
    settings.save()
    assert ordered_configs("reasoning")[0] == reasoning_cfg
    assert ordered_configs("general")[0] == general_cfg


def test_settings_api_round_trip(db, admin_user):
    """PATCH the settings (picks + failover toggle) and read them back."""
    reasoning_cfg = _make_config(provider="gemini", label="Gemini main",
                                 key="AIzaSyReasoningKey123", priority=1)
    general_cfg = _make_config(provider="groq", label="Groq main",
                               key="gsk_generalkey1234", priority=2)
    client = _client(_token("admin", "admin123"))
    resp = client.patch("/api/v1/admin/llm-settings/", {
        "default_reasoning_config": reasoning_cfg.id,
        "default_general_config": general_cfg.id,
        "auto_failover": True}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["default_reasoning_config"] == reasoning_cfg.id
    assert resp.data["default_general_config"] == general_cfg.id
    assert resp.data["auto_failover"] is True


# --- failover: first config rate-limited, second answers ---

def test_router_failover_on_rate_limit(db, monkeypatch):
    """A 429 on the first config uses the second — and logs the switch."""
    first = _make_config(label="Groq main", priority=1)
    second = _make_config(label="Groq backup", priority=2)

    def fake_call_provider(config, prompt, system=None, role="general",
                           http_post=None):
        if config.id == first.id:
            raise ProviderError("rate_limit", "HTTP 429: quota reached")
        return "Hello from backup"

    monkeypatch.setattr("agents.llm.call_provider", fake_call_provider)
    text, provider, model, label = ask_llm_with_source(
        "Say hello", role="general")
    assert text == "Hello from backup"
    assert provider == "groq"
    assert label == "Groq backup"
    second.refresh_from_db()
    assert second.usage_count == 1  # the winner gets the usage count
    first.refresh_from_db()
    assert first.usage_count == 0
    from chat.models import AgentLog

    assert AgentLog.objects.filter(
        agent="llm-router", event_type="failover").exists()


def test_router_falls_back_to_smartlocal_when_all_fail(db, monkeypatch):
    """When every config fails, ask_llm returns None (SmartLocal's turn)."""
    _make_config(label="Groq main", priority=1)

    def always_fail(config, prompt, system=None, role="general",
                    http_post=None):
        raise ProviderError("rate_limit", "HTTP 429")

    monkeypatch.setattr("agents.llm.call_provider", always_fail)
    text, provider, model, label = ask_llm_with_source("Hi", role="general")
    assert text is None and provider is None


# --- Test button: ONLY one live API request decides the result ---

def test_test_endpoint_wrong_prefix_key_passes_when_live_answers(
        db, admin_user, monkeypatch):
    """A wrong-looking prefix is NOT a failure — the live call decides.

    The key "not-a-groq-key" does not start with "gsk_", yet the test
    must pass when the provider actually answers: "Successfully
    integrated" means the provider answered, whatever the key looked
    like. The live call MUST happen (no format-only shortcut).
    """
    config = _make_config(provider="groq", label="Bad-looking key",
                          key="not-a-groq-key")

    def fake_post(url, payload, headers, http_post=None):
        return {"choices": [{"message": {"content": "OK"}}]}

    monkeypatch.setattr("agents.llm._post_json", fake_post)
    client = _client(_token("admin", "admin123"))
    resp = client.post(
        f"/api/v1/admin/llm-providers/{config.id}/test/", {}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["status"] == "ok"
    assert resp.data["checked"] == "live"
    assert "Successfully integrated" in resp.data["detail"]
    assert "Groq" in resp.data["detail"]
    config.refresh_from_db()
    assert config.last_test_status == "ok"


def test_test_endpoint_live_401_fails_as_auth_not_format(
        db, admin_user, monkeypatch):
    """A correct-looking key that the provider rejects fails — live."""
    config = _make_config(provider="groq", label="Groq main",
                          key="gsk_testkey12345678")

    def fake_401(url, payload, headers, http_post=None):
        raise ProviderError("auth", "HTTP 401: invalid API key")

    monkeypatch.setattr("agents.llm._post_json", fake_401)
    client = _client(_token("admin", "admin123"))
    resp = client.post(
        f"/api/v1/admin/llm-providers/{config.id}/test/", {}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["status"] == "failed"
    assert resp.data["checked"] == "live"
    assert "401" in resp.data["detail"] or "rejected" in resp.data["detail"]
    assert "Successfully integrated" not in resp.data["detail"]
    config.refresh_from_db()
    assert config.last_test_status == "failed"


def test_test_endpoint_empty_key_fails_without_network(db, admin_user, monkeypatch):
    """An empty key has nothing to test — it fails at once, no call."""
    config = _make_config(provider="groq", label="No key", key="gsk_x")
    config.set_api_key("")  # wipe the key after saving (bypasses create)
    config.save()
    monkeypatch.setattr(
        "agents.llm._post_json",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("network used!")))
    client = _client(_token("admin", "admin123"))
    resp = client.post(
        f"/api/v1/admin/llm-providers/{config.id}/test/", {}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["status"] == "failed"
    assert resp.data["checked"] == "live"
    config.refresh_from_db()
    assert config.last_test_status == "failed"


def test_test_endpoint_live_success_with_fake_http(db, admin_user, monkeypatch):
    """With a fake HTTP reply, the Test button reports ok (live check)."""
    config = _make_config(provider="groq", label="Groq main",
                          key="gsk_testkey12345678")

    def fake_post(url, payload, headers, http_post=None):
        return {"choices": [{"message": {"content": "OK"}}]}

    monkeypatch.setattr("agents.llm._post_json", fake_post)
    client = _client(_token("admin", "admin123"))
    resp = client.post(
        f"/api/v1/admin/llm-providers/{config.id}/test/", {}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["status"] == "ok"
    assert resp.data["checked"] == "live"
    assert "Successfully integrated" in resp.data["detail"]
    assert "Groq" in resp.data["detail"]
    config.refresh_from_db()
    assert config.last_test_status == "ok"


# --- key pasting: whitespace / invisible characters / AIza vs Alza ---

def test_clean_key_removes_all_whitespace_and_invisible_chars():
    """Pastes bring junk: spaces, newlines, NBSP, zero-width space, BOM."""
    assert clean_key("  AIzaSyABC123  ") == "AIzaSyABC123"
    assert clean_key("AIzaSyAB\nC123") == "AIzaSyABC123"
    assert clean_key("AIzaSyAB C123") == "AIzaSyABC123"
    assert clean_key("\u200bAIzaSyABC123") == "AIzaSyABC123"
    assert clean_key("\ufeffAIzaSyABC123") == "AIzaSyABC123"
    assert clean_key("AIzaSyAB\u00a0C123") == "AIzaSyABC123"
    assert clean_key("") == ""


def test_gemini_key_with_surrounding_whitespace_passes_format_check():
    """A real Gemini key pasted with spaces/newlines must not be rejected."""
    assert key_format_ok("gemini", "  \nAIzaSyABC1234567890\n ")
    assert key_format_ok("gemini", "AIzaSyAB\nC1234567890")
    assert key_format_ok("gemini", "\u200bAIzaSyABC1234567890")
    assert key_format_error("gemini", "  AIzaSyABC1234567890  ") is None
    # Same rule for the other providers: trim before checking.
    assert key_format_ok("groq", " gsk_abc123 ")
    assert key_format_ok("openai", "\nsk-abc123\n")
    assert key_format_ok("anthropic", " sk-ant-abc123 ")


def test_key_with_internal_whitespace_cleaned_on_save_via_api(db, admin_user):
    """A wrapped paste is stored clean — the saved key has no whitespace."""
    client = _client(_token("admin", "admin123"))
    resp = client.post("/api/v1/admin/llm-providers/", {
        "label": "Gemini wrapped", "provider": "gemini",
        "api_key": "AIzaSyTest\nKey 1234567890", "priority": 5}, format="json")
    assert resp.status_code == 201, resp.content
    config = LLMProviderConfig.objects.get(label="Gemini wrapped")
    assert config.get_api_key() == "AIzaSyTestKey1234567890"
    assert resp.data["masked_key"] == "AIza...7890"


def test_alza_key_saved_and_decided_by_live_test(db, admin_user, monkeypatch):
    """'Alza' (lowercase L) is not 'AIza' — but only a live call decides.

    Saving an "Alza" key succeeds now (the format is no longer a
    save-time failure); the Test button is decided ONLY by the live
    call. An "Alza" key whose provider answers live passes as
    "Successfully integrated" — the format is only a warning note
    when the live call ALSO fails (see the 401 test above).
    """
    client = _client(_token("admin", "admin123"))
    resp = client.post("/api/v1/admin/llm-providers/", {
        "label": "Gemini typo", "provider": "gemini",
        "api_key": "AlzaSyTestKey1234567890", "priority": 5}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["masked_key"].startswith("Alza")
    config = _make_config(provider="gemini", label="Gemini typo 2",
                          key="AlzaSyTestKey1234567890")

    def fake_post(url, payload, headers, http_post=None):
        return {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}

    monkeypatch.setattr("agents.llm._post_json", fake_post)
    resp = client.post(
        f"/api/v1/admin/llm-providers/{config.id}/test/", {}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["status"] == "ok"
    assert resp.data["checked"] == "live"
    assert "Successfully integrated" in resp.data["detail"]
    assert "Gemini" in resp.data["detail"]
    config.refresh_from_db()
    assert config.last_test_status == "ok"


def test_short_valid_aiza_key_not_rejected_on_length(db, admin_user):
    """Length alone is never a format failure: a short AIza key is accepted."""
    assert key_format_ok("gemini", "AIzaSyABC")  # only 9 characters
    assert key_format_error("gemini", "AIzaSyABC") is None
    client = _client(_token("admin", "admin123"))
    resp = client.post("/api/v1/admin/llm-providers/", {
        "label": "Gemini short", "provider": "gemini",
        "api_key": "AIzaSyTestKey1234567", "priority": 5}, format="json")
    assert resp.status_code == 201, resp.content


def test_post_json_sends_browser_user_agent_not_python_urllib():
    """Every provider call must carry a normal browser User-Agent.

    Python's urllib sends "Python-urllib/3.x" by default, and Groq's
    front door (Cloudflare) blocks that outright with HTTP 403 error
    1010 — the request never reaches Groq. Proven live 24 Nov 2026:
    the same request got 403/1010 with the default UA and reached
    Groq with a browser UA. _post_json is the one choke point all
    providers go through, so the header is set there.
    """
    from agents.llm import _post_json

    seen = {}

    def fake_post(url, payload, headers, http_post=None):
        seen["headers"] = dict(headers)
        return {"choices": [{"message": {"content": "OK"}}]}

    _post_json("https://api.groq.com/openai/v1/chat/completions",
               {"model": "openai/gpt-oss-20b", "messages": []},
               {"Content-Type": "application/json"},
               http_post=fake_post)
    ua = seen["headers"].get("User-Agent", "")
    assert ua.startswith("Mozilla/5.0"), ua
    assert "Python-urllib" not in ua


def test_post_json_keeps_a_caller_set_user_agent():
    """A caller that sets its own User-Agent keeps it (no clobbering)."""
    from agents.llm import _post_json

    seen = {}

    def fake_post(url, payload, headers, http_post=None):
        seen["headers"] = dict(headers)
        return {}

    _post_json("https://example.com/v1/test", {},
               {"Content-Type": "application/json",
                "User-Agent": "Hunar-Test/1.0"},
               http_post=fake_post)
    assert seen["headers"]["User-Agent"] == "Hunar-Test/1.0"
