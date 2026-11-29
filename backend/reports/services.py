"""Daily reports + progress + weak-performance rule (CONTRACT §4, §6).

What they do: compute_progress(user) crunches the numbers in Python;
generate_daily_report(user, date=None) creates one DailyReport per
user per day (returns the existing one when it is already there);
evaluate_performance(user) applies the weak-performance rule and, when
the user is weak and out of cooldown, builds a lighter roadmap
version. Reports are generated synchronously (23 Nov 2026: the
background Job model is deleted) — generate_daily_report runs
inside the request that asked for it, and evaluate_performance
replans synchronously too.
Receives: a User (and a date). Returns: plain dicts, a
DailyReport row, or True/False for the weak-performance check.
Summary + tip come from a template (summary_type='Basic') unless the
LLM is available and answers — then summary_type='AI'.
"""
from datetime import date as _date
from datetime import timedelta as _timedelta

from agents import _models

# Weak-performance rule defaults (CONTRACT §2): SystemSetting rows
# override these when present (keys: weak_window_days, weak_threshold,
# weak_cooldown_days).
_DEFAULTS = {
    "weak_window_days": 3,
    "weak_threshold": 50,
    "weak_cooldown_days": 3,
}


def _system_setting(key):
    """Read one SystemSetting value as an int, or the default.

    Receives: a key like 'weak_window_days'. Returns: the stored int,
    or the default when the row is missing or not a number.
    """
    SystemSetting = _models.model("admin_dashboard", "SystemSetting")
    try:
        row = SystemSetting.objects.filter(key=key).first()
        if row is not None:
            return int(row.value)
    except (ValueError, TypeError, AttributeError):
        pass
    return _DEFAULTS[key]


def _day_tasks(user, day):
    """Return the user's tasks for one day (small helper)."""
    DailyTask = _models.model("tasks", "DailyTask")
    return DailyTask.objects.filter(user=user, date=day)


def _day_rate(tasks):
    """Completion rate (0-100) for a small list of tasks."""
    total = len(tasks)
    if total == 0:
        return 0.0
    done = sum(1 for task in tasks if task.status == "Done")
    return round(100.0 * done / total, 1)


def compute_progress(user):
    """Compute progress numbers for one user, all in Python.

    Receives: a User. Returns: a dict {roadmap_percent, streak,
    completion_rate_7d, avg_score, per_day, per_milestone}.
    roadmap_percent = Done tasks / all tasks on the Active roadmap.
    streak = consecutive days (ending today, or yesterday when today
    is not done yet) with at least one Done task. avg_score = mean of
    verification scores in the last 7 days (0 when there are none).
    """
    DailyTask = _models.model("tasks", "DailyTask")
    today = _date.today()
    week_ago = today - _timedelta(days=6)

    # Roadmap percent: Done / all tasks linked to the Active roadmap.
    roadmap = _models.active_roadmap(user)
    roadmap_percent = 0.0
    per_milestone = []
    if roadmap is not None:
        Milestone = _models.model("roadmaps", "Milestone")
        milestones = list(
            Milestone.objects.filter(roadmap=roadmap).order_by("order")
        )
        all_tasks = DailyTask.objects.filter(
            user=user, milestone__roadmap=roadmap
        )
        total = all_tasks.count()
        done = all_tasks.filter(status="Done").count()
        roadmap_percent = round(100.0 * done / total, 1) if total else 0.0
        for milestone in milestones:
            rows = DailyTask.objects.filter(user=user, milestone=milestone)
            m_total = rows.count()
            m_done = rows.filter(status="Done").count()
            per_milestone.append({
                "title": milestone.title,
                "percent": round(100.0 * m_done / m_total, 1)
                if m_total else 0.0,
            })

    # Last 7 days: rate per day + overall rate + average score.
    per_day = []
    week_tasks = []
    for offset in range(6, -1, -1):
        day = today - _timedelta(days=offset)
        rows = list(_day_tasks(user, day))
        week_tasks.extend(rows)
        per_day.append({"date": str(day), "rate": _day_rate(rows)})
    completion_rate_7d = _day_rate(week_tasks)
    scores = [task.verification_score for task in week_tasks
              if task.verification_score is not None]
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0

    # Streak: walk back from today (or yesterday when today is empty).
    done_days = set(
        DailyTask.objects.filter(user=user, status="Done")
        .values_list("date", flat=True)
    )
    streak = 0
    cursor = today
    if cursor not in done_days:
        cursor -= _timedelta(days=1)
    while cursor in done_days:
        streak += 1
        cursor -= _timedelta(days=1)

    return {
        "roadmap_percent": roadmap_percent,
        "streak": streak,
        "completion_rate_7d": completion_rate_7d,
        "avg_score": avg_score,
        "per_day": per_day,
        "per_milestone": per_milestone,
    }


def _basic_summary(report_date, assigned, completed, rate, streak):
    """Template summary + tip (used when no LLM is available)."""
    if assigned == 0:
        summary = f"No tasks were assigned for {report_date}."
        tip = "Build your roadmap so Hunar can plan your days for you."
    elif rate >= 80:
        summary = (f"Great day — you finished {completed} of {assigned} "
                   f"tasks ({rate}%). Your streak is {streak} days.")
        tip = "Keep the momentum: try one harder practice task tomorrow."
    elif rate >= 50:
        summary = (f"You finished {completed} of {assigned} tasks "
                   f"({rate}%). Your streak is {streak} days.")
        tip = "Half done is still progress. Start tomorrow with the " \
              "shortest task first."
    else:
        summary = (f"You finished {completed} of {assigned} tasks "
                   f"({rate}%). Your streak is {streak} days.")
        tip = "Small steps count. Do just the first 15 minutes of one " \
              "task tomorrow, then stop if you want."
    return summary, tip


def generate_daily_report(user, date=None):
    """Create (or return the existing) DailyReport for one user + day.

    Receives: a User, optional date (default today). Returns: the
    DailyReport row. Unique on user+date, so calling it twice for the
    same day returns the same row. Numbers come from the tasks of that
    day; the summary + tip come from the LLM when one is available,
    else from the template (summary_type 'Basic').
    """
    DailyReport = _models.model("reports", "DailyReport")
    report_date = date or _date.today()
    existing = DailyReport.objects.filter(
        user=user, report_date=report_date).first()
    if existing is not None:
        return existing

    rows = list(_day_tasks(user, report_date))
    assigned = len(rows)
    completed = sum(1 for task in rows if task.status == "Done")
    rate = _day_rate(rows)
    scores = [task.verification_score for task in rows
              if task.verification_score is not None]
    avg_score = round(sum(scores) / len(scores), 1) if scores else None
    streak = compute_progress(user)["streak"]

    summary, tip = _basic_summary(report_date, assigned, completed, rate,
                                  streak)
    summary_type = "Basic"
    # LLM summary when available (never blocks the report on failure).
    try:
        from agents.llm import ask_llm, llm_available

        if llm_available():
            prompt = (
                "Write a friendly 2-sentence daily learning summary and "
                "one short tip. Facts: "
                f"date {report_date}, assigned {assigned}, completed "
                f"{completed}, completion {rate}%, streak {streak} days. "
                "Keep it encouraging and plain. Reply as two lines: "
                "'Summary: ...' then 'Tip: ...'."
            )
            text = ask_llm(prompt)
            if text:
                lines = [line.strip() for line in text.splitlines()
                         if line.strip()]
                parsed_summary = None
                parsed_tip = None
                for line in lines:
                    low = line.lower()
                    if low.startswith("summary:"):
                        parsed_summary = line.split(":", 1)[1].strip()
                    elif low.startswith("tip:"):
                        parsed_tip = line.split(":", 1)[1].strip()
                if parsed_summary:
                    summary = parsed_summary
                    summary_type = "AI"
                if parsed_tip:
                    tip = parsed_tip
    except Exception:
        pass

    return DailyReport.objects.create(
        user=user, report_date=report_date, assigned=assigned,
        completed=completed, completion_rate=rate, avg_score=avg_score,
        streak=streak, summary=summary, tip=tip,
        summary_type=summary_type,
    )


def _last_roadmap_change(user):
    """Return the date the Active roadmap was created, or None.

    Receives: a User. Returns: a date, or None when there is no Active
    roadmap or it has no creation date (older rows).
    """
    roadmap = _models.active_roadmap(user)
    if roadmap is None:
        return None
    created = getattr(roadmap, "created_at", None)
    if created is None:
        return None
    return created.date() if hasattr(created, "date") else created


def evaluate_performance(user):
    """Apply the weak-performance rule; replan when weak + out of cooldown.

    Receives: a User. Returns: True when a lighter roadmap version was
    created, else False. Weak = in the last weak_window_days, the
    completion rate is under weak_threshold OR the average verification
    score is under weak_threshold (needs at least one assigned task,
    so an empty week never triggers a replan). Cooldown = no roadmap
    change in the last weak_cooldown_days; when the roadmap has no
    creation date to check, a roadmap already marked 'Weak Performance'
    counts as still in cooldown. A replan trims the daily load by 30%
    (roadmap_engine ease=True) and is saved with reason 'Weak
    Performance'. Reads the three rule values from SystemSetting.
    """
    DailyTask = _models.model("tasks", "DailyTask")
    window = _system_setting("weak_window_days")
    threshold = _system_setting("weak_threshold")
    cooldown = _system_setting("weak_cooldown_days")

    today = _date.today()
    start = today - _timedelta(days=window - 1)
    rows = list(DailyTask.objects.filter(
        user=user, date__gte=start, date__lte=today))
    if not rows:
        return False  # no work assigned: nothing to judge
    rate = _day_rate(rows)
    scores = [task.verification_score for task in rows
              if task.verification_score is not None]
    avg_score = (sum(scores) / len(scores)) if scores else None
    weak = rate < threshold or (avg_score is not None
                                and avg_score < threshold)
    if not weak:
        return False

    # Cooldown: has the roadmap changed recently?
    last_change = _last_roadmap_change(user)
    if last_change is not None:
        if (today - last_change).days < cooldown:
            return False
    else:
        roadmap = _models.active_roadmap(user)
        if roadmap is not None \
                and roadmap.change_reason == "Weak Performance":
            return False  # already replanned for weakness, date unknown
    if _models.active_roadmap(user) is None:
        return False  # nothing to make lighter

    from agents.roadmap_engine import build_roadmap

    # Synchronous replan, in this request: a lighter version of
    # the same roadmap (ease=True trims the daily load by 30%).
    # A build failure must never break the report that triggered
    # this check, so it reads as "no replan".
    try:
        roadmap = build_roadmap(user, reason="Weak Performance",
                                ease=True)
    except ValueError:
        return False
    return roadmap is not None
