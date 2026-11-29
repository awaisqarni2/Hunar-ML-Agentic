"""Tests for chat live web research triggers, safe clickable source extraction, and persisted Message.sources."""
from django.contrib.auth.hashers import make_password
import pytest
from rest_framework.test import APIClient

from accounts.models import User
from agents.chat_brain import extract_markdown_sources, needs_live_info_offline
from chat.models import Message

pytestmark = pytest.mark.django_db


class TestChatBrainLiveSources:
    def test_needs_live_info_triggers_for_technical_docs_and_ignores_greetings(self):
        assert needs_live_info_offline("hi") is False
        assert needs_live_info_offline("Hello there") is False
        assert needs_live_info_offline("What should I do today?") is False
        assert needs_live_info_offline("Show my roadmap status") is False

        assert needs_live_info_offline("Explain how Python asyncio event loop works with official documentation") is True
        assert needs_live_info_offline("PostgreSQL vs MySQL indexing comparison for backend developer") is True
        assert needs_live_info_offline("What is React Server Components example guide?") is True

    def test_extract_markdown_sources_merges_dedups_and_rejects_xss(self):
        web_sources = [
            {"title": "Python Asyncio Docs", "url": "https://docs.python.org/3/library/asyncio.html", "domain": "docs.python.org"},
            {"title": "XSS attempt", "url": "javascript:alert(1)", "domain": ""},
        ]
        reply = (
            "Check [Python Asyncio Docs](https://docs.python.org/3/library/asyncio.html/) "
            "and [Real Python Guide](https://realpython.com/async-io-python/) or "
            "[Bad Link](javascript:alert(2)). Bare URL: https://www.postgresql.org/docs/."
        )
        out = extract_markdown_sources(reply, web_sources=web_sources)
        urls = [s["url"] for s in out]
        assert "https://docs.python.org/3/library/asyncio.html" in urls
        assert "https://realpython.com/async-io-python/" in urls
        assert "https://www.postgresql.org/docs/" in urls
        assert len(urls) == 3  # trailing-slash duplicate ignored, javascript: rejected
        domains = {s["domain"] for s in out}
        assert "postgresql.org" in domains
        assert "docs.python.org" in domains


@pytest.mark.django_db(transaction=True)
class TestChatViewPersistedSources:
    def test_chat_post_and_history_persist_clickable_sources(self, monkeypatch):
        user = User.objects.create_user(
            username="chat_sources_user",
            email="chat_sources@hunar.local",
            password="demo" + "1234",
            pin_hash=make_password("123456"),
        )
        client = APIClient()
        login_resp = client.post(
            "/api/v1/auth/login/",
            {"username": "chat_sources_user", "password": "demo" + "1234"},
            format="json",
        )
        assert login_resp.status_code == 200
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}")

        monkeypatch.setattr(
            "knowledge.tavily.quick_search",
            lambda query, max_results=4, time_range=None: [
                {
                    "title": "PostgreSQL Documentation",
                    "url": "https://www.postgresql.org/docs/current/",
                    "content": "Official PostgreSQL documentation covers indexing, SQL, and ACID transactions.",
                }
            ],
        )

        def fake_llm(prompt, system=None, role="general", http_post=None, fast=False, temperature=None):
            if "Chat Brain" in (system or ""):
                return (
                    '{"intent":"GENERAL","sentiment":"neutral","underlying_need":"Understand PostgreSQL indexing",'
                    '"profile_updates":{},"needs_live_info":true,"search_query":"PostgreSQL indexing official docs",'
                    '"action":"answer"}',
                    "gemini", "test-model", "Test"
                )
            return (
                "## PostgreSQL Indexing\n\n"
                "Indexes speed up lookups using B-Tree structures.\n\n"
                "```sql\nCREATE INDEX idx_users_email ON users(email);\n```\n\n"
                "See [PostgreSQL Documentation](https://www.postgresql.org/docs/current/) and "
                "[Use The Index Luke](https://use-the-index-luke.com/).\n"
                "SUGGESTIONS: How do composite indexes work? | When should I avoid an index? | Explain EXPLAIN ANALYZE",
                "gemini", "test-model", "Test"
            )

        monkeypatch.setattr("agents.llm.llm_available", lambda: True)
        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_llm)

        resp = client.post(
            "/api/v1/chat/",
            {"text": "Explain how PostgreSQL indexing works with docs"},
            format="json",
        )
        assert resp.status_code == 201
        data = resp.json()
        assert len(data["sources"]) == 2
        assert data["sources"][0]["url"] == "https://www.postgresql.org/docs/current/"
        assert data["sources"][0]["domain"] == "postgresql.org"
        assert data["sources"][1]["url"] == "https://use-the-index-luke.com/"
        assert "SUGGESTIONS:" not in data["reply"]

        saved = Message.objects.filter(user=user, role=Message.Role.ASSISTANT).last()
        assert saved is not None
        assert len(saved.sources) == 2

        hist = client.get("/api/v1/chat/messages/")
        assert hist.status_code == 200
        assistant_msgs = [m for m in hist.json() if m["role"] == "assistant"]
        assert len(assistant_msgs[-1]["sources"]) == 2
