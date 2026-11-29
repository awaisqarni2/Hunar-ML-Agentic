"""Task assignment service (CONTRACT §4).

What it does: assign_tasks(user, days_ahead=7) fills the next working
days with tasks from the user's Active roadmap — carried-over Pending
tasks from past days first (the old row is marked Dismissed and a
fresh Pending copy is scheduled — carrying over is an action, not
a status), then the next roadmap items in order.
Receives: a User, days_ahead (default 7). Returns: how many tasks
were assigned. Plain Python + Django ORM, no LLM.
Rules: split any item bigger than daily_minutes across days; never
exceed daily_minutes on a working day; skip non-working days;
idempotent — it deletes only future Pending tasks before re-assigning,
so re-running never duplicates, and never touches Done tasks.
"""
from datetime import date as _date
from datetime import timedelta as _timedelta

from agents import _models

# Weekday names the PlanSettings JSON uses ("Mon".."Sun"), plus ints.
_DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# How far back a missed day still rolls forward (days). This is
# the SAME window as the carry-over popup (tasks/views.py
# CARRY_OVER_WINDOW_DAYS): the popup offers pending tasks from
# the last 7 days, and the day plan rolls forward exactly those
# days — one rule, so the Roadmap page can never disagree with
# the popup about what counts as "missed". It lives here as a
# plain number (not an import from views) because views imports
# this module — a top-level import back would cycle. Keep the two
# in step if the window ever changes.
_CARRY_OVER_WINDOW_DAYS = 7


def normalize_working_days(working_days):
    """Turn stored working days into a set of weekday numbers (Mon=0).

    Receives: a list like ["Mon", "Tue"] or [0, 1] (or None).
    Returns: a set of ints 0-6. Bad values are skipped; an empty
    result falls back to Mon-Sat.
    """
    days = set()
    for value in working_days or []:
        if isinstance(value, int) and 0 <= value <= 6:
            days.add(value)
        elif isinstance(value, str):
            name = value.strip()[:3].title()
            if name in _DAY_NAMES:
                days.add(_DAY_NAMES.index(name))
    return days or {0, 1, 2, 3, 4, 5}


def _proportional_shares(minutes, total):
    """Split `total` whole units across milestones by their minutes.

    Receives: minutes per milestone + the total units to split.
    Returns: a list of ints, one per milestone, adding up to
    exactly `total`. Largest remainder: each milestone first gets
    its exact proportional share rounded down, then the leftover
    units go one each to the milestones with the biggest
    fractional remainder (the most under-served first). Every
    milestone gets at least 1 unit when there are enough units to
    go round (total >= count) — a milestone with 0 minutes still
    gets 1, because it still has to appear on the page. When
    every milestone is 0 minutes there is nothing to go by, so
    the units split evenly. When total < count there are not
    enough units for one each: the first `total` milestones get 1
    and the rest get 0 (the caller must cope — roadmap_day_plan
    still shows a 0-day milestone's topics, on the last day).
    """
    count = len(minutes)
    if count == 0:
        return []
    total = max(0, int(total))
    if total < count:
        return [1 if i < total else 0 for i in range(count)]
    clean = [max(0, int(m or 0)) for m in minutes]
    total_minutes = sum(clean)
    if total_minutes <= 0:
        # No minutes to go by: split evenly.
        base, extra = divmod(total, count)
        return [base + (1 if i < extra else 0) for i in range(count)]
    exact = [total * m / total_minutes for m in clean]
    shares = [max(1, int(x // 1)) for x in exact]
    # The minimum-1 rule may have pushed the sum over total: take
    # units back from the most over-allocated milestones first —
    # but only a milestone holding MORE than 1 can give one back.
    # (A 0-minute milestone sits at the floor of 1 and cannot:
    # picking it by its over-allocation — 1 share against an
    # exact 0 — used to stop the loop with the sum still over
    # total, and allocate_spans then walked past its window.)
    while sum(shares) > total:
        givers = [i for i in range(count) if shares[i] > 1]
        if not givers:
            break
        over = max(givers, key=lambda i: shares[i] - exact[i])
        shares[over] -= 1
    while sum(shares) < total:
        under = max(range(count), key=lambda i: exact[i] - shares[i])
        shares[under] += 1
    return shares


def allocate_spans(minutes, total_days, working_days, start_day):
    """Split total_days into one gapless span per milestone, by minutes.

    Receives: minutes per milestone (list of ints, in milestone
    order), the roadmap's total days, the working days (set of
    weekday ints, Mon=0), and the roadmap's first day (a date).
    Returns: [(start_date, end_date), ...] — one span per
    milestone, in order, tiling exactly total_days calendar days
    from start_day: the first span starts on start_day, each next
    span starts the day after the previous one ends, and the last
    span ends on start_day + total_days - 1. No gaps, no overlaps.

    How the sizes are chosen: each milestone gets a share of the
    roadmap's WORKING days in proportion to its minutes
    (_proportional_shares, largest remainder, at least 1 working
    day each when there are enough working days to go round), and
    a span then covers the calendar days from its first working
    day to its last — so a heavy milestone gets more days and its
    span holds its topics at the daily budget. This replaces the
    old even split, which gave every milestone the same days
    whatever its minutes and so let heavy milestones lose their
    last topics from the day view. When there are fewer working
    days than milestones (a very short roadmap), the spans fall
    back to a proportional split of the calendar days instead,
    still at least 1 day each — and roadmap_day_plan's overflow
    rule still puts every topic on a day, so nothing is dropped.
    One helper, used by personalise_plan (build time), by
    roadmap_day_plan (read time, so old roadmaps heal with no
    data migration) and by new_version_from (edit time) — the
    spans are never computed a second way anywhere.
    """
    count = len(minutes)
    total_days = max(1, int(total_days or 1))
    if count == 0:
        return []
    working_days = set(working_days) or {0, 1, 2, 3, 4, 5}
    window = [start_day + _timedelta(days=i) for i in range(total_days)]
    working_count = sum(1 for day in window
                        if day.weekday() in working_days)
    if working_count >= count:
        shares = _proportional_shares(minutes, working_count)
        spans = []
        cursor = 0  # index into the window
        for share in shares:
            span_start = window[cursor]
            used = 0
            end_index = cursor
            while end_index < len(window) and used < share:
                if window[end_index].weekday() in working_days:
                    used += 1
                end_index += 1
            # end_index is one past the last day walked (or the
            # window end when the share ran out of days — it
            # cannot, the shares add up to working_count).
            spans.append((span_start, window[end_index - 1]))
            cursor = end_index
        # Trailing non-working days belong to the last milestone,
        # so the spans tile the whole window exactly.
        if spans and cursor < len(window):
            spans[-1] = (spans[-1][0], window[-1])
        return spans
    # Too few working days to give each milestone one: split the
    # calendar days proportionally instead (still >= 1 day each
    # while there are enough days — see _proportional_shares).
    shares = _proportional_shares(minutes, total_days)
    spans = []
    cursor = start_day
    for share in shares:
        spans.append((cursor, cursor + _timedelta(days=share - 1)))
        cursor = spans[-1][1] + _timedelta(days=1)
    return spans


def plan_schedule(items, daily_minutes, working_days, start_day,
                  days_ahead, allow_overflow=False):
    """Pure schedule planner: lay items onto working days, splitting big ones.

    Receives: items [{title, minutes, milestone}] in order, the daily
    minute budget, working days (set of weekday ints), the first day,
    and how many days to plan. Returns: a list of
    (day, title, minutes, milestone) in order. No database is touched,
    so this is unit-testable on its own. An item bigger than one day is
    split; later parts are titled "… (continued)".
    Overflow: when allow_overflow is False (the default, used by
    assign_tasks) items that do not fit in the window are dropped —
    the 7-day task window is limited by design and those items
    simply become due later, never piled onto the last day. When
    True (used by roadmap_day_plan) the leftover items are placed
    on the last working day of the window instead, even if that day
    goes over the daily budget — an over-full day is honest, a
    missing topic is not.
    """
    schedule = []
    queue = [(item["title"], item["minutes"], item.get("milestone"))
             for item in items]
    day = start_day
    planned_days = 0
    while queue and planned_days < days_ahead:
        if day.weekday() not in working_days:
            day += _timedelta(days=1)
            planned_days += 1
            continue
        remaining = daily_minutes
        while queue and remaining > 0:
            title, minutes, milestone = queue[0]
            take = min(minutes, remaining)
            schedule.append((day, title, take, milestone))
            remaining -= take
            if minutes - take <= 0:
                queue.pop(0)
            else:
                # The rest of this item goes on a later day, titled
                # "… (continued)" — once. The title is re-based
                # first (_base_title strips any " (continued)" that
                # is already there), so an item split across 3+
                # days never stacks the suffix ("X (continued)
                # (continued)"): every part after the first reads
                # exactly "X (continued)", and the day view, the
                # topic panel and the Done accounting all match it
                # back to the one item "X".
                queue[0] = (_base_title(title) + " (continued)",
                            minutes - take, milestone)
        day += _timedelta(days=1)
        planned_days += 1
    if allow_overflow and queue:
        # The leftovers still belong on a day: the last working day
        # of the window (or its last day when the span has no
        # working day at all), whole and unsplit, even over budget.
        overflow_day = None
        for offset in range(max(0, days_ahead - 1), -1, -1):
            candidate = start_day + _timedelta(days=offset)
            if candidate.weekday() in working_days:
                overflow_day = candidate
                break
        if overflow_day is None:
            overflow_day = start_day + _timedelta(
                days=max(0, days_ahead - 1))
        for title, minutes, milestone in queue:
            schedule.append((overflow_day, title, minutes, milestone))
    return schedule


def _roadmap_items_in_order(roadmap):
    """Return the roadmap's items in order as plain dicts."""
    Milestone = _models.model("roadmaps", "Milestone")
    items = []
    for milestone in Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id"):
        for item in milestone.items or []:
            items.append({
                "title": item.get("title", ""),
                "minutes": int(item.get("minutes") or 0),
                "milestone": milestone,
            })
    return items


# ---------------------------------------------------------------------------
# Day-level hierarchy: Roadmap -> Milestone -> Day -> Topic -> Sub-topic.
#
# There is NO Day model and NO second day mapping. A day is derived
# from exactly the same facts the task system reads: the milestone's
# items (in order), the user's PlanSettings (daily minutes +
# working days), and the roadmap's total days — laid out with the
# same plan_schedule() splitter assign_tasks() uses. The milestone
# SPANS themselves are derived too, from the milestones' current
# minutes (allocate_spans, proportional, tiling the roadmap
# exactly): the stored start/end dates are only the anchor for
# the roadmap's first day, never trusted for a span. The Roadmap
# page (nested API) and the task list therefore always agree about
# which topic belongs to which day — assign_tasks() assigns the
# next 7 days of this same layout (plus carried-over work, which
# can shift a topic a day later in the live task list; the plan
# itself never moves). A day with no topics (a non-working day, or
# a day past the last item) still appears, with an empty topics
# list. And the day plan never drops a topic: when a span cannot
# hold its items at the daily budget, the leftovers land on the
# span's last working day, over-full, instead of vanishing (see
# plan_schedule's allow_overflow).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Missed-day roll-forward (1c, Nov 2026): when a day is missed, its
# unfinished topics roll into the next day instead of sitting on a
# past date as a blocker. This REUSES the carry-over rule instead
# of building a second flow: the popup (tasks/views.py,
# CarryOverPopup.jsx) is the manual per-task control on Today —
# the user picks "Add to today's tasks" or "Decline" per task —
# and the day plan below only DERIVES from the same task state,
# so the two can never conflict. A topic still owes work when it
# has no Done task and is not settled-dismissed (Dismissed with
# no Pending copy anywhere = the user declined it, so it must not
# roll again; an auto-carried task is Dismissed too, but it
# always has a fresh Pending copy, so it still counts as owed —
# exactly like assign_tasks counts it). Only days inside the
# 7-day carry-over window roll: older missed days stay as
# history, so a roadmap untouched for a month never piles a
# month of topics onto one day. And a roll stays inside its own
# milestone: a day's topics are addressed by (milestone,
# item_index), so crossing into the next milestone would make
# the topic panel and the edit links point at the wrong
# milestone's item — a missed day at its milestone's very end
# keeps its topics, and the popup still offers them as tasks.
# The missed day itself is marked {"status": "carried",
# "carried_to_day": N} with its moved topics gone (finished
# topics stay on it — they were done that day), and each moved
# topic carries {"carried": True, "carried_from_day": N} on the
# day it lands on. Dates never shift: the next day keeps its
# date and simply holds more (over-full, honestly — the same
# rule as the overflow day), because shifting the whole calendar
# would renumber every later day the user already knows.
# ---------------------------------------------------------------------------

def _apply_missed_day_rollforward(user, plan, working_days):
    """Roll unfinished topics off missed days, onto the next day.

    Receives: a User, the roadmap_day_plan dict {milestone_id:
    [day dicts]} (built by roadmap_day_plan, in milestone order),
    and the working-days set. Returns: the same dict, with missed
    days marked and their unfinished topics moved (see the block
    comment above for the full rule). Never raises: a failure
    here must never break the day view — the plan comes back
    un-rolled instead.
    """
    try:
        today = _date.today()
        window_start = today - _timedelta(
            days=_CARRY_OVER_WINDOW_DAYS)
        DailyTask = _models.model("tasks", "DailyTask")
        # One query: every task title + status for this user.
        # Titles are matched by base title (a split item's
        # " (continued)" parts count as the same topic — see
        # _base_title), exactly like the Done accounting.
        done_titles = set()
        pending_titles = set()
        dismissed_titles = set()
        for row in DailyTask.objects.filter(user=user).values(
                "title", "status"):
            base = _base_title(row["title"])
            if row["status"] == "Done":
                done_titles.add(base)
            elif row["status"] == "Pending":
                pending_titles.add(base)
            elif row["status"] == "Dismissed":
                dismissed_titles.add(base)

        def _still_owed(title):
            """True when a topic is neither done nor declined."""
            base = _base_title(title)
            if base in done_titles:
                return False
            if base in dismissed_titles and base not in pending_titles:
                return False
            return True

        # Flat day list, in day-number order, across milestones.
        flat = []
        for milestone_id, days in plan.items():
            for day in days:
                flat.append((milestone_id, day))
        flat.sort(key=lambda pair: pair[1]["day_number"])
        by_milestone = {}
        for milestone_id, day in flat:
            by_milestone.setdefault(milestone_id, []).append(day)
        for milestone_id, day in flat:
            day_date = day["date"]
            if day_date >= today or day_date < window_start:
                continue  # today/future days, and days older than
                # the carry-over window, never roll.
            owed = [topic for topic in day["topics"]
                    if _still_owed(topic["title"])]
            if not owed:
                continue  # done or declined: not a missed day.
            # The next working day that is today or later, in the
            # SAME milestone (see the block comment: a roll must
            # not cross a milestone boundary).
            target = None
            for candidate in by_milestone[milestone_id]:
                if (candidate["date"] >= today
                        and candidate["date"] > day_date
                        and candidate["date"].weekday() in working_days):
                    target = candidate
                    break
            if target is None:
                continue  # no later day in this milestone: the
                # topics stay, and the popup still offers them.
            for topic in owed:
                day["topics"] = [entry for entry in day["topics"]
                                 if entry is not topic]
                moved = dict(topic)
                moved["carried"] = True
                moved["carried_from_day"] = day["day_number"]
                already = next(
                    (entry for entry in target["topics"]
                     if entry["item_index"] == topic["item_index"]),
                    None)
                if already is not None:
                    # The topic is already on the target day (a
                    # split part, or the task system put it
                    # there): combine the minutes, mark it carried.
                    already["minutes"] += topic["minutes"]
                    already["carried"] = True
                    already["carried_from_day"] = day["day_number"]
                else:
                    target["topics"].append(moved)
            day["status"] = "carried"
            day["carried_to_day"] = target["day_number"]
        return plan
    except Exception:
        return plan


def roadmap_day_plan(user, roadmap):
    """The roadmap's day layout, derived (no Day model, no writes).

    Receives: a User + a Roadmap row. Returns: {milestone_id:
    [{day_number, date, topics: [{item_index, title, minutes}]}]}
    — one entry per day inside each milestone's date range, in
    order. day_number counts from the roadmap's first day (1-based)
    across the whole roadmap, so a day is addressed the same way
    everywhere ("day 5"). topics carry the item's 0-based index
    inside its milestone, so the panel/edit endpoints can address
    them. An item bigger than one day is split across days (the
    later parts read as the same topic); a milestone with no dates
    is spread from the roadmap start, 7 days per milestone.
    Never raises on odd data — a milestone with no items or no
    dates still gets its days, with empty topic lists.

    Spans are RE-DERIVED here from the milestones' CURRENT minutes
    (allocate_spans, the one shared helper — the stored start/end
    dates are only the anchor for the roadmap's first day, never
    trusted for a span). That is what heals roadmaps built before
    the proportional fix, with no data migration, and what makes
    an edit show at once: adding a topic changes its milestone's
    minutes, so the next read re-derives the spans and the topic
    lands on a day. And the overflow rule: plan_schedule runs
    with allow_overflow=True, so a milestone whose minutes still
    cannot fit its span (rounding, or a short roadmap) puts its
    last items on the span's last working day, over-full, instead
    of dropping them — every item appears on exactly one day
    inside its own milestone's span. (assign_tasks keeps the
    default allow_overflow=False: the 7-day task window is
    limited by design and items beyond it become due later.)
    And the missed-day rule: before this returns, the plan is
    passed through _apply_missed_day_rollforward, so a past day
    inside the 7-day carry-over window whose topics are still
    unfinished moves those topics to the next working day in the
    same milestone (marked carried) and is itself marked
    skipped/carried — the Roadmap page then agrees with the
    carry-over popup instead of showing a past day as a blocker.
    """
    Milestone = _models.model("roadmaps", "Milestone")
    milestones = list(Milestone.objects.filter(
        roadmap=roadmap).order_by("order", "id"))
    if not milestones:
        return {}
    settings_row = _models.get_settings(user)
    daily_minutes = max(15, int(settings_row.daily_minutes or 60))
    working_days = normalize_working_days(settings_row.working_days)
    today = _date.today()
    # The roadmap's first day: the earliest milestone start date,
    # or today when no milestone is dated yet. Only the anchor is
    # taken from the stored dates — the spans below are derived.
    dated = [m.start_date for m in milestones if m.start_date]
    roadmap_start = min(dated) if dated else today
    total_days = int(roadmap.total_days or 0)
    if total_days < 1:
        # No total stored (a very old row): fall back to the
        # stored spans' length, or 7 days.
        ends = [m.end_date for m in milestones if m.end_date]
        if dated and ends:
            total_days = (max(ends) - roadmap_start).days + 1
        else:
            total_days = 7
    # Current minutes per milestone — the one fact the spans are
    # derived from, read fresh on every call.
    minutes = []
    for milestone in milestones:
        minutes.append(sum(
            int(item.get("minutes") or 0)
            for item in (milestone.items or [])
            if (item.get("title") or "").strip()
            and int(item.get("minutes") or 0) > 0))
    spans = allocate_spans(minutes, total_days, working_days,
                           roadmap_start)
    plan = {}
    for milestone, (start, end) in zip(milestones, spans):
        span = (end - start).days + 1
        items = []
        for index, item in enumerate(milestone.items or []):
            item_minutes = int(item.get("minutes") or 0)
            if (item.get("title") or "").strip() and item_minutes > 0:
                items.append({"title": item.get("title", ""),
                              "minutes": item_minutes,
                              "milestone": milestone,
                              "index": index})
        if span < 1:
            # More milestones than days: this milestone has no day
            # of its own. Its topics still appear — on the
            # roadmap's last day, under their own milestone —
            # rather than vanishing. (Cannot happen for a build:
            # templates have at most 7 milestones and days >= 7.)
            last_day = roadmap_start + _timedelta(days=total_days - 1)
            plan[milestone.id] = [{
                "day_number": total_days,
                "date": last_day,
                "topics": [{"item_index": item["index"],
                            "title": item["title"],
                            "minutes": item["minutes"]}
                           for item in items],
            }]
            continue
        # The same splitter assign_tasks() uses: big items split
        # across days, non-working days skipped, budget respected —
        # plus the overflow rule, so nothing is ever dropped.
        schedule = plan_schedule(
            [{"title": item["title"], "minutes": item["minutes"],
              "milestone": milestone} for item in items],
            daily_minutes, working_days, start, span,
            allow_overflow=True)
        by_date = {}
        for day, title, item_minutes, _milestone in schedule:
            base = _base_title(title)
            index = next((item["index"] for item in items
                          if item["title"] == base), None)
            if index is None:
                continue
            by_date.setdefault(day, [])
            if not any(t["item_index"] == index for t in by_date[day]):
                by_date[day].append({"item_index": index,
                                     "title": base,
                                     "minutes": item_minutes})
            else:
                # A split item's second part on the same day (a
                # small budget): add its minutes to the first part.
                for entry in by_date[day]:
                    if entry["item_index"] == index:
                        entry["minutes"] += item_minutes
        days = []
        for offset in range(span):
            day = start + _timedelta(days=offset)
            days.append({
                "day_number": (day - roadmap_start).days + 1,
                "date": day,
                "topics": by_date.get(day, []),
            })
        plan[milestone.id] = days
    # Last step: missed days roll forward (see
    # _apply_missed_day_rollforward) — a past day's unfinished
    # topics move to the next day instead of sitting on a past
    # date as a blocker. The roll is derived from the user's real
    # task state, so it always agrees with the carry-over popup.
    return _apply_missed_day_rollforward(user, plan, working_days)


def milestone_for_day(user, roadmap, day_number):
    """The milestone + date for one day number, or (None, None).

    Receives: a User, a Roadmap, a 1-based day number. Returns:
    (Milestone row, date) when the day falls inside a milestone's
    date range, else (None, None). Used by the day-scoped edit
    endpoints: a day belongs to exactly the milestone whose dates
    cover it, so adding a topic "to day 5" appends it to that
    milestone's items.
    """
    try:
        number = int(day_number)
    except (TypeError, ValueError):
        return None, None
    if number < 1:
        return None, None
    for milestone_id, days in roadmap_day_plan(user, roadmap).items():
        for day in days:
            if day["day_number"] == number:
                Milestone = _models.model("roadmaps", "Milestone")
                milestone = Milestone.objects.filter(
                    id=milestone_id, roadmap=roadmap).first()
                return milestone, day["date"]
    return None, None


def _base_title(title):
    """Strip the ' (continued)' suffix so split parts count as one item.

    Receives: a task/item title. Returns: the title with EVERY
    trailing " (continued)" removed — one strip for the normal
    case, repeated so rows made before the fix (which stacked the
    suffix: "X (continued) (continued)") still count towards
    their item "X" in the Done accounting, the day view and the
    topic panel.
    """
    suffix = " (continued)"
    base = title or ""
    while base.endswith(suffix):
        base = base[: -len(suffix)]
    return base


def assign_tasks(user, days_ahead=7):
    """Assign the next `days_ahead` days of tasks for this user.

    Receives: a User, days_ahead (default 7). Returns: count assigned.
    Order: (1) past Pending tasks are carried over first — carrying
    over is an ACTION, not a status (SRS §3.2.14): the old row is
    marked Dismissed (the user did not do it on its day) and a
    fresh Pending copy is scheduled on a later day; (2) then the
    next roadmap items in order, skipping items whose title already
    has a Done task (already finished). Future Pending tasks are
    deleted first (idempotent re-run), Done tasks are never
    touched, and non-working days are skipped.
    """
    DailyTask = _models.model("tasks", "DailyTask")
    settings_row = _models.get_settings(user)
    daily_minutes = max(15, int(settings_row.daily_minutes or 60))
    working_days = normalize_working_days(settings_row.working_days)
    today = _date.today()

    # Minutes already accounted for per title: Done minutes (finished
    # work) and carried minutes (past Pending work rescheduled below).
    # A roadmap item is only skipped when its minutes are fully
    # accounted for; a half-done item is queued with what is left.
    from django.db.models import Sum

    accounted = {}
    for row in DailyTask.objects.filter(user=user, status="Done").values(
            "title").annotate(total=Sum("minutes")):
        base = _base_title(row["title"])
        accounted[base] = accounted.get(base, 0) + (row["total"] or 0)
    # Past Pending tasks: carry them over (old row marked Dismissed,
    # fresh copy scheduled below), in date order.
    past_pending = list(
        DailyTask.objects.filter(user=user, status="Pending", date__lt=today)
        .order_by("date", "id")
    )
    carried = []
    for task in past_pending:
        carried.append({
            "title": task.title,
            "minutes": task.minutes,
            "milestone": task.milestone,
        })
        # Count carried minutes under the base title, so a split part
        # ("X (continued)") still counts towards its roadmap item "X".
        base = _base_title(task.title)
        accounted[base] = accounted.get(base, 0) + task.minutes
        # The old row is Dismissed (not done on its day); the work
        # itself lives on as the fresh Pending copy below.
        task.status = "Dismissed"
        task.save(update_fields=["status"])

    # Idempotency: remove future Pending tasks, then rebuild them.
    # Done / Dismissed rows are never deleted.
    DailyTask.objects.filter(user=user, status="Pending",
                             date__gte=today).delete()

    # Queue: carried-over first, then remaining items from ALL Active
    # roadmaps (primary track weighted 2:1 when multiple tracks are active).
    queue = list(carried)
    roadmaps = _models.active_roadmaps(user)
    if len(roadmaps) == 1:
        for item in _roadmap_items_in_order(roadmaps[0]):
            title = item["title"]
            if not title or item["minutes"] <= 0:
                continue
            remaining = item["minutes"] - accounted.get(title, 0)
            if remaining <= 0:
                continue  # fully done or fully carried over already
            queue.append({
                "title": title,
                "minutes": remaining,
                "milestone": item["milestone"],
            })
    elif len(roadmaps) > 1:
        # Build per-track remaining queues and interleave (primary gets 2 per round,
        # each secondary track gets 1 per round) so daily tasks balance all tracks.
        per_track = []
        for idx, rm in enumerate(roadmaps):
            items_left = []
            for item in _roadmap_items_in_order(rm):
                title = item["title"]
                if not title or item["minutes"] <= 0:
                    continue
                remaining = item["minutes"] - accounted.get(title, 0)
                if remaining <= 0:
                    continue
                items_left.append({
                    "title": title,
                    "minutes": remaining,
                    "milestone": item["milestone"],
                })
            if items_left:
                weight = 2 if idx == 0 else 1
                per_track.append((weight, items_left))
        while any(bucket for _w, bucket in per_track):
            for weight, bucket in per_track:
                for _ in range(weight):
                    if bucket:
                        queue.append(bucket.pop(0))

    schedule = plan_schedule(queue, daily_minutes, working_days, today,
                             days_ahead)
    for day, title, minutes, milestone in schedule:
        DailyTask.objects.create(
            user=user, milestone=milestone, title=title, date=day,
            minutes=minutes, status="Pending",
        )
    return len(schedule)
