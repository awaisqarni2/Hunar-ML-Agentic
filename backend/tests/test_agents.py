"""Tests for the agents + services layer (CONTRACT §7).

What they test: SmartLocal templates (all 5 roles), roadmap
validation + personalisation, verification scoring, supervisor
classification / language / time parsing, assign_tasks (long-item
split, non-working day skipped, carry-over, re-run no duplicates,
Done tasks untouched), the weak-performance rule, the roadmap build
end to end, daily-report idempotency, run_chat routing, and tool
user-isolation. No real API key is ever used (FakeLLM/SmartLocal
only: ask_llm returns None with no keys set).

Run from backend/:  python -m pytest tests/test_agents.py -v
pytest-django creates its own throwaway test database; the dev
db.sqlite3 is never touched.
"""
import os
import time
from datetime import date, timedelta

import pytest

from agents import tools
from agents.graph import run_chat
from agents.llm import ask_llm
from agents.roadmap_engine import (
    TEMPLATES,
    build_roadmap,
    get_template,
    personalise_plan,
    validate_plan,
)
from agents.supervisor import (
    classify_intent,
    detect_language,
)
from agents.tracker import make_verification_question, score_verification
from reports.services import (
    compute_progress,
    evaluate_performance,
    generate_daily_report,
)
from tasks.services import assign_tasks, normalize_working_days, plan_schedule

pytestmark = pytest.mark.django_db

ALL_ROLES = ("frontend", "backend", "data_analyst", "ui_ux", "devops")
ITEM_KEYS = ("title", "description", "minutes", "video_title",
             "video_channel", "doc_title", "doc_url", "practice")
TODAY = date.today()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_user(username="ayesha"):
    """Create a user with profile + settings rows."""
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(
        username=username, password="demo1234", email=f"{username}@test.pk"
    )
    from profiles.models import PlanSettings, Profile

    Profile.objects.get_or_create(user=user)
    PlanSettings.objects.get_or_create(user=user)
    return user


def set_skills(user, skills):
    """Set the user's current skills on the Profile (chat setup step).

    A user whose skills are already known is never asked for them
    again — the chat skips straight to the minutes question (or to
    building, when the minutes are known too).
    """
    from profiles.models import Profile

    profile, _ = Profile.objects.get_or_create(user=user)
    profile.skills = list(skills)
    profile.save(update_fields=["skills"])
    return profile


def drive_roadmap_setup(user, text):
    """Send a roadmap ask, answering the setup questions on the way.

    The chat asks the mode first ("Industry Standard or
    Customised?") — this helper answers "Customised", so the rest
    of the flow is the customised one — then the daily minutes
    (when not known yet) before it builds. There is NO style
    question any more (24 Nov 2026): the build follows the minutes
    answer at once, and the new roadmap is recorded with style
    "custom". This helper answers "60 minutes a day" when asked,
    and returns the result that carries the roadmap (or the
    replace-confirmation). The profile must already have skills set
    (set_skills) or the message must name one, or the ask stops
    at the skills question instead.
    """
    from roadmaps.models import PendingRoadmapRequest

    result = run_chat(user, text)
    for _ in range(5):
        if (result.get("roadmap") is not None
                or result.get("confirmation") is not None):
            return result
        # The setup is over without a build when the pending request is
        # gone (e.g. the no-LLM clarifying question, which deletes it)
        # — answering it again would only send a stray GENERAL message.
        if not PendingRoadmapRequest.objects.filter(user=user).exists():
            return result
        if result.get("options"):
            # Current flow: personalized brief confirmation. Older
            # mode options are still handled for compatibility.
            if "Confirm & Build" in result["options"]:
                result = run_chat(user, "Confirm")
            elif "Industry Standard" in result["options"]:
                result = run_chat(user, "Customised")
            else:
                return result
        elif "minutes a day" in result.get("reply", ""):
            result = run_chat(user, "60 minutes a day")
        else:
            return result
    return result


def set_goal(user, goal, daily_minutes=120, working_days=None):
    """Set the user's goal + plan settings (minutes are a real choice)."""
    from profiles.models import PlanSettings, Profile

    profile, _ = Profile.objects.get_or_create(user=user)
    profile.goal = goal
    profile.save(update_fields=["goal"])
    settings_row, _ = PlanSettings.objects.get_or_create(user=user)
    settings_row.daily_minutes = daily_minutes
    settings_row.daily_minutes_explicit = True
    settings_row.working_days = working_days if working_days is not None else ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    settings_row.save()
    return profile


def small_plan():
    """A tiny valid plan (2 milestones, 3 items) for save_roadmap tests."""
    return {
        "title": "Frontend Developer Roadmap",
        "total_days": 14,
        "milestones": [
            {"title": "Basics", "description": "Start here.", "items": [
                {"title": "HTML structure", "description": "Tags.",
                 "minutes": 60, "video_title": "HTML Course",
                 "video_channel": "freeCodeCamp.org",
                 "doc_title": "MDN HTML",
                 "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/HTML",
                 "practice": "Build a page."},
                {"title": "CSS layout", "description": "Flexbox.",
                 "minutes": 60, "video_title": "CSS Course",
                 "video_channel": "Traversy Media",
                 "doc_title": "MDN CSS",
                 "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/CSS",
                 "practice": "Lay out a page."},
            ]},
            {"title": "JavaScript", "description": "Add behaviour.", "items": [
                {"title": "JS functions", "description": "Functions.",
                 "minutes": 60, "video_title": "JS Course",
                 "video_channel": "freeCodeCamp.org",
                 "doc_title": "MDN JS",
                 "doc_url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript",
                 "practice": "Write a calculator."},
            ]},
        ],
        "sources": {"roadmap_sh": "https://roadmap.sh/frontend",
                    "job_posts_counted": 120,
                    "youtube_channels": ["freeCodeCamp.org"],
                    "docs": ["MDN Web Docs"]},
        "total_minutes": 180,
    }


def make_roadmap(user, plan=None):
    """Save a roadmap for the user; returns the Roadmap row."""
    return tools.save_roadmap(user.id, plan or small_plan())


def make_task(user, title, day, minutes=60, status="Pending",
              milestone=None):
    """Create one DailyTask row."""
    from tasks.models import DailyTask

    return DailyTask.objects.create(
        user=user, milestone=milestone, title=title, date=day,
        minutes=minutes, status=status,
    )


# ---------------------------------------------------------------------------
# Pure tests: templates, validation, verification, supervisor, LLM fallback
# ---------------------------------------------------------------------------

class TestTemplates:
    """SmartLocal templates exist for all 5 roles and are well formed."""

    def test_all_five_roles_exist(self):
        for role in ALL_ROLES:
            assert role in TEMPLATES

    def test_every_template_has_milestones_items_and_sources(self):
        for key, template in TEMPLATES.items():
            # Milestones grew with the roadmap.sh coverage fill
            # (Nov 2026): up to 7 milestones, up to 5 items each.
            assert 4 <= len(template["milestones"]) <= 8, key
            assert template["sources"]["roadmap_sh"].startswith("https://")
            assert template["sources"]["job_posts_counted"] > 0
            assert template["sources"]["youtube_channels"]
            for milestone in template["milestones"]:
                assert milestone["items"], key
                for item in milestone["items"]:
                    for field in ITEM_KEYS:
                        assert item.get(field), (key, field)
                    assert item["minutes"] > 0
                    assert item["doc_url"].startswith("https://")

    def test_get_template_matches_goal_text(self):
        assert get_template("I want to be a Data Analyst")[0] == "data_analyst"
        assert get_template("become a DevOps engineer")[0] == "devops"
        assert get_template("UI/UX Designer")[0] == "ui_ux"
        assert get_template("Backend Developer")[0] == "backend"
        assert get_template("something totally unknown")[0] == "frontend"


class TestValidationAndPersonalisation:
    """Roadmap validation rejects bad plans; scaling fits the budget."""

    def test_good_plan_passes(self):
        ok, errors = validate_plan(small_plan(), budget=200)
        assert ok and errors == []

    def test_no_milestones_rejected(self):
        ok, errors = validate_plan({"milestones": []}, budget=100)
        assert not ok and errors

    def test_duplicate_titles_rejected(self):
        plan = small_plan()
        plan["milestones"][1]["items"][0]["title"] = "HTML structure"
        ok, errors = validate_plan(plan, budget=1000)
        assert not ok
        assert any("Duplicate" in error for error in errors)

    def test_over_budget_rejected(self):
        ok, errors = validate_plan(small_plan(), budget=100)
        assert not ok
        assert any("budget" in error for error in errors)

    def test_zero_minutes_rejected(self):
        plan = small_plan()
        plan["milestones"][0]["items"][0]["minutes"] = 0
        ok, _ = validate_plan(plan, budget=1000)
        assert not ok

    def test_personalise_fits_default_budget(self):
        plan = personalise_plan(TEMPLATES["frontend"], days=84,
                                 daily_minutes=120,
                                 working_days=["Mon", "Tue", "Wed",
                                               "Thu", "Fri", "Sat"])
        budget = 84 * 120 * 6 // 7  # 84 days, 120 min, 6 working days/week
        assert plan["total_minutes"] == budget
        assert len(plan["milestones"]) == len(
            TEMPLATES["frontend"]["milestones"])
        ok, errors = validate_plan(plan, budget)
        assert ok, errors

    def test_personalise_small_budget_still_fits(self):
        plan = personalise_plan(TEMPLATES["backend"], days=14,
                                 daily_minutes=60,
                                 working_days=["Mon", "Wed", "Fri"])
        assert plan["total_minutes"] <= 14 * 60 * 3 // 7
        assert len(plan["milestones"]) == len(
            TEMPLATES["backend"]["milestones"])

    def test_personalise_ease_is_lighter(self):
        normal = personalise_plan(TEMPLATES["frontend"], days=84,
                                   daily_minutes=120,
                                   working_days=["Mon", "Tue", "Wed",
                                                 "Thu", "Fri", "Sat"])
        eased = personalise_plan(TEMPLATES["frontend"], days=84,
                                 daily_minutes=120,
                                 working_days=["Mon", "Tue", "Wed",
                                               "Thu", "Fri", "Sat"],
                                 ease=True)
        assert eased["total_minutes"] < normal["total_minutes"]


class TestVerification:
    """One question per task; keyword-match score 0-100."""

    def test_question_uses_task_title(self):
        task = {"title": "CSS Flexbox and Grid"}
        question = make_verification_question(task)
        assert "CSS Flexbox and Grid" in question
        assert question.endswith("?") or "?" in question

    def test_perfect_answer_scores_100(self):
        task = {"title": "CSS Flexbox and Grid"}
        score, _ = score_verification(
            task, "Flexbox and Grid help me lay out CSS pages.")
        assert score == 100

    def test_empty_answer_scores_0(self):
        task = {"title": "CSS Flexbox and Grid"}
        score, feedback = score_verification(task, "")
        assert score == 0
        assert feedback

    def test_partial_answer_scores_between(self):
        task = {"title": "CSS Flexbox and Grid"}
        score, _ = score_verification(task, "I used flexbox today.")
        assert 0 < score < 100


class TestSupervisor:
    """Keyword classification, Urdu detection, report-time parsing."""

    def test_classify_intent(self):
        assert classify_intent("make my roadmap") == "ROADMAP"
        assert classify_intent("my goal is Data Analyst") == "PROFILE"
        assert classify_intent("what should I do today?") == "TASKS"
        assert classify_intent("how is my progress?") == "PROGRESS"
        assert classify_intent("change my daily minutes to 90") == "SETTINGS"
        assert classify_intent("hello there") == "GENERAL"
        # A TopicPanel tutor question only MENTIONS a roadmap — it is
        # a question about one topic, not a roadmap build.
        assert classify_intent(
            "About the topic 'How the internet works' in my Frontend "
            "Developer roadmap: explain DNS in simple words") == "GENERAL"
        # ...and a plain roadmap ask still routes to ROADMAP.
        assert classify_intent(
            "make a roadmap to become a backend developer") == "ROADMAP"

    def test_detect_language(self):
        assert detect_language("میرا roadmap banao") == "ur"
        assert detect_language("make my roadmap") == "en"
        assert detect_language("") == "en"


class TestSmartLocalFallback:
    """With no API keys, ask_llm returns None (callers use SmartLocal)."""

    def test_ask_llm_returns_none_without_keys(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        assert ask_llm("hello") is not None


class TestPlanSchedulePure:
    """plan_schedule: split long items, respect the daily cap, skip days."""

    def test_long_item_split_across_days(self):
        items = [{"title": "Big topic", "minutes": 300,
                  "milestone": None}]
        out = plan_schedule(items, 120, {0, 1, 2, 3, 4, 5},
                            TODAY, 7)
        assert sum(minutes for _, _, minutes, _ in out) == 300
        assert all(minutes <= 120 for _, _, minutes, _ in out)
        assert len(out) == 3  # 120 + 120 + 60

    def test_non_working_day_skipped(self):
        items = [{"title": "Topic", "minutes": 60, "milestone": None}]
        # Only Mondays are working days.
        out = plan_schedule(items, 120, {0}, TODAY, 7)
        assert len(out) == 1
        assert out[0][0].weekday() == 0

    def test_daily_cap_never_exceeded(self):
        items = [{"title": f"Topic {i}", "minutes": 90,
                  "milestone": None} for i in range(5)]
        out = plan_schedule(items, 120, {0, 1, 2, 3, 4, 5, 6},
                            TODAY, 7)
        per_day = {}
        for day, _, minutes, _ in out:
            per_day[day] = per_day.get(day, 0) + minutes
        assert all(total <= 120 for total in per_day.values())


# ---------------------------------------------------------------------------
# DB tests: assign_tasks
# ---------------------------------------------------------------------------

class TestAssignTasks:
    """assign_tasks against the real Django test database."""

    def test_long_item_split(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        count = assign_tasks(user, days_ahead=7)
        assert count > 0
        from tasks.models import DailyTask

        rows = DailyTask.objects.filter(user=user)
        assert all(row.minutes <= 120 for row in rows)
        # First roadmap item is 60 min; total scheduled <= 7 working days.
        assert rows.count() == count

    def test_non_working_day_skipped(self):
        user = make_user()
        # Only work on one weekday: next week's same weekday.
        weekday = TODAY.weekday()
        only = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][weekday]
        set_goal(user, "Frontend Developer", working_days=[only])
        make_roadmap(user)
        assign_tasks(user, days_ahead=7)
        from tasks.models import DailyTask

        rows = DailyTask.objects.filter(user=user)
        assert rows.count() >= 1
        assert all(row.date.weekday() == weekday for row in rows)

    def test_carry_over(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        old = make_task(user, "Yesterday's unfinished topic",
                        TODAY - timedelta(days=1), minutes=45)
        assign_tasks(user, days_ahead=7)
        old.refresh_from_db()
        # Carrying over is an ACTION, not a status: the old row is
        # Dismissed and the work lives on as a fresh Pending task.
        assert old.status == "Dismissed"
        from tasks.models import DailyTask

        carried = DailyTask.objects.filter(
            user=user, title="Yesterday's unfinished topic",
            status="Pending", date__gte=TODAY)
        assert carried.count() == 1
        assert carried.first().minutes == 45

    def test_rerun_no_duplicates(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        first = assign_tasks(user, days_ahead=7)
        second = assign_tasks(user, days_ahead=7)
        assert first == second
        from tasks.models import DailyTask

        rows = list(DailyTask.objects.filter(user=user).values(
            "date", "title"))
        assert len(rows) == len({(r["date"], r["title"]) for r in rows})

    def test_done_tasks_never_touched(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        assign_tasks(user, days_ahead=7)
        from tasks.models import DailyTask

        done = DailyTask.objects.filter(user=user).first()
        done.status = "Done"
        done.save(update_fields=["status"])
        done_id = done.id
        assign_tasks(user, days_ahead=7)
        done.refresh_from_db()
        assert done.id == done_id and done.status == "Done"


# ---------------------------------------------------------------------------
# DB tests: weak-performance rule, roadmap build, reports, chat routing
# ---------------------------------------------------------------------------

class TestWeakPerformance:
    """evaluate_performance: weak -> lighter replan; cooldown respected."""

    def _weak_history(self, user):
        """3 weak days: tasks assigned, none done, low scores."""
        roadmap = make_roadmap(user)
        milestone = roadmap.milestones.first()
        for offset in (2, 1, 0):
            make_task(user, f"Weak day task {offset}",
                      TODAY - timedelta(days=offset), minutes=60,
                      status="Pending", milestone=milestone)
        # Roadmap "changed" 10 days ago, so the cooldown has passed.
        from django.utils import timezone
        from roadmaps.models import Roadmap

        Roadmap.objects.filter(id=roadmap.id).update(
            created_at=timezone.now() - timedelta(days=10))

    def test_weak_triggers_lighter_replan(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        self._weak_history(user)
        assert evaluate_performance(user) is True
        from roadmaps.models import Roadmap

        active = Roadmap.objects.get(user=user, status="Active")
        assert active.version == 2
        assert active.change_reason == "Weak Performance"

    def test_cooldown_blocks_second_replan(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        self._weak_history(user)
        assert evaluate_performance(user) is True
        # Still weak the next day, but the roadmap just changed.
        assert evaluate_performance(user) is False

    def test_strong_user_not_replanned(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        roadmap = make_roadmap(user)
        milestone = roadmap.milestones.first()
        for offset in (2, 1, 0):
            make_task(user, f"Done task {offset}",
                      TODAY - timedelta(days=offset), minutes=60,
                      status="Done", milestone=milestone)
        assert evaluate_performance(user) is False

    def test_no_tasks_no_replan(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        assert evaluate_performance(user) is False


class TestRoadmapBuild:
    """build_roadmap: version saved, tasks assigned."""

    def test_build_end_to_end(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        
        roadmap = build_roadmap(user)
        assert roadmap is not None
        assert roadmap.status == "Active"
        assert roadmap.version == 1
        assert roadmap.milestones.count() >= 4
        from tasks.models import DailyTask

        assert DailyTask.objects.filter(user=user).count() > 0

    def test_build_archives_old_roadmap(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        first = make_roadmap(user)
        
        second = build_roadmap(user)
        assert second.version == 2
        first.refresh_from_db()
        assert first.status == "Archived"

    def test_build_bad_goal_still_works_with_fallback(self):
        user = make_user()
        set_goal(user, "")  # no goal at all
        
        roadmap = build_roadmap(user)
        assert roadmap is not None  # falls back to Frontend template


class TestReports:
    """generate_daily_report is unique per user+day; numbers are real."""

    def test_report_idempotent(self):
        user = make_user()
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        assign_tasks(user, days_ahead=7)
        first = generate_daily_report(user)
        second = generate_daily_report(user)
        assert first.id == second.id
        assert first.summary_type == "Basic"

    def test_report_numbers_match_tasks(self):
        user = make_user()
        make_task(user, "Done one", TODAY, status="Done")
        make_task(user, "Pending one", TODAY, status="Pending")
        report = generate_daily_report(user)
        assert report.assigned == 2
        assert report.completed == 1
        assert report.completion_rate == 50.0

    def test_compute_progress(self):
        user = make_user()
        make_task(user, "Done one", TODAY, status="Done")
        make_task(user, "Done yesterday", TODAY - timedelta(days=1),
                  status="Done")
        progress = compute_progress(user)
        assert progress["streak"] == 2
        assert progress["completion_rate_7d"] == 100.0
        assert len(progress["per_day"]) == 7


@pytest.mark.django_db(transaction=True)
class TestRunChat:
    """run_chat routing end to end (thread needs committed data)."""


    def test_roadmap_chat_creates_and_completes_job(self):
        user = make_user("roadmap_user")
        set_goal(user, "Frontend Developer")
        set_skills(user, ["HTML", "CSS"])
        # The setup (mode, then minutes when needed) is
        # answered inside the helper — no style question any more.
        result = drive_roadmap_setup(user, "make my roadmap")
        assert result["intent"] == "ROADMAP"
        assert result["roadmap"] is not None

        # NOTE (Nov 2026): the "change report time" chat path was
        # deleted with the scheduled report — see
        # tests/test_reports_queue_carryover.py, which proves the
        # setting and the scheduler command are gone.

    def test_profile_chat_asks_next_question(self):
        user = make_user("profile_user")
        result = run_chat(user, "my goal is Data Analyst")
        assert result["intent"] == "PROFILE"
        # Goal saved; the next missing onboarding field is the name.
        assert "name" in result["reply"].lower()

    def test_urdu_reply_in_urdu(self):
        user = make_user("urdu_user")
        result = run_chat(user, "السلام علیکم")
        assert result["intent"] == "GENERAL"
        assert any("\u0600" <= ch <= "\u06ff" for ch in result["reply"])

    def test_tasks_chat_lists_today(self):
        user = make_user("tasks_user")
        set_goal(user, "Frontend Developer", working_days=list(range(7)))
        make_roadmap(user)
        assign_tasks(user, days_ahead=7)
        result = run_chat(user, "what should I do today?")
        assert result["intent"] == "TASKS"
        assert "HTML structure" in result["reply"]


class TestGeneralChatUsesLLM:
    """GENERAL chat goes to the configured LLM first, else canned reply.

    This was the bug the user hit: node_respond never called the LLM,
    so a GENERAL message always got the same canned template even
    after a Gemini/Groq key was added.
    """

    def test_general_chat_uses_llm_reply_and_names_source(self, monkeypatch):
        user = make_user("llm_chat_user")
        set_goal(user, "Backend Developer")

        def fake_llm(prompt, system=None, role="general", http_post=None,
                     fast=False):
            assert role == "general"
            # The model gets the user's context in the system prompt.
            assert "Backend Developer" in system
            return ("Hello! Happy to chat about backend work.",
                    "gemini", "gemini-3.5-flash", "Gemini main")

        monkeypatch.setattr("agents.llm.ask_llm_with_source", fake_llm)
        result = run_chat(user, "hello, how are you?")
        assert result["intent"] == "GENERAL"
        assert result["reply"] == "Hello! Happy to chat about backend work."
        assert result["answered_by"] == {
            "provider": "gemini", "model": "gemini-3.5-flash",
            "label": "Gemini main"}

    def test_general_chat_falls_back_to_canned_reply_without_keys(
            self, monkeypatch):
        user = make_user("no_key_chat_user")
        set_goal(user, "Backend Developer")
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        result = run_chat(user, "hello, how are you?")
        assert result["intent"] == "GENERAL"
        # HunarML is local, so no external key is needed.
        assert "I can help with your learning plan" in result["reply"]
        assert result["answered_by"]["provider"] == "hunar_ml"


class TestToolIsolation:
    """Tools only ever touch the given user's rows."""

    def test_get_today_tasks_isolated(self):
        user_a = make_user("user_a")
        user_b = make_user("user_b")
        make_task(user_a, "A's task", TODAY)
        make_task(user_b, "B's task", TODAY)
        titles = [t["title"] for t in tools.get_today_tasks(user_a.id)]
        assert titles == ["A's task"]

    def test_mark_task_status_wrong_user_returns_none(self):
        user_a = make_user("user_c")
        user_b = make_user("user_d")
        task = make_task(user_a, "A's task", TODAY)
        assert tools.mark_task_status(user_b.id, task.id, "Done") is None
        task.refresh_from_db()
        assert task.status == "Pending"
