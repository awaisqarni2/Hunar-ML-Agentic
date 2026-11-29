"""Small transparent router for chat intents.

The trained classifier can replace the scoring table later; the
contract stays the same: return an intent and whether tools are safer.
"""
from .freshness import needs_latest
from .lang.normaliser import normalise

INTENT_WORDS = {
    "NEW_ROADMAP": {"roadmap", "become", "seekhna", "plan"},
    "FIND_VIDEO": {"video", "videos", "youtube"},
    "NEWS": {"news", "khabar", "latest", "aaj"},
    "TASK/PROGRESS": {"today", "task", "progress", "streak"},
    "TEACH_TOPIC": {"teach", "explain", "samjhao", "seekhna"},
}


def route(text):
    words = set(normalise(text).split())
    best, score = "CHAT", 0
    for intent, hints in INTENT_WORDS.items():
        hits = len(words & hints)
        if hits > score:
            best, score = intent, hits
    return {"intent": best, "needs_latest": needs_latest(text), "use_tools": best != "CHAT"}
