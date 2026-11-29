"""Agent message contract (v2 spec section 6).

What it does: one small shared helper that builds and checks the
AgentResponse JSON every agent returns inside the agent layer:

    {"agent": "supervisor | roadmap | tracker",
     "status": "needs_user_input | completed | handoff_requested | error",
     "message_to_user": "...",
     "awaiting": "what the agent waits for, or None",
     "handoff": {"to": "roadmap | tracker | None",
                 "reason": "...",
                 "requires_user_confirmation": True,
                 "payload": {...}},
     "state_changes": ["profile_updated", ...]}

Why a helper, not a free-form dict: the Supervisor routes on
`status` + `handoff`, so a typo in either string used to mean a
handoff silently never happened. The builder refuses bad agent /
status names (raises ValueError) instead of building a broken
reply. The contract lives INSIDE the agent layer only — the chat
HTTP response stays exactly {reply, intent, roadmap, answered_by,
confirmation, options, llm_error, offline}, so the frontend and
the existing tests never see it change.
Receives: plain values. Returns: plain dicts (JSON-safe).
Pure Python — no Django, no LLM — so plain unit tests can import it.
"""
from copy import deepcopy

# The only three agents in v2. There is no "portfolio" agent any
# more: its work (profile building, CV parsing, profile card) is
# owned by the Roadmap agent (spec section 4).
AGENTS = ("supervisor", "roadmap", "tracker")

# What an agent's reply can mean for the conversation.
STATUSES = ("needs_user_input", "completed", "handoff_requested", "error")

# Handoff targets: an agent only ever hands off TO a specialist.
# The Supervisor itself is never a handoff target — it is the broker.
HANDOFF_TARGETS = ("roadmap", "tracker", None)

# State-change words agents may report (spec section 6 examples).
STATE_CHANGES = ("profile_updated", "roadmap_saved", "tasks_marked",
                 "report_generated", "skill_updated",
                 "roadmap_revision_requested", "handoff_declined")


def make_handoff(to=None, reason="", requires_user_confirmation=True,
                 payload=None):
    """Build one handoff dict (spec section 5/6).

    Receives: the target agent ("roadmap" / "tracker" / None), a
    plain reason, whether the user must confirm first (always True
    for roadmap updates — a roadmap change never happens without
    the user saying yes), and a small payload dict (intent,
    performance summary, user reason — never large copied text;
    agents share data through the database, not the payload).
    Returns: the handoff dict. Raises ValueError on a bad target.
    """
    if to not in HANDOFF_TARGETS:
        raise ValueError(f"bad handoff target: {to!r} "
                         f"(must be one of {HANDOFF_TARGETS})")
    return {
        "to": to,
        "reason": reason or "",
        "requires_user_confirmation": bool(requires_user_confirmation),
        "payload": deepcopy(payload) if payload else {},
    }


def build_agent_response(agent, status, message_to_user, awaiting=None,
                         handoff=None, state_changes=None):
    """Build one AgentResponse dict, checked against the contract.

    Receives: agent name, status, the message for the user, what the
    agent is waiting for (or None), a handoff dict from make_handoff
    (or None), and a list of state-change words. Returns: the
    response dict. Raises ValueError when the agent or status is
    not in the contract, or a handoff is requested with no target.
    """
    if agent not in AGENTS:
        raise ValueError(f"bad agent: {agent!r} (must be one of {AGENTS})")
    if status not in STATUSES:
        raise ValueError(f"bad status: {status!r} "
                         f"(must be one of {STATUSES})")
    if handoff is None:
        handoff = make_handoff()
    if status == "handoff_requested" and not handoff.get("to"):
        raise ValueError("handoff_requested needs handoff.to set")
    changes = list(state_changes or [])
    for change in changes:
        if change not in STATE_CHANGES:
            raise ValueError(f"bad state change: {change!r} "
                             f"(must be one of {STATE_CHANGES})")
    return {
        "agent": agent,
        "status": status,
        "message_to_user": message_to_user or "",
        "awaiting": awaiting,
        "handoff": handoff,
        "state_changes": changes,
    }


def is_valid_agent_response(data):
    """True when a dict follows the AgentResponse contract.

    Receives: any value. Returns: True only when it is a dict with
    a valid agent + status, a message string, and a handoff dict
    with a valid target. Never raises — bad input is just invalid.
    """
    if not isinstance(data, dict):
        return False
    if data.get("agent") not in AGENTS:
        return False
    if data.get("status") not in STATUSES:
        return False
    if not isinstance(data.get("message_to_user"), str):
        return False
    handoff = data.get("handoff")
    if not isinstance(handoff, dict):
        return False
    if handoff.get("to") not in HANDOFF_TARGETS:
        return False
    if data.get("status") == "handoff_requested" and not handoff.get("to"):
        return False
    return True
