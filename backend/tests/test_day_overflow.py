"""Regression tests for the day-plan overflow blocker (CONTRACT §11.5).

What they test: a milestone whose minutes exceed its span's budget
used to lose its last topic(s) from the day view — the items still
existed in milestone.items and in tasks, so Today and Roadmap
disagreed. The fix is one shared helper (tasks.services.
allocate_spans): spans proportional to minutes, largest remainder,
tiling the roadmap exactly. The day view re-derives its spans from
the CURRENT minutes on every read, so old roadmaps heal with no
data migration and an added topic shows on a day at once; a span
that still cannot hold its items puts the leftovers on its last
working day, over-full, instead of dropping them. assign_tasks
keeps the old behaviour: its 7-day window drops what does not fit
(it becomes due later), never piling onto day 7.

No real API key is ever used: all builds run on the offline
SmartLocal engine + vendored files.
"""
from datetime import date as _date
from datetime import timedelta as _timedelta

import pytest
from rest_framework.test import APIClient

from agents.graph import run_chat
from agents.roadmap_engine import build_roadmap
from roadmaps.models import Milestone, Roadmap
from tasks.models import DailyTask
from tasks.services import (
    allocate_spans,
    assign_tasks,
    normalize_working_days,
    plan_schedule,
    roadmap_day_plan,
)
from tests.test_agents import make_user, set_goal, set_skills
from tests.test_rag_actions import _logged_in_client, _milestones

pytestmark = pytest.mark.django_db(transaction=True)

WORKING = {0, 1, 2, 3, 4, 5}  # Mon-Sat, the default working days


def _plan_titles(user, roadmap):
    """{milestone_id: {titles on its days}} + flat set of titles."""
    plan = roadmap_day_plan(user, roadmap)
    per_milestone = {}
    all_titles = set()
    for milestone_id, days in plan.items():
        titles = {t["title"] for day in days for t in day["topics"]}
        per_milestone[milestone_id] = titles
        all_titles |= titles
    return per_milestone, all_titles


def _missing_titles(user, roadmap):
    """Titles in milestone.items that appear on NO day at all."""
    _per_milestone, seen = _plan_titles(user, roadmap)
    missing = []
    for milestone in _milestones(roadmap):
        for item in milestone.items or []:
            title = item.get("title", "")
            if title and title not in seen:
                missing.append(title)
    return missing


def _active_roadmap(user):
    """The user's newest Active roadmap."""
    return Roadmap.objects.filter(
        user=user, status="Active").order_by("-version").first()


def _build(user, goal, days):
    """A real roadmap for the user (offline engine, no key).

    Daily minutes are set to 60 — the real PlanSettings default
    (the shared set_goal helper defaults to 120, which is not
    what a real user gets).
    """
    set_goal(user, goal, daily_minutes=60)
    set_skills(user, [])
    return build_roadmap(user, goal=goal, days=days)


# ---------------------------------------------------------------------------
# (a) allocate_spans: the shared helper itself
# ---------------------------------------------------------------------------

def test_allocate_spans_tiles_exactly_gapless():
    """Spans tile the roadmap exactly: no gaps, no overlaps, 1..total."""
    cases = [
        ([1395, 1125, 1125, 225], 84, _date(2026, 11, 23)),  # Full-Stack 84d
        ([600, 600, 600, 600, 600, 600, 600], 84, _date(2026, 11, 23)),
        ([100, 200, 300], 28, _date(2026, 11, 22)),  # starts a Sunday
        ([100, 200, 300], 14, _date(2026, 11, 21)),  # starts a Saturday
        ([90, 90, 90, 90, 90, 90, 90], 7, _date(2026, 11, 23)),
        ([500, 10], 85, _date(2026, 11, 23)),  # odd total, uneven minutes
    ]
    for minutes, total_days, start in cases:
        spans = allocate_spans(minutes, total_days, WORKING, start)
        assert len(spans) == len(minutes)
        assert spans[0][0] == start
        assert spans[-1][1] == start + _timedelta(days=total_days - 1)
        assert sum((end - begin).days + 1
                   for begin, end in spans) == total_days
        for (begin, end), (next_begin, _next_end) in zip(
                spans, spans[1:]):
            assert next_begin == end + _timedelta(days=1), "gap/overlap"
            assert end >= begin, "a span must be at least 1 day"


def test_allocate_spans_is_proportional_not_even():
    """A heavy milestone gets more WORKING days than a light one.

    (Compared in working days, not calendar days: equal working
    shares can span different calendar lengths where weekends
    fall — a 10-working-day span over two weekends is longer on
    the calendar than one over a single weekend.)
    """
    spans = allocate_spans([1200, 600, 300, 150], 84, WORKING,
                           _date(2026, 11, 23))
    working_counts = [sum(1 for i in range((end - begin).days + 1)
                          if (begin + _timedelta(days=i)).weekday()
                          in WORKING)
                      for begin, end in spans]
    assert (working_counts[0] > working_counts[1]
            > working_counts[2] > working_counts[3]), working_counts


def test_allocate_spans_gives_every_milestone_a_working_day():
    """Each span holds at least 1 working day (when days allow)."""
    spans = allocate_spans([1395, 1125, 1125, 225], 84, WORKING,
                           _date(2026, 11, 23))
    for begin, end in spans:
        working = [begin + _timedelta(days=i)
                   for i in range((end - begin).days + 1)
                   if (begin + _timedelta(days=i)).weekday() in WORKING]
        assert working, "a span with no working day cannot hold topics"


def test_allocate_spans_zero_minutes_splits_evenly():
    """Milestones with no minutes still split the days, evenly."""
    spans = allocate_spans([0, 0, 0], 28, WORKING, _date(2026, 11, 23))
    lengths = [(end - begin).days + 1 for begin, end in spans]
    assert sum(lengths) == 28
    assert max(lengths) - min(lengths) <= 1


def test_allocate_spans_mixed_zero_minutes_tiles_exactly():
    """One 0-minute milestone among normal ones still tiles.

    The 0-minute milestone gets its floor of 1 working day, and
    the take-back in _proportional_shares must come from a
    milestone holding more than 1 — before the fix it picked the
    0-minute milestone itself (1 share against an exact 0), the
    shares summed to 73 over 72 working days, and allocate_spans
    walked past its window (IndexError). That crash broke the
    admin GET of any roadmap with a 0-minute item.
    """
    minutes = [120, 120, 120, 120, 120, 120, 0]
    start = _date(2026, 11, 23)
    spans = allocate_spans(minutes, 84, WORKING, start)
    assert len(spans) == 7
    assert spans[0][0] == start
    assert spans[-1][1] == start + _timedelta(days=84 - 1)
    assert sum((end - begin).days + 1
               for begin, end in spans) == 84
    for (begin, end), (next_begin, _next_end) in zip(
            spans, spans[1:]):
        assert next_begin == end + _timedelta(days=1), "gap/overlap"
        assert end >= begin, "a span must be at least 1 day"


# ---------------------------------------------------------------------------
# (b) The measured failing builds: zero dropped topics
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("goal,days", [
    ("Full Stack Developer", 84),   # was 3 of 19 dropped
    ("Frontend Developer", 84),     # was 2 of 28 dropped
    ("Frontend Developer", 28),     # was 1 of 28 dropped
    ("Frontend Developer", 14),     # was 0 — must stay 0
    ("Backend Developer", 84),      # was 0 — must stay 0
    ("Data Analyst", 84),           # was 0 — must stay 0
])
def test_no_dropped_topics_for_measured_builds(goal, days):
    """Every item appears on a day, for the builds the blocker measured."""
    user = make_user(f"nodrop_{goal.split()[0].lower()}{days}")
    roadmap = _build(user, goal, days)
    assert _missing_titles(user, roadmap) == []


def test_every_topic_inside_its_own_milestone_span():
    """Topics never leak into another milestone's days."""
    user = make_user("ownspan")
    roadmap = _build(user, "Full Stack Developer", 84)
    per_milestone, _all = _plan_titles(user, roadmap)
    for milestone in _milestones(roadmap):
        wanted = {item["title"] for item in milestone.items or []}
        assert wanted <= per_milestone[milestone.id], (
            f"{milestone.title} is missing {wanted - per_milestone[milestone.id]}")
        # And nothing from another milestone crept into these days.
        others = set()
        for other in _milestones(roadmap):
            if other.id != milestone.id:
                others |= {i["title"] for i in other.items or []}
        assert not (per_milestone[milestone.id] & others)


def test_day_numbers_gapless_one_to_total_days():
    """The nested API's days run 1..total_days, gapless, per roadmap."""
    user = make_user("gapless")
    roadmap = _build(user, "Full Stack Developer", 84)
    client = _logged_in_client(user)
    resp = client.get(f"/api/v1/roadmaps/{roadmap.id}/")
    assert resp.status_code == 200, resp.content
    numbers = [d["day_number"] for m in resp.data["milestones"]
               for d in m["days"]]
    assert numbers == list(range(1, roadmap.total_days + 1))
    # The dropped topics are visible again through the API too.
    api_titles = {t.get("base_title") or t["title"] for m in resp.data["milestones"]
                  for d in m["days"] for t in d["topics"]}
    for title in ("Tailwind CSS", "JWT Auth", "GitHub Actions"):
        assert title in api_titles, f"{title} still missing from the API"


# ---------------------------------------------------------------------------
# (c) Old roadmaps heal with no rebuild and no migration
# ---------------------------------------------------------------------------

def test_old_roadmap_with_even_spans_heals():
    """Stored even dates (the pre-fix layout) no longer hide topics.

    The stored dates are rewritten to the OLD even spread, as a
    roadmap built before this fix has them — then the day view is
    read WITHOUT any rebuild or edit. Every topic must appear.
    """
    user = make_user("healold")
    roadmap = _build(user, "Full Stack Developer", 84)
    milestones = _milestones(roadmap)
    start = milestones[0].start_date
    span = max(1, round(84 / len(milestones)))
    cursor = start
    for milestone in milestones:
        milestone.start_date = cursor
        milestone.end_date = cursor + _timedelta(days=span - 1)
        milestone.save(update_fields=["start_date", "end_date"])
        cursor = milestone.end_date + _timedelta(days=1)
    assert _missing_titles(user, roadmap) == []


# ---------------------------------------------------------------------------
# (d) The edit path: add / rename / delete topic
# ---------------------------------------------------------------------------

def test_chat_add_topic_to_day_five_appears_on_a_day():
    """The blocker's edit repro: 'add topic to day 5' shows on a day.

    Before the fix the chat replied 'Added … to day 5' and saved
    the topic into the milestone's items, but it appeared on NO
    day (the milestone's span was already full).
    """
    user = make_user("addday5")
    _build(user, "Frontend Developer", 28)
    result = run_chat(user, "add topic 'Verify Chat Topic' to day 5")
    assert "Added" in result["reply"]
    active = _active_roadmap(user)
    titles = [item["title"] for m in _milestones(active)
              for item in m.items]
    assert "Verify Chat Topic" in titles
    assert _missing_titles(user, active) == []
    # It is on a real day inside the milestone day 5 belongs to
    # (the add appends it last in that milestone's items, so it
    # lands on that milestone's last day — the bug was that it
    # landed on NO day at all).
    plan = roadmap_day_plan(user, active)
    day5_milestone = next(
        mid for mid, days in plan.items()
        if any(d["day_number"] == 5 for d in days))
    on_days = [t["title"] for d in plan[day5_milestone]
               for t in d["topics"]]
    assert "Verify Chat Topic" in on_days


def test_add_topic_by_page_endpoint_appears_on_a_day():
    """POST .../days/<day>/topics/ lands the topic on a day too."""
    from tasks.services import milestone_for_day

    user = make_user("addpage")
    roadmap = _build(user, "Frontend Developer", 28)
    # The endpoint only accepts the milestone day 5 belongs to.
    milestone, _day = milestone_for_day(user, roadmap, 5)
    assert milestone is not None
    client = _logged_in_client(user)
    resp = client.post(
        f"/api/v1/roadmaps/{roadmap.id}/milestones/{milestone.id}/"
        f"days/5/topics/",
        {"title": "Page Added Topic", "minutes": 60}, format="json")
    assert resp.status_code in (200, 201), resp.content
    active = _active_roadmap(user)
    assert _missing_titles(user, active) == []


def test_rename_topic_still_renames_its_tasks():
    """Renaming a topic renames all its tasks (edit path intact)."""
    user = make_user("renamekept")
    roadmap = _build(user, "Frontend Developer", 28)
    old = _milestones(roadmap)[0].items[0]["title"]
    assign_tasks(user, days_ahead=7)
    assert DailyTask.objects.filter(user=user, title=old).exists()
    result = run_chat(user, f"rename topic {old} to Renamed Topic")
    assert "Renamed" in result["reply"]
    active = _active_roadmap(user)
    assert _missing_titles(user, active) == []
    assert not DailyTask.objects.filter(user=user, title=old).exists()
    assert DailyTask.objects.filter(
        user=user, title="Renamed Topic").exists()


def test_delete_topic_removes_pending_but_keeps_done_tasks():
    """Deleting a topic drops its Pending tasks, keeps Done history."""
    user = make_user("deletekept")
    roadmap = _build(user, "Frontend Developer", 28)
    second = _milestones(roadmap)[0].items[1]["title"]
    assign_tasks(user, days_ahead=7)
    done_task = DailyTask.objects.filter(
        user=user, title=second, status="Pending").first()
    assert done_task is not None
    done_task.status = "Done"
    done_task.save(update_fields=["status"])
    result = run_chat(user, "delete the second topic")
    assert "Delete the" in result["reply"]  # asks first
    result = run_chat(user, "yes")
    assert "Deleted" in result["reply"]
    active = _active_roadmap(user)
    titles = [item["title"] for m in _milestones(active)
              for item in m.items]
    assert second not in titles
    assert _missing_titles(user, active) == []
    assert not DailyTask.objects.filter(
        user=user, title=second, status="Pending").exists()
    assert DailyTask.objects.filter(
        user=user, title=second, status="Done").exists()


# ---------------------------------------------------------------------------
# (e) Edge cases: short roadmaps, one heavy item, tiny budgets
# ---------------------------------------------------------------------------

def test_very_short_roadmap_no_dropped_topics():
    """A 7-day Data Analyst roadmap still shows every topic.

    (A 7-day Frontend build is not possible at all — 28 items at
    the 15-minute floor need 420 minutes against a 360-minute
    7-day budget — and that limit predates this fix: the pristine
    tree rejects it in validate_plan too. Data Analyst has 16
    topics, so a 7-day build fits and is the honest short case.)
    """
    user = make_user("short7")
    roadmap = _build(user, "Data Analyst", 7)
    assert _missing_titles(user, roadmap) == []
    plan = roadmap_day_plan(user, roadmap)
    numbers = [d["day_number"] for days in plan.values() for d in days]
    assert numbers == list(range(1, 8))


def test_single_heavy_item_over_one_days_budget():
    """One item bigger than a whole day still appears (split/over-full).

    A 600-minute item at 60 minutes a day cannot fit one day: it
    is split across days, and the day plan must show it — never
    silently drop it because the first day is full.
    """
    user = make_user("heavyone")
    set_goal(user, "Frontend Developer")
    roadmap = Roadmap.objects.create(
        user=user, title="Heavy Roadmap", total_days=7, version=1,
        status="Active", style="detailed")
    Milestone.objects.create(
        roadmap=roadmap, title="Heavy Milestone", order=0,
        items=[{"title": "Giant Topic", "description": "",
                "minutes": 600, "video_title": "", "video_channel": "",
                "doc_title": "", "doc_url": "", "practice": ""},
               {"title": "Small Topic", "description": "",
                "minutes": 30, "video_title": "", "video_channel": "",
                "doc_title": "", "doc_url": "", "practice": ""}])
    assert _missing_titles(user, roadmap) == []
    plan = roadmap_day_plan(user, roadmap)
    giant_days = [d["day_number"] for days in plan.values() for d in days
                  if any(t["title"] == "Giant Topic"
                         for t in d["topics"])]
    assert giant_days, "the heavy item is on no day"
    assert len(giant_days) > 1, "a 600-minute item must split across days"


def test_plan_schedule_overflow_flag_only_for_the_day_plan():
    """plan_schedule still drops overflow by default (task window).

    assign_tasks' 7-day window is limited by design: items past
    the window become due later, they must NOT pile onto day 7
    as tasks. Only the day plan (allow_overflow=True) keeps them.
    """
    start = _date(2026, 11, 23)  # a Monday
    items = [{"title": f"Item {i}", "minutes": 60, "milestone": None}
             for i in range(20)]  # 20 hours of work, 7-day window
    default = plan_schedule(items, 60, WORKING, start, 7)
    assert len({day for day, _t, _m, _ms in default}) <= 7
    assert len(default) < 20, "the default must still drop the overflow"
    # No day goes over the daily budget in the default window.
    per_day = {}
    for day, _title, minutes, _ms in default:
        per_day[day] = per_day.get(day, 0) + minutes
    assert all(total <= 60 for total in per_day.values())
    kept = plan_schedule(items, 60, WORKING, start, 7,
                         allow_overflow=True)
    assert len(kept) == 20, "the day plan keeps every item"
    overflow_day = max(day for day, _t, _m, _ms in kept)
    assert sum(m for d, _t, m, _ms in kept if d == overflow_day) > 60, \
        "the overflow day is honestly over-full, not silently capped"


def test_assign_tasks_never_exceeds_the_daily_budget():
    """assign_tasks behaviour is unchanged: no day piles up tasks."""
    from agents import _models

    user = make_user("assigncap")
    _build(user, "Full Stack Developer", 84)
    budget = _models.get_settings(user).daily_minutes
    count = assign_tasks(user, days_ahead=7)
    assert count > 0
    per_day = {}
    for task in DailyTask.objects.filter(user=user, status="Pending"):
        per_day[task.date] = per_day.get(task.date, 0) + task.minutes
    assert all(total <= budget for total in per_day.values()), per_day
