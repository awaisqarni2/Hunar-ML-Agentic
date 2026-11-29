"""Regression tests for the 3-Agent Hunar AI upgrade:
1. Chat Brain (sentiment, live-info detection, navigation action buttons).
2. Roadmap Brief composition & 3-way confirmation (OK build / No / Add as separate roadmap).
3. Roadmap-level extras (goal video, courses, best practices, mistakes, interview prep)
   & external URL/text-to-roadmap conversion.
4. Multi-roadmap parallel daily task assignment & carry-over 'swap' + coach nudges.
"""
from datetime import date, timedelta

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from agents._models import active_roadmap, active_roadmaps
from agents.chat_brain import (
    analyze_message,
    build_chat_actions,
    compose_roadmap_brief,
    detect_sentiment_offline,
    looks_like_roadmap_conversion,
)
from agents.graph import run_chat
from agents.roadmap import convert_external_to_roadmap
from agents.roadmap_engine import build_roadmap
from agents.tools import update_user_profile_from_intake
from agents.tracker import handle_tasks_progress
from profiles.models import PlanSettings, Profile
from roadmaps.models import PendingRoadmapRequest, Roadmap
from tasks.models import DailyTask
from tasks.services import assign_tasks

User = get_user_model()


def _authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user, token={"unlocked": True})
    return client


@pytest.mark.django_db
def test_chat_brain_sentiment_and_actions_offline():
    user = User.objects.create_user(username="brain_u1", password="pw")
    assert detect_sentiment_offline("I am overwhelmed and worried I am too late") == "anxious"
    assert detect_sentiment_offline("I am stuck and frustrated with CSS") == "frustrated"
    assert detect_sentiment_offline("I am confused which field to pick") == "confused"
    assert detect_sentiment_offline("I am excited and ready to learn") == "motivated"

    brain = analyze_message(user, "What are the latest 2026 AI Engineer salary trends?")
    assert brain["needs_live_info"] is True

    # Build a roadmap so action buttons appear for view requests
    rm = build_roadmap(user, goal="Frontend Developer", days=28)
    actions_rm = build_chat_actions(user, "ROADMAP", "show my roadmap")
    assert any(a["route"] == "/roadmap" for a in actions_rm)

    actions_today = build_chat_actions(user, "TASKS", "what should I do today?")
    assert any(a["route"] == "/today" for a in actions_today)

    # POST /chat/ returns actions in payload
    res = run_chat(user, "show my roadmap")
    assert res["intent"] == "ROADMAP"
    assert any(a["route"] == "/roadmap" for a in (res.get("actions") or []))
    assert rm.title in res["reply"]


@pytest.mark.django_db
def test_roadmap_brief_and_extras_populated_on_build():
    user = User.objects.create_user(username="brief_u1", password="pw")
    update_user_profile_from_intake(
        user.id,
        goal="AI Engineer",
        skills=["Python", "SQL"],
        daily_minutes=90,
        level="Intermediate",
        about="CS graduate aiming for applied LLM roles",
    )
    profile = Profile.objects.get(user=user)
    assert "applied LLM roles" in profile.about

    brief = compose_roadmap_brief(
        user, "AI Engineer", 84, 90, custom_notes="Focus on RAG and agents"
    )
    assert "Target Goal: AI Engineer" in brief
    assert "90 min/day" in brief
    assert "CS graduate aiming for applied LLM roles" in brief
    assert "Focus on RAG and agents" in brief

    rm = build_roadmap(user, goal="AI Engineer", days=56, brief=brief)
    extras = rm.extras or {}
    assert extras.get("goal_video", {}).get("url")
    assert len(extras.get("courses") or []) >= 2
    assert len(extras.get("best_practices") or []) >= 2
    assert len(extras.get("mistakes_to_avoid") or []) >= 2
    assert len(extras.get("interview_prep") or []) >= 2
    assert "Focus on RAG and agents" in extras.get("brief", "")


@pytest.mark.django_db
def test_parallel_separate_roadmap_confirmation_and_multi_track_tasks():
    user = User.objects.create_user(username="multi_u1", password="pw")
    PlanSettings.objects.update_or_create(
        user=user, defaults={"daily_minutes": 120, "daily_minutes_explicit": True}
    )
    rm1 = build_roadmap(user, goal="AI Engineer", days=42)
    assert rm1.is_primary is True

    # Simulate pending confirmation for a second roadmap
    PendingRoadmapRequest.objects.update_or_create(
        user=user,
        defaults={
            "goal": "Frontend Developer",
            "duration_days": 42,
            "daily_minutes": 120,
            "build_mode": "standard",
            "awaiting": "",
        },
    )
    res = run_chat(user, "Add as separate roadmap")
    assert res["roadmap"] is not None
    assert "parallel" in res["reply"].lower()

    actives = active_roadmaps(user)
    assert len(actives) == 2
    assert actives[0].id == rm1.id  # primary remains first
    assert active_roadmap(user).id == rm1.id
    assert actives[1].is_primary is False

    # Assign tasks across both active tracks
    count = assign_tasks(user, days_ahead=7)
    assert count > 0
    assigned_rm_ids = set(
        DailyTask.objects.filter(user=user, status="Pending")
        .values_list("milestone__roadmap_id", flat=True)
    )
    assert rm1.id in assigned_rm_ids
    assert actives[1].id in assigned_rm_ids


@pytest.mark.django_db
def test_convert_external_outline_into_hunar_roadmap():
    user = User.objects.create_user(username="conv_u1", password="pw")
    outline = (
        "Convert this into a roadmap:\n"
        "# Module 1: English Communication — 7 days\n"
        "- Active listening drills (30 min)\n"
        "- Structured STAR storytelling (45 min)\n"
        "# Module 2: Technical Presentation — 7 days\n"
        "- Architecture whiteboard walk-through (45 min)\n"
        "- Q&A handling under pressure (30 min)\n"
    )
    assert looks_like_roadmap_conversion(outline) is True
    reply, rm = convert_external_to_roadmap(user, outline)
    assert rm is not None
    assert "converted" in reply.lower()
    assert rm.milestones.count() == 2


@pytest.mark.django_db
def test_carryover_swap_and_coach_nudge():
    user = User.objects.create_user(username="swap_u1", password="pw")
    today = date.today()
    yesterday = today - timedelta(days=1)

    past = DailyTask.objects.create(
        user=user, title="Backpropagation Lab", date=yesterday, minutes=45, status="Pending"
    )
    today_t = DailyTask.objects.create(
        user=user, title="Attention Mechanism", date=today, minutes=45, status="Pending"
    )
    # Coach nudge mentions overdue task
    reply = handle_tasks_progress(user, "what should I do today?", "TASKS")
    assert "overdue" in reply.lower()

    # Swap overdue task into today -> moves today_t to next working day
    client = _authed_client(user)
    resp = client.post(f"/api/v1/tasks/{past.id}/carryover/", {"action": "swap"}, format="json")
    assert resp.status_code == 201
    assert resp.data["moved_today_count"] == 1

    past.refresh_from_db()
    today_t.refresh_from_db()
    assert past.status == DailyTask.Status.DISMISSED
    assert today_t.date > today
    assert DailyTask.objects.filter(
        user=user, title="Backpropagation Lab", date=today, status="Pending"
    ).exists()
