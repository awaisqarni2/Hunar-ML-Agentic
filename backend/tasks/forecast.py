"""Dynamic Progress Tracker forecast & working-day calendar engine.

What it does:
- The Roadmap itself is date-free (Day 1, Day 2, ...). The Tracker owns the
  calendar via `start_date` and the user's `working_days`.
- Maps plan day N -> real calendar date (skipping non-working days).
- Computes the pure-Python goal-completion forecast:
    remaining_minutes, effective_daily (rolling 14-day active-day average,
    blended with planned daily_minutes until >=5 active days, with a safe
    floor on zero pace), projected_days_left, projected_finish_date,
    planned_finish_date, delta_days, status (ahead/on_track/behind),
    completion_percent, streak, confidence_band (best/likely/worst),
    pace_advice, and needs_replan (behind > 20%).
- Supports confirmed Re-plan: re-assigns remaining tasks across working days
  at the new daily pace WITHOUT running new research.
"""
from datetime import date as _date, timedelta as _timedelta
import math

from agents import _models
from .services import normalize_working_days


def _next_working_day(day, working_days):
    """Return `day` if it is a working day, else the next working day."""
    cur = day
    for _ in range(7):
        if cur.weekday() in working_days:
            return cur
        cur += _timedelta(days=1)
    return day


def plan_day_to_date(start_date, day_index, working_days):
    """Map 1-based plan Day N to a real calendar date skipping non-working days.

    Day 1 = start_date (snapped forward if start_date is a non-working day).
    Day N = Day 1 + (N - 1) working days.
    """
    wd = normalize_working_days(working_days)
    n = max(1, int(day_index or 1))
    cur = _next_working_day(start_date, wd)
    counted = 1
    while counted < n:
        cur += _timedelta(days=1)
        if cur.weekday() in wd:
            counted += 1
    return cur


def advance_working_days(from_date, working_day_count, working_days):
    """Advance `working_day_count` working days starting from `from_date`.

    If working_day_count <= 0, returns from_date.
    If working_day_count == 1, returns the first working day >= from_date.
    """
    wd = normalize_working_days(working_days)
    count = int(working_day_count or 0)
    if count <= 0:
        return from_date
    cur = _next_working_day(from_date, wd)
    done = 1
    while done < count:
        cur += _timedelta(days=1)
        if cur.weekday() in wd:
            done += 1
    return cur


def count_working_days_between(start_date, end_date, working_days):
    """Count working days in [start_date, end_date] inclusive (0 if end < start)."""
    if end_date < start_date:
        return 0
    wd = normalize_working_days(working_days)
    cur = start_date
    total = 0
    while cur <= end_date:
        if cur.weekday() in wd:
            total += 1
        cur += _timedelta(days=1)
    return total


def calculate_forecast_metrics(
    *,
    start_date,
    today,
    total_days,
    daily_minutes,
    working_days,
    remaining_minutes,
    completed_by_day=None,
    done_tasks_count=0,
    total_tasks_count=0,
    streak=0,
    override_daily_minutes=None,
):
    """Pure-Python goal-completion forecast (zero DB dependency, unit-testable)."""
    wd = normalize_working_days(working_days)
    planned_daily = max(15, int(daily_minutes or 60))
    planned_total = max(1, int(total_days or 1))
    rem_mins = max(0, int(remaining_minutes or 0))
    by_day = completed_by_day or {}

    # 1) Rolling 14-day average of minutes actually completed per ACTIVE day
    window_start = today - _timedelta(days=13)
    active_mins = [
        int(mins)
        for d, mins in by_day.items()
        if isinstance(d, _date) and window_start <= d <= today and int(mins or 0) > 0
    ]
    active_days_count = len(active_mins)
    rolling_avg = (sum(active_mins) / active_days_count) if active_days_count else 0.0

    # 2) Effective daily pace: blend with planned_daily until >= 5 active days
    if override_daily_minutes is not None:
        effective_daily = float(max(60, min(1080, int(override_daily_minutes))))
    elif active_days_count >= 5:
        effective_daily = float(rolling_avg)
    elif active_days_count > 0:
        weight = active_days_count / 5.0
        effective_daily = (weight * rolling_avg) + ((1.0 - weight) * planned_daily)
    else:
        effective_daily = float(planned_daily)

    # Small safe floor so zero/near-zero pace never divides by zero or blows up
    pace_floor = max(10.0, planned_daily * 0.25)
    safe_pace = max(effective_daily, pace_floor)

    # 3) Days elapsed vs planned vs projected
    days_elapsed = min(
        planned_total,
        count_working_days_between(start_date, today, wd),
    )
    days_remaining_planned = max(0, planned_total - days_elapsed)
    days_remaining_projected = (
        0 if rem_mins == 0 else math.ceil(rem_mins / safe_pace)
    )

    planned_finish_date = plan_day_to_date(start_date, planned_total, wd)
    projected_finish_date = (
        today
        if days_remaining_projected == 0
        else advance_working_days(today, days_remaining_projected, wd)
    )
    delta_days = days_remaining_projected - days_remaining_planned

    if rem_mins == 0 or delta_days < 0:
        status = "ahead"
    elif delta_days == 0:
        status = "on_track"
    else:
        status = "behind"

    # 4) Confidence band (best = +25% pace, likely = current, worst = -25% pace)
    best_days = 0 if rem_mins == 0 else math.ceil(rem_mins / max(safe_pace * 1.25, pace_floor))
    likely_days = days_remaining_projected
    worst_days = 0 if rem_mins == 0 else math.ceil(rem_mins / max(safe_pace * 0.75, pace_floor))
    confidence_band = {
        "best": {
            "days": best_days,
            "finish_date": (
                today if best_days == 0 else advance_working_days(today, best_days, wd)
            ).isoformat(),
        },
        "likely": {
            "days": likely_days,
            "finish_date": projected_finish_date.isoformat(),
        },
        "worst": {
            "days": worst_days,
            "finish_date": (
                today if worst_days == 0 else advance_working_days(today, worst_days, wd)
            ).isoformat(),
        },
    }

    # 5) Re-plan trigger (> 20% behind planned remaining days) & pace advice
    needs_replan = bool(
        rem_mins > 0
        and days_remaining_planned > 0
        and (delta_days / days_remaining_planned) > 0.20
    )
    if rem_mins == 0:
        pace_advice = "All roadmap tasks are complete — ready for your capstone or next goal!"
    elif status == "behind" and days_remaining_planned > 0:
        needed_daily = math.ceil(rem_mins / days_remaining_planned)
        extra = max(5, needed_daily - round(safe_pace))
        pace_advice = (
            f"Do {extra} more minutes/day ({needed_daily} min/day) to finish on "
            f"your original date ({planned_finish_date.isoformat()})."
        )
    elif status == "behind":
        pace_advice = (
            f"You are past your original target date — study {round(safe_pace)} min/day "
            f"to finish in {days_remaining_projected} working day(s), or re-plan your pace."
        )
    elif status == "ahead":
        pace_advice = (
            f"You are {abs(delta_days)} day(s) ahead of schedule at "
            f"{round(safe_pace)} min/day — keep it steady."
        )
    else:
        pace_advice = f"You are right on track at {round(safe_pace)} min/day."

    completion_percent = (
        round((done_tasks_count / total_tasks_count) * 100, 1)
        if total_tasks_count > 0
        else 0.0
    )

    return {
        "days_planned_total": planned_total,
        "days_elapsed": days_elapsed,
        "days_remaining_planned": days_remaining_planned,
        "days_remaining_projected": days_remaining_projected,
        "planned_finish_date": planned_finish_date.isoformat(),
        "projected_finish_date": projected_finish_date.isoformat(),
        "delta_days": delta_days,
        "status": status,
        "completion_percent": completion_percent,
        "remaining_minutes": rem_mins,
        "streak": int(streak or 0),
        "current_pace": round(safe_pace, 1),
        "planned_daily_minutes": planned_daily,
        "active_days_14d": active_days_count,
        "confidence_band": confidence_band,
        "pace_advice": pace_advice,
        "needs_replan": needs_replan,
    }


def compute_user_forecast(user, override_daily_minutes=None, today=None):
    """Compute live goal-completion forecast from the user's real DB rows."""
    from agents import tools

    today = today or _date.today()
    roadmap = _models.active_roadmap(user)
    settings_row = _models.get_settings(user)
    daily_minutes = int(settings_row.daily_minutes or 60)
    working_days = settings_row.working_days or ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

    DailyTask = _models.model("tasks", "DailyTask")
    all_tasks = list(DailyTask.objects.filter(user=user))
    done_tasks = [t for t in all_tasks if t.status == "Done"]
    undone_tasks = [t for t in all_tasks if t.status == "Pending"]

    # Remaining minutes: undone scheduled tasks, plus unscheduled roadmap items
    rem_mins = sum(int(t.est_minutes or t.minutes or 30) for t in undone_tasks)
    if roadmap is not None:
        done_titles = {t.title for t in done_tasks}
        scheduled_titles = {t.title for t in undone_tasks} | done_titles
        for ms in roadmap.milestones.all():
            for item in (ms.items or []):
                title = (item.get("title") or "").strip()
                if title and title not in scheduled_titles:
                    rem_mins += int(item.get("minutes") or 60)

    # Completed minutes per active day in the last 14 days
    completed_by_day = {}
    for t in done_tasks:
        done_day = (
            t.completed_at.date()
            if getattr(t, "completed_at", None) is not None
            else t.date
        )
        if done_day is not None:
            mins = int(t.actual_minutes or t.est_minutes or t.minutes or 30)
            completed_by_day[done_day] = completed_by_day.get(done_day, 0) + mins

    # Start date: roadmap.start_date -> earliest milestone/task date -> today
    start_date = None
    if roadmap is not None:
        start_date = getattr(roadmap, "start_date", None)
        if start_date is None:
            first_ms = roadmap.milestones.order_by("order", "id").first()
            if first_ms and first_ms.start_date:
                start_date = first_ms.start_date
        if start_date is None and roadmap.created_at:
            start_date = roadmap.created_at.date()
    if start_date is None:
        start_date = today

    total_days = int(roadmap.total_days) if roadmap is not None and roadmap.total_days else 84
    progress = tools.get_progress(user.id)
    total_count = len(done_tasks) + len(undone_tasks)

    result = calculate_forecast_metrics(
        start_date=start_date,
        today=today,
        total_days=total_days,
        daily_minutes=daily_minutes,
        working_days=working_days,
        remaining_minutes=rem_mins,
        completed_by_day=completed_by_day,
        done_tasks_count=len(done_tasks),
        total_tasks_count=total_count,
        streak=progress.get("streak", 0),
        override_daily_minutes=override_daily_minutes,
    )
    result["has_roadmap"] = roadmap is not None
    result["roadmap_title"] = roadmap.title if roadmap is not None else ""
    result["start_date"] = start_date.isoformat()
    return result


def recompute_roadmap_day_spans(user):
    """Recalculate every module's day span (Day X - Y) from current daily_minutes.

    Called automatically whenever the user changes their daily study time so
    pending roadmap module day ranges and total_days stay 100% synced with
    their pace (60 min to 18 hours / day).
    """
    settings_row = _models.get_settings(user)
    budget = max(60, min(1080, int(settings_row.daily_minutes or 60)))
    roadmaps = _models.active_roadmaps(user)
    updated = 0
    for rm in roadmaps:
        milestones = list(rm.milestones.all().order_by("order", "id"))
        if not milestones:
            continue
        cursor_day = 1
        for ms in milestones:
            items = list(ms.items or [])
            changed = False
            for item in items:
                if not isinstance(item, dict):
                    continue
                raw_mins = int(item.get("minutes") or (float(item.get("estimated_hours") or 2.0) * 60))
                mins = max(60, min(420, raw_mins))
                item["minutes"] = mins
                item["estimated_hours"] = round(mins / 60.0, 1)
                span_days = max(1, math.ceil(mins / budget))
                day_start = cursor_day
                day_end = cursor_day + span_days - 1
                item["day_start"] = day_start
                item["day_end"] = day_end
                item["day_range"] = (
                    f"Day {day_start}" if day_start == day_end else f"Day {day_start} - {day_end}"
                )
                cursor_day = day_end + 1
                changed = True
            if changed:
                ms.items = items
                ms.save(update_fields=["items"])
        new_total = max(1, cursor_day - 1)
        if rm.total_days != new_total:
            rm.total_days = new_total
            rm.save(update_fields=["total_days"])
        updated += 1
    return updated


def replan_remaining_tasks(user, new_daily_minutes=None, today=None):
    """Regenerate day assignment ONLY (no new research) for undone tasks.

    Re-packs pending tasks starting from `today` respecting `working_days`
    and `new_daily_minutes`, updating each task's `assigned_day` and `date`.
    Returns {reassigned_count, daily_minutes, forecast}.
    """
    today = today or _date.today()
    settings_row = _models.get_settings(user)
    if new_daily_minutes is not None:
        mins = max(60, min(1080, int(new_daily_minutes)))
        settings_row.daily_minutes = mins
        settings_row.daily_minutes_explicit = True
        settings_row.save(update_fields=["daily_minutes", "daily_minutes_explicit"])
    budget = max(60, min(1080, int(settings_row.daily_minutes or 60)))
    wd = normalize_working_days(settings_row.working_days)

    DailyTask = _models.model("tasks", "DailyTask")
    pending = list(
        DailyTask.objects.filter(user=user, status="Pending")
        .order_by("day_index", "date", "id")
    )
    cur_date = _next_working_day(today, wd)
    cur_day_offset = 1
    used = 0
    for task in pending:
        t_mins = int(task.est_minutes or task.minutes or 30)
        if used + t_mins > budget and used > 0:
            cur_date += _timedelta(days=1)
            cur_date = _next_working_day(cur_date, wd)
            cur_day_offset += 1
            used = 0
        task.date = cur_date
        task.assigned_day = cur_day_offset
        task.save(update_fields=["date", "assigned_day"])
        used += t_mins

    _models.log_agent(
        user, "tracker", "replan",
        f"reassigned={len(pending)} daily_minutes={budget}",
    )
    return {
        "reassigned_count": len(pending),
        "daily_minutes": budget,
        "forecast": compute_user_forecast(user, today=today),
    }
