"""Supervisor agent actions: chat commands about EXISTING things.

What it does: ONE action layer for the whole system through chat.
Every action is a plain Python function taking (user, **params) and
returning a plain-words dict {ok, message, data} — and, when the
action is destructive, {confirm: {question, action, params}} instead
of doing anything yet. Two calling paths use the SAME functions:
(a) a real LLM provider, through tool/function calling (see
llm.ask_llm_with_tools — the model picks the action, we run it);
(b) SmartLocal (no key), through the pattern parser in this file.
Both paths call run_action(), never a second implementation.

The actions cover: milestones / topics / sub-topics (add, rename,
delete, reorder, move to a day), roadmap title / description /
active / delete, tasks (add, delete, mark Done/Dismissed), profile
(goal, level, skills), settings (daily minutes, report time),
daily report, missed-day check-in, and read-only shows (tasks,
goal, progress, roadmap, settings). Building a NEW roadmap stays
on the existing interview flow (agents/roadmap.py) — actions are
for commands about things that already exist.

Safety: destructive actions (delete a roadmap, a milestone, a
topic, dismiss many tasks) ask ONE short confirmation first
("Delete the 'Python Basics' milestone? Reply yes to confirm.")
and only run on "yes" — the pending confirmation lives in the
chat.PendingAction row, so it survives a refresh. Admin-only
actions (LLM providers, users, system settings) stay admin-only
in chat too: a non-admin gets a plain refusal. Every action
filters by request.user — never another user's data. Every reply
is plain words saying exactly what was done, and no model or
provider name ever appears in it. Actions are logged to AgentLog
(action name only — never chat text or PINs).
"""
import re

from . import _models
from . import tools

# ---------------------------------------------------------------------------
# Small helpers: the user's real data, and reference resolution.
# ---------------------------------------------------------------------------

_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4,
             "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
             "ninth": 9, "tenth": 10, "last": -1}

# The last thing an action (or a mention in chat) pointed at, per
# user id: {"kind": "milestone"|"topic"|"subtopic"|"task",
# "milestone_id": int, "item_index": int, "sub_index": int,
# "task_id": int, "title": str}. "Rename that milestone" and
# "delete it" resolve against this, plus the recent chat history
# (see _mention_in_history) — the thing just mentioned wins.
_LAST_REF = {}


def _remember(user, kind, **fields):
    """Remember what an action just pointed at (for "that" / "it")."""
    ref = {"kind": kind}
    ref.update(fields)
    _LAST_REF[user.id] = ref
    return ref


def _recent_user_texts(user, limit=5):
    """The user's last few chat messages, newest first (plain text)."""
    try:
        Message = _models.model("chat", "Message")
        if Message is None:
            return []
        rows = Message.objects.filter(user=user, role="user").order_by(
            "-created_at", "-id")[:limit]
        return [(row.text or "") for row in rows]
    except Exception:
        return []


def _mention_in_history(user, kind):
    """A milestone/topic number the user mentioned recently, or None.

    Receives: a User + "milestone" / "topic" / "task". Returns: the
    1-based number from the newest message that names one ("change
    milestone 2 title", "the second topic"), or None. Used when
    "that milestone" has nothing remembered yet — the mention in
    the conversation before is the reference.
    """
    patterns = {
        "milestone": re.compile(
            r"milestone\s+(\d+)|"
            r"(first|second|third|fourth|fifth|sixth|seventh|eighth|"
            r"ninth|tenth)\s+milestone", re.IGNORECASE),
        "topic": re.compile(
            r"topic\s+(\d+)|"
            r"(first|second|third|fourth|fifth|sixth|seventh|eighth|"
            r"ninth|tenth)\s+topic", re.IGNORECASE),
        "task": re.compile(r"task\s+(\d+)", re.IGNORECASE),
    }
    pattern = patterns.get(kind)
    if pattern is None:
        return None
    for text in _recent_user_texts(user):
        match = pattern.search(text or "")
        if match:
            if match.group(1):
                return int(match.group(1))
            word = (match.group(2) or "").lower()
            return _ORDINALS.get(word)
    return None


def _active_roadmap(user):
    """The user's Active roadmap, or None."""
    return _models.active_roadmap(user)


def _milestones(user, roadmap=None):
    """The roadmap's milestones in order (Active roadmap by default)."""
    roadmap = roadmap or _active_roadmap(user)
    if roadmap is None:
        return [], None
    Milestone = _models.model("roadmaps", "Milestone")
    rows = list(Milestone.objects.filter(roadmap=roadmap)
                .order_by("order", "id"))
    return rows, roadmap


def _all_topics(user, roadmap=None):
    """Every topic of the roadmap, in order: [(milestone, index, item)]."""
    rows, roadmap = _milestones(user, roadmap)
    out = []
    for milestone in rows:
        for index, item in enumerate(milestone.items or []):
            out.append((milestone, index, item))
    return out, roadmap


def _clean_title(raw):
    """A title as the user typed it: quotes stripped, "the" kept off."""
    text = (raw or "").strip().strip("\"'").strip()
    text = re.sub(r"^(the|a|an)\s+", "", text, flags=re.IGNORECASE)
    return text.strip().strip("\"'")


def _resolve_number(word):
    """A number word or digits -> int, or None ("second" -> 2)."""
    if word is None:
        return None
    text = str(word).strip().lower()
    if text.isdigit():
        return int(text)
    if text in _ORDINALS:
        return _ORDINALS[text]
    match = re.match(r"(\d+)(st|nd|rd|th)$", text)
    if match:
        return int(match.group(1))
    return None


def _is_that(text):
    """True when the reference is "that" / "it" / "this one"."""
    return (text or "").strip().lower() in (
        "that", "it", "this", "this one", "that one")


def resolve_milestone(user, ref):
    """Resolve a milestone reference against the user's real data.

    Receives: a User + a reference — a 1-based number, a title (or
    part of one), "that"/"it", or None. Returns: (Milestone row,
    error-or-None). A number out of range is an error ("That
    milestone does not exist"); a title that matches nothing is an
    error too; "that" with nothing remembered and nothing in
    history asks ONE clarifying question instead of guessing.
    When there is exactly one milestone, "that" / "the milestone"
    means it. Never raises.
    """
    rows, roadmap = _milestones(user)
    if roadmap is None:
        return None, "You don't have a roadmap yet, so there is no milestone to change."
    if ref is None or _is_that(ref) or (ref or "").strip().lower() in (
            "the milestone", "milestone"):
        if len(rows) == 1:
            return rows[0], None
        remembered = _LAST_REF.get(user.id) or {}
        if remembered.get("kind") == "milestone" \
                and remembered.get("milestone_id"):
            found = next((m for m in rows
                          if m.id == remembered["milestone_id"]), None)
            if found is not None:
                return found, None
        number = _mention_in_history(user, "milestone")
        if number is not None and 1 <= number <= len(rows):
            return rows[number - 1], None
        if len(rows) == 0:
            return None, "Your roadmap has no milestones yet."
        names = ", ".join(f"{i + 1}. {m.title}"
                          for i, m in enumerate(rows))
        return None, ("Which milestone do you mean? Your roadmap has: "
                      f"{names}.")
    number = _resolve_number(ref)
    if number is not None:
        if number == -1 and rows:
            return rows[-1], None
        if 1 <= number <= len(rows):
            return rows[number - 1], None
        return None, (f"That milestone does not exist — your roadmap "
                      f"has {len(rows)} milestone(s).")
    wanted = _clean_title(ref).lower()
    for milestone in rows:
        if wanted and wanted in milestone.title.lower():
            return milestone, None
    return None, (f"I could not find a milestone called '{ref}' — "
                  "your roadmap has: " + ", ".join(m.title for m in rows)
                  + ".")


def resolve_topic(user, ref, milestone_ref=None):
    """Resolve a topic reference: (milestone, index, item, error).

    Receives: a User, a topic reference (1-based number in the
    whole roadmap, a title, "that"/"it"), and an optional milestone
    reference (a number inside that milestone). Returns:
    (milestone, item_index, item, error-or-None). "The second
    topic" counts in roadmap order; "topic 2 in milestone 1"
    counts inside that milestone. Never raises.
    """
    rows, roadmap = _milestones(user)
    if roadmap is None:
        return None, None, None, "You don't have a roadmap yet, so there is no topic to change."
    if milestone_ref is not None:
        milestone, error = resolve_milestone(user, milestone_ref)
        if error:
            return None, None, None, error
        items = milestone.items or []
        number = _resolve_number(ref)
        if number is not None:
            if 1 <= number <= len(items):
                return milestone, number - 1, items[number - 1], None
            return None, None, None, (
                f"That topic does not exist — '{milestone.title}' has "
                f"{len(items)} topic(s).")
        wanted = _clean_title(ref).lower()
        for index, item in enumerate(items):
            if wanted and wanted in (item.get("title", "")).lower():
                return milestone, index, item, None
        return None, None, None, (
            f"I could not find a topic called '{ref}' in "
            f"'{milestone.title}'.")
    topics, _ = _all_topics(user, roadmap)
    if not topics:
        return None, None, None, "Your roadmap has no topics yet."
    if ref is None or _is_that(ref) or (ref or "").strip().lower() in (
            "the topic", "topic"):
        remembered = _LAST_REF.get(user.id) or {}
        if remembered.get("kind") == "topic" \
                and remembered.get("milestone_id") is not None:
            found = next(
                ((m, i, item) for m, i, item in topics
                 if m.id == remembered["milestone_id"]
                 and i == remembered.get("item_index")),
                None)
            if found is not None:
                return found[0], found[1], found[2], None
        number = _mention_in_history(user, "topic")
        if number is not None and 1 <= number <= len(topics):
            milestone, index, item = topics[number - 1]
            return milestone, index, item, None
        if len(topics) == 1:
            milestone, index, item = topics[0]
            return milestone, index, item, None
        return None, None, None, (
            "Which topic do you mean? Say the topic number or its "
            "name — for example, 'the second topic' or the topic's "
            "title.")
    number = _resolve_number(ref)
    if number is not None:
        if number == -1:
            milestone, index, item = topics[-1]
            return milestone, index, item, None
        if 1 <= number <= len(topics):
            milestone, index, item = topics[number - 1]
            return milestone, index, item, None
        return None, None, None, (
            f"That topic does not exist — your roadmap has "
            f"{len(topics)} topic(s).")
    wanted = _clean_title(ref).lower()
    for milestone, index, item in topics:
        if wanted and wanted in (item.get("title", "")).lower():
            return milestone, index, item, None
    return None, None, None, (
        f"I could not find a topic called '{ref}' on your roadmap.")


def resolve_subtopic(user, topic_ref, sub_ref, milestone_ref=None):
    """Resolve a sub-topic: (milestone, index, sub_index, title, error)."""
    milestone, index, item, error = resolve_topic(
        user, topic_ref, milestone_ref)
    if error:
        return None, None, None, None, error
    from agents.roadmap_engine import item_subtopics_list

    subs = item_subtopics_list(item)
    if not subs:
        return None, None, None, None, (
            f"'{item.get('title', '')}' has no sub-topics yet.")
    number = _resolve_number(sub_ref)
    if number is not None:
        if number == -1:
            return milestone, index, len(subs) - 1, subs[-1], None
        if 1 <= number <= len(subs):
            return milestone, index, number - 1, subs[number - 1], None
        return None, None, None, None, (
            f"That sub-topic does not exist — '{item.get('title', '')}' "
            f"has {len(subs)} sub-topic(s).")
    wanted = _clean_title(sub_ref).lower()
    for position, title in enumerate(subs):
        if wanted and wanted in title.lower():
            return milestone, index, position, title, None
    return None, None, None, None, (
        f"I could not find a sub-topic called '{sub_ref}' under "
        f"'{item.get('title', '')}'.")


def _new_version(user, roadmap, summary, **kwargs):
    """Save a roadmap edit as a new version (reason "User Request").

    Receives: the User, the old Roadmap, a summary, and the
    new_version_from() kwargs (milestone_overrides, title,
    description, ...). Returns: the new Roadmap row.
    """
    from roadmaps.versions import new_version_from

    return new_version_from(user, roadmap, change_reason="User Request",
                            change_summary=summary, **kwargs)


def _refresh_tasks(user):
    """Rebuild the next 7 days of tasks from the Active roadmap."""
    from tasks.services import assign_tasks

    try:
        assign_tasks(user, days_ahead=7)
    except Exception:
        pass  # tasks refresh must never break the action's reply


def _result(ok, message, data=None, confirm=None):
    """One action result dict, in the shape run_action returns."""
    out = {"ok": ok, "message": message, "data": data or {}}
    if confirm is not None:
        out["confirm"] = confirm
    return out


# ---------------------------------------------------------------------------
# The actions. Each takes (user, **params) and returns a result dict.
# They reuse tools.py and roadmaps/tasks logic underneath — there is
# no second implementation of any action here.
# ---------------------------------------------------------------------------

def action_rename_milestone(user, milestone_ref=None, new_title=""):
    """Rename a milestone (new version)."""
    milestone, error = resolve_milestone(user, milestone_ref)
    if error:
        return _result(False, error)
    roadmap = milestone.roadmap
    new_title = _clean_title(new_title)
    if not new_title:
        return _result(False, "What should the milestone be called?")
    old = milestone.title
    _new_version(user, roadmap, f"Milestone '{old}' renamed in chat.",
                 milestone_overrides={milestone.id: {"title": new_title}})
    _remember(user, "milestone", milestone_id=milestone.id, title=new_title)
    _models.log_agent(user, "supervisor", "action", "rename_milestone")
    return _result(True, f"Renamed '{old}' to '{new_title}' in your "
                         f"{roadmap.title}.",
                   {"milestone_id": milestone.id, "title": new_title})


def action_add_milestone(user, title="", description="", duration_days=7):
    """Add a milestone at the end of the Active roadmap (new version)."""
    roadmap = _active_roadmap(user)
    if roadmap is None:
        return _result(False, "You don't have a roadmap yet — tell me "
                              "your goal and I'll build one first.")
    title = _clean_title(title)
    if not title:
        return _result(False, "What should the new milestone be called?")
    new_roadmap = _new_version(
        user, roadmap, f"Milestone '{title}' added in chat.",
        milestone_overrides={"__add__": [{
            "title": title, "description": description or "",
            "duration_days": max(1, int(duration_days or 7)),
            "items": []}]})
    milestones, _ = _milestones(user, new_roadmap)
    added = milestones[-1] if milestones else None
    _remember(user, "milestone",
              milestone_id=added.id if added else None, title=title)
    _models.log_agent(user, "supervisor", "action", "add_milestone")
    return _result(True, f"Added the '{title}' milestone to your "
                         f"{roadmap.title}.",
                   {"milestone_id": added.id if added else None})


def action_delete_milestone(user, milestone_ref=None, confirmed=False):
    """Delete a milestone — asks for confirmation first (destructive)."""
    milestone, error = resolve_milestone(user, milestone_ref)
    if error:
        return _result(False, error)
    if not confirmed:
        return _result(False, "",
                       confirm={"question":
                                f"Delete the '{milestone.title}' "
                                "milestone? Reply yes to confirm.",
                                "action": "delete_milestone",
                                "params": {"milestone_ref": milestone_ref}})
    roadmap = milestone.roadmap
    from roadmaps.views import _drop_topic_tasks

    _drop_topic_tasks(user, milestone)
    _new_version(user, roadmap,
                 f"Milestone '{milestone.title}' deleted in chat.",
                 milestone_overrides={"__delete__": [milestone.id]})
    _models.log_agent(user, "supervisor", "action", "delete_milestone")
    return _result(True, f"Deleted the '{milestone.title}' milestone "
                         f"from your {roadmap.title}.")


def action_reorder_milestone(user, milestone_ref=None, position=None):
    """Move a milestone to a new position (1-based, new version)."""
    milestone, error = resolve_milestone(user, milestone_ref)
    if error:
        return _result(False, error)
    rows, roadmap = _milestones(user)
    number = _resolve_number(position)
    if number is None or not 1 <= number <= len(rows):
        return _result(False, f"Which position? Your roadmap has "
                              f"{len(rows)} milestone(s) — say a number "
                              "from 1 to "
                              f"{len(rows)}.")
    _new_version(user, roadmap,
                 f"Milestone '{milestone.title}' moved in chat.",
                 milestone_overrides={milestone.id: {"order": number - 1}})
    # A new version means new milestone rows: rebuild the next
    # 7 days of tasks from the Active roadmap so Today follows.
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action", "reorder_milestone")
    return _result(True, f"Moved '{milestone.title}' to position "
                         f"{number} in your {roadmap.title}.")


def action_rename_topic(user, topic_ref=None, new_title="",
                        milestone_ref=None):
    """Rename a topic (new version) and rename its tasks too."""
    milestone, index, item, error = resolve_topic(
        user, topic_ref, milestone_ref)
    if error:
        return _result(False, error)
    new_title = _clean_title(new_title)
    if not new_title:
        return _result(False, "What should the topic be called?")
    old = item.get("title", "")
    items = [dict(i) for i in (milestone.items or [])]
    items[index] = dict(items[index])
    items[index]["title"] = new_title
    _new_version(user, milestone.roadmap,
                 f"Topic '{old}' renamed in chat.",
                 milestone_overrides={milestone.id: {"items": items}})
    from roadmaps.views import _rename_topic_tasks

    _rename_topic_tasks(user, old, new_title)
    _refresh_tasks(user)
    _remember(user, "topic", milestone_id=milestone.id,
              item_index=index, title=new_title)
    _models.log_agent(user, "supervisor", "action", "rename_topic")
    return _result(True, f"Renamed '{old}' to '{new_title}' in your "
                         f"{milestone.roadmap.title}.",
                   {"milestone_id": milestone.id, "item_index": index})


def action_add_topic(user, title="", day_number=None, milestone_ref=None,
                     description="", minutes=60, subtopics=None):
    """Add a topic — to a day, or to a milestone, or to today's one."""
    roadmap = _active_roadmap(user)
    if roadmap is None:
        return _result(False, "You don't have a roadmap yet — tell me "
                              "your goal and I'll build one first.")
    title = _clean_title(title)
    if not title:
        return _result(False, "What should the new topic be called?")
    milestone = None
    if day_number is not None:
        from tasks.services import milestone_for_day

        milestone, _day = milestone_for_day(user, roadmap, day_number)
        if milestone is None:
            return _result(False, f"Day {day_number} does not exist on "
                                  "your roadmap.")
    elif milestone_ref is not None:
        milestone, error = resolve_milestone(user, milestone_ref)
        if error:
            return _result(False, error)
    else:
        # No day or milestone named: today's milestone — the one
        # the user is working on right now.
        from datetime import date as _date

        from tasks.services import roadmap_day_plan

        plan = roadmap_day_plan(user, roadmap)
        dated = [m.start_date for m in _milestones(user)[0]
                 if m.start_date]
        start = min(dated) if dated else _date.today()
        today_no = (_date.today() - start).days + 1
        from tasks.services import milestone_for_day

        milestone, _day = milestone_for_day(user, roadmap, today_no)
        if milestone is None:
            rows, _ = _milestones(user)
            milestone = rows[0] if rows else None
    if milestone is None:
        return _result(False, "Your roadmap has no milestones yet.")
    items = [dict(i) for i in (milestone.items or [])]
    items.append({
        "title": title, "description": description or "",
        "minutes": max(15, int(minutes or 60)),
        "video_title": "", "video_channel": "",
        "doc_title": "", "doc_url": "",
        "practice": f"Practise: {title}.",
        "subtopics": list(subtopics or []),
    })
    # The milestone's position, so the new row can be found after
    # the version save (new_version_from mints new milestone rows,
    # in the same order — the old id is stale afterwards).
    old_rows, _ = _milestones(user)
    position = [m.id for m in old_rows].index(milestone.id) \
        if milestone.id in [m.id for m in old_rows] else 0
    new_roadmap = _new_version(
        user, roadmap, f"Topic '{title}' added in chat.",
        milestone_overrides={milestone.id: {"items": items}})
    _refresh_tasks(user)
    _remember(user, "topic", milestone_id=milestone.id,
              item_index=len(items) - 1, title=title)
    _models.log_agent(user, "supervisor", "action", "add_topic")
    # The topic is appended last in its milestone, so it lands on
    # that milestone's last day — NOT necessarily the day the user
    # asked for. Say the actual day, never the requested one.
    where = f"'{milestone.title}'"
    if day_number is not None:
        actual = _day_of_topic(user, new_roadmap, position,
                               len(items) - 1)
        where = f"day {actual}" if actual is not None \
            else f"'{milestone.title}'"
    return _result(True, f"Added the '{title}' topic to {where} in "
                         f"your {roadmap.title}.",
                   {"milestone_id": milestone.id})


def _day_of_topic(user, roadmap, milestone_position, item_index):
    """First day number where one item sits in the day plan.

    Receives: the User, the (new) Roadmap row, the milestone's
    0-based position in the roadmap, and the item's 0-based index
    inside its milestone. Returns: the 1-based day number, or None
    when the item is on no day. Matches the milestone by position
    and the item by its index, so a repeated title elsewhere
    cannot fool it. Never raises.
    """
    try:
        from tasks.services import roadmap_day_plan

        rows, _ = _milestones(user, roadmap)
        if milestone_position >= len(rows):
            return None
        days = roadmap_day_plan(user, roadmap).get(
            rows[milestone_position].id, [])
        for day in days:
            for topic in day.get("topics") or []:
                if topic.get("item_index") == item_index:
                    return day.get("day_number")
    except Exception:
        pass
    return None


def action_delete_topic(user, topic_ref=None, milestone_ref=None,
                        confirmed=False):
    """Delete a topic — asks for confirmation first (destructive)."""
    milestone, index, item, error = resolve_topic(
        user, topic_ref, milestone_ref)
    if error:
        return _result(False, error)
    title = item.get("title", "")
    if not confirmed:
        return _result(False, "",
                       confirm={"question":
                                f"Delete the '{title}' topic? Reply yes "
                                "to confirm.",
                                "action": "delete_topic",
                                "params": {"topic_ref": topic_ref,
                                           "milestone_ref": milestone_ref}})
    items = [dict(i) for i in (milestone.items or [])]
    items.pop(index)
    _new_version(user, milestone.roadmap,
                 f"Topic '{title}' deleted in chat.",
                 milestone_overrides={milestone.id: {"items": items}})
    from roadmaps.views import _delete_topic_tasks

    _delete_topic_tasks(user, title)
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action", "delete_topic")
    return _result(True, f"Deleted the '{title}' topic from your "
                         f"{milestone.roadmap.title}.")


def action_move_topic(user, topic_ref=None, day_number=None,
                      milestone_ref=None):
    """Move a topic to another day (new version; tasks refreshed)."""
    milestone, index, item, error = resolve_topic(
        user, topic_ref, milestone_ref)
    if error:
        return _result(False, error)
    roadmap = milestone.roadmap
    if day_number is None:
        return _result(False, "Which day should I move it to? Say a "
                              "day number — for example, 'move it to "
                              "day 5'.")
    from tasks.services import milestone_for_day

    target, _day = milestone_for_day(user, roadmap, day_number)
    if target is None:
        return _result(False, f"Day {day_number} does not exist on "
                              "your roadmap.")
    title = item.get("title", "")
    overrides = {}
    if target.id == milestone.id:
        items = [dict(i) for i in (milestone.items or [])]
        moved = items.pop(index)
        items.append(moved)  # to the end of the same milestone
        overrides = {milestone.id: {"items": items}}
    else:
        old_items = [dict(i) for i in (milestone.items or [])]
        moved = old_items.pop(index)
        new_items = [dict(i) for i in (target.items or [])]
        new_items.append(moved)
        overrides = {milestone.id: {"items": old_items},
                     target.id: {"items": new_items}}
    _new_version(user, roadmap, f"Topic '{title}' moved in chat.",
                 milestone_overrides=overrides)
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action", "move_topic")
    return _result(True, f"Moved '{title}' to day {day_number} "
                         f"('{target.title}') in your {roadmap.title}.")


def action_rename_subtopic(user, topic_ref=None, subtopic_ref=None,
                           new_title="", milestone_ref=None):
    """Rename a sub-topic (new version)."""
    milestone, index, sub_index, _old, error = resolve_subtopic(
        user, topic_ref, subtopic_ref, milestone_ref)
    if error:
        return _result(False, error)
    new_title = _clean_title(new_title)
    if not new_title:
        return _result(False, "What should the sub-topic be called?")
    from agents.roadmap_engine import item_subtopics_list

    items = [dict(i) for i in (milestone.items or [])]
    subs = item_subtopics_list(items[index])
    old = subs[sub_index]
    subs[sub_index] = new_title
    items[index] = dict(items[index])
    items[index]["subtopics"] = subs
    _new_version(user, milestone.roadmap,
                 f"Sub-topic '{old}' renamed in chat.",
                 milestone_overrides={milestone.id: {"items": items}})
    _models.log_agent(user, "supervisor", "action", "rename_subtopic")
    return _result(True, f"Renamed the sub-topic '{old}' to "
                         f"'{new_title}'.")


def action_add_subtopic(user, topic_ref=None, title="",
                        milestone_ref=None):
    """Add a sub-topic under a topic (new version)."""
    milestone, index, item, error = resolve_topic(
        user, topic_ref, milestone_ref)
    if error:
        return _result(False, error)
    title = _clean_title(title)
    if not title:
        return _result(False, "What should the new sub-topic be called?")
    from agents.roadmap_engine import item_subtopics_list

    items = [dict(i) for i in (milestone.items or [])]
    subs = item_subtopics_list(items[index])
    subs.append(title)
    items[index] = dict(items[index])
    items[index]["subtopics"] = subs
    _new_version(user, milestone.roadmap,
                 f"Sub-topic '{title}' added in chat.",
                 milestone_overrides={milestone.id: {"items": items}})
    _models.log_agent(user, "supervisor", "action", "add_subtopic")
    return _result(True, f"Added the sub-topic '{title}' under "
                         f"'{item.get('title', '')}'.")


def action_delete_subtopic(user, topic_ref=None, subtopic_ref=None,
                           milestone_ref=None):
    """Delete a sub-topic (new version; small change, no confirm)."""
    milestone, index, sub_index, old, error = resolve_subtopic(
        user, topic_ref, subtopic_ref, milestone_ref)
    if error:
        return _result(False, error)
    from agents.roadmap_engine import item_subtopics_list

    items = [dict(i) for i in (milestone.items or [])]
    subs = item_subtopics_list(items[index])
    subs.pop(sub_index)
    items[index] = dict(items[index])
    items[index]["subtopics"] = subs
    _new_version(user, milestone.roadmap,
                 f"Sub-topic '{old}' deleted in chat.",
                 milestone_overrides={milestone.id: {"items": items}})
    _models.log_agent(user, "supervisor", "action", "delete_subtopic")
    return _result(True, f"Deleted the sub-topic '{old}'.")


def action_edit_roadmap_title(user, new_title=""):
    """Rename the roadmap itself (new version)."""
    roadmap = _active_roadmap(user)
    if roadmap is None:
        return _result(False, "You don't have a roadmap yet.")
    new_title = _clean_title(new_title)
    if not new_title:
        return _result(False, "What should the roadmap be called?")
    old = roadmap.title
    _new_version(user, roadmap, "Roadmap title changed in chat.",
                 title=new_title)
    # A new version means new milestone rows: rebuild the next
    # 7 days of tasks from the Active roadmap so Today follows.
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action", "edit_roadmap_title")
    return _result(True, f"Done — your roadmap is now called "
                         f"'{new_title}' (was '{old}').")


def action_edit_roadmap_description(user, new_description=""):
    """Replace the roadmap's 3-line description (new version)."""
    roadmap = _active_roadmap(user)
    if roadmap is None:
        return _result(False, "You don't have a roadmap yet.")
    new_description = (new_description or "").strip()
    if not new_description:
        return _result(False, "What should the description say?")
    _new_version(user, roadmap, "Roadmap description changed in chat.",
                 description=new_description)
    # A new version means new milestone rows: rebuild the next
    # 7 days of tasks from the Active roadmap so Today follows.
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action",
                      "edit_roadmap_description")
    return _result(True, "Done — your roadmap description is updated.")


def action_set_active_roadmap(user, roadmap_ref=None):
    """Make one of the user's roadmaps the Active one."""
    Roadmap = _models.model("roadmaps", "Roadmap")
    rows = list(Roadmap.objects.filter(user=user).order_by("-version"))
    if not rows:
        return _result(False, "You don't have a roadmap yet.")
    target = None
    number = _resolve_number(roadmap_ref)
    if number is not None and 1 <= number <= len(rows):
        target = rows[number - 1]
    elif (roadmap_ref or "").strip():
        wanted = _clean_title(roadmap_ref).lower()
        for row in rows:
            if wanted and wanted in row.title.lower():
                target = row
                break
    if target is None:
        names = ", ".join(f"{row.title} (v{row.version})" for row in rows)
        return _result(False, "Which roadmap? You have: " + names + ".")
    Roadmap.objects.filter(user=user,
                           status=Roadmap.Status.ACTIVE).exclude(
        id=target.id).update(status=Roadmap.Status.ARCHIVED)
    target.status = Roadmap.Status.ACTIVE
    target.save(update_fields=["status"])
    # The active roadmap changed: rebuild the next 7 days of tasks
    # from it so Today follows the roadmap now in use.
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action", "set_active_roadmap")
    return _result(True, f"Done — '{target.title}' is now your active "
                         "roadmap.",
                   {"roadmap_id": target.id})


def action_delete_roadmap(user, roadmap_ref=None, confirmed=False):
    """Delete a whole roadmap — asks for confirmation first."""
    Roadmap = _models.model("roadmaps", "Roadmap")
    rows = list(Roadmap.objects.filter(user=user).order_by("-version"))
    if not rows:
        return _result(False, "You don't have a roadmap to delete.")
    target = None
    if roadmap_ref is None or _is_that(roadmap_ref):
        target = _active_roadmap(user) or rows[0]
    else:
        number = _resolve_number(roadmap_ref)
        if number is not None and 1 <= number <= len(rows):
            target = rows[number - 1]
        else:
            wanted = _clean_title(roadmap_ref).lower()
            for row in rows:
                if wanted and wanted in row.title.lower():
                    target = row
                    break
    if target is None:
        return _result(False, "I could not find that roadmap.")
    if not confirmed:
        return _result(False, "",
                       confirm={"question":
                                f"Delete the '{target.title}' roadmap? "
                                "This cannot be undone. Reply yes to "
                                "confirm.",
                                "action": "delete_roadmap",
                                "params": {"roadmap_ref": roadmap_ref}})
    title = target.title
    target.delete()
    # The roadmap is gone: rebuild the next 7 days of tasks so
    # Today no longer shows its tasks.
    _refresh_tasks(user)
    _models.log_agent(user, "supervisor", "action", "delete_roadmap")
    return _result(True, f"Deleted the '{title}' roadmap.")


def action_add_task(user, title="", date=None, minutes=30):
    """Add a manual task (today, tomorrow, or a YYYY-MM-DD date)."""
    from datetime import date as _date
    from datetime import timedelta as _timedelta

    title = _clean_title(title)
    if not title:
        return _result(False, "What should the task be called?")
    day = _date.today()
    if isinstance(date, str):
        lowered = date.lower()
        if lowered in ("tomorrow",):
            day = day + _timedelta(days=1)
        elif lowered not in ("today", ""):
            try:
                year, month, dom = [int(p) for p in lowered.split("-")]
                day = _date(year, month, dom)
            except (ValueError, TypeError):
                return _result(False, "I could not read that date — say "
                                      "'today', 'tomorrow', or a date "
                                      "like 2026-11-25.")
    if day < _date.today():
        return _result(False, "Tasks can only be added for today or a "
                              "future day.")
    DailyTask = _models.model("tasks", "DailyTask")
    task = DailyTask.objects.create(
        user=user, milestone=None, title=title, date=day,
        minutes=max(15, int(minutes or 30)), status="Pending")
    _models.log_agent(user, "supervisor", "action", "add_task")
    return _result(True, f"Added the task '{title}' for {day}.",
                   {"task_id": task.id, "date": str(day)})


def action_delete_task(user, task_ref=None, confirmed=False):
    """Delete one task (today's or future; past tasks are refused)."""
    from datetime import date as _date

    task, error = _resolve_task(user, task_ref)
    if error:
        return _result(False, error)
    if task.date < _date.today():
        return _result(False, "Only today's tasks and future tasks can "
                              "be deleted.")
    title = task.title
    task.delete()
    _models.log_agent(user, "supervisor", "action", "delete_task")
    return _result(True, f"Deleted the task '{title}'.")


def _resolve_task(user, ref):
    """Resolve a task: (row, error). Numbers count in today's list."""
    DailyTask = _models.model("tasks", "DailyTask")
    today_tasks = list(tools.get_today_tasks(user.id))
    if ref is None or _is_that(ref):
        remembered = _LAST_REF.get(user.id) or {}
        if remembered.get("kind") == "task" \
                and remembered.get("task_id"):
            row = DailyTask.objects.filter(
                id=remembered["task_id"], user=user).first()
            if row is not None:
                return row, None
        return None, ("Which task? Say its number or its name — for "
                      "example, 'task 2' or the task's title.")
    number = _resolve_number(ref)
    if number is not None:
        if 1 <= number <= len(today_tasks):
            task_id = today_tasks[number - 1]["id"]
            row = DailyTask.objects.filter(id=task_id, user=user).first()
            return row, None
        return None, (f"That task does not exist — you have "
                      f"{len(today_tasks)} task(s) today.")
    wanted = _clean_title(ref).lower()
    rows = DailyTask.objects.filter(user=user).order_by("-date", "id")
    for row in rows:
        if wanted and wanted in row.title.lower():
            return row, None
    return None, f"I could not find a task called '{ref}'."


def action_mark_task(user, task_ref=None, status="Done", confirmed=False):
    """Mark task(s) Done or Dismissed — one, or all of today's."""
    from datetime import date as _date

    DailyTask = _models.model("tasks", "DailyTask")
    if status not in ("Done", "Dismissed"):
        return _result(False, "I can only mark a task Done or Dismissed.")
    ref = (task_ref or "").strip().lower()
    if ref in ("today's tasks", "todays tasks", "today's", "all",
               "all today's tasks", "all of today's tasks", "them all"):
        rows = list(DailyTask.objects.filter(
            user=user, date=_date.today(), status="Pending"))
        if not rows:
            return _result(False, "You have no pending tasks today.")
        if len(rows) > 1 and status == "Dismissed" and not confirmed:
            return _result(
                False, "",
                confirm={"question":
                         f"Dismiss all {len(rows)} of today's tasks? "
                         "Reply yes to confirm.",
                         "action": "mark_task",
                         "params": {"task_ref": "today's tasks",
                                    "status": status}})
        for row in rows:
            row.status = status
            row.completion_method = "Chat"
            row.save(update_fields=["status", "completion_method"])
        _models.log_agent(user, "supervisor", "action", "mark_task")
        verb = "done" if status == "Done" else "dismissed"
        return _result(True, f"Marked {len(rows)} task(s) today as "
                             f"{verb}.")
    task, error = _resolve_task(user, task_ref)
    if error:
        return _result(False, error)
    task.status = status
    task.completion_method = "Chat"
    task.save(update_fields=["status", "completion_method"])
    _remember(user, "task", task_id=task.id, title=task.title)
    _models.log_agent(user, "supervisor", "action", "mark_task")
    verb = "done" if status == "Done" else "dismissed"
    return _result(True, f"Marked '{task.title}' as {verb}.",
                   {"task_id": task.id})


def action_set_profile(user, field="", value=""):
    """Set a profile field: goal, level, skills, or full name."""
    field = (field or "").strip().lower()
    value = (value or "").strip()
    if field not in ("goal", "level", "skills", "full_name"):
        return _result(False, "I can set your goal, level, skills, or "
                              "name — which one?")
    if field == "level":
        levels = {"beginner": "Beginner", "intermediate": "Intermediate",
                  "advanced": "Advanced"}
        if value.lower() not in levels:
            return _result(False, "Level must be Beginner, Intermediate, "
                                  "or Advanced.")
        value = levels[value.lower()]
        tools.update_profile(user.id, force=True, level=value)
        _models.log_agent(user, "supervisor", "action", "set_profile")
        return _result(True, f"Done — your level is now {value}.")
    if field == "skills":
        skills = [s.strip() for s in re.split(r"[,;]| and ", value)
                  if s.strip()]
        if not skills:
            return _result(False, "Which skills? Name them, separated "
                                  "by commas.")
        tools.update_profile(user.id, force=True, skills=skills)
        _models.log_agent(user, "supervisor", "action", "set_profile")
        return _result(True, "Done — your skills are now: "
                             + ", ".join(skills) + ".")
    if field == "goal":
        goal = _clean_title(value)
        if not goal:
            return _result(False, "What is your goal?")
        tools.update_profile(user.id, force=True, goal=goal)
        _models.log_agent(user, "supervisor", "action", "set_profile")
        return _result(True, f"Done — your goal is now {goal}.")
    tools.update_profile(user.id, force=True, full_name=value)
    _models.log_agent(user, "supervisor", "action", "set_profile")
    return _result(True, f"Done — your name is now {value}.")


def action_add_skill(user, skill=""):
    """Add one skill to the profile's skill list (no duplicates)."""
    skill = _clean_title(skill)
    if not skill:
        return _result(False, "Which skill should I add?")
    profile = _models.get_profile(user)
    skills = list(profile.skills or [])
    if skill.lower() in [s.lower() for s in skills]:
        return _result(True, f"'{skill}' is already in your skills.")
    skills.append(skill)
    tools.update_profile(user.id, force=True, skills=skills)
    _models.log_agent(user, "supervisor", "action", "add_skill")
    return _result(True, f"Added '{skill}' to your skills.")


def action_change_settings(user, daily_minutes=None):
    """Change settings: daily minutes.

    There is no report time to change any more (24 Nov 2026):
    reports are requested on demand from the Dashboard, so this
    action only ever changes daily minutes.
    """
    if daily_minutes is None:
        return _result(False, "What should I change — your daily "
                              "minutes?")
    fields = {}
    try:
        minutes = int(daily_minutes)
    except (TypeError, ValueError):
        return _result(False, "Daily minutes must be a number.")
    if not 15 <= minutes <= 480:
        return _result(False, "Daily minutes must be between 15 "
                              "and 480.")
    fields["daily_minutes"] = minutes
    updated = tools.update_settings(user.id, **fields)
    _models.log_agent(user, "supervisor", "action", "change_settings")
    return _result(
        True,
        f"Done — daily minutes are now {updated['daily_minutes']}.")


def action_generate_report(user):
    """Generate today's daily report (synchronous, as ever)."""
    from reports.services import generate_daily_report

    report = generate_daily_report(user)
    _models.log_agent(user, "supervisor", "action", "generate_report")
    return _result(True,
                   f"Your report for {report.report_date} is ready: "
                   f"{report.completed} of {report.assigned} tasks done "
                   f"({report.completion_rate}%). {report.summary}",
                   {"report_date": str(report.report_date),
                    "assigned": report.assigned,
                    "completed": report.completed,
                    "completion_rate": report.completion_rate})


def action_submit_checkin(user, choice="CarryOver", reason=""):
    """Submit the pending missed-day check-in (carry over / again)."""
    from datetime import date as _date

    from tasks.models import CheckIn, DailyTask

    choice = (choice or "").strip()
    if choice.lower().startswith("assign"):
        choice = "AssignAgain"
    else:
        choice = "CarryOver"
    checkin = CheckIn.objects.filter(
        user=user, status=CheckIn.Status.PENDING).first()
    if checkin is None:
        # None pending, but missed Pending tasks exist: make one
        # for that range first (same rule as GET /checkin/pending/).
        missed = DailyTask.objects.filter(
            user=user, status=DailyTask.Status.PENDING,
            date__lt=_date.today()).order_by("date")
        if not missed.exists():
            return _result(False, "You have no missed days to check in "
                                  "— nothing is overdue.")
        checkin = CheckIn.objects.create(
            user=user, date_from=missed.first().date,
            date_to=missed.last().date,
            status=CheckIn.Status.PENDING,
            recommendations=[
                f"Carry over {missed.count()} missed task(s) to today, "
                "or assign them again as fresh tasks."])
    unfinished = DailyTask.objects.filter(
        user=user, date__gte=checkin.date_from,
        date__lte=checkin.date_to, status=DailyTask.Status.PENDING)
    count = unfinished.count()
    today = _date.today()
    for task in unfinished:
        DailyTask.objects.create(
            user=user, milestone=task.milestone, title=task.title,
            date=today, minutes=task.minutes)
        task.status = DailyTask.Status.DISMISSED
        task.save(update_fields=["status"])
    checkin.reason = reason or checkin.reason
    checkin.choice = choice
    checkin.status = CheckIn.Status.DONE
    checkin.save(update_fields=["reason", "choice", "status"])
    _models.log_agent(user, "supervisor", "action", "submit_checkin")
    verb = ("carried over" if choice == "CarryOver"
            else "assigned again")
    return _result(True, f"Done — checked in {checkin.date_from} to "
                         f"{checkin.date_to}: {count} missed task(s) "
                         f"{verb} for today.")


def _is_admin(user):
    """True when the user may do admin actions (staff / Admin role)."""
    return bool(getattr(user, "is_staff", False)
                or getattr(user, "is_superuser", False)
                or getattr(user, "role", "") == "Admin")


def action_admin_list_users(user):
    """Admin only: list the users (names + roles, plain words)."""
    if not _is_admin(user):
        return _result(False, "Only an admin can do that.")
    User = _models.get_user_model()
    rows = list(User.objects.all().order_by("username")[:20])
    if not rows:
        return _result(True, "There are no users yet.")
    lines = [f"- {row.username} ({getattr(row, 'role', 'User')})"
             for row in rows]
    _models.log_agent(user, "supervisor", "action", "admin_list_users")
    return _result(True, "Users:\n" + "\n".join(lines),
                   {"count": User.objects.count()})


def action_admin_show_settings(user):
    """Admin only: show the system settings (weak-performance rule)."""
    if not _is_admin(user):
        return _result(False, "Only an admin can do that.")
    from reports.services import _DEFAULTS, _system_setting

    bits = [f"{key}: {_system_setting(key)}" for key in _DEFAULTS]
    _models.log_agent(user, "supervisor", "action", "admin_show_settings")
    return _result(True, "System settings:\n" + "\n".join(
        f"- {bit}" for bit in bits))


def action_show_tasks(user, when="today"):
    """Read-only: list today's (or tomorrow's) tasks, as the tracker does."""
    from datetime import date as _date
    from datetime import timedelta as _timedelta

    day = _date.today()
    label = "Today's tasks"
    if (when or "").strip().lower() in ("tomorrow",):
        day = day + _timedelta(days=1)
        label = "Tomorrow's tasks"
    tasks = tools.get_today_tasks(user.id, day=day)
    if not tasks:
        return _result(True, "You have no tasks for "
                             + ("tomorrow." if day != _date.today()
                                else "today yet. Build your roadmap "
                                "first — just tell me your goal."),
                       {"tasks": []})
    lines = []
    for task in tasks:
        mark = "done" if task["status"] == "Done" else "to do"
        lines.append(f"- {task['title']} ({task['minutes']} min, {mark})")
    return _result(True, f"{label}:\n" + "\n".join(lines),
                   {"tasks": tasks})


def action_show_goal(user):
    """Read-only: the user's goal, level and skills."""
    profile = tools.get_profile(user.id)
    goal = profile.get("goal") or "not set yet"
    level = profile.get("level") or "not set yet"
    skills = ", ".join(profile.get("skills") or []) or "none listed yet"
    return _result(True, f"Your goal is {goal}, your level is {level}, "
                         f"and your skills are {skills}.",
                   {"goal": profile.get("goal", ""),
                    "level": profile.get("level", ""),
                    "skills": profile.get("skills") or []})


def action_show_progress(user):
    """Read-only: progress numbers, in the tracker's own words."""
    progress = tools.get_progress(user.id)
    return _result(True,
                   f"Your progress: roadmap {progress['roadmap_percent']}% "
                   f"done, {progress['streak']}-day streak, "
                   f"{progress['completion_rate_7d']}% of tasks done in "
                   "the last 7 days.",
                   {"progress": progress})


def action_show_roadmap(user):
    """Read-only: a one-line summary of the Active roadmap."""
    roadmap = _active_roadmap(user)
    if roadmap is None:
        return _result(True, "You don't have a roadmap yet. Tell me "
                             "your goal and I'll build one for you.")
    progress = tools.get_progress(user.id)
    return _result(True,
                   f"Your roadmap: {roadmap.title}, "
                   f"{roadmap.total_days} days, "
                   f"{progress['roadmap_percent']}% done.",
                   {"roadmap_id": roadmap.id, "title": roadmap.title})


def action_apply_roadmap_revision(user, days=None, daily_minutes=None,
                                  reason="", confirmed=False):
    """Apply a Tracker-requested roadmap revision as a new version.

    Receives: a User, the new timeline (days) + daily minutes the
    Roadmap agent proposed, the reason (e.g. "weak performance"),
    and confirmed=True once the user said yes to the diff. This is
    the last step of the spec's weak-performance flow (section 7C):
    the Tracker asked, the user agreed, the Roadmap agent showed
    the diff — and only now, with the user's confirmation, is the
    new version saved (the old one is archived by the normal save
    step). Without confirmed=True it asks first instead of saving:
    a roadmap change never happens on a guess. Returns the action
    result dict; the reply names what changed and why.
    """
    active = _active_roadmap(user)
    if active is None:
        return _result(False, "You don't have a roadmap to revise yet.")
    days = int(days or active.total_days)
    daily_minutes = int(daily_minutes or 60)
    if not confirmed:
        return _result(
            False, "",
            confirm={
                "action": "roadmap_revision",
                "params": {"days": days,
                           "daily_minutes": daily_minutes,
                           "reason": reason or ""},
                "question": (
                    f"Your plan has been tough lately "
                    f"({reason or 'weak performance'}). Shall I adjust "
                    f"it to {days} days at {daily_minutes} minutes a "
                    "day? Nothing is saved until you say yes."),
            })
    from agents.roadmap import _build_roadmap_now

    # The goal is the profile goal when set (the roadmap title
    # carries a " Roadmap" suffix, which would still match a
    # template by keyword — but the plain goal is the right input).
    try:
        from profiles.models import Profile

        profile = Profile.objects.filter(user=user).first()
        goal = (profile.goal or "").strip() if profile else ""
    except Exception:
        goal = ""
    if not goal:
        goal = active.title
    try:
        roadmap = _build_roadmap_now(
            user, goal, days, daily_minutes,
            style=active.style or "detailed",
            build_mode=active.build_mode or "customised",
            standard_key=active.standard_key or "")
    except ValueError as exc:
        return _result(False, f"I could not revise your roadmap: {exc}")
    _refresh_tasks(user)
    _models.log_agent(user, "roadmap", "revised",
                      f"roadmap revised after {reason or 'weak performance'}")
    return _result(
        True,
        f"Done — your roadmap is updated: {days} days at "
        f"{daily_minutes} minutes a day, because the old pace was "
        f"too much ({reason or 'weak performance'}). The new plan "
        "starts from tomorrow.",
        {"roadmap_id": roadmap.id, "days": days,
         "daily_minutes": daily_minutes})


def action_show_settings(user):
    """Read-only: the user's own settings."""
    settings = tools.update_settings(user.id)
    return _result(True,
                   f"Your settings: {settings['daily_minutes']} minutes "
                   f"a day, working days "
                   f"{', '.join(settings['working_days'] or [])}.",
                   {"settings": settings})


# The registry: name -> (function, needs-confirmation?, admin-only?).
# run_action() and the LLM tool schemas are built from this, so the
# two calling paths can never drift apart.
ACTIONS = {
    "rename_milestone": (action_rename_milestone, False, False),
    "add_milestone": (action_add_milestone, False, False),
    "delete_milestone": (action_delete_milestone, True, False),
    "reorder_milestone": (action_reorder_milestone, False, False),
    "rename_topic": (action_rename_topic, False, False),
    "add_topic": (action_add_topic, False, False),
    "delete_topic": (action_delete_topic, True, False),
    "move_topic": (action_move_topic, False, False),
    "rename_subtopic": (action_rename_subtopic, False, False),
    "add_subtopic": (action_add_subtopic, False, False),
    "delete_subtopic": (action_delete_subtopic, False, False),
    "edit_roadmap_title": (action_edit_roadmap_title, False, False),
    "edit_roadmap_description": (action_edit_roadmap_description,
                                 False, False),
    "set_active_roadmap": (action_set_active_roadmap, False, False),
    "delete_roadmap": (action_delete_roadmap, True, False),
    "add_task": (action_add_task, False, False),
    "delete_task": (action_delete_task, False, False),
    "mark_task": (action_mark_task, False, False),
    "set_profile": (action_set_profile, False, False),
    "add_skill": (action_add_skill, False, False),
    "change_settings": (action_change_settings, False, False),
    "generate_report": (action_generate_report, False, False),
    "submit_checkin": (action_submit_checkin, False, False),
    "roadmap_revision": (action_apply_roadmap_revision, True, False),
    "admin_list_users": (action_admin_list_users, False, True),
    "admin_show_settings": (action_admin_show_settings, False, True),
    "show_tasks": (action_show_tasks, False, False),
    "show_goal": (action_show_goal, False, False),
    "show_progress": (action_show_progress, False, False),
    "show_roadmap": (action_show_roadmap, False, False),
    "show_settings": (action_show_settings, False, False),
}

# Parameter types for the LLM tool schemas (name -> {param: type}).
ACTION_PARAMS = {
    "rename_milestone": {"milestone_ref": "string", "new_title": "string"},
    "add_milestone": {"title": "string", "description": "string",
                      "duration_days": "integer"},
    "delete_milestone": {"milestone_ref": "string"},
    "reorder_milestone": {"milestone_ref": "string",
                          "position": "integer"},
    "rename_topic": {"topic_ref": "string", "new_title": "string",
                     "milestone_ref": "string"},
    "add_topic": {"title": "string", "day_number": "integer",
                  "milestone_ref": "string", "description": "string",
                  "minutes": "integer"},
    "delete_topic": {"topic_ref": "string", "milestone_ref": "string"},
    "move_topic": {"topic_ref": "string", "day_number": "integer"},
    "rename_subtopic": {"topic_ref": "string", "subtopic_ref": "string",
                        "new_title": "string"},
    "add_subtopic": {"topic_ref": "string", "title": "string"},
    "delete_subtopic": {"topic_ref": "string", "subtopic_ref": "string"},
    "edit_roadmap_title": {"new_title": "string"},
    "edit_roadmap_description": {"new_description": "string"},
    "set_active_roadmap": {"roadmap_ref": "string"},
    "delete_roadmap": {"roadmap_ref": "string"},
    "add_task": {"title": "string", "date": "string",
                 "minutes": "integer"},
    "delete_task": {"task_ref": "string"},
    "mark_task": {"task_ref": "string", "status": "string"},
    "set_profile": {"field": "string", "value": "string"},
    "add_skill": {"skill": "string"},
    "change_settings": {"daily_minutes": "integer"},
    "generate_report": {},
    "submit_checkin": {"choice": "string", "reason": "string"},
    "roadmap_revision": {"days": "integer", "daily_minutes": "integer",
                         "reason": "string"},
    "admin_list_users": {},
    "admin_show_settings": {},
    "show_tasks": {"when": "string"},
    "show_goal": {},
    "show_progress": {},
    "show_roadmap": {},
    "show_settings": {},
}

ACTION_DESCRIPTIONS = {
    "rename_milestone": "Rename a milestone of the user's active roadmap.",
    "add_milestone": "Add a new milestone to the user's active roadmap.",
    "delete_milestone": "Delete a milestone from the active roadmap.",
    "reorder_milestone": "Move a milestone to a new position (1-based).",
    "rename_topic": "Rename a topic of the active roadmap.",
    "add_topic": "Add a new topic to a day, milestone, or today's milestone.",
    "delete_topic": "Delete a topic from the active roadmap.",
    "move_topic": "Move a topic to another day number.",
    "rename_subtopic": "Rename a sub-topic under a topic.",
    "add_subtopic": "Add a sub-topic under a topic.",
    "delete_subtopic": "Delete a sub-topic under a topic.",
    "edit_roadmap_title": "Change the active roadmap's title.",
    "edit_roadmap_description": "Change the active roadmap's description.",
    "set_active_roadmap": "Make one of the user's roadmaps the active one.",
    "delete_roadmap": "Delete one of the user's roadmaps.",
    "add_task": "Add a manual task for today, tomorrow, or a date.",
    "delete_task": "Delete one of the user's tasks.",
    "mark_task": "Mark a task (or all of today's tasks) Done or Dismissed.",
    "set_profile": "Set a profile field: goal, level, skills, full_name.",
    "add_skill": "Add one skill to the user's skills.",
    "change_settings": "Change daily minutes.",
    "generate_report": "Generate today's daily report.",
    "submit_checkin": "Submit the pending missed-day check-in.",
    "roadmap_revision": "Apply a confirmed Tracker-requested roadmap "
                        "revision (new timeline and daily minutes).",
    "admin_list_users": "Admin only: list the users.",
    "admin_show_settings": "Admin only: show the system settings.",
    "show_tasks": "Show today's or tomorrow's tasks.",
    "show_goal": "Show the user's goal, level and skills.",
    "show_progress": "Show the user's progress numbers.",
    "show_roadmap": "Show a summary of the active roadmap.",
    "show_settings": "Show the user's settings.",
}


def run_action(user, name, params=None, confirmed=False):
    """Run one action by name. Returns the action's result dict.

    Receives: a User, an action name, its params, and confirmed=True
    when the user already answered "yes" to the confirmation
    question. Returns: {ok, message, data} — or, for a destructive
    action that still needs asking, {ok: False, message: "",
    confirm: {question, action, params}}. Unknown actions and
    admin actions from a non-admin are plain refusals, never an
    exception. Never raises.
    """
    entry = ACTIONS.get(name)
    if entry is None:
        return _result(False, f"I don't know how to do '{name}'.")
    func, _needs_confirm, admin_only = entry
    if admin_only and not _is_admin(user):
        return _result(False, "Only an admin can do that.")
    clean = {}
    for key, value in (params or {}).items():
        # "confirmed" is the confirmation answer, not a tool param —
        # it always passes through so a destructive action knows the
        # user already said yes.
        if (key == "confirmed" or key in ACTION_PARAMS.get(name, {})) \
                and value is not None:
            clean[key] = value
    if confirmed:
        clean["confirmed"] = True
    try:
        return func(user, **clean)
    except TypeError as exc:
        # A wrong param name from the LLM: say so plainly instead
        # of crashing the chat turn.
        return _result(False, f"I could not do that: {exc}")
    except Exception as exc:  # noqa: BLE001 - never break the reply
        return _result(False, f"I could not do that: {exc}")


# ---------------------------------------------------------------------------
# Pending confirmations (destructive actions): stored in the DB so a
# refresh never loses the question. The graph checks these before
# routing a message (see handle_command).
# ---------------------------------------------------------------------------

def get_pending_action(user):
    """The user's unanswered action confirmation, or None."""
    try:
        PendingAction = _models.model("chat", "PendingAction")
        if PendingAction is None:
            return None
        return PendingAction.objects.filter(user=user).first()
    except Exception:
        return None


def store_pending_action(user, confirm):
    """Store a confirmation question for one action. Returns the row."""
    PendingAction = _models.model("chat", "PendingAction")
    row, _ = PendingAction.objects.update_or_create(
        user=user,
        defaults={"action": confirm["action"],
                  "params": dict(confirm.get("params") or {}),
                  "question": confirm["question"]})
    return row


def clear_pending_action(user):
    """Delete the user's pending action confirmation, if any."""
    try:
        PendingAction = _models.model("chat", "PendingAction")
        if PendingAction is not None:
            PendingAction.objects.filter(user=user).delete()
    except Exception:
        pass


_YES = {"yes", "yeah", "yep", "sure", "ok", "okay", "please do",
        "go ahead", "do it", "confirm", "yes please"}
_NO = {"no", "nope", "cancel", "don't", "dont", "stop", "never mind",
       "nevermind"}


def _normalised(text):
    """Lowercase + strip punctuation, for yes/no matching."""
    return re.sub(r"[^a-z ]", "", (text or "").lower()).strip()


# ---------------------------------------------------------------------------
# The SmartLocal pattern parser: natural commands -> actions.
# ---------------------------------------------------------------------------

# Verbs that start a command ("rename milestone 2", "add a task").
# Used by looks_command_shaped() — the cheap gate that decides
# whether a message is even worth sending to the action layer at
# all (see graph.run_chat). "build"/"create a roadmap" are NOT
# here on purpose: a roadmap-build ask is routed by the supervisor,
# never treated as an action.
_COMMAND_VERBS = (
    "rename", "change", "delete", "remove", "add", "mark",
    "complete", "dismiss", "set", "move", "make", "generate",
    "submit", "show", "list", "tell", "activate", "carry", "assign",
)


def _is_roadmap_build_ask(text):
    """True when the message asks to BUILD a roadmap/plan.

    Receives: raw chat text. Returns: True for "build me a roadmap",
    "make me a plan", "create a study plan" — a build verb together
    with "roadmap"/"plan", and no edit verb (rename/delete/change)
    in it. Those asks are NOT commands: the supervisor routes them
    to the roadmap interview, and neither the command gate nor the
    clarifying fallback may steal them.
    """
    lowered = (text or "").lower()
    if "roadmap" not in lowered and "plan" not in lowered:
        return False
    if not re.search(r"\b(build|create|make|generate)\b", lowered):
        return False
    if re.search(r"\b(rename|delete|change|edit|set active|activate)\b",
                 lowered):
        return False
    return True


def looks_command_shaped(text):
    """True when the message looks like an action command.

    Receives: raw chat text. Returns: True when it starts with (or
    contains, after a polite "please" / "can you") a command verb —
    "rename milestone 2", "please add a task", "mark today's tasks
    done". False for questions ("what is machine learning?"), tutor
    questions ("about the topic '...'"), statements, and roadmap-
    build asks. run_chat uses this as a cheap gate: only a
    command-shaped message ever reaches the action layer (whose LLM
    tool call used to run for EVERY message, tutor questions
    included). Never raises.
    """
    raw = (text or "").strip().lower()
    if not raw or raw.startswith("about the topic '"):
        return False
    if _is_roadmap_build_ask(raw):
        return False
    words = re.sub(r"[^a-z ]", " ", raw).split()
    if not words:
        return False
    if words[0] in _COMMAND_VERBS:
        return True
    # "please rename ..." / "can you add ..." — the verb is the
    # second or third word, after a polite opener.
    for word in words[:3]:
        if word in _COMMAND_VERBS:
            return True
    # Read-only action questions ("what is my goal", "what are my
    # tasks", "what's my progress"): no command verb in them, but
    # the pattern parser answers them from real data — the old code
    # ran the action layer for every message, so "what is my goal"
    # used to return the goal instead of falling through to the
    # profile node (which asks for the user's name).
    if re.search(r"\bwhat\s+(is|are)\s+my\b", raw) \
            or "what's my" in raw or "whats my" in raw:
        return True
    return False


def _split_multi(text):
    """Split a multi-part command into its parts, or [text].

    Receives: raw chat text. Returns: a list of parts. Splits on
    " and " / " then " / ", then " — but only when EVERY part looks
    like a command (starts with a known verb); otherwise the whole
    text stays one command, so "bread and butter" never splits.
    """
    _VERBS = ("rename", "delete", "remove", "add", "create", "mark",
              "complete", "dismiss", "set", "change", "move", "make",
              "generate", "submit", "show", "list", "tell", "activate")
    parts = re.split(r"\s+(?:and|then)\s+|,\s*then\s+", text or "")
    parts = [part.strip() for part in parts if part.strip()]
    if len(parts) < 2:
        return [text]
    if all(part.lower().split(" ", 1)[0] in _VERBS for part in parts):
        return parts
    return [text]


def _num_or_name(text):
    """A reference as typed: a number word/digits, or a title string."""
    return (text or "").strip()


def parse_command(user, text):
    """Map one chat message to an action call, or None.

    Receives: a User + raw chat text. Returns: None when the
    message is not a command (a question, a roadmap-build ask, a
    statement — normal routing handles those), else a dict:
    {"action": name, "params": {...}} for one action,
    {"multi": [one-action dicts]} for a multi-part command, or
    {"clarify": "one short question"} when the command is clear
    but its reference is ambiguous (the caller asks the question
    and acts on the answer — it never silently does the wrong
    thing). The user object is used only for reference checks that
    need the real data (e.g. "the second topic" counts real topics).
    Never raises.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    lowered = raw.lower()
    # Tutor questions and roadmap-build asks are not commands.
    if lowered.lstrip().startswith("about the topic '"):
        return None
    if re.search(r"\b(build|create|make|generate)\b.*\broadmap\b",
                 lowered) and "roadmap" in lowered \
            and not re.search(r"\b(rename|delete|change|edit|set active|"
                              r"activate)\b", lowered):
        return None
    parts = _split_multi(raw)
    if len(parts) > 1:
        parsed = [parse_command(user, part) for part in parts]
        if all(isinstance(p, dict) and "action" in p for p in parsed):
            return {"multi": parsed}
        return None
    # -- destructive / edit commands (checked before the reads). --
    match = re.search(
        r"(?:rename|change)\s+milestone\s+(.+?)\s+(?:title\s+)?to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "rename_milestone",
                "params": {"milestone_ref": _num_or_name(match.group(1)),
                           "new_title": match.group(2)}}
    match = re.search(
        r"(?:rename|change)\s+(?:the\s+)?(.+?)\s+milestone\s+to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "rename_milestone",
                "params": {"milestone_ref": _num_or_name(match.group(1)),
                           "new_title": match.group(2)}}
    # Bare "rename milestone" / "rename milestone 2" (no new title
    # yet): parity with bare "rename topic" below. run_action asks
    # what the new title should be, or which milestone is meant.
    match = re.search(
        r"(?:rename|change)\s+milestone\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "rename_milestone", "params": {}}
    match = re.search(
        r"(?:rename|change)\s+milestone\s+(.+?)\s*$", raw, re.IGNORECASE)
    if match:
        ref = _num_or_name(match.group(1))
        if ref.lower().startswith("to "):
            # "rename milestone to X" names no milestone — ask.
            return {"clarify": "Which milestone do you want to "
                               "rename, and what should it be called? "
                               "For example: 'rename milestone 2 to "
                               "Foundations'."}
        return {"action": "rename_milestone",
                "params": {"milestone_ref": ref}}
    match = re.search(
        r"delete\s+(?:the\s+)?milestone\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_milestone",
                "params": {"milestone_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"delete\s+(?:the\s+)?(.+?)\s+milestone\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_milestone",
                "params": {"milestone_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"(?:remove|delete)\s+(?:the\s+)?milestone\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_milestone", "params": {}}
    match = re.search(
        r"move\s+milestone\s+(.+?)\s+to\s+(?:position\s+)?(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "reorder_milestone",
                "params": {"milestone_ref": _num_or_name(match.group(1)),
                           "position": _num_or_name(match.group(2))}}
    match = re.search(
        r"add\s+(?:a\s+)?milestone\s+(?:called\s+|titled\s+)?(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_milestone",
                "params": {"title": match.group(1)}}
    # -- topics. --
    match = re.search(
        r"(?:rename|change)\s+topic\s+(.+?)\s+(?:title\s+)?to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "rename_topic",
                "params": {"topic_ref": _num_or_name(match.group(1)),
                           "new_title": match.group(2)}}
    match = re.search(
        r"(?:rename|change)\s+(?:the\s+)?(.+?)\s+topic\s+to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "rename_topic",
                "params": {"topic_ref": _num_or_name(match.group(1)),
                           "new_title": match.group(2)}}
    match = re.search(
        r"(?:rename|change)\s+topic\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "rename_topic", "params": {}}
    match = re.search(
        r"move\s+(?:the\s+)?(.+?)\s+topic\s+to\s+day\s+(\d+)",
        raw, re.IGNORECASE)
    if match:
        return {"action": "move_topic",
                "params": {"topic_ref": _num_or_name(match.group(1)),
                           "day_number": int(match.group(2))}}
    match = re.search(
        r"move\s+topic\s+(.+?)\s+to\s+day\s+(\d+)",
        raw, re.IGNORECASE)
    if match:
        return {"action": "move_topic",
                "params": {"topic_ref": _num_or_name(match.group(1)),
                           "day_number": int(match.group(2))}}
    match = re.search(
        r"delete\s+(?:the\s+)?topic\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_topic",
                "params": {"topic_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"delete\s+(?:the\s+)?(.+?)\s+topic\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_topic",
                "params": {"topic_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"(?:remove|delete)\s+(?:the\s+)?topic\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_topic", "params": {}}
    # "add a topic to day 5" / "add a topic to milestone 2" names NO
    # topic at all: ask what it should be called instead of creating
    # a topic literally titled "to day 5". These two patterns run
    # FIRST, before the titled patterns below — the old order let the
    # bare "add topic ..." pattern below match first and save the
    # junk title.
    match = re.search(
        r"add\s+(?:a\s+)?topic\s+to\s+day\s+(\d+)\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"clarify": "What should the new topic on day "
                           f"{match.group(1)} be called?"}
    match = re.search(
        r"add\s+(?:a\s+)?topic\s+to\s+milestone\s+(.+?)\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"clarify": "What should the new topic in milestone "
                           f"{match.group(1).strip()} be called?"}
    match = re.search(
        r"add\s+(?:a\s+)?topic\s+[\"']?(.+?)[\"']?\s+to\s+day\s+(\d+)",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_topic",
                "params": {"title": match.group(1),
                           "day_number": int(match.group(2))}}
    match = re.search(
        r"add\s+(?:a\s+)?topic\s+[\"']?(.+?)[\"']?\s+to\s+milestone\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_topic",
                "params": {"title": match.group(1),
                           "milestone_ref": _num_or_name(match.group(2))}}
    # The generic "add X to day N" runs BEFORE the bare "add topic
    # X" below, so "add React hooks to day 5" keeps its title and
    # day instead of landing as a bare topic with no day.
    match = re.search(
        r"add\s+[\"']?(.+?)[\"']?\s+to\s+day\s+(\d+)\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_topic",
                "params": {"title": match.group(1),
                           "day_number": int(match.group(2))}}
    match = re.search(
        r"add\s+(?:a\s+)?topic\s+[\"']?(.+?)[\"']?\s*$",
        raw, re.IGNORECASE)
    if match:
        title = match.group(1).strip()
        # Defence in depth: a title that is only "to day 5" (or
        # "to milestone 2") is a missing title, not a topic name.
        if re.match(r"to\s+(day|milestone)\s+\S+\s*$", title,
                    re.IGNORECASE):
            return {"clarify": "What should the new topic be called?"}
        return {"action": "add_topic",
                "params": {"title": title}}
    # -- sub-topics. --
    match = re.search(
        r"(?:rename|change)\s+(?:the\s+)?(.+?)\s+sub-?topic\s+"
        r"(?:of|under|in)\s+(?:the\s+)?(.+?)\s+topic\s+to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "rename_subtopic",
                "params": {"subtopic_ref": _num_or_name(match.group(1)),
                           "topic_ref": _num_or_name(match.group(2)),
                           "new_title": match.group(3)}}
    match = re.search(
        r"add\s+sub-?topic\s+[\"']?(.+?)[\"']?\s+to\s+(?:the\s+)?(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_subtopic",
                "params": {"title": match.group(1),
                           "topic_ref": _num_or_name(match.group(2))}}
    match = re.search(
        r"delete\s+(?:the\s+)?(.+?)\s+sub-?topic\s+"
        r"(?:of|under|in)\s+(?:the\s+)?(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "delete_subtopic",
                "params": {"subtopic_ref": _num_or_name(match.group(1)),
                           "topic_ref": _num_or_name(match.group(2))}}
    # -- roadmap itself. --
    match = re.search(
        r"(?:change|rename)\s+(?:my\s+|the\s+)?roadmap\s+title\s+to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "edit_roadmap_title",
                "params": {"new_title": match.group(1)}}
    match = re.search(
        r"(?:change|set)\s+(?:my\s+|the\s+)?roadmap\s+description\s+to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "edit_roadmap_description",
                "params": {"new_description": match.group(1)}}
    match = re.search(
        r"(?:set|make)\s+(.+?)\s+(?:as\s+)?(?:my\s+)?active\s+roadmap",
        raw, re.IGNORECASE)
    if match:
        return {"action": "set_active_roadmap",
                "params": {"roadmap_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"activate\s+(?:the\s+)?roadmap\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "set_active_roadmap",
                "params": {"roadmap_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"delete\s+(?:my\s+)?roadmap(?:\s+(.+))?$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_roadmap",
                "params": {"roadmap_ref": _num_or_name(match.group(1))
                           if match.group(1) else None}}
    # -- tasks. --
    match = re.search(
        r"add\s+(?:a\s+)?task\s+[\"']?(.+?)[\"']?\s+for\s+tomorrow\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_task",
                "params": {"title": match.group(1), "date": "tomorrow"}}
    match = re.search(
        r"add\s+(?:a\s+)?task\s+[\"']?(.+?)[\"']?\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "add_task",
                "params": {"title": match.group(1)}}
    match = re.search(
        r"delete\s+(?:the\s+)?task\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "delete_task",
                "params": {"task_ref": _num_or_name(match.group(1))}}
    match = re.search(
        r"(?:mark|complete)\s+(today'?s tasks|all today'?s tasks|them all)"
        r"\s+(?:as\s+)?done", raw, re.IGNORECASE)
    if match:
        return {"action": "mark_task",
                "params": {"task_ref": "today's tasks", "status": "Done"}}
    match = re.search(
        r"(?:mark|complete)\s+(?:task\s+)?(.+?)\s+(?:as\s+)?done\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "mark_task",
                "params": {"task_ref": _num_or_name(match.group(1)),
                           "status": "Done"}}
    match = re.search(
        r"dismiss\s+(today'?s tasks|all today'?s tasks|them all)\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "mark_task",
                "params": {"task_ref": "today's tasks",
                           "status": "Dismissed"}}
    match = re.search(
        r"dismiss\s+(?:task\s+)?(.+?)\s*$", raw, re.IGNORECASE)
    if match:
        return {"action": "mark_task",
                "params": {"task_ref": _num_or_name(match.group(1)),
                           "status": "Dismissed"}}
    # -- profile / settings. --
    match = re.search(
        r"(?:set|change)\s+my\s+goal\s+to\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "set_profile",
                "params": {"field": "goal", "value": match.group(1)}}
    match = re.search(
        r"(?:set|change)\s+my\s+level\s+to\s+(beginner|intermediate|advanced)\s*$",
        raw, re.IGNORECASE)
    if match:
        return {"action": "set_profile",
                "params": {"field": "level", "value": match.group(1)}}
    match = re.search(
        r"add\s+skill\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "add_skill",
                "params": {"skill": match.group(1)}}
    match = re.search(
        r"(?:set|change)\s+my\s+skills\s+to\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return {"action": "set_profile",
                "params": {"field": "skills", "value": match.group(1)}}
    match = re.search(
        r"(?:set|change)\s+(?:my\s+)?daily\s+minutes\s+to\s+(\d+)",
        raw, re.IGNORECASE)
    if match:
        return {"action": "change_settings",
                "params": {"daily_minutes": int(match.group(1))}}
    # No "change report time" pattern any more (24 Nov 2026): the
    # scheduled report is gone, reports are on demand from the
    # Dashboard, so such a message falls through to the Supervisor
    # instead of pretending to change a setting.
    # -- report / check-in. --
    if re.search(r"generate\s+(?:my\s+)?(?:daily\s+)?report",
                 lowered):
        return {"action": "generate_report", "params": {}}
    if re.search(r"carry\s+over\s+(?:my\s+)?missed", lowered) \
            or re.search(r"check[\s-]?in.*missed|missed.*check[\s-]?in",
                         lowered):
        return {"action": "submit_checkin",
                "params": {"choice": "CarryOver"}}
    if re.search(r"assign\s+(?:my\s+)?missed.*again", lowered):
        return {"action": "submit_checkin",
                "params": {"choice": "AssignAgain"}}
    # -- admin (recognised, then refused for non-admins in run_action). --
    if re.search(r"\bllm provider", lowered) \
            or re.search(r"\b(system setting|list users|show users|"
                         r"deactivate user|delete user)\b", lowered):
        if "list users" in lowered or "show users" in lowered:
            return {"action": "admin_list_users", "params": {}}
        if "system setting" in lowered:
            return {"action": "admin_show_settings", "params": {}}
        return {"action": "admin_list_users", "params": {}}
    # -- read-only shows. --
    if re.search(r"(show|list|what are|what'?s)\s+(?:my\s+)?tasks",
                 lowered):
        when = "tomorrow" if "tomorrow" in lowered else "today"
        return {"action": "show_tasks", "params": {"when": when}}
    if re.search(r"what\s+is\s+my\s+goal|show\s+my\s+goal", lowered):
        return {"action": "show_goal", "params": {}}
    if re.search(r"show\s+my\s+progress|what'?s\s+my\s+progress",
                 lowered):
        return {"action": "show_progress", "params": {}}
    if re.search(r"show\s+my\s+roadmap", lowered):
        return {"action": "show_roadmap", "params": {}}
    if re.search(r"show\s+my\s+settings", lowered):
        return {"action": "show_settings", "params": {}}
    return None


# ---------------------------------------------------------------------------
# LLM tool-calling path: the model picks the action, we run it.
# ---------------------------------------------------------------------------

def _tool_schemas():
    """The action list as provider tool schemas (JSON Schema params)."""
    schemas = []
    for name in ACTIONS:
        params = ACTION_PARAMS.get(name, {})
        properties = {}
        for param, kind in params.items():
            properties[param] = {"type": kind}
        schemas.append({
            "name": name,
            "description": ACTION_DESCRIPTIONS.get(name, name),
            "parameters": {
                "type": "object",
                "properties": properties,
            },
        })
    return schemas


def try_llm_command(user, text):
    """Ask the LLM to pick an action for this message, or None.

    Receives: a User + raw chat text. Returns: the action's result
    dict when the provider picked a tool call, else None (no
    provider, no tool call, or a plain-text reply — the pattern
    parser then gets its turn). The prompt says plainly: only
    commands about things that already exist; a roadmap-build ask
    is NOT an action. Never raises.
    """
    try:
        from .llm import ask_llm_with_tools

        prompt = (
            "The user said: \"" + (text or "") + "\"\n"
            "Pick the ONE action that does what they asked, using "
            "the tools. Only pick an action when the message is a "
            "command about something that already exists (their "
            "roadmap, milestones, topics, tasks, profile, settings, "
            "report, or check-in). When it is a question, small "
            "talk, or a request to BUILD a new roadmap, pick no "
            "tool at all. References like 'the second topic' or "
            "'that milestone' go in the *_ref fields exactly as the "
            "user said them."
        )
        _text, calls = ask_llm_with_tools(
            prompt,
            system="You route chat commands to actions. Reply with "
                   "exactly one tool call, or with no tool call when "
                   "the message is not a command.",
            tools=_tool_schemas(), role="general")
        if not calls:
            return None
        call = calls[0]
        name = call.get("name")
        params = call.get("arguments") or {}
        if name not in ACTIONS:
            return None
        return run_action(user, name, params)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Entry point used by graph.run_chat (after the roadmap interview and
# confirmation checks, before normal intent routing).
# ---------------------------------------------------------------------------

# Which param holds the reference each action needs, so a
# clarifying answer ("milestone 2", "the second one") can fill it.
_REF_FIELD = {
    "rename_milestone": "milestone_ref",
    "delete_milestone": "milestone_ref",
    "reorder_milestone": "milestone_ref",
    "rename_topic": "topic_ref",
    "delete_topic": "topic_ref",
    "move_topic": "topic_ref",
    "rename_subtopic": "topic_ref",
    "add_subtopic": "topic_ref",
    "delete_subtopic": "topic_ref",
    "add_topic": "milestone_ref",
    "delete_task": "task_ref",
    "mark_task": "task_ref",
    "set_active_roadmap": "roadmap_ref",
    "delete_roadmap": "roadmap_ref",
}


def _answer_reference(text):
    """Pull a reference out of a clarifying answer, or None.

    Receives: raw chat text like "milestone 2", "the second one",
    "2", or a milestone/topic title. Returns: the reference string
    ("2", "second", or the title) — or None when the text is not
    an answer at all (a whole new sentence, a command).
    """
    raw = (text or "").strip()
    if not raw or len(raw.split()) > 6:
        return None
    match = re.search(
        r"milestone\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    match = re.search(
        r"topic\s+(.+)$", raw, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    match = re.search(
        r"(?:the\s+)?(first|second|third|fourth|fifth|sixth|seventh|"
        r"eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)\s*(?:one)?\s*$",
        raw, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,.'&-]+", raw):
        return raw
    return None


def _store_clarification(user, action, params, question):
    """Store a command waiting on its reference (see handle_command)."""
    store_pending_action(user, {"question": question,
                                "action": "clarify:" + action,
                                "params": dict(params or {})})


def handle_command(user, text, language="en"):
    """Handle one chat message as an action command, or None.

    Receives: a User, the chat text, the language. Returns:
    (reply, intent) when the message was an action command (or an
    answer to a pending action confirmation), else None — normal
    routing then handles it untouched. A message that is clearly
    shaped like a command but matches no pattern and no tool call
    gets ONE clarifying question instead of None, so it is never
    answered with a canned GENERAL reply. Multi-part commands run each
    part in order and report each result. A destructive action
    first asks its confirmation question; a "yes" afterwards runs
    it, a "no" cancels it. An ambiguous reference asks ONE short
    clarifying question instead of guessing. Never raises.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    # A pending action confirmation is answered first: "yes" runs
    # it, "no" cancels it. Any other message leaves the pending
    # question standing and is handled normally below.
    pending = get_pending_action(user)
    if pending is not None and not (pending.action or "").startswith(
            "clarify:"):
        normalised = _normalised(raw)
        if normalised in _YES:
            clear_pending_action(user)
            result = run_action(user, pending.action,
                                dict(pending.params or {}),
                                confirmed=True)
            if result.get("confirm"):
                store_pending_action(user, result["confirm"])
                return result["confirm"]["question"], "GENERAL"
            return result["message"], _intent_for(pending.action)
        if normalised in _NO:
            clear_pending_action(user)
            return "OK — I won't do that.", "GENERAL"
    # A pending CLARIFICATION is answered next: the last question
    # was "Which milestone/topic do you mean?" and this message is
    # its answer ("milestone 2", "the second one", a title). Fill
    # the missing reference in and run the stored action. A message
    # that is not an answer drops the pending question and is
    # handled normally below.
    if pending is not None and (pending.action or "").startswith(
            "clarify:"):
        answer = _answer_reference(raw)
        if answer is not None:
            action = pending.action[len("clarify:"):]
            params = dict(pending.params or {})
            field = _REF_FIELD.get(action)
            if field:
                params[field] = answer
            clear_pending_action(user)
            result = run_action(user, action, params)
            if result.get("confirm"):
                store_pending_action(user, result["confirm"])
                return result["confirm"]["question"], "GENERAL"
            return result["message"], _intent_for(action)
        clear_pending_action(user)
    # The pattern parser first (fast, offline, deterministic) — it
    # handles every command shape the tests and the chat UI use.
    # The LLM path is the fallback for freer phrasing the patterns
    # miss, and only runs when a provider is configured.
    parsed = parse_command(user, raw)
    if parsed is not None:
        if "clarify" in parsed:
            return parsed["clarify"], "GENERAL"
        if "multi" in parsed:
            replies = []
            intent = "GENERAL"
            for part in parsed["multi"]:
                one = run_action(user, part["action"],
                                 part.get("params") or {})
                if one.get("confirm"):
                    store_pending_action(user, one["confirm"])
                    replies.append(one["confirm"]["question"])
                    break
                replies.append(one["message"])
                intent = _intent_for(part["action"])
            return "\n".join(replies), intent
        result = run_action(user, parsed["action"],
                            parsed.get("params") or {})
        if result.get("confirm"):
            store_pending_action(user, result["confirm"])
            return result["confirm"]["question"], "GENERAL"
        if not result.get("ok") and not result.get("message"):
            return None
        # A "Which ... do you mean?" reply is a clarifying
        # question, not a dead end: store the command so the next
        # message ("milestone 2", "the second one") answers it and
        # the action runs then — never silently the wrong thing.
        if not result.get("ok") and (result.get("message") or "") \
                .startswith("Which "):
            _store_clarification(user, parsed["action"],
                                 parsed.get("params") or {},
                                 result["message"])
        return result["message"], _intent_for(parsed["action"])
    result = try_llm_command(user, raw)
    if result is None:
        # Neither the patterns nor the LLM understood it — but the
        # message IS shaped like a command ("rename the thing",
        # "add stuff to my plan"): ask ONE clarifying question
        # instead of falling through to a canned GENERAL reply that
        # pretends the request was answered. Only for messages that
        # start with a command verb: "tell me about X" and other
        # questions keep flowing to the normal chat reply. A
        # roadmap-build ask never lands here (looks_command_shaped
        # already excludes it, and the gate in run_chat too).
        words = re.sub(r"[^a-z ]", " ", raw.lower()).split()
        # A polite opener ("please rename ...") does not change the
        # shape: skip it before reading the first real word.
        while words and words[0] == "please":
            words.pop(0)
        if words and words[0] in (
                "rename", "change", "delete", "remove", "add", "mark",
                "complete", "dismiss", "set", "move", "make",
                "generate", "submit", "activate"):
            return ("Could you say a little more about what you'd "
                    "like me to change? For example: 'rename "
                    "milestone 2 to Foundations', 'add a topic to "
                    "day 5', or 'mark today's tasks done'.",
                    "GENERAL")
        return None
    # The LLM picked an action: a confirmation question still goes
    # through the pending store, like the pattern path.
    if result.get("confirm"):
        store_pending_action(user, result["confirm"])
        return result["confirm"]["question"], "GENERAL"
    if not result.get("ok") and not result.get("message"):
        return None
    return result["message"], "GENERAL"


def _intent_for(action_name):
    """The chat intent a finished action reports as (for the reply)."""
    if action_name in ("mark_task", "add_task", "delete_task",
                       "show_tasks"):
        return "TASKS"
    if action_name in ("set_profile", "add_skill", "show_goal"):
        return "PROFILE"
    if action_name in ("change_settings", "show_settings"):
        return "SETTINGS"
    if action_name in ("show_progress", "generate_report"):
        return "PROGRESS"
    if action_name.startswith(("rename_milestone", "add_milestone",
                               "delete_milestone", "reorder_milestone",
                               "rename_topic", "add_topic",
                               "delete_topic", "move_topic",
                               "rename_subtopic", "add_subtopic",
                               "delete_subtopic", "edit_roadmap",
                               "set_active_roadmap", "delete_roadmap",
                               "roadmap_revision",
                               "show_roadmap")):
        return "ROADMAP"
    return "GENERAL"
