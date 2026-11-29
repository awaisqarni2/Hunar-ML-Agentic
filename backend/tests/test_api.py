"""API tests (CONTRACT §7): PIN lockout, login+PIN flow, cross-user 404.
What they do: exercise register/login/PIN/tasks/chat through the real
API with pytest-django. No real LLM or API key is used anywhere.
Run from backend/:  ../.venv/bin/python -m pytest tests/ -v
"""
import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from tasks.models import DailyTask


@pytest.fixture
def user(db):
    """Create a user with password 'demo1234' and PIN '123456'."""
    return User.objects.create_user(
        username="ayesha", email="ayesha@hunar.local", password="demo1234",
        pin_hash=make_password("123456"))


@pytest.fixture
def other_user(db):
    """Create a second user, for cross-user access tests."""
    return User.objects.create_user(
        username="bilal", email="bilal@hunar.local", password="demo1234",
        pin_hash=make_password("123456"))


def _login(client, username="ayesha", password="demo1234"):
    """Log in and return the access token (unlocked=true at login)."""
    resp = client.post("/api/v1/auth/login/",
                       {"username": username, "password": password},
                       format="json")
    assert resp.status_code == 200, resp.content
    return resp.data["access"]


def _client_with_token(token):
    """Return an APIClient sending this JWT as a Bearer token."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def test_register_creates_profile_and_settings_no_goal_no_demo(db):
    """Registering creates User + Profile + PlanSettings — nothing else.

    No goal is set at registration (Profile.goal starts empty), no
    Subscription row is created (the model is deleted), and no demo
    content exists: no roadmap, no tasks, no chats.
    """
    from chat.models import Message
    from roadmaps.models import Roadmap

    client = APIClient()
    resp = client.post("/api/v1/auth/register/", {
        "name": "Ayesha", "email": "new@hunar.local", "username": "newuser",
        "password": "demo1234", "pin": "123456", "pin2": "123456"},
        format="json")
    assert resp.status_code == 201, resp.content
    new_user = User.objects.get(username="newuser")
    assert hasattr(new_user, "profile")
    assert hasattr(new_user, "plan_settings")
    assert new_user.profile.goal == ""
    assert not hasattr(new_user, "subscription")
    assert Roadmap.objects.filter(user=new_user).count() == 0
    assert DailyTask.objects.filter(user=new_user).count() == 0
    assert Message.objects.filter(user=new_user).count() == 0


def test_set_pin_sets_a_six_digit_pin(db, user):
    """POST /auth/set-pin/ stores a 6-digit PIN; verify then unlocks."""
    token = _login(APIClient())
    client = _client_with_token(token)
    resp = client.post("/api/v1/auth/set-pin/", {"pin": "654321"},
                       format="json")
    assert resp.status_code == 200, resp.content
    # The new PIN unlocks a fresh locked session.
    login = APIClient().post("/api/v1/auth/login/",
                             {"username": "ayesha", "password": "demo1234"},
                             format="json")
    refresh_resp = APIClient().post(
        "/api/v1/auth/refresh/", {"refresh": login.data["refresh"]},
        format="json")
    locked = _client_with_token(refresh_resp.data["access"])
    assert locked.get("/api/v1/profile/").status_code == 403
    verify = locked.post("/api/v1/pin/verify/", {"pin": "654321"},
                         format="json")
    assert verify.status_code == 200, verify.content
    unlocked = _client_with_token(verify.data["access"])
    assert unlocked.get("/api/v1/profile/").status_code == 200


def test_set_pin_rejects_short_and_non_digit_pins(db, user):
    """set-pin needs exactly 6 digits: 5 digits or letters are 400."""
    token = _login(APIClient())
    client = _client_with_token(token)
    assert client.post("/api/v1/auth/set-pin/", {"pin": "12345"},
                       format="json").status_code == 400
    assert client.post("/api/v1/auth/set-pin/", {"pin": "12345a"},
                       format="json").status_code == 400
    assert client.post("/api/v1/auth/set-pin/", {"pin": "1234567"},
                       format="json").status_code == 400
    assert APIClient().post("/api/v1/auth/set-pin/", {"pin": "123456"},
                            format="json").status_code == 401


def test_locked_session_is_403_mentioning_lock(db, user):
    """A locked (not PIN-unlocked) token gets 403 with 'lock' in it."""
    client = APIClient()
    login = client.post("/api/v1/auth/login/",
                        {"username": "ayesha", "password": "demo1234"},
                        format="json")
    refresh_resp = client.post("/api/v1/auth/refresh/",
                               {"refresh": login.data["refresh"]},
                               format="json")
    locked = _client_with_token(refresh_resp.data["access"])
    resp = locked.get("/api/v1/profile/")
    assert resp.status_code == 403, resp.content
    assert "lock" in resp.data["detail"].lower()


def test_expired_access_token_is_401(db, user):
    """An expired access token gets 401 (not 403)."""
    from datetime import timedelta

    from rest_framework_simplejwt.tokens import AccessToken

    token = AccessToken.for_user(user)
    token.set_exp(lifetime=timedelta(seconds=-1))
    client = _client_with_token(str(token))
    assert client.get("/api/v1/profile/").status_code == 401


def test_billing_and_jobs_endpoints_are_gone(db, user):
    """GET /billing/ and /jobs/ are 404 — both models are deleted."""
    token = _login(APIClient())
    client = _client_with_token(token)
    assert client.get("/api/v1/billing/").status_code == 404
    assert client.get("/api/v1/jobs/").status_code == 404
    assert client.get("/api/v1/jobs/1/").status_code == 404


def test_login_returns_unlocked_token(db, user):
    """Login returns access with unlocked=true, so data endpoints work."""
    token = _login(APIClient())
    client = _client_with_token(token)
    resp = client.get("/api/v1/profile/")
    assert resp.status_code == 200, resp.content


def test_pin_lockout_after_five_wrong(db, user):
    """5 wrong PINs lock the account (423); the right PIN then fails too."""
    token = _login(APIClient())
    client = _client_with_token(token)
    for _ in range(5):
        resp = client.post("/api/v1/pin/verify/", {"pin": "000000"},
                           format="json")
        assert resp.status_code == 400, resp.content
    # 6th try (even with the right PIN) is locked out.
    resp = client.post("/api/v1/pin/verify/", {"pin": "123456"}, format="json")
    assert resp.status_code == 423, resp.content
    user.refresh_from_db()
    assert user.pin_locked_until is not None


def test_pin_verify_mints_unlocked_token(db, user):
    """A correct PIN returns a new access token that unlocks data endpoints."""
    # First get a locked token via refresh: refresh returns a token
    # without the unlocked claim, so /profile/ must be forbidden.
    client = APIClient()
    login = client.post("/api/v1/auth/login/",
                        {"username": "ayesha", "password": "demo1234"},
                        format="json")
    refresh_resp = client.post("/api/v1/auth/refresh/",
                               {"refresh": login.data["refresh"]}, format="json")
    assert refresh_resp.status_code == 200, refresh_resp.content
    locked_client = _client_with_token(refresh_resp.data["access"])
    assert locked_client.get("/api/v1/profile/").status_code == 403
    # PIN verify on the locked client still works (it only needs auth),
    # and the new token unlocks the data endpoints again.
    resp = locked_client.post("/api/v1/pin/verify/", {"pin": "123456"},
                              format="json")
    assert resp.status_code == 200, resp.content
    unlocked = _client_with_token(resp.data["access"])
    assert unlocked.get("/api/v1/profile/").status_code == 200


def test_cross_user_task_returns_404(db, user, other_user):
    """One user's task id is invisible to another user (404, not 403)."""
    from django.utils import timezone

    task = DailyTask.objects.create(user=other_user, title="Bilal's task",
                                    date=timezone.localdate(), minutes=30)
    token = _login(APIClient())
    client = _client_with_token(token)
    resp = client.patch(f"/api/v1/tasks/{task.id}/", {"title": "Hacked"},
                        format="json")
    assert resp.status_code == 404, resp.content


def test_chat_roadmap_intent_builds_roadmap_synchronously(db, user):
    """POST /chat/ with a roadmap ask returns intent ROADMAP + roadmap.

    The ask walks the mode-first setup first: the chat asks
    "Industry Standard or Customised?", then for skills (none are
    known), then the daily minutes, then the style (quick-reply
    buttons), and only then builds — in that same request, so the
    final reply carries the finished roadmap (no job_id anywhere).
    """
    token = _login(APIClient())
    client = _client_with_token(token)
    resp = client.post("/api/v1/chat/",
                       {"text": "Build me a frontend developer roadmap"},
                       format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["intent"] == "ROADMAP"
    assert resp.data["roadmap"] is None
    assert "job_id" not in resp.data
    assert resp.data["options"] == ["Industry Standard", "Customised"]
    resp = client.post("/api/v1/chat/", {"text": "Customised"},
                       format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["roadmap"] is None
    assert "skills" in resp.data["reply"]
    resp = client.post("/api/v1/chat/",
                       {"text": "I know HTML and CSS"}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.data["roadmap"] is None
    assert "minutes" in resp.data["reply"]
    resp = client.post("/api/v1/chat/",
                       {"text": "60 minutes a day"}, format="json")
    assert resp.status_code == 201, resp.content
    # No style question any more: the minutes answer builds at once.
    assert resp.data["intent"] == "ROADMAP"
    assert resp.data["roadmap"] is not None
    assert resp.data["roadmap"]["title"] == "Frontend Developer Roadmap"
    assert len(resp.data["roadmap"]["milestones"]) >= 4
