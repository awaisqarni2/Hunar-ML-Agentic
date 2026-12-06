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
    assert res.data["rag"]["dataset_samples"] >= 5000
    assert res.data["rag"]["verified_roadmaps"] >= 50
