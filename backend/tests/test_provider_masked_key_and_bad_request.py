"""Regression tests: masked keys must never be stored, and a 400 is
not always a rejected key.

What they prove (Nov 2026 bug — the admin edited a provider, the
page showed the key masked as "gsk_...8f2a", and a masked value sent
back could be encrypted and stored as the real key, destroying the
original; and a Groq 400 for a retired model was reported as "the
provider rejected the key"):
  (a) PATCH with a masked value ("gsk_...8f2a" / "****"), with the
      key omitted, or with a blank key, keeps the saved key; only a
      genuinely new key replaces it. Creating with a blank key
      stores nothing.
  (b) A 400 whose body says the model is decommissioned / not found
      is kind "bad_request" (never "auth"), and its plain message
      never says the key was rejected; a 400 whose body says the
      API key is not valid IS kind "auth".
  (c) The Test button tells the three key states apart before any
      network call: nothing saved, saved-but-unreadable (decrypts
      to empty), and saved-but-masked (the stored key IS the masked
      display value) — the last two both say to re-enter the full key.
No real API key or network is ever used: the provider is faked.

Run from backend/:
../.venv/bin/python -m pytest tests/test_provider_masked_key_and_bad_request.py -q
"""
import io
import urllib.error

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from agents.llm import ProviderError, _post_json
from llm_providers.models import LLMProviderConfig
from llm_providers.services import _plain_live_error

pytestmark = pytest.mark.django_db

# Fake Groq keys, built from pieces so no value is one long
# key-shaped literal. They are NOT real keys: every live call in
# these tests is faked, so they never leave the test process.
_ORIGINAL_KEY = "gsk_" + "testkey12345678"
_NEW_KEY = "gsk_" + "newkey98765432"


def _make_admin():
    """An admin user (mirrors test_provider_key_and_typo_fallback)."""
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


def _make_config(label="Groq main", key=_ORIGINAL_KEY):
    """Create one Groq config in the DB (key encrypted on save)."""
    config = LLMProviderConfig(provider="groq", label=label, priority=1)
    config.set_api_key(key)
    config.save()
    return config


def _http_400(body):
    """A fake http_post that answers HTTP 400 with this JSON body."""
    def fake_post(url, payload, headers, http_post=None):
        raise urllib.error.HTTPError(
            url, 400, "Bad Request", {},
            io.BytesIO(body.encode("utf-8")))
    return fake_post


# ---------------------------------------------------------------------------
# (a) A masked value sent back must never overwrite the saved key.
# ---------------------------------------------------------------------------

class TestMaskedKeyNeverStored:
    """PATCH with a masked/blank/omitted key keeps the original."""

    def test_patch_masked_key_keeps_original(self):
        """The masked display value "gsk_...5678" is not a new key."""
        config = _make_config()
        client = _admin_client()
        resp = client.patch(
            f"/api/v1/admin/llm-providers/{config.id}/",
            {"api_key": "gsk_...5678"}, format="json")
        assert resp.status_code == 200, resp.content
        config.refresh_from_db()
        assert config.get_api_key() == _ORIGINAL_KEY
        assert resp.data["masked_key"] == "gsk_...5678"

    def test_patch_stars_keeps_original(self):
        """A short key masks to "****" — sending that back keeps the key."""
        config = _make_config()
        client = _admin_client()
        resp = client.patch(
            f"/api/v1/admin/llm-providers/{config.id}/",
            {"api_key": "****"}, format="json")
        assert resp.status_code == 200, resp.content
        config.refresh_from_db()
        assert config.get_api_key() == _ORIGINAL_KEY

    def test_patch_omitted_or_blank_key_keeps_original(self):
        """Omitting the key, or sending "", both keep the saved key."""
        config = _make_config()
        client = _admin_client()
        resp = client.patch(
            f"/api/v1/admin/llm-providers/{config.id}/",
            {"label": "Groq main renamed"}, format="json")
        assert resp.status_code == 200, resp.content
        config.refresh_from_db()
        assert config.get_api_key() == _ORIGINAL_KEY
        resp = client.patch(
            f"/api/v1/admin/llm-providers/{config.id}/",
            {"api_key": ""}, format="json")
        assert resp.status_code == 200, resp.content
        config.refresh_from_db()
        assert config.get_api_key() == _ORIGINAL_KEY

    def test_patch_genuinely_new_key_replaces_it(self):
        """A real new key still replaces the old one (the guard is not
        a block on changing keys)."""
        config = _make_config()
        client = _admin_client()
        resp = client.patch(
            f"/api/v1/admin/llm-providers/{config.id}/",
            {"api_key": _NEW_KEY}, format="json")
        assert resp.status_code == 200, resp.content
        config.refresh_from_db()
        assert config.get_api_key() == _NEW_KEY
        assert resp.data["masked_key"] == "gsk_...5432"

    def test_create_with_blank_key_stores_nothing(self):
        """Creating without a key must not store an empty key."""
        client = _admin_client()
        resp = client.post("/api/v1/admin/llm-providers/", {
            "label": "Groq empty", "provider": "groq", "priority": 1,
        }, format="json")
        assert resp.status_code == 201, resp.content
        config = LLMProviderConfig.objects.get(label="Groq empty")
        assert config.api_key_encrypted == ""
        assert config.get_api_key() == ""


# ---------------------------------------------------------------------------
# (b) A 400 is "auth" only when the body says the KEY is bad.
# ---------------------------------------------------------------------------

class TestBadRequestIsNotAuth:
    """A 400 for a retired model is not a rejected key."""

    @pytest.mark.parametrize("body", [
        '{"error": {"message": "Model openai/gpt-oss-20b has been '
        'decommissioned", "code": "model_decommissioned"}}',
        '{"error": {"message": "Model not found: openai/gpt-oss-99b", '
        '"code": "model_not_found"}}',
    ])
    def test_400_retired_model_is_bad_request_not_auth(self, body):
        """A 400 about the model must not be kind "auth"."""
        with pytest.raises(ProviderError) as excinfo:
            _post_json("https://api.groq.com/openai/v1/chat/completions",
                       {}, {}, http_post=_http_400(body))
        assert excinfo.value.kind == "bad_request"
        assert excinfo.value.kind != "auth"

    def test_400_retired_model_plain_message_names_the_request(self):
        """The admin sentence for a bad request never blames the key."""
        error = ProviderError(
            "bad_request", "HTTP 400: model_decommissioned")
        message = _plain_live_error(error)
        assert "rejected the key" not in message
        assert "not the key" in message

    def test_400_bad_key_is_still_auth(self):
        """A 400 whose body says the key is not valid IS kind "auth"."""
        body = ('{"error": {"message": "API key not valid.", '
                '"status": "INVALID_ARGUMENT"}}')
        with pytest.raises(ProviderError) as excinfo:
            _post_json("https://example.invalid/v1", {}, {},
                       http_post=_http_400(body))
        assert excinfo.value.kind == "auth"
        assert "rejected the key" in _plain_live_error(excinfo.value)


# ---------------------------------------------------------------------------
# (c) The Test button tells the three key states apart.
# ---------------------------------------------------------------------------

class TestTestButtonKeyStates:
    """No key / unreadable key / masked key each get their own message."""

    def test_stored_masked_key_reports_re_enter_full_key(
            self, monkeypatch):
        """The stored key IS the masked value: re-enter the full key.

        Saved through the model directly (the API guard in (a) would
        never let a masked value in now — this is the config that
        was already corrupted before the guard existed).
        """
        config = _make_config(key="gsk_...5678")
        # No network call may happen: the key state fails first.
        monkeypatch.setattr(
            "agents.llm._post_json",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("network must not be used here")))
        client = _admin_client()
        resp = client.post(
            f"/api/v1/admin/llm-providers/{config.id}/test/", {},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "failed"
        assert "masked" in resp.data["detail"]
        assert "re-enter the full key" in resp.data["detail"]
        config.refresh_from_db()
        assert config.last_test_status == "failed"

    def test_stored_unreadable_key_reports_could_not_be_read(
            self, monkeypatch):
        """A stored value that will not decrypt: re-enter the full key.

        Simulated by corrupting the stored value (as a SECRET_KEY
        change would do): decrypt_key returns "" and logs a warning.
        The corrupted value is valid base64, so the failure is a
        real Fernet InvalidToken, not a decoding error.
        """
        import base64

        config = _make_config()
        config.api_key_encrypted = (
            "fernet:" + base64.urlsafe_b64encode(
                b"not a real fernet token").decode("utf-8"))
        config.save()
        assert config.get_api_key() == ""
        # No network call may happen: the key state fails first.
        monkeypatch.setattr(
            "agents.llm._post_json",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("network must not be used here")))
        client = _admin_client()
        resp = client.post(
            f"/api/v1/admin/llm-providers/{config.id}/test/", {},
            format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "failed"
        assert "could not be read" in resp.data["detail"]
        assert "re-enter the full key" in resp.data["detail"]
        config.refresh_from_db()
        assert config.last_test_status == "failed"
