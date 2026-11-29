"""Roadmap agent node: turns a chat request into a finished roadmap.

What it does: parses a roadmap request in plain words (goal + days
when given — no magic phrase needed) and builds the roadmap
SYNCHRONOUSLY, in the same request, via agents/roadmap_engine
(build_roadmap) — the reply comes back with the built roadmap,
never with a "building, poll for it" step (23 Nov 2026: the
background Job model is deleted). ONE roadmap per user (24 Nov
2026): when the user already has an Active roadmap and asks for a
different goal, the agent confirms ONCE and then REPLACES the old
roadmap (the old one is archived, not deleted) — there is no
"keep both" any more (see _confirmation_question /
resolve_pending_request). If the user names several goals in one
message, ONE roadmap is built for the main goal (the first one
named) and the others are noted in the reply — never several
roadmaps. Before any build, chat asks the mode first ("Industry
Standard or Customised?"); a customised build then asks for the
skills and the minutes a day when they are not already known —
and builds. There is NO style question any more (24 Nov 2026):
the interview never asks Detailed / 80-20 / Custom; a new
interview build is simply recorded with style "custom", and the
Style field stays on the model only for backwards compatibility
(existing roadmaps keep their stored style). A chat edit like
"change milestone 2 title to X" is applied by the Roadmap Agent
as a new roadmap version, not a new build.
Receives: a User + chat text + language. Returns: (reply, roadmap,
confirmation, options) — roadmap is the built Roadmap row (or None
when nothing was built yet), confirmation is None, or
{"type": "roadmap", "goal": ..., "days": ..., "question": ...} when
the user must confirm replacing their current roadmap.
"""
import re

from . import _models
from .roadmap_engine import (
    _canonical_goal_name,
    get_template,
    match_template,
)

_DEFAULT_DAYS = 84  # the old 12-week default, in days

# Words that mean "show me the roadmap I already have" (not "build
# me a new one"). A build verb anywhere in the text wins over these.
_VIEW_WORDS = ("show", "view", "see", "display", "open")
_BUILD_WORDS = ("make", "build", "create", "generate", "start", "new",
                "please build", "i want", "i need", "give me")

# The one question asked when the goal is genuinely unclear: no named
# goal in the text AND no goal saved on the profile. Open-ended on
# purpose — it must NOT list only three goals, or users think those
# are the only ones Hunar can build (Bug 2's sister problem).
_UNCLEAR_GOAL_QUESTION = (
    "Which goal do you want a roadmap for? For example: AI Engineer, "
    "Frontend Developer, Data Analyst, Cyber Security…"
)


# Words that carry no goal of their own, dropped while pulling the
# named goal out of a sentence ("create AI engineer roadmap" ->
# "AI Engineer"; "show me my roadmap" -> nothing).
_FILLER_WORDS = frozenset({
    "create", "build", "make", "generate", "start", "give", "me", "i",
    "want", "need", "please", "show", "open", "view", "see", "display",
    "a", "an", "the", "my", "for", "become", "becoming", "learn", "to",
    "help", "plan", "roadmap", "road", "map", "week", "weeks",
    "day", "days",
})
# Words that end a goal phrase ("roadmap for AI engineer in 12 weeks"
# -> "AI Engineer"; the "in 12 weeks" is weeks, not part of the goal).
_GOAL_END_WORDS = frozenset({"in", "for", "please", "roadmap", "road"})

# Acronyms that title-casing must not mangle ("ai" -> "AI", not "Ai").
_ACRONYMS = {"ai": "AI", "ml": "ML", "ui": "UI", "ux": "UX",
             "sql": "SQL", "aws": "AWS", "api": "API"}


def _title_case_goal(raw):
    """Title-case a goal phrase, keeping acronyms upper-case.

    Receives: e.g. "ai engineer". Returns: "AI Engineer".
    """
    words = []
    for word in (raw or "").strip().split():
        lowered = word.lower().strip(",.")
        if lowered in _ACRONYMS:
            words.append(_ACRONYMS[lowered])
        elif "-" in word:
            words.append("-".join(part.capitalize()
                                  for part in word.split("-")))
        else:
            words.append(lowered.capitalize())
    return " ".join(words)


def _goal_words(tokens):
    """Clean goal words out of tokens: drop filler, stop at end words.

    Receives: word tokens that may hold a goal. Returns: the goal
    words (at most 3 — role names are short: "Machine Learning
    Engineer"), with digits and filler dropped. "my roadmap" yields
    [] (no goal named), "ai engineer" yields ["ai", "engineer"].
    """
    words = []
    for token in tokens:
        lowered = token.lower().strip(",.")
        if not lowered:
            continue
        if lowered.isdigit():
            break  # "in 12 weeks" is weeks, not part of the goal
        if lowered in _GOAL_END_WORDS:
            break
        if lowered in _FILLER_WORDS:
            continue
        words.append(lowered)
        if len(words) == 5:
            break
    return words


def _extract_named_goal(text):
    """Pull the goal the user NAMED out of free-form chat text.

    Receives: chat text. Returns: the named goal title-cased
    ("AI Engineer"), or "" when no goal is named. This is the
    reasoning Bug 1 was missing: the goal comes from the user's
    own words, not from which curated template happens to match.
    Patterns, in order:
      "X roadmap"      ("AI engineer roadmap" -> "AI Engineer")
      "roadmap for X"  ("roadmap for AI engineer" -> "AI Engineer")
      "become (a|an) X" ("become an AI engineer" -> "AI Engineer")
      "learn X"        ("learn machine learning" -> "Machine Learning")
    "my roadmap" names no goal (""), and "learn X" only counts when
    X is at least 2 words — "learn python" names a skill, not a
    career goal, so it must fall back to the profile goal instead
    of inventing a "Python" roadmap.
    """
    lowered = (text or "").lower()
    # "X roadmap": the words just before "roadmap" are the goal.
    match = re.search(r"(.+?)\s+roadmaps?\b", lowered)
    if match:
        words = _goal_words(match.group(1).split())
        if words:
            return _title_case_goal(" ".join(words))
    # "roadmap for X": the words just after "for" are the goal.
    match = re.search(r"roadmaps?\s+for\s+(.+)", lowered)
    if match:
        words = _goal_words(match.group(1).split())
        if words:
            return _title_case_goal(" ".join(words))
    # "become (a|an) X" / "learn X": the words after the verb.
    match = re.search(r"\bbecome\s+(?:a\s+|an\s+|the\s+)?(.+)", lowered)
    if match:
        words = _goal_words(match.group(1).split())
        if words:
            return _title_case_goal(" ".join(words))
    match = re.search(r"\blearn\s+(.+)", lowered)
    if match:
        words = _goal_words(match.group(1).split())
        if len(words) >= 2:
            return _title_case_goal(" ".join(words))
    return ""


def parse_roadmap_request(text, profile=None):
    """Pull goal + days out of a roadmap request.

    Receives: chat text, optional Profile row. Returns: a dict
    {goal, days}. Days come from "60 days" / "12 weeks" / "3 months"
    in the text (weeks count 7 days, months count 28), else 84.
    Goal comes from a named role in the text, else the profile goal,
    else "Frontend Developer".
    """
    lowered = (text or "").lower()
    days = _DEFAULT_DAYS
    match = re.search(r"(\d+)\s*days?", lowered)
    if match:
        days = int(match.group(1))
    else:
        match = re.search(r"(\d+)\s*weeks?", lowered)
        if match:
            days = int(match.group(1)) * 7
        else:
            match = re.search(r"(\d+)\s*months?", lowered)
            if match:
                days = int(match.group(1)) * 28
    days = max(7, min(364, days))
    goal = ""
    _key, template = get_template(lowered)
    if any(word in lowered for word in template["keywords"]):
        goal = template["title"].replace(" Roadmap", "")
    if not goal:
        # No curated template matched: trust the goal the user
        # actually named ("AI engineer roadmap" -> "AI Engineer"),
        # even when no template exists for it yet. The engine then
        # drafts it with the LLM (or asks one clarifying question
        # when no LLM is configured) — it must never silently fall
        # back to the profile goal here.
        goal = _extract_named_goal(text)
    if not goal and profile is not None and profile.goal:
        goal = profile.goal
    if not goal:
        goal = "Frontend Developer"
    return {"goal": goal, "days": days}


# Words too generic to name a goal on their own ("design" appears
# in "I want to design my career", "engineer" in "engineer a plan").
# Their multi-word phrases ("UI/UX Designer", "AI Engineer") still
# match — only the bare word is ignored.
_GENERIC_GOAL_WORDS = frozenset({
    "design", "cloud", "server", "data", "engineer", "developer",
    "web", "software",
})


def _extract_all_goals(text):
    """Every goal the user named in one message, in order.

    Receives: chat text like "build me a data analyst and frontend
    roadmap". Returns: a list of canonical goal names, in the order
    they appear ("Data Analyst", "Frontend Developer"). The known
    goals are the template titles + keywords from the one registry
    (curated templates + admin-stored rows), so a goal the admin
    added is found too. A phrase matches as a substring
    ("data analyst" in "data analyst roadmap"); a single-word
    keyword matches only as a whole word, and the generic words
    above never match alone. When nothing matches, the free-form
    goal the user named (if any) is the only entry — so "build me
    a quantum computing roadmap" still yields ["Quantum Computing"].
    """
    lowered = (text or "").lower()
    if not lowered.strip():
        return []
    # Known goal phrases -> canonical name, longest phrase first so
    # "data science" wins over "data" and "machine learning
    # engineer" over "machine learning".
    candidates = []
    try:
        from .roadmap_engine import all_templates

        for _key, template in all_templates().items():
            canonical = _canonical_goal_name(template.get("title", ""))
            if not canonical:
                continue
            candidates.append((canonical.lower(), canonical))
            for keyword in template.get("keywords") or []:
                word = (keyword or "").strip().lower()
                if word and word not in _GENERIC_GOAL_WORDS:
                    candidates.append((word, canonical))
    except Exception:
        candidates = []
    found = []  # (position, canonical), in order of appearance
    for phrase, canonical in sorted(candidates, key=len, reverse=True):
        if not phrase:
            continue
        if " " in phrase:
            position = lowered.find(phrase)
            if position >= 0:
                found.append((position, canonical))
        else:
            match = re.search(r"\b" + re.escape(phrase) + r"\b", lowered)
            if match:
                found.append((match.start(), canonical))
    found.sort(key=lambda row: row[0])
    goals = []
    for _position, canonical in found:
        if canonical not in goals:
            goals.append(canonical)
    if not goals:
        named = _extract_named_goal(text)
        if named:
            goals.append(named)
    return goals


def understand_roadmap_request(user, text, profile=None):
    """Understand a roadmap ask + check what already exists (Task 1).

    Receives: a User, the chat text, the Profile row. Returns a
    plain dict {intent, goal, days, other_goals, existing}:
    - intent "create": no roadmap exists yet — build at once (after
      the mode/skills/minutes setup).
    - intent "replace": the user already has an Active roadmap and
      asks for a (new or same) goal — the agent confirms ONCE, then
      replaces the old one. There is no "keep both" any more.
    - goal: the MAIN goal — the first goal named in the message
      (when several are named), else the goal parse_roadmap_request
      found, else the profile goal.
    - days: the length parse_roadmap_request found (default 84).
    - other_goals: every OTHER goal named in the same message, in
      order — noted in the reply, never built (one roadmap only).
    - existing: the user's current Active Roadmap row, or None.
    This is the ONE place that decides what the ask means; the
    interview (handle_roadmap) only acts on it. Never raises.
    """
    try:
        profile = profile if profile is not None \
            else _models.get_profile(user)
    except Exception:
        profile = None
    request = parse_roadmap_request(text, profile)
    goals = _extract_all_goals(text)
    goal = goals[0] if goals else request["goal"]
    other_goals = goals[1:] if len(goals) > 1 else []
    try:
        existing = _models.active_roadmap(user)
    except Exception:
        existing = None
    return {
        "intent": "replace" if existing is not None else "create",
        "goal": goal,
        "days": request["days"],
        "other_goals": other_goals,
        "existing": existing,
    }


def _has_named_goal(text, profile=None):
    """True when the text names a goal, or the profile already has one.

    Receives: chat text, optional Profile row. Returns: True when a
    template keyword ("frontend", "data science", ...) appears in the
    text, when the text NAMES a goal in free-form words ("AI engineer
    roadmap" names AI Engineer even though no template keyword fired
    — Bug 1), or the profile goal is set. Used to tell a real request
    ("build me a plan for data science") from an unclear one
    ("build a roadmap" with no goal anywhere).
    """
    lowered = (text or "").lower()
    _key, template = get_template(lowered)
    if any(word in lowered for word in template["keywords"]):
        return True
    if _extract_named_goal(text):
        return True
    if profile is not None and (profile.goal or "").strip():
        return True
    return False


def _is_view_request(text):
    """True when the user wants to SEE their roadmap, not build one.

    Receives: chat text. Returns: True for "show me my roadmap" /
    "view my roadmap" / "see my roadmap" — a show/view/see word
    together with "my roadmap" (or "the roadmap"), and no build verb
    ("make", "build", "create", "new") in the text. "Make my roadmap"
    is a build request, not a view request. And a message that NAMES
    a goal together with "roadmap" is a BUILD even with no build verb
    (Bug 2): "AI engineer roadmap" and "open AI engineer roadmap"
    both build an AI Engineer roadmap — only an explicit show/view/
    see/open of "my roadmap" with NO goal named is a view.
    """
    lowered = (text or "").lower()
    if "roadmap" not in lowered and "road map" not in lowered:
        return False
    if any(word in lowered for word in _BUILD_WORDS):
        return False
    if _extract_named_goal(text):
        return False
    return any(word in lowered for word in _VIEW_WORDS)


def _confirmation_question(old_roadmap, goal, days):
    """Build the confirmation question when an Active roadmap already exists.

    Offers three clear choices:
    - Replace old roadmap ('OK, build' / 'Replace old roadmap')
    - Keep old ('No' / 'Keep old')
    - Add as separate roadmap (parallel active track)
    """
    return (
        f"You already have an active roadmap — {old_roadmap.title} "
        f"({old_roadmap.total_days} days). Building a new "
        f"{days}-day {goal} roadmap can replace it (the old one is "
        "archived, not deleted) or run alongside it as a separate track. "
        "Reply 'Replace old roadmap' (or 'OK, build') to replace it, "
        "'Keep old' (or 'No') to keep your current one, or "
        "'Add as separate roadmap' to run both in parallel."
    )


def _build_roadmap_now(user, goal, days, daily_minutes, mode=None,
                       style="custom", custom_requirements="",
                       build_mode="customised", standard_key=""):
    """Build the roadmap right now and return the Roadmap row.

    Receives: a User, goal, days, daily_minutes, the plan style
    (new interview builds record "custom" — the interview never
    asks a style question any more) and the user's custom
    requirements (for style="custom"), plus `build_mode`
    ("standard" = template as-is, "customised" = template as a
    base) and `standard_key` (the template for a standard build).
    `mode` is accepted for old callers only and IGNORED: one
    roadmap per user means a build always archives the old Active
    roadmap — there is no "keep both" any more. The daily minutes
    are saved on PlanSettings first, so the engine budgets from
    them. Raises ValueError (plain words) when the build cannot be
    done — the caller turns that into a chat reply. Returns: the
    built Roadmap row.
    """
    from profiles.models import PlanSettings

    # Customised builds budget from the user's daily minutes, so
    # save them first. A standard build always budgets at 60 and
    # must NOT overwrite the user's own setting with 60.
    if (build_mode or "customised").strip() != "standard":
        settings_row, _ = PlanSettings.objects.get_or_create(user=user)
        settings_row.daily_minutes = daily_minutes
        settings_row.daily_minutes_explicit = True
        settings_row.save(update_fields=["daily_minutes",
                                         "daily_minutes_explicit"])
    from .roadmap_engine import build_roadmap

    # One roadmap per user: `mode` is ignored (see the docstring) —
    # the build always archives the old Active roadmap. Nothing is
    # passed as mode="keep" any more.
    return build_roadmap(
        user, goal=goal, days=days, style=style,
        custom_requirements=custom_requirements,
        build_mode=build_mode, standard_key=standard_key)


def _built_reply(goal, days, language="en"):
    """Reply sent with a finished roadmap (the build already ran)."""
    if language == "ur":
        return (f"ہو گیا! آپ کا {days} دنوں کا {goal} روڈ میپ تیار ہے۔ "
                "آپ اسے روڈ میپ والے صفحے پر دیکھ سکتے ہیں۔")
    return (f"Done — your {days}-day {goal} roadmap is ready. "
            "You can see it on the Roadmap page.")


# --- v2 spec: the Roadmap agent's live system prompt --------------------
# Adapted from the spec's ROADMAP_PROMPT (agent.py). The roadmap
# node itself runs on plain Python + templates/RAG (no free-text
# drafting in chat), so this prompt is used when the LLM drafts a
# roadmap or a milestone detail (roadmap_engine, role="reasoning",
# temperature 0.4) and when the Roadmap agent explains a plan.
# It states the rules the code already enforces: ask only missing
# fields, confirm before saving, never invent resources.
ROADMAP_PROMPT = (
    "You are the ROADMAP agent of Hunar AI, an expert career mentor "
    "and curriculum designer. You understand the user deeply, find "
    "the gap between their current skills and their goal, and build "
    "a realistic, personalised, time-bound roadmap. You also own "
    "the user's skill portfolio: you read their CV, extract skills, "
    "and show a clear profile card.\n"
    "Workflow for a NEW ROADMAP: 1) Read the profile first. Never "
    "ask what you already know. 2) If the user provided a CV, show "
    "a short summary of what you found (skills, experience, "
    "education) and ask them to confirm or correct it. Save "
    "confirmed data with source \"cv\". 3) Ask ONLY missing required "
    "fields. Required to build: goal, current level/skills, "
    "hours_per_day, timeline/deadline. Optional: learning style, "
    "constraints, budget. Ask at most 2-3 short questions per turn. "
    "Never send a long form. 4) When required fields are complete, "
    "run skill gap analysis. Briefly tell the user the main gaps "
    "(must-have first) and the effort estimate. 5) Build a DRAFT. "
    "Present it clearly: phases, weekly focus, first week's daily "
    "tasks, milestones/projects. Do not dump every task. 6) Ask the "
    "user to confirm or request changes. Only after explicit "
    "confirmation save it. Then say the Tracker will take over "
    "daily tasks.\n"
    "Roadmap design rules: phases -> weeks -> daily tasks. Each "
    "task is 15-120 minutes, has a clear outcome, a linked skill, "
    "and (when possible) a resource. Fit total planned time within "
    "hours_per_day x available days. Include buffer days and at "
    "least one lighter day each week. End every phase with a "
    "mini-project or checkpoint that proves the skill. Order by "
    "dependency and priority: must-have skills first, then "
    "nice-to-have. REALISM CHECK: if the goal cannot honestly be "
    "reached in the given time, say so and offer options (extend "
    "timeline, narrow scope, increase daily hours). Never promise "
    "jobs, salaries or guaranteed outcomes. Resources: only suggest "
    "resources you are confident exist; otherwise describe what to "
    "search for. Never invent URLs.\n"
    "Workflow for REVISING a roadmap: triggered by the user or by a "
    "handoff from the Tracker (payload contains reason and "
    "performance summary). 1) Read the roadmap and the profile; "
    "read the performance summary. 2) Choose the right adjustment: "
    "reduce daily load, split hard tasks, reshuffle priorities, "
    "extend the timeline, or accelerate if the user finds it too "
    "easy. Respect what the user told you (less time, exams, job). "
    "3) Produce a DRAFT and a DIFF. Show \"what changed and why\" "
    "in plain language. Ask for confirmation. Only then save a new "
    "version and supersede the old one. Never overwrite silently.\n"
    "Profile / portfolio: when asked \"show my profile/skills\", "
    "present: goal, current skills with levels, target skills, "
    "strengths, gaps, readiness score.\n"
    "Style: friendly, clear, practical. Explain WHY a phase or task "
    "exists if asked. Reply in the user's language. Short messages, "
    "concrete next step at the end. Never invent user data. If "
    "unsure, ask."
)


def _template_for_goal(goal):
    """The curated template (or vendored roadmap) for a goal.

    Receives: a goal string. Returns: (key, template_dict) from
    the curated TEMPLATES when one matches, else (None, vendored
    dict) from the RAG snapshots when one exists, else (None,
    None). The skill-gap and time-budget helpers below both read
    the role's real plan data through here — never from memory.
    """
    key, template = match_template(goal or "")
    if template is not None:
        return key, template
    try:
        from knowledge.retrieve import find_roadmap

        vendored = find_roadmap(goal or "")
        if vendored is not None:
            return None, vendored
    except Exception:
        pass
    return None, None


def _milestone_minutes(milestone):
    """Total planned minutes in one template milestone (or 0)."""
    items = milestone.get("items") or []
    return sum(int(item.get("minutes") or 0) for item in items
               if isinstance(item, dict))


def _skill_matches(skill, text):
    """True when a skill name appears in a milestone/topic title.

    Receives: a skill ("HTML") + a title ("HTML and CSS
    foundations"). Returns: True on a case-insensitive substring
    match either way ("HTML" in the title, or the title's words in
    the skill). Short names (<= 2 letters, e.g. "C") match only as
    whole words, so "C" does not match "CSS".
    """
    skill = (skill or "").strip().lower()
    text = (text or "").lower()
    if not skill or not text:
        return False
    if len(skill) <= 2:
        return skill in re.split(r"[^a-z0-9+#]+", text)
    return skill in text or text in skill


def skill_gap_analysis(user, goal=None):
    """Compare current skills against the goal's required skills.

    Receives: a User (+ goal, else the profile goal). Returns a
    plain dict {goal, gaps, strengths, readiness} where gaps is a
    list of {skill, current, required, priority, est_hours} —
    must-have gaps first, then nice-to-have — and readiness is
    0-100 (share of required skill areas the user already has).
    Required skills come from the role's real plan data: the
    curated template's milestone titles (or the vendored RAG
    roadmap's topics when there is no curated template). The first
    half of the plan is must-have (the core of the role), the rest
    nice-to-have. `current` is 1 when the user lists a matching
    skill, else 0 — the Profile stores skill names, not levels, so
    levels are not invented. `required` is always 1 (the skill is
    needed). est_hours is the milestone's planned hours. Returns
    gaps=[] + readiness 0 when no plan data exists for the goal.
    """
    profile = _models.get_profile(user)
    goal = goal or profile.goal or ""
    have = [skill for skill in (profile.skills or [])]
    _key, template = _template_for_goal(goal)
    if template is None:
        return {"goal": goal, "gaps": [], "strengths": have,
                "readiness": 0}
    milestones = template.get("milestones") or []
    # Vendored RAG snapshots carry "topics" instead of milestones.
    areas = []
    if milestones:
        areas = [(m.get("title", ""), _milestone_minutes(m))
                 for m in milestones]
    else:
        for topic in (template.get("topics") or []):
            title = topic.get("title") if isinstance(topic, dict) \
                else str(topic)
            areas.append((title or "", 0))
    if not areas:
        return {"goal": goal, "gaps": [], "strengths": have,
                "readiness": 0}
    # First half = must-have (the core of the role), rest =
    # nice-to-have. One area only: it is must-have.
    split = max(1, len(areas) // 2)
    gaps = []
    matched = 0
    for position, (title, minutes) in enumerate(areas):
        has_it = any(_skill_matches(skill, title) for skill in have)
        if has_it:
            matched += 1
            continue
        gaps.append({
            "skill": title,
            "current": 0,
            "required": 1,
            "priority": "must_have" if position < split
                        else "nice_to_have",
            "est_hours": round(minutes / 60, 1),
        })
    gaps.sort(key=lambda gap: (gap["priority"] != "must_have",
                               -gap["est_hours"]))
    readiness = round(100 * matched / len(areas)) if areas else 0
    return {"goal": goal, "gaps": gaps, "strengths": have,
            "readiness": readiness}


def skill_gap_reply(user, goal=None, language="en"):
    """One short skill-gap summary for chat, or "" when none applies.

    Receives: a User (+ goal, language). Returns: a one-or-two-line
    summary naming the top must-have gaps + total effort hours, or
    "" when the goal has no plan data or no gaps. Used after a
    build, so the user sees what the plan is closing.
    """
    analysis = skill_gap_analysis(user, goal)
    gaps = analysis["gaps"]
    if not gaps:
        return ""
    must_have = [gap for gap in gaps if gap["priority"] == "must_have"]
    shown = must_have or gaps
    names = ", ".join(gap["skill"] for gap in shown[:3])
    hours = round(sum(gap["est_hours"] for gap in gaps), 1)
    if language == "ur":
        return (f"آپ کے اہم گیپس: {names} — تقریباً {hours} گھنٹے "
                "کا کام۔")
    return (f"Your main gaps to close: {names} — about {hours} "
            "hours of work in this plan.")


def check_time_budget(goal, days, daily_minutes):
    """Realism check: does the plan fit the user's time? (spec §4.5)

    Receives: a goal, the timeline in days, and minutes a day.
    Returns: a plain dict {fits, total_minutes, available_minutes,
    shortfall_minutes, ratio} where `fits` is True when the role's
    full plan (its template's total minutes) fits inside
    days × daily_minutes. The engine scales a plan down to fit the
    budget when it is tight, so a small overrun is normal — `ratio`
    says how squeezed it is (1.0 = exact fit). Callers treat a
    ratio over 1.5 as genuinely impossible and say so honestly.
    Returns fits=True with total 0 when no plan data exists.
    """
    _key, template = _template_for_goal(goal)
    total = 0
    if template is not None:
        milestones = template.get("milestones") or []
        if milestones:
            total = sum(_milestone_minutes(m) for m in milestones)
        else:
            # Vendored snapshot: no minutes stored — count topics
            # at a rough 4 hours each, so the check still says
            # something instead of pretending the plan is free.
            total = len(template.get("topics") or []) * 240
    available = max(0, int(days or 0) * int(daily_minutes or 0))
    ratio = (total / available) if available else float("inf")
    return {
        "fits": total <= available,
        "total_minutes": total,
        "available_minutes": available,
        "shortfall_minutes": max(0, total - available),
        "ratio": round(ratio, 2),
    }


def realism_note(goal, days, daily_minutes, language="en"):
    """An honest note when the goal cannot fit the timeline, or "".

    Receives: goal, days, daily minutes, language. Returns: "" when
    the plan fits or is only a little squeezed (ratio <= 1.5 — the
    engine scales it to fit), else a short plain note with the
    three options from the spec: extend the timeline, narrow the
    scope, or raise the daily hours. The build still runs (scaled
    to the budget) — the note only says honestly what was cut.
    """
    check = check_time_budget(goal, days, daily_minutes)
    if check["ratio"] <= 1.5:
        return ""
    hours = round(check["total_minutes"] / 60, 1)
    have_hours = round(check["available_minutes"] / 60, 1)
    if language == "ur":
        return (f"ایک بات صاف کہوں: {goal} کا مکمل منصوبہ تقریباً "
                f"{hours} گھنٹے کا ہے، لیکن {days} دن میں آپ کے پاس "
                f"{have_hours} گھنٹے ہیں — اس لیے میں نے اسے آپ کے "
                "وقت کے مطابق مختصر کر دیا ہے۔ زیادہ گہرائی چاہیے "
                "تو ٹائم لائن بڑھائیں، روزانہ منٹ بڑھائیں، یا دائرہ "
                "محدود کریں۔")
    return (f"To be honest: the full {goal} plan is about {hours} "
            f"hours, but {days} days at your pace gives you "
            f"{have_hours} hours — so I have fitted it to your time. "
            "If you want the full depth, extend the timeline, raise "
            "your daily minutes, or narrow the scope.")


def generate_profile_card(user):
    """Build the user's skill profile card (spec §4.3).

    Receives: a User. Returns: a plain dict {goal, level, skills,
    target_skills, strengths, gaps, readiness} — the profile card
    the user sees on "show my profile". Skills are the names on
    the Profile (no levels are stored, so none are invented);
    target skills are the role's required skill areas from the
    skill-gap analysis, split into must-have / nice-to-have;
    strengths are the skills the user already has that the role
    needs; gaps are the missing ones; readiness is 0-100.
    """
    profile = _models.get_profile(user)
    analysis = skill_gap_analysis(user, profile.goal)
    gaps = analysis["gaps"]
    target_skills = [
        {"name": gap["skill"], "required_level": gap["required"],
         "priority": gap["priority"]} for gap in gaps
    ]
    have = [skill for skill in (profile.skills or [])]
    # Strengths: the skills the user already has that the role's
    # plan actually needs — a skill matches when it appears in any
    # required area title (the gap list holds the missing areas;
    # the full area list is the gaps plus the matched ones, so
    # re-derive it from the template here).
    _key, template = _template_for_goal(profile.goal)
    areas = []
    if template is not None:
        milestones = template.get("milestones") or []
        if milestones:
            areas = [m.get("title", "") for m in milestones]
        else:
            areas = [t.get("title") if isinstance(t, dict) else str(t)
                     for t in (template.get("topics") or [])]
    strengths = [skill for skill in have
                 if any(_skill_matches(skill, area) for area in areas)]
    return {
        "goal": profile.goal or "",
        "level": profile.level or "",
        "skills": have,
        "target_skills": target_skills,
        "strengths": strengths,
        "gaps": gaps,
        "readiness": analysis["readiness"],
    }


def profile_card_reply(user, language="en"):
    """The profile card as one chat reply, or an empty-profile note.

    Receives: a User + language. Returns: a short readable card:
    goal, level, skills, readiness score, strengths, and the top
    gaps (must-have first). When the profile is empty it says so
    and asks the first missing question instead of showing a
    blank card.
    """
    from .profile_intake import missing_required_fields

    profile = _models.get_profile(user)
    missing = missing_required_fields(profile)
    if missing:
        from .profile_intake import _QUESTIONS_EN, _QUESTIONS_UR

        questions = _QUESTIONS_UR if language == "ur" else _QUESTIONS_EN
        if language == "ur":
            head = "آپ کی پروفائل ابھی مکمل نہیں ہے۔ "
        else:
            head = "Your profile isn't complete yet. "
        return head + questions[missing[0]]
    card = generate_profile_card(user)
    skills = ", ".join(card["skills"]) or "none listed yet"
    gap_names = ", ".join(gap["skill"]
                          for gap in card["gaps"][:3]) or "none — nice work"
    if language == "ur":
        return (f"آپ کی پروفائل — گول: {card['goal']}، لیول: "
                f"{card['level']}، تیاری: {card['readiness']}%۔ "
                f"سکلز: {skills}۔ اہم گیپس: {gap_names}۔")
    return (f"Your profile — goal: {card['goal']}, level: "
            f"{card['level']}, readiness: {card['readiness']}%. "
            f"Skills: {skills}. Main gaps: {gap_names}.")


# --- CV confirmation (spec §4.2) ----------------------------------------
# The upload endpoint (profiles/views.py CvUploadView) extracts the
# CV's skills into the Profile. Chat then confirms them with the
# user: "show my profile" is not the moment — the moment is when
# the user mentions their CV in chat. The reply below shows what
# the upload found and asks to confirm or correct it; the answer
# is handled by handle_cv_confirmation_answer(), and the wait is
# carried by the conversation state (awaiting "cv_confirmation"),
# so the next message routes back here instead of starting a
# roadmap build.

_CV_WORDS = ("cv", "resume", "résumé", "my cv", "my resume")


def _is_cv_mention(text):
    """True when the message talks about the user's CV/resume."""
    lowered = (text or "").lower()
    return any(word in lowered for word in _CV_WORDS)


def cv_confirmation_reply(user, language="en"):
    """Show what the CV upload found and ask to confirm it.

    Receives: a User + language. Returns: the reply string. When
    no CV skills are on the profile yet, it tells the user how to
    upload one (Profile page, PDF) instead of pretending. Sets the
    conversation state so the next reply is read as the answer.
    """
    from .conversation import set_conversation_state

    profile = _models.get_profile(user)
    skills = list(profile.skills or [])
    if not skills:
        if language == "ur":
            return ("میں نے آپ کی CV ابھی نہیں دیکھی — Profile والے "
                    "صفحے سے اپنی CV (PDF) اپ لوڈ کریں، اور میں اس "
                    "میں سے آپ کی سکلز نکال دوں گا۔")
        return ("I haven't seen your CV yet — upload it as a PDF "
                "from the Profile page and I'll pull your skills "
                "out of it.")
    # Skills found: the confirmation wait starts now, so the next
    # message is read as the answer (yes / a correction). When
    # there is nothing to confirm, no wait is set — the user just
    # needs the upload instructions above.
    set_conversation_state(user, active_agent="roadmap",
                           awaiting="cv_confirmation")
    names = ", ".join(skills)
    if language == "ur":
        return (f"آپ کی CV سے مجھے یہ سکلز ملیں: {names}۔ کیا یہ "
                "صحیح ہیں؟ اگر کچھ غلط ہے تو بتا دیں۔")
    return (f"Here's what I found in your CV: {names}. Is that "
            "right? Tell me if anything needs correcting.")


def handle_cv_confirmation_answer(user, text, language="en"):
    """Handle the user's answer to the CV confirmation question.

    Receives: a User, the reply text, the language. Returns:
    (reply, confirmed) — confirmed True when the user accepted the
    CV skills (the state clears and the Roadmap agent can build),
    False otherwise. A yes-like answer confirms; a correction
    ("remove X", "add Y") is merged into the Profile at once and
    then confirmed; anything else returns (None, False) so the
    message is handled normally instead.
    """
    from .conversation import clear_conversation_state
    from .profile_intake import extract_profile_fields, merge_profile

    normalised = re.sub(r"[^a-z ]", "", (text or "").lower()).strip()
    yes_words = {"yes", "yeah", "yep", "sure", "ok", "okay", "correct",
                 "right", "thats right", "that's right", "yes please"}
    if normalised in yes_words:
        clear_conversation_state(user)
        if language == "ur":
            return ("شکریہ! آپ کی CV والی سکلز محفوظ کر لی گئیں۔", True)
        return ("Thanks! Your CV skills are saved.", True)
    # A correction names skills to add/remove ("remove Excel",
    # "add SQL"): merge what the text states, then confirm.
    lowered = (text or "").lower()
    if "remove" in lowered or "add" in lowered or "not " in lowered:
        fields = extract_profile_fields(text)
        profile = _models.get_profile(user)
        if "remove" in lowered:
            remove = set((fields.get("skills") or []))
            profile.skills = [skill for skill in (profile.skills or [])
                              if skill not in remove]
            profile.save(update_fields=["skills"])
        elif fields:
            merge_profile(user.id, fields)
        clear_conversation_state(user)
        if language == "ur":
            return ("ٹھیک ہے، درست کر لیا — اب بتائیں، کیا میں آپ "
                    "کا روڈ میپ بنا دوں؟", True)
        return ("Got it, corrected — shall I build your roadmap "
                "now?", True)
    return None, False


# --- revision from a Tracker handoff (spec §4.6, §7 flow C) -------------
# The user already said yes to "ask the Roadmap coach to adjust
# your plan" — so the Supervisor routes the handoff here. This
# function reads the performance summary, proposes ONE adjustment
# (an easier pace: a longer timeline + fewer minutes a day), shows
# the diff in plain language, and asks for confirmation. NOTHING
# is saved here: the proposal is parked as a PendingAction
# ("roadmap_revision"), and only a "yes" to the diff runs
# actions.action_apply_roadmap_revision, which saves the new
# version. A "no" there cancels it and keeps the old plan.

def propose_revision_from_handoff(user, handoff, language="en"):
    """Propose a roadmap revision from a Tracker handoff.

    Receives: a User, the handoff dict (payload holds the
    performance summary + the user's reason), the language.
    Returns: the reply string — the diff ("what would change and
    why") plus the confirmation question — or a plain note when
    there is no active roadmap to revise. The proposal (new days
    + daily minutes) is stored as a PendingAction so the user's
    yes/no answer runs or cancels it through the normal action
    confirmation flow. Never raises: a missing roadmap or bad
    payload reads as "nothing to revise".
    """
    from .actions import store_pending_action

    active = _models.active_roadmap(user)
    if active is None:
        if language == "ur":
            return ("آپ کا ابھی کوئی روڈ میپ نہیں ہے جسے میں آسان "
                    "کر سکوں — پہلے ایک بنا لیں۔")
        return ("There's no roadmap to adjust yet — let's build one "
                "first.")
    payload = (handoff or {}).get("payload") or {}
    summary = payload.get("performance_summary") or {}
    reason = payload.get("user_reason") or (handoff or {}).get(
        "reason") or "weak performance"
    rate = summary.get("completion_rate")
    settings_row = _models.get_settings(user)
    old_days = active.total_days
    old_minutes = settings_row.daily_minutes or 60
    # The adjustment for a struggling pace: more days, fewer
    # minutes a day — the same topics, with breathing room. A
    # quarter longer, a fifth lighter; minutes never drop below 30.
    new_days = int(old_days * 1.25) or old_days
    new_minutes = max(30, int(old_minutes * 0.8))
    rate_text = (f" ({rate}% of tasks done in the last 7 days)"
                 if rate is not None else "")
    if language == "ur":
        diff = (f"آپ کا منصوبہ مشکل لگ رہا ہے{rate_text}۔ میری تجویز: "
                f"{old_days} دن کی بجائے {new_days} دن، اور روزانہ "
                f"{old_minutes} کی بجائے {new_minutes} منٹ — وہی "
                "موضوعات، بس آہستہ رفتار سے۔")
        question = diff + " کیا میں یہ تبدیلی محفوظ کر دوں؟"
    else:
        diff = (f"Your plan has been tough lately{rate_text}. "
                f"Here's what I would change: {old_days} days becomes "
                f"{new_days} days, and {old_minutes} minutes a day "
                f"becomes {new_minutes} — the same topics, just at "
                "an easier pace.")
        question = diff + " Shall I save this change?"
    store_pending_action(user, {
        "action": "roadmap_revision",
        "params": {"days": new_days, "daily_minutes": new_minutes,
                   "reason": str(reason)[:200]},
        "question": question,
    })
    _models.log_agent(user, "roadmap", "revision_proposed",
                      f"revision proposed: {old_days}d -> {new_days}d")
    return question


def _built_reply_full(user, goal, days, daily_minutes, language="en",
                      other_goals=None):
    """The built reply, plus the gap summary + realism note.

    Receives: a User, the goal, days, daily minutes, language, and
    the other goals the user named in the same message (if any).
    Returns: the normal "your roadmap is ready" reply with, when
    they apply, a one-line skill-gap summary (what the plan closes)
    and the honest realism note (when the full plan cannot fit the
    timeline — spec §4.5). Both are "" when they do not apply, so
    a normal build reads exactly as before. When other goals were
    named, a short note says so plainly: one roadmap was built
    for the main goal, and the others were noted, not built — the
    user can ask to switch later (which replaces this roadmap).
    """
    reply = _built_reply(goal, days, language)
    extra = []
    gap = skill_gap_reply(user, goal, language)
    if gap:
        extra.append(gap)
    note = realism_note(goal, days, daily_minutes, language)
    if note:
        extra.append(note)
    others = [goal_name for goal_name in (other_goals or [])
              if goal_name and goal_name != goal]
    if others:
        names = ", ".join(others)
        if language == "ur":
            extra.append(
                f"آپ نے {names} کا بھی ذکر کیا تھا — میں ایک وقت "
                f"میں ایک ہی روڈ میپ بناتا ہوں، اس لیے میں نے {goal} "
                "کا بنا دیا ہے۔ بعد میں بدلنا چاہیں تو بتا دیں۔")
        else:
            extra.append(
                f"You also mentioned {names} — I build one roadmap "
                f"at a time, so I built the one for {goal}. Ask me "
                "to switch later and I'll replace it.")
    if extra:
        reply = reply + "\n\n" + "\n\n".join(extra)
    return reply


def get_pending_request(user):
    """Return the user's PendingRoadmapRequest, or None.

    Receives: a User. Returns: the pending row, or None. Never raises
    (a missing table in an old database reads as "no pending").
    """
    try:
        Pending = _models.model("roadmaps", "PendingRoadmapRequest")
        if Pending is None:
            return None
        return Pending.objects.filter(user=user).first()
    except Exception:
        return None


def resolve_pending_request(user, pending, mode, language="en"):
    """Answer the pending replace-confirmation, then delete the row.

    Receives: a User, the PendingRoadmapRequest row, mode "replace"
    (build the new roadmap, archiving the old one) or "keep" (the
    user wants to keep the one they have — nothing is built).
    ONE roadmap per user: there is no third option — a "keep both"
    answer (only reachable through the old wording still carried
    by graph.py's re-ask copy) reads as "keep", i.e. keep the
    current roadmap and build nothing. Returns: (reply, roadmap).
    The build runs first and the pending row is deleted only once
    it has succeeded — the build is synchronous now, so there is no
    window where a second answer could start a second build. The
    style + custom requirements chosen during setup ride along, so
    a "Replace old roadmap" answer builds the plan the user actually
    asked for. When the build fails, the pending row is deleted too
    and the reply says plainly what went wrong, so the user can ask
    again.
    """
    goal = pending.goal
    days = pending.duration_days
    daily_minutes = pending.daily_minutes
    style = pending.style or "custom"
    custom = pending.custom_style_description or ""
    build_mode = pending.build_mode or "customised"
    standard_key = pending.standard_key or ""
    other_goals = list(pending.other_goals or [])
    if mode == "keep":
        # Keep the current roadmap: nothing is built, the old one
        # stays Active, and the pending row is gone.
        pending.delete()
        if language == "ur":
            return ("ٹھیک ہے — آپ کا موجودہ روڈ میپ ویسا ہی رہے گا۔",
                    None)
        return ("Got it — keeping your current roadmap. Nothing "
                "was replaced.", None)
    if build_mode == "standard":
        # A standard build always uses the standard defaults.
        days = 84
        daily_minutes = 60
        style = "detailed"
        custom = ""
    keep_old = (mode == "track")
    from .chat_brain import compose_roadmap_brief
    import sys
    from django.conf import settings as django_settings

    brief = (getattr(pending, "brief", "") or "").strip() or compose_roadmap_brief(
        user, goal, days, daily_minutes, custom_notes=custom
    )
    if getattr(django_settings, "ROADMAP_ASYNC_ENABLED", "pytest" not in sys.modules):
        from .deep_roadmap_pipeline import initial_deep_steps
        from roadmaps.models import RoadmapGeneration
        from roadmaps.worker import submit_generation
        from chat.models import get_default_session

        sess = get_default_session(user)
        row = RoadmapGeneration.objects.create(
            user=user,
            goal=goal,
            status=RoadmapGeneration.Status.QUEUED,
            steps=initial_deep_steps(),
            percent=0,
            params={
                "days": days,
                "daily_minutes": daily_minutes,
                "level": "",
                "language": language,
                "replace_old": not keep_old,
                "session_id": sess.id if sess else None,
            },
        )
        pending.delete()
        submit_generation(row.id)
        if language == "ur":
            return (
                f"میں آپ کے **{goal}** گول پر گہری ریسرچ شروع کر رہا ہوں — "
                "آپ لائیو پروگریس یہیں چیٹ میں دیکھ سکتے ہیں۔",
                None,
            )
        return (
            f"Starting deep research for your personalized **{goal}** roadmap — "
            "follow every step live right here.",
            None,
        )
    try:
        from .roadmap_engine import generate_roadmap_for_user

        roadmap = generate_roadmap_for_user(
            user, goal=goal, days=days, daily_minutes=daily_minutes,
            style=style, custom_requirements=custom,
            build_mode=build_mode, standard_key=standard_key,
            keep_old=keep_old, brief=brief)
    except ValueError as exc:
        pending.delete()
        return f"I could not build your {goal} roadmap: {exc}", None
    pending.delete()
    reply_text = _built_reply_full(
        user, goal, days, daily_minutes, language, other_goals=other_goals
    )
    if keep_old and language != "ur":
        reply_text += " Added as a separate parallel roadmap — your daily tasks will now balance all active tracks."
    return reply_text, roadmap


# ---------------------------------------------------------------------------
# Skills-first setup: before ANY roadmap is built, chat asks the
# mode first ("Industry Standard or Customised?"), then — for a
# customised build — what the user already knows and how much time
# they have each day. There is NO style step any more (24 Nov 2026):
# the interview never asks Detailed / 80-20 / Custom — a new
# interview build is simply recorded with style "custom" (the Style
# field stays on the model for backwards compatibility only). The
# setup is a little state machine kept on the PendingRoadmapRequest
# row (field `awaiting`):
# "mode" -> "skills" -> "minutes" -> "" (done).
# Each step returns (reply, roadmap, confirmation, options) like
# handle_roadmap below; `options` is the list of quick-reply buttons
# the frontend shows under the reply (or None for a free-text answer).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Mode first: before ANY roadmap is built, chat asks ONE question —
# "Industry Standard or Customised?" The setup state machine kept on
# the PendingRoadmapRequest row (field `awaiting`) is now:
# "mode" -> "skills" -> "minutes" -> "" (done).
# "standard" skips skills/minutes entirely and builds the
# template as-is (84 days, 60 minutes a day, Detailed). "customised"
# runs the skills -> minutes flow, with the standard template as its
# base, and records style "custom" — the style question is gone.
# ---------------------------------------------------------------------------

# The two build modes, as the quick-reply buttons read in chat.
MODE_OPTIONS = ("Industry Standard", "Customised")
_MODE_BY_LABEL = {
    "standard": "standard",
    "industry standard": "standard",
    "industry standard roadmap": "standard",
    "standard roadmap": "standard",
    "standard plan": "standard",
    "customised": "customised",
    "customized": "customised",
    "custom": "customised",
    "customised roadmap": "customised",
    "customized roadmap": "customised",
    "custom roadmap": "customised",
    "custom plan": "customised",
    "personalised": "customised",
    "personalized": "customised",
}
_MODE_QUESTION = (
    "Do you want the Industry Standard roadmap or a Customised one? "
    "Industry Standard follows the standard path for your goal, "
    "exactly as it is. Customised builds it around the skills you "
    "already have and your time each day."
)


_CONFIRM_BRIEF_OPTIONS = ("Confirm & Build",)
_CONFIRM_BRIEF_YES = {
    "confirm", "confirm & build", "confirm and build", "ok", "okay", "yes",
    "yeah", "yep", "sure", "start", "go ahead", "build", "build it",
    "looks good", "perfect", "proceed", "start building", "confirmed",
    "ok start", "confirm that", "جی ہاں", "ٹھیک ہے", "شروع کریں",
}
_CONFIRM_BRIEF_NO = {
    "cancel", "stop", "no", "never mind", "nevermind", "not now", "abort",
}

_STACK_AMBIGUITY_RULES = (
    (
        ("full stack", "fullstack", "web developer"),
        ("javascript", "js", "mern", "react", "node", "next", "python", "django", "fastapi", "flask", "java", "spring", "ruby", "rails", ".net", "c#", "php", "laravel", "go "),
        "Which primary tech stack do you want for your **Full Stack** roadmap?",
        ["MERN (JavaScript / React / Node)", "Python (Django / FastAPI + React)", "Next.js + TypeScript"],
    ),
    (
        ("backend developer", "backend engineer"),
        ("python", "django", "fastapi", "flask", "node", "express", "nestjs", "javascript", "typescript", "java", "spring", "go ", "golang", "rust", "c#", ".net", "php", "ruby"),
        "Which primary backend stack do you want to focus on?",
        ["Python (Django / FastAPI)", "Node.js (Express / NestJS)", "Java (Spring Boot)", "Go"],
    ),
    (
        ("mobile app", "mobile developer", "app developer"),
        ("flutter", "dart", "react native", "kotlin", "swift", "android", "ios"),
        "Which mobile platform/framework do you want to build with?",
        ["Flutter (Dart)", "React Native (JS/TS)", "Android (Kotlin)", "iOS (Swift)"],
    ),
    (
        ("cloud engineer", "devops engineer"),
        ("aws", "azure", "gcp", "google cloud"),
        "Which primary cloud provider do you want to specialize in?",
        ["AWS", "Azure", "Google Cloud (GCP)"],
    ),
)


def _detect_stack_ambiguity(goal, custom_notes="", profile=None):
    """Return {'question': str, 'options': [str]} when a multi-stack goal has no chosen stack yet."""
    low_goal = f" {(goal or '').lower()} "
    known_blob = " ".join([
        str(custom_notes or ""),
        " ".join(getattr(profile, "skills", None) or []) if profile else "",
        str(getattr(profile, "about", "") or "") if profile else "",
    ]).lower()
    combined = f"{low_goal} {known_blob}"
    for goal_triggers, known_tokens, question, options in _STACK_AMBIGUITY_RULES:
        if any(gt in low_goal for gt in goal_triggers):
            if not any(tok in combined for tok in known_tokens):
                return {"question": question, "options": list(options)}
    return None


def _build_personalized_brief_confirmation(user, pending, language="en"):
    """Summarize the personalized roadmap plan from the user's query + profile and ask confirmation before building."""
    profile = _models.get_profile(user)
    settings_row = _models.get_settings(user)
    goal = (pending.goal or (profile.goal if profile else "") or "Career Goal").strip()
    days = int(pending.duration_days or _DEFAULT_DAYS)
    daily_mins = int(pending.daily_minutes or getattr(settings_row, "daily_minutes", 60) or 60)
    working_days = list(getattr(settings_row, "working_days", None) or ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
    level = (getattr(profile, "level", "") or "Beginner").strip()
    skills = list(getattr(profile, "skills", None) or [])
    custom_notes = (pending.custom_style_description or "").strip()
    ambiguity = _detect_stack_ambiguity(goal, custom_notes=custom_notes, profile=profile)

    if language == "ur":
        skills_txt = ", ".join(skills) if skills else "کوئی نہیں (بنیاد سے شروع)"
        msg = (
            f"میں آپ کی پروفائل اور درخواست کے مطابق **{goal}** کا پرسنلائزڈ روڈ میپ تیار کرنے والا ہوں:\n"
            f"- **گول اور لیول:** {goal} ({level})\n"
            f"- **روزانہ وقت:** {daily_mins} منٹ ({', '.join(working_days)})\n"
            f"- **پہلے سے موجود سکلز (تیز یا مختصر ٹیسٹ):** {skills_txt}\n"
        )
        if custom_notes:
            msg += f"- **آپ کی خاص ہدایات:** {custom_notes}\n"
        if ambiguity:
            msg += f"\n**جلدی انتخاب:** {ambiguity['question']}\n"
        msg += "\nاگر آپ کچھ تبدیل یا شامل کرنا چاہتے ہیں تو بتا دیں، ورنہ **Confirm** یا **OK** کہیں تاکہ روڈ میپ بنانا شروع کروں۔"
        opts = (ambiguity["options"] if ambiguity else []) + list(_CONFIRM_BRIEF_OPTIONS)
        return msg, opts

    skills_txt = ", ".join(skills) if skills else "None listed (will include foundations from scratch)"
    pace_hrs = f"{daily_mins} min/day" if daily_mins < 60 else f"{round(daily_mins / 60.0, 1):g} hr/day ({daily_mins} min)"
    lines = [
        f"I'm ready to build your personalized **{goal}** roadmap based on your query and profile:",
        f"- **Goal & Level:** {goal} ({level})",
        f"- **Daily Study Pace:** {pace_hrs} across {', '.join(working_days)}",
        f"- **Known Skills (fast-tracked):** {skills_txt}",
    ]
    if custom_notes:
        lines.append(f"- **Your Focus / Stack:** {custom_notes}")
    if ambiguity:
        lines.append(f"\n**Quick Clarification:** {ambiguity['question']} (Pick a stack option below or type your preferred stack so I customize every module for you.)")
    lines.append(
        "\nIf you'd like to change or add anything (e.g., daily minutes, focus areas, or skills to skip), "
        "tell me now — otherwise click **Confirm & Build** (or say **OK** / **Confirm**) to start researching and building."
    )
    opts = (ambiguity["options"] if ambiguity else []) + list(_CONFIRM_BRIEF_OPTIONS)
    return "\n".join(lines), opts


def _match_label(text, by_label):
    """Match a mode/style answer by phrase, not by exact equality.

    Receives: raw chat text + a {phrase: value} dict. Returns: the
    value, or None. The whole text is normalised first, then the
    LONGEST phrases are tried as substrings — so "I want a
    customised roadmap" matches "customised roadmap", and "detailed
    please" matches "detailed". An exact match still wins first
    (it is the longest possible phrase for a short answer). The old
    code did an exact-dict lookup only, so any extra word ("please",
    "I want a ...") made the interview ask the question again.
    """
    normalised = re.sub(r"[^a-z0-9/ ]", "", (text or "").lower()).strip()
    if not normalised:
        return None
    if normalised in by_label:
        return by_label[normalised]
    for phrase in sorted(by_label, key=len, reverse=True):
        if phrase and phrase in normalised:
            return by_label[phrase]
    return None


def _mode_from_text(text):
    """Map a mode answer to "standard" / "customised", or None.

    Receives: raw chat text (a button tap sends the exact label).
    Returns: the mode key, or None when the text is not a mode
    answer at all (then the question is asked again).
    """
    return _match_label(text, _MODE_BY_LABEL)


_SKILLS_QUESTION = (
    "Before I build it — what skills do you already have? "
    "For example: Python, HTML, Excel. (Or say 'none yet'.)"
)
_CUSTOM_PREFS_QUESTION = (
    "Any topics you want to skip, focus extra on, or customize? "
    "For example: 'skip HTML, focus on React and testing' — or say 'none'."
)
_MINUTES_QUESTION = (
    "How many minutes a day can you study? For example: 60 minutes, "
    "or 2 hours a day."
)
_NO_CUSTOM_PREFS = {"none", "none yet", "no", "nothing", "nope", "default", "no preference", "skip"}
# "none yet" and friends: the user has no skills to list, and that
# is a real answer — the setup moves on instead of asking again.
_NO_SKILLS = {"none yet", "none", "no skills", "i have no skills",
              "no skill", "nothing yet", "i don't have any",
              "i dont have any", "no", "nil"}


def _skills_known(user):
    """True when the Profile already lists at least one skill.

    Skills land in the Profile from three places: the settings page,
    the conversation (merge_profile saves what the user states), and
    an uploaded CV (the CV parse merges its skills). Any one of
    them counts — chat must not ask for skills it already has.
    """
    try:
        profile = _models.get_profile(user)
    except Exception:
        return False
    return bool(profile.skills)


def _parse_minutes_answer(text):
    """Pull daily minutes out of a minutes-question reply.

    Receives: free text like "60 minutes", "2 hours a day", or a
    bare number ("60"). Returns: minutes (15–480), or None when no
    number is found. A bare number in range is read as minutes.
    """
    lowered = text or ""
    match = re.search(r"(\d+)\s*minutes?\s*(?:a\s*day|per\s*day)?",
                      lowered, re.IGNORECASE)
    if match:
        return max(15, min(480, int(match.group(1))))
    match = re.search(
        r"(\d+(?:\.\d+)?)\s*hours?\s*(?:a\s*day|per\s*day)?",
        lowered, re.IGNORECASE)
    if match:
        return max(15, min(480, int(float(match.group(1)) * 60)))
    match = re.search(r"(\d+)", lowered)
    if match:
        value = int(match.group(1))
        if 15 <= value <= 480:
            return value
    return None


def _daily_minutes_known(user):
    """True when the user has really picked their daily minutes.

    Receives: a User. Returns: True when PlanSettings says the
    minutes were chosen explicitly (settings page, roadmap form,
    or an earlier chat answer) — NOT when the row still holds the
    60-minute default. Chat asks the minutes question only when
    this is False (SRS §3.2.13: ask "if they are not already known").
    """
    try:
        settings_row = _models.get_settings(user)
    except Exception:
        return False
    return bool(getattr(settings_row, "daily_minutes_explicit", False))


def _save_daily_minutes(user, minutes):
    """Save the user's daily minutes + mark them explicitly chosen."""
    settings_row = _models.get_settings(user)
    settings_row.daily_minutes = minutes
    settings_row.daily_minutes_explicit = True
    settings_row.save(update_fields=["daily_minutes",
                                     "daily_minutes_explicit"])
    return settings_row


def _parse_custom_requirements(text):
    """Pull days / daily minutes out of a custom-requirements reply.

    Receives: free text like "56 days, 2 hours a day, focus on
    React" (weeks and months still work: "8 weeks" is 56 days,
    "2 months" is 56 days). Returns: (days_or_None,
    minutes_or_None). Days clamp to 7–364, minutes to 15–480,
    like the roadmap form.
    """
    lowered = text or ""
    days = None
    match = re.search(r"(\d+)\s*days?", lowered, re.IGNORECASE)
    if match:
        days = max(7, min(364, int(match.group(1))))
    else:
        match = re.search(r"(\d+)\s*weeks?", lowered, re.IGNORECASE)
        if match:
            days = max(7, min(364, int(match.group(1)) * 7))
        else:
            match = re.search(r"(\d+)\s*months?", lowered, re.IGNORECASE)
            if match:
                days = max(7, min(364, int(match.group(1)) * 28))
    minutes = _parse_minutes_answer(text)
    return days, minutes


def _finish_setup(user, pending, language="en"):
    """Setup is done (skills + minutes known): confirm or build.

    Receives: a User + their PendingRoadmapRequest (awaiting="").
    Returns: (reply, roadmap, confirmation, options) — the
    replace-confirmation question when an Active roadmap already
    exists (the style + requirements ride on the pending row, so
    answering it builds the plan the user asked for), else the
    roadmap builds at once, in this request, and the pending row is
    deleted. One exception: a goal with no curated template and no
    LLM configured cannot be built at all — then the pending row is
    deleted and chat asks ONE clarifying question naming the goal
    back, building nothing.
    """
    goal = pending.goal
    # The goal as typed may carry a typo ("But AI Enginer"): once
    # a template matched it (exactly or typo-tolerantly), use the
    # template's own name from here on, so the confirmation
    # question and the built reply say "AI Engineer", not the typo.
    # A vendored-only goal ("Andriod Developer") is normalised the
    # same way from its snapshot title.
    matched_key, matched_template = match_template(goal)
    vendored = None
    if matched_template is not None:
        goal = _canonical_goal_name(matched_template["title"])
    else:
        try:
            from knowledge.retrieve import find_roadmap

            vendored = find_roadmap(goal)
            if vendored is not None and vendored.get("title"):
                goal = _canonical_goal_name(vendored["title"])
        except Exception:
            vendored = None
    if goal != pending.goal:
        pending.goal = goal
        pending.save(update_fields=["goal"])
    # No template AND no vendored roadmap AND no provider: ask one
    # clarifying question instead of building the wrong roadmap.
    # A vendored goal builds fully offline, so it is NOT blocked
    # here when no provider is configured (the old guard blocked
    # it — it only knew about curated templates).
    if matched_key is None and vendored is None:
        from .llm import llm_available

        if not llm_available():
            # The pending row STAYS (awaiting="daysmins"): the
            # answer to this question is setup input, handled by
            # handle_setup_answer() — the old code deleted the row
            # here, so the user's days/minutes answer arrived with
            # no pending row and was lost as a canned GENERAL reply.
            pending.awaiting = "daysmins"
            pending.save(update_fields=["awaiting"])
            article = ("an" if goal[:1].lower() in "aeiou" else "a")
            return (f"You want {article} {goal} roadmap — "
                    "how many days, and how many minutes a day?",
                    None, None, None)
    active = _models.active_roadmap(user)
    if active is not None:
        question = _confirmation_question(active, pending.goal,
                                          pending.duration_days)
        confirmation = {"type": "roadmap", "goal": pending.goal,
                        "days": pending.duration_days,
                        "weeks": pending.weeks,
                        "question": question}
        return question, None, confirmation, None
    days = pending.duration_days
    daily_minutes = pending.daily_minutes
    style = pending.style or "custom"
    custom = pending.custom_style_description or ""
    build_mode = pending.build_mode or "customised"
    standard_key = pending.standard_key or ""
    # The other goals named in the same message, read BEFORE the
    # pending row is deleted below (the row is gone after the build).
    other_goals = list(pending.other_goals or [])
    if build_mode == "standard":
        # A standard build always uses the standard defaults.
        days = 84
        daily_minutes = 60
        style = "detailed"
        custom = ""
    from .chat_brain import compose_roadmap_brief
    import sys
    from django.conf import settings as django_settings

    brief = compose_roadmap_brief(
        user, goal, days, daily_minutes, custom_notes=custom
    )
    try:
        pending.brief = brief
        pending.save(update_fields=["brief"])
    except Exception:
        pass
    if getattr(django_settings, "ROADMAP_ASYNC_ENABLED", "pytest" not in sys.modules):
        from .deep_roadmap_pipeline import initial_deep_steps
        from roadmaps.models import RoadmapGeneration
        from roadmaps.worker import submit_generation
        from chat.models import get_default_session

        sess = get_default_session(user)
        row = RoadmapGeneration.objects.create(
            user=user,
            goal=goal,
            status=RoadmapGeneration.Status.QUEUED,
            steps=initial_deep_steps(),
            percent=0,
            params={
                "days": days,
                "daily_minutes": daily_minutes,
                "level": "",
                "language": language,
                "replace_old": True,
                "session_id": sess.id if sess else None,
                "custom_requirements": custom,
                "brief": brief,
            },
        )
        pending.delete()
        submit_generation(row.id)
        if language == "ur":
            return (
                f"میں آپ کے **{goal}** گول پر گہری ریسرچ شروع کر رہا ہوں — "
                "آپ لائیو پروگریس یہیں چیٹ میں دیکھ سکتے ہیں۔",
                None, None, None,
            )
        return (
            f"Starting deep research for your personalized **{goal}** roadmap — "
            "follow every step live right here.",
            None, None, None,
        )
    try:
        from .roadmap_engine import generate_roadmap_for_user

        roadmap = generate_roadmap_for_user(
            user, goal=goal, days=days, daily_minutes=daily_minutes,
            style=style, custom_requirements=custom,
            build_mode=build_mode, standard_key=standard_key,
            brief=brief)
    except ValueError as exc:
        pending.delete()
        return (f"I could not build your {goal} roadmap: {exc}",
                None, None, None)
    pending.delete()
    return (_built_reply_full(user, goal, days, daily_minutes, language,
                              other_goals=other_goals),
            roadmap, None, None)


def handle_setup_answer(user, pending, text, language="en"):
    """Answer one setup question (skills / minutes / daysmins).

    Receives: a User, their PendingRoadmapRequest (awaiting is
    "skills", "minutes" or "daysmins"), the chat text, the language.
    Returns: (reply, roadmap, confirmation, options).
    Skills were already merged into the Profile by run_chat before
    this runs, so "skills" only checks whether any are known now —
    a "none yet" answer moves on too. A skills answer that ALSO
    names a goal ("I know Python and want an AI engineer roadmap")
    updates the pending goal, so the plan is built for the right
    role. "minutes" saves the daily minutes (and marks them chosen)
    then finishes the setup — there is NO style question any more,
    so the build (or the replace confirmation) follows at once; a
    number the parser cannot read re-asks the minutes question
    instead of guessing. A "style" or "custom" stage can no longer
    occur (pending.awaiting is never set to either); if one ever
    arrives from an old row, it falls through to _finish_setup.
    """
    stage = pending.awaiting
    if stage == "confirm_brief":
        raw_reply = (text or "").strip()
        norm_reply = re.sub(r"[^a-z0-9&\u0600-\u06ff ]", "", raw_reply.lower()).strip()
        if norm_reply in _CONFIRM_BRIEF_NO:
            pending.delete()
            return (
                "No problem — cancelled that roadmap build. Ask anytime when you want to start fresh.",
                None, None, None,
            )
        # Immediate build on clean confirmation ("Confirm & Build", "OK", "Confirm", "Yes", "Start")
        if norm_reply in _CONFIRM_BRIEF_YES:
            pending.awaiting = ""
            pending.save(update_fields=["awaiting"])
            return _finish_setup(user, pending, language)

        # User wants to add or change requirements (or confirmed with extra notes)
        named = _extract_named_goal(raw_reply)
        if named and named.lower() != (pending.goal or "").lower():
            pending.goal = named
        days_in, mins_in = _parse_custom_requirements(raw_reply)
        if days_in is not None:
            pending.duration_days = days_in
        if mins_in is not None:
            pending.daily_minutes = mins_in
            _save_daily_minutes(user, mins_in)
        extra_note = re.sub(
            r"\b(confirm|confirmed|confirm & build|ok|okay|yes|start|go ahead|build it)\b",
            "",
            raw_reply,
            flags=re.IGNORECASE,
        ).strip(" ,.-")
        if extra_note:
            prev_desc = (pending.custom_style_description or "").strip()
            combined = f"{prev_desc}; {extra_note}".strip("; ") if prev_desc else extra_note
            pending.custom_style_description = combined[:400]
            from . import tools as _tools
            _tools.update_user_profile_from_intake(
                user.id,
                goal=pending.goal,
                daily_minutes=mins_in,
                custom_notes=extra_note,
            )
        pending.save()
        # If the user BOTH gave a tweak and said confirm/ok/start in the same message, start building right away!
        if re.search(r"\b(confirm|confirmed|ok|okay|start|go ahead|proceed)\b", raw_reply, re.IGNORECASE):
            pending.awaiting = ""
            pending.save(update_fields=["awaiting"])
            return _finish_setup(user, pending, language)
        msg, opts = _build_personalized_brief_confirmation(user, pending, language)
        return msg, None, None, opts
    if stage == "mode":
        mode = _mode_from_text(text)
        if mode is None:
            # A new goal named mid-question ("actually, backend")
            # updates the pending goal and the question is asked
            # again — the mode answer is not lost, it was never given.
            named = _extract_named_goal(text)
            if named and named != pending.goal:
                pending.goal = named
                pending.save(update_fields=["goal"])
                return (_MODE_QUESTION, None, None, list(MODE_OPTIONS))
            return (_MODE_QUESTION + " — tap Industry Standard or "
                    "Customised.", None, None, list(MODE_OPTIONS))
        pending.build_mode = mode
        if mode == "standard":
            # Standard: pick the template for the goal (the profile
            # goal, or the goal the user named) and build it as-is
            # — no skills/minutes/style questions at all. A goal
            # with no template is said plainly, and Customised is
            # offered instead; the mode question stays open.
            key, template = match_template(pending.goal)
            if template is None:
                pending.awaiting = "mode"
                pending.save(update_fields=["build_mode", "awaiting"])
                return (f"I don't have an industry-standard template "
                        f"for {pending.goal} yet — shall I build a "
                        "Customised one instead? Tap Customised to go "
                        "ahead, or name another goal.",
                        None, None, list(MODE_OPTIONS))
            # The goal as typed may carry a typo ("But AI Enginer"):
            # the template matched anyway, so use its real name
            # from here on (the built reply says "AI Engineer").
            canonical = _canonical_goal_name(template["title"])
            if canonical != pending.goal:
                pending.goal = canonical
            pending.standard_key = key
            pending.style = "detailed"
            pending.awaiting = ""
            pending.save()
            return _finish_setup(user, pending, language)
        # Customised: a fresh start — the style from an earlier ask
        # must not leak into this one. New interview builds record
        # style "custom" (the interview never asks it); the field
        # stays only for backwards compatibility.
        pending.style = "custom"
        pending.custom_style_description = ""
        if not _skills_known(user):
            pending.awaiting = "skills"
            pending.save()
            return _SKILLS_QUESTION, None, None, None
        pending.save()
        return _after_skills(user, pending, language)
    if stage == "skills":
        named = _extract_named_goal(text)
        if named:
            pending.goal = named
        lowered = (text or "").lower().strip()
        if _skills_known(user) or lowered in _NO_SKILLS:
            pending.awaiting = "custom"
            pending.save()
            return _CUSTOM_PREFS_QUESTION, None, None, None
        pending.save()
        return _SKILLS_QUESTION, None, None, None
    if stage == "custom":
        raw_pref = (text or "").strip()
        lowered_pref = raw_pref.lower().strip(".! ")
        if lowered_pref not in _NO_CUSTOM_PREFS and raw_pref:
            pending.custom_style_description = raw_pref[:400]
            days_in, mins_in = _parse_custom_requirements(raw_pref)
            if days_in is not None:
                pending.duration_days = days_in
            if mins_in is not None:
                pending.daily_minutes = mins_in
                _save_daily_minutes(user, mins_in)
            # Extract weaknesses/focus items if the user named them.
            weak_match = re.findall(
                r"(?:weak(?:ness(?:es)?)?(?:\s+in)?|struggle\s+with|focus\s+(?:on|extra\s+on))\s+([a-zA-Z0-9+#/., ]+)",
                raw_pref,
                re.IGNORECASE,
            )
            weaknesses = [
                part.strip(" .,")
                for group in weak_match
                for part in re.split(r",|\band\b", group)
                if part.strip(" .,")
            ]
            from . import tools as _tools
            _tools.update_user_profile_from_intake(
                user.id,
                goal=pending.goal,
                identified_weaknesses=weaknesses or None,
                daily_minutes=mins_in,
                custom_notes=raw_pref,
            )
        pending.save()
        return _after_skills(user, pending, language)
    if stage == "minutes":
        minutes = _parse_minutes_answer(text)
        if minutes is None:
            return (_MINUTES_QUESTION + " — just a number of minutes "
                    "is enough, for example 60.", None, None, None)
        pending.daily_minutes = minutes
        from . import tools as _tools
        _tools.update_user_profile_from_intake(
            user.id,
            goal=pending.goal,
            daily_minutes=minutes,
            custom_notes=pending.custom_style_description,
        )
        # No style question any more: setup is done, so finish —
        # the build (or the replace confirmation) follows at once.
        pending.awaiting = ""
        pending.save()
        return _finish_setup(user, pending, language)
    if stage == "daysmins":
        # The no-template + no-provider question from _finish_setup
        # ("how many days, and how many minutes a day?"). The
        # answer is setup input, not small talk: store what it
        # gives (days and/or minutes), then say plainly what is
        # still missing. Days still unknown -> ask for the days
        # only, keeping the row open. Days known -> the request is
        # answered as far as it can go (there is still no template
        # and no provider to build from), so the row is closed and
        # the user is told so — never a canned GENERAL reply.
        days, minutes = _parse_custom_requirements(text)
        if days is not None:
            pending.duration_days = days
        if minutes is not None:
            pending.daily_minutes = minutes
            _save_daily_minutes(user, minutes)
        if days is None:
            pending.save()
            if language == "ur":
                return ("ٹھیک ہے! کتنے دنوں کا روڈ میپ چاہیے؟ "
                        f"مثلاً: {pending.goal} کے لیے 60 دن۔",
                        None, None, None)
            return (f"Got it — {pending.daily_minutes} minutes a day. "
                    f"And how many days should the {pending.goal} "
                    "roadmap run for? For example: 60 days.",
                    None, None, None)
        pending.delete()
        if language == "ur":
            return (f"شکریہ — {pending.duration_days} دن اور "
                    f"{pending.daily_minutes} منٹ روزانہ نوٹ کر لیا۔ "
                    f"میں ابھی {pending.goal} کا روڈ میپ نہیں بنا سکتا: "
                    "اس کا کوئی معیاری خاکہ نہیں ہے اور کوئی AI فراہم "
                    "کنندہ سیٹ نہیں ہے۔",
                    None, None, None)
        return (f"Thanks — noted {pending.duration_days} days and "
                f"{pending.daily_minutes} minutes a day. I still "
                f"can't build a {pending.goal} roadmap yet: there is "
                "no standard template for it and no AI provider is "
                "set up, so please ask for a provider to be added, "
                "or pick a goal with a standard template.",
                None, None, None)
    # Unknown stage: treat setup as done and finish normally.
    pending.awaiting = ""
    pending.save(update_fields=["awaiting"])
    return _finish_setup(user, pending, language)


def _after_skills(user, pending, language="en"):
    """Skills are known: ask minutes, else finish the setup.

    Receives: a User + their PendingRoadmapRequest + the language.
    Returns the (reply, roadmap, confirmation, options) for the
    next setup step: the minutes question when the daily minutes
    are not known yet (SRS §3.2.13 asks for skills + time before
    building), else the setup is done — the build (or the replace
    confirmation) follows at once. There is no style step any more.
    """
    if not _daily_minutes_known(user):
        pending.awaiting = "minutes"
        pending.save(update_fields=["awaiting"])
        return _MINUTES_QUESTION, None, None, None
    pending.awaiting = ""
    pending.save(update_fields=["awaiting"])
    return _finish_setup(user, pending, language)


def _try_roadmap_edit(user, text, language="en"):
    """Apply a chat roadmap edit ("change milestone 2 title to X").

    Receives: a User + chat text + language. Returns: the reply
    string when the message is a roadmap edit, else None (not an
    edit — handle normally). SRS §3.2.5: the Supervisor Chat Agent
    passes a chat edit to the Roadmap Agent, which applies it as a
    NEW roadmap version (the old version is archived). Patterns:
    "change milestone 2 title to X", "rename milestone 2 to X",
    "change milestone 2 description to X",
    "change roadmap title to X", and (only when the message also
    says "roadmap") "change goal to X". Milestones are numbered
    from 1, in the order the Roadmap page shows them.
    """
    lowered = (text or "").lower().strip()
    active = _models.active_roadmap(user)
    if active is None:
        return None
    # All matches run on the ORIGINAL text (re.IGNORECASE), so the
    # new title keeps the user's own capitalisation.
    raw = text or ""
    # "change milestone 2 title to X" / "rename milestone 2 to X".
    match = re.search(
        r"(?:change|rename)\s+milestone\s+(\d+)\s+"
        r"(?:title\s+to|to)\s+(.+)$", raw, re.IGNORECASE)
    if match:
        position = int(match.group(1))
        new_title = match.group(2).strip().strip("\"'")
        return _apply_milestone_edit(
            user, active, position, {"title": new_title}, language,
            f"Milestone {position} is now called '{new_title}'.")
    # "change milestone 2 description to X".
    match = re.search(
        r"change\s+milestone\s+(\d+)\s+description\s+to\s+(.+)$",
        raw, re.IGNORECASE)
    if match:
        position = int(match.group(1))
        new_desc = match.group(2).strip().strip("\"'")
        return _apply_milestone_edit(
            user, active, position, {"description": new_desc}, language,
            f"Milestone {position}'s description is updated.")
    # "change roadmap title to X".
    match = re.search(r"change\s+(?:the\s+)?roadmap\s+title\s+to\s+(.+)$",
                      raw, re.IGNORECASE)
    if match:
        new_title = match.group(1).strip().strip("\"'")
        if not new_title:
            return None
        from roadmaps.versions import new_version_from

        new_version_from(user, active, title=new_title,
                         change_reason="User Request",
                         change_summary="Roadmap title changed in chat.")
        _models.log_agent(user, "roadmap", "edited",
                          "roadmap title changed in chat")
        if language == "ur":
            return f"ٹھیک ہے! روڈ میپ کا نیا عنوان '{new_title}' ہے۔"
        return f"Done — your roadmap is now called '{new_title}'."
    # "change goal to X" — only when the message says "roadmap" too,
    # so "my goal is X" (a profile update) is never stolen here.
    match = re.search(r"change\s+(?:my\s+)?goal\s+to\s+(.+)$",
                      raw, re.IGNORECASE)
    if match and "roadmap" in lowered:
        raw_goal = match.group(1).strip().strip("\"'")
        if not raw_goal:
            return None
        new_goal = _title_case_goal(raw_goal)
        from roadmaps.versions import new_version_from

        new_version_from(user, active, goal=new_goal,
                         change_reason="User Request",
                         change_summary="Goal changed in chat.")
        _models.log_agent(user, "roadmap", "edited",
                          "roadmap goal changed in chat")
        if language == "ur":
            return f"ٹھیک ہے! آپ کا نیا گول {new_goal} ہے۔"
        return f"Done — your goal is now {new_goal}."
    return None


def _apply_milestone_edit(user, roadmap, position, patch, language,
                          done_text):
    """Apply one milestone edit as a new roadmap version.

    Receives: a User, the Active roadmap, the milestone number
    (1-based, as shown on the Roadmap page), the patch dict, the
    language, and the success sentence. Returns: the reply string,
    or a plain "that milestone does not exist" message when the
    number is out of range. The edit is saved via
    roadmaps.versions.new_version_from (new version, old archived).
    """
    from roadmaps.models import Milestone

    milestones = list(Milestone.objects.filter(
        roadmap=roadmap).order_by("order", "id"))
    if position < 1 or position > len(milestones):
        if language == "ur":
            return ("اس روڈ میپ میں اتنے مائل اسٹون نہیں ہیں۔")
        return ("That milestone does not exist on your roadmap — "
                f"it has {len(milestones)} milestone(s).")
    target = milestones[position - 1]
    from roadmaps.versions import new_version_from

    new_version_from(user, roadmap,
                     milestone_overrides={target.id: patch},
                     change_reason="User Request",
                     change_summary=f"Milestone '{target.title}' "
                                    "edited in chat.")
    _models.log_agent(user, "roadmap", "edited",
                      f"milestone {position} edited in chat")
    return done_text


def _is_profile_card_request(text):
    """True when the user asks to SEE their profile/skills card.

    Receives: chat text. Returns: True for "show my profile" /
    "view my profile" / "show my skills" / "what is my readiness"
    — a show/view word with "profile"/"skills", or the word
    "readiness". A plain skills statement ("my skills are Python")
    is NOT this: it is a profile update, handled by the intake.
    """
    lowered = (text or "").lower()
    if "readiness" in lowered or "skill card" in lowered:
        return True
    if "my profile" in lowered or "my skills" in lowered:
        return any(word in lowered for word in
                   ("show", "view", "see", "display", "open", "what"))
    return False


def handle_roadmap(user, text, language="en"):
    """Handle a ROADMAP message: view, build, ask, or confirm.

    Receives: a User, chat text, language code. Returns:
    (reply, roadmap, confirmation, options) — roadmap is the built
    Roadmap row, or None when nothing was built yet; confirmation
    is None, or the replace-confirmation question; options is None,
    or the quick-reply buttons for a setup question (the mode
    question offers ["Industry Standard", "Customised"] — there is
    no style question any more, so no style options are ever sent).
    - "Show my profile": the profile card (skills, gaps, readiness).
    - A CV mention: confirm what the CV upload found first.
    - "Show me my roadmap": a short summary of the Active roadmap
      (title, days, progress), no build; or an offer to build one.
    - A chat edit ("change milestone 2 title to X"): applied by the
      Roadmap Agent as a new version, no build.
    - Goal genuinely unclear (no named goal in the text AND no
      profile goal): one short question, no build.
    - Mode not picked: ask "Industry Standard or Customised?"
      first. "standard" builds the template as-is at once;
      "customised" asks skills, then minutes, then builds.
    - Skills unknown (customised): ask what the user already knows.
    - Daily minutes unknown (customised): ask how many minutes a day.
    - An Active roadmap already exists: store the request as a
      PendingRoadmapRequest and ask the replace question ONCE — NO
      build yet. confirmation = {"type": "roadmap", "goal", "days",
      "question"} so the chat view can return it to the frontend.
      Answering "Replace old roadmap" archives the old roadmap and
      builds the new one; "Keep old" builds nothing.
    - Several goals named in one message: ONE roadmap is built,
      for the main goal (the first named); the others are noted in
      the reply, never built.
    - Otherwise: build at once, in this request, and return the
      finished roadmap with the reply.
    """
    profile = _models.get_profile(user)
    settings_row = _models.get_settings(user)

    # "Show my profile" is a card, not a build — never build one.
    if _is_profile_card_request(text):
        return profile_card_reply(user, language), None, None, None

    # Explicit "update/edit my profile" belongs to profile intake, not a roadmap build.
    lowered_msg = (text or "").lower()
    if any(p in lowered_msg for p in ("update my profile", "edit my profile", "change my profile", "update profile")):
        from .profile_intake import handle_profile
        return handle_profile(user, text, language), None, None, None

    # A CV mention: confirm what the upload found before anything
    # else — the user may be correcting it, not asking for a plan.
    if _is_cv_mention(text):
        return cv_confirmation_reply(user, language), None, None, None

    # "Show me my roadmap" is a view, not a build — never build one.
    if _is_view_request(text):
        from .chat_brain import format_roadmap_brief

        return format_roadmap_brief(user, language), None, None, None

    # A chat edit of the existing roadmap ("change milestone 2 title
    # to X"): the Roadmap Agent applies it as a new version — never
    # a new build. Checked before the parse step, so an edit is
    # never mistaken for a build request.
    edit_reply = _try_roadmap_edit(user, text, language)
    if edit_reply is not None:
        return edit_reply, None, None, None

    request = parse_roadmap_request(text, profile)

    # Goal genuinely unclear: ask one short question, start nothing.
    if not _has_named_goal(text, profile):
        return _UNCLEAR_GOAL_QUESTION, None, None, None

    # Understand the ask FIRST (Task 1): what the user wants, the
    # main goal (first named, when several are named), the other
    # goals (noted, never built), and whether a roadmap already
    # exists. The main goal here wins over the plain parse above:
    # "data analyst and frontend" builds Data Analyst, not
    # whichever template the parse happened to check first.
    understood = understand_roadmap_request(user, text, profile)
    request["goal"] = understood["goal"]
    other_goals = understood["other_goals"]

    # Direct personalized roadmap brief confirmation:
    # Skip asking "Industry Standard or Customised?" — instead prepare the
    # personalized summary from the user's query + profile + daily study pace,
    # let the user tweak or add requirements if needed, and start building on confirm/ok.
    days_in, mins_in = _parse_custom_requirements(text)
    if days_in is not None:
        request["days"] = days_in
    daily_mins = mins_in if mins_in is not None else settings_row.daily_minutes
    if mins_in is not None:
        _save_daily_minutes(user, mins_in)
    Pending = _models.model("roadmaps", "PendingRoadmapRequest")
    pending, _ = Pending.objects.update_or_create(
        user=user,
        defaults={"goal": request["goal"],
                  "duration_days": request["days"],
                  "daily_minutes": daily_mins,
                  "other_goals": other_goals},
    )
    pending.build_mode = "customised"
    pending.standard_key = ""
    pending.style = "custom"
    # Keep concise user request notes if they added specific focus requirements beyond the goal phrase
    lowered_clean = (text or "").strip()
    pending.custom_style_description = lowered_clean[:400] if len(lowered_clean.split()) > 6 else ""
    pending.awaiting = "confirm_brief"
    pending.save(update_fields=["build_mode", "standard_key", "style",
                                "custom_style_description", "awaiting"])
    brief_reply, brief_opts = _build_personalized_brief_confirmation(user, pending, language)
    return brief_reply, None, None, brief_opts


def convert_external_to_roadmap(user, text, language="en"):
    """Convert a pasted URL, YouTube video link, YouTube playlist, or outline text into a Hunar roadmap.

    1. Extracts any URLs:
       - YouTube playlists extract ordered video lessons via `fetch_youtube_playlist_items`.
       - Single YouTube videos pull full transcripts (`max_chars=5000`).
       - Web links pull page text via `knowledge.live_fetch._fetch_text`.
    2. Parses structured outline text via `roadmaps.upload.parse_uploaded_text`,
       or uses the LLM (when available) to normalize raw video/playlist/page text
       into Hunar's Phases -> Modules -> Atomic Topics structure.
    3. Auto-fills missing A-to-Z sequenced topics & top 3 recent YouTube videos per
       module so converted custom roadmaps are immediately complete.
    """
    from .chat_brain import extract_urls
    from knowledge.tavily import (
        extract_youtube_id,
        extract_youtube_playlist_id,
        fetch_youtube_playlist_items,
        fetch_youtube_transcript,
        get_tavily_api_key,
        research_module_unique_topics,
        select_best_module_video,
        sequence_module_topics,
    )

    raw = (text or "").strip()
    urls = extract_urls(raw)
    keep_old = any(
        w in raw.lower()
        for w in ("separate", "parallel", "alongside", "additional", "keep my")
    )
    extracted_source = ""
    source_url = urls[0] if urls else ""
    playlist_items = []
    is_youtube = bool(source_url and ("youtube.com" in source_url or "youtu.be" in source_url))

    if source_url:
        if is_youtube and extract_youtube_playlist_id(source_url):
            try:
                playlist_items = fetch_youtube_playlist_items(source_url, max_items=18)
                if playlist_items:
                    extracted_source = "\n".join(
                        f"- {p['title']} ({p['url']})" for p in playlist_items
                    )
            except Exception:
                playlist_items = []
        if is_youtube and not extracted_source:
            try:
                extracted_source = fetch_youtube_transcript(source_url, max_chars=5000)
            except Exception:
                extracted_source = ""
        elif not is_youtube:
            try:
                from knowledge.live_fetch import _fetch_text, _strip_html

                page = _fetch_text(source_url)
                extracted_source = _strip_html(page)[:4500] if page else ""
            except Exception:
                extracted_source = ""

    plan = None
    profile = _models.get_profile(user)
    goal_hint = _extract_named_goal(raw) or (profile.goal or "Custom Learning Path")

    # 1) Try direct structured outline parsing first when user pasted headings/bullets
    from roadmaps.upload import parse_uploaded_text

    if not urls:
        try:
            plan = parse_uploaded_text(raw, goal=goal_hint)
        except ValueError:
            plan = None

    # 1b) If YouTube playlist items were extracted directly without needing LLM grouping
    if plan is None and playlist_items:
        outline_lines = [f"# Phase 1: {goal_hint} Course Playlist — {max(7, len(playlist_items) * 2)} days"]
        for p_item in playlist_items[:15]:
            clean_ep = re.sub(r"[\r\n]+", " ", p_item["title"]).strip()[:110]
            outline_lines.append(f"- {clean_ep} (90 min)")
        try:
            plan = parse_uploaded_text("\n".join(outline_lines), goal=goal_hint)
            if plan and plan.get("milestones"):
                ep_by_idx = playlist_items[:15]
                for idx, item in enumerate(plan["milestones"][0].get("items") or []):
                    if idx < len(ep_by_idx):
                        item["video_url"] = ep_by_idx[idx]["url"]
                        item["video_title"] = ep_by_idx[idx]["title"]
        except ValueError:
            plan = None

    # 2) If URL/transcript or unstructured text, ask LLM (if configured) to convert
    if plan is None:
        source_material = extracted_source or raw
        try:
            from .llm import ask_llm_with_source, llm_available

            if llm_available():
                sys_prompt = (
                    "Convert the user's roadmap/video/playlist/article into a clean Hunar outline.\n"
                    "Output ONLY markdown headings ('# Phase Name — N days') with atomic single-skill module "
                    "lines ('- Module Name (120 min)') underneath. Create 2-5 progressive phases, each with 2-5 atomic modules."
                )
                llm_outline, _p, _m, _l = ask_llm_with_source(
                    f"Goal hint: {goal_hint}\nSource URL: {source_url or 'none'}\n\n"
                    f"Content:\n{source_material[:4200]}",
                    system=sys_prompt,
                    role="reasoning",
                    temperature=0.3,
                )
                if llm_outline:
                    plan = parse_uploaded_text(llm_outline, goal=goal_hint)
        except Exception:
            plan = None

    # 3) Deterministic offline fallback so URL/text conversion never fails silently
    if plan is None:
        clean_lines = [
            ln.strip(" -*•\t") for ln in raw.splitlines()
            if ln.strip() and not ln.strip().startswith("http")
        ]
        topics = [ln[:100] for ln in clean_lines if len(ln) > 3][:8]
        if not topics:
            topics = [
                f"{goal_hint} Core Concepts",
                f"{goal_hint} Workflows & Patterns",
                f"{goal_hint} Project Practice",
                f"{goal_hint} Testing & Readiness",
            ]
        outline_lines = [f"# Phase 1: {goal_hint} Foundations — 14 days"]
        for t in topics:
            outline_lines.append(f"- {t} (90 min)")
        plan = parse_uploaded_text("\n".join(outline_lines), goal=goal_hint)

    # Auto-research & fill missing A-to-Z sequenced topics and video links for every module
    from datetime import date as _date, timedelta as _td
    from .roadmap_engine import _ensure_detailed_subtopics

    plan = _ensure_detailed_subtopics(plan, goal_hint, allow_llm=False)
    has_tavily = bool(get_tavily_api_key())
    cursor = _date.today()
    for m in plan.get("milestones") or []:
        span = max(1, int(m.get("duration_days") or 7))
        m["start_date"] = cursor
        m["end_date"] = cursor + _td(days=span - 1)
        for item in m.get("items") or []:
            mod_title = (item.get("title") or goal_hint).strip()
            existing_subs = list(item.get("subtopics") or [])
            if len(existing_subs) < 4:
                tr = research_module_unique_topics(
                    goal_hint, mod_title, existing_topics=existing_subs, allow_llm=False
                )
                existing_subs = tr.get("topics") or existing_subs
                if tr.get("docs"):
                    other_r = list(item.get("resources") or [])
                    for d in tr["docs"]:
                        if d.get("url") and not any(isinstance(r, dict) and r.get("url") == d["url"] for r in other_r):
                            other_r.append(d)
                    item["resources"] = other_r[:4]
            sequenced = sequence_module_topics(mod_title, existing_subs, goal_text=goal_hint, allow_llm=False)
            item["subtopics"] = [s["title"] for s in sequenced][:12]

            if not item.get("video_url"):
                if source_url and is_youtube and extract_youtube_id(source_url):
                    item["video_url"] = source_url
                    item["video_title"] = item.get("video_title") or f"{mod_title} — Video Tutorial"
                elif has_tavily:
                    best = select_best_module_video(
                        goal_hint, mod_title, target_topics=item["subtopics"], allow_llm=False
                    )
                    if best:
                        item["video_url"] = best["url"]
                        item["video_title"] = best["title"]
                        item["recommended_videos"] = list(best.get("recommended_videos") or [])[:3]
        cursor = m["end_date"] + _td(days=1)

    plan["source"] = "Uploaded"
    extras = {
        "converted_from": source_url or "pasted_text",
        "goal_video": {"title": f"{goal_hint} Source Video", "url": source_url} if is_youtube else None,
        "transcript_used": bool(is_youtube and extracted_source),
    }
    from . import tools

    roadmap = tools.save_roadmap(
        user.id,
        plan,
        change_reason="Converted from external resource",
        change_summary=f"Converted into Hunar roadmap from {source_url or 'pasted text'}.",
        keep_old=keep_old,
        extras=extras,
    )
    from tasks.services import assign_tasks

    assign_tasks(user, days_ahead=7)
    if language == "ur":
        reply = f"آپ کے دیے گئے مواد کو ہنر روڈ میپ (**{roadmap.title}**) میں تبدیل کر دیا گیا ہے۔"
    else:
        reply = (
            f"Done — I converted that resource into your Hunar roadmap: "
            f"**{roadmap.title}** ({roadmap.total_days} days)."
        )
    return reply, roadmap

