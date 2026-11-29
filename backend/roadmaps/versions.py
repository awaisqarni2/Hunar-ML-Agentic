"""Roadmap versioning helper (SRS §3.2.5, §3.2.13).

What it does: new_version_from() copies a roadmap into a NEW
version (same milestones, with any edits applied) and archives the
old one. A manual edit — on the Roadmap page, in chat, or by
accepting an upload recommendation — is always saved as a new
version with reason "User Request" (or "Recommendation accepted"),
never by overwriting the old version in place.
Receives: a User, the old Roadmap row, and the edits to apply.
Returns: the new Roadmap row.
"""
from datetime import timedelta as _timedelta

from .models import Milestone, Roadmap


def new_version_from(user, roadmap, title=None, goal=None, style=None,
                     custom_style=None, description=None,
                     milestone_overrides=None,
                     recommendations=None, change_reason="User Request",
                     change_summary=""):
    """Copy a roadmap to a new version with edits applied.

    Receives: the user, the old Roadmap, and any of: a new title, a
    new goal (also saved on the Profile, and the title becomes
    "<goal> Roadmap" when no title is given), a new style, new
    custom-style text, a new 3-line description, milestone overrides {milestone_id: {title,
    description, duration_days, items}} (duration_days moves
    end_date to start_date + duration_days - 1), a recommendations
    list to carry over, and the change reason/summary. A milestone
    override may also add a whole new milestone: pass
    {"__add__": [milestone dicts]} as an extra key; pass
    {"__delete__": [milestone ids]} to drop milestones; pass
    {"__order__": [milestone ids in the new order]} to reorder them.
    A milestone patch may also carry "order" to move that one
    milestone (lower order = earlier). Returns: the new Roadmap row
    (Active, version old + 1). The old row becomes Archived. Never
    touches the old row's milestones.
    """
    from profiles.models import Profile

    if goal:
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.goal = goal
        profile.save(update_fields=["goal"])
        if title is None:
            title = f"{goal} Roadmap"
    old = roadmap
    new_roadmap = Roadmap.objects.create(
        user=user,
        title=title if title is not None else old.title,
        description=(description if description is not None
                     else old.description),
        total_days=old.total_days,
        version=old.version + 1,
        status=Roadmap.Status.ACTIVE,
        style=style if style is not None else old.style,
        custom_style=(custom_style if custom_style is not None
                      else old.custom_style),
        source=old.source,
        # A new version keeps how the plan was built.
        build_mode=old.build_mode,
        standard_key=old.standard_key,
        recommendations=(recommendations if recommendations is not None
                         else list(old.recommendations or [])),
        change_reason=change_reason,
        change_summary=change_summary or old.change_summary,
        sources=list(old.sources or []),
    )
    old.status = Roadmap.Status.ARCHIVED
    old.save(update_fields=["status"])
    overrides = dict(milestone_overrides or {})
    added = overrides.pop("__add__", []) or []
    delete_ids = set(overrides.pop("__delete__", []) or [])
    new_order = overrides.pop("__order__", None)
    old_milestones = list(Milestone.objects.filter(
        roadmap=old).order_by("order", "id"))
    if delete_ids:
        old_milestones = [m for m in old_milestones
                          if m.id not in delete_ids]
    if new_order:
        # Reorder by the given id list; any milestone not named
        # keeps its place after the named ones, in old order.
        rank = {mid: pos for pos, mid in enumerate(new_order)}
        old_milestones.sort(
            key=lambda m: (rank.get(m.id, len(rank)), m.order))
    # A per-milestone "order" patch moves just that milestone:
    # sort by (patched order, old order) so a lower number comes
    # first and ties keep the old sequence.
    patched_order = {}
    for milestone in old_milestones:
        patch = overrides.get(milestone.id, {}) or {}
        if patch.get("order") is not None:
            try:
                patched_order[milestone.id] = int(patch["order"])
            except (TypeError, ValueError):
                pass
    if patched_order:
        old_milestones.sort(
            key=lambda m: (patched_order.get(m.id, m.order), m.order))
    for position, milestone in enumerate(old_milestones):
        patch = overrides.get(milestone.id, {}) or {}
        start = milestone.start_date
        end = milestone.end_date
        if patch.get("duration_days") is not None:
            # A milestone with no start date yet starts today.
            from datetime import date as _date

            if start is None:
                start = _date.today()
            end = start + _timedelta(days=int(patch["duration_days"]) - 1)
        Milestone.objects.create(
            roadmap=new_roadmap,
            title=patch.get("title", milestone.title),
            description=patch.get("description", milestone.description),
            # The new position in the reordered list — not the old
            # order value — so a reorder survives the copy.
            order=position,
            start_date=start,
            end_date=end,
            items=patch.get("items", list(milestone.items or [])),
            mistakes_to_avoid=milestone.mistakes_to_avoid,
            effective_way=milestone.effective_way,
            details=milestone.details,
        )
    # Whole new milestones (recommendation "add milestone"): dated
    # after the last copied milestone, in order.
    order = Milestone.objects.filter(roadmap=new_roadmap).count()
    cursor = None
    last = (Milestone.objects.filter(roadmap=new_roadmap)
            .order_by("-end_date").first())
    if last is not None and last.end_date is not None:
        cursor = last.end_date + _timedelta(days=1)
    from datetime import date as _date

    for item in added:
        duration = max(1, int(item.get("duration_days") or 7))
        start = cursor or _date.today()
        Milestone.objects.create(
            roadmap=new_roadmap,
            title=item.get("title", "New milestone"),
            description=item.get("description", ""),
            order=order,
            start_date=start,
            end_date=start + _timedelta(days=duration - 1),
            items=item.get("items", []),
            mistakes_to_avoid=item.get("mistakes_to_avoid", ""),
            effective_way=item.get("effective_way", ""),
        )
        order += 1
        cursor = start + _timedelta(days=duration)
    # Keep the stored dates honest. The day view derives its spans
    # from the milestones' CURRENT minutes (tasks.services.
    # allocate_spans), so after an edit the stored start/end dates
    # are re-derived the same way — otherwise the milestone header
    # on the Roadmap page (which shows the stored dates) would
    # disagree with the days on the page. One exception: an edit
    # that sets an explicit duration_days — the user asked for
    # those lengths, so the stored dates stay exactly as the patch
    # set them (the day view still derives from minutes, so a
    # duration edit that changes no minutes does not move the day
    # boundaries — that is a known limit, see CONTRACT §11.5).
    explicit_duration = any(
        (patch.get("duration_days") is not None)
        for patch in overrides.values()) or any(
        (item.get("duration_days") is not None) for item in added)
    if not explicit_duration:
        _restamp_dates(user, new_roadmap)
    return new_roadmap


def _restamp_dates(user, roadmap):
    """Rewrite a roadmap's stored milestone dates, proportionally.

    Receives: the user + the (new-version) Roadmap row. Re-dates
    its milestones in order with tasks.services.allocate_spans —
    the same helper the day view uses — anchored at the earliest
    stored start date (today when nothing is dated), tiling
    exactly roadmap.total_days. Only the dates change: titles,
    items, order and guidance are untouched. Called by
    new_version_from after an edit, so the stored dates the
    Roadmap page header shows always match the derived day view.
    (Lazy imports: versions.py must not import the agents/tasks
    packages at the top — they import the roadmaps models.)
    """
    from datetime import date as _date

    from agents import _models
    from tasks.services import allocate_spans, normalize_working_days

    milestones = list(Milestone.objects.filter(
        roadmap=roadmap).order_by("order", "id"))
    if not milestones:
        return
    dated = [m.start_date for m in milestones if m.start_date]
    start = min(dated) if dated else _date.today()
    minutes = [sum(int(item.get("minutes") or 0)
                   for item in (m.items or [])
                   if (item.get("title") or "").strip()
                   and int(item.get("minutes") or 0) > 0)
               for m in milestones]
    settings = _models.get_settings(user)
    working = normalize_working_days(settings.working_days)
    total_days = max(1, int(roadmap.total_days or 0))
    spans = allocate_spans(minutes, total_days, working, start)
    for milestone, (span_start, span_end) in zip(milestones, spans):
        milestone.start_date = span_start
        milestone.end_date = span_end
        milestone.save(update_fields=["start_date", "end_date"])
