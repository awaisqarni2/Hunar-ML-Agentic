"""Build a clean pretraining corpus from allowed human-written text.

No AI-generated text is created here. The script only cleans, dedupes,
language-tags, and splits text that the team scraped or downloaded
under a recorded license.
"""
import hashlib
import html
import re

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def clean_text(text):
    text = html.unescape(_TAG_RE.sub(" ", text or ""))
    return _SPACE_RE.sub(" ", text).strip()


def shingle_hash(text, size=8):
    words = clean_text(text).lower().split()
    shingles = {" ".join(words[i:i + size]) for i in range(max(0, len(words) - size + 1))}
    return hashlib.sha256("|".join(sorted(shingles)).encode()).hexdigest()


def dedupe_documents(documents):
    seen, kept = set(), []
    for doc in documents:
        key = shingle_hash(doc.get("text", ""))
        if key in seen:
            continue
        seen.add(key)
        kept.append({**doc, "text": clean_text(doc.get("text", ""))})
    return kept


def split_by_topic(documents, holdout_every=20):
    """Hold out whole topics/goals, not random rows, for honest evaluation."""
    train, holdout = [], []
    topics = sorted({doc.get("topic", "") for doc in documents})
    held_topics = {topic for i, topic in enumerate(topics) if i % holdout_every == 0}
    for doc in documents:
        (holdout if doc.get("topic", "") in held_topics else train).append(doc)
    return train, holdout


def kb_texts(roadmaps):
    """Plain texts from KB roadmaps for tokenizer/smoke training."""
    texts = []
    for roadmap in roadmaps or []:
        title = (roadmap.get("title") or {}).get("en", "")
        for phase in roadmap.get("phases") or []:
            for module in phase.get("modules") or []:
                module_title = (module.get("title") or {}).get("en", "")
                desc = (module.get("description") or {}).get("en", "")
                topics = ", ".join((topic.get("title") or {}).get("en", "") for topic in module.get("topics") or [])
                texts.append(f"{title}. {module_title}. {desc} Topics: {topics}.")
    return [clean_text(text) for text in texts if clean_text(text)]
