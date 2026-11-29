"""Regression tests for the Part 1 Hunar fixes (Nov 2026).

(1a) Custom builds failing with "API rate limit reached": the LLM
router used to fail over the instant a config hit a 429, with no
wait — with a single saved key the call died in milliseconds,
and the build's fallback draft then hammered the same key again
with no delay. The router now retries the LAST config once after
a short sleep; Tavily retries one 429 search the same way; and a
rate-limited rebuild falls back to the user's own current roadmap
instead of failing outright.
(1b) Days not covering all important topics: apply_style("custom")
with no focus words kept only the FIRST item of each milestone
(a Frontend build went from 28 topics to 7) — the plan itself
was gutted before the days were ever derived. "Custom" with
nothing to filter by now keeps the whole plan.
(1c) Missed days: a past day's unfinished topics now roll into
the next working day in the same milestone (marked carried) and
the missed day is marked skipped/carried — derived from the same
task state the carry-over popup reads, so the two never conflict.

No real API key or network is ever used: the LLM provider call
and the Tavily HTTP layer are stubbed, and builds are given
research directly. Sleeping is stubbed too (a test must never
wait out a real backoff).
"""
import json
import time
from datetime import date as _date
from datetime import timedelta as _timedelta

import pytest

from agents.llm import ProviderError, ask_llm_with_source, last_llm_error
from agents.roadmap_engine import (
    TEMPLATES,
    apply_style,
    build_roadmap,
)
from knowledge import tavily as tavily_module
from knowledge.tavily import research_with_tavily
from roadmaps.models import Milestone, Roadmap
from tasks.models import DailyTask
from tasks.services import roadmap_day_plan
from tests.test_agents import make_user, set_goal, set_skills
from tests.test_day_overflow import _missing_titles
from tests.test_llm_providers import _make_config
from tests.test_rag_actions import _logged_in_client, _milestones
from tests.test_roadmap_agent_v3 import _module, _research, _valid_doc

pytestmark = pytest.mark.django_db(transaction=True)

TODAY = _date.today()
WORKING = {0, 1, 2, 3, 4, 5}  # Mon-Sat, the default working days


@pytest.fixture(autouse=True)
def _no_env_keys(monkeypatch):
    """No env keys leak into the router: tests use DB configs only.

    The router tries DB configs first, then env keys — an env key
    set on the machine would add a second config and change which
    config is "last" (and so which one gets the rate-limit retry).
    """
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


@pytest.fixture
def _no_sleep(monkeypatch):
    """Backoff sleeps become instant (recorded, never waited out)."""
    calls = []
    monkeypatch.setattr(time, "sleep", lambda seconds: calls.append(seconds))
    return calls


def _phases_doc():
    """A valid phases doc with DISTINCT topics per module.

    Two phases x three modules, four topics each — 24 distinct
    topics — so a coverage test can tell a lost topic from a kept
    one. (The shared _valid_doc repeats the same four topics in
    every module, which would hide a dropped module.) Every
    resource uses an ALLOWED_URLS link from _research().
    """
    doc = _valid_doc()
    phases = []
    for phase_no in (1, 2):
        modules = []
        for mod_no in (1, 2, 3):
            name = f"Module {phase_no}-{mod_no}"
            topics = [f"{name} topic {i}" for i in (1, 2, 3, 4)]
            modules.append(_module(mod_no, name, hours=6,
                                   topics=topics))
        phases.append({
            "phase_number": phase_no,
            "title": f"Phase {phase_no}",
            "description": f"Phase {phase_no} of the plan.",
            "duration_weeks": 4,
            "modules": modules,
        })
    doc["phases"] = phases
    doc["estimated_duration_weeks"] = 8
    return doc


def _stub_llm(monkeypatch, fake_call_provider):
    """Route every LLM call through the fake provider call."""
    monkeypatch.setattr("agents.llm.call_provider", fake_call_provider)


def _day_subtopics(user, roadmap):
    """{topic titles shown on days} via the day plan + item lists."""
    from agents.roadmap_engine import item_subtopics_list

    plan = roadmap_day_plan(user, roadmap)
    seen = set()
    items_by_id = {}
    for milestone in _milestones(roadmap):
        for index, item in enumerate(milestone.items or []):
            items_by_id[(milestone.id, index)] = item
    for milestone_id, days in plan.items():
        for day in days:
            for topic in day["topics"]:
                item = items_by_id.get(
                    (milestone_id, topic["item_index"]))
                if item is not None:
                    seen.update(item_subtopics_list(item))
    return seen


# ---------------------------------------------------------------------------
# (1a) The router: backoff + one retry on a rate limit
# ---------------------------------------------------------------------------

def test_router_retries_rate_limit_once_then_succeeds(
        monkeypatch, _no_sleep):
    """A 429 on the only config is retried once, after a sleep."""
    _make_config(label="Groq main", priority=1)
    calls = []

    def fake_call_provider(config, prompt, system=None, role="general",
                           **kwargs):
        calls.append(config.label)
        if len(calls) == 1:
            raise ProviderError("rate_limit", "HTTP 429: quota reached")
        return "Hello after the limit"

    _stub_llm(monkeypatch, fake_call_provider)
    text, provider, _model, label = ask_llm_with_source(
        "Say hello", role="general")
    assert text == "Hello after the limit"
    assert label == "Groq main"
    assert len(calls) == 2, "one retry, not a loop"
    assert _no_sleep == [2], "one short backoff before the retry"


def test_router_all_configs_rate_limited_returns_none(
        monkeypatch, _no_sleep):
    """429 on every config: None (never a crash), error recorded."""
    _make_config(label="Groq main", priority=1)
    calls = []

    def always_429(config, prompt, system=None, role="general",
                   **kwargs):
        calls.append(1)
        raise ProviderError("rate_limit", "HTTP 429")

    _stub_llm(monkeypatch, always_429)
    text, provider, _model, _label = ask_llm_with_source(
        "Hi", role="general")
    assert text is None and provider is None
    assert len(calls) == 2, "first try + exactly one retry"
    assert _no_sleep == [2]
    error = last_llm_error()
    assert error is not None and error["kind"] == "rate_limit"


def test_router_failover_still_immediate_for_first_config(
        monkeypatch, _no_sleep):
    """A 429 on the FIRST config still fails over at once (no wait).

    The backoff is only for the last config — a different key may
    still have quota, so waiting before trying it would be pure
    delay. (This guards the existing failover test's timing.)
    """
    first = _make_config(label="Groq main", priority=1)
    _make_config(label="Groq backup", priority=2)

    def fake_call_provider(config, prompt, system=None, role="general",
                           **kwargs):
        if config.id == first.id:
            raise ProviderError("rate_limit", "HTTP 429: quota reached")
        return "Hello from backup"

    _stub_llm(monkeypatch, fake_call_provider)
    text, _provider, _model, label = ask_llm_with_source(
        "Say hello", role="general")
    assert text == "Hello from backup"
    assert label == "Groq backup"
    assert _no_sleep == [], "failover must not sleep first"


def test_tavily_search_429_retried_once_then_succeeds(
        monkeypatch, _no_sleep):
    """A 429 on the first Tavily search is retried once, then works."""
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")
    search_calls = []

    def fake_post(url, payload, api_key):
        if url.endswith("/search"):
            search_calls.append(payload["query"])
            if len(search_calls) == 1:
                return 429, None  # the transient burst
            number = len(search_calls)
            return 200, {"results": [{
                "title": f"Guide {number}",
                "url": f"https://example{number}.com/guide",
                "content": "Real guide text.",
                "score": 1,
            }]}
        return 200, {"results": []}  # extract: no full text

    monkeypatch.setattr(tavily_module, "_post_json", fake_post)
    result = research_with_tavily("Quantum Computing")
    assert len(search_calls) == 6, "5 queries + exactly one retry"
    assert _no_sleep == [2], "one short breather before the retry"
    assert len(result["sources"]) == 5
    assert all(entry["status"] == "used"
               for entry in result["sources_used"]
               if entry["url"].endswith("/search"))


# ---------------------------------------------------------------------------
# (1a) The build: 429 then success, and 429 everywhere -> clear error
# ---------------------------------------------------------------------------

def _build_user(username):
    """A user with a goal no template covers, ready for an LLM build."""
    user = make_user(username)
    set_goal(user, "Quantum Computing", daily_minutes=60)
    set_skills(user, [])
    return user


def test_custom_build_succeeds_after_one_rate_limit(
        monkeypatch, _no_sleep):
    """One 429 mid-build no longer fails a custom build."""
    _make_config(label="Groq main", priority=1)
    user = _build_user("p1a_retry")
    doc = json.dumps(_phases_doc())
    calls = []

    def fake_call_provider(config, prompt, system=None, role="general",
                           **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise ProviderError("rate_limit", "HTTP 429: quota reached")
        return doc

    _stub_llm(monkeypatch, fake_call_provider)
    roadmap = build_roadmap(user, goal="Quantum Computing", days=28,
                            style="custom", research=_research())
    assert roadmap is not None
    assert len(calls) == 2, "the retry answered; no extra drafts"
    assert _no_sleep == [2]
    assert _missing_titles(user, roadmap) == []


def test_custom_build_all_rate_limited_fails_clearly(
        monkeypatch, _no_sleep):
    """429 on every key: a clear message, no crash, no fake roadmap."""
    _make_config(label="Groq main", priority=1)
    user = _build_user("p1a_all429")

    def always_429(config, prompt, system=None, role="general",
                   **kwargs):
        raise ProviderError("rate_limit", "HTTP 429")

    _stub_llm(monkeypatch, always_429)
    with pytest.raises(ValueError) as excinfo:
        build_roadmap(user, goal="Quantum Computing", days=28,
                      style="custom", research=_research())
    assert "rate-limit" in str(excinfo.value)
    assert Roadmap.objects.filter(user=user).count() == 0, \
        "a failed build must not fabricate a roadmap"
    assert last_llm_error()["kind"] == "rate_limit"


def test_rate_limit_falls_back_to_users_own_roadmap(
        monkeypatch, _no_sleep):
    """Rate-limited rebuild: keep the user's own plan, say so.

    The user already has a Quantum Computing roadmap; the live
    draft is rate-limited, so the rebuild keeps their existing
    plan (as a new version) and labels it honestly in the summary
    — instead of erroring out.
    """
    _make_config(label="Groq main", priority=1)
    user = _build_user("p1a_fallback")
    doc = json.dumps(_phases_doc())

    def answering_provider(config, prompt, system=None, role="general",
                           **kwargs):
        return doc

    _stub_llm(monkeypatch, answering_provider)
    first = build_roadmap(user, goal="Quantum Computing", days=28,
                          style="custom", research=_research())
    first_items = [item["title"] for milestone in _milestones(first)
                   for item in milestone.items or []]
    assert len(first_items) == 6

    def always_429(config, prompt, system=None, role="general",
                   **kwargs):
        raise ProviderError("rate_limit", "HTTP 429")

    _stub_llm(monkeypatch, always_429)
    research = _research()
    research["user_roadmap"] = {
        "title": first.title,
        "milestones": [{"title": milestone.title,
                        "items": milestone.items or []}
                       for milestone in _milestones(first)],
    }
    second = build_roadmap(user, goal="Quantum Computing", days=28,
                           style="custom", research=research)
    assert second is not None and second.id != first.id
    kept = [item["title"] for milestone in _milestones(second)
            for item in milestone.items or []]
    assert kept == first_items, "the existing plan is kept, as-is"
    assert "rate-limited" in (second.change_summary or "")


# ---------------------------------------------------------------------------
# (1b) Every important topic reaches a day
# ---------------------------------------------------------------------------

def test_apply_style_custom_without_focus_keeps_everything():
    """\"Custom\" with no focus words is the whole plan, not a filter."""
    template = TEMPLATES["frontend"]
    detailed = sum(len(m["items"]) for m in template["milestones"])
    assert detailed == 28
    for focus in ([], None):
        kept = apply_style(template, "custom", focus)
        assert sum(len(m["items"]) for m in kept["milestones"]) == 28
        assert all(m["items"] for m in kept["milestones"])
    # With real focus words the old behaviour stays: matching
    # items only, never an emptied milestone.
    focused = apply_style(template, "custom", ["react"])
    focused_count = sum(len(m["items"])
                        for m in focused["milestones"])
    assert 0 < focused_count < 28
    assert all(m["items"] for m in focused["milestones"])


def test_custom_template_build_keeps_every_topic_on_a_day():
    """A custom Frontend build: all 28 topics, all on a day.

    The old code kept 1 item per milestone here (28 -> 7) — the
    days were fine, the plan was gutted before they were derived.
    """
    user = make_user("p1b_template")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    set_skills(user, [])
    roadmap = build_roadmap(user, goal="Frontend Developer", days=84,
                            style="custom", custom_requirements="",
                            research=_research())
    total = sum(len(m.items or []) for m in _milestones(roadmap))
    assert total == 28
    assert _missing_titles(user, roadmap) == []


def test_llm_drafted_plan_covers_every_module_topic(monkeypatch):
    """A stubbed-LLM phases build: every module topic is on a day.

    24 distinct topics (2 phases x 3 modules x 4 topics): each
    one must appear as a sub-topic on some day, and each of the 6
    modules must appear as a day topic — none lost, none left in
    the plan without a day.
    """
    _make_config(label="Groq main", priority=1)
    user = _build_user("p1b_llm")
    doc = json.dumps(_phases_doc())

    def answering_provider(config, prompt, system=None, role="general",
                           **kwargs):
        return doc

    _stub_llm(monkeypatch, answering_provider)
    roadmap = build_roadmap(user, goal="Quantum Computing", days=28,
                            style="custom", research=_research())
    planned_items = [f"Module {p}-{m}" for p in (1, 2)
                     for m in (1, 2, 3)]
    plan = roadmap_day_plan(user, roadmap)
    day_titles = {t["title"] for days in plan.values() for d in days
                  for t in d["topics"]}
    assert set(planned_items) <= day_titles
    planned_topics = {f"Module {p}-{m} topic {i}"
                      for p in (1, 2) for m in (1, 2, 3)
                      for i in (1, 2, 3, 4)}
    assert planned_topics <= _day_subtopics(user, roadmap), \
        "every planned module topic is on a day"


# ---------------------------------------------------------------------------
# (1c) Missed days roll forward (and only when they should)
# ---------------------------------------------------------------------------

def _past_roadmap(user, start_offset_days, total_days, items):
    """A roadmap starting `start_offset_days` ago, with raw items.

    Items are (title, minutes) pairs on ONE milestone, so the
    roll-forward target is always in the same milestone.
    """
    roadmap = Roadmap.objects.create(
        user=user, title="Past Roadmap", total_days=total_days,
        version=1, status="Active", style="detailed")
    start = TODAY - _timedelta(days=start_offset_days)
    milestone = Milestone.objects.create(
        roadmap=roadmap, title="Milestone One", order=0,
        start_date=start,
        end_date=start + _timedelta(days=total_days - 1),
        items=[{"title": title, "description": "", "minutes": minutes,
                "video_title": "", "video_channel": "", "doc_title": "",
                "doc_url": "", "practice": ""}
               for title, minutes in items])
    return roadmap, milestone


def _flat_days(user, roadmap):
    """All days of the plan, in day-number order, with milestone ids."""
    plan = roadmap_day_plan(user, roadmap)
    flat = [(mid, day) for mid, days in plan.items() for day in days]
    flat.sort(key=lambda pair: pair[1]["day_number"])
    return flat


def _find_rolled_missed_day(user, roadmap):
    """A missed day the roll already moved, + its target + titles.

    Returns (milestone_id, missed day, target day, [(title,
    minutes), ...]) or None. The roll runs on every read — even
    with no tasks yet, a past day's unfinished topics count as
    owed and move — so the missed day is found FROM the roll
    itself: a day with status "carried", whose topics sit on the
    target day with carried_from_day pointing back at it. The
    tests then create real tasks for those titles (Pending / Done
    / Dismissed) and re-read, to prove the task state drives the
    roll — not the mere absence of tasks.
    """
    flat = _flat_days(user, roadmap)
    by_number = {day["day_number"]: (mid, day) for mid, day in flat}
    for mid, day in flat:
        if day.get("status") != "carried":
            continue
        target_no = day.get("carried_to_day")
        if target_no is None or target_no not in by_number:
            continue
        _tmid, target = by_number[target_no]
        titles = [(t["title"], t["minutes"])
                  for t in target["topics"]
                  if t.get("carried")
                  and t.get("carried_from_day") == day["day_number"]]
        if titles:
            return mid, day, target, titles
    return None


def _make_tasks(user, milestone, on_date, topics, status):
    """Tasks for (title, minutes) pairs, dated `on_date`."""
    for title, minutes in topics:
        DailyTask.objects.create(
            user=user, milestone=milestone, title=title,
            date=on_date, minutes=minutes, status=status)


def test_missed_day_rolls_forward_to_next_day():
    """A missed day's topics land on the next day, marked carried."""
    user = make_user("p1c_roll")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    roadmap, milestone = _past_roadmap(
        user, 3, 7, [(f"Topic {i}", 60) for i in range(1, 6)])
    found = _find_rolled_missed_day(user, roadmap)
    assert found is not None, "the fixture must have a rolled day"
    _mid, missed, target, titles = found
    missed_date = missed["date"]
    missed_number = missed["day_number"]
    target_number = target["day_number"]
    target_date = target["date"]
    # The roll above was driven by "no tasks yet" — now give it
    # real Pending tasks for the missed day, and prove the roll
    # stands on the task state, not on the absence of tasks.
    _make_tasks(user, milestone, missed_date, titles,
                DailyTask.Status.PENDING)

    flat = _flat_days(user, roadmap)
    by_number = {day["day_number"]: day for _m, day in flat}
    missed_after = by_number[missed_number]
    assert missed_after["topics"] == [], \
        "the missed day keeps no unfinished topics"
    assert missed_after.get("status") == "carried"
    assert missed_after.get("carried_to_day") == target_number
    target_after = by_number[target_number]
    assert target_after["date"] == target_date, "dates never shift"
    carried = [t for t in target_after["topics"]
               if t.get("carried")
               and t.get("carried_from_day") == missed_number]
    assert {t["title"] for t in carried} == \
        {title for title, _minutes in titles}, \
        "the missed topics are on the next day, marked carried"
    # The day numbers still run 1..total_days, gapless — the roll
    # moves topics, never renumbers days.
    assert [d["day_number"] for _m, d in flat] == list(range(1, 8))


def test_done_day_does_not_roll():
    """A day whose tasks are Done is finished, not missed."""
    user = make_user("p1c_done")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    roadmap, milestone = _past_roadmap(
        user, 3, 7, [(f"Topic {i}", 60) for i in range(1, 6)])
    found = _find_rolled_missed_day(user, roadmap)
    assert found is not None
    _mid, missed, _target, titles = found
    _make_tasks(user, milestone, missed["date"], titles,
                DailyTask.Status.DONE)

    flat = _flat_days(user, roadmap)
    day = next(d for _m, d in flat
               if d["day_number"] == missed["day_number"])
    assert {t["title"] for t in day["topics"]} == \
        {title for title, _minutes in titles}, \
        "done topics stay on their day"
    assert day.get("status") != "carried"
    assert not any(t.get("carried_from_day") == missed["day_number"]
                   for _m, d in flat for t in d["topics"])


def test_declined_day_does_not_roll():
    """A day the user declined in the popup must not roll again."""
    user = make_user("p1c_decline")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    roadmap, milestone = _past_roadmap(
        user, 3, 7, [(f"Topic {i}", 60) for i in range(1, 6)])
    found = _find_rolled_missed_day(user, roadmap)
    assert found is not None
    _mid, missed, _target, titles = found
    # Declined = Dismissed with no Pending copy anywhere (what
    # POST /tasks/<id>/carryover/ {"action": "decline"} does).
    _make_tasks(user, milestone, missed["date"], titles,
                DailyTask.Status.DISMISSED)

    flat = _flat_days(user, roadmap)
    day = next(d for _m, d in flat
               if d["day_number"] == missed["day_number"])
    assert {t["title"] for t in day["topics"]} == \
        {title for title, _minutes in titles}, \
        "declined topics stay on their day"
    assert day.get("status") != "carried"
    assert not any(t.get("carried_from_day") == missed["day_number"]
                   for _m, d in flat for t in d["topics"])


def test_missed_day_older_than_window_does_not_roll():
    """A missed day from 10+ days ago stays as history, never piled on."""
    user = make_user("p1c_old")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    roadmap, milestone = _past_roadmap(
        user, 12, 14, [("Old Topic", 60)])
    plan = roadmap_day_plan(user, roadmap)
    day = next(d for days in plan.values() for d in days
               if any(t["title"] == "Old Topic" for t in d["topics"]))
    assert (TODAY - day["date"]).days > 7
    _make_tasks(user, milestone, day["date"],
                [(t["title"], t["minutes"]) for t in day["topics"]],
                DailyTask.Status.PENDING)

    flat = _flat_days(user, roadmap)
    assert not any(d.get("status") == "carried" for _m, d in flat)
    kept = next(d for _m, d in flat
                if any(t["title"] == "Old Topic" for t in d["topics"]))
    assert kept["date"] == day["date"], "the old topic stays put"


def test_missed_day_at_milestone_end_stays_put():
    """No later day in the milestone: the topics stay (popup covers them)."""
    user = make_user("p1c_end")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    # The milestone ends yesterday: its last day has no "next day".
    roadmap, milestone = _past_roadmap(
        user, 2, 2, [("Topic A", 60), ("Topic B", 60)])
    flat = _flat_days(user, roadmap)
    past = [d for _m, d in flat
            if d["date"] < TODAY and d["topics"]]
    assert past, "the fixture must have a past day with topics"
    missed = past[-1]  # the milestone's last past day
    _make_tasks(user, milestone, missed["date"],
                [(t["title"], t["minutes"]) for t in missed["topics"]],
                DailyTask.Status.PENDING)

    flat = _flat_days(user, roadmap)
    day = next(d for _m, d in flat
               if d["day_number"] == missed["day_number"])
    assert day["topics"], "with nowhere to roll to, topics stay"
    assert day.get("status") != "carried"


def test_rollforward_visible_through_roadmap_api():
    """The nested API carries status/carried flags to the page."""
    user = make_user("p1c_api")
    set_goal(user, "Frontend Developer", daily_minutes=60)
    roadmap, milestone = _past_roadmap(
        user, 3, 7, [(f"Topic {i}", 60) for i in range(1, 6)])
    found = _find_rolled_missed_day(user, roadmap)
    assert found is not None
    _mid, missed, _target, titles = found
    _make_tasks(user, milestone, missed["date"], titles,
                DailyTask.Status.PENDING)

    client = _logged_in_client(user)
    resp = client.get(f"/api/v1/roadmaps/{roadmap.id}/")
    assert resp.status_code == 200, resp.content
    days = resp.data["milestones"][0]["days"]
    by_number = {d["day_number"]: d for d in days}
    missed_api = by_number[missed["day_number"]]
    assert missed_api["status"] == "carried"
    assert missed_api["carried_to_day"] == _target["day_number"]
    target_api = by_number[_target["day_number"]]
    carried = [t for t in target_api["topics"]
               if t.get("carried")
               and t.get("carried_from_day") == missed["day_number"]]
    assert {t["title"] for t in carried} == \
        {title for title, _minutes in titles}
