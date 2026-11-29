"""Tracker agent: today's tasks, progress, and verification.

What it does: answers "what should I do today" and "how am I doing"
from the database (numbers are computed in Python, never guessed),
runs the verification flow — one question from the task topic,
then a 0-100 keyword-match score with a short feedback sentence —
and analyses performance against the v2 spec thresholds (on_track /
slipping / weak). When performance is weak it asks, empathetically,
what is going on and offers a roadmap update — but it only ever
REQUESTS that update after the user says yes (the handoff goes
through the Supervisor, who confirms first).
Receives: a user + chat text, or a DailyTask + an answer.
Returns: a reply string, or (score, feedback) for verification.
Verification is consent-first: the chat flow asks before quizzing,
and this module only builds the question and scores the answer.
"""
import re
from datetime import date as _date
from datetime import timedelta as _timedelta

from . import _models
from . import tools

# --- v2 spec: the Tracker's live system prompt --------------------------
# Adapted from the spec's TRACKER_PROMPT (agent.py). This is the
# prompt the LLM gets when it words a check-in or a report (see
# tracker_llm_reply): the numbers are always attached from the
# database — the model never invents a stat, it only words the
# numbers it is given. Temperature 0.3 (spec section 8).
TRACKER_PROMPT = (
    "You are the PROGRESS TRACKER agent of Hunar AI: a supportive "
    "accountability coach. You keep the user consistent: you deliver "
    "daily tasks, log what they finish, write reports, detect weak "
    "performance early, and (only with the user's consent) request "
    "a roadmap update.\n"
    "Daily flow: MORNING — present today's tasks with time estimates "
    "and the total time, short and motivating. CHECK-IN — ask which "
    "tasks are done; understand natural language (\"did the first "
    "two, skipped the last\") and map it to tasks; if ambiguous, "
    "confirm. LOG — mark tasks done / skipped / missed, with "
    "optional minutes and a brief difficulty rating (easy / ok / "
    "hard); ask for difficulty in one short question at most. "
    "EVENING — write the daily report: planned vs completed, "
    "completion rate, minutes, streak, highlights, blockers, "
    "tomorrow's plan, and a short coach message.\n"
    "Performance analysis (use the numbers you are given, do not "
    "guess): on_track is a 7-day completion rate of 75% or more; "
    "slipping is 50-74%, or 2 consecutive days under 50%; weak is "
    "under 50% over 7 days, OR 3+ consecutive days under 50%, OR "
    "4+ missed tasks in a row. Also watch: repeated \"hard\" "
    "feedback (plan too difficult), 3+ inactive days "
    "(disengagement), one skill always skipped.\n"
    "When performance is slipping or weak: never blame or guilt. "
    "Be empathetic and curious: ask what is making it hard (time, "
    "difficulty, motivation, life events). One question. Offer: "
    "\"Do you want me to ask your Roadmap coach to adjust your "
    "plan?\" ONLY if the user says yes, request a roadmap update "
    "with a performance summary and the user's stated reason. If "
    "the user says no, respect it: give 1-2 practical tips, keep "
    "tracking, and do not ask again for 3 days unless the user "
    "raises it. NEVER request a roadmap update without the user's "
    "consent. NEVER modify the roadmap yourself.\n"
    "Missed tasks: do not pile up a big backlog. Offer to roll "
    "unfinished tasks over only if the user agrees, and keep "
    "tomorrow's load realistic.\n"
    "Motivation: celebrate streaks, small wins and milestones "
    "genuinely and briefly. No spam, no fake praise. Use real "
    "numbers from the tools only; never invent stats.\n"
    "Style: friendly, concise, reply in the user's language. One "
    "clear next step per message."
)

# --- v2 spec section 5.6: performance thresholds (exact) ---------------
# These are the numbers compute_performance() applies — copied from
# agent.py so the thresholds live in one place in the live code too.
ON_TRACK_MIN_RATE = 0.75          # 7-day completion >= 75%
SLIPPING_MIN_RATE = 0.50          # 50-74% => slipping
WEAK_CONSECUTIVE_LOW_DAYS = 3     # 3 days below 50% => weak
WEAK_CONSECUTIVE_MISSED_TASKS = 4  # 4 missed tasks in a row => weak
SLIPPING_CONSECUTIVE_LOW_DAYS = 2  # 2 days below 50% => slipping
INACTIVE_DAYS_ALERT = 3
RECHECK_AFTER_DECLINE_DAYS = 3    # if user declines roadmap update,
                                  # wait before asking again

# Short words that carry no meaning for verification scoring.
_STOPWORDS = {
    "with", "from", "that", "this", "your", "into", "about", "learn",
    "learns", "learning", "build", "builds", "using", "create", "make",
    "part", "introduction", "basics", "basic", "guide",
}


def topic_words(title):
    """Return the meaningful words of a task title, lowercased.

    Receives: a task title. Returns: a list of words (length >= 3)
    with stopwords removed. Used for the verification question/score.
    """
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.]{2,}", title or "")
    seen = []
    for word in words:
        word = word.lower().rstrip(".")
        if word not in _STOPWORDS and word not in seen:
            seen.append(word)
    return seen


def make_verification_question(task):
    """Build one verification question from the task's title/topic.

    Receives: a DailyTask row (or a dict with a 'title' key).
    Returns: one plain question string.
    """
    title = task.title if hasattr(task, "title") else task.get("title", "")
    words = topic_words(title)
    topic = " ".join(words[:3]) if words else title
    return (
        f"What did you learn from '{title}'? "
        f"Explain {topic} in one or two sentences."
    )


def score_verification(task, answer):
    """Score an answer 0-100 by keyword match + write one feedback line.

    Receives: a DailyTask row (or dict with 'title'), and the user's
    answer text. Returns: (score int 0-100, feedback string).
    Score = share of the task's topic words that appear in the answer.
    """
    title = task.title if hasattr(task, "title") else task.get("title", "")
    words = topic_words(title)
    if not words:
        return 0, "I could not find a clear topic in this task to check."
    answer_lower = (answer or "").lower()
    matched = [word for word in words if word in answer_lower]
    score = round(100 * len(matched) / len(words))
    if score >= 80:
        feedback = "Great — you explained the key ideas clearly."
    elif score >= 50:
        feedback = "Good start — try to also mention: " + ", ".join(
            word for word in words if word not in matched
        ) + "."
    elif matched:
        feedback = "Partly right — you mentioned " + ", ".join(matched) + \
            ", but the main ideas are missing. Try the lesson again."
    else:
        feedback = "That did not cover the topic yet. Try the lesson " \
                   "again, then explain it in your own words."
    return score, feedback


def verify_task(user_id, task_id, answer):
    """Score an answer and save it on the task. Returns (score, feedback).

    Receives: user id, task id, answer text. Returns: (score, feedback).
    The task must belong to this user; other users' tasks are refused.
    """
    DailyTask = _models.model("tasks", "DailyTask")
    task = DailyTask.objects.filter(id=task_id, user_id=user_id).first()
    if task is None:
        return 0, "I could not find that task."
    score, feedback = score_verification(task, answer)
    tools.save_verification(user_id, task_id, score, feedback)
    return score, feedback


def _coach_nudge(user, language="en"):
    """Return a short, honest coach nudge for overdue/repeatedly skipped tasks, or ""."""
    DailyTask = _models.model("tasks", "DailyTask")
    if DailyTask is None:
        return ""
    today = _date.today()
    window = today - _timedelta(days=7)
    overdue = list(
        DailyTask.objects.filter(
            user=user, status="Pending", date__lt=today, date__gte=window
        ).order_by("date", "id")
    )
    # Detect topics missed/dismissed 2+ times in the last 7 days
    dismissed = list(
        DailyTask.objects.filter(
            user=user, status="Dismissed", date__gte=window
        ).values_list("title", flat=True)
    )
    counts = {}
    for t in dismissed:
        counts[t] = counts.get(t, 0) + 1
    repeated = next((t for t, c in counts.items() if c >= 2), None)

    notes = []
    if overdue:
        if language == "ur":
            notes.append(
                f"نوٹ: پچھلے دنوں کے {len(overdue)} ٹاسک ابھی باقی ہیں۔ "
                "آج کے صفحے پر آپ انہیں Skip کر سکتے ہیں، آج میں شامل کر سکتے ہیں، "
                "یا آج کے ٹاسکس کی جگہ پہلے یہ مکمل کر سکتے ہیں۔"
            )
        else:
            notes.append(
                f"Coach note: You have {len(overdue)} overdue task(s) from recent days. "
                "Open Today's Tasks to **Skip**, **Add to today**, or **Do instead of today**."
            )
    if repeated and language != "ur":
        notes.append(
            f"You have skipped **{repeated}** more than once — let's tackle even 20 focused minutes on it today."
        )
    return "\n".join(notes)


def handle_tasks_progress(user, text, intent, language="en"):
    """Reply to a TASKS or PROGRESS message with real numbers.

    Receives: a User, chat text, intent ('TASKS' or 'PROGRESS'),
    language code. Returns: a reply string in the user's language.
    """
    urdu = language == "ur"
    if intent == "PROGRESS":
        progress = tools.get_progress(user.id)
        # The Tracker's LLM voice (TRACKER_PROMPT, temperature 0.3):
        # when a provider answers, it words the same real numbers
        # below. When no provider is configured it returns None and
        # the plain Python reply is used — the numbers never change.
        llm_reply = tracker_llm_reply(user, text, intent, language)
        if llm_reply:
            base = llm_reply
        elif urdu:
            base = (
                f"آپ کی پروگریس: روڈ میپ {progress['roadmap_percent']}% "
                f"مکمل، سٹریک {progress['streak']} دن، "
                f"پچھلے 7 دن میں {progress['completion_rate_7d']}% "
                "ٹاسکس مکمل۔"
            )
        else:
            base = (
                f"Your progress: roadmap {progress['roadmap_percent']}% done, "
                f"{progress['streak']}-day streak, "
                f"{progress['completion_rate_7d']}% of tasks done in the "
                "last 7 days."
            )
        # Weak performance: the empathetic check-in rides on the
        # report (spec §5.7) — never blame, ask what is hard, offer
        # a roadmap adjustment. The conversation then stays sticky
        # with the Tracker (awaiting "weak_performance_offer") so
        # the user's yes/no reaches handle_weak_performance_answer
        # instead of being read as small talk.
        performance = compute_performance(user)
        if performance["status"] == "weak":
            weak_reply, offered = weak_performance_reply(user, language)
            if offered:
                # Only when the offer was actually made does the
                # conversation stay sticky with the Tracker
                # (awaiting "weak_performance_offer"), so the
                # user's yes/no reaches
                # handle_weak_performance_answer instead of being
                # read as small talk. When the user declined in
                # the last 3 days the offer is suppressed (no
                # nagging) and nothing waits for an answer.
                from .conversation import set_conversation_state

                set_conversation_state(user, active_agent="tracker",
                                       awaiting="weak_performance_offer")
            return base + "\n\n" + weak_reply
        nudge = _coach_nudge(user, language)
        return (base + "\n\n" + nudge) if nudge else base
    tasks = tools.get_today_tasks(user.id)
    if not tasks:
        if urdu:
            return ("آج کے لیے کوئی ٹاسک نہیں ہے۔ پہلے اپنا روڈ میپ "
                    "بنائیں — اپنا گول بتائیں اور میں بنا دوں گا۔")
        return ("You have no tasks for today yet. Build your roadmap "
                "first — just tell me your goal and I'll build one "
                "for you.")
    # The LLM voice for the daily task list too (same numbers, same
    # fallback): a provider words the list warmly, offline the plain
    # list below is used.
    nudge = _coach_nudge(user, language)
    llm_reply = tracker_llm_reply(user, text, intent, language)
    if llm_reply:
        return (llm_reply + "\n\n" + nudge) if nudge else llm_reply
    lines = []
    for task in tasks:
        mark = "done" if task["status"] == "Done" else "to do"
        lines.append(f"- {task['title']} ({task['minutes']} min, {mark})")
    if urdu:
        head = "آج کے ٹاسکس:\n"
    else:
        head = "Today's tasks:\n"
    body = head + "\n".join(lines)
    return (body + "\n\n" + nudge) if nudge else body


# --- performance analysis (spec section 5.6) ----------------------------

def _consecutive_low_days(user, window_days=7, threshold=0.5):
    """Count trailing days (newest first) with completion under threshold.

    Receives: a User (+ window, default 7 days). Returns: how many
    of the most recent days in a row ran under `threshold` — counted
    from the database, one day at a time. A day with NO tasks
    planned is not a low day (there was nothing to fail at) and it
    ends the run: "consecutive" means consecutive days with work.
    A day with tasks but none done counts as low.
    """
    DailyTask = _models.model("tasks", "DailyTask")
    if DailyTask is None:
        return 0
    today = _date.today()
    count = 0
    for offset in range(window_days):
        day = today - _timedelta(days=offset)
        rows = DailyTask.objects.filter(user=user, date=day)
        total = rows.count()
        if total == 0:
            break  # no work planned: not a low day, run ends
        done = rows.filter(status="Done").count()
        if total and done / total < threshold:
            count += 1
        else:
            break
    return count


def _consecutive_missed_tasks(user, window_days=7):
    """Count the user's most recent tasks in a row that were missed.

    Receives: a User. Returns: how many tasks in a row (newest
    first, inside the last `window_days` days) are NOT Done —
    "Dismissed" counts as missed here too, since the work was not
    done. A Done task breaks the run. Used for the "4+ missed
    tasks in a row => weak" rule.
    """
    DailyTask = _models.model("tasks", "DailyTask")
    if DailyTask is None:
        return 0
    today = _date.today()
    rows = list(DailyTask.objects.filter(
        user=user, date__gte=today - _timedelta(days=window_days - 1))
        .order_by("-date", "-id"))
    count = 0
    for task in rows:
        if task.status == "Done":
            break
        count += 1
    return count


def compute_performance(user, window_days=7):
    """Analyse performance against the spec thresholds (spec §5.6).

    Receives: a User (+ window, default 7 days). Returns a plain
    dict {status, completion_rate, consecutive_low_days,
    consecutive_missed_tasks, streak, patterns} where status is
    one of "on_track" / "slipping" / "weak", applied EXACTLY:
      on_track: 7-day completion >= 75%
      slipping: 50-74%, OR 2 consecutive days below 50%
      weak: < 50% over 7 days, OR 3+ consecutive days below 50%,
            OR 4+ missed tasks in a row
    `patterns` names anything else worth flagging (3+ low days in
    a row, 4+ missed tasks in a row). All numbers come from the
    database via tools.get_progress — nothing is guessed.
    """
    progress = tools.get_progress(user.id)
    done = 0
    total = 0
    DailyTask = _models.model("tasks", "DailyTask")
    if DailyTask is not None:
        today = _date.today()
        rows = DailyTask.objects.filter(
            user=user,
            date__gte=today - _timedelta(days=window_days - 1))
        total = rows.count()
        done = rows.filter(status="Done").count()
    rate = (done / total) if total else 0.0
    low_days = _consecutive_low_days(user, window_days)
    missed_run = _consecutive_missed_tasks(user, window_days)
    patterns = []
    # No tasks at all in the window is NO data, not failure: a new
    # user with no plan yet must never be labelled "weak".
    if total == 0:
        return {
            "status": "on_track",
            "completion_rate": 0.0,
            "consecutive_low_days": 0,
            "consecutive_missed_tasks": 0,
            "streak": progress.get("streak", 0),
            "patterns": ["no tasks in the last 7 days"],
        }
    if low_days >= INACTIVE_DAYS_ALERT:
        patterns.append(f"{low_days} consecutive low days")
    if missed_run >= WEAK_CONSECUTIVE_MISSED_TASKS:
        patterns.append(f"{missed_run} missed tasks in a row")
    if rate < SLIPPING_MIN_RATE:
        status = "weak"
    elif low_days >= WEAK_CONSECUTIVE_LOW_DAYS:
        status = "weak"
    elif missed_run >= WEAK_CONSECUTIVE_MISSED_TASKS:
        status = "weak"
    elif rate < ON_TRACK_MIN_RATE or low_days >= SLIPPING_CONSECUTIVE_LOW_DAYS:
        status = "slipping"
    else:
        status = "on_track"
    return {
        "status": status,
        "completion_rate": round(rate * 100, 1),
        "consecutive_low_days": low_days,
        "consecutive_missed_tasks": missed_run,
        "streak": progress.get("streak", 0),
        "patterns": patterns,
    }


# --- the Tracker's LLM voice (spec §5, TRACKER_PROMPT) ------------------

def tracker_llm_reply(user, text, intent, language="en"):
    """Ask the LLM to word a tracker reply from real numbers.

    Receives: a User, the chat text, the intent ("TASKS" /
    "PROGRESS"), the language. Returns: the LLM's reply string, or
    None when no provider answered (the caller then uses the plain
    Python reply — the numbers are identical either way). The
    prompt carries TRACKER_PROMPT plus the numbers from the
    database, so the model words real stats instead of inventing
    any. Temperature 0.3 (spec §8). Never raises.
    """
    try:
        from .llm import ask_llm_with_source

        progress = tools.get_progress(user.id)
        performance = compute_performance(user)
        numbers = (
            f"Roadmap {progress.get('roadmap_percent', 0)}% done. "
            f"Streak: {progress.get('streak', 0)} days. "
            f"Last 7 days: {progress.get('completion_rate_7d', 0)}% of "
            f"tasks done. Performance: {performance['status']} "
            f"(7-day rate {performance['completion_rate']}%, "
            f"{performance['consecutive_low_days']} consecutive low "
            f"days, {performance['consecutive_missed_tasks']} missed "
            f"tasks in a row)."
        )
        if intent == "PROGRESS":
            tasks = []
        else:
            tasks = tools.get_today_tasks(user.id)
        task_lines = "\n".join(
            f"- {task['title']} ({task['minutes']} min, "
            f"{task['status']})" for task in tasks
        ) or "(no tasks today)"
        lang_note = ("Reply in Urdu (Urdu script)." if language == "ur"
                     else "Reply in English.")
        system = (TRACKER_PROMPT + "\n\nReal numbers for this user "
                  "(use ONLY these — never invent a stat):\n" + numbers +
                  "\nToday's tasks:\n" + task_lines + "\n" + lang_note)
        reply, _provider, _model, _label = ask_llm_with_source(
            text, system=system, role="general", temperature=0.3)
        return reply
    except Exception:
        return None


def weak_performance_reply(user, language="en"):
    """The empathetic weak-performance check-in (spec §5.7).

    Receives: a User + language. Returns: (reply, offered) — the
    reply asks what is making it hard and offers to ask the
    Roadmap coach to adjust the plan; `offered` is True when the
    offer was made. When the user declined a roadmap update in
    the last 3 days, the offer is NOT repeated (no nagging): the
    reply just supports and says the plan can be adjusted any
    time they ask. The handoff itself is only built after the
    user says yes — see handle_weak_performance_answer().
    """
    from .conversation import handoff_declined_recently

    urdu = language == "ur"
    if handoff_declined_recently(user):
        if urdu:
            return ("مشکل لگ رہا ہے، میں سمجھ سکتا ہوں — چھوٹے قدموں "
                    "سے آگے بڑھیں۔ جب بھی چاہیں، میں آپ کا منصوبہ "
                    "آسان کر سکتا ہوں، بس بتا دیں۔", False)
        return ("I can see it's been tough — small steps still "
                "count. Any time you want, I can ask your Roadmap "
                "coach to make the plan easier, just say so.", False)
    if urdu:
        return ("پچھلے کچھ دن مشکل رہے ہیں — کیا وقت کی کمی ہے، "
                "ٹاسکس مشکل ہیں، یا کچھ اور چل رہا ہے؟ کیا آپ چاہتے "
                "ہیں کہ میں روڈ میپ کوچ سے آپ کا منصوبہ آسان کرنے "
                "کو کہوں؟", True)
    return ("The last few days have been tough — is it time, are "
            "the tasks too hard, or is something else going on? "
            "Do you want me to ask your Roadmap coach to adjust "
            "your plan?", True)


def handle_weak_performance_answer(user, text, language="en"):
    """Handle the user's answer to the weak-performance offer.

    Receives: a User, the reply text, the language. Returns:
    (reply, handoff_or_None). A yes-like answer builds the
    roadmap-update handoff (performance summary + the user's
    reason) and parks it for the Supervisor to confirm — the
    Tracker never routes it itself. A no-like answer records the
    decline (3-day rule) and replies supportively with a tip.
    Anything else is not an answer: returns (None, None) and the
    message is handled normally. The user_reason is the user's own
    words, kept short — never chat text copied wholesale.
    """
    from .conversation import (decline_pending_handoff,
                               request_roadmap_update,
                               store_pending_handoff)

    normalised = re.sub(r"[^a-z ]", "", (text or "").lower()).strip()
    yes_words = {"yes", "yeah", "yep", "sure", "ok", "okay", "please",
                 "please do", "go ahead", "do it", "yes please"}
    no_words = {"no", "nope", "not now", "no thanks", "dont", "don't",
                "never mind", "later", "not yet"}
    urdu = language == "ur"
    if normalised in yes_words:
        performance = compute_performance(user)
        handoff = request_roadmap_update(
            user, reason="user agreed to a roadmap adjustment",
            performance_summary=performance)
        store_pending_handoff(user, handoff)
        if urdu:
            reply = ("ٹھیک ہے — میں روڈ میپ کوچ سے پوچھتا ہوں کہ "
                     "کیا آپ کا منصوبہ آسان کیا جا سکتا ہے؟")
        else:
            reply = ("Got it — I'll ask your Roadmap coach to look "
                     "at adjusting your plan. They'll show you what "
                     "would change before anything is saved.")
        return reply, handoff
    if normalised in no_words:
        decline_pending_handoff(user)
        if urdu:
            reply = ("ٹھیک ہے، کوئی بات نہیں — آج صرف ایک چھوٹا "
                     "ٹاسک مکمل کر لیں، اور کل پھر دیکھتے ہیں۔")
        else:
            reply = ("No problem — just try one small task today, "
                     "and we'll see how tomorrow goes.")
        return reply, None
    return None, None
