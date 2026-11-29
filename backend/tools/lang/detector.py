"""Detect English vs Roman Urdu with transparent word lists."""
from .normaliser import normalise

ROMAN_URDU_WORDS = {"hai", "kya", "seekhna", "chahiye", "mujhe", "kaise", "mein",
                    "aur", "bhi", "nahi", "aaj", "naya", "karna", "hoga"}


def detect_language(text):
    words = set(normalise(text).split())
    hits = len(words & ROMAN_URDU_WORDS)
    if hits >= 2 or (hits == 1 and len(words) <= 5):
        return "ur_rom"
    return "en"
