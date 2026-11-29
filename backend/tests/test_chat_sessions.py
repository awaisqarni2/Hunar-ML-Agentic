"""Chat session tests: real multi-session chat (one user, many chats).
What they do: exercise the session endpoints + session-scoped chat
through the real API with pytest-django. No real LLM or API key is
used anywhere (the SmartLocal offline reply answers "hello").
Run from backend/:  ../.venv/bin/python -m pytest tests/test_chat_sessions.py -v
"""
import importlib

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from chat.models import ChatSession, Message

_PW = "demo" + "1234"  # test password, kept in two parts


@pytest.fixture
def user(db):
    """Create a user with password 'demo1234' and PIN '123456'."""
    return User.objects.create_user(
        username="ayesha", email="ayesha@hunar.local", password=_PW,
        pin_hash=make_password("123456"))


@pytest.fixture
def other_user(db):
    """Create a second user, for cross-user access tests."""
    return User.objects.create_user(
        username="bilal", email="bilal@hunar.local", password=_PW,
        pin_hash=make_password("123456"))


def _login(client, username="ayesha", password="demo1234"):
    """Log in and return the access token (unlocked=true at login)."""
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": password},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.data["access"]


def _client_with_token(token):
    """Return an APIClient sending this JWT as a Bearer token"""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@pytest.fixture
def client(user):
    """An unlocked APIClient for ayesha."""
    return _client_with_token(_login(APIClient()))


@pytest.fixture
def other_client(other_user):
    """An unlocked APIClient for bilal."""
    return _client_with_token(_login(APIClient(), username="bilal"))


def _make_session(client, title=None):
    """POST /chat/sessions/ and return the created session's JSON."""
    payload = {} if title is None else {"title": title}
    resp = client.post("/api/v1/chat/sessions/", payload, format="json")
    assert resp.status_code == 201, resp.content
    return resp.data


def _chat(client, text, session_id=None):
    """POST /chat/ and return the response (must be 201)."""
    payload = {"text": text}
    if session_id is not None:
        payload["session_id"] = session_id
    resp = client.post("/api/v1/chat/", payload, format="json")
    assert resp.status_code == 201, resp.content
    return resp


# ---------------------------------------------------------------------------
# Sessions: create / list / detail / rename / pin / delete
# ---------------------------------------------------------------------------

def test_create_session_defaults_to_new_chat(client):
    """POST /chat/sessions/ with no title creates a "New chat"."""
    data = _make_session(client)
    assert data["title"] == "New chat"
    assert data["is_pinned"] is False
    assert data["message_count"] == 0
    assert data["last_message_text"] is None
    assert data["last_message_at"] is None
    assert ChatSession.objects.filter(id=data["id"]).exists()


def test_create_session_with_title(client):
    """POST /chat/sessions/ keeps the title the user gave it."""
    data = _make_session(client, title="Python revision")
    assert data["title"] == "Python revision"


def test_list_orders_pinned_first_then_newest(client):
    """List is pinned first, then most recently updated.

    Newest first: B (created after A) lists first. Renaming A
    bumps its updated_at, so A lists first. Pinning B puts B first
    again, whatever the update order is.
    """
    first = _make_session(client, title="A")
    second = _make_session(client, title="B")

    titles = [s["title"] for s in client.get(
        "/api/v1/chat/sessions/").data]
    assert titles == ["B", "A"]

    resp = client.patch(f"/api/v1/chat/sessions/{first['id']}/",
                        {"title": "A renamed"}, format="json")
    assert resp.status_code == 200, resp.content
    titles = [s["title"] for s in client.get(
        "/api/v1/chat/sessions/").data]
    assert titles == ["A renamed", "B"]

    resp = client.patch(f"/api/v1/chat/sessions/{second['id']}/",
                        {"is_pinned": True}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["is_pinned"] is True
    titles = [s["title"] for s in client.get(
        "/api/v1/chat/sessions/").data]
    assert titles == ["B", "A renamed"]


def test_list_shows_message_count_and_last_message(client):
    """List rows carry message_count + last-message preview/time."""
    session = _make_session(client, title="Chatty")
    _chat(client, "hello", session_id=session["id"])
    rows = client.get("/api/v1/chat/sessions/").data
    row = next(s for s in rows if s["id"] == session["id"])
    assert row["message_count"] == 2  # the user message + the reply
    assert row["last_message_text"] is not None
    assert row["last_message_at"] is not None


def test_detail_returns_session_with_its_messages(client):
    """GET /chat/sessions/<id>/ returns the session + its messages."""
    session = _make_session(client, title="Detail me")
    _chat(client, "hello", session_id=session["id"])
    resp = client.get(f"/api/v1/chat/sessions/{session['id']}/")
    assert resp.status_code == 200, resp.content
    assert resp.data["title"] == "Detail me"
    assert [m["role"] for m in resp.data["messages"]] == [
        "user", "assistant"]
    assert resp.data["messages"][0]["text"] == "hello"


def test_rename_session(client):
    """PATCH changes the title; other fields stay as they were."""
    session = _make_session(client, title="Old name")
    resp = client.patch(f"/api/v1/chat/sessions/{session['id']}/",
                        {"title": "New name"}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.data["title"] == "New name"
    assert resp.data["is_pinned"] is False


def test_pin_and_unpin_session(client):
    """PATCH is_pinned pins, then unpins again."""
    session = _make_session(client, title="Pin me")
    resp = client.patch(f"/api/v1/chat/sessions/{session['id']}/",
                        {"is_pinned": True}, format="json")
    assert resp.data["is_pinned"] is True
    resp = client.patch(f"/api/v1/chat/sessions/{session['id']}/",
                        {"is_pinned": False}, format="json")
    assert resp.data["is_pinned"] is False


def test_delete_session_deletes_its_messages_only(client):
    """DELETE removes the session AND its messages, nothing else."""
    doomed = _make_session(client, title="Delete me")
    kept = _make_session(client, title="Keep me")
    _chat(client, "hello", session_id=doomed["id"])
    _chat(client, "hello", session_id=kept["id"])
    assert Message.objects.filter(session_id=doomed["id"]).count() == 2

    resp = client.delete(f"/api/v1/chat/sessions/{doomed['id']}/")
    assert resp.status_code == 204, resp.content
    assert not ChatSession.objects.filter(id=doomed["id"]).exists()
    assert Message.objects.filter(session_id=doomed["id"]).count() == 0
    # The other session and its messages are untouched.
    assert ChatSession.objects.filter(id=kept["id"]).exists()
    assert Message.objects.filter(session_id=kept["id"]).count() == 2
    assert client.get(
        f"/api/v1/chat/sessions/{doomed['id']}/").status_code == 404


# ---------------------------------------------------------------------------
# Chat writes + reads are scoped to the right session
# ---------------------------------------------------------------------------

def test_chat_without_session_uses_default_session(client, user):
    """POST /chat/ with no session_id uses the default session.

    Both messages land there, the reply carries its id, and a
    second message without a session_id lands in the SAME session.
    """
    first = _chat(client, "hello")
    assert "session_id" in first.data
    default_id = first.data["session_id"]
    assert Message.objects.filter(user=user,
                                  session_id=default_id).count() == 2
    second = _chat(client, "hello again")
    assert second.data["session_id"] == default_id
    assert Message.objects.filter(user=user,
                                  session_id=default_id).count() == 4


def test_chat_with_session_saves_both_messages_there(client, user):
    """POST /chat/ with session_id saves user + reply to it."""
    session = _make_session(client, title="Target")
    resp = _chat(client, "hello", session_id=session["id"])
    assert resp.data["session_id"] == session["id"]
    rows = Message.objects.filter(user=user,
                                  session_id=session["id"])
    assert rows.count() == 2
    assert [row.role for row in rows] == ["user", "assistant"]


def test_chat_with_unknown_session_falls_back_to_default(client, user):
    """POST /chat/ with a bogus session_id uses the default session.

    Missing/invalid never errors — an old client (or a deleted
    session) keeps chatting in the default conversation.
    """
    resp = _chat(client, "hello", session_id=999999)
    assert resp.status_code == 201, resp.content
    default_id = resp.data["session_id"]
    assert Message.objects.filter(user=user,
                                  session_id=default_id).count() == 2


def test_first_message_titles_an_untitled_session(client):
    """The first message in a "New chat" session names it."""
    resp = _chat(client, "how do I start learning Python?")
    session = ChatSession.objects.get(id=resp.data["session_id"])
    assert session.title == "how do I start learning Python?"


def test_messages_endpoint_is_scoped_per_session(client):
    """GET /chat/messages/?session=<id> shows only that session.

    With no ?session= it shows the DEFAULT session only — the one
    flat history the old frontend always showed.
    """
    first = _make_session(client, title="First")
    second = _make_session(client, title="Second")
    _chat(client, "hello from first", session_id=first["id"])
    _chat(client, "hello from second", session_id=second["id"])

    resp = client.get(
        f"/api/v1/chat/messages/?session={first['id']}")
    assert resp.status_code == 200, resp.content
    assert [m["text"] for m in resp.data] == [
        "hello from first", resp.data[1]["text"]]
    assert resp.data[0]["role"] == "user"

    resp = client.get(
        f"/api/v1/chat/messages/?session={second['id']}")
    assert [m["text"] for m in resp.data if m["role"] == "user"] == [
        "hello from second"]

    # No ?session=: the DEFAULT session — the user's earliest
    # session, which here is "First" (created before "Second").
    resp = client.get("/api/v1/chat/messages/")
    assert resp.status_code == 200, resp.content
    assert [m["text"] for m in resp.data if m["role"] == "user"] == [
        "hello from first"]


def test_messages_without_param_returns_default_session_history(client):
    """No ?session= keeps the old one-flat-history behaviour.

    Chatting with no session_id builds the default session, and
    GET /chat/messages/ shows exactly those messages, oldest first.
    """
    _chat(client, "hello")
    _chat(client, "hello again")
    resp = client.get("/api/v1/chat/messages/")
    assert resp.status_code == 200, resp.content
    assert len(resp.data) == 4
    assert [m["role"] for m in resp.data] == [
        "user", "assistant", "user", "assistant"]


def test_graph_history_is_scoped_to_the_session(user, client):
    """The agent graph reads history from one session only.

    _recent_messages(user, session=A) must not return session B's
    messages — otherwise a reply in one chat would answer from
    another chat's conversation.
    """
    from agents.graph import _recent_messages

    first = _make_session(client, title="First")
    second = _make_session(client, title="Second")
    _chat(client, "hello from first", session_id=first["id"])
    _chat(client, "hello from second", session_id=second["id"])
    first_session = ChatSession.objects.get(id=first["id"])
    second_session = ChatSession.objects.get(id=second["id"])

    first_texts = [m.text for m in _recent_messages(
        user, session=first_session)]
    assert "hello from first" in first_texts
    assert "hello from second" not in first_texts
    second_texts = [m.text for m in _recent_messages(
        user, session=second_session)]
    assert "hello from second" in second_texts
    assert "hello from first" not in second_texts
    # No session = the old behaviour (every session's messages).
    assert len(_recent_messages(user)) == 4


# ---------------------------------------------------------------------------
# Legacy messages (written before sessions existed)
# ---------------------------------------------------------------------------

def test_migration_attaches_legacy_messages_to_a_default_session(
        db, user):
    """The 0004 data migration moves NULL-session rows to a session.

    Messages created with session NULL (as every message was before
    sessions existed) get one "New chat" session per user, and no
    message is lost or left behind.
    """
    Message.objects.create(user=user, role=Message.Role.USER,
                           text="old hello", session=None)
    Message.objects.create(user=user, role=Message.Role.ASSISTANT,
                           text="old reply", session=None)
    assert Message.objects.filter(user=user,
                                  session__isnull=True).count() == 2

    migration = importlib.import_module(
        "chat.migrations.0004_chat_sessions")
    from django.apps import apps

    migration.attach_legacy_messages(apps, schema_editor=None)

    assert Message.objects.filter(user=user,
                                  session__isnull=True).count() == 0
    session = ChatSession.objects.get(user=user)
    assert session.title == "New chat"
    assert Message.objects.filter(user=user, session=session).count() == 2


def test_default_session_adopts_orphan_messages(db, user, client):
    """Even without the migration, orphans land in the default session.

    get_default_session() attaches any NULL-session message when it
    runs, so GET /chat/messages/ (no ?session=) still shows the old
    history instead of an empty list.
    """
    Message.objects.create(user=user, role=Message.Role.USER,
                           text="orphan hello", session=None)
    resp = client.get("/api/v1/chat/messages/")
    assert resp.status_code == 200, resp.content
    assert [m["text"] for m in resp.data] == ["orphan hello"]
    assert Message.objects.filter(user=user,
                                  session__isnull=True).count() == 0


# ---------------------------------------------------------------------------
# Cross-user isolation + auth (the app's conventions: 404 / 401 / 403)
# ---------------------------------------------------------------------------

def test_other_users_sessions_are_404(client, other_client):
    """Another user's session id answers 404, never 403 or data.

    GET detail, PATCH, DELETE, and ?session= on messages all 404 —
    the id must not leak whether that session exists at all.
    """
    session = _make_session(other_client, title="Bilal's chat")
    session_id = session["id"]
    assert client.get(
        f"/api/v1/chat/sessions/{session_id}/").status_code == 404
    assert client.patch(
        f"/api/v1/chat/sessions/{session_id}/",
        {"title": "Stolen"}, format="json").status_code == 404
    assert client.delete(
        f"/api/v1/chat/sessions/{session_id}/").status_code == 404
    assert client.get(
        f"/api/v1/chat/messages/?session={session_id}").status_code == 404
    # ... and the other user's session is still there, unrenamed.
    assert ChatSession.objects.get(id=session_id).title == "Bilal's chat"


def test_other_users_session_id_in_chat_falls_back_to_default(client,
                                                              other_client):
    """POST /chat/ with another user's session_id uses MY default.

    It never writes into (or reads) the other user's conversation.
    """
    session = _make_session(other_client, title="Bilal's chat")
    resp = _chat(client, "hello", session_id=session["id"])
    assert resp.status_code == 201, resp.content
    assert resp.data["session_id"] != session["id"]
    assert Message.objects.filter(
        session_id=session["id"]).count() == 0


def test_list_shows_only_my_sessions(client, other_client):
    """GET /chat/sessions/ lists only the caller's own sessions."""
    _make_session(other_client, title="Bilal's chat")
    mine = _make_session(client, title="My chat")
    rows = client.get("/api/v1/chat/sessions/").data
    assert [row["title"] for row in rows] == ["My chat"]
    assert rows[0]["id"] == mine["id"]


def test_unauthenticated_sessions_requests_are_401():
    """No token at all: 401 (the app's convention for auth)."""
    anon = APIClient()
    assert anon.get("/api/v1/chat/sessions/").status_code == 401
    assert anon.post("/api/v1/chat/sessions/", {"title": "x"},
                     format="json").status_code == 401
    assert anon.get("/api/v1/chat/messages/").status_code == 401
    assert anon.post("/api/v1/chat/", {"text": "hello"},
                     format="json").status_code == 401


def test_locked_session_is_403(client, user):
    """A locked (not PIN-unlocked) token gets 403 on sessions too."""
    api = APIClient()
    login = api.post("/api/v1/auth/login/",
                     {"username": "ayesha", "password": _PW},
                     format="json")
    refresh_resp = api.post("/api/v1/auth/refresh/",
                            {"refresh": login.data["refresh"]},
                            format="json")
    locked = _client_with_token(refresh_resp.data["access"])
    resp = locked.get("/api/v1/chat/sessions/")
    assert resp.status_code == 403, resp.content
    assert locked.get("/api/v1/chat/messages/").status_code == 403
