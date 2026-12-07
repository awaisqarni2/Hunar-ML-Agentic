"""Comprehensive tests for Hunar's premium AI, live scraper, 2-stage roadmap, and mastery system."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from accounts.models import User
from agents.graph import run_chat
from agents.qwen_agent_runtime import make_django_tool_executor, run_qwen_agent_turn
from agents.qwen_roadmap_builder import build_qwen_custom_template, build_qwen_topic_workspace
from agents.roadmap_engine import build_roadmap
from hunar_ml.live_scraper import live_scrape_goal_resources
from hunar_ml.rag import retrieve_with_live_web
from profiles.models import PlanSettings, Profile
from roadmaps.mastery import (
    compute_roadmap_mastery_summary,
    ensure_roadmap_activity_rows,
    grade_and_record_quiz,
    record_activity_progress,
)
from roadmaps.models import AssessmentAttempt, SkillMastery, TopicActivityProgress

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.django_db(transaction=True)


def _make_auth_user(username: str) -> tuple[User, APIClient]:
    user = User.objects.create_user(
        username=username,
        email=f"{username}@hunar.local",
        password="demo1234",
        pin_hash=make_password("123456"),
        role=User.Role.USER,
    )
    Profile.objects.get_or_create(user=user)
    PlanSettings.objects.get_or_create(user=user)
    anon = APIClient()
    resp = anon.post(
        "/api/v1/auth/login/",
        {"username": username, "password": "demo1234"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    authed = APIClient()
    authed.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return user, authed


def test_live_scraper_offline_guard_and_hybrid_rag_merge(monkeypatch):
    monkeypatch.setenv("HUNAR_ML_OFFLINE", "1")
    # Offline mode never hits network and returns cached hits or [] without raising
    res = live_scrape_goal_resources("Rust Systems Programming", max_results=3)
    assert isinstance(res, list)

    monkeypatch.setenv("HUNAR_ML_OFFLINE", "0")
    monkeypatch.setattr(
        "hunar_ml.live_scraper.live_scrape_goal_resources",
        lambda q, max_results=3: [
            {
                "id": "live_rust_1",
                "title": "The Rust Programming Language",
                "url": "https://doc.rust-lang.org/book/",
                "snippet": "Official Rust Book covering ownership, borrowing, and Cargo.",
                "source_name": "Rust Foundation",
            }
        ],
    )
    merged = retrieve_with_live_web("rust ownership borrowing", top_k=5, allow_live_scrape=True)
    assert any(item["url"] == "https://doc.rust-lang.org/book/" for item in merged)


def test_qwen_stage1_blueprint_and_stage2_workspace(monkeypatch):
    user, client = _make_auth_user("qwen_bp_user")
    profile = user.profile
    profile.goal = "ML Engineer"
    profile.level = "Intermediate"
    profile.skills = ["Python"]
    profile.save()

    monkeypatch.setenv("HUNAR_ML_OFFLINE", "1")
    monkeypatch.setenv("HUNAR_QWEN_BASE_URL", "http://127.0.0.1:59990")

    def fake_blueprint_chat(messages, **kwargs):
        user_msg = messages[-1]["content"]
        # Pick the first URL that appears in the RAG context so it passes strict URL grounding
        import re

        urls = re.findall(r"https?://[^\s)\];,]+", user_msg)
        verified_url = urls[0] if urls else ""
        payload = {
            "career_goal": "ML Engineer",
            "roadmap_title": "Custom ML Engineer Plan",
            "target_days": 60,
            "daily_minutes": 60,
            "skipped_skills": [{"skill": "Python", "skip_reason": "Already known"}],
            "phases": [
                {
                    "id": "p1",
                    "title": "Math & Modeling",
                    "objective": "Master core ML algorithms",
                    "modules": [
                        {
                            "id": "m1",
                            "title": "Python",
                            "est_hours": 2,
                            "resource_urls": [verified_url] if verified_url else [],
                            "topics": [{"id": "t1", "title": "Python Basics", "est_minutes": 30}],
                        },
                        {
                            "id": "m2",
                            "title": "Linear Algebra & Gradients",
                            "est_hours": 3,
                            "resource_urls": [verified_url, "https://hallucinated.bad.example/leak"],
                            "topics": [
                                "Vectors & Dot Products",
                                {"id": "t3", "title": "Gradient Descent", "est_minutes": 40},
                            ],
                        },
                    ],
                }
            ],
        }
        return {"text": json.dumps(payload), "tool_calls": []}

    monkeypatch.setattr("agents.qwen_roadmap_builder.qwen_chat", fake_blueprint_chat)
    res = build_qwen_custom_template(
        "ML Engineer",
        profile=profile,
        total_days=60,
        daily_minutes=60,
        allow_live_scrape=False,
    )
    assert res is not None
    template, skipped = res
    assert skipped[0]["skill"] == "Python"
    titles = [it["title"] for ms in template["milestones"] for it in ms["items"]]
    assert "Python" not in titles
    assert "Linear Algebra & Gradients" in titles
    for ms in template["milestones"]:
        for it in ms["items"]:
            assert "hallucinated.bad.example" not in (it.get("doc_url") or "")

    # End-to-end build_roadmap saves roadmap + seeds normalized TopicActivityProgress rows
    roadmap = build_roadmap(user, days=60, goal="ML Engineer", build_mode="customised")
    assert (roadmap.extras or {}).get("skipped_skills")
    assert TopicActivityProgress.objects.filter(user=user, roadmap=roadmap).count() >= 4

    # Stage 2 Topic Workspace via API (offline fallback workspace also works seamlessly)
    monkeypatch.delenv("HUNAR_QWEN_BASE_URL", raising=False)
    ws = build_qwen_topic_workspace("Gradient Descent", milestone="Linear Algebra", goal="ML Engineer", allow_live_scrape=False)
    assert len(ws["activities"]) == 4
    quiz_act = next(a for a in ws["activities"] if a["type"] == "quiz")
    assert len(quiz_act["questions"]) == 3

    resp = client.post(
        "/api/v1/roadmaps/topic/explain/",
        {"topic": "Gradient Descent", "milestone": "Linear Algebra", "goal": "ML Engineer"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert len(resp.data["activities"]) == 4
    assert resp.data["learning_objectives"]


def test_mastery_engine_separates_completion_and_mastery_and_api_isolation():
    user, client = _make_auth_user("mastery_owner")
    other_user, other_client = _make_auth_user("mastery_intruder")
    user.profile.goal = "Frontend Developer"
    user.profile.save()
    roadmap = build_roadmap(user, goal="Frontend Developer")
    ensure_roadmap_activity_rows(user, roadmap)

    first_row = TopicActivityProgress.objects.filter(user=user, roadmap=roadmap).first()
    assert first_row is not None
    topic_name = first_row.topic_title
    mod_name = first_row.module_title

    # Complete Read (weight 1.0) + Practice (weight 1.5), no quiz yet -> completion > 0, mastery == 0!
    record_activity_progress(
        user, roadmap, topic_title=topic_name, module_title=mod_name,
        activity_type="read", status="completed", time_spent_minutes=15,
    )
    summary = record_activity_progress(
        user, roadmap, topic_title=topic_name, module_title=mod_name,
        activity_type="practice", status="completed", time_spent_minutes=25,
    )
    assert summary["completion_percent"] > 0.0
    assert summary["skill_mastery_percent"] == 0.0
    assert summary["time_spent_minutes"] == 40

    # Fail diagnostic quiz (< 70%) via deterministic MCQ grading -> Needs Review + weakness saved!
    questions = [
        {"question": "Q1 semantic HTML", "options": ["a", "b"], "correct_index": 0},
        {"question": "Q2 alt attribute", "options": ["a", "b"], "correct_index": 1},
        {"question": "Q3 form labels", "options": ["a", "b"], "correct_index": 0},
    ]
    fail_res = client.post(
        f"/api/v1/roadmaps/{roadmap.id}/quizzes/submit/",
        {
            "topic_title": topic_name,
            "module_title": mod_name,
            "answers": [1, 0, 1],  # 0/3 = 0%
            "questions": questions,
        },
        format="json",
    )
    assert fail_res.status_code == 200, fail_res.content
    assert fail_res.data["passed"] is False
    assert fail_res.data["needs_review"] is True
    assert fail_res.data["unlock_next"] is False
    assert fail_res.data["summary"]["needs_review_count"] >= 1
    assert fail_res.data["next_recommended_activity"]["status"] == "needs_review"

    user.profile.refresh_from_db()
    assert topic_name in (user.profile.identified_weaknesses or [])

    # Pass diagnostic quiz (3/3 = 100%) -> unlocks & updates SkillMastery
    pass_res = client.post(
        f"/api/v1/roadmaps/{roadmap.id}/quizzes/submit/",
        {
            "topic_title": topic_name,
            "module_title": mod_name,
            "answers": [0, 1, 0],
            "questions": questions,
        },
        format="json",
    )
    assert pass_res.status_code == 200
    assert pass_res.data["passed"] is True
    assert pass_res.data["unlock_next"] is True
    assert AssessmentAttempt.objects.filter(user=user, roadmap=roadmap).count() == 2
    assert SkillMastery.objects.filter(user=user, roadmap=roadmap, attempts_count__gte=2).exists()

    # Activity progress API + Cross-user 404 isolation
    act_res = client.post(
        f"/api/v1/roadmaps/{roadmap.id}/activities/progress/",
        {"topic_title": topic_name, "module_title": mod_name, "activity_type": "project", "status": "completed", "time_spent_minutes": 30},
        format="json",
    )
    assert act_res.status_code == 200
    assert act_res.data["time_spent_minutes"] == 70

    assert client.get(f"/api/v1/roadmaps/{roadmap.id}/mastery/").status_code == 200
    assert other_client.get(f"/api/v1/roadmaps/{roadmap.id}/mastery/").status_code == 404


def test_qwen_agent_runtime_django_tools_and_chat_graph(monkeypatch):
    user, _ = _make_auth_user("qwen_chat_user")
    monkeypatch.setenv("HUNAR_ML_OFFLINE", "1")

    class MockClient:
        def __init__(self):
            self.step = 0

        def chat(self, messages, *, tools=None, temperature=0.25, max_tokens=768):
            self.step += 1
            if self.step == 1:
                return {
                    "text": "",
                    "tool_calls": [
                        {
                            "name": "update_user_profile",
                            "arguments": {"goal": "Data Analyst", "level": "Beginner", "skills": ["Excel"], "daily_minutes": 45},
                        }
                    ],
                }
            return {
                "text": "Profile updated for Data Analyst (45 min/day, Excel recorded).",
                "tool_calls": [],
            }

    out = run_qwen_agent_turn(
        "I want to become a Data Analyst, know Excel, 45 mins/day",
        user=user,
        client=MockClient(),
        allow_live_scrape=False,
    )
    assert len(out["tool_calls"]) == 1
    user.profile.refresh_from_db()
    user.plan_settings.refresh_from_db()
    assert user.profile.goal == "Data Analyst"
    assert "Excel" in user.profile.skills
    assert user.plan_settings.daily_minutes == 45

    # Verify graph.py routes general queries through run_qwen_agent_turn when HUNAR_QWEN_BASE_URL is set
    monkeypatch.setenv("HUNAR_QWEN_BASE_URL", "http://127.0.0.1:59991")
    monkeypatch.setattr(
        "agents.qwen_agent_runtime.run_qwen_agent_turn",
        lambda msg, user=None, **kw: {
            "reply": "A Data Analyst turns raw tables into clear business decisions using SQL and Python.",
            "tool_calls": [],
            "rag_evidence": [{"title": "Data Analysis", "url": "https://en.wikipedia.org/wiki/Data_analysis"}],
        },
    )
    chat_res = run_chat(user, "What does a data analyst do?")
    assert chat_res["answered_by"]["provider"] == "hunar_qwen"
    assert "SQL and Python" in chat_res["reply"]


def test_final_model_py_syntax_and_cli_help():
    model_py = ROOT / "model.py"
    assert model_py.exists()
    source = model_py.read_text(encoding="utf-8")
    ast.parse(source, filename="model.py")

    proc = subprocess.run(
        [sys.executable, str(model_py), "--help"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0
    for cmd in ("train", "upload", "serve", "all"):
        assert cmd in proc.stdout


def test_settings_load_dotenv_respects_existing_env(tmp_path, monkeypatch):
    from config.settings import _load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# Comment line\n"
        "HUNAR_TEST_DOTENV_NEW='hello_world'\n"
        'HUNAR_TEST_DOTENV_EXISTING="from_file"\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("HUNAR_TEST_DOTENV_NEW", raising=False)
    monkeypatch.setenv("HUNAR_TEST_DOTENV_EXISTING", "from_shell")

    _load_dotenv(env_file)

    assert os.environ["HUNAR_TEST_DOTENV_NEW"] == "hello_world"
    assert os.environ["HUNAR_TEST_DOTENV_EXISTING"] == "from_shell"


def test_system_model_status_endpoint(monkeypatch):
    _, client = _make_auth_user("status_user")
    monkeypatch.delenv("HUNAR_QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("HUNAR_LM_SERVER_URL", raising=False)

    res = client.get("/api/v1/system/model-status/")
    assert res.status_code == 200
    assert res.data["configured"] is False
    assert res.data["reachable"] is False
    assert res.data["mode"] == "fallback"
    assert "active_engine" in res.data
    assert "model" in res.data
    assert res.data["rag"]["dataset_samples"] >= 4000
    assert res.data["rag"]["verified_roadmaps"] >= 50


def test_qwen_client_does_not_retry_completion_on_http_500(monkeypatch):
    import io
    import urllib.error
    from hunar_lm.serve.qwen_client import HunarQwenClient, QwenUnavailable

    seen_urls = []

    def fake_urlopen(req, timeout=30):
        seen_urls.append(req.full_url)
        raise urllib.error.HTTPError(
            req.full_url,
            500,
            "Internal Server Error",
            hdrs=None,
            fp=io.BytesIO(b'{"error":"cuda"}'),
        )

    monkeypatch.setattr("hunar_lm.serve.qwen_client.urllib.request.urlopen", fake_urlopen)
    client = HunarQwenClient("http://127.0.0.1:59990", timeout=5)
    with pytest.raises(QwenUnavailable):
        client.chat([{"role": "user", "content": "hi"}])
    assert len(seen_urls) == 1
    assert seen_urls[0].endswith("/v1/chat/completions")


def test_generator_runs_micro_classifiers_locally_when_qwen_configured(monkeypatch):
    from hunar_ml.generator import PROVIDER_ID, generate_with_source

    monkeypatch.setenv("HUNAR_QWEN_BASE_URL", "http://127.0.0.1:59990")
    called = []
    monkeypatch.setattr("hunar_ml.generator.qwen_reply", lambda *a, **kw: called.append(a) or "bad")

    txt1, prov1, _, _ = generate_with_source("Message: \"hello\"", system="You are an intent classifier. Classify this chat message.")
    assert txt1
    assert prov1 == PROVIDER_ID

    txt2, prov2, _, _ = generate_with_source('Current user message: hello\n{"profile_updates": {}}', system="Chat Brain analyzer")
    assert "profile_updates" in txt2
    assert prov2 == PROVIDER_ID
    assert called == []


def test_qwen_agent_runtime_forwards_history_turns():
    captured_msgs = []

    class HistorySpyClient:
        def chat(self, messages, *, tools=None, temperature=0.25, max_tokens=768):
            captured_msgs.extend(messages)
            return {"text": "Follow-up answered cleanly.", "tool_calls": [], "raw": "", "usage": {}}

    out = run_qwen_agent_turn(
        "And how long will Phase 2 take?",
        history=[
            {"role": "user", "content": "Build an ML roadmap"},
            {"role": "assistant", "content": "Sure, 4 phases prepared."},
        ],
        client=HistorySpyClient(),
        allow_live_scrape=False,
    )
    assert out["reply"] == "Follow-up answered cleanly."
    roles_contents = [(m["role"], m["content"]) for m in captured_msgs]
    assert ("user", "Build an ML roadmap") in roles_contents
    assert ("assistant", "Sure, 4 phases prepared.") in roles_contents


def test_serving_code_has_gpu_lock_and_json_error_handler():
    model_src = (ROOT / "model.py").read_text(encoding="utf-8")
    ast.parse(model_src, filename="model.py")
    assert "gpu_lock" in model_src
    assert "JSONResponse" in model_src

    colab_nb = json.loads((ROOT / "mode-collab.ipynb").read_text(encoding="utf-8"))
    colab_cell11 = "".join(colab_nb["cells"][-1]["source"])
    ast.parse(colab_cell11, filename="mode-collab.ipynb_cell_11")
    assert "_GPU_LOCK" in colab_cell11
    assert "JSONResponse" in colab_cell11

    kaggle_nb = json.loads((ROOT / "model.ipynb").read_text(encoding="utf-8"))
    kaggle_cell11 = "".join(kaggle_nb["cells"][-1]["source"])
    ast.parse(kaggle_cell11, filename="model.ipynb_cell_11")
    assert "run_standalone_hf_demo" in kaggle_cell11


def test_clean_model_text_preserves_code_newlines_and_verified_parenthesized_urls():
    from tools.postprocess import clean_model_text

    sample = (
        "Intro line:\n\n"
        "See Docs (https://docs.python.org/3/) and [Scikit](https://scikit-learn.org/stable/) "
        "and skip fake (https://evil.example.com/bad) and [FakeLink](https://bad.example.com/nope).\n\n"
        "```python\n"
        "def add(a, b):\n"
        "    return a + b\n"
        "```"
    )
    cleaned = clean_model_text(
        sample,
        {"urls": ["https://docs.python.org/3/", "https://scikit-learn.org/stable/"]},
    )
    assert "https://docs.python.org/3/" in cleaned
    assert "[Scikit](https://scikit-learn.org/stable/)" in cleaned
    assert "https://evil.example.com/bad" not in cleaned
    assert "https://bad.example.com/nope" not in cleaned
    assert "FakeLink" in cleaned
    assert "()" not in cleaned
    assert "def add(a, b):\n    return a + b" in cleaned


def test_qwen_chat_preserves_json_urls_when_verified_is_none(monkeypatch):
    from hunar_ml.llama_client import qwen_chat

    monkeypatch.setenv("HUNAR_QWEN_BASE_URL", "http://127.0.0.1:59995")
    json_payload = '{"phases": [{"id": "p1", "resource_urls": ["https://docs.python.org/3/"]}]}'

    class DummyClient:
        def __init__(self, *a, **kw):
            pass

        def chat(self, messages, *, tools=None, temperature=0.25, max_tokens=768):
            return {"text": json_payload, "tool_calls": []}

    monkeypatch.setattr("hunar_lm.serve.qwen_client.HunarQwenClient", DummyClient)
    res = qwen_chat([{"role": "user", "content": "build"}], verified=None)
    assert res is not None
    parsed = json.loads(res["text"])
    assert parsed["phases"][0]["resource_urls"] == ["https://docs.python.org/3/"]


def test_needs_agent_tools_routing_accuracy():
    from agents.qwen_agent_runtime import _is_roman_urdu, _needs_agent_tools

    assert _needs_agent_tools("Write a short Python snippet to split a dataset using scikit-learn") is False
    assert _needs_agent_tools("What is the difference between overfitting and underfitting?") is False
    assert _needs_agent_tools("Assalam o alaikum! Mujhe backend developer banna hai, meri Python achi hai.") is False
    assert _is_roman_urdu("Assalam o alaikum! Mujhe backend developer banna hai, meri Python achi hai.") is True

    assert _needs_agent_tools("Yar mera Probability quiz 52% aaya hai, kya main aglay module pe ja sakta hun?") is True
    assert _needs_agent_tools("Build my ML Engineer roadmap for 84 days") is True
    assert _needs_agent_tools("Update my daily study time to 90 minutes") is True
    assert _needs_agent_tools("Give me the official URL for NASA exam") is True


def test_qwen_client_retries_once_on_transient_urlerror(monkeypatch):
    import io
    import urllib.error
    from hunar_lm.serve.qwen_client import HunarQwenClient

    attempts = {"count": 0}

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "Tunnel recovered cleanly!"}}],
                "usage": {},
            }).encode("utf-8")

    def fake_urlopen(req, timeout=30):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise urllib.error.URLError("The handshake operation timed out")
        return FakeResp()

    monkeypatch.setattr("hunar_lm.serve.qwen_client.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("hunar_lm.serve.qwen_client.time.sleep", lambda *_a: None)

    client = HunarQwenClient("http://127.0.0.1:59994", timeout=10)
    out = client.chat([{"role": "user", "content": "hello"}])
    assert attempts["count"] == 2
    assert out["text"] == "Tunnel recovered cleanly!"


def test_schedule_math_deterministic_english_and_roman_urdu(monkeypatch):
    from hunar_lm.serve.qwen_client import QwenUnavailable
    from hunar_ml.llama_client import clear_qwen_health_cache

    monkeypatch.delenv("HUNAR_QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("HUNAR_LM_SERVER_URL", raising=False)
    clear_qwen_health_cache()

    with pytest.raises(QwenUnavailable):
        run_qwen_agent_turn(
            "And how many hours per week would that take?",
            user_profile={"goal": "Frontend Developer", "level": "Beginner", "skills": [], "daily_minutes": 60},
            allow_live_scrape=False,
        )

    class ScheduleSpyClient:
        def __init__(self):
            self.calls = []

        def chat(self, messages, *, tools=None, temperature=0.2, max_tokens=600):
            self.calls.append({"messages": messages, "tools": tools, "max_tokens": max_tokens})
            return {
                "text": "Model answer using the verified schedule numbers.",
                "tool_calls": [],
            }

    spy = ScheduleSpyClient()
    out_en = run_qwen_agent_turn(
        "And how many hours per week would that take?",
        history=[
            {"role": "user", "content": "I want a Frontend Developer roadmap in 84 days."},
            {"role": "assistant", "content": "Your 84-day roadmap at 60 minutes per day covers 4 phases."},
        ],
        user_profile={"goal": "Frontend Developer", "level": "Beginner", "skills": [], "daily_minutes": 60},
        client=spy,
        allow_live_scrape=False,
    )
    assert out_en["tool_calls"] == []
    assert out_en["reply"] == "Model answer using the verified schedule numbers."
    sys_en = spy.calls[-1]["messages"][0]["content"]
    assert "weekly_hours=7 hours/week" in sys_en
    assert "total_hours=84 hours" in sys_en

    out_ur = run_qwen_agent_turn(
        "Hafte mein kitne ghante lagayenge agar 90 minutes per day aur 60 days ka plan ho?",
        user_profile={"goal": "ML Engineer", "level": "Beginner", "skills": [], "daily_minutes": 90},
        client=spy,
        allow_live_scrape=False,
    )
    sys_ur = spy.calls[-1]["messages"][0]["content"]
    assert "weekly_hours=10.5 hours/week" in sys_ur
    assert "total_hours=90 hours" in sys_ur
    assert out_ur["reply"] == "Model answer using the verified schedule numbers."


def test_direct_mentor_code_request_auto_completes_missing_code_fence():
    class MissingFenceClient:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, *, tools=None, temperature=0.2, max_tokens=600):
            self.calls += 1
            if self.calls == 1:
                return {"text": "We use train_test_split with stratify=y. Here is how you do it:", "tool_calls": []}
            return {
                "text": "```python\nfrom sklearn.model_selection import train_test_split\nX_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, stratify=y)\n```",
                "tool_calls": [],
            }

    spy = MissingFenceClient()
    out = run_qwen_agent_turn(
        "Write a short Python snippet to split a dataset using scikit-learn",
        client=spy,
        allow_live_scrape=False,
        force_direct_mentor=True,
    )
    assert spy.calls == 2
    assert "```python" in out["reply"]
    assert "stratify=y" in out["reply"]


def test_clip_clean_and_roman_urdu_polish():
    from agents.qwen_agent_runtime import _polish_roman_urdu
    from agents.qwen_roadmap_builder import _clip_clean

    raw_rag = "Supervised learning [ 1 ] maps inputs to labels using example input-output pairs in structured training data."
    clipped = _clip_clean(raw_rag, max_chars=75)
    assert "[ 1 ]" not in clipped
    assert not clipped.endswith("outpu")
    assert len(clipped) <= 75

    polished = _polish_roman_urdu(
        "Pareshan na ho raha hai—52% score mein mastery barabar 70% se kam nahi rakhe."
    )
    assert "Pareshan na hon" in polished
    assert "kam az kam 70% score zaroori hai" in polished


def test_intent_classifier_does_not_hijack_coding_math_or_urdu_coaching():
    from hunar_ml.intent import classify_chat_brain, classify_intent

    assert classify_intent(
        "Write a short Python snippet to split a dataset into train and test sets using scikit-learn and explain why we stratify."
    ) == "GENERAL"
    brain_code = classify_chat_brain(
        "Write a short Python snippet to split a dataset into train and test sets using scikit-learn and explain why we stratify."
    )
    assert brain_code["intent"] == "GENERAL"
    assert brain_code["profile_updates"]["goal"] == ""

    assert classify_intent("If I study 60 minutes per day for 84 days, how many hours per week and total hours is that?") == "GENERAL"
    assert classify_intent("Yar mera Probability quiz 52% aaya hai, kya main aglay module pe ja sakta hun?") == "GENERAL"
    assert classify_intent("Give me the exact 2026 official exam registration URL for NASA Deep Space Pilot License.") == "GENERAL"

    assert classify_intent("Build my ML Engineer roadmap for 84 days") == "ROADMAP"
    assert classify_intent("I want to become a Backend Developer") == "ROADMAP"


def test_v2_dataset_has_general_mentor_slice_and_no_generic_mcq_fillers():
    stats = json.loads((ROOT / "hunar_lm" / "data" / "dataset_stats.json").read_text(encoding="utf-8"))
    assert stats["total_samples"] >= 4000
    assert stats["validation"]["error_count"] == 0
    assert stats["task_counts"]["general_mentor_coding"] >= 400

    train_txt = (ROOT / "hunar_lm" / "data" / "qwen_sft_train.jsonl").read_text(encoding="utf-8")
    assert "Replacing all version control tools" not in train_txt
    assert "Skipping software testing completely" not in train_txt


def test_casual_greetings_english_and_roman_urdu_never_hijack_or_attach_random_sources(monkeypatch):
    from agents.conversation import set_conversation_state
    from agents.supervisor import classify_intent as supervisor_classify_intent
    from hunar_ml.intent import classify_intent
    from hunar_ml.llama_client import clear_qwen_health_cache
    from roadmaps.models import PendingRoadmapRequest

    for greeting in (
        "hi how are you",
        "hi, how are you?",
        "hello there how are you doing",
        "salam ap kesy ho",
        "aoa bhai kya haal hai",
        "how are you",
        "ap kesy ho",
        "shukriya",
    ):
        assert classify_intent(greeting) == "GENERAL"
        assert supervisor_classify_intent(greeting) == "GENERAL"
    assert supervisor_classify_intent(
        "Write a short Python snippet to split a dataset into train and test sets using scikit-learn and explain why we stratify."
    ) == "GENERAL"

    class GreetingSpyClient:
        def __init__(self):
            self.calls = []

        def chat(self, messages, *, tools=None, temperature=0.15, max_tokens=110):
            self.calls.append({"messages": messages, "tools": tools, "max_tokens": max_tokens})
            user_txt = messages[-1]["content"].lower()
            if "salam" in user_txt or "kesy" in user_txt:
                return {"text": "Wa alaikum assalam! Main bilkul theek hoon, shukriya.", "tool_calls": []}
            return {"text": "Hello! I'm doing great, how can I help with your learning today?", "tool_calls": []}

    spy = GreetingSpyClient()
    out_en = run_qwen_agent_turn(
        "hi how are you",
        user_profile={"goal": "AI Engineer", "level": "Beginner", "skills": [], "daily_minutes": 60},
        client=spy,
        allow_live_scrape=False,
    )
    assert out_en["tool_calls"] == []
    assert out_en["rag_evidence"] == []
    assert out_en["verified_urls"] == []
    assert spy.calls[-1]["tools"] is None
    assert spy.calls[-1]["max_tokens"] <= 120

    out_ur = run_qwen_agent_turn(
        "salam ap kesy ho",
        user_profile={"goal": "AI Engineer", "level": "Beginner", "skills": [], "daily_minutes": 60},
        client=spy,
        allow_live_scrape=False,
    )
    assert out_ur["tool_calls"] == []
    assert out_ur["rag_evidence"] == []
    assert out_ur["verified_urls"] == []
    assert "alhamdulillah" in out_ur["reply"].lower() or "wa alaikum assalam" in out_ur["reply"].lower()

    # Full run_chat anti-hijack + strict offline check even with sticky roadmap state
    user, _api = _make_auth_user("no_hijack_user")
    PendingRoadmapRequest.objects.create(
        user=user, goal="AI Engineer", duration_days=84, daily_minutes=60, awaiting="mode",
    )
    set_conversation_state(user, active_agent="roadmap", awaiting="roadmap_mode")

    clear_qwen_health_cache()
    monkeypatch.setenv("HUNAR_QWEN_BASE_URL", "http://127.0.0.1:59999")
    for msg in ("hi how are you", "ap kesy ho", "What is gradient descent?"):
        res = run_chat(user, msg)
        assert res["intent"] == "GENERAL"
        assert res["reply"] == "Hunar is offline... Try Later"
        assert res["offline"] is True
        assert res["answered_by"] is None
        assert res["sources"] == []
        assert res["options"] is None
        assert "Industry Standard" not in res["reply"]
        assert "From Hunar's local evidence" not in res["reply"]

    # Also strict offline reply when HUNAR_QWEN_BASE_URL is completely unset
    monkeypatch.delenv("HUNAR_QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("HUNAR_LM_SERVER_URL", raising=False)
    unset_res = run_chat(user, "hi how are you")
    assert unset_res["intent"] == "GENERAL"
    assert unset_res["reply"] == "Hunar is offline... Try Later"
    assert unset_res["offline"] is True
    assert unset_res["answered_by"] is None
    assert unset_res["sources"] == []

    # Explicit setup choice still advances pending roadmap setup normally
    mode_res = run_chat(user, "Industry Standard")
    assert mode_res["intent"] == "ROADMAP"


def test_parallel_rag_and_relevance_filter(monkeypatch):
    from hunar_ml.rag import filter_relevant_evidence, retrieve_with_live_web

    hits = [
        {"id": "1", "title": "CSS styling basics", "snippet": "CSS selectors and grid layout", "track": "frontend_developer", "source_name": "MDN", "url": "https://developer.mozilla.org/css"},
        {"id": "2", "title": "Django Models & Migrations", "snippet": "ORM models and schema migrations in Django", "track": "backend_developer", "source_name": "Django Docs", "url": "https://docs.djangoproject.com/models"},
    ]
    assert filter_relevant_evidence("how are you", hits) == []
    assert filter_relevant_evidence("ap kesy ho", hits) == []
    django_hits = filter_relevant_evidence("Django models migrations", hits)
    assert len(django_hits) == 1
    assert django_hits[0]["title"] == "Django Models & Migrations"

    # Parallel retrieve_with_live_web blends live scraper hits cleanly
    monkeypatch.delenv("HUNAR_ML_OFFLINE", raising=False)
    monkeypatch.setattr(
        "hunar_ml.live_scraper.live_scrape_goal_resources",
        lambda q, max_results=2: [
            {
                "id": "live_1",
                "title": "Live Django Official Docs",
                "url": "https://docs.djangoproject.com/en/stable/",
                "snippet": "Fresh Django official documentation guide.",
                "source_name": "Live Web",
            }
        ],
    )
    merged = retrieve_with_live_web("Django models", top_k=4, allow_live_scrape=True, live_timeout=3.0)
    assert any(item.get("source_name") == "Live Web" for item in merged)


def test_top100_kb_and_english_qwen3_dataset_scale():
    kb = json.loads((ROOT / "hunar_lm" / "data" / "verified_kb_v3.json").read_text(encoding="utf-8"))
    assert kb["roadmap_count"] == 100
    categories = {r.get("category") for r in kb["roadmaps"]}
    assert categories >= {"Tech & Programming", "Management & Business", "Marketing & Sales", "Communication & Soft Skills", "Design & Creative"}

    py_rm = next(r for r in kb["roadmaps"] if r["id"] == "python_developer")
    assert len(py_rm["phases"]) == 5
    py_text = json.dumps(py_rm)
    for term in ("snake_case", "mutability", "Dictionaries and sets", "Functions and scope", "Object-Oriented Programming", "Django", "NumPy"):
        assert term in py_text

    stats = json.loads((ROOT / "hunar_lm" / "data" / "dataset_stats.json").read_text(encoding="utf-8"))
    assert stats["total_samples"] >= 4000
    assert stats["language_counts"]["en"] >= 4000
    assert stats["language_counts"].get("ur_rom", 0) == 0
    assert stats["unique_tracks"] >= 100
    assert stats["validation"]["error_count"] == 0
    assert stats["leakage_check"]["passed"] is True
