"""Build a clean pretraining corpus from allowed human-written text.

No AI-generated text is created here. The script only cleans, dedupes,
language-tags, and splits text that the team scraped or downloaded
under a recorded license.
"""
import hashlib
import html
import json
import re
from collections import Counter
from pathlib import Path

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_URDU_SCRIPT_RE = re.compile(r"[\u0600-\u06FF]")
_ROMAN_URDU_WORDS = {
    "hai", "hain", "karna", "karo", "seekhna", "seekho", "mujhe", "mera",
    "meri", "aap", "tum", "yeh", "woh", "aur", "ke", "ki", "ka", "se",
    "mein", "par", "bhi", "nahi", "chahiye", "kaise", "kya", "roadmap",
}

# Human-written sources only. FineWeb-Edu is deliberately not listed:
# its filter used AI annotations, so plain FineWeb avoids that debate.
DATASET_SOURCES = [
    {"name": "FineWeb", "license": "ODC-By 1.0", "role": "English web text", "mix": "55-60% with Wikipedia"},
    {"name": "English Wikipedia", "license": "CC BY-SA", "role": "Clean English", "mix": "with FineWeb"},
    {"name": "CC-100 ur_rom", "license": "Common Crawl terms", "role": "Roman Urdu web text", "mix": "25-30% with transliterated Urdu"},
    {"name": "Urdu Wikipedia", "license": "CC BY-SA", "role": "Transliterate to Roman Urdu", "mix": "with CC-100 ur_rom"},
    {"name": "RomanUrdu-NLP-Sentiment-Corpus", "license": "Apache-2.0", "role": "Roman Urdu fluency", "mix": "small upsample only"},
    {"name": "The Stack permissive slice", "license": "per-file MIT/Apache/BSD only", "role": "Technical text", "mix": "about 10%"},
    {"name": "Hunar KB documents", "license": "team-written", "role": "Roadmap grounding", "mix": "at most 2%"},
]
SFT_SOURCES = [
    {"name": "Hunar KB task variants", "license": "team-written", "role": "Roadmap SFT"},
    {"name": "Dolly-15k", "license": "CC BY-SA 3.0", "role": "Human instruction SFT"},
    {"name": "OASST1 English subset", "license": "Apache-2.0", "role": "Human chat SFT"},
]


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
    if len(topics) <= 1:
        # One-topic corpora still need training rows: hold out every Nth doc.
        for i, doc in enumerate(documents):
            (holdout if i % holdout_every == 0 else train).append(doc)
        return train, holdout
    held_topics = {topic for i, topic in enumerate(topics) if i % holdout_every == 0}
    for doc in documents:
        (holdout if doc.get("topic", "") in held_topics else train).append(doc)
    return train, holdout


def kb_texts(roadmaps):
    """Plain texts from KB roadmaps for tokenizer/smoke training."""
    texts = []
    for roadmap in roadmaps or []:
        title = (roadmap.get("title") or {}).get("en", "")
        goal = (roadmap.get("description") or {}).get("en", "")
        for phase in roadmap.get("phases") or []:
            phase_desc = (phase.get("description") or {}).get("en", "")
            for module in phase.get("modules") or []:
                module_title = (module.get("title") or {}).get("en", "")
                desc = (module.get("description") or {}).get("en", "")
                topics = " ".join(
                    f"{(topic.get('title') or {}).get('en', '')}: {(topic.get('description') or {}).get('en', '')}"
                    for topic in module.get("topics") or [])
                video_titles = ", ".join(str(video.get("title") or "") for video in module.get("videos") or [])
                texts.append(f"{title}. {goal} {phase_desc} {module_title}. {desc} Topics: {topics}. Videos: {video_titles}.")
    return [clean_text(text) for text in texts if clean_text(text)]


def detect_language_simple(text):
    """Small explainable language tagger for corpus cleaning."""
    clean = clean_text(text)
    if _URDU_SCRIPT_RE.search(clean):
        return "ur"
    words = [word.strip(".,!?;:()[]{}\"'").lower() for word in clean.split()]
    score = sum(1 for word in words if word in _ROMAN_URDU_WORDS)
    return "ur_rom" if score >= 2 else "en"


def load_documents(paths):
    """Load .txt and .jsonl files into {text, source, topic, language} rows."""
    documents = []
    for raw_path in paths or []:
        path = Path(raw_path)
        files = sorted(path.rglob("*")) if path.is_dir() else [path]
        for file in files:
            if file.suffix == ".txt":
                documents.append({"text": file.read_text(encoding="utf-8", errors="ignore"),
                                  "source": str(file), "topic": file.stem})
            elif file.suffix == ".jsonl":
                for line in file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    text = row.get("text") or row.get("content") or ""
                    if text:
                        documents.append({"text": text, "source": str(file),
                                          "topic": row.get("topic", file.stem),
                                          "language": row.get("language")})
    return documents


def build_corpus(documents, min_words=20):
    """Clean, language-tag, dedupe, and split corpus documents."""
    cleaned = []
    for doc in documents or []:
        text = clean_text(doc.get("text", ""))
        if len(text.split()) < min_words:
            continue
        cleaned.append({**doc, "text": text,
                        "language": doc.get("language") or detect_language_simple(text),
                        "topic": doc.get("topic") or doc.get("source", "corpus")})
    deduped = dedupe_documents(cleaned)
    train, holdout = split_by_topic(deduped)
    return train, holdout


def corpus_stats(documents):
    """Word/language counts used in the training report."""
    languages = Counter()
    words = 0
    for doc in documents or []:
        words += len(str(doc.get("text", "")).split())
        languages[doc.get("language") or detect_language_simple(doc.get("text", ""))] += 1
    return {"documents": len(documents or []), "words": words, "languages": dict(languages)}


def write_jsonl(documents, path):
    Path(path).write_text("\n".join(json.dumps(doc, ensure_ascii=False) for doc in documents) + "\n", encoding="utf-8")
    return str(path)
