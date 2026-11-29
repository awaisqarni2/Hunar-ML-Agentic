"""Hunar agents package (CONTRACT §4).

What it does: the chat brain — supervisor routing, roadmap and
tracker nodes, the SmartLocal/offline LLM wrapper, and the tools
the nodes use. The graph is a real LangGraph StateGraph in
graph.py (with a plain-function fallback when LangGraph is not
there). Three agents, not four: supervisor, roadmap, tracker.
The old Portfolio agent is removed — its job (profile building
from chat, CV skills, the profile card) now belongs to the
Roadmap agent (agents/profile_intake.py, agents/roadmap.py).
Receives: a User object + chat text (via graph.run_chat).
Returns: a reply string, an intent, and the built roadmap's JSON
when a roadmap was built on this turn (else None).
"""
