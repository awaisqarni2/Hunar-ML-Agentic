"""Decide whether an answer needs latest web evidence."""
from .lang.normaliser import normalise

FRESH_WORDS = {"latest", "today", "news", "price", "version", "2026", "new",
               "trending", "aaj", "naya", "nai", "abhi", "khabar", "saal"}


def needs_latest(text, volatility="medium"):
    words = set(normalise(text).split())
    if words & FRESH_WORDS:
        return True
    return volatility == "fast"
