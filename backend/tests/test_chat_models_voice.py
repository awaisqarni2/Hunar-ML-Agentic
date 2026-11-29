"""Tests for GET /chat/models/, POST /chat/ model & thinking_level routing, and POST /chat/transcribe/."""
import io
from django.contrib.auth.hashers import make_password
import pytest
from rest_framework.test import APIClient

from accounts.models import User
from llm_providers.models import LLMProviderConfig

pytestmark = pytest.mark.django_db


def _unlocked_client(username="models_voice_user"):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@hunar.local",
        password="demo" + "1234",
        pin_hash=make_password("123456"),
    )
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": "demo" + "1234"},
        format="json",
    )
    assert resp.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return client


def test_available_models_endpoint_returns_descriptions_without_keys():
    cfg = LLMProviderConfig(provider="gemini", label="Gemini Main", priority=1, is_active=True)
    cfg.set_api_key("AIzaTestDummyKey12345678901234567890")
    cfg.save()

    client = _unlocked_client("models_list_user")
    resp = client.get("/api/v1/chat/models/")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["models"]) >= 3
    ids = [m["id"] for m in data["models"]]
    assert "hunar-ml-v1" in ids
    assert "hunar-ml-reasoning-v1" in ids
    for m in data["models"]:
        assert m["name"]
        assert m["description"]
        assert "AIza" not in str(m)
    assert [t["id"] for t in data["thinking_levels"]] == ["lite", "medium", "high"]


@pytest.mark.django_db(transaction=True)
def test_chat_forwards_selected_model_and_thinking_level(monkeypatch):
    cfg = LLMProviderConfig(
        provider="gemini",
        label="Gemini Primary",
        general_model="gemini-4-hydrogen",
        reasoning_model="gemini-4-neon",
        priority=1,
        is_active=True,
    )
    cfg.set_api_key("AIzaTestDummyKey12345678901234567890")
    cfg.save()

    client = _unlocked_client("models_route_user")
    captured = {}

    def fake_call_provider(config, prompt, system=None, role="general", temperature=None, http_post=None, model_override=None, thinking_level=None):
        captured["model_override"] = model_override
        captured["thinking_level"] = thinking_level
        captured["role"] = role
        captured["system"] = system
        return "Structured answer using requested model and high reasoning."

    monkeypatch.setattr("agents.llm.call_provider", fake_call_provider)
    monkeypatch.setattr("agents.chat_brain.analyze_message", lambda *a, **k: {"sentiment": "neutral", "needs_live_info": False})

    resp = client.post(
        "/api/v1/chat/",
        {
            "text": "Explain how microservices communicate reliably",
            "model": "gemini-4-carbon",
            "thinking_level": "high",
        },
        format="json",
    )
    assert resp.status_code == 201
    assert captured["model_override"] == "gemini-4-carbon"
    assert captured["thinking_level"] == "high"
    assert captured["role"] == "reasoning"
    assert "HIGH" in captured["system"]


def test_voice_transcribe_endpoint_extracts_text(monkeypatch):
    client = _unlocked_client("voice_user")
    monkeypatch.setattr(
        "agents.llm.transcribe_audio",
        lambda audio_bytes, filename="voice.webm", mime_type="audio/webm": "What should I study today?",
    )
    audio_file = io.BytesIO(b"RIFF....WEBM....dummy-audio")
    audio_file.name = "query.webm"
    resp = client.post(
        "/api/v1/chat/transcribe/",
        {"audio": audio_file},
        format="multipart",
    )
    assert resp.status_code == 200
    assert resp.json()["text"] == "What should I study today?"
