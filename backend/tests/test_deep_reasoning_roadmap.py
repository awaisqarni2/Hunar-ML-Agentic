"""Tests for Hunar's Async Deep-Reasoning Roadmap Agent + Scheduler + Forecast.

Covers:
1. Scheduler (pure Python): daily budget never exceeded, prerequisite topological
   ordering, oversized task splitting, spaced review days, phase checkpoints,
   zero calendar dates anywhere in output.
2. Forecast (pure Python + DB): ahead / on_track / behind cases, skipped days,
   past-day completion, working-day calendar mapping, floor on zero pace,
   replan (>20% behind).
(Pipeline + Async Worker + SSE + API tests appended in subsequent steps.)
"""
from datetime import date, timedelta
import json
import re

import pytest

from agents.scheduler import schedule_roadmap_days, topological_order_modules
from tasks.forecast import (
    advance_working_days,
    calculate_forecast_metrics,
    plan_day_to_date,
)

_ISO_DATE_RE = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")
_WEEKDAY_RE = re.compile(r"\b(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", re.I)


# ---------------------------------------------------------------------------
# 1. Pure-Python Day Scheduler tests
# ---------------------------------------------------------------------------

class TestDeterministicScheduler:
    def test_topological_order_respects_prerequisites_and_handles_cycles(self):
        mods = [
            {"title": "Deployment", "prerequisites": ["APIs", "Testing"]},
            {"title": "APIs", "prerequisites": ["Python Basics"]},
            {"title": "Testing", "prerequisites": ["Python Basics"]},
            {"title": "Python Basics", "prerequisites": []},
        ]
        ordered = [m["title"] for m in topological_order_modules(mods)]
        assert ordered.index("Python Basics") < ordered.index("APIs")
        assert ordered.index("Python Basics") < ordered.index("Testing")
        assert ordered.index("APIs") < ordered.index("Deployment")
        assert ordered.index("Testing") < ordered.index("Deployment")

        # Cycle breaks gracefully without dropping any module
        cyclic = [
            {"title": "A", "prerequisites": ["B"]},
            {"title": "B", "prerequisites": ["A"]},
        ]
        assert len(topological_order_modules(cyclic)) == 2

    def test_no_day_exceeds_budget_splits_big_tasks_and_inserts_reviews_and_checkpoints(self):
        phases = [
            {
                "phase_number": 1,
                "title": "Foundations",
                "exit_criteria": "Ship CLI tool with tests",
                "modules": [
                    {
                        "title": "Advanced Async",
                        "prerequisites": ["Core Syntax"],
                        "tasks": [
                            {"title": "Event Loop Deep Dive", "est_minutes": 100, "type": "learn"},
                            {"title": "Async Practice", "est_minutes": 50, "type": "practice"},
                        ],
                    },
                    {
                        "title": "Core Syntax",
                        "prerequisites": [],
                        "tasks": [
                            {"title": f"Syntax Topic {i}", "est_minutes": 60, "type": "learn"}
                            for i in range(1, 8)
                        ],
                    },
                ],
            }
        ]
        sched = schedule_roadmap_days(phases, daily_minutes=60, review_every=6)
        assert sched["total_days"] == len(sched["days"])
        assert sched["total_days"] >= 10

        # 1) Never exceeds daily_minutes on any day
        for d in sched["days"]:
            assert d["total_minutes"] <= 60, d
            assert sum(t["est_minutes"] for t in d["tasks"]) == d["total_minutes"]

        # 2) Prerequisite order: Core Syntax days strictly precede Advanced Async days
        core_days = [t["day_index"] for t in sched["tasks"] if t["module_title"] == "Core Syntax"]
        async_days = [t["day_index"] for t in sched["tasks"] if t["module_title"] == "Advanced Async"]
        assert max(core_days) < min(async_days)

        # 3) Oversized 100-min task split into Part 1/2 (60m) and Part 2/2 (40m)
        parts = [t for t in sched["tasks"] if "Event Loop Deep Dive" in t["title"]]
        assert len(parts) == 2
        assert "(Part 1/2)" in parts[0]["title"] and parts[0]["est_minutes"] == 60
        assert "(Part 2/2)" in parts[1]["title"] and parts[1]["est_minutes"] == 40

        # 4) Review day inserted after 6 learning days AND phase checkpoint at phase end
        assert any(d["kind"] == "review" for d in sched["days"])
        assert sched["days"][-1]["kind"] == "checkpoint"

        # 5) ZERO calendar dates, weekdays, or date fields anywhere in output
        blob = json.dumps(sched)
        assert not _ISO_DATE_RE.search(blob), blob
        assert not _WEEKDAY_RE.search(blob), blob
        for d in sched["days"]:
            assert "date" not in d
        assert sched["phase_ranges"][0]["day_range"].startswith("Day 1-")


# ---------------------------------------------------------------------------
# 2. Pure-Python Forecast & Working-Day Calendar tests
# ---------------------------------------------------------------------------

class TestForecastEngine:
    def test_working_day_calendar_mapping_skips_non_working_days(self):
        # 2026-11-23 is Monday; Mon-Fri working days (Sat/Sun off)
        monday = date(2026, 11, 23)
        wd = ["Mon", "Tue", "Wed", "Thu", "Fri"]
        assert plan_day_to_date(monday, 1, wd) == date(2026, 11, 23)
        assert plan_day_to_date(monday, 5, wd) == date(2026, 11, 27)  # Friday
        assert plan_day_to_date(monday, 6, wd) == date(2026, 11, 30)  # skips Sat+Sun -> Mon
        assert advance_working_days(date(2026, 11, 28), 1, wd) == date(2026, 11, 30)

    def test_forecast_ahead_on_track_and_behind(self):
        start = date(2026, 11, 2)  # Monday
        today = date(2026, 11, 16)  # 11 working days elapsed on Mon-Fri
        wd = ["Mon", "Tue", "Wed", "Thu", "Fri"]

        # Ahead: 6 active days at 90 min/day vs 60 planned, 600 min left -> 7 days vs 9 planned
        ahead_history = {today - timedelta(days=i): 90 for i in range(6)}
        f_ahead = calculate_forecast_metrics(
            start_date=start, today=today, total_days=20, daily_minutes=60,
            working_days=wd, remaining_minutes=600, completed_by_day=ahead_history,
            done_tasks_count=10, total_tasks_count=20, streak=6,
        )
        assert f_ahead["status"] == "ahead"
        assert f_ahead["delta_days"] < 0
        assert f_ahead["needs_replan"] is False

        # On track: 5 active days at 60 min/day, 540 min left -> 9 days vs 9 planned
        ontrack_history = {today - timedelta(days=i): 60 for i in range(5)}
        f_on = calculate_forecast_metrics(
            start_date=start, today=today, total_days=20, daily_minutes=60,
            working_days=wd, remaining_minutes=540, completed_by_day=ontrack_history,
            done_tasks_count=11, total_tasks_count=20, streak=5,
        )
        assert f_on["status"] == "on_track"
        assert f_on["delta_days"] == 0

        # Behind (>20%): 6 active days at 30 min/day, 540 min left -> 18 days vs 9 planned
        behind_history = {today - timedelta(days=i): 30 for i in range(6)}
        f_behind = calculate_forecast_metrics(
            start_date=start, today=today, total_days=20, daily_minutes=60,
            working_days=wd, remaining_minutes=540, completed_by_day=behind_history,
            done_tasks_count=5, total_tasks_count=20, streak=1,
        )
        assert f_behind["status"] == "behind"
        assert f_behind["delta_days"] > 0
        assert f_behind["needs_replan"] is True
        assert "more minutes/day" in f_behind["pace_advice"]
        assert f_behind["confidence_band"]["best"]["days"] <= f_behind["confidence_band"]["likely"]["days"]
        assert f_behind["confidence_band"]["likely"]["days"] <= f_behind["confidence_band"]["worst"]["days"]

    def test_forecast_zero_pace_uses_safe_floor_and_blends_under_five_days(self):
        start = date(2026, 11, 2)
        today = date(2026, 11, 10)
        wd = ["Mon", "Tue", "Wed", "Thu", "Fri"]
        # Zero completed work -> falls back to planned daily_minutes (no ZeroDivisionError)
        f_zero = calculate_forecast_metrics(
            start_date=start, today=today, total_days=20, daily_minutes=60,
            working_days=wd, remaining_minutes=1200, completed_by_day={},
        )
        assert f_zero["current_pace"] == 60.0
        assert f_zero["days_remaining_projected"] == 20

        # 2 active days at 30 min/day -> blended 2/5*30 + 3/5*60 = 48.0
        f_blend = calculate_forecast_metrics(
            start_date=start, today=today, total_days=20, daily_minutes=60,
            working_days=wd, remaining_minutes=480,
            completed_by_day={today: 30, today - timedelta(days=1): 30},
        )
        assert f_blend["current_pace"] == pytest.approx(48.0)
        assert f_blend["days_remaining_projected"] == 10


# ---------------------------------------------------------------------------
# 3. 9-Stage Deep-Reasoning Pipeline (Fake LLM + Fake Tavily)
# ---------------------------------------------------------------------------

def _fake_tavily_bundle(goal_text, extra_queries=None, max_workers=4):
    urls = [
        f"https://example-source-{i}.org/{goal_text.lower().replace(' ', '-')}"
        for i in range(1, 10)
    ]
    sources = [
        {
            "title": f"Verified {goal_text} Guide {i}",
            "url": u,
            "content": f"Detailed guide {i} covering core skills, projects, and hiring advice for {goal_text}.",
            "score": 0.9,
            "category": "case_study" if i <= 5 else "jobs",
            "retrieved_at": date.today().isoformat(),
        }
        for i, u in enumerate(urls, 1)
    ]
    return {
        "sources": sources,
        "case_study_sources": sources[:5],
        "job_sources": sources[5:],
        "sources_used": [{"kind": "tavily:skills", "url": "https://api.tavily.com/search", "status": "used", "detail": "9 results"}],
        "allowed_urls": set(urls),
    }


@pytest.mark.django_db
class TestDeepReasoningPipeline:
    def test_full_pipeline_with_fake_llm_retries_and_critique_patching(self, monkeypatch):
        from django.contrib.auth import get_user_model
        from agents.deep_roadmap_pipeline import (
            DEEP_PIPELINE_STEPS,
            initial_deep_steps,
            run_deep_roadmap_pipeline,
        )
        from roadmaps.models import RoadmapGeneration
        from tasks.models import DailyTask

        User = get_user_model()
        user = User.objects.create_user(username="deep_u1", password="pw")

        monkeypatch.setattr("knowledge.tavily.deep_research_with_tavily", _fake_tavily_bundle)
        monkeypatch.setattr("knowledge.live_fetch.fetch_roadmap_sh", lambda g: None)
        monkeypatch.setattr("knowledge.live_fetch.fetch_job_requirements", lambda g, limit=10: None)
        monkeypatch.setattr("agents.llm.llm_available", lambda: True)

        call_counts = {"n": 0}
        valid_url = "https://example-source-1.org/mobile-app-developer"

        def fake_ask(prompt, system=None, role="general", temperature=0.3, **kwargs):
            call_counts["n"] += 1
            # Verify reasoning stages use role="reasoning"
            assert role == "reasoning"
            low = prompt.lower()
            if "review iteration 1" in low:
                return (json.dumps({
                    "passed": False,
                    "defects": ["Missing App Store Deployment & Testing module"],
                    "patches": [{
                        "phase_number": 1,
                        "action": "add_module",
                        "title": "Testing & App Store Release",
                        "est_minutes": 60,
                        "type": "build",
                        "why_this": "Added by critique: hiring managers expect shipped builds.",
                    }],
                    "reasoning_summary": "Added Testing & Release module to close deployment gap.",
                }), "fake", "fake-r1", "Fake")
            if "review iteration 2" in low:
                return (json.dumps({
                    "passed": True,
                    "defects": [],
                    "patches": [],
                    "reasoning_summary": "All core competencies and proven-path steps verified.",
                }), "fake", "fake-r1", "Fake")
            if "competency tree" in low:
                # First attempt returns INVALID JSON to prove Pydantic retry works!
                if call_counts["n"] == 1:
                    return ("NOT VALID JSON AT ALL", "fake", "fake-r1", "Fake")
                return (json.dumps({
                    "hard_skills": ["Dart & Flutter", "State Management", "REST APIs"],
                    "tools": ["Git", "Android Studio"],
                    "theory": ["Mobile architecture"],
                    "soft_skills": ["Debugging"],
                    "portfolio_projects": ["Published mobile app"],
                    "credentials_certifications": [],
                    "networking": ["Developer communities"],
                    "job_search_skills": ["Mobile portfolio review"],
                    "unknown_unknowns": ["App store deployment"],
                    "research_questions": ["Top Flutter state libs 2026"],
                }), "fake", "fake-r1", "Fake")
            if "real-person accounts" in low:
                return (json.dumps({
                    "common_sequence": ["Dart basics", "Flutter UI", "Ship 2 apps"],
                    "typical_duration_range": "4-6 months",
                    "must_have_projects": ["Offline-first tracker app"],
                    "frequent_mistakes": ["Skipping state management fundamentals"],
                    "differentiators": ["Published Play Store app"],
                    "accounts_analyzed": 5,
                    "confidence": "high",
                    "confidence_note": "",
                    "evidence": [
                        {"source_url": f"https://example-source-{i}.org/mobile-app-developer", "claim": f"Account {i} shipped a real app."}
                        for i in range(1, 6)
                    ] + [{"source_url": "https://hallucinated-url.invalid/fake", "claim": "Must be stripped"}],
                }), "fake", "fake-r1", "Fake")
            if "topologically ordered" in low:
                return (json.dumps({
                    "ordered_skills": [
                        {"title": "Dart & Flutter Basics", "category": "hard_skill", "prerequisites": [], "must_have": True, "priority_score": 1.0, "already_known": False, "why_this": "Why this: 5 of 5 accounts started here"},
                        {"title": "State & APIs", "category": "hard_skill", "prerequisites": ["Dart & Flutter Basics"], "must_have": True, "priority_score": 0.9, "already_known": False, "why_this": "Core hiring requirement"},
                    ],
                    "conflicts_resolved": ["Prioritised Riverpod over legacy patterns"],
                }), "fake", "fake-r1", "Fake")
            if "generate a complete roadmap json" in low:
                return (json.dumps({
                    "roadmap_title": "Mobile App Developer Roadmap",
                    "goal": "Mobile App Developer",
                    "summary": "Build and ship production mobile apps.",
                    "phases": [{
                        "phase_number": 1,
                        "title": "Mobile Foundations",
                        "objective": "Build your first interactive app",
                        "outcome": "After this you can build multi-screen apps",
                        "exit_criteria": "Ship working weather app",
                        "modules": [{
                            "module_number": 1,
                            "title": "Dart & Flutter Basics",
                            "description": "Core widgets and layouts",
                            "difficulty": "beginner",
                            "estimated_hours": 2.0,
                            "prerequisites": [],
                            "why_this": "Why this: 5 of 5 accounts started here",
                            "must_have": True,
                            "topics": ["Widgets", "Layouts", "Navigation"],
                            "resources": [
                                {"title": "Verified Guide", "url": valid_url, "type": "docs", "is_free": True},
                                {"title": "Invented Link", "url": "https://invented.invalid/nope", "type": "docs", "is_free": True},
                            ],
                            "outcomes": ["Build responsive Flutter screens"],
                            "project": "Counter + Notes app",
                            "tasks": [
                                {"title": "Widgets & Layouts", "est_minutes": 45, "type": "learn", "resource_links": [valid_url], "completion_criteria": "Build 3 screens"},
                                {"title": "Navigation Drill", "est_minutes": 45, "type": "practice", "resource_links": [], "completion_criteria": "Wire routes"},
                            ],
                        }],
                    }],
                }), "fake", "fake-r1", "Fake")
            return (json.dumps({
                "passed": True,
                "defects": [],
                "patches": [],
                "reasoning_summary": "All core competencies and proven-path steps verified.",
            }), "fake", "fake-r1", "Fake")

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_ask)

        gen_row = RoadmapGeneration.objects.create(
            user=user, goal="Mobile App Developer", steps=initial_deep_steps()
        )
        rm = run_deep_roadmap_pipeline(
            user, goal="Mobile App Developer", daily_minutes=60, generation_row=gen_row
        )
        assert rm is not None
        gen_row.refresh_from_db()
        assert gen_row.status == "done"
        assert gen_row.percent == 100
        assert len(gen_row.steps) == len(DEEP_PIPELINE_STEPS)
        assert all(s["status"] == "done" for s in gen_row.steps)
        # Critique patch actually added the missing module!
        all_item_titles = [
            it["title"] for ms in rm.milestones.all() for it in (ms.items or [])
        ]
        assert "Testing & App Store Release" in all_item_titles
        # Hallucinated URL was stripped / converted to search suggestion!
        first_item = rm.milestones.first().items[0]
        res_by_title = {r["title"]: r for r in first_item["resources"]}
        assert res_by_title["Verified Guide"]["url"] == valid_url
        assert res_by_title["Invented Link"]["url"] == ""
        assert res_by_title["Invented Link"]["is_search_suggestion"] is True
        # Hallucinated evidence URL was stripped from proven_path
        ev_urls = [e["source_url"] for e in (rm.proven_path.get("evidence") or [])]
        assert "https://hallucinated-url.invalid/fake" not in ev_urls
        assert rm.confidence == "high"
        assert "Added Testing & Release" in rm.reasoning_summary
        # DailyTasks were created with day_index and est_minutes
        tasks = list(DailyTask.objects.filter(user=user))
        assert len(tasks) >= 3
        assert all(t.day_index is not None and t.est_minutes > 0 for t in tasks)

    def test_missing_tavily_key_still_builds_and_cancel_and_crash_recovery_work(self, monkeypatch):
        from django.contrib.auth import get_user_model
        from agents.deep_roadmap_pipeline import initial_deep_steps, run_deep_roadmap_pipeline
        from roadmaps.models import RoadmapGeneration
        from roadmaps.worker import recover_stuck_generations

        User = get_user_model()
        user = User.objects.create_user(username="deep_u2", password="pw")

        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setattr("knowledge.tavily.get_tavily_api_key", lambda: "")
        monkeypatch.setattr("knowledge.live_fetch.fetch_roadmap_sh", lambda g: None)
        monkeypatch.setattr("knowledge.live_fetch.fetch_job_requirements", lambda g, limit=10: None)
        monkeypatch.setattr("agents.llm.llm_available", lambda: False)

        # 1) Missing Tavily + offline LLM still builds cleanly
        gen = RoadmapGeneration.objects.create(
            user=user, goal="Become a Pilot", steps=initial_deep_steps()
        )
        rm = run_deep_roadmap_pipeline(
            user, goal="Become a Pilot", daily_minutes=60, generation_row=gen
        )
        assert rm is not None
        assert rm.total_days >= 1
        assert gen.status == "done"

        # 2) Cancel works mid-flight (stops immediately without saving)
        gen_c = RoadmapGeneration.objects.create(
            user=user, goal="Data Science", cancelled=True, steps=initial_deep_steps()
        )
        res_c = run_deep_roadmap_pipeline(
            user, goal="Data Science", daily_minutes=60, generation_row=gen_c
        )
        assert res_c is None
        gen_c.refresh_from_db()
        assert gen_c.status == "cancelled"

        # 3) Crash recovery marks stuck processing rows failed cleanly & idempotently
        stuck = RoadmapGeneration.objects.create(
            user=user, goal="Stuck Goal", status="processing",
            steps=[{"label": "Searching the web", "status": "active", "note": ""}],
        )
        assert recover_stuck_generations(resume=False) == 1
        stuck.refresh_from_db()
        assert stuck.status == "failed"
        assert "interrupted" in stuck.error.lower()
        assert recover_stuck_generations(resume=False) == 0


# ---------------------------------------------------------------------------
# 4. API Tests: Async 202, Throttle 429, Cross-user 404, SSE, Cancel, Tracker
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestAsyncRoadmapAndTrackerAPI:
    def _client(self, user):
        from rest_framework.test import APIClient

        c = APIClient()
        c.force_authenticate(user=user, token={"unlocked": True})
        return c

    def test_async_generate_cancel_sse_cross_user_404_and_throttle(self, monkeypatch):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache
        from roadmaps.models import RoadmapGeneration
        from agents.deep_roadmap_pipeline import initial_deep_steps

        cache.clear()
        User = get_user_model()
        u1 = User.objects.create_user(username="api_async_u1", password="pw")
        u2 = User.objects.create_user(username="api_async_u2", password="pw")
        c1, c2 = self._client(u1), self._client(u2)

        submitted = []
        monkeypatch.setattr("roadmaps.worker.submit_generation", lambda gid: submitted.append(gid))

        # 1) Async POST returns 202 immediately with queued row + 10 steps
        resp = c1.post(
            "/api/v1/roadmaps/generate/",
            {"goal": "AI Engineer", "daily_minutes": 90, "async_mode": True},
            format="json",
        )
        assert resp.status_code == 202, resp.content
        assert resp.data["status"] == "queued"
        assert len(resp.data["steps"]) == 10
        gid = resp.data["id"]
        assert submitted == [gid]

        # 2) Cross-user 404 on detail, stream, and cancel
        assert c2.get(f"/api/v1/roadmaps/generate/{gid}/").status_code == 404
        assert c2.get(f"/api/v1/roadmaps/generate/{gid}/stream/").status_code == 404
        assert c2.post(f"/api/v1/roadmaps/generate/{gid}/cancel/").status_code == 404

        # 3) Cancel endpoint cancels queued row cleanly
        cancel_resp = c1.post(f"/api/v1/roadmaps/generate/{gid}/cancel/")
        assert cancel_resp.status_code == 200
        assert cancel_resp.data["status"] == "cancelled"
        assert cancel_resp.data["cancelled"] is True

        # 4) SSE emits ordered JSON frame and terminates cleanly on terminal row
        done_row = RoadmapGeneration.objects.create(
            user=u1, goal="AI Engineer", status="done", percent=100,
            current_step="Done",
            steps=[{"label": s["label"], "status": "done", "note": ""} for s in initial_deep_steps()],
        )
        sse_resp = c1.get(f"/api/v1/roadmaps/generate/{done_row.id}/stream/")
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp["Content-Type"]
        stream_text = b"".join(sse_resp.streaming_content).decode("utf-8")
        assert "event: done" in stream_text
        assert '"percent": 100' in stream_text

        # 5) Throttle: 6th POST in an hour returns 429
        codes = []
        for _ in range(5):
            r = c1.post("/api/v1/roadmaps/generate/", {"goal": "DevOps", "async_mode": True}, format="json")
            codes.append(r.status_code)
        assert codes == [202, 202, 202, 202, 429], codes

    def test_tracker_forecast_past_day_complete_and_replan_confirmation(self):
        from django.contrib.auth import get_user_model
        from roadmaps.models import Roadmap
        from tasks.models import DailyTask

        User = get_user_model()
        u = User.objects.create_user(username="trk_api_u1", password="pw")
        c = self._client(u)

        Roadmap.objects.create(
            user=u, title="AI Engineer Roadmap", total_days=30,
            start_date=date.today() - timedelta(days=5), status="Active",
        )
        past_task = DailyTask.objects.create(
            user=u, title="Past Day Python Basics",
            date=date.today() - timedelta(days=2),
            minutes=45, est_minutes=45, day_index=1, assigned_day=1, status="Pending",
        )
        DailyTask.objects.create(
            user=u, title="Today Vectors",
            date=date.today(),
            minutes=60, est_minutes=60, day_index=2, assigned_day=2, status="Pending",
        )

        # 1) Forecast endpoint returns all required metrics + supports pace slider ?daily_minutes=
        f_resp = c.get("/api/v1/tracker/forecast/?daily_minutes=90")
        assert f_resp.status_code == 200
        for key in (
            "days_planned_total", "days_elapsed", "days_remaining_planned",
            "days_remaining_projected", "projected_finish_date", "delta_days",
            "completion_percent", "streak", "current_pace", "confidence_band", "pace_advice",
        ):
            assert key in f_resp.data, key
        assert f_resp.data["current_pace"] == 90.0

        # 2) Complete a PAST-day task via /tracker/tasks/<id>/complete/
        comp = c.post(f"/api/v1/tracker/tasks/{past_task.id}/complete/", {"actual_minutes": 40}, format="json")
        assert comp.status_code == 200
        past_task.refresh_from_db()
        assert past_task.status == DailyTask.Status.DONE
        assert past_task.completed_at is not None
        assert past_task.actual_minutes == 40

        # 3) Replan requires explicit confirmation flag
        bad_replan = c.post("/api/v1/tracker/replan/", {"daily_minutes": 90}, format="json")
        assert bad_replan.status_code == 400
        ok_replan = c.post("/api/v1/tracker/replan/", {"confirmed": True, "daily_minutes": 90}, format="json")
        assert ok_replan.status_code == 200
        assert ok_replan.data["daily_minutes"] == 90
        assert ok_replan.data["reassigned_count"] == 1

    def test_custom_daily_time_60_to_1080_weekly_cooldown_and_auto_day_span_recalc(self):
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from profiles.models import PlanSettings
        from roadmaps.models import Milestone, Roadmap
        from roadmaps.serializers import RoadmapSerializer

        User = get_user_model()
        u = User.objects.create_user(username="time_rule_u1", password="pw")
        c = self._client(u)

        rm = Roadmap.objects.create(user=u, title="AI Engineer Roadmap", total_days=10, status="Active")
        Milestone.objects.create(
            roadmap=rm, title="Phase 1", order=0,
            items=[
                {"title": "Python & NumPy", "minutes": 300, "video_url": "https://www.youtube.com/watch?v=rfscVS0vtbw"},
                {"title": "PyTorch Basics", "minutes": 360, "video_url": "https://www.youtube.com/watch?v=AbCdEfGhIjK"},
            ],
        )

        # Before change (default 60 min/day): 300m -> Day 1 - 5, 360m -> Day 6 - 11
        data_60 = RoadmapSerializer(rm).data
        assert data_60["module_meta"]["1:1"]["day_range"] == "Day 1 - 5"
        assert data_60["module_meta"]["1:2"]["day_range"] == "Day 6 - 11"
        # Legacy 2018 video ID (rfscVS0vtbw) is filtered out; recent ID is embedded!
        assert data_60["module_meta"]["1:1"]["video"]["embed_url"] == ""
        assert data_60["module_meta"]["1:2"]["video"]["embed_url"] == "https://www.youtube.com/embed/AbCdEfGhIjK?rel=0"

        # Reject < 60 min or > 1080 min (18 hrs)
        assert c.patch("/api/v1/settings/", {"daily_minutes": 30}, format="json").status_code == 400
        assert c.patch("/api/v1/settings/", {"daily_minutes": 1200}, format="json").status_code == 400

        # Valid custom time: 300 min (5 hrs/day) -> succeeds & recomputes module spans!
        r1 = c.patch("/api/v1/settings/", {"daily_minutes": 300}, format="json")
        assert r1.status_code == 200
        assert r1.data["daily_minutes"] == 300
        assert r1.data["can_change_daily_minutes"] is False
        assert r1.data["next_daily_minutes_change_at"] is not None

        rm.refresh_from_db()
        data_300 = RoadmapSerializer(rm).data
        assert data_300["module_meta"]["1:1"]["day_range"] == "Day 1"
        assert data_300["module_meta"]["1:2"]["day_range"] == "Day 2 - 3"

        # Second change within 7 days -> blocked with 400!
        r2 = c.patch("/api/v1/settings/", {"daily_minutes": 180}, format="json")
        assert r2.status_code == 400
        assert "once per week" in r2.data["detail"].lower()

        # Non-time setting change still allowed during cooldown
        r_tz = c.patch("/api/v1/settings/", {"timezone": "Asia/Dubai"}, format="json")
        assert r_tz.status_code == 200

        # After 8 days, changing daily time is allowed again (up to 18h = 1080 min)
        ps = PlanSettings.objects.get(user=u)
        ps.daily_minutes_updated_at = timezone.now() - timedelta(days=8)
        ps.save(update_fields=["daily_minutes_updated_at"])
        r3 = c.patch("/api/v1/settings/", {"daily_minutes": 1080}, format="json")
        assert r3.status_code == 200
        assert r3.data["daily_minutes"] == 1080

    def test_video_transcript_extraction_and_research_fallback(self, monkeypatch):
        from knowledge.tavily import extract_video_summary_and_topics

        # Case 1: Transcript available -> extracts summary + topics from transcript
        monkeypatch.setattr(
            "knowledge.tavily.fetch_youtube_transcript",
            lambda url, max_chars=3600: (
                "Welcome to modern PyTorch transformers. First we cover tokenization and embeddings. "
                "Next we build multi-head self attention from scratch. Then we fine-tune with LoRA adapters. "
                "Finally we evaluate perplexity and deploy with vLLM."
            ),
        )
        res_tr = extract_video_summary_and_topics(
            "AI Engineer", "Transformers",
            video_url="https://www.youtube.com/watch?v=XyZ12345678",
            allow_llm=False,
        )
        assert res_tr["transcript_extracted"] is True
        assert "PyTorch transformers" in res_tr["video_summary"]
        assert len(res_tr["topics"]) >= 3

        # Case 2: Transcript unavailable -> falls back to Tavily research + docs + structured topics
        monkeypatch.setattr("knowledge.tavily.fetch_youtube_transcript", lambda url, max_chars=3600: "")
        monkeypatch.setattr(
            "knowledge.tavily.quick_search",
            lambda q, **kw: [{
                "title": "PyTorch Official Transformer Docs",
                "url": "https://pytorch.org/docs/stable/nn.html",
                "content": "Covers nn.Transformer, attention masks, positional encodings, and training loops.",
                "score": 0.9,
            }],
        )
        res_fb = extract_video_summary_and_topics(
            "AI Engineer", "Transformers",
            video_url="https://www.youtube.com/watch?v=NoCap123456",
            allow_llm=False,
        )
        assert res_fb["transcript_extracted"] is False
        assert len(res_fb["topics"]) >= 4
        assert len(res_fb["docs"]) == 1
        assert res_fb["docs"][0]["url"] == "https://pytorch.org/docs/stable/nn.html"

    def test_video_transcript_comparison_unique_topics_clean_name_and_enrich_api(self, monkeypatch):
        from django.contrib.auth import get_user_model
        from knowledge.tavily import research_module_unique_topics, select_best_module_video
        from roadmaps.models import Milestone, Roadmap
        from roadmaps.serializers import RoadmapSerializer, clean_module_title
        from tasks.forecast import recompute_roadmap_day_spans

        # 1) Standard concise module naming strips verbose prefixes & colon subtopic lists
        assert clean_module_title("Module 1 — Python for AI: functions, classes, files") == "Python for AI"
        assert clean_module_title("M2: PyTorch Fundamentals — tensors, autograd, nn.Module") == "PyTorch Fundamentals"
        assert clean_module_title("Python for AI Engineer") == "Python for AI Engineer"

        # 2) Unique module topic research returns concrete Python/AI topics without generic filler
        monkeypatch.setattr("knowledge.tavily.quick_search", lambda q, **kw: [])
        researched = research_module_unique_topics("AI Engineer", "Python for AI Engineer", allow_llm=False)
        assert len(researched["topics"]) >= 6
        assert any("asyncio" in t.lower() or "functions" in t.lower() for t in researched["topics"])
        assert not any("core mental model" in t.lower() for t in researched["topics"])

        # 3) Transcript comparison filters Shorts & picks video whose transcript covers the most topics
        fake_hits = [
            {
                "title": "Python in 60 seconds #shorts",
                "url": "https://www.youtube.com/shorts/ShortVid123",
                "content": "Quick short clip",
                "score": 0.99,
            },
            {
                "title": "Python Intro Vlog 2026",
                "url": "https://www.youtube.com/watch?v=WeakVid1234",
                "content": "Talking about why Python is popular",
                "score": 0.95,
            },
            {
                "title": "Python for AI Engineers Full Course 2026",
                "url": "https://www.youtube.com/watch?v=BestVid5678",
                "content": "Complete tutorial for AI engineers",
                "score": 0.85,
            },
        ]
        fake_transcripts = {
            "https://www.youtube.com/watch?v=WeakVid1234": (
                "Hey guys today I want to share my story about why I like coding and buying a new laptop."
            ),
            "https://www.youtube.com/watch?v=BestVid5678": (
                "In this full Python for AI Engineers course we cover variables, data types, control flow, "
                "functions, closures, decorators, type hints, lists, dicts, sets, comprehensions, OOP classes, "
                "dataclasses, virtual environments venv uv pip, JSON CSV file handling, asyncio HTTP APIs, "
                "and testing with pytest and debugging workflows. " * 4
            ),
        }
        monkeypatch.setattr("knowledge.tavily.quick_search", lambda q, **kw: fake_hits if "youtube.com" in (kw.get("include_domains") or []) else [])
        monkeypatch.setattr(
            "knowledge.tavily.fetch_youtube_transcript",
            lambda url, max_chars=3600: fake_transcripts.get(url, ""),
        )
        winner = select_best_module_video(
            "AI Engineer", "Python for AI Engineer",
            target_topics=researched["topics"], allow_llm=False,
        )
        assert winner is not None
        assert winner["video_id"] == "BestVid5678"
        assert winner["candidates_compared"] == 2  # Short filtered out
        assert "comparing 2 recent" in winner["selection_reason"].lower()

        # 4) Realistic duration clamping (60-420 min) & ModuleEnrichView (happy path + cross-user 404)
        User = get_user_model()
        u1 = User.objects.create_user(username="enrich_u1", password="pw")
        u2 = User.objects.create_user(username="enrich_u2", password="pw")
        c1, c2 = self._client(u1), self._client(u2)

        rm = Roadmap.objects.create(user=u1, title="AI Engineer Roadmap", total_days=90, status="Active")
        ms = Milestone.objects.create(
            roadmap=rm, title="Phase 1", order=0,
            items=[{
                "title": "Module 1 — Python for AI: functions, classes, files",
                "minutes": 1800,  # unrealistically huge 30h -> must clamp to 420 min (7h)
                "subtopics": [],
            }],
        )

        # Serializer clamps immediately & emits clean_title even before enrich
        pre_data = RoadmapSerializer(rm).data
        assert pre_data["module_meta"]["1:1"]["clean_title"] == "Python for AI"
        assert pre_data["module_meta"]["1:1"]["learning_minutes"] == 420

        # Cross-user enrich returns 404
        assert c2.post(f"/api/v1/roadmaps/{rm.id}/milestones/{ms.id}/modules/0/enrich/").status_code == 404

        # Owner enrich (topics_only) researches ONLY topics without searching/attaching a video
        enr_topics = c1.post(
            f"/api/v1/roadmaps/{rm.id}/milestones/{ms.id}/modules/0/enrich/",
            {"mode": "topics_only"},
            format="json",
        )
        assert enr_topics.status_code == 200, enr_topics.content
        meta_t = enr_topics.data["module_meta"]["1:1"]
        assert meta_t["clean_title"] == "Python for AI"
        assert meta_t["video"]["video_id"] == ""  # did NOT fetch video in topics_only mode!
        assert len(meta_t["topics"]) >= 6

        # Owner enrich (video_and_topics) compares transcripts, extracts timestamped video_topics + missing_topics!
        enr = c1.post(
            f"/api/v1/roadmaps/{rm.id}/milestones/{ms.id}/modules/0/enrich/",
            {"mode": "video_and_topics"},
            format="json",
        )
        assert enr.status_code == 200, enr.content
        meta = enr.data["module_meta"]["1:1"]
        assert meta["clean_title"] == "Python for AI"
        assert meta["learning_minutes"] == 420
        assert meta["video"]["video_id"] == "BestVid5678"
        assert meta["video"]["embed_url"] == "https://www.youtube.com/embed/BestVid5678?rel=0"
        assert meta["video"]["candidates_compared"] == 2
        assert len(meta["video_topics"]) >= 2
        assert all("timestamp" in vt and "start_seconds" in vt and vt["in_video"] is True for vt in meta["video_topics"])
        assert len(meta["topics"]) >= 6

        # Recompute spans also keeps realistic total days
        recompute_roadmap_day_spans(u1)
        rm.refresh_from_db()
        assert rm.total_days == 7  # 420 min / 60 min/day = 7 days (not 30 days!)

    def test_video_timestamp_extraction_and_missing_topics_split(self):
        from knowledge.tavily import extract_video_summary_and_topics

        segments = [
            {"start": 0, "timestamp": "00:00", "text": "Welcome to Python for AI. Let us start with variables, data types and control flow."},
            {"start": 185, "timestamp": "03:05", "text": "Now we dive into functions, closures, decorators and type hints for clean code."},
            {"start": 420, "timestamp": "07:00", "text": "Next up are lists, dicts, sets and comprehensions for data pipelines."},
        ]
        full_text = " ".join(s["text"] for s in segments)
        required = [
            "Variables, Data Types & Control Flow",
            "Functions, Closures, Decorators & Type Hints",
            "Data Structures: Lists, Dicts, Sets & Comprehensions",
            "Asyncio, HTTP Requests & Calling External APIs",
            "Testing with Pytest & Debugging Workflows",
        ]
        res = extract_video_summary_and_topics(
            "AI Engineer",
            "Python for AI Engineer",
            video_url="https://www.youtube.com/watch?v=TsTest12345",
            allow_llm=False,
            prefetched_transcript=full_text,
            prefetched_segments=segments,
            module_topics=required,
        )
        assert res["transcript_extracted"] is True
        vt_by_title = {v["title"]: v for v in res["video_topics"]}
        assert vt_by_title["Variables, Data Types & Control Flow"]["timestamp"] == "00:00"
        assert vt_by_title["Functions, Closures, Decorators & Type Hints"]["start_seconds"] == 185
        assert vt_by_title["Functions, Closures, Decorators & Type Hints"]["timestamp"] == "03:05"
        assert vt_by_title["Data Structures: Lists, Dicts, Sets & Comprehensions"]["start_seconds"] == 420

        missing_titles = [m["title"] for m in res["missing_topics"]]
        assert "Asyncio, HTTP Requests & Calling External APIs" in missing_titles
        assert "Testing with Pytest & Debugging Workflows" in missing_titles
        assert all(m["in_video"] is False for m in res["missing_topics"])

    def test_next_day_tasks_chaining_and_module_docs_capped_to_4(self):
        from django.contrib.auth import get_user_model
        from roadmaps.models import Milestone, Roadmap
        from roadmaps.serializers import RoadmapSerializer
        from tasks.models import DailyTask

        User = get_user_model()
        u = User.objects.create_user(username="nextday_u1", password="pw")
        c = self._client(u)

        today = date.today()
        d1 = today + timedelta(days=1)
        d3 = today + timedelta(days=3)  # d2 is a non-working gap day!

        DailyTask.objects.create(user=u, title="Day 0 Task", date=today, minutes=60, status="Done")
        t1 = DailyTask.objects.create(user=u, title="Tomorrow Task", date=d1, minutes=60, status="Pending")
        DailyTask.objects.create(user=u, title="Day +3 Task", date=d3, minutes=60, status="Pending")

        # 1) After today -> returns tomorrow (d1)
        r1 = c.get(f"/api/v1/tasks/next-day/?after={today.isoformat()}")
        assert r1.status_code == 200
        assert r1.data["date"] == d1.isoformat()
        assert r1.data["is_tomorrow"] is True
        assert len(r1.data["tasks"]) == 1
        assert r1.data["tasks"][0]["title"] == "Tomorrow Task"

        # 2) Mark tomorrow Done and advance -> skips empty d2 and returns d3!
        t1.status = "Done"
        t1.save(update_fields=["status"])
        r2 = c.get(f"/api/v1/tasks/next-day/?after={d1.isoformat()}")
        assert r2.status_code == 200
        assert r2.data["date"] == d3.isoformat()
        assert r2.data["tasks"][0]["title"] == "Day +3 Task"

        # 3) Module docs capped to <= 4 most relevant resources (official docs prioritized over generic searches)
        rm = Roadmap.objects.create(user=u, title="AI Engineer Roadmap", total_days=14, status="Active")
        Milestone.objects.create(
            roadmap=rm, title="Phase 1", order=0,
            items=[{
                "title": "Python for AI",
                "minutes": 180,
                "resources": [
                    {"title": "Generic Search", "url": "https://google.com/search?q=python", "type": "article", "is_search_suggestion": True},
                    {"title": "Python Official Docs", "url": "https://docs.python.org/3/", "type": "docs"},
                    {"title": "Python Tutorial", "url": "https://realpython.com/python-ai/", "type": "article"},
                    {"title": "Python Typing Docs", "url": "https://docs.python.org/3/library/typing.html", "type": "docs"},
                    {"title": "Pytest Official Docs", "url": "https://docs.pytest.org/", "type": "docs"},
                    {"title": "Extra Link 5", "url": "https://example.com/5", "type": "article"},
                    {"title": "Extra Link 6", "url": "https://example.com/6", "type": "article"},
                ],
            }],
        )
        docs = RoadmapSerializer(rm).data["module_meta"]["1:1"]["docs"]
        assert len(docs) == 4
        assert docs[0]["url"].startswith("https://docs.python.org/")
        assert all(not d.get("is_search_suggestion") for d in docs)

    def test_llm_timeout_is_thread_local_and_reasoning_uses_120s(self, monkeypatch):
        import threading
        from agents import llm

        assert llm._REASONING_TIMEOUT_SECONDS >= 120
        assert llm._TIMEOUT_SECONDS >= 45

        seen = {}

        class _FakeCfg:
            provider = "gemini"

            def get_api_key(self):
                return "fake-key"

            def model_for(self, role):
                return "gemini-3.5-flash"

        def fake_post(url, payload, headers):
            seen[threading.current_thread().name] = getattr(llm._TIMEOUT_TLS, "timeout", None)
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

        def _worker(role):
            llm.call_provider(_FakeCfg(), "hi", role=role, http_post=fake_post)

        t1 = threading.Thread(target=_worker, args=("reasoning",), name="t_reason")
        t2 = threading.Thread(target=_worker, args=("general",), name="t_gen")
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert seen["t_reason"] == llm._REASONING_TIMEOUT_SECONDS
        assert seen["t_gen"] == llm._TIMEOUT_SECONDS

    def test_direct_personalized_confirmation_flow_skips_mode_question_and_returns_generation(self, monkeypatch):
        from django.contrib.auth import get_user_model
        from django.test import override_settings

        User = get_user_model()
        u = User.objects.create_user(username="direct_brief_u1", password="pw")
        c = self._client(u)

        # 1) Ask to build a roadmap -> skips "Industry Standard or Customised?" and shows personalized brief + Confirm & Build
        r1 = c.post("/api/v1/chat/", {"text": "Create an AI Engineer roadmap for me"}, format="json")
        assert r1.status_code == 201, r1.content
        assert "industry standard roadmap or a customised" not in r1.data["reply"].lower()
        assert "ai engineer" in r1.data["reply"].lower()
        assert r1.data["options"] == ["Confirm & Build"]

        # 2) Tweak requirements -> updates brief cleanly before building
        r2 = c.post("/api/v1/chat/", {"text": "2 hours a day, focus extra on RAG systems"}, format="json")
        assert r2.status_code == 201, r2.content
        assert "rag systems" in r2.data["reply"].lower()
        assert "120 min" in r2.data["reply"].lower() or "2 hr" in r2.data["reply"].lower()
        assert r2.data["options"] == ["Confirm & Build"]

        # 3) Confirm -> queues async deep build and returns live `generation` object directly in chat response
        submitted = []
        monkeypatch.setattr("roadmaps.worker.submit_generation", lambda gid: submitted.append(gid))
        with override_settings(ROADMAP_ASYNC_ENABLED=True):
            r3 = c.post("/api/v1/chat/", {"text": "Confirm & Build"}, format="json")
        assert r3.status_code == 201, r3.content
        assert r3.data["generation"] is not None
        assert r3.data["generation"]["status"] == "queued"
        assert r3.data["generation"]["goal"] == "AI Engineer"
        assert len(r3.data["generation"]["steps"]) == 10
        assert submitted == [r3.data["generation"]["id"]]

    def test_topic_explain_returns_easy_examples_and_valid_docs_and_youtube_links(self, monkeypatch):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        u = User.objects.create_user(username="explain_u1", password="pw")
        c = self._client(u)

        monkeypatch.setattr("knowledge.tavily.get_tavily_api_key", lambda: "fake-tavily-key")
        llm_calls = {"count": 0}

        def fake_llm(*a, **kw):
            llm_calls["count"] += 1
            return (None, None, None, None)

        tavily_calls = {"count": 0}

        def fake_post(url, body, key):
            tavily_calls["count"] += 1
            return (
                200,
                {
                    "results": [
                        {"title": "Python Docs", "url": "https://docs.python.org/3/", "content": "Official Python docs"},
                        {"title": "Short Clip", "url": "https://www.youtube.com/shorts/AbCd1234567", "content": "Short"},
                        {"title": "Full Asyncio Guide", "url": "https://www.youtube.com/watch?v=XyZ12345678", "content": "Tutorial"},
                    ]
                },
            )

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_llm)
        monkeypatch.setattr("knowledge.tavily._post_json", fake_post)

        body = {
            "topic": "Asyncio & Event Loop",
            "goal": "AI Engineer",
            "milestone": "Python for AI",
            "module_video": {
                "video_id": "ModVid00001",
                "title": "Python Full Course",
                "start_seconds": 420,
                "timestamp": "07:00",
            },
        }
        resp = c.post("/api/v1/roadmaps/topic/explain/", body, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.data["cached"] is False
        assert resp.data["summary"]
        assert resp.data["detailed_explanation"]
        assert len(resp.data["examples"]) >= 1
        assert len(resp.data["code_examples"]) >= 1
        assert resp.data["code_examples"][0]["language"] == "Python"
        assert "asyncio" in resp.data["code_examples"][0]["code"].lower()
        assert resp.data["agent"] == "Supervisor Research Agent"
        assert len(resp.data["agent_steps"]) >= 2
        assert resp.data["video"]["video_id"] == "ModVid00001"
        assert resp.data["video"]["start_seconds"] == 420
        assert [r["url"] for r in resp.data["study_resources"]] == ["https://docs.python.org/3/"]
        assert [y["url"] for y in resp.data["youtube_resources"]] == ["https://www.youtube.com/watch?v=XyZ12345678"]

        first_tavily_count = tavily_calls["count"]
        first_llm_count = llm_calls["count"]
        assert first_tavily_count >= 1
        assert first_llm_count == 1

        # Second click restores saved DB lesson with ZERO additional Tavily or LLM calls
        resp2 = c.post("/api/v1/roadmaps/topic/explain/", body, format="json")
        assert resp2.status_code == 200, resp2.content
        assert resp2.data["cached"] is True
        assert resp2.data["summary"] == resp.data["summary"]
        assert resp2.data["code_examples"] == resp.data["code_examples"]
        assert tavily_calls["count"] == first_tavily_count
        assert llm_calls["count"] == first_llm_count

    def test_youtube_live_and_watch_id_extraction_and_milestone_video_edit(self):
        from django.contrib.auth import get_user_model
        from knowledge.tavily import extract_youtube_id, normalize_youtube_url
        from roadmaps.models import Milestone, Roadmap

        # 1) Universal YouTube ID extraction across /live/, watch?v=, youtu.be, /embed/, bare ID
        live_url = "https://www.youtube.com/live/1Qm_RgejEHg?si=U0Mw0PEaDMAFfmVO"
        watch_url = "https://www.youtube.com/watch?v=1Qm_RgejEHg"
        assert extract_youtube_id(live_url) == "1Qm_RgejEHg"
        assert extract_youtube_id(watch_url) == "1Qm_RgejEHg"
        assert extract_youtube_id("https://youtu.be/1Qm_RgejEHg?si=xyz") == "1Qm_RgejEHg"
        assert extract_youtube_id("https://www.youtube.com/embed/1Qm_RgejEHg") == "1Qm_RgejEHg"
        assert extract_youtube_id("1Qm_RgejEHg") == "1Qm_RgejEHg"
        assert normalize_youtube_url(live_url) == watch_url

        # 2) Phase Edit (PATCH milestone items) normalizes /live/ & /watch URLs, keeps subtopics, and returns embed_url
        User = get_user_model()
        u = User.objects.create_user(username="vid_edit_u1", password="pw")
        c = self._client(u)

        rm = Roadmap.objects.create(user=u, title="AI Engineer Roadmap", total_days=14, status="Active")
        ms = Milestone.objects.create(
            roadmap=rm, title="Phase 1", order=0,
            items=[{"title": "Python Basics", "minutes": 120, "subtopics": ["Functions", "Classes"]}],
        )

        patch_resp = c.patch(
            f"/api/v1/roadmaps/{rm.id}/milestones/{ms.id}/",
            {
                "title": "Phase 1",
                "items": [
                    {
                        "title": "Python Basics",
                        "minutes": 120,
                        "video_url": live_url,
                        "subtopics": ["Functions", "Classes"],
                    },
                    {
                        "title": "RAG Pipelines",
                        "minutes": 180,
                        "video_url": watch_url,
                        "subtopics": ["Embeddings", "FAISS"],
                    },
                ],
            },
            format="json",
        )
        assert patch_resp.status_code == 200, patch_resp.content
        meta = patch_resp.data["module_meta"]
        assert meta["1:1"]["video"]["video_id"] == "1Qm_RgejEHg"
        assert meta["1:1"]["video"]["embed_url"] == "https://www.youtube.com/embed/1Qm_RgejEHg?rel=0"
        assert meta["1:1"]["topics"] == ["Functions", "Classes"]
        assert meta["1:2"]["video"]["video_id"] == "1Qm_RgejEHg"
        assert meta["1:2"]["video"]["embed_url"] == "https://www.youtube.com/embed/1Qm_RgejEHg?rel=0"

    def test_module_video_compares_at_least_4_recent_videos_and_rejects_unrelated_or_duplicate(self, monkeypatch):
        from knowledge.tavily import select_best_module_video

        pytorch_topics = [
            "Tensors, GPU Acceleration & Autograd",
            "Datasets, DataLoaders & Mini-Batch Training",
            "Building Neural Networks with nn.Module",
            "Loss Functions, Optimizers & Backpropagation Loop",
        ]

        # Multi-query search returns 5 recent unique videos + 1 Short + 1 unrelated vlog across queries
        hits_q1 = [
            {"title": "PyTorch in 60 seconds #shorts", "url": "https://www.youtube.com/shorts/Shrt0000001", "content": "", "score": 0.99},
            {"title": "Day in the life of a Python programmer", "url": "https://www.youtube.com/watch?v=Vlog0000001", "content": "coffee and desk setup", "score": 0.98},
            {"title": "React & CSS Flexbox Tutorial 2026", "url": "https://www.youtube.com/watch?v=Unrel000001", "content": "frontend flexbox grid", "score": 0.97},
            {"title": "PyTorch Quick Overview 2026", "url": "https://www.youtube.com/watch?v=PtVid000001", "content": "PyTorch tensors intro", "score": 0.90},
            {"title": "PyTorch Tensors Only 2026", "url": "https://www.youtube.com/watch?v=PtVid000002", "content": "Tensors and numpy", "score": 0.88},
        ]
        hits_q2 = [
            {"title": "PyTorch Complete Course 2026", "url": "https://www.youtube.com/watch?v=PtBest00003", "content": "nn.Module DataLoader Autograd", "score": 0.85},
            {"title": "PyTorch Neural Networks Tutorial 2026", "url": "https://www.youtube.com/watch?v=PtGood00004", "content": "PyTorch loss functions", "score": 0.82},
        ]
        transcripts = {
            "https://www.youtube.com/watch?v=Unrel000001": "Learn CSS Flexbox, Grid, and React components for frontend apps. " * 5,
            "https://www.youtube.com/watch?v=PtVid000001": "Welcome to PyTorch tensors overview. " * 3,
            "https://www.youtube.com/watch?v=PtVid000002": "PyTorch tensors and autograd gradients explained simply. " * 4,
            "https://www.youtube.com/watch?v=PtBest00003": (
                "Full PyTorch course covering tensors GPU acceleration and autograd, "
                "Datasets DataLoaders mini-batch training, neural networks with nn.Module, "
                "and loss functions optimizers backpropagation loop. " * 5
            ),
            "https://www.youtube.com/watch?v=PtGood00004": "Building neural networks in PyTorch with nn.Module and optimizers. " * 4,
        }

        def fake_search(q, **kw):
            if "full tutorial course" in q:
                return hits_q1
            return hits_q2

        monkeypatch.setattr("knowledge.tavily.quick_search", fake_search)
        monkeypatch.setattr(
            "knowledge.tavily.fetch_youtube_transcript",
            lambda url, max_chars=4200: transcripts.get(url, ""),
        )

        # 1) Compares >= 4 valid candidates (5 including Unrel000001, Shorts/Vlog rejected) & picks PtBest00003
        winner = select_best_module_video(
            "AI Engineer", "PyTorch Fundamentals",
            target_topics=pytorch_topics, allow_llm=False, min_candidates=4,
        )
        assert winner is not None
        assert winner["video_id"] == "PtBest00003"
        assert winner["candidates_compared"] >= 4
        assert len(winner["recommended_videos"]) == 3
        assert winner["recommended_videos"][0]["video_id"] == "PtBest00003"

        # 2) Excluding PtBest00003 prevents duplicate videos across modules and picks next best relevant PyTorch video
        second = select_best_module_video(
            "AI Engineer", "PyTorch Fundamentals",
            target_topics=pytorch_topics, allow_llm=False,
            exclude_video_ids={"PtBest00003"}, min_candidates=4,
        )
        assert second is not None
        assert second["video_id"] in {"PtGood00004", "PtVid000002"}
        assert second["video_id"] != "Unrel000001"

        # 3) When all returned videos are unrelated to the module, returns None (never attaches an off-topic video)
        monkeypatch.setattr("knowledge.tavily.quick_search", lambda q, **kw: [
            {"title": "React & CSS Flexbox Tutorial 2026", "url": "https://www.youtube.com/watch?v=Unrel000001", "content": "CSS", "score": 0.99},
            {"title": "Cooking Pasta in 2026", "url": "https://www.youtube.com/watch?v=Cook0000002", "content": "pasta recipe", "score": 0.98},
        ])
        none_res = select_best_module_video(
            "AI Engineer", "PyTorch Fundamentals",
            target_topics=pytorch_topics, allow_llm=False,
        )
        assert none_res is None

    def test_module_topics_pedagogical_learning_sequence(self):
        from django.contrib.auth import get_user_model
        from knowledge.tavily import sequence_module_topics
        from roadmaps.models import Milestone, Roadmap
        from roadmaps.serializers import RoadmapSerializer

        # 1) Out-of-order Python topics + out-of-order video timestamps -> strict student learning sequence
        shuffled_topics = [
            "Testing with Pytest & Debugging Workflows",
            "Data structures: lists, tuples, sets, dictionaries",
            "Variable scope and the LEGB rule",
            "Python Fundamentals: Variables, Data Types, Control Structures, Functions",
            "Object-Oriented Programming: Classes & Inheritance",
        ]
        video_topics = [
            {"title": "Lists, tuples, sets and dictionaries", "start_seconds": 600, "timestamp": "10:00", "in_video": True},
            {"title": "Python Fundamentals: Variables, Data Types, Control Structures, Functions", "start_seconds": 120, "timestamp": "02:00", "in_video": True},
        ]
        sequenced = sequence_module_topics(
            "Python for AI Engineer",
            shuffled_topics,
            video_topics=video_topics,
            allow_llm=False,
        )
        titles = [item["title"] for item in sequenced]
        assert titles == [
            "Python Fundamentals: Variables, Data Types, Control Structures, Functions",
            "Variable scope and the LEGB rule",
            "Data structures: lists, tuples, sets, dictionaries",
            "Object-Oriented Programming: Classes & Inheritance",
            "Testing with Pytest & Debugging Workflows",
        ]
        # Video timestamp attaches to the matching topic without duplicating or moving it out of order
        assert sequenced[0]["in_video"] is True
        assert sequenced[0]["start_seconds"] == 120
        assert sequenced[1]["in_video"] is False
        assert sequenced[2]["in_video"] is True
        assert sequenced[2]["start_seconds"] == 600

        # 2) Existing unsequenced DB roadmap items also serialize ordered_topics cleanly in sequence
        User = get_user_model()
        u = User.objects.create_user(username="seq_u1", password="pw")
        rm = Roadmap.objects.create(user=u, title="AI Engineer Roadmap", total_days=14, status="Active")
        Milestone.objects.create(
            roadmap=rm,
            title="Phase 1",
            order=0,
            items=[{
                "title": "Python Fundamentals",
                "minutes": 180,
                "subtopics": [
                    "File I/O & Exception Handling",
                    "Data structures: lists, tuples, sets, dictionaries",
                    "Variable scope and the LEGB rule",
                    "Python Fundamentals: Variables, Data Types, Control Structures, Functions",
                ],
                "video_topics": [
                    {"title": "Variable scope and the LEGB rule", "start_seconds": 300, "timestamp": "05:00", "in_video": True},
                ],
            }],
        )
        meta = RoadmapSerializer(rm).data["module_meta"]["1:1"]
        ordered = meta["ordered_topics"]
        assert [o["title"] for o in ordered] == [
            "Python Fundamentals: Variables, Data Types, Control Structures, Functions",
            "Variable scope and the LEGB rule",
            "Data structures: lists, tuples, sets, dictionaries",
            "File I/O & Exception Handling",
        ]
        assert ordered[1]["in_video"] is True
        assert ordered[1]["timestamp"] == "05:00"
        assert meta["topics"] == [o["title"] for o in ordered]

    def test_stack_clarification_focused_topic_videos_rag_and_playlist_conversion(self, monkeypatch):
        from django.contrib.auth import get_user_model
        from agents.roadmap import convert_external_to_roadmap
        from knowledge.tavily import (
            build_rag_chunks,
            extract_youtube_playlist_id,
            retrieve_rag_context,
            select_focused_topic_videos,
        )

        User = get_user_model()
        u = User.objects.create_user(username="adv_coach_u1", password="pw")
        c = self._client(u)

        # 1) Multi-stack goal ("Full Stack Developer") asks stack clarification before building
        r_stack = c.post("/api/v1/chat/", {"text": "Create a Full Stack Developer roadmap"}, format="json")
        assert r_stack.status_code == 201, r_stack.content
        assert "stack" in r_stack.data["reply"].lower()
        assert any("mern" in opt.lower() for opt in (r_stack.data["options"] or []))
        assert any("python" in opt.lower() for opt in (r_stack.data["options"] or []))

        # Selecting a stack clears ambiguity & updates brief
        r_picked = c.post("/api/v1/chat/", {"text": "Python (Django / FastAPI + React)"}, format="json")
        assert r_picked.status_code == 201, r_picked.content
        assert r_picked.data["options"] == ["Confirm & Build"]

        # 2) Focused topic video search uses module-first queries and picks focused topic tutorial over 10-hr full course
        seen_queries = []

        def fake_qs(q, **kw):
            seen_queries.append(q)
            return [
                {"title": "HTML Full Course in 10 Hours (Zero to Hero 2026)", "url": "https://www.youtube.com/watch?v=FullHtml001", "content": "Complete HTML"},
                {"title": "Semantic HTML Tags & HTML SEO Explained in 12 Minutes", "url": "https://www.youtube.com/watch?v=SemSeo00002", "content": "semantic html tags header main article seo"},
            ]

        monkeypatch.setattr("knowledge.tavily.quick_search", fake_qs)
        monkeypatch.setattr(
            "knowledge.tavily.fetch_youtube_transcript",
            lambda url, max_chars=2400: (
                "Semantic HTML tags like header, nav, main, article boost accessibility and HTML SEO."
                if "SemSeo00002" in url
                else "Welcome to HTML basics variables links forms tables."
            ),
        )
        focused = select_focused_topic_videos("Semantic HTML tags & HTML SEO", module_title="HTML", goal_text="Full Stack Developer")
        assert len(focused) == 2
        assert focused[0]["video_id"] == "SemSeo00002"
        assert any("html" in q.lower() and "semantic" in q.lower() for q in seen_queries)

        # 3) RAG pipeline indexes web sources + YouTube roadmap transcripts & retrieves relevant context
        rag_chunks = build_rag_chunks(
            web_sources=[{"title": "MDN HTML Docs", "url": "https://developer.mozilla.org", "content": "Semantic HTML elements improve SEO and accessibility across browsers."}],
            youtube_roadmaps=[{"title": "2026 Full Stack Roadmap", "url": "https://www.youtube.com/watch?v=RmapVid0001", "transcript": "Start with HTML, CSS, JavaScript, then backend APIs and Postgres."}],
        )
        hits = retrieve_rag_context(rag_chunks, "HTML semantic tags SEO", top_k=2)
        assert len(hits) >= 1
        assert any("semantic" in h["text"].lower() or "html" in h["text"].lower() for h in hits)

        # 4) Playlist ID parsing + custom roadmap auto-fill enriches sequenced topics & module video
        assert extract_youtube_playlist_id("https://www.youtube.com/playlist?list=PLillGF-RfqbYeck35") == "PLillGF-RfqbYeck35"
        monkeypatch.setattr(
            "knowledge.tavily.fetch_youtube_playlist_items",
            lambda url, max_items=18: [
                {"video_id": "EpVid000001", "title": "HTML Foundations", "url": "https://www.youtube.com/watch?v=EpVid000001"},
                {"video_id": "EpVid000002", "title": "CSS Grid & Flexbox", "url": "https://www.youtube.com/watch?v=EpVid000002"},
            ],
        )
        reply, converted = convert_external_to_roadmap(
            u,
            "Build a Full Stack roadmap from this playlist https://www.youtube.com/playlist?list=PLillGF-RfqbYeck35",
        )
        assert converted is not None
        assert "converted" in reply.lower()
        ms0 = converted.milestones.first()
        assert len(ms0.items) >= 2
        assert all(len(it.get("subtopics") or []) >= 4 for it in ms0.items)

    def test_no_roadmap_returns_no_today_tasks(self):
        from django.contrib.auth import get_user_model
        from roadmaps.models import Milestone, Roadmap
        from tasks.models import DailyTask

        User = get_user_model()
        u = User.objects.create_user(username="no_rm_today_u1", password="pw")
        c = self._client(u)

        today = date.today()
        # Even if orphan/manual DailyTask rows exist for today, having no active roadmap yields no Today tasks
        DailyTask.objects.create(user=u, title="Orphan Task", date=today, minutes=60, status="Pending")

        resp_no_rm = c.get("/api/v1/tasks/week/")
        assert resp_no_rm.status_code == 200, resp_no_rm.content
        assert resp_no_rm.data["has_roadmap"] is False
        assert all(d["tasks"] == [] for d in resp_no_rm.data["days"])

        # Once an active roadmap exists, tasks from it appear on Today (archived-roadmap tasks remain excluded)
        arch_rm = Roadmap.objects.create(user=u, title="Old Archived Roadmap", total_days=14, status="Archived")
        arch_ms = Milestone.objects.create(roadmap=arch_rm, title="Old Phase", order=0, items=[{"title": "Archived Topic", "minutes": 60}])
        DailyTask.objects.create(user=u, milestone=arch_ms, title="Archived Topic", date=today, minutes=60, status="Pending")

        rm = Roadmap.objects.create(user=u, title="Python Roadmap", total_days=14, status="Active")
        ms = Milestone.objects.create(roadmap=rm, title="Phase 1", order=0, items=[{"title": "Python Basics", "minutes": 60}])
        DailyTask.objects.create(user=u, milestone=ms, title="Python Basics", date=today, minutes=60, status="Pending")

        resp_with_rm = c.get("/api/v1/tasks/week/")
        assert resp_with_rm.status_code == 200, resp_with_rm.content
        assert resp_with_rm.data["has_roadmap"] is True
        today_day = next(d for d in resp_with_rm.data["days"] if d["is_today"])
        titles = [t["title"] for t in today_day["tasks"]]
        assert "Python Basics" in titles
        assert "Archived Topic" not in titles


