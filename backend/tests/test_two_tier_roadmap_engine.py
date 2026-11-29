"""Tests for the Two-Tier Multi-Agent Roadmap Engine (Phases 1-4).

Covers:
  1. Request Router canonical role slug normalization.
  2. Tier 1 Cold-Start Auto-Seeding + Prompt A strict JSON schema validation.
  3. Tier 1 30-Day TTL Freshness Gate (cache hit = zero web search / zero LLM;
     stale > 30 days flagged via GET /api/v1/admin/roadmaps/stale/).
  4. Admin One-Click Refresh (increments version, resets last_updated).
  5. Tier 2 Delta Personalization (Prune mastered skills -> skipped, Inject
     remedial_* sub-nodes for identified_weaknesses, Pacing from weekly_hours,
     ZERO web searches).
  6. Progress State Machine (score 0-100 check, progress_percentage update,
     automatic downstream locked -> unlocked transition).
"""
from datetime import timedelta
import json

import pytest
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from agents.core_roadmap_agent import (
    get_or_create_core_roadmap,
    normalize_role_slug,
    refresh_core_roadmap,
    validate_core_roadmap_json,
)
from agents.delta_personalization import (
    create_or_update_user_personalized_roadmap,
    update_node_progress,
    validate_personalized_roadmap_json,
)
from profiles.models import Profile
from roadmaps.models import CoreRoadmap, RoadmapProgressLog, UserPersonalizedRoadmap

pytestmark = pytest.mark.django_db


def _make_user(username, *, is_admin=False):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@hunar.local",
        password="password123",
        role="Admin" if is_admin else "User",
        pin_hash=make_password("123456"),
        is_staff=is_admin,
        is_superuser=is_admin,
    )
    Profile.objects.get_or_create(user=user)
    return user


def _auth_client(username):
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": "password123"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return client


def _sample_core_payload(slug="full-stack-developer", title="Full-Stack Developer"):
    return {
        "role_slug": slug,
        "role_title": title,
        "market_summary": "High demand for TypeScript, React, Node.js, and PostgreSQL.",
        "phases": [
            {
                "phase_id": "phase_1",
                "phase_name": "Frontend & Web Foundations",
                "order": 1,
                "estimated_weeks": 3,
                "nodes": [
                    {
                        "node_id": "html-css-basics",
                        "title": "HTML & CSS Layouts",
                        "description": "Semantic HTML, Flexbox, and Grid.",
                        "priority": "critical",
                        "estimated_hours": 10,
                        "key_topics": ["HTML", "CSS", "Flexbox"],
                        "recommended_resources": [
                            {"resource_name": "MDN Web Docs", "resource_type": "documentation"}
                        ],
                    },
                    {
                        "node_id": "react-core",
                        "title": "React Components & State",
                        "description": "Hooks, state management, and routing.",
                        "priority": "critical",
                        "estimated_hours": 20,
                        "key_topics": ["React", "Hooks", "State"],
                        "recommended_resources": [
                            {"resource_name": "React Official Docs", "resource_type": "documentation"}
                        ],
                    },
                ],
            },
            {
                "phase_id": "phase_2",
                "phase_name": "Backend APIs & Databases",
                "order": 2,
                "estimated_weeks": 4,
                "nodes": [
                    {
                        "node_id": "postgres-sql",
                        "title": "PostgreSQL & Indexing",
                        "description": "Relational design, SQL joins, and indexing.",
                        "priority": "important",
                        "estimated_hours": 15,
                        "key_topics": ["PostgreSQL", "SQL", "Indexes"],
                        "recommended_resources": [
                            {"resource_name": "PostgreSQL Docs", "resource_type": "documentation"}
                        ],
                    },
                ],
            },
        ],
    }


def test_request_router_normalizes_aliases():
    assert normalize_role_slug("Full-Stack Dev") == ("full-stack-developer", "Full-Stack Developer")
    assert normalize_role_slug("MERN Developer") == ("full-stack-developer", "Full-Stack Developer")
    assert normalize_role_slug("AI Engineer roadmap") == ("ai-engineer", "AI Engineer")


def test_prompt_a_schema_validation():
    ok, errors, cleaned = validate_core_roadmap_json(_sample_core_payload())
    assert ok, errors
    assert cleaned["role_slug"] == "full-stack-developer"

    bad = _sample_core_payload()
    bad["phases"][0]["nodes"][0]["priority"] = "super_high"
    ok2, errors2, _ = validate_core_roadmap_json(bad)
    assert not ok2
    assert any("priority" in e for e in errors2)


def test_tier1_cold_start_and_cache_hit_skips_search(monkeypatch):
    search_calls = []

    def fake_search(title):
        search_calls.append(title)
        return "Current stack: React, Postgres", [{"kind": "tavily", "status": "used"}]

    def fake_llm(prompt, system=None, role="general"):
        return json.dumps(_sample_core_payload()), "gemini", "gemini-4-neon", "Gemini"

    monkeypatch.setattr("agents.core_roadmap_agent._collect_search_context", fake_search)
    monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_llm)

    # 1) Cold Start -> searches once, persists CoreRoadmap v1.
    core, meta = get_or_create_core_roadmap("MERN Developer")
    assert meta["cache"] == "cold_start"
    assert meta["searched"] is True
    assert core.role_slug == "full-stack-developer"
    assert core.version == 1
    assert len(search_calls) == 1

    # 2) Cache Hit & Fresh -> ZERO searches, ZERO LLM calls.
    monkeypatch.setattr(
        "agents.llm.ask_llm_with_source",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM must not be called on fresh cache hit")),
    )
    core2, meta2 = get_or_create_core_roadmap("Full-Stack Dev")
    assert core2.id == core.id
    assert meta2["cache"] == "hit"
    assert meta2["searched"] is False
    assert len(search_calls) == 1


def test_ttl_staleness_and_admin_one_click_refresh(monkeypatch):
    _make_user("admin_tier", is_admin=True)
    core = CoreRoadmap.objects.create(
        role_slug="ai-engineer",
        role_title="AI Engineer",
        roadmap_data=_sample_core_payload("ai-engineer", "AI Engineer"),
        version=1,
        last_updated=timezone.now() - timedelta(days=35),
    )
    assert core.is_stale is True

    client = _auth_client("admin_tier")
    stale_resp = client.get("/api/v1/admin/roadmaps/stale/")
    assert stale_resp.status_code == 200
    assert stale_resp.data["count"] == 1
    assert stale_resp.data["stale_roadmaps"][0]["role_slug"] == "ai-engineer"
    assert stale_resp.data["stale_roadmaps"][0]["is_stale"] is True

    monkeypatch.setattr(
        "agents.core_roadmap_agent._collect_search_context",
        lambda title: ("2026 AI stack", [{"kind": "tavily", "status": "used"}]),
    )
    monkeypatch.setattr(
        "agents.llm.ask_llm_with_source",
        lambda *a, **k: (json.dumps(_sample_core_payload("ai-engineer", "AI Engineer")), "gemini", "gemini-4-neon", "Gemini"),
    )

    refresh_resp = client.post("/api/v1/admin/roadmaps/core/ai-engineer/refresh/", {}, format="json")
    assert refresh_resp.status_code == 200, refresh_resp.content
    core.refresh_from_db()
    assert core.version == 2
    assert core.is_stale is False


def test_tier2_delta_personalization_and_progress_state_machine():
    user = _make_user("learner_delta")
    profile = Profile.objects.get(user=user)
    profile.skills = ["HTML", "CSS"]
    profile.identified_weaknesses = ["SQL Indexing"]
    profile.weekly_hours = 10
    profile.save()

    CoreRoadmap.objects.create(
        role_slug="full-stack-developer",
        role_title="Full-Stack Developer",
        roadmap_data=_sample_core_payload(),
        version=1,
        last_updated=timezone.now(),
    )

    # Run Tier 2 delta personalization (zero web search).
    user_rm, meta = create_or_update_user_personalized_roadmap(
        user, "Full-Stack Developer", use_llm=False
    )
    assert meta["cache"] == "hit"
    assert meta["searched"] is False

    ok, errors, _ = validate_personalized_roadmap_json(user_rm.personalized_data)
    assert ok, errors

    all_nodes = [
        n
        for p in user_rm.personalized_data["personalized_phases"]
        for n in p["nodes"]
    ]
    by_id = {n["node_id"]: n for n in all_nodes}

    # Prune: HTML/CSS mastered -> skipped with exact spec reason.
    assert by_id["html-css-basics"]["status"] == "skipped"
    assert by_id["html-css-basics"]["reason"] == "Mastered via profile assessment"

    # Remediation: SQL Indexing injected with remedial_ prefix.
    remedial_nodes = [n for n in all_nodes if n["is_remedial"]]
    assert len(remedial_nodes) == 1
    assert remedial_nodes[0]["node_id"].startswith("remedial_")

    # First active node is unlocked, downstream nodes start locked.
    assert by_id["react-core"]["status"] == "unlocked"
    assert by_id["postgres-sql"]["status"] == "locked"

    # Progress State Machine: completing react-core unlocks the next locked node!
    updated, unlocked = update_node_progress(user_rm, "react-core", "completed", score=92)
    assert len(unlocked) == 1
    log = RoadmapProgressLog.objects.get(user_roadmap=updated, node_id="react-core")
    assert log.status == "completed"
    assert log.score == 92
    assert log.completed_at is not None
    assert float(updated.progress_percentage) > 0

    # Invalid score (>100) rejected cleanly.
    with pytest.raises(ValueError):
        update_node_progress(updated, "postgres-sql", "completed", score=150)

    # Verify User API round-trip for node progress.
    client = _auth_client("learner_delta")
    get_resp = client.get("/api/v1/roadmaps/personalized/")
    assert get_resp.status_code == 200
    assert get_resp.data["id"] == str(updated.id)

    next_node_id = unlocked[0]
    prog_resp = client.post(
        f"/api/v1/roadmaps/personalized/{updated.id}/nodes/{next_node_id}/progress/",
        {"status": "completed", "score": 88},
        format="json",
    )
    assert prog_resp.status_code == 200, prog_resp.content
    assert prog_resp.data["roadmap"]["progress_percentage"] >= 75.0


def test_admin_dashboard_tavily_key_save_mask_and_test(monkeypatch):
    """Admin can save an encrypted Tavily key via /admin/settings/ and live-test it."""
    from knowledge.tavily import get_tavily_api_key

    _make_user("admin_tavily", is_admin=True)
    client = _auth_client("admin_tavily")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    # Save key via PATCH /admin/settings/
    resp = client.patch(
        "/api/v1/admin/settings/",
        {"tavily_api_key": "  tvly-dev-TestKey1234567890  "},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert resp.data["tavily_configured"] is True
    assert resp.data["tavily_source"] == "dashboard"
    assert resp.data["tavily_masked_key"].startswith("tvly")
    assert "TestKey1234567890" not in str(resp.data)
    assert get_tavily_api_key() == "tvly-dev-TestKey1234567890"

    # Live test endpoint uses the saved key
    monkeypatch.setattr(
        "knowledge.tavily._post_json",
        lambda url, payload, key: (200, {"results": [{"url": "https://roadmap.sh"}]}),
    )
    test_resp = client.post("/api/v1/admin/settings/tavily/test/", {}, format="json")
    assert test_resp.status_code == 200
    assert test_resp.data["status"] == "ok"


def test_multiday_module_produces_distinct_per_day_titles_and_subtopics():
    """Each day of a multi-day module gets a distinct title and subtopic slice."""
    from datetime import date, timedelta
    from roadmaps.models import Milestone, Roadmap
    from roadmaps.serializers import MilestoneSerializer

    user = _make_user("day_split_user")
    rm = Roadmap.objects.create(
        user=user, title="Frontend Roadmap", total_days=14, status="Active"
    )
    today = date.today()
    ms = Milestone.objects.create(
        roadmap=rm,
        title="HTML & CSS",
        order=0,
        start_date=today,
        end_date=today + timedelta(days=6),
        items=[
            {
                "title": "HTML Foundations",
                "description": "Learn semantic HTML, forms, and accessibility.",
                "minutes": 180,
                "subtopics": [
                    "Document Structure & Semantic Tags",
                    "Forms, Inputs & Validation",
                    "Accessibility & ARIA Landmarks",
                ],
                "practice": "Build an accessible signup form.",
            }
        ],
    )
    days = MilestoneSerializer(ms).data["days"]
    study_days = [d for d in days if d.get("topics")]
    assert len(study_days) >= 3
    titles = [d["topics"][0]["title"] for d in study_days[:3]]
    # Every day must have a distinct title (not identical repeats!)
    assert len(set(titles)) == 3, titles
    assert "Document Structure & Semantic Tags" in titles[0]
    assert "Forms, Inputs & Validation" in titles[1]
    assert "Accessibility & ARIA Landmarks" in titles[2]


def test_complex_topic_spans_multiple_days_with_parts_and_zero_missed():
    """When a module has fewer subtopics than days, complex topics get Part 1/N..Part N/N."""
    from datetime import date, timedelta
    from roadmaps.models import Milestone, Roadmap
    from roadmaps.serializers import MilestoneSerializer

    user = _make_user("complex_topic_user")
    rm = Roadmap.objects.create(
        user=user, title="Backend Roadmap", total_days=10, status="Active"
    )
    today = date.today()
    ms = Milestone.objects.create(
        roadmap=rm,
        title="Databases",
        order=0,
        start_date=today,
        end_date=today + timedelta(days=6),
        items=[
            {
                "title": "PostgreSQL Deep Dive",
                "description": "Indexes and query tuning.",
                "minutes": 240,  # 4 days at 60 min/day
                "subtopics": ["B-Tree & GIN Indexes", "Query Planner & EXPLAIN"],
            }
        ],
    )
    days = MilestoneSerializer(ms).data["days"]
    study_days = [d for d in days if d.get("topics")]
    assert len(study_days) == 4
    titles = [d["topics"][0]["title"] for d in study_days]
    assert len(set(titles)) == 4, titles
    joined = " ".join(titles)
    assert "B-Tree & GIN Indexes" in joined
    assert "Query Planner & EXPLAIN" in joined
    assert "Part 1/2" in joined and "Part 2/2" in joined


def test_admin_can_delete_core_and_personalized_roadmaps():
    """Admin can delete any CoreRoadmap (even with linked UserPersonalizedRoadmaps)."""
    _make_user("admin_del", is_admin=True)
    learner = _make_user("learner_del")
    core = CoreRoadmap.objects.create(
        role_slug="devops-engineer",
        role_title="DevOps Engineer",
        roadmap_data=_sample_core_payload("devops-engineer", "DevOps Engineer"),
        version=1,
        last_updated=timezone.now(),
    )
    create_or_update_user_personalized_roadmap(learner, "DevOps Engineer", use_llm=False)

    client = _auth_client("admin_del")
    list_resp = client.get("/api/v1/admin/roadmaps/personalized/")
    assert list_resp.status_code == 200
    assert list_resp.data["total"] == 1

    del_resp = client.delete(f"/api/v1/admin/roadmaps/core/{core.role_slug}/")
    assert del_resp.status_code == 200, del_resp.content
    assert CoreRoadmap.objects.filter(role_slug="devops-engineer").count() == 0
    assert UserPersonalizedRoadmap.objects.count() == 0


def test_topic_explain_endpoint_with_llm_and_tavily(monkeypatch):
    """POST /api/v1/roadmaps/topic/explain/ returns LLM brief + Tavily YouTube/web resources."""
    _make_user("explain_user")
    client = _auth_client("explain_user")

    monkeypatch.setattr("knowledge.tavily.get_tavily_api_key", lambda: "tvly-test-key")
    monkeypatch.setattr(
        "knowledge.tavily._post_json",
        lambda url, payload, key: (
            200,
            {
                "results": [
                    {"title": "React Hooks Full Tutorial", "url": "https://www.youtube.com/watch?v=abc12345678", "content": "Hooks walkthrough"},
                    {"title": "React Docs: Hooks", "url": "https://react.dev/reference/react", "content": "Official React hooks reference."},
                ]
            },
        ),
    )
    monkeypatch.setattr(
        "agents.llm.ask_llm_with_source",
        lambda *a, **k: (
            json.dumps({
                "summary": "React Hooks let function components manage state and side effects cleanly.",
                "key_takeaways": ["useState for local state", "useEffect for syncing external systems"],
                "study_tip": "Build a small counter and data fetcher without class components.",
            }),
            "gemini",
            "gemini-4-hydrogen",
            "Gemini",
        ),
    )

    resp = client.post(
        "/api/v1/roadmaps/topic/explain/",
        {"topic": "React Hooks", "goal": "Frontend Developer", "milestone": "React in depth"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert resp.data["powered_by"]["llm"] is True
    assert resp.data["powered_by"]["tavily"] is True
    assert "React Hooks" in resp.data["summary"]
    assert len(resp.data["youtube_resources"]) == 1
    assert len(resp.data["study_resources"]) == 1


def test_update_user_profile_from_intake_tool():
    """Single intake tool updates Profile skills/weaknesses/weekly_hours and PlanSettings."""
    from agents.tools import update_user_profile_from_intake
    from profiles.models import PlanSettings

    user = _make_user("intake_tool_user")
    update_user_profile_from_intake(
        user.id,
        goal="AI Engineer",
        skills=["Python", "SQL"],
        identified_weaknesses=["Transformers"],
        daily_minutes=90,
        custom_notes="Focus on transformers",
    )
    profile = Profile.objects.get(user=user)
    settings_row = PlanSettings.objects.get(user=user)
    assert profile.goal == "AI Engineer"
    assert "Python" in profile.skills
    assert "Transformers" in profile.identified_weaknesses
    assert settings_row.daily_minutes == 90
    assert settings_row.daily_minutes_explicit is True
    assert profile.weekly_hours >= 9


def test_module_has_youtube_and_interview_resources_and_day_specific_kit():
    """Every module includes YouTube + Interview Prep resources, and each day has
    its own learn_summary, day_video, day_docs, practice_session, and today-specific
    interview questions.
    """
    from datetime import date, timedelta
    from roadmaps.models import Milestone, Roadmap
    from roadmaps.serializers import MilestoneSerializer, _item_resources

    res = _item_resources({"title": "TypeScript Generics", "doc_url": "https://www.typescriptlang.org/docs/"})
    types = [r["type"] for r in res]
    assert "video" in types
    assert any("youtube.com" in r["url"] for r in res)
    assert any("interview" in r["title"].lower() for r in res)

    user = _make_user("day_kit_user")
    rm = Roadmap.objects.create(user=user, title="Frontend Roadmap", total_days=14, status="Active")
    today = date.today()
    ms = Milestone.objects.create(
        roadmap=rm,
        title="React & State",
        order=0,
        start_date=today,
        end_date=today + timedelta(days=5),
        items=[
            {
                "title": "React Hooks",
                "description": "State and effects.",
                "minutes": 120,
                "subtopics": ["useState & Rendering", "useEffect & Cleanup"],
            }
        ],
    )
    study_days = [d for d in MilestoneSerializer(ms).data["days"] if d.get("topics")]
    assert len(study_days) == 2
    assert "useState & Rendering" in study_days[0]["learn_summary"]
    assert "useEffect & Cleanup" in study_days[1]["learn_summary"]
    assert study_days[0]["day_video"]["url"].startswith("https://")
    assert len(study_days[0]["day_docs"]) >= 1
    assert "useState & Rendering" in study_days[0]["interview_questions"][0]
    assert "useEffect & Cleanup" in study_days[1]["interview_questions"][0]


def test_chat_profile_update_and_goal_never_loops_even_when_edited_fields_set():
    """Replays the exact user chat bug:
    - 'i choose 1st field ai' extracts AI Engineer
    - 'i want to update my profile' does not fall through to unclear roadmap prompt
    - 'AI Engineer with 6months' saves goal even if 'goal' was in edited_fields with blank value
    - SUPERVISOR_PROMPT explicitly forbids printing 'Routing to ROADMAP agent...'
    """
    from agents.graph import run_chat
    from agents.profile_intake import extract_profile_fields, handle_profile
    from agents.supervisor import SUPERVISOR_PROMPT

    assert "NEVER write 'Routing to ROADMAP agent" in SUPERVISOR_PROMPT

    assert extract_profile_fields("i choose 1st field ai").get("goal") == "AI Engineer"
    assert extract_profile_fields("AI Engineer with 6months").get("goal") == "AI Engineer"

    user = _make_user("no_loop_user")
    profile = Profile.objects.get(user=user)
    profile.full_name = "Test User"
    profile.level = "Beginner"
    profile.skills = ["HTML", "CSS"]
    profile.goal = ""
    profile.edited_fields = ["goal"]  # previously caused infinite "Got it, saved. What is your career goal?" loop
    profile.save()

    # Step 1: 'i want to update my profile' asks for missing goal (not unclear roadmap)
    r1 = run_chat(user, "i want to update my profile")
    assert "career goal" in r1["reply"].lower()

    # Step 2: 'AI Engineer with 6months' actually saves goal = 'AI Engineer' and completes profile!
    reply2 = handle_profile(user, "AI Engineer with 6months")
    profile.refresh_from_db()
    assert profile.goal == "AI Engineer"
    assert "what is your career goal" not in reply2.lower()
    assert "AI Engineer" in reply2


def test_built_roadmap_every_module_has_detailed_sequential_subtopics_across_days():
    """Every module gets >=4 sequential subtopics and 100% of them appear across its days."""
    from agents.roadmap_engine import build_roadmap
    from roadmaps.serializers import MilestoneSerializer

    user = _make_user("detailed_subtopics_user")
    rm = build_roadmap(user, goal="Frontend Developer", days=84, build_mode="standard")
    first_ms = rm.milestones.order_by("order").first()
    assert first_ms is not None
    for item in first_ms.items:
        assert len(item.get("subtopics") or []) >= 4, item.get("title")

    # Verify every subtopic of item 0 appears in the sequential day plan for item 0.
    item0_subs = first_ms.items[0]["subtopics"]
    days = MilestoneSerializer(first_ms).data["days"]
    day_subs_for_0 = [
        s["title"]
        for d in days
        for t in d.get("topics") or []
        if t.get("index") == 0
        for s in (t.get("subtopics") or [])
    ]
    for expected_sub in item0_subs:
        assert any(expected_sub in ds for ds in day_subs_for_0), (expected_sub, day_subs_for_0)





