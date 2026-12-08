"""Gate 7 tests: output verifier, scheduler repacking, single-worker module queue, and V2 APIs."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from agents.scheduler import (
    apply_video_duration_and_repack,
    pack_module_topics_into_days,
    repack_after_module_expand,
)
from agents.verifier import (
    HONEST_UNRELIABLE_FALLBACK,
    run_verified_generation,
    verify_model_output,
)
from chat.models import AgentLog
from profiles.models import PlanSettings, Profile
from roadmaps.models import Milestone, Roadmap
from roadmaps.module_queue import (
    _MODULE_EXECUTOR,
    cancel_module_job,
    enqueue_detail_all,
    enqueue_module_details,
    get_module_job_status,
    recover_stuck_module_jobs,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _make_user_and_client(username: str) -> tuple[User, APIClient]:
    user = User.objects.create_user(
        username=username,
        email=f"{username}@hunar.local",
        password="password123",
        role=User.Role.USER,
        pin_hash=make_password("123456"),
    )
    Profile.objects.get_or_create(user=user, defaults={"level": "Beginner"})
    PlanSettings.objects.get_or_create(user=user, defaults={"daily_minutes": 60})

    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": "password123"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return user, client


def _seed_roadmap(user: User) -> Roadmap:
    rm = Roadmap.objects.create(
        user=user,
        title="Python Backend Roadmap",
        total_days=14,
        version=1,
        status=Roadmap.Status.ACTIVE,
        is_primary=True,
        extras={
            "offered_videos": {
                "topic": {
                    "m1_t1": [
                        {
                            "video_id": "vid_py_1",
                            "title": "Python Functions & Loops",
                            "url": "https://www.youtube.com/watch?v=vid_py_1",
                            "duration_secs": 2400,
                            "topic_title": "Functions",
                        },
                        {
                            "video_id": "vid_py_2",
                            "title": "Fast Deep Dive",
                            "url": "https://www.youtube.com/watch?v=vid_py_2",
                            "duration_secs": 3600,
                            "topic_title": "Functions",
                        },
                    ]
                }
            }
        },
    )
    Milestone.objects.create(
        roadmap=rm,
        order=1,
        title="Phase 1: Core Python",
        items=[
            {
                "id": "m1",
                "module_id": "m1",
                "title": "Python Foundations",
                "minutes": 180,
                "estimated_hours": 3.0,
                "topics": ["Variables", "Functions", "Dictionaries"],
                "doc_url": "https://docs.python.org/3/tutorial/",
                "video_url": "https://www.youtube.com/watch?v=PyFound1234",
                "video_title": "Python Foundations Full Guide",
                "video_channel": "Corey Schafer",
                "video_duration_seconds": 3600,
                "views": 500000,
                "likes": 25000,
                "video_year": 2025,
                "channel_trusted": True,
                "description": "Python foundations variables functions dictionaries",
            },
            {
                "id": "m2",
                "module_id": "m2",
                "title": "APIs and Testing",
                "minutes": 180,
                "estimated_hours": 3.0,
                "topics": ["REST Basics", "Pytest"],
                "doc_url": "https://docs.pytest.org/en/stable/",
            },
        ],
    )
    return rm


def test_verifier_catches_hallucinations_bad_citations_and_retries(monkeypatch):
    # 1) Strip <think> and catch hallucinated URL, invalid placeholder, missing [ctx:...] citation
    raw_bad = (
        "<think>internal chain of thought</think>"
        "Read [[doc:d99]] and check https://evil-hallucinated.example.com/guide [ctx:C99]."
    )
    check = verify_model_output(
        "general_qa",
        raw_bad,
        context_text="[ctx:C1] Official docs are at [[doc:d1]]",
        allowed_urls={"https://docs.python.org/3/"},
        chunk_ids={"C1", "C2"},
        placeholders={"doc:d1"},
    )
    assert check["ok"] is False
    assert "<think>" not in check["cleaned_text"]
    joined = " ".join(check["errors"]).lower()
    assert "url" in joined
    assert "placeholder" in joined or "d99" in joined

    # 1b) Missing [ctx:...] citation fails general_qa when chunk_ids are supplied
    no_cite = verify_model_output(
        "general_qa",
        "Python functions wrap reusable logic cleanly.",
        chunk_ids={"C1"},
    )
    assert no_cite["ok"] is False
    assert any("[ctx:" in e.lower() for e in no_cite["errors"])

    # 2) Outline brief validation catches malformed / missing fields
    bad_outline = json.dumps({"goal": "Python"})
    drift_res = verify_model_output("outline_brief", bad_outline)
    assert drift_res["ok"] is False
    assert len(drift_res["errors"]) >= 1

    # 3) Retry once with error feedback and recover on attempt 2
    calls: list[list[dict]] = []

    def gen_recover(messages):
        calls.append(messages)
        if len(calls) == 1:
            return "Hallucinated link https://fake.invalid/docs"
        return "Functions group reusable steps [ctx:C1] per https://docs.python.org/3/."

    rec = run_verified_generation(
        "general_qa",
        gen_recover,
        [{"role": "user", "content": "How do Python functions work?"}],
        max_retries=2,
        allowed_urls={"https://docs.python.org/3/"},
        chunk_ids={"C1"},
    )
    assert rec["ok"] is True
    assert rec["used_fallback"] is False
    assert rec["attempts"] == 2
    assert "failed verification" in calls[1][-1]["content"].lower()

    # 4) Exhaust retries -> honest abstain fallback
    exhausted = run_verified_generation(
        "general_qa",
        lambda _msgs: "Unverified https://madeup.example.org/x",
        [{"role": "user", "content": "Explain secret API"}],
        max_retries=2,
        allowed_urls={"https://docs.python.org/3/"},
        chunk_ids={"C1"},
    )
    assert exhausted["ok"] is False
    assert exhausted["used_fallback"] is True
    assert exhausted["source"] == "abstain"
    assert exhausted["cleaned_text"] == HONEST_UNRELIABLE_FALLBACK


def test_scheduler_day_packing_repack_and_no_calendar_dates():
    modules = [
        {
            "id": "m1",
            "title": "Python Foundations",
            "phase_number": 1,
            "est_hours": 3,
            "topics": [
                {"id": "t1", "title": "Variables", "est_minutes": 45, "type": "learn"},
                {"id": "t2", "title": "Loops", "est_minutes": 45, "type": "learn"},
                {"id": "t3", "title": "Functions", "est_minutes": 60, "type": "practice"},
                {"id": "t4", "title": "Dicts", "est_minutes": 40, "type": "learn"},
            ],
        },
        {
            "id": "m2",
            "title": "APIs and Testing",
            "phase_number": 1,
            "est_hours": 3,
            "topics": [],
        },
    ]

    packed = pack_module_topics_into_days(modules, daily_minutes=60)
    assert packed["total_days"] >= 4
    # Must contain zero YYYY-MM-DD calendar dates anywhere in the schedule output
    serialized = json.dumps(packed)
    assert re.search(r"\b20\d{2}-\d{2}-\d{2}\b", serialized) is None
    assert all(str(d["day_label"]).startswith("D") for d in packed["days"])
    # Module 2 (empty topics) creates placeholder day(s)
    assert packed["modules"][1]["detailed"] is False
    assert any(d["is_placeholder"] for d in packed["days"] if d["module_id"] == "m2")

    # Expanding module 2 into explicit topics shifts total days deterministically
    modules[1]["topics"] = [
        {"id": "t5", "title": "HTTP Verbs", "est_minutes": 60, "type": "learn"},
        {"id": "t6", "title": "FastAPI Routes", "est_minutes": 90, "type": "build"},
        {"id": "t7", "title": "Pytest Fixtures", "est_minutes": 60, "type": "practice"},
    ]
    repacked = repack_after_module_expand(modules, expanded_module_index=1, daily_minutes=60)
    assert repacked["new_total_days"] >= packed["total_days"]
    assert repacked["modules"][0]["day_start"] == 1

    # Video duration update triggers repack (ceil(video_mins * 1.3) = 156)
    vid_repack = apply_video_duration_and_repack(modules, target_id="t5", video_duration_minutes=120, daily_minutes=60)
    assert vid_repack["matched"] is True
    assert vid_repack["applied_minutes"] == 156
    assert vid_repack["new_total_days"] >= repacked["new_total_days"]


def test_module_queue_single_worker_fallback_cancel_and_recovery(monkeypatch):
    # Ensure T450 constraint: strictly single-worker ThreadPoolExecutor
    assert _MODULE_EXECUTOR._max_workers == 1

    user, _ = _make_user_and_client("queue_worker_user")
    rm = _seed_roadmap(user)

    # Even if model generator always outputs invalid JSON, verifier falls back cleanly to stored template
    job = enqueue_module_details(
        rm.id,
        "m1",
        user.id,
        daily_minutes=60,
        sync_for_test=True,
        generate_fn=lambda _msgs: "not valid json",
        context_results=[
            {"title": "Python Docs", "url": "https://docs.python.org/3/", "content": "Official Python docs."}
        ],
    )
    assert job["status"] == "done"
    assert job["source"] in ("stored template", "model")
    assert job["new_total_days"] >= 1

    rm.refresh_from_db()
    assert "m1" in (rm.extras or {}).get("module_details", {})
    assert (rm.extras or {}).get("repacked_schedule", {}).get("total_days", 0) >= 1

    # Simulate crash recovery on stuck 'processing' job
    extras = dict(rm.extras or {})
    extras["module_jobs"] = {"m2": {"module_id": "m2", "status": "processing", "progress": 40}}
    rm.extras = extras
    rm.save(update_fields=["extras"])

    recovered = recover_stuck_module_jobs()
    assert recovered >= 1
    st = get_module_job_status(rm.id, "m2")
    assert st["status"] == "failed"
    assert "restart" in (st.get("error") or "").lower()

    # Cancellation clears queued/active job
    cancel_res = cancel_module_job(rm.id, "m2", user_id=user.id)
    assert cancel_res["cancelled"] is True
    assert cancel_res["module_id"] == "m2"
    assert get_module_job_status(rm.id, "m2")["status"] == "cancelled"

    # Detail All synchronous execution covers modules on the roadmap
    all_jobs = enqueue_detail_all(
        rm.id,
        user.id,
        daily_minutes=60,
        sync_for_test=True,
        generate_fn=lambda _msgs: "invalid",
    )
    assert len(all_jobs) >= 1
    assert any(j["module_id"] == "m2" and j["status"] == "done" for j in all_jobs)


def test_v2_api_endpoints_end_to_end_and_security(monkeypatch):
    user, client = _make_user_and_client("v2_api_user")
    other_user, other_client = _make_user_and_client("v2_other_user")
    rm = _seed_roadmap(user)

    # Keep chat + web offline-safe and fast in tests
    monkeypatch.setenv("HUNAR_ML_OFFLINE", "1")
    secret_chat_phrase = "teach me python decorators for secret-key-987"

    # 1) POST /api/v1/chat/message/
    chat_resp = client.post("/api/v1/chat/message/", {"text": secret_chat_phrase}, format="json")
    assert chat_resp.status_code == 201, chat_resp.content
    assert "reply" in chat_resp.data
    assert "intent" in chat_resp.data
    assert "confidence" in chat_resp.data
    assert "offline" in chat_resp.data

    # AgentLog rule: never store raw chat text, PINs, or API keys
    logs = list(AgentLog.objects.filter(user=user).values_list("detail", flat=True))
    assert not any(secret_chat_phrase in (d or "") for d in logs)
    assert not any("123456" in (d or "") for d in logs)

    # 2) Module details POST (sync=True), GET, SSE stream, Detail All, Cancel
    det_post = client.post(
        f"/api/v1/roadmaps/{rm.id}/modules/m1/details/",
        {"daily_minutes": 60, "sync": True},
        format="json",
    )
    assert det_post.status_code == 200, det_post.content
    assert det_post.data["status"] == "done"

    det_get = client.get(f"/api/v1/roadmaps/{rm.id}/modules/m1/details/")
    assert det_get.status_code == 200
    assert det_get.data["status"] == "done"
    assert det_get.data["details"] is not None

    stream_resp = client.get(f"/api/v1/roadmaps/{rm.id}/modules/m1/details/stream/")
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp["Content-Type"]
    stream_body = b"".join(stream_resp.streaming_content).decode("utf-8")
    assert "data:" in stream_body

    all_resp = client.post(
        f"/api/v1/roadmaps/{rm.id}/details/all/",
        {"daily_minutes": 60, "sync": True},
        format="json",
    )
    assert all_resp.status_code == 200
    assert all_resp.data["queued"] >= 1

    cancel_resp = client.post(f"/api/v1/roadmaps/{rm.id}/modules/m2/details/cancel/", {}, format="json")
    assert cancel_resp.status_code == 200
    assert cancel_resp.data["cancelled"] is True

    # 3) Topic lesson + Quiz grading with wrong-answer re-explanation
    lesson_resp = client.get(f"/api/v1/roadmaps/{rm.id}/topics/m1_t1/lesson/")
    assert lesson_resp.status_code == 200, lesson_resp.content
    assert len(lesson_resp.data["mcqs"]) == 3
    assert "what_it_is" in lesson_resp.data
    assert "why_it_matters" in lesson_resp.data

    correct_answers = [q["correct_index"] for q in lesson_resp.data["mcqs"]]
    wrong_answers = [(c + 1) % len(q["options"]) for c, q in zip(correct_answers, lesson_resp.data["mcqs"])]

    quiz_bad = client.post(
        f"/api/v1/roadmaps/{rm.id}/topics/m1_t1/quiz/answer/",
        {"answers": wrong_answers},
        format="json",
    )
    assert quiz_bad.status_code == 200, quiz_bad.content
    assert quiz_bad.data["total"] == 3
    assert quiz_bad.data["passed"] is False
    assert any("reexplain" in r for r in quiz_bad.data["results"] if not r["is_correct"])

    quiz_pass = client.post(
        f"/api/v1/roadmaps/{rm.id}/topics/m1_t1/quiz/answer/",
        {"answers": correct_answers},
        format="json",
    )
    assert quiz_pass.status_code == 200
    assert quiz_pass.data["passed"] is True
    assert quiz_pass.data["mastery_status"] == "mastered"

    # 4) Video choice triggers schedule repack
    ms = rm.milestones.first()
    vid_resp = client.put(
        f"/api/v1/roadmaps/{rm.id}/videos/choice/",
        {"target_type": "topic", "target_id": f"{ms.id}:0", "video_id": "PyFound1234"},
        format="json",
    )
    assert vid_resp.status_code == 200, vid_resp.content
    assert vid_resp.data["chosen_video_id"] == "PyFound1234"
    assert vid_resp.data["repacked_days"] is not None

    # 5) Tracker today view
    today_resp = client.get("/api/v1/tracker/today/")
    assert today_resp.status_code == 200, today_resp.content
    assert today_resp.data["has_roadmap"] is True
    assert "daily_minutes" in today_resp.data
    assert "forecast" in today_resp.data

    # 6) Cross-user 404 isolation
    assert other_client.get(f"/api/v1/roadmaps/{rm.id}/modules/m1/details/").status_code == 404
    assert other_client.post(f"/api/v1/roadmaps/{rm.id}/details/all/", {}, format="json").status_code == 404
    assert other_client.get(f"/api/v1/roadmaps/{rm.id}/topics/m1_t1/lesson/").status_code == 404
    assert other_client.post(f"/api/v1/roadmaps/{rm.id}/topics/m1_t1/quiz/answer/", {"answers": [1, 1, 1]}, format="json").status_code == 404
