"""Tests for the v2 3-agent spec (24 Nov 2026).

What they test: the spec intent set + sticky routing + onboarding
gate, the performance thresholds (exact), the roadmap time-budget
realism check, the handoff confirmation flow (a Tracker roadmap
update only happens after the user says yes twice — once to the
offer, once to the diff), the Portfolio agent's removal, the new
prompts + temperatures being wired in, and the AgentResponse
message contract. No real API key is ever used.

Run from backend/:  python -m pytest tests/test_agents_v2.py -v
"""
from datetime import date, timedelta

import pytest

from agents.contract import (
    build_agent_response,
    is_valid_agent_response,
    make_handoff,
)
from agents.graph import run_chat
from agents.roadmap import (
    check_time_budget,
    realism_note,
    skill_gap_analysis,
)
from agents.supervisor import (
    INTENT_UNCLEAR,
    ROADMAP_INTENTS,
    TRACKER_INTENTS,
    decide_route,
    spec_agent_for_intent,
    spec_intent,
)
from agents.tracker import compute_performance

pytestmark = pytest.mark.django_db

TODAY = date.today()


# ---------------------------------------------------------------------------
# Helpers (same shape as tests/test_agents.py)
# ---------------------------------------------------------------------------

def make_user(username):
    """Create a user with profile + settings rows."""
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(
        username=username, password="<redacted>", email=f"{username}@test.pk"
    )
    from profiles.models import PlanSettings, Profile

    Profile.objects.get_or_create(user=user)
    PlanSettings.objects.get_or_create(user=user)
    return user


def set_goal(user, goal, daily_minutes=60):
    """Set the user's goal + daily minutes (a real choice)."""
    from profiles.models import PlanSettings, Profile

    profile, _ = Profile.objects.get_or_create(user=user)
    profile.goal = goal
    profile.save(update_fields=["goal"])
    settings_row, _ = PlanSettings.objects.get_or_create(user=user)
    settings_row.daily_minutes = daily_minutes
    settings_row.daily_minutes_explicit = True
    settings_row.save()
    return profile


def set_profile(user, full_name="", skills=()):
    """Fill the profile's name + skills (onboarding done)."""
    from profiles.models import Profile

    profile, _ = Profile.objects.get_or_create(user=user)
    profile.full_name = full_name
    profile.skills = list(skills)
    profile.save(update_fields=["full_name", "skills"])
    return profile


def make_task(user, title, day, status="Pending"):
    """Create one DailyTask row."""
    from tasks.models import DailyTask

    return DailyTask.objects.create(
        user=user, title=title, date=day, minutes=60, status=status)


def make_tasks(user, plan):
    """Create tasks from [(days_ago, status), ...] (one per entry)."""
    for days_ago, status in plan:
        make_task(user, f"Task {days_ago}", TODAY - timedelta(days=days_ago),
                  status=status)


def make_roadmap(user):
    """Save a small 14-day roadmap for the user."""
    from agents import tools

    plan = {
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
            ]},
        ],
        "sources": {},
    }
    return tools.save_roadmap(user.id, plan)


# ---------------------------------------------------------------------------
# 1. Spec intent set + routing
# ---------------------------------------------------------------------------

class TestSpecIntents:
    """Every spec intent classifies, and maps to the right agent."""

    def test_roadmap_intents(self):
        assert spec_intent("build me a roadmap") == "NEW_ROADMAP"
        assert spec_intent("my goal is Data Analyst") == "UPDATE_PROFILE"
        assert spec_intent("I uploaded my CV") == "UPLOAD_CV"
        assert spec_intent("change milestone 2 title to X") == "EDIT_ROADMAP"
        assert spec_intent("show my roadmap") == "VIEW_ROADMAP"
        assert spec_intent("show my profile") == "VIEW_PROFILE"

    def test_tracker_intents(self):
        assert spec_intent("what should I do today?") == "TASK_STATUS"
        assert spec_intent("mark the first task done") == "MARK_DONE"
        assert spec_intent("show my daily report") == "DAILY_REPORT"
        assert spec_intent("show my weekly report") == "WEEKLY_REPORT"
        assert spec_intent("how am I doing?") == "PROGRESS_QUERY"
        assert spec_intent("what is my streak?") == "STREAK"

    def test_general_and_unclear(self):
        assert spec_intent("hello, how are you?") == "GENERAL_CHAT"
        assert spec_intent("what does a data analyst do?") == "GENERAL_CHAT"
        assert spec_intent("??") == INTENT_UNCLEAR

    def test_intent_to_agent_map(self):
        for intent in ROADMAP_INTENTS:
            assert spec_agent_for_intent(intent) == "roadmap"
        for intent in TRACKER_INTENTS:
            assert spec_agent_for_intent(intent) == "tracker"
        assert spec_agent_for_intent("GENERAL_CHAT") == "supervisor"
        assert spec_agent_for_intent("UNCLEAR") == "supervisor"


class TestDecideRoute:
    """Sticky routing, onboarding gate, then the intent map."""

    def test_sticky_agent_keeps_general_replies(self):
        state = {"active_agent": "tracker",
                 "awaiting": "weak_performance_offer"}
        assert decide_route("GENERAL_CHAT", state, True) == "tracker"
        assert decide_route("UNCLEAR", state, True) == "tracker"

    def test_clear_new_topic_breaks_the_stick(self):
        state = {"active_agent": "tracker",
                 "awaiting": "weak_performance_offer"}
        assert decide_route("NEW_ROADMAP", state, True) == "roadmap"

    def test_onboarding_gate_no_goal_no_roadmap(self):
        # A tracking ask from a user with no goal and no roadmap
        # goes to the Roadmap agent first.
        assert decide_route("TASK_STATUS", {}, False,
                            profile_ready=False) == "roadmap"

    def test_no_gate_when_profile_is_ready(self):
        # A user WITH a goal but no roadmap yet still reaches the
        # Tracker (whose reply says to build a roadmap first).
        assert decide_route("TASK_STATUS", {}, False,
                            profile_ready=True) == "tracker"

    def test_intent_map_without_stick_or_gate(self):
        assert decide_route("NEW_ROADMAP", {}, True) == "roadmap"
        assert decide_route("PROGRESS_QUERY", {}, True) == "tracker"
        assert decide_route("GENERAL_CHAT", {}, True) == "supervisor"


class TestRunChatRouting:
    """The live graph routes the spec intents end to end."""

    def test_onboarding_gate_in_chat(self):
        user = make_user("gate_user")
        result = run_chat(user, "what should I do today?")
        assert result["intent"] == "ROADMAP"
        assert "don't have a roadmap yet" in result["reply"]

    def test_unclear_message_gets_one_clarifying_question(self):
        user = make_user("unclear_user")
        result = run_chat(user, "??")
        assert result["intent"] == "GENERAL"
        assert "roadmap" in result["reply"].lower()
        assert "tasks" in result["reply"].lower()

    def test_show_my_profile_card(self):
        user = make_user("card_user")
        set_goal(user, "Frontend Developer")
        set_profile(user, full_name="Ayesha", skills=["HTML"])
        result = run_chat(user, "show my profile")
        assert result["intent"] == "ROADMAP"
        assert "readiness" in result["reply"].lower()
        assert "Frontend Developer" in result["reply"]

    def test_cv_mention_then_confirm(self):
        user = make_user("cv_user")
        set_goal(user, "Frontend Developer")
        set_profile(user, full_name="Ayesha", skills=["Python", "HTML"])
        result = run_chat(user, "I uploaded my CV")
        assert result["intent"] == "ROADMAP"
        assert "Python" in result["reply"]
        assert "right?" in result["reply"]
        confirmed = run_chat(user, "yes")
        assert "saved" in confirmed["reply"].lower()


# ---------------------------------------------------------------------------
# 2. Performance thresholds (exact, spec section 5.6)
# ---------------------------------------------------------------------------

class TestPerformanceThresholds:
    """on_track / slipping / weak, exactly as the spec defines them."""

    def test_on_track_at_75_percent_or_more(self):
        user = make_user("ontrack_user")
        make_tasks(user, [(6, "Done"), (5, "Done"), (4, "Done"),
                          (3, "Done"), (2, "Done"), (1, "Done"),
                          (0, "Pending")])
        result = compute_performance(user)
        assert result["status"] == "on_track"
        assert result["completion_rate"] == pytest.approx(85.7, abs=0.1)

    def test_slipping_at_50_to_74_percent(self):
        user = make_user("slipping_user")
        # 4 of 7 done, and the done days are the most recent ones
        # (so no run of low days pushes it to weak).
        make_tasks(user, [(6, "Pending"), (5, "Pending"),
                          (4, "Pending"), (3, "Done"), (2, "Done"),
                          (1, "Done"), (0, "Done")])
        result = compute_performance(user)
        assert result["status"] == "slipping"
        assert result["completion_rate"] == pytest.approx(57.1, abs=0.1)

    def test_slipping_on_two_consecutive_low_days(self):
        user = make_user("slipping2_user")
        # 5 of 7 done (71% — slipping by rate too), and the last
        # two days each ran under 50%.
        make_tasks(user, [(6, "Done"), (5, "Done"), (4, "Done"),
                          (3, "Done"), (2, "Done"), (1, "Pending"),
                          (0, "Pending")])
        result = compute_performance(user)
        assert result["status"] == "slipping"
        assert result["consecutive_low_days"] == 2

    def test_weak_under_50_percent_over_7_days(self):
        user = make_user("weak_rate_user")
        make_tasks(user, [(6, "Done"), (5, "Done"), (4, "Pending"),
                          (3, "Pending"), (2, "Pending"),
                          (1, "Pending"), (0, "Pending")])
        result = compute_performance(user)
        assert result["status"] == "weak"

    def test_weak_on_three_consecutive_low_days(self):
        user = make_user("weak_lowdays_user")
        # 60% overall, but the last three days all ran under 50%.
        make_tasks(user, [(6, "Done"), (6, "Done"), (5, "Done"),
                          (5, "Done"), (4, "Done"), (3, "Done"),
                          (2, "Pending"), (1, "Pending"),
                          (0, "Pending"), (0, "Pending")])
        result = compute_performance(user)
        assert result["status"] == "weak"
        assert result["consecutive_low_days"] >= 3

    def test_weak_on_four_missed_tasks_in_a_row(self):
        user = make_user("weak_missed_user")
        # 5 of 9 done (55% — not weak by rate), only today is a low
        # day, but the 4 newest tasks in a row are all missed.
        make_tasks(user, [(6, "Done"), (5, "Done"), (4, "Done"),
                          (3, "Done"), (2, "Done"), (0, "Pending"),
                          (0, "Pending"), (0, "Pending"),
                          (0, "Pending")])
        result = compute_performance(user)
        assert result["status"] == "weak"
        assert result["consecutive_missed_tasks"] == 4

    def test_no_tasks_is_not_weak(self):
        user = make_user("empty_user")
        result = compute_performance(user)
        assert result["status"] == "on_track"
        assert "no tasks" in result["patterns"][0]


# ---------------------------------------------------------------------------
# 3. Roadmap time budget + skill gap
# ---------------------------------------------------------------------------

class TestTimeBudgetAndSkillGap:
    """Realism check + gap analysis from the role's real plan data."""

    def test_budget_fits_when_time_is_enough(self):
        check = check_time_budget("Frontend Developer", 200, 120)
        assert check["fits"] is True
        assert check["total_minutes"] == 6900

    def test_budget_does_not_fit_when_squeezed(self):
        check = check_time_budget("Frontend Developer", 7, 60)
        assert check["fits"] is False
        assert check["shortfall_minutes"] > 0
        assert check["ratio"] > 10

    def test_realism_note_only_when_genuinely_impossible(self):
        # The default 84 days / 60 minutes is tight (ratio 1.37)
        # but the engine scales it to fit — no alarm.
        assert realism_note("Frontend Developer", 84, 60) == ""
        # 7 days at 60 minutes cannot hold a 115-hour plan.
        note = realism_note("Frontend Developer", 7, 60)
        assert "honest" in note.lower()
        assert "extend the timeline" in note.lower()

    def test_skill_gap_must_have_first(self):
        user = make_user("gap_user")
        set_goal(user, "Frontend Developer")
        set_profile(user, skills=["HTML"])
        analysis = skill_gap_analysis(user)
        assert analysis["goal"] == "Frontend Developer"
        assert 0 < analysis["readiness"] < 100
        assert analysis["gaps"]
        assert analysis["gaps"][0]["priority"] == "must_have"
        assert all("est_hours" in gap for gap in analysis["gaps"])

    def test_skill_gap_no_goal_no_data(self):
        user = make_user("gapless_user")
        analysis = skill_gap_analysis(user)
        assert analysis["gaps"] == []
        assert analysis["readiness"] == 0


# ---------------------------------------------------------------------------
# 4. Handoff confirmation (Tracker -> Roadmap, only after consent)
# ---------------------------------------------------------------------------

class TestHandoffConfirmation:
    """A roadmap update is requested only after the user says yes."""

    def test_handoff_needs_confirmation(self):
        from agents.conversation import request_roadmap_update

        user = make_user("handoff_user")
        handoff = request_roadmap_update(
            user, "user agreed to a roadmap adjustment",
            {"status": "weak", "completion_rate": 20.0})
        assert handoff["to"] == "roadmap"
        assert handoff["requires_user_confirmation"] is True
        assert handoff["payload"]["performance_summary"]["status"] \
            == "weak"

    def test_weak_flow_yes_then_diff_then_save(self):
        from chat.models import PendingAction
        from roadmaps.models import Roadmap

        user = make_user("weakflow_user")
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        # A weak week: 1 of 7 done.
        make_tasks(user, [(6, "Done"), (5, "Pending"), (4, "Pending"),
                          (3, "Pending"), (2, "Pending"),
                          (1, "Pending"), (0, "Pending")])
        first = run_chat(user, "how am I doing?")
        assert "Roadmap coach" in first["reply"]
        # Saying yes does NOT save anything yet — it shows the diff.
        assert Roadmap.objects.filter(user=user).count() == 1
        second = run_chat(user, "yes")
        assert "save this change" in second["reply"]
        assert Roadmap.objects.filter(user=user).count() == 1
        pending = PendingAction.objects.filter(user=user).first()
        assert pending is not None
        assert pending.action == "roadmap_revision"
        # Saying yes to the diff saves the new version.
        third = run_chat(user, "yes")
        assert "updated" in third["reply"]
        assert Roadmap.objects.filter(user=user).count() == 2
        assert Roadmap.objects.filter(user=user,
                                      status="Active").count() == 1
        assert PendingAction.objects.filter(user=user).exists() is False

    def test_weak_flow_no_means_no_update_and_no_nagging(self):
        from agents.conversation import handoff_declined_recently
        from chat.models import PendingAction

        user = make_user("weakno_user")
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        make_tasks(user, [(6, "Done"), (5, "Pending"), (4, "Pending"),
                          (3, "Pending"), (2, "Pending"),
                          (1, "Pending"), (0, "Pending")])
        first = run_chat(user, "how am I doing?")
        assert "Roadmap coach" in first["reply"]
        second = run_chat(user, "no")
        assert "No problem" in second["reply"]
        assert PendingAction.objects.filter(user=user).exists() is False
        assert handoff_declined_recently(user) is True
        # Asking again within 3 days: the offer question is NOT
        # repeated (the supportive reply may still name the coach
        # in passing — the ask itself is what must not nag).
        third = run_chat(user, "how am I doing?")
        assert "Do you want me to ask" not in third["reply"]

    def test_revision_proposal_alone_saves_nothing(self):
        from agents.roadmap import propose_revision_from_handoff
        from chat.models import PendingAction
        from roadmaps.models import Roadmap

        user = make_user("proposal_user")
        set_goal(user, "Frontend Developer")
        make_roadmap(user)
        reply = propose_revision_from_handoff(
            user, {"to": "roadmap", "reason": "weak performance",
                   "payload": {"performance_summary":
                               {"status": "weak", "completion_rate": 20.0},
                               "user_reason": "too hard"}},
            "en")
        assert "save this change" in reply
        assert Roadmap.objects.filter(user=user).count() == 1
        pending = PendingAction.objects.filter(user=user).first()
        assert pending is not None
        assert pending.params["days"] > 14
        assert pending.params["daily_minutes"] < 60


# ---------------------------------------------------------------------------
# 5. Portfolio removal + prompts + temperatures + contract
# ---------------------------------------------------------------------------

class TestPortfolioRemoved:
    """No portfolio agent, node, route or import remains."""

    def test_portfolio_module_is_gone(self):
        with pytest.raises(ModuleNotFoundError):
            import agents.portfolio  # noqa: F401

    def test_graph_has_no_portfolio_node_or_route(self):
        import agents.graph as graph_module

        assert "portfolio" not in set(graph_module._get_graph().nodes)
        assert "portfolio" not in {
            node.__name__ for node in graph_module._ROUTES.values()}

    def test_profile_intake_still_works(self):
        from agents.profile_intake import (
            extract_profile_fields,
            next_missing_field,
        )

        assert extract_profile_fields(
            "my goal is AI Engineer")["goal"] == "Ai Engineer"
        user = make_user("intake_user")
        from agents import _models

        profile = _models.get_profile(user)
        assert next_missing_field(profile) == "full_name"

    def test_profile_chat_still_asks_next_question(self):
        user = make_user("profile2_user")
        result = run_chat(user, "my goal is Data Analyst")
        assert result["intent"] == "PROFILE"
        assert "name" in result["reply"].lower()


class TestPromptsAndTemperatures:
    """The spec prompts are the live ones; temperatures are per-agent."""

    def test_prompts_are_wired_in(self):
        from agents.roadmap import ROADMAP_PROMPT
        from agents.supervisor import SUPERVISOR_PROMPT
        from agents.tracker import TRACKER_PROMPT

        assert "ROADMAP agent" in SUPERVISOR_PROMPT
        assert "TRACKER agent" in SUPERVISOR_PROMPT
        assert "never build or edit a roadmap" in SUPERVISOR_PROMPT
        assert "REALISM CHECK" in ROADMAP_PROMPT
        assert "on_track" in TRACKER_PROMPT
        assert "3 days" in TRACKER_PROMPT

    def test_temperatures_per_agent(self):
        from agents.llm import (
            AGENT_TEMPERATURES,
            _ROLE_TEMPERATURES,
            _TOOL_CALL_TEMPERATURE,
        )

        assert AGENT_TEMPERATURES == {"supervisor": 0.5,
                                      "roadmap": 0.4,
                                      "tracker": 0.3}
        assert _ROLE_TEMPERATURES == {"general": 0.5,
                                      "reasoning": 0.4}
        assert _TOOL_CALL_TEMPERATURE == 0.3

    def test_openai_chat_sends_the_right_temperature(self):
        from agents.llm import _openai_chat

        seen = {}

        def fake_post(url, payload, headers):
            seen.update(payload)
            return {"choices": [{"message": {"content": "hi"}}]}

        _openai_chat("https://example.test/v1", "key", "model",
                     "prompt", "system", http_post=fake_post)
        assert seen["temperature"] == 0.5  # supervisor default
        _openai_chat("https://example.test/v1", "key", "model",
                     "prompt", "system", temperature=0.3,
                     http_post=fake_post)
        assert seen["temperature"] == 0.3  # tracker


class TestAgentContract:
    """The AgentResponse builder only builds valid responses."""

    def test_valid_response(self):
        response = build_agent_response(
            "tracker", "handoff_requested", "Shall I ask the coach?",
            awaiting="handoff_confirmation",
            handoff=make_handoff(to="roadmap", reason="weak",
                                 payload={"status": "weak"}),
            state_changes=[])
        assert is_valid_agent_response(response) is True
        assert response["handoff"]["requires_user_confirmation"] is True

    def test_bad_agent_or_status_rejected(self):
        with pytest.raises(ValueError):
            build_agent_response("portfolio", "completed", "hi")
        with pytest.raises(ValueError):
            build_agent_response("tracker", "done", "hi")

    def test_handoff_without_target_rejected(self):
        with pytest.raises(ValueError):
            build_agent_response("tracker", "handoff_requested", "hi")
        with pytest.raises(ValueError):
            make_handoff(to="supervisor", reason="x")

    def test_invalid_dicts_detected(self):
        assert is_valid_agent_response({}) is False
        assert is_valid_agent_response({"agent": "tracker"}) is False
