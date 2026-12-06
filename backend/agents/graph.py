"""Chat graph: a real LangGraph StateGraph (SRS §3.1, §3.3.1).

What it does: run_chat(user, text, session=None) routes one message through the
nodes supervisor -> roadmap / tracker -> respond, then
returns {reply, intent, roadmap}. The graph is a LangGraph
StateGraph with the same node names the contract always used, and
its memory is a LangGraph checkpointer: Postgres (the LangGraph
Postgres checkpointer tables) when DATABASE_URL is a Postgres URL,
else a SQLite checkpointer, so the demo still runs with no key and
no Postgres. When LangGraph is not installed, or the checkpointer
cannot be reached, chat falls back to the same nodes run as plain
functions in the same order — the reply never depends on the
graph library being there. The SmartLocal offline engine still
answers when no LLM key is set (never crash).
Receives: a User object + chat text. Returns: a dict {reply, intent,
roadmap (the built roadmap's JSON, or None when nothing was built),
answered_by ({"provider", "model", "label"} when
the LLM answered a general message, else None), confirmation (None,
or the replace-or-keep question when a build needs the user's
choice first)}. Roadmap builds run synchronously (23 Nov 2026):
the reply comes back WITH the finished roadmap, never with a
job to poll.
(agent='supervisor', event_type='route', detail=intent) — never the
chat text itself. Language: Urdu script in the message -> simple Urdu
reply, else English.

v2 3-agent shape (24 Nov 2026): there are three agents, not four.
The old Portfolio agent is gone — its job (profile onboarding:
extract fields from chat, ask the next missing question) now
belongs to the ROADMAP agent (see agents/profile_intake.py, called
from node_roadmap). The Supervisor routes with the spec intent set
(supervisor.spec_intent / decide_route): sticky routing keeps a
specialist mid-conversation, the onboarding gate sends a user with
no goal and no roadmap to the Roadmap agent first, and handoffs
(Tracker -> Roadmap update) only run after the user confirms
(see agents/conversation.py).
"""
import re

# LangGraph is a real dependency now (backend/requirements.txt). If
# it is missing, the graph below is skipped and run_chat uses the
# plain-function route instead — chat must never break over it.
try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from typing_extensions import TypedDict

    _LANGGRAPH_OK = True
except Exception:  # noqa: BLE001 - langgraph not installed
    _LANGGRAPH_OK = False


from . import _models
from . import tools
# Profile onboarding (extract fields, merge, ask what's missing)
# used to be the Portfolio agent's job. The Portfolio agent is
# removed (v2 spec): the Roadmap agent owns profile building now,
# so these helpers live in profile_intake.py and the roadmap node
# calls them (see node_roadmap).
from .profile_intake import extract_profile_fields, handle_profile, merge_profile
from .roadmap import (
    _extract_named_goal,
    _mode_from_text,
    _parse_minutes_answer,
    get_pending_request,
    handle_roadmap,
    handle_setup_answer,
    resolve_pending_request,
)
from .supervisor import (
    INTENT_GENERAL,
    INTENT_PROFILE,
    INTENT_PROGRESS,
    INTENT_ROADMAP,
    INTENT_SETTINGS,
    INTENT_TASKS,
    INTENT_UNCLEAR,
    ROADMAP_INTENTS,
    SUPERVISOR_PROMPT,
    TRACKER_INTENTS,
    Supervisor,
    classify_intent,
    classify_intent_llm,
    decide_route,
    detect_language,
    is_obvious_general_chat,
    is_role_topic_question,
    is_topic_tutor_question,
    spec_intent,
)
from .tracker import handle_tasks_progress

_SUPERVISOR = Supervisor()

_GENERAL_EN = (
    "I can help with your learning plan. Ask me for a roadmap, "
    "today's tasks, your progress, or to update your profile. "
    "For example: 'what should I do today?'"
)
_GENERAL_UR = (
    "میں آپ کی لرننگ میں مدد کر سکتا ہوں۔ مجھ سے روڈ میپ بنوائیں، "
    "آج کے ٹاسکس پوچھیں، یا اپنی پروگریس دیکھیں۔ "
    "مثلاً: 'آج مجھے کیا کرنا ہے؟'"
)

# The plain, honest sentence shown in chat when a provider is
# configured but did not answer. No model name, no provider name,
# no key material — the user just needs to know the AI is
# unreachable right now, not a fake normal reply. (The admin gets
# the full reason in the AgentLog, via last_llm_error().)
_LLM_ERROR_EN = (
    "Hunar could not reach the AI just now — please check the "
    "provider settings or try again shortly."
)
_LLM_ERROR_UR = (
    "ہنر ابھی AI سے رابطہ نہیں کر سکا — براہ کرم تھوڑی دیر بعد "
    "دوبارہ کوشش کریں۔"
)

# How much of ONE old chat message the LLM gets as context (chars).
# History is capped at 10 messages AND each message is cut short:
# the old code joined the full texts with no limit, so a few long
# pasted messages blew up the prompt (tokens + time) on every turn.
_HISTORY_LINE_CHARS = 500
# last assistant message just offered to build the roadmap (see
# profile_intake.handle_profile), one of these starts the build — the user
# never has to type a command.
_YES_LIKE = {
    "yes", "yeah", "yep", "sure", "ok", "okay", "please do", "go ahead",
    "do it", "build it", "sounds good", "yes please", "please",
    "why not", "lets do it", "go for it", "build it please",
}

# The exact offer sentence profile_intake.handle_profile sends when the
# profile is complete (English + Urdu). A yes-like reply only counts
# when the last assistant message holds one of these.
_OFFER_MARKERS = (
    "shall i build your roadmap now",
    "کیا میں اب آپ کا روڈ میپ بنا دوں",
)


def _normalised_yes(text):
    """Lowercase + strip punctuation, for yes-like matching."""
    return re.sub(r"[^a-z ]", "", (text or "").lower()).strip()


def _session_from_state(state):
    """The ChatSession this turn belongs to, or None.

    Receives: the graph working state. Returns: the ChatSession row
    when the state carries one — a "session" instance (plain-function
    route, set by run_chat) or a "session_id" (LangGraph route, which
    only carries plain values) — else None, meaning "all of the
    user's messages", exactly as before sessions existed. Never
    raises: a deleted id reads as "no session".
    """
    session = state.get("session")
    if session is not None:
        return session
    session_id = state.get("session_id")
    if session_id is None:
        return None
    try:
        ChatSession = _models.model("chat", "ChatSession")
        if ChatSession is None:
            return None
        return ChatSession.objects.filter(
            user=state["user"], id=session_id).first()
    except Exception:
        return None


def _recent_messages(user, limit=10, session=None):
    """The user's last few chat messages, oldest first (memory).

    Receives: a User + how many to keep (default 10) + the session
    to read from (None = every session, as before). Returns: a list
    of Message rows, oldest first — the short conversation history
    the LLM gets as context, so follow-ups ("what was my goal?")
    can be answered from what was already said. Never raises: a
    missing chat table reads as "no history".
    """
    try:
        Message = _models.model("chat", "Message")
        if Message is None:
            return []
        query = Message.objects.filter(user=user)
        if session is not None:
            query = query.filter(session=session)
        rows = list(query.order_by("-created_at", "-id")[:limit])
        rows.reverse()  # oldest first, so the story reads in order
        return rows
    except Exception:
        return []


def _previous_user_message(user, current_text, session=None):
    """The user's message BEFORE this one, or None.

    Receives: a User + the text just sent + the session to read
    from (None = every session, as before). Returns: the newest user
    message whose text is not this one (the chat view saves the new
    message before calling run_chat, so the newest row is usually
    the message itself — it is skipped, not treated as context).
    Used as context for the intent classifier.
    """
    current = (current_text or "").strip()
    for message in reversed(_recent_messages(user, limit=10,
                                             session=session)):
        if message.role == "user" and (message.text or "").strip() != current:
            return message.text
    return None


def _last_assistant_is_confirmation(user, session=None):
    """True when Hunar's last message asked replace vs keep-old.

    Receives: a User + the session to read from (None = every
    session, as before). Returns: True when the newest assistant
    Message holds the confirmation question (both answer words in
    it). The pending row is the real source of truth, but this
    covers the case where the question is on screen — a follow-up
    like "make it 8 weeks" is then read as editing that pending
    request. The old "keep both" wording is accepted too, so a
    question asked before the 24 Nov 2026 wording change still
    counts.
    """
    try:
        Message = _models.model("chat", "Message")
        if Message is None:
            return False
        query = Message.objects.filter(user=user, role="assistant")
        if session is not None:
            query = query.filter(session=session)
        last = query.order_by("-created_at", "-id").first()
        if last is None:
            return False
        lowered = (last.text or "").lower()
        return (("replace old roadmap" in lowered
                 and "keep old" in lowered)
                or ("keep both" in lowered and "replace" in lowered))
    except Exception:
        return False


# "60 days", "8 weeks", "2 months" (months count as 28 days each);
# "60 minutes a day", "2 hours a day" (hours count as 60 minutes
# each). These are the follow-up edits to a pending roadmap request
# (see _parse_pending_update below).
_DAYS_RE = re.compile(r"(\d+)\s*days?", re.IGNORECASE)
_WEEKS_RE = re.compile(r"(\d+)\s*weeks?", re.IGNORECASE)
_MONTHS_RE = re.compile(r"(\d+)\s*months?", re.IGNORECASE)
_MINUTES_RE = re.compile(r"(\d+)\s*minutes?\s*(?:a\s*day|per\s*day)?",
                         re.IGNORECASE)
_HOURS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*hours?\s*(?:a\s*day|per\s*day)?",
                       re.IGNORECASE)


def _parse_pending_update(text):
    """Pull days / daily minutes out of a follow-up edit.

    Receives: chat text like "make it 56 days" or "60 minutes a
    day". Returns: {"days": int, "daily_minutes": int} with only
    the values that were found (an empty dict means "not an edit").
    Days clamp to 7–364, minutes to 15–480, like the roadmap form.
    "8 weeks" means 56 days; "2 months" means 56 days; "2 hours a
    day" means 120 min.
    """
    lowered = text or ""
    found = {}
    match = _DAYS_RE.search(lowered)
    if match:
        found["days"] = max(7, min(364, int(match.group(1))))
    else:
        match = _WEEKS_RE.search(lowered)
        if match:
            found["days"] = max(7, min(364, int(match.group(1)) * 7))
        else:
            match = _MONTHS_RE.search(lowered)
            if match:
                found["days"] = max(7, min(364, int(match.group(1)) * 28))
    match = _MINUTES_RE.search(lowered)
    if match:
        found["daily_minutes"] = max(15, min(480, int(match.group(1))))
    else:
        match = _HOURS_RE.search(lowered)
        if match:
            found["daily_minutes"] = max(
                15, min(480, int(float(match.group(1)) * 60)))
    return found


def _last_assistant_offered_roadmap(user, session=None):
    """True when Hunar's last message offered to build the roadmap.

    Receives: a User + the session to read from (None = every
    session, as before). Returns: True when the newest assistant
    Message holds the profile-complete offer (see _OFFER_MARKERS).
    Read-only: it never writes or deletes a message.
    """
    try:
        Message = _models.model("chat", "Message")
        if Message is None:
            return False
        query = Message.objects.filter(user=user, role="assistant")
        if session is not None:
            query = query.filter(session=session)
        last = query.order_by("-created_at", "-id").first()
        if last is None:
            return False
        lowered = (last.text or "").lower()
        return any(marker in lowered for marker in _OFFER_MARKERS)
    except Exception:
        return False


def _is_yes_to_roadmap_offer(user, text, session=None):
    """True when this message accepts Hunar's roadmap offer.

    Receives: a User + chat text + the session to read from (None =
    every session, as before). Returns: True when the text is a
    yes-like answer AND the last assistant message offered to build
    the roadmap AND the profile goal is set (a roadmap needs a goal).
    """
    if _normalised_yes(text) not in _YES_LIKE:
        return False
    if not _last_assistant_offered_roadmap(user, session=session):
        return False
    try:
        profile = _models.get_profile(user)
    except Exception:
        return False
    return bool((profile.goal or "").strip())


def node_supervisor(state):
    """Node 1: classify the message and store intent + language.

    v2 spec routing, in order:
    1) The spec intent (supervisor.spec_intent) + sticky routing +
       the onboarding gate (supervisor.decide_route): a specialist
       mid-conversation keeps the next reply unless the user clearly
       changes topic; a tracker ask from a user with no goal and no
       roadmap goes to the Roadmap agent first. When decide_route
       picks a specialist, the node returns at once — the keyword
       classifier below is only the fallback for general chat.
    2) A yes-like answer to Hunar's roadmap offer ("yes" right after
       "shall I build your roadmap now?") is a ROADMAP request.
    3) Keywords first (fast, offline). Two cases then ask the LLM
       classifier (supervisor.classify_intent_llm) — it returns None
       when no provider answers, and then the keyword result stands:
       - the keywords said GENERAL (a free-form message may still be a
         roadmap ask in plain words, e.g. "I need a study schedule");
       - the keywords said PROFILE but the text talks about becoming or
         learning a role/skill ("I want to become a frontend
         developer"), which is usually a roadmap ask, not a profile
         update.
    A spec UNCLEAR message ("??") sets state["unclear"]: node_respond
    then asks exactly one clarifying question instead of guessing.
    Never raises: a classifier failure keeps the keyword intent.
    """
    user = state["user"]
    text = state["text"]
    # The session this turn belongs to (None = every session, as
    # before): history checks below read from this session only.
    session = _session_from_state(state)
    if _is_yes_to_roadmap_offer(user, text, session=session):
        state["intent"] = INTENT_ROADMAP
        state["language"] = detect_language(text)
        _models.log_agent(user, "supervisor", "route", INTENT_ROADMAP)
        return state
    # Spec routing first: sticky agent, onboarding gate, intent map.
    # The conversation state lives in the database (see
    # agents/conversation.py), so a refresh never loses it; a
    # missing table in an old database reads as "no state".
    # One exception: "I want to become a frontend developer" is
    # an UPDATE_PROFILE by keyword, but it names a role to BECOME —
    # the old rule (keyword PROFILE + become/learn -> the LLM
    # classifier decides whether it is a roadmap ask) still applies,
    # so it skips the fast path below and falls through to the
    # keyword + LLM logic instead of always asking for the name.
    from .conversation import get_conversation_state

    lowered = (text or "").lower()
    conv_state = get_conversation_state(user, session=session)
    spec = spec_intent(text)
    become_ask = spec == "UPDATE_PROFILE" and any(
        word in lowered for word in ("become", "learn", "want to be",
                                     "want to become"))
    has_roadmap = _models.active_roadmap(user) is not None
    try:
        profile = _models.get_profile(user)
        profile_ready = bool((profile.goal or "").strip())
    except Exception:
        profile_ready = False
    routed = decide_route(spec, conv_state, has_roadmap,
                          profile_ready=profile_ready)
    if routed in ("roadmap", "tracker") and not become_ask:
        if routed == "roadmap":
            # UPDATE_PROFILE is a roadmap-agent job, but it is
            # answered by the profile intake (ask what's missing),
            # not by the roadmap builder — node_roadmap tells them
            # apart by the PROFILE intent.
            state["intent"] = (INTENT_PROFILE
                               if spec == "UPDATE_PROFILE"
                               else INTENT_ROADMAP)
        else:
            state["intent"] = (
                INTENT_PROGRESS
                if spec in ("PROGRESS_QUERY", "STREAK", "WEEKLY_REPORT")
                else INTENT_TASKS)
        state["language"] = detect_language(text)
        # The onboarding gate fired (a tracker ask with no goal and
        # no roadmap): node_roadmap says so in its reply, so the
        # user knows why they are being asked to build a plan.
        state["onboarding_gate"] = bool(
            spec in TRACKER_INTENTS and not has_roadmap
            and not profile_ready)
        _models.log_agent(user, "supervisor", "route", state["intent"])
        return state
    result = _SUPERVISOR.classify(text)
    intent = result["intent"]
    # The LLM classifier runs ONLY when the keywords are not
    # decisive: a free-form GENERAL message may still be a roadmap
    # ask in plain words, and a PROFILE message about becoming /
    # learning a role usually is one too. A keyword hit for TASKS /
    # PROGRESS / SETTINGS / ROADMAP is decisive on its own — asking
    # the LLM as well just burned a whole extra call per turn. A
    # TopicPanel tutor question is GENERAL by construction (it only
    # mentions a roadmap as context), so it never needs the
    # classifier either — that was one of the three LLM calls on
    # every tutor question.
    needs_llm = (
        (intent == INTENT_GENERAL
         and not is_topic_tutor_question(text)
         and not is_role_topic_question(text)
         and not is_obvious_general_chat(text))
        or (intent == INTENT_PROFILE
            and any(word in lowered for word in
                    ("become", "learn", "want to be", "want to become")))
    )
    if needs_llm:
        # The classifier sees the previous user message too, so a
        # short follow-up ("make it 8 weeks", "yes, that one") is
        # read in context instead of on its own. None when there is
        # no earlier message — the classifier then works as before.
        previous = _previous_user_message(user, text, session=session)
        llm_intent = classify_intent_llm(text, previous_message=previous)
        if llm_intent is not None:
            intent = llm_intent
    state["intent"] = intent
    state["language"] = result["language"]
    state["onboarding_gate"] = False
    # UNCLEAR (a message with no words in it): the respond node
    # asks exactly one clarifying question.
    state["unclear"] = spec == INTENT_UNCLEAR
    _models.log_agent(user, "supervisor", "route", intent)
    return state


def node_roadmap(state):
    """Node: handle a ROADMAP / PROFILE message.

    The Roadmap agent owns profile building now (v2 spec §4): a
    PROFILE message is answered by the intake (save what was
    learned, ask the next missing question — see
    agents/profile_intake.handle_profile), and everything else by
    handle_roadmap (profile card, CV confirmation, view, build,
    setup interview, edit). When the onboarding gate fired (the
    user asked for tracking with no goal and no roadmap), the
    reply says so first, so the mode question does not arrive out
    of nowhere.
    handle_roadmap builds synchronously and returns the finished
    Roadmap row (or None when nothing was built yet). It may also
    return a confirmation (replace-or-keep) or quick-reply
    options (the mode question) instead of a roadmap — those ride
    on state["confirmation"] / state["options"] so run_chat can
    return them to the chat view. The roadmap rides on
    state["roadmap_id"] (a plain int, so the LangGraph checkpointer
    can serialise it); run_chat turns it back into JSON.
    """
    if state["intent"] == INTENT_PROFILE:
        state["reply"] = handle_profile(state["user"], state["text"],
                                        state["language"])
        return state
    reply, roadmap, confirmation, options = handle_roadmap(
        state["user"], state["text"], state["language"])
    if state.get("onboarding_gate"):
        reply = ("You don't have a roadmap yet, so let's build one "
                 "first — " + reply)
    state["reply"] = reply
    state["roadmap_id"] = roadmap.id if roadmap is not None else None
    state["confirmation"] = confirmation
    state["options"] = options
    return state


def node_tracker(state):
    """Node: handle TASKS / PROGRESS with real numbers from the tools."""
    state["reply"] = handle_tasks_progress(
        state["user"], state["text"], state["intent"], state["language"]
    )
    return state


def node_settings(state):
    """Node: handle a SETTINGS message (e.g. daily minutes).

    There is no report time to change any more (24 Nov 2026):
    reports are requested on demand from the Dashboard. A
    daily-minutes change is saved here; anything else gets a short
    plain answer naming what can be changed (daily minutes) and
    where reports live now — never a false promise that a report
    will arrive at some hour.
    """
    user = state["user"]
    language = state["language"]
    from .roadmap import _parse_minutes_answer

    minutes = _parse_minutes_answer(state["text"])
    if minutes is not None:
        tools.update_settings(user.id, daily_minutes=minutes)
        if language == "ur":
            state["reply"] = (f"ٹھیک ہے! روزانہ {minutes} منٹ محفوظ "
                              "کر لیے گئے۔")
        else:
            state["reply"] = (f"Done — your daily study time is now "
                              f"{minutes} minutes a day.")
        return state
    if language == "ur":
        state["reply"] = ("میں آپ کے روزانہ منٹ بدل سکتا ہوں — "
                          "مثلاً 'daily minutes 90 کر دو'۔ رپورٹ اب "
                          "کسی وقت پر نہیں آتی؛ جب چاہیں، ڈیش بورڈ "
                          "سے مانگ لیں۔")
    else:
        state["reply"] = ("I can change your daily study minutes — "
                          "say 'change my daily minutes to 90'. "
                          "Reports no longer arrive at a set time: "
                          "ask for one from the Dashboard whenever "
                          "you want it.")
    return state


def node_respond(state):
    """Node: final step — make sure a reply exists, in the right language.

    A GENERAL message is a free-form conversation, so it is answered
    by the admin's configured LLM provider FIRST (ask_llm_with_source,
    role="general"): the model gets the user's goal/level/roadmap as
    context and answers in the user's own words. Only when NO provider
    is configured at all do we fall back to the canned SmartLocal
    reply below, labelled offline (state["offline"]). When a provider
    IS configured but failed on this call, the reply is the honest
    "could not reach the AI" sentence instead (state["llm_error"]) —
    a dead key must never look like a good answer.
    """
    if state.get("reply"):
        return state
    user = state["user"]
    language = state["language"]
    # UNCLEAR (a message with no words in it): exactly one short
    # clarifying question, no LLM call, no guess — the Supervisor
    # asks what the user wants instead of answering blind.
    if state.get("unclear"):
        if language == "ur":
            state["reply"] = ("سمجھ نہیں آیا — کیا آپ روڈ میپ بنوانا "
                              "چاہتے ہیں، آج کے ٹاسکس دیکھنا چاہتے ہیں، "
                              "یا اپنی پروگریس دیکھنا چاہتے ہیں؟")
        else:
            state["reply"] = ("I didn't quite catch that — do you want "
                              "a roadmap, today's tasks, or your "
                              "progress?")
        return state
    # Context for the model: who the user is and what they are learning.
    # (get_profile creates the row with defaults when there is none.)
    # This is the chat memory: the profile (goal, level, skills), a
    # one-line summary of the active roadmap, AND the last ~10 chat
    # messages, so a follow-up ("what was my goal?", "and after
    # that?") is answered from what the user already said instead of
    # from a blank slate. Without a provider the canned reply below
    # is used, exactly as before.
    profile = _models.get_profile(user)
    roadmap = _models.active_roadmap(user)
    thinking_level = (state.get("thinking_level") or "medium").lower()
    if thinking_level not in ("lite", "medium", "high"):
        thinking_level = "medium"

    # Fast zero-LLM sentiment & live-info analysis first so any needed Tavily
    # search starts immediately in parallel while we build DB progress + history.
    sentiment_note = ""
    live_context = ""
    web_sources = []
    web_future = None
    web_pool = None
    extract_markdown_sources = None
    try:
        from concurrent.futures import ThreadPoolExecutor
        from .chat_brain import analyze_message, extract_markdown_sources, live_web_context

        brain = analyze_message(
            user, state["text"], profile=profile, has_roadmap=(roadmap is not None),
        )
        mood = brain.get("sentiment") or "neutral"
        need = brain.get("underlying_need") or ""
        if mood != "neutral" or need:
            sentiment_note = (
                f"\nUser sentiment: {mood}. "
                + (f"Underlying need: {need}. " if need else "")
                + "Adapt your formal coaching tone to match their state."
            )
        p_upd = brain.get("profile_updates") or {}
        if any(p_upd.get(k) for k in ("goal", "skills", "daily_minutes", "level", "about")):
            tools.update_user_profile_from_intake(
                user.id,
                goal=p_upd.get("goal") or None,
                skills=p_upd.get("skills") or None,
                daily_minutes=p_upd.get("daily_minutes"),
                level=p_upd.get("level") or None,
                about=p_upd.get("about") or None,
            )
        if brain.get("needs_live_info"):
            web_pool = ThreadPoolExecutor(max_workers=1)
            web_future = web_pool.submit(
                live_web_context,
                brain.get("search_query") or state["text"],
                2 if thinking_level == "lite" else 4,
            )
    except Exception:
        extract_markdown_sources = None

    goal = profile.goal or "not set yet"
    level = profile.level or "not set yet"
    skills = ", ".join(profile.skills or []) or "none listed yet"
    roadmap_title = roadmap.title if roadmap is not None else "none yet"
    roadmap_bits = f"{roadmap_title}"
    if roadmap is not None:
        roadmap_bits += f" ({roadmap.total_days} days)"
        try:
            percent = tools.get_progress(user.id).get("roadmap_percent", 0)
            roadmap_bits += f", {percent}% done"
        except Exception:
            pass  # progress is a bonus, not needed for the reply
    recent_msgs = list(_recent_messages(user, limit=10, session=_session_from_state(state)))
    history_lines = []
    qwen_history = []
    for message in recent_msgs:
        who = "User" if message.role == "user" else "Hunar"
        snippet = (message.text or "")[:_HISTORY_LINE_CHARS]
        history_lines.append(f"{who}: {snippet}")
    for message in recent_msgs[-4:]:
        if (message.text or "").strip():
            qwen_history.append({
                "role": "user" if message.role == "user" else "assistant",
                "content": (message.text or "").strip()[:350],
            })
    history = "\n".join(history_lines) or "(no earlier messages)"
    lang_note = ("Reply in Urdu (Urdu script)." if language == "ur"
                 else "Reply in English.")

    # When fine-tuned Hunar-Qwen is active (HUNAR_QWEN_BASE_URL), run its
    # full RAG + <tool_call> agent loop directly without blocking 8s on Tavily first.
    qwen_attempted = False
    try:
        from hunar_ml.llama_client import qwen_base_url, qwen_model_name

        if qwen_base_url():
            qwen_attempted = True
            from .qwen_agent_runtime import run_qwen_agent_turn

            qwen_out = run_qwen_agent_turn(state["text"], user=user, history=qwen_history)
            if qwen_out and str(qwen_out.get("reply") or "").strip():
                if web_future is not None:
                    web_future.cancel()
                if web_pool is not None:
                    web_pool.shutdown(wait=False)
                q_reply = str(qwen_out["reply"]).strip()
                state["reply"] = q_reply
                state["answered_by"] = {
                    "provider": "hunar_qwen",
                    "model": qwen_model_name(),
                    "label": "Hunar-Qwen",
                }
                merged_sources = list(web_sources or [])
                seen_src = {s.get("url") for s in merged_sources if isinstance(s, dict)}
                for ev in qwen_out.get("rag_evidence") or []:
                    u = ev.get("url")
                    if u and u not in seen_src:
                        seen_src.add(u)
                        merged_sources.append({"title": ev.get("title") or u, "url": u})
                state["sources"] = merged_sources
                state["llm_error"] = False
                state["offline"] = False
                return state
    except Exception:
        pass

    if web_future is not None:
        try:
            web_text, web_sources = web_future.result(timeout=8)
            if web_text:
                live_context = (
                    "\n\nLive web research (cite relevant URLs inline as clickable Markdown links [Title](url) — never invent URLs):\n"
                    + web_text
                )
        except Exception:
            web_sources = []
        finally:
            if web_pool is not None:
                web_pool.shutdown(wait=False)

    about_text = (getattr(profile, "about", "") or "").strip()
    about_line = f" About the learner: {about_text}." if about_text else ""
    requested_model = (state.get("requested_model") or "").strip() or None
    if requested_model and requested_model.lower() == "auto":
        requested_model = None
    thinking_note = {
        "lite": "Thinking level: LITE — answer fast, concisely, and directly with essential points only.",
        "medium": "Thinking level: MEDIUM — give a clear, balanced, well-structured answer.",
        "high": "Thinking level: HIGH — reason deeply step by step, cover edge cases and practical trade-offs, and provide a thorough structured answer.",
    }[thinking_level]
    llm_role = "reasoning" if thinking_level == "high" else "general"

    system = (
        SUPERVISOR_PROMPT + "\n\n"
        f"The user you are talking to: their goal is {goal}, their "
        f"level is {level}, their skills are {skills}, and their "
        f"active roadmap is {roadmap_bits}.{about_line} "
        f"{lang_note} {thinking_note} Match depth to the question: brief for simple greetings; "
        "clean structured Markdown (headings, bullets, fenced code blocks, "
        "tables, and clickable [Title](url) citations) for explanations, "
        "comparisons, coding help, or career coaching. You can also "
        "build roadmaps, show today's tasks, check progress, and "
        "change settings — offer that when it fits."
        f"{sentiment_note}{live_context}\n"
        "Recent conversation (oldest first — use it to answer "
        "follow-up questions, e.g. what the user already told you):\n"
        f"{history}"
    )
    # If Qwen already ran and failed/returned empty, go straight to local HunarML
    # instead of re-calling Qwen a second time and burning another full HTTP timeout.
    if qwen_attempted:
        try:
            from hunar_ml.generator import LABEL, MODEL_ID, PROVIDER_ID, generate_text

            text = generate_text(state["text"], system=system, role=llm_role)
            if text:
                provider, model, label = PROVIDER_ID, MODEL_ID, LABEL
            else:
                provider = model = label = None
            stamp_before = stamp_after = None
        except Exception:
            text, provider, model, label = None, None, None, None
            stamp_before = stamp_after = None
    else:
        try:
            from .llm import ask_llm_with_source, llm_error_stamp

            stamp_before = llm_error_stamp()
            llm_kwargs = {"system": system, "role": llm_role}
            if requested_model:
                llm_kwargs["model_override"] = requested_model
            if thinking_level != "medium":
                llm_kwargs["thinking_level"] = thinking_level
            try:
                text, provider, model, label = ask_llm_with_source(
                    state["text"], **llm_kwargs)
            except TypeError:
                text, provider, model, label = ask_llm_with_source(
                    state["text"], system=system, role=llm_role)
            stamp_after = llm_error_stamp()
        except Exception:
            text, provider, model, label = None, None, None, None
            stamp_before = stamp_after = None
    if text:
        state["reply"] = text
        state["answered_by"] = {"provider": provider, "model": model,
                                "label": label}
        if extract_markdown_sources is not None:
            try:
                state["sources"] = extract_markdown_sources(text, web_sources)
            except Exception:
                state["sources"] = list(web_sources or [])
        else:
            state["sources"] = list(web_sources or [])
        state["llm_error"] = False
        state["offline"] = False
        return state
    state["answered_by"] = None
    if stamp_before is not None and stamp_after != stamp_before:
        # A provider IS configured and it failed on this very call:
        # say so plainly. The old code fell through to the canned
        # reply here, so a dead key looked exactly like a good
        # answer (HTTP 201, answered_by null, no sign of trouble).
        state["reply"] = (_LLM_ERROR_UR if language == "ur"
                          else _LLM_ERROR_EN)
        state["llm_error"] = True
        state["offline"] = False
        return state
    # No provider configured at all: the canned reply is honest
    # here, but it is labelled offline so the frontend can say so
    # instead of presenting it as a live AI answer.
    state["llm_error"] = False
    state["offline"] = True
    if roadmap is not None and language == "ur":
        state["reply"] = (
            f"آپ {roadmap.title} سیکھ رہے ہیں۔ "
            "روڈ میپ دیکھنے یا آج کے ٹاسکس کے لیے پوچھیں: "
            "'آج مجھے کیا کرنا ہے؟'"
        )
    elif roadmap is not None:
        state["reply"] = (
            f"You are learning {roadmap.title}. "
            "Ask me for today's tasks or your progress any time."
        )
    else:
        state["reply"] = _GENERAL_UR if language == "ur" else _GENERAL_EN
    return state


def _roadmap_json(roadmap):
    """Serialise a built Roadmap row for the chat reply, or None.

    Receives: a Roadmap row (or None). Returns: its JSON dict
    (the same shape POST /roadmaps/ returns), or None.
    """
    if roadmap is None:
        return None
    from roadmaps.serializers import RoadmapSerializer

    return RoadmapSerializer(roadmap).data


def _roadmap_json_by_id(roadmap_id):
    """Serialise a Roadmap by id, or None when there is no such row."""
    if roadmap_id is None:
        return None
    from roadmaps.models import Roadmap

    roadmap = Roadmap.objects.filter(id=roadmap_id).first()
    return _roadmap_json(roadmap)


# Which node runs for each intent (supervisor already ran first).
# PROFILE routes to the roadmap node: the Roadmap agent owns
# profile building now (v2 spec) — there is no portfolio node.
_ROUTES = {
    INTENT_PROFILE: node_roadmap,
    INTENT_ROADMAP: node_roadmap,
    INTENT_TASKS: node_tracker,
    INTENT_PROGRESS: node_tracker,
    INTENT_SETTINGS: node_settings,
    INTENT_GENERAL: node_respond,
}


# The two answers to the replace-or-keep question. Plain chat
# messages, matched exactly (after lowercasing + trimming).
# ONE roadmap per user (24 Nov 2026): "Replace old roadmap" also
# accepts "replace", "replace it", "replace old"; "Keep old" also
# accepts "keep it", "keep the old one", "don't replace", "no".
# A bare "yes" (or "sure", "ok", "please do") is a YES to the
# question "shall I replace it?" — so it means REPLACE, not a
# re-ask: the question only ever asks one thing. The old "Keep
# both" wording still reads as "keep" (keep the current roadmap,
# build nothing), so a user answering an older question is not
# stranded.
_KEEP_ANSWERS = {"keep old", "keep it", "keep the old one",
                 "keep my roadmap", "keep my old roadmap",
                 "don't replace", "do not replace", "no", "nope",
                 "keep", "keep both", "keep both roadmaps", "both"}
_REPLACE_ANSWERS = {"replace old roadmap", "replace", "replace it",
                    "replace old", "replace the old one",
                    "replace old one", "yes, replace it",
                    "ok build", "ok, build", "okay build"}
_TRACK_ANSWERS = {"add as separate roadmap", "add separate roadmap",
                  "separate roadmap", "add as separate", "add separate",
                  "add new", "add parallel roadmap", "parallel track"}


def _pending_answer(text):
    """Map a chat message to a pending-answer ("keep", "replace", "track"), or None."""
    normalised = _normalised_yes(text)
    if normalised in _TRACK_ANSWERS:
        return "track"
    if normalised in _KEEP_ANSWERS:
        return "keep"
    if normalised in _REPLACE_ANSWERS:
        return "replace"
    if normalised in _YES_LIKE:
        return "replace"
    return None


def _confirmation_reply(user, pending, language="en"):
    """Re-ask the replace-or-keep question for a pending request.

    Receives: a User + their PendingRoadmapRequest. Returns:
    (reply, confirmation) — the question naming the Active roadmap
    (when there is one) and the pending goal/days, with the
    confirmation dict the frontend shows as two buttons. One
    source of truth for the question text: the Active-roadmap
    wording lives in roadmap._confirmation_question, so the
    re-ask here can never drift from the first ask.
    """
    from .roadmap import _confirmation_question

    active = _models.active_roadmap(user)
    if active is not None:
        question = _confirmation_question(
            active, pending.goal, pending.duration_days)
    else:
        question = (
            f"Shall I build a {pending.duration_days}-day "
            f"{pending.goal} roadmap? Reply 'Yes' to build it."
        )
    confirmation = {"type": "roadmap", "goal": pending.goal,
                    "days": pending.duration_days,
                    "weeks": pending.weeks,
                    "question": question}
    return question, confirmation


def _looks_like_setup_answer(stage, text):
    """True when this message answers the open roadmap setup stage.

    Receives: the pending stage ("mode" / "skills" / "minutes" /
    "custom" / "daysmins") + the chat text. Returns True
    only when the text looks like an answer to THAT stage, reusing
    the parsers handle_setup_answer itself uses:
    - "mode": a mode word ("Industry Standard" / "Customised") or a
      newly named goal ("actually, backend") — the existing
      mid-question goal-rename behaviour.
    - "minutes": a number of minutes ("60", "2 hours a day").
    - "daysmins": a days/minutes edit ("56 days, 2 hours a day").
    - "skills" / "custom": anything that is NOT a clear question
      for the Tracker or Settings and NOT a question about a role
      or topic — a plain statement or list ("Python, HTML") is
      setup input, but "What should I do today?" and "What does a
      data analyst do?" are a change of topic, not an answer.
    There is no "style" stage any more (24 Nov 2026): the
    interview never asks Detailed / 80-20 / Custom.
    A message that does NOT look like an answer is routed normally
    and the pending row is KEPT (run_chat only calls
    handle_setup_answer when this returns True) — so a tracker
    question is answered while the mode question is still open,
    instead of being swallowed by it. The replace-or-keep
    confirmation and the sticky waits (cv_confirmation /
    weak_performance_offer / handoff_confirmation) are untouched:
    they already fall through for non-answers and keep their row.
    """
    if stage == "mode":
        return (_mode_from_text(text) is not None
                or bool(_extract_named_goal(text)))
    if stage == "minutes":
        return _parse_minutes_answer(text) is not None
    if stage == "daysmins":
        return bool(_parse_pending_update(text))
    if stage in ("skills", "custom", "confirm_brief"):
        # A question about a role or topic ("What does a data
        # analyst do?") is a change of topic, not setup input.
        if is_role_topic_question(text):
            return False
        # A clear Tracker / Settings question ("What should I do
        # today?", "Show my progress", "Change my daily minutes")
        # is a change of topic too — checked both ways, because the
        # coarse and spec classifiers cover different wordings.
        if classify_intent(text) in (INTENT_TASKS, INTENT_PROGRESS,
                                     INTENT_SETTINGS):
            return False
        if spec_intent(text) in TRACKER_INTENTS:
            return False
        return True
    return False


def run_chat(user, text, session=None, model=None, thinking_level="medium"):
    """Route one chat message and return {reply, intent, roadmap, ...}.

    Receives: a User object, the message text, and the ChatSession
    the turn belongs to (None = every session, as before — all
    existing callers keep working). The session scopes the short
    history the graph reads (last ~10 messages, the roadmap-offer
    and confirmation checks) to that conversation, and the
    LangGraph checkpointer thread to one thread per session, so one
    chat never answers from another chat's messages.
    Returns: a dict
    with reply (str), intent (str), roadmap (the built roadmap's
    JSON, or None when nothing was built on this turn),
    answered_by ({"provider", "model", "label"} when the LLM
    answered a GENERAL message, else None when the canned/SmartLocal
    reply answered), confirmation (None, or {"type": "roadmap",
    "goal", "days", "question"} when the user must choose
    replace vs keep-old before a build starts), and options (None,
    or the quick-reply buttons for a setup question — ["Industry
    Standard", "Customised"]). Never raises on bad
    input: an empty message gets the general help reply.

    A pending roadmap SETUP question is checked FIRST ("mode" /
    "skills" / "minutes" / "custom" stage): the message
    answers it, and the setup moves on. Then a pending CONFIRMATION
    is checked:
    "Keep old" / "Replace old roadmap" answers it (the pending row
    is deleted and the roadmap builds at once, in this request);
    any other message is handled normally and the pending request
    is kept, not lost.
    """
    from django.utils import timezone as _tz
    turn_started = _tz.now()

    def _recent_generation_json():
        try:
            RoadmapGeneration = _models.model("roadmaps", "RoadmapGeneration")
            if RoadmapGeneration is None:
                return None
            row = (
                RoadmapGeneration.objects.filter(
                    user=user,
                    status__in=("queued", "processing"),
                    created_at__gte=turn_started,
                )
                .order_by("-created_at")
                .first()
            )
            if row is None:
                return None
            from roadmaps.serializers import RoadmapGenerationSerializer
            return RoadmapGenerationSerializer(row).data
        except Exception:
            return None

    text = (text or "").strip()
    state = {
        "user": user,
        "text": text,
        # The session, two ways: the row itself for the plain nodes,
        # its id for the LangGraph state (which only holds plain
        # values — a model instance cannot be serialised).
        "session": session,
        "session_id": session.id if session is not None else None,
        "intent": INTENT_GENERAL,
        "language": detect_language(text),
        "reply": "",
        "roadmap_id": None,
        "answered_by": None,
        "confirmation": None,
        "options": None,
        "sources": [],
        "requested_model": ((model or "").strip() or None),
        "thinking_level": (
            thinking_level if thinking_level in ("lite", "medium", "high") else "medium"
        ),
        # llm_error: a provider is configured but failed on this
        # turn (honest error shown, not a canned reply). offline:
        # no provider is configured at all, so the canned reply is
        # the offline answer. Both False for roadmap/setup replies.
        "llm_error": False,
        "offline": False,
    }
    if not text:
        state["reply"] = (_GENERAL_UR if state["language"] == "ur"
                          else _GENERAL_EN)
        _models.log_agent(user, "supervisor", "route", INTENT_GENERAL)
        return {"reply": state["reply"], "intent": INTENT_GENERAL,
                "roadmap": None, "answered_by": None,
                "confirmation": None, "options": None,
                "llm_error": False, "offline": False}
    # Memory: save what this message says about the user BEFORE
    # routing, on EVERY message — not only PROFILE ones. A goal,
    # level or skill stated in any message ("my goal is AI Engineer",
    # "I know Python") is remembered in the Profile at once, so a
    # later message ("build my roadmap") can use it without the user
    # repeating it. merge_profile never overwrites a field the user
    # hand-edited (Profile.edited_fields), and the profile-complete
    # offer behaviour in handle_profile is untouched.
    # EXCEPT a TopicPanel tutor question: it names the ROADMAP's goal
    # ("... in my Frontend Developer roadmap: ..."), not a new goal
    # the user is setting — extracting it would silently overwrite
    # the user's real goal (e.g. Data Analyst -> Frontend Developer)
    # just for asking about a topic. The supervisor already routes
    # tutor questions to GENERAL; the extraction here runs BEFORE
    # routing, so it needs the same guard.
    try:
        fields = ({} if is_topic_tutor_question(text)
                  else extract_profile_fields(text))
        if fields:
            merge_profile(user.id, fields)
    except Exception:
        pass  # remembering must never break the reply itself
    # A roadmap SETUP question is open ("mode" / "skills" /
    # "minutes" / "custom" / "daysmins" stage) AND this
    # message looks like its answer: handle_setup_answer() moves
    # the setup on (or starts the build / asks replace-or-keep).
    # A message that does NOT look like an answer ("What should I
    # do today?" while the mode question is open) is routed
    # normally below and the pending row is KEPT — the old code
    # sent EVERY message to handle_setup_answer while a stage was
    # pending, so the mode question re-asked itself and the tracker
    # question never reached the Tracker. See
    # _looks_like_setup_answer above for what counts as an answer.
    pending = get_pending_request(user)
    if pending is not None and pending.awaiting in ("mode", "skills",
                                                    "minutes", "style",
                                                    "custom", "daysmins",
                                                    "confirm_brief") \
            and _looks_like_setup_answer(pending.awaiting, text):
        reply, roadmap, confirmation, options = handle_setup_answer(
            user, pending, text, state["language"])
        _models.log_agent(user, "supervisor", "route", INTENT_ROADMAP)
        from .chat_brain import build_chat_actions
        return {"reply": reply, "intent": INTENT_ROADMAP,
                "roadmap": _roadmap_json(roadmap), "answered_by": None,
                "confirmation": confirmation, "options": options,
                "generation": _recent_generation_json(),
                "actions": build_chat_actions(user, INTENT_ROADMAP, text, roadmap=roadmap),
                "llm_error": False, "offline": False}
    # --- sticky waits: a specialist asked the user something, so
    # this message answers THAT question first (spec §3.4). Each
    # check runs before normal routing, in the same family as the
    # setup check above. A message that is not an answer clears the
    # wait and falls through to normal routing — the user changing
    # topic must never get stuck behind a forgotten question.
    from .conversation import (
        clear_conversation_state,
        confirm_pending_handoff,
        decline_pending_handoff,
        get_conversation_state,
    )

    conv_state = get_conversation_state(user, session=session)
    awaiting = conv_state.get("awaiting")
    # 1) The Roadmap agent asked the user to confirm their CV
    # skills ("Here's what I found in your CV...").
    if awaiting == "cv_confirmation":
        from .roadmap import handle_cv_confirmation_answer

        cv_reply, _confirmed = handle_cv_confirmation_answer(
            user, text, state["language"])
        if cv_reply is not None:
            _models.log_agent(user, "supervisor", "route",
                              INTENT_ROADMAP)
            return {"reply": cv_reply, "intent": INTENT_ROADMAP,
                    "roadmap": None, "answered_by": None,
                    "confirmation": None, "options": None,
                    "llm_error": False, "offline": False}
        clear_conversation_state(user, session=session)
    # 2) The Tracker asked the weak-performance question ("Do you
    # want me to ask your Roadmap coach to adjust your plan?").
    # A yes builds the handoff AND releases it at once (the user's
    # yes IS the confirmation the Supervisor needs) — the Roadmap
    # agent then shows the diff and asks for confirmation before
    # anything is saved. A no records the decline (3-day rule) and
    # replies supportively.
    if awaiting == "weak_performance_offer":
        from .tracker import handle_weak_performance_answer

        weak_reply, handoff = handle_weak_performance_answer(
            user, text, state["language"])
        if weak_reply is not None:
            if handoff is not None:
                parked = confirm_pending_handoff(user, session=session)
                from .roadmap import propose_revision_from_handoff

                diff = propose_revision_from_handoff(
                    user, parked or handoff, state["language"])
                _models.log_agent(user, "supervisor", "route",
                                  INTENT_ROADMAP)
                return {"reply": weak_reply + "\n\n" + diff,
                        "intent": INTENT_ROADMAP, "roadmap": None,
                        "answered_by": None, "confirmation": None,
                        "options": None, "llm_error": False,
                        "offline": False}
            _models.log_agent(user, "supervisor", "route",
                              INTENT_PROGRESS)
            return {"reply": weak_reply, "intent": INTENT_PROGRESS,
                    "roadmap": None, "answered_by": None,
                    "confirmation": None, "options": None,
                    "llm_error": False, "offline": False}
        clear_conversation_state(user, session=session)
    # 3) A handoff is parked waiting for the user's confirmation
    # (the Supervisor as broker, spec §3.5). A yes routes it to
    # the target agent — today that is always the Roadmap agent
    # with a revision proposal. A no drops it and notes when, so
    # the Tracker does not ask again for 3 days.
    if awaiting == "handoff_confirmation":
        normalised = _normalised_yes(text)
        if normalised in _YES_LIKE:
            parked = confirm_pending_handoff(user, session=session)
            if parked is not None and parked.get("to") == "roadmap":
                from .roadmap import propose_revision_from_handoff

                diff = propose_revision_from_handoff(
                    user, parked, state["language"])
                _models.log_agent(user, "supervisor", "route",
                                  INTENT_ROADMAP)
                return {"reply": diff, "intent": INTENT_ROADMAP,
                        "roadmap": None, "answered_by": None,
                        "confirmation": None, "options": None,
                        "llm_error": False, "offline": False}
            clear_conversation_state(user, session=session)
        elif normalised in {"no", "nope", "not now", "no thanks",
                            "cancel", "never mind", "later"}:
            decline_pending_handoff(user, session=session)
            reply = ("No problem — we'll keep your plan as it is. "
                     "Just say the word if you want it adjusted later.")
            _models.log_agent(user, "supervisor", "route",
                              INTENT_PROGRESS)
            return {"reply": reply, "intent": INTENT_PROGRESS,
                    "roadmap": None, "answered_by": None,
                    "confirmation": None, "options": None,
                    "llm_error": False, "offline": False}
        # Anything else: not an answer — clear the wait, route
        # the message normally below.
        clear_conversation_state(user, session=session)
    # A confirmation is pending: is this message its answer?
    if pending is not None:
        answer = _pending_answer(text)
        if answer is not None:
            reply, roadmap = resolve_pending_request(
                user, pending, answer, state["language"])
            _models.log_agent(user, "supervisor", "route", INTENT_ROADMAP)
            from .chat_brain import build_chat_actions
            return {"reply": reply, "intent": INTENT_ROADMAP,
                    "roadmap": _roadmap_json(roadmap),
                    "answered_by": None,
                    "confirmation": None, "options": None,
                    "generation": _recent_generation_json(),
                    "actions": build_chat_actions(user, INTENT_ROADMAP, text, roadmap=roadmap),
                    "llm_error": False, "offline": False}
        # A follow-up edit to the pending request ("make it 56 days",
        # "60 minutes a day"): update the stored days/minutes and
        # confirm the new values — the question stays open, NO build
        # starts. This is also the case when the last assistant
        # message was the confirmation question itself: that question
        # is only ever sent alongside a pending row, so a pending row
        # existing is the trigger, whichever way the user got here.
        update = _parse_pending_update(text)
        if update:
            if "days" in update:
                pending.duration_days = update["days"]
            if "daily_minutes" in update:
                pending.daily_minutes = update["daily_minutes"]
            pending.save()
            bits = []
            if "days" in update:
                bits.append(f"{pending.duration_days} days")
            if "daily_minutes" in update:
                bits.append(f"{pending.daily_minutes} minutes a day")
            # One source of truth for the question text: the same
            # re-ask the first confirmation used.
            question, confirmation = _confirmation_reply(
                user, pending, state["language"])
            reply = (
                f"Got it — updated to {', '.join(bits)}. "
                f"{question}"
            )
            _models.log_agent(user, "supervisor", "route",
                              INTENT_ROADMAP)
            return {"reply": reply, "intent": INTENT_ROADMAP,
                    "roadmap": None, "answered_by": None,
                    "confirmation": confirmation, "options": None}
        # Any other message: handled normally below, pending kept.
    elif _last_assistant_is_confirmation(user, session=session):
        # The confirmation question is on screen but no pending row
        # is stored any more (an old database, or it was answered
        # elsewhere): a weeks/minutes edit has nothing to edit, so
        # say so plainly instead of starting a build from a
        # half-remembered ask. Any other message falls through to
        # normal routing below.
        if _parse_pending_update(text):
            reply = (
                "I don't have that roadmap request saved any more — "
                "please ask me to build the roadmap again and I will "
                "ask you to confirm."
            )
            return {"reply": reply, "intent": INTENT_ROADMAP,
                    "roadmap": None, "answered_by": None,
                    "confirmation": None, "options": None}
    # A roadmap EDIT in chat ("change milestone 2 title to X") is
    # checked before intent routing: the supervisor classifies such
    # a message GENERAL (no roadmap verb in it), so the roadmap node
    # would never see it. _try_roadmap_edit returns None when the
    # message is not an edit (or there is no roadmap to edit), and
    # normal routing then runs untouched.
    try:
        from agents.roadmap import _try_roadmap_edit

        edit_reply = _try_roadmap_edit(user, text, state["language"])
    except Exception:
        edit_reply = None
    if edit_reply is not None:
        _models.log_agent(user, "supervisor", "route", INTENT_ROADMAP)
        return {"reply": edit_reply, "intent": INTENT_ROADMAP,
                "roadmap": None, "answered_by": None,
                "confirmation": None, "options": None}
    # An ACTION command about something that already exists
    # ("rename the second topic", "mark today's tasks done", "set
    # my goal to X") is handled by the action layer (agents/
    # actions.py) — the pattern parser offline, or the provider's
    # tool calling when one is configured. handle_command returns
    # None when the message is not a command, and normal routing
    # then runs untouched. It runs AFTER the roadmap interview /
    # confirmation checks above, so a build ask or a "Keep old"
    # answer never lands here as an action.
    # Cheap gate first: a plain question or tutor question is never
    # a command, so it skips the action layer entirely — the old
    # code ran try_llm_command (a full LLM tool call with all 30
    # tool schemas) for EVERY message, including tutor questions,
    # before the supervisor and respond calls even started. The
    # gate is skipped when an action confirmation / clarification
    # is waiting, so "yes" still answers it.
    try:
        from agents.actions import (
            get_pending_action, handle_command, looks_command_shaped,
        )

        action_result = None
        if looks_command_shaped(text) \
                or get_pending_action(user) is not None:
            action_result = handle_command(user, text, state["language"])
    except Exception:
        action_result = None
    if action_result is not None:
        action_reply, action_intent = action_result
        _models.log_agent(user, "supervisor", "route", action_intent)
        from .chat_brain import build_chat_actions
        return {"reply": action_reply, "intent": action_intent,
                "roadmap": None, "answered_by": None,
                "confirmation": None, "options": None,
                "actions": build_chat_actions(user, action_intent, text),
                "llm_error": False, "offline": False}
    # Convert a pasted link, YouTube video, or outline text directly into a Hunar roadmap.
    try:
        from .chat_brain import build_chat_actions, looks_like_roadmap_conversion

        if looks_like_roadmap_conversion(text):
            from .roadmap import convert_external_to_roadmap

            conv_reply, conv_rm = convert_external_to_roadmap(
                user, text, state["language"]
            )
            if conv_reply is not None:
                _models.log_agent(user, "roadmap", "convert", "external_source")
                return {
                    "reply": conv_reply,
                    "intent": INTENT_ROADMAP,
                    "roadmap": _roadmap_json(conv_rm),
                    "answered_by": None,
                    "confirmation": None,
                    "options": None,
                    "actions": build_chat_actions(user, INTENT_ROADMAP, text, roadmap=conv_rm),
                    "llm_error": False,
                    "offline": False,
                }
    except Exception:
        pass

    # Normal routing: the LangGraph StateGraph first (same nodes,
    # same order, with the checkpointer remembering the turn); when
    # LangGraph is not there, or the graph call fails, the same
    # nodes run as plain functions — the reply is identical either
    # way, and chat never breaks over the graph library.
    done = _run_via_graph(user, state)
    if done is None:
        node_supervisor(state)
        handler = _ROUTES.get(state["intent"], node_respond)
        handler(state)
        if state["intent"] == INTENT_GENERAL:
            node_respond(state)
    built_rm_json = _roadmap_json_by_id(state.get("roadmap_id"))
    actions = []
    try:
        from .chat_brain import build_chat_actions

        actions = build_chat_actions(
            user, state["intent"], text, roadmap=built_rm_json
        )
    except Exception:
        actions = []
    return {"reply": state["reply"], "intent": state["intent"],
            "roadmap": built_rm_json,
            "answered_by": state.get("answered_by"),
            "confirmation": state.get("confirmation"),
            "options": state.get("options"),
            "generation": _recent_generation_json(),
            "actions": actions,
            "sources": state.get("sources") or [],
            "llm_error": state.get("llm_error", False),
            "offline": state.get("offline", False)}


# ---------------------------------------------------------------------------
# LangGraph wiring: the same nodes, run as a real StateGraph.
# The graph state holds only plain values (user_id, text, intent,
# reply, ...), never a User object — the checkpointer serialises the
# state after every node, and a Django model instance cannot be
# serialised. Each wrapper below loads the User from user_id, runs
# the plain node function with a working copy that holds "user",
# and returns only the plain values back to the graph.
# ---------------------------------------------------------------------------

if _LANGGRAPH_OK:
    class ChatState(TypedDict, total=False):
        """Graph state: one chat turn, plain values only."""

        user_id: int
        text: str
        intent: str
        language: str
        reply: str
        roadmap_id: object
        answered_by: object
        confirmation: object
        options: object
        sources: object
        requested_model: object
        thinking_level: object
        # llm_error / offline: the honest-error / offline flags
        # node_respond sets (see run_chat) — plain booleans, so the
        # checkpointer can carry them back to the chat view.
        llm_error: object
        offline: object
        # The session id for this turn (plain value only — the
        # checkpointer serialises the state, so no model instance).
        session_id: object
        # onboarding_gate: the supervisor routed a tracking ask to
        # the roadmap node because the user has no goal and no
        # roadmap yet (node_roadmap reads it for its reply).
        # unclear: the message had no words in it (node_respond
        # reads it and asks one clarifying question).
        onboarding_gate: object
        unclear: object

    def _lg_user(state):
        """Load the User for this turn (raises when missing)."""
        from django.contrib.auth import get_user_model

        return get_user_model().objects.get(id=state["user_id"])

    def _lg_supervisor(state):
        """Graph node: supervisor (classify + language)."""
        work = dict(state)
        work["user"] = _lg_user(state)
        node_supervisor(work)
        return {"intent": work["intent"], "language": work["language"],
                "onboarding_gate": work.get("onboarding_gate", False),
                "unclear": work.get("unclear", False)}

    def _lg_roadmap(state):
        """Graph node: roadmap (profile / build now / ask / confirm)."""
        work = dict(state)
        work["user"] = _lg_user(state)
        node_roadmap(work)
        return {"reply": work["reply"],
                "roadmap_id": work.get("roadmap_id"),
                "confirmation": work.get("confirmation"),
                "options": work.get("options")}

    def _lg_tracker(state):
        """Graph node: tracker (tasks / progress)."""
        work = dict(state)
        work["user"] = _lg_user(state)
        node_tracker(work)
        return {"reply": work["reply"]}

    def _lg_settings(state):
        """Graph node: settings (e.g. change the report time)."""
        work = dict(state)
        work["user"] = _lg_user(state)
        node_settings(work)
        return {"reply": work["reply"]}

    def _lg_respond(state):
        """Graph node: respond (answer a general message)."""
        work = dict(state)
        work["user"] = _lg_user(state)
        node_respond(work)
        return {"reply": work["reply"],
                "answered_by": work.get("answered_by"),
                "sources": work.get("sources") or [],
                "llm_error": work.get("llm_error", False),
                "offline": work.get("offline", False)}

    def _lg_route(state):
        """Supervisor's conditional edge: intent -> next node name."""
        return {
            INTENT_PROFILE: "roadmap",
            INTENT_ROADMAP: "roadmap",
            INTENT_TASKS: "tracker",
            INTENT_PROGRESS: "tracker",
            INTENT_SETTINGS: "settings",
            INTENT_GENERAL: "respond",
        }.get(state.get("intent"), "respond")

    _CHECKPOINTER_CM = None  # the entered saver context manager (kept alive)

    def _get_checkpointer():
        """Build the graph's memory (checkpointer), or None.

        Postgres when DATABASE_URL is a Postgres URL (the LangGraph
        Postgres checkpointer tables — SRS §3.3.1); otherwise an
        in-memory SQLite checkpointer, so the demo runs with no
        Postgres at all. Any failure (no server, no permission)
        returns None, and the graph runs without memory rather than
        breaking chat. Never raises. (In langgraph 1.x,
        from_conn_string returns a context manager, so it is entered
        once here and the manager is kept in a global — closing it
        would close the checkpointer's connection.)
        """
        global _CHECKPOINTER_CM
        import os

        database_url = os.environ.get("DATABASE_URL", "")
        if database_url.startswith("postgres"):
            try:
                from langgraph.checkpoint.postgres import PostgresSaver

                _CHECKPOINTER_CM = PostgresSaver.from_conn_string(
                    database_url)
                saver = _CHECKPOINTER_CM.__enter__()
                saver.setup()  # creates the checkpointer tables
                return saver
            except Exception:
                pass  # no Postgres to reach: fall through to SQLite
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver

            _CHECKPOINTER_CM = SqliteSaver.from_conn_string(":memory:")
            return _CHECKPOINTER_CM.__enter__()
        except Exception:
            pass
        try:
            return MemorySaver()
        except Exception:
            return None

    _GRAPH = None  # built lazily on first use, then reused

    def _get_graph():
        """Build (once) and return the compiled StateGraph, or None."""
        global _GRAPH
        if _GRAPH is not None:
            return _GRAPH
        try:
            graph = StateGraph(ChatState)
            graph.add_node("supervisor", _lg_supervisor)
            graph.add_node("roadmap", _lg_roadmap)
            graph.add_node("tracker", _lg_tracker)
            graph.add_node("settings", _lg_settings)
            graph.add_node("respond", _lg_respond)
            graph.add_edge(START, "supervisor")
            graph.add_conditional_edges("supervisor", _lg_route, {
                "roadmap": "roadmap",
                "tracker": "tracker",
                "settings": "settings",
                "respond": "respond",
            })
            for node in ("roadmap", "tracker",
                         "settings", "respond"):
                graph.add_edge(node, END)
            _GRAPH = graph.compile(checkpointer=_get_checkpointer())
        except Exception:
            _GRAPH = False  # do not retry a broken build every turn
        return _GRAPH or None


def _run_via_graph(user, state):
    """Run one turn through the LangGraph StateGraph.

    Receives: a User + the plain working state (with "user" set).
    Returns: the finished state dict, or None when LangGraph is not
    available or the graph call failed — the caller then runs the
    plain-function route instead. The thread id is one per user AND
    session, so the checkpointer keeps each conversation's graph
    memory separate (one thread per user used to be enough, when
    there was only one conversation).
    """
    if not _LANGGRAPH_OK:
        return None
    graph = _get_graph()
    if graph is None:
        return None
    try:
        graph_state = {
            "user_id": user.id,
            "text": state["text"],
            "intent": state["intent"],
            "language": state["language"],
            "reply": state["reply"],
            "roadmap_id": state.get("roadmap_id"),
            "answered_by": state.get("answered_by"),
            "confirmation": state.get("confirmation"),
            "options": state.get("options"),
            "sources": state.get("sources") or [],
            "requested_model": state.get("requested_model"),
            "thinking_level": state.get("thinking_level", "medium"),
            "llm_error": state.get("llm_error", False),
            "offline": state.get("offline", False),
            "session_id": state.get("session_id"),
            "onboarding_gate": state.get("onboarding_gate", False),
            "unclear": state.get("unclear", False),
        }
        session_id = state.get("session_id") or "default"
        result = graph.invoke(
            graph_state,
            config={"configurable": {
                "thread_id": f"user-{user.id}-session-{session_id}"}},
        )
        state["intent"] = result.get("intent", state["intent"])
        state["language"] = result.get("language", state["language"])
        state["onboarding_gate"] = result.get("onboarding_gate", False)
        state["unclear"] = result.get("unclear", False)
        state["reply"] = result.get("reply", "")
        state["roadmap_id"] = result.get("roadmap_id")
        state["answered_by"] = result.get("answered_by")
        state["confirmation"] = result.get("confirmation")
        state["options"] = result.get("options")
        state["sources"] = result.get("sources") or []
        state["llm_error"] = result.get("llm_error", False)
        state["offline"] = result.get("offline", False)
        return state
    except Exception:
        return None  # graph failed: caller falls back to plain nodes
