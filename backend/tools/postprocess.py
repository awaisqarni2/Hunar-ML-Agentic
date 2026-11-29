"""Post-process model text before learners see it.

Python substitutes verified placeholders and strips any URL that did
not come from tool results. The model is never trusted with links or
numbers.
"""
import re

_URL_RE = re.compile(r"https?://\S+")
_PLACEHOLDER_RE = re.compile(r"\[\[(video|doc|stat):([^\]]+)\]\]")


def clean_model_text(text, verified=None):
    verified = verified or {}
    allowed_urls = set(verified.get("urls", []))

    def replace_placeholder(match):
        kind, key = match.group(1), match.group(2)
        return str(verified.get(kind, {}).get(key, ""))

    cleaned = _PLACEHOLDER_RE.sub(replace_placeholder, str(text or ""))
    cleaned = _URL_RE.sub(lambda m: m.group(0) if m.group(0) in allowed_urls else "", cleaned)
    return " ".join(cleaned.split()).strip()
