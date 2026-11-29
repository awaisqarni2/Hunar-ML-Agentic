"""Agent tools (CONTRACT §4): the only way agents touch the database.

What they do: small, safe database helpers — read/update the profile,
save a roadmap, list/complete today's tasks, save verification, read
progress, update settings. Every function takes user_id FIRST (injected
by the server, never from LLM text) and only touches that user's rows.
Receives: user_id + the tool's own arguments. Returns: plain dicts
(or a model row for save_roadmap), never a QuerySet.
"""
from datetime import date as _date

from . import _models

_SETTINGS_FIELDS = ("daily_minutes", "working_days",
                    "timezone", "language")


def get_profile(user_id):
    """Return the user's profile as a plain dict (no QuerySet)."""
    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    profile = _models.get_profile(user)
    return {
        "full_name": profile.full_name,
        "goal": profile.goal,
        "level": profile.level,
        "skills": list(profile.skills or []),
        "education": list(profile.education or []),
        "onboarding_status": profile.onboarding_status,
        "edited_fields": list(profile.edited_fields or []),
    }


def update_profile(user_id, force=False, **fields):
    """Update profile fields; hand-edited fields are kept unless forced.

    Receives: user_id, field values, force=True to overwrite a field
    the user hand-edited. Returns: the updated profile as a dict.
    Unknown field names are ignored, so a bad key never breaks a call.
    """
    from .profile_intake import merge_profile

    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    profile = _models.get_profile(user)
    if force:
        edited = set(profile.edited_fields or [])
        for key in list(fields):
            edited.discard(key)
        profile.edited_fields = list(edited)
        profile.save(update_fields=["edited_fields"])
    allowed = ("full_name", "goal", "level", "skills",
               "identified_weaknesses", "weekly_hours", "education",
               "onboarding_status")
    clean = {k: v for k, v in fields.items() if k in allowed}
    merge_profile(user_id, clean)
    return get_profile(user_id)


def update_user_profile_from_intake(
    user_id,
    *,
    goal=None,
    skills=None,
    identified_weaknesses=None,
    daily_minutes=None,
    level=None,
    about=None,
    custom_notes=None,
):
    """Single tool used by the Chat & Roadmap Agents to persist intake answers.

    Updates Profile (`goal`, `skills`, `level`, `about`, `identified_weaknesses`,
    `weekly_hours`) and PlanSettings (`daily_minutes`, `daily_minutes_explicit=True`)
    in one atomic tool call before building a customised roadmap.
    """
    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    profile = _models.get_profile(user)
    settings_row = _models.get_settings(user)

    changed_profile = []
    if goal and str(goal).strip():
        profile.goal = str(goal).strip()[:200]
        changed_profile.append("goal")
    if level and str(level).strip() in ("Beginner", "Intermediate", "Advanced"):
        profile.level = str(level).strip()
        changed_profile.append("level")
    if about and str(about).strip():
        existing_about = (getattr(profile, "about", "") or "").strip()
        new_about = str(about).strip()[:1000]
        if new_about.lower() not in existing_about.lower():
            profile.about = (
                f"{existing_about}\n{new_about}".strip() if existing_about else new_about
            )[:1200]
            changed_profile.append("about")
    if skills:
        existing = list(profile.skills or [])
        seen = {s.lower() for s in existing}
        for s in skills:
            clean_s = str(s or "").strip()
            if clean_s and clean_s.lower() not in seen:
                existing.append(clean_s)
                seen.add(clean_s.lower())
        profile.skills = existing
        changed_profile.append("skills")
    if identified_weaknesses:
        existing_w = list(profile.identified_weaknesses or [])
        seen_w = {w.lower() for w in existing_w}
        for w in identified_weaknesses:
            clean_w = str(w or "").strip()
            if clean_w and clean_w.lower() not in seen_w:
                existing_w.append(clean_w)
                seen_w.add(clean_w.lower())
        profile.identified_weaknesses = existing_w
        changed_profile.append("identified_weaknesses")

    if daily_minutes is not None:
        mins = max(15, min(480, int(daily_minutes)))
        settings_row.daily_minutes = mins
        settings_row.daily_minutes_explicit = True
        settings_row.save(update_fields=["daily_minutes", "daily_minutes_explicit"])
        workdays = len(settings_row.working_days or ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
        profile.weekly_hours = max(1, round(mins * workdays / 60))
        changed_profile.append("weekly_hours")

    if changed_profile:
        profile.save(update_fields=list(dict.fromkeys(changed_profile)))
        _models.log_agent(
            user,
            "roadmap",
            "profile_intake_updated",
            f"updated={','.join(changed_profile)}"
            + (f" notes={str(custom_notes)[:80]}" if custom_notes else ""),
        )
    return get_profile(user_id)


def save_roadmap(user_id, plan, change_reason="", change_summary="",
                 keep_old=False, style="detailed", custom_requirements="",
                 build_mode="customised", standard_key="", description="",
                 extras=None):
    """Save a validated plan as a new Roadmap version; archive the old one
    unless keep_old=True (parallel track).
    """
    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    Roadmap = _models.model("roadmaps", "Roadmap")
    Milestone = _models.model("roadmaps", "Milestone")
    old = _models.active_roadmap(user)
    highest = Roadmap.objects.filter(user=user).order_by("-version").first()
    version = (highest.version + 1) if highest is not None else 1
    is_primary = True
    if old is not None and not keep_old:
        old.status = "Archived"
        old.save(update_fields=["status"])
    elif old is not None and keep_old:
        is_primary = False
    roadmap = Roadmap.objects.create(
        user=user,
        title=plan["title"],
        description=description or plan.get("description", ""),
        total_days=plan.get(
            "total_days", int(plan.get("total_weeks", 12)) * 7),
        version=version,
        status="Active",
        is_primary=is_primary,
        style=(style or "detailed"),
        custom_style=custom_requirements or "",
        source=plan.get("source", "Generated"),
        build_mode=(build_mode or "customised"),
        standard_key=standard_key or "",
        change_reason=change_reason or "",
        change_summary=change_summary or "",
        sources=plan.get("sources", {}),
        extras=extras if isinstance(extras, dict) else (plan.get("extras") or {}),
    )
    for order, milestone in enumerate(plan["milestones"]):
        # Study guidance travels with the milestone: what mistakes
        # to avoid + the effective way to cover it. When the plan
        # does not carry them (an old test plan, an LLM draft), the
        # engine's per-milestone note fills the gap, so no milestone
        # is ever shown without guidance. (Lazy import: the engine
        # imports this module, so a top-level import would cycle.)
        from agents.roadmap_engine import milestone_guidance

        default_mistake, default_way = milestone_guidance(milestone)
        Milestone.objects.create(
            roadmap=roadmap,
            title=milestone["title"],
            description=milestone.get("description", ""),
            order=order,
            start_date=milestone.get("start_date"),
            end_date=milestone.get("end_date"),
            items=milestone.get("items", []),
            mistakes_to_avoid=(
                milestone.get("mistakes_to_avoid") or default_mistake),
            effective_way=(
                milestone.get("effective_way") or default_way),
        )
    _models.log_agent(user, "roadmap", "saved",
                      f"roadmap v{version} saved")
    return roadmap


def get_today_tasks(user_id, day=None):
    """Return today's tasks for this user as a list of plain dicts."""
    DailyTask = _models.model("tasks", "DailyTask")
    day = day or _date.today()
    rows = DailyTask.objects.filter(user_id=user_id, date=day).order_by("id")
    return [
        {
            "id": row.id,
            "title": row.title,
            "date": str(row.date),
            "minutes": row.minutes,
            "status": row.status,
            "milestone_id": row.milestone_id,
            "verification_score": row.verification_score,
        }
        for row in rows
    ]


def mark_task_status(user_id, task_id, status, method=None):
    """Set one task's status (Done / Dismissed / Pending).

    Receives: user_id, task id, new status, optional completion method
    ('Chat' or 'Calendar'). Returns: the task as a dict, or None when
    the task does not belong to this user. Only the three SRS statuses
    are valid — anything else is refused (returns None, no save).
    """
    DailyTask = _models.model("tasks", "DailyTask")
    task = DailyTask.objects.filter(id=task_id, user_id=user_id).first()
    if task is None:
        return None
    if status not in ("Pending", "Done", "Dismissed"):
        return None  # only the three SRS statuses are valid
    task.status = status
    if method:
        task.completion_method = method
    task.save(update_fields=["status", "completion_method"])
    return {
        "id": task.id, "title": task.title, "date": str(task.date),
        "minutes": task.minutes, "status": task.status,
        "milestone_id": task.milestone_id,
        "verification_score": task.verification_score,
    }


def save_verification(user_id, task_id, score, feedback):
    """Save a verification score + feedback on one of the user's tasks.

    Receives: user_id, task id, score 0-100, feedback text.
    Returns: the task as a dict, or None when it is not their task.
    """
    DailyTask = _models.model("tasks", "DailyTask")
    task = DailyTask.objects.filter(id=task_id, user_id=user_id).first()
    if task is None:
        return None
    task.verification_score = max(0, min(100, int(score)))
    task.verification_feedback = feedback or ""
    task.save(update_fields=["verification_score", "verification_feedback"])
    return {
        "id": task.id, "title": task.title, "date": str(task.date),
        "minutes": task.minutes, "status": task.status,
        "milestone_id": task.milestone_id,
        "verification_score": task.verification_score,
    }


def get_progress(user_id):
    """Return progress numbers for this user (computed in Python).

    Receives: user_id. Returns: the dict from reports.compute_progress
    (roadmap_percent, streak, completion_rate_7d, avg_score, per_day,
    per_milestone). Imported lazily to avoid a circular import.
    """
    from reports.services import compute_progress

    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    return compute_progress(user)


def update_settings(user_id, **fields):
    """Update PlanSettings fields; bad values are ignored, not saved.

    Receives: user_id + any of daily_minutes, working_days,
    timezone, language. Returns: the settings as a plain dict.
    daily_minutes must be a positive number; working_days must be a
    list. There is no report-time setting any more (24 Nov 2026):
    reports are requested on demand from the Dashboard, so nothing
    here reads or writes a report time.
    """
    User = _models.get_user_model()
    user = User.objects.get(id=user_id)
    settings_row = _models.get_settings(user)
    if isinstance(fields.get("daily_minutes"), int) \
            and fields["daily_minutes"] > 0:
        settings_row.daily_minutes = fields["daily_minutes"]
    if isinstance(fields.get("working_days"), list):
        settings_row.working_days = fields["working_days"]
    if isinstance(fields.get("timezone"), str) and fields["timezone"]:
        settings_row.timezone = fields["timezone"]
    if isinstance(fields.get("language"), str) and fields["language"]:
        settings_row.language = fields["language"]
    settings_row.save()
    return {
        "daily_minutes": settings_row.daily_minutes,
        "working_days": list(settings_row.working_days or []),
        "timezone": settings_row.timezone,
        "language": settings_row.language,
    }
