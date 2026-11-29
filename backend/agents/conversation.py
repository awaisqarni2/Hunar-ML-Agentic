"""Conversation state: sticky routing + handoff brokerage (v2 spec §3).

What it does: the database-backed store behind the Supervisor's
get_conversation_state / set_conversation_state tools. One
ConversationState row per user (chat/models.py) holds:
  active_agent — "roadmap" / "tracker" / "" (none: Supervisor talks)
  awaiting     — what that agent waits for ("skills", "cv_confirmation",
                 "handoff_confirmation", ...)
  pending_handoff — the handoff dict (agents/contract.py) waiting
                 for the user to confirm
  handoff_declined_at — when the user last said no to a roadmap
                 update, so the Tracker does not ask again for 3 days
Why the database, not memory: a page refresh must not lose the
fact that the Tracker is mid-check-in, or a pending "shall I ask
the Roadmap coach?" question. No chat text is stored here — only
agent names, short keys, and the small handoff payload.
Receives: a User (+ optional ChatSession). Returns: plain dicts.
"""
from datetime import timedelta

from django.utils import timezone

from . import _models
from .contract import make_handoff

# Spec section 5.7: after the user declines a roadmap update, the
# Tracker waits this long before offering again. Never nag daily.
RECHECK_AFTER_DECLINE_DAYS = 3


def _row(user, session=None, create=False):
    """Load the user's ConversationState row (or None).

    Receives: a User, optional ChatSession, create=True to make the
    row when there is none. Returns: the row or None. Never raises:
    a missing table in an old database reads as "no state".
    """
    try:
        ConversationState = _models.model("chat", "ConversationState")
        if ConversationState is None:
            return None
        if create:
            row, _ = ConversationState.objects.get_or_create(user=user)
            if session is not None and row.session_id != session.id:
                row.session = session
                row.save(update_fields=["session"])
            return row
        return ConversationState.objects.filter(user=user).first()
    except Exception:
        return None


def get_conversation_state(user, session=None):
    """The conversation state as a plain dict (spec tool).

    Receives: a User (+ optional session). Returns:
    {active_agent, awaiting, pending_handoff, handoff_declined_at}
    — active_agent/awaiting are "" when nothing is waiting, so the
    Supervisor answers the next message itself. A row tied to a
    DIFFERENT session does not count: each chat thread keeps its
    own sticky agent.
    """
    row = _row(user, session=session)
    if row is None:
        return {"active_agent": None, "awaiting": None,
                "pending_handoff": None, "handoff_declined_at": None}
    if session is not None and row.session_id is not None \
            and row.session_id != session.id:
        return {"active_agent": None, "awaiting": None,
                "pending_handoff": None, "handoff_declined_at": None}
    return {
        "active_agent": row.active_agent or None,
        "awaiting": row.awaiting or None,
        "pending_handoff": dict(row.pending_handoff or {}) or None,
        "handoff_declined_at": row.handoff_declined_at,
    }


def set_conversation_state(user, active_agent=None, awaiting=None,
                           session=None):
    """Set which agent the conversation is stuck with (spec tool).

    Receives: a User, the agent name ("roadmap" / "tracker" / None
    to clear), what it waits for (or None), optional session.
    Returns: the plain state dict (see get_conversation_state).
    Clearing (both None) means "the Supervisor is talking again".
    """
    row = _row(user, session=session, create=True)
    if row is None:
        return {"active_agent": None, "awaiting": None,
                "pending_handoff": None, "handoff_declined_at": None}
    row.active_agent = active_agent or ""
    row.awaiting = awaiting or ""
    row.save(update_fields=["active_agent", "awaiting"])
    return get_conversation_state(user, session=session)


def clear_conversation_state(user, session=None):
    """Forget the sticky agent: the Supervisor takes over again."""
    return set_conversation_state(user, None, None, session=session)


def store_pending_handoff(user, handoff, session=None):
    """Park a handoff until the user confirms it (spec §3.5).

    Receives: a User + a handoff dict from contract.make_handoff.
    The Supervisor asks the user first; only a "yes" routes to the
    target agent (see confirm_pending_handoff). While parked, the
    conversation waits on "handoff_confirmation". Returns: the
    plain state dict.
    """
    row = _row(user, session=session, create=True)
    if row is None:
        return get_conversation_state(user, session=session)
    row.pending_handoff = dict(handoff or {})
    row.active_agent = ""
    row.awaiting = "handoff_confirmation"
    row.save(update_fields=["pending_handoff", "active_agent",
                            "awaiting"])
    return get_conversation_state(user, session=session)


def confirm_pending_handoff(user, session=None):
    """The user said yes: return the parked handoff and clear it.

    Receives: a User. Returns: the handoff dict, or None when no
    handoff was waiting. The caller routes to handoff["to"] with
    the payload. The state is cleared first, so the target agent
    starts fresh instead of inheriting the wait.
    """
    state = get_conversation_state(user, session=session)
    handoff = state.get("pending_handoff")
    row = _row(user, session=session)
    if row is not None:
        row.pending_handoff = {}
        row.active_agent = ""
        row.awaiting = ""
        row.save(update_fields=["pending_handoff", "active_agent",
                                "awaiting"])
    return handoff


def decline_pending_handoff(user, session=None):
    """The user said no: drop the handoff, note when (3-day rule).

    Receives: a User. Returns: None. The declined time is stamped
    so the Tracker knows not to offer a roadmap update again for
    RECHECK_AFTER_DECLINE_DAYS — and the state is cleared, so the
    Supervisor just keeps supporting the user.
    """
    row = _row(user, session=session, create=True)
    if row is None:
        return
    row.pending_handoff = {}
    row.active_agent = ""
    row.awaiting = ""
    row.handoff_declined_at = timezone.now()
    row.save(update_fields=["pending_handoff", "active_agent",
                            "awaiting", "handoff_declined_at"])


def handoff_declined_recently(user, session=None):
    """True when the user declined a roadmap update in the last 3 days.

    Receives: a User. Returns: True when handoff_declined_at is
    within RECHECK_AFTER_DECLINE_DAYS — the Tracker must not offer
    again yet. Never raises (no row reads as "not declined").
    """
    state = get_conversation_state(user, session=session)
    declined_at = state.get("handoff_declined_at")
    if declined_at is None:
        return False
    return (timezone.now() - declined_at
            < timedelta(days=RECHECK_AFTER_DECLINE_DAYS))


def request_roadmap_update(user, reason, performance_summary, session=None):
    """Build the Tracker's roadmap-update handoff (spec tool).

    Receives: a User, the reason the user gave (plain words), and
    the performance summary dict from tracker.compute_performance.
    Returns: the handoff dict. This only BUILDS the handoff — it
    does not send it: the caller must store it with
    store_pending_handoff and ask the user first (see
    tracker.handle_weak_performance). Only after the user says yes
    does confirm_pending_handoff release it to the Roadmap agent.
    """
    return make_handoff(
        to="roadmap",
        reason=reason or "weak performance",
        requires_user_confirmation=True,
        payload={"performance_summary": dict(performance_summary or {}),
                 "user_reason": reason or ""},
    )
