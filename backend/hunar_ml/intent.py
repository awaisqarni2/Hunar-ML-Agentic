"""Trainable intent classification for Hunar chat.

Model choice: multinomial Naive Bayes over word counts. It is small,
fast, explainable in viva, and easy to retrain from the JSON examples
in ``data/intent_examples.json``. The training script writes a JSON
artifact; at runtime this module loads that artifact when present and
otherwise trains the same model in memory from the seed examples.
"""

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from .text import tokenize

LABELS = ("ROADMAP", "TASKS", "PROGRESS", "PROFILE", "SETTINGS", "GENERAL")
DATA_DIR = Path(__file__).resolve().parent / "data"
EXAMPLES_PATH = DATA_DIR / "intent_examples.json"
MODEL_PATH = DATA_DIR / "intent_model.json"

_ROLE_TOPIC_RE = re.compile(
    r"^\s*(what|how|why|explain|tell me|describe)\b.*\b(do|does|is|are|work|works|mean|means)\b",
    re.IGNORECASE,
)
_EXPLICIT_ROADMAP_BUILD_RE = re.compile(
    r"(?<![a-z-])\b(?:build|create|make|generate|change|replace|update|rebuild|customize|customise)\b.*\b(?:roadmap|plan|study plan)\b|"
    r"(?<![a-z-])\b(?:i want to become|become a|become an|want to be a|want to be an)\b|"
    r"(?<![a-z-])\b(?:roadmap\s+for|make\s+my\s+plan\s+to\s+become)\b",
    re.IGNORECASE,
)
_GREETING_PHRASE = (
    r"(?:"
    r"hi+|hello+|hey+|hlo+|yo+|sup+|greetings|"
    r"how\s+(?:are|r)\s+(?:you|u)(?:\s+today|\s+doing)?|"
    r"how(?:'s|\s+is)\s+it\s+going|"
    r"what(?:'s|\s+is)\s+up|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|"
    r"good\s+(?:morning|afternoon|evening|night)|"
    r"thanks?(?:\s+you|\s+a\s+lot)?|thank\s+you(?:\s+so\s+much)?|"
    r"bye+|goodbye|see\s+you|"
    r"salam+|as+alam(?:\s*o\s*alaikum|\s*u\s*alaikum|\s*alaikum)?|aoa|wslm|wa\s*alaikum(?:\s+assalam)?|"
    r"(?:ap|aap)\s+(?:kesy|kaisy|kaise|kese)\s+(?:ho|hain|hen|h)|"
    r"(?:kesy|kaisy|kaise|kese)\s+(?:ho|hain|hen)|"
    r"(?:kya|kia)\s+(?:haal|hal)(?:\s+(?:hai|h|hain|chaal))?|"
    r"(?:sab\s+)?(?:theek|thik)\s+(?:ho|hai|hain)|"
    r"shukriya|jazakallah|allah\s+hafiz|khuda\s+hafiz"
    r")"
)
_GREETING_ADDRESS = r"(?:\s+(?:hunar|there|bhai|yaar|yar|sir|bro|friend))?"
_CASUAL_GREETING_RE = re.compile(
    rf"^\s*{_GREETING_PHRASE}{_GREETING_ADDRESS}(?:[\s,!?.-]+{_GREETING_PHRASE}{_GREETING_ADDRESS}){{0,3}}[\s?!.,]*$",
    re.IGNORECASE,
)
_GENERAL_QA_OR_CODING_RE = re.compile(
    r"\b(?:write\s+(?:a|an|me)?\s*(?:short\s+)?(?:python|js|javascript|sql|bash|code|function|script|snippet)|"
    r"code\s+example|python\s+(?:snippet|code|script)|javascript\s+snippet|sql\s+query|scikit-learn|"
    r"difference\s+between|compare\b.*\bvs\b|explain\s+why|"
    r"how\s+many\s+hours\s+(?:per|a)\s+week|total\s+(?:study\s+)?hours|kitne\s+ghante|"
    r"official\b.*\b(?:url|link|exam|registration)|registration\s+(?:url|link)|"
    r"(?:quiz|test)\b.*\b\d{1,3}\s*%|\b\d{1,3}\s*%\s*(?:aaya|score|marks)|"
    r"aglay\s+module|guide\s+karein|samjhao|smjhao|btao|batao|farq|kya\s+hota|kia\s+hota)\b",
    re.IGNORECASE,
)
_ROADMAP_REQUEST_RE = _EXPLICIT_ROADMAP_BUILD_RE


def load_examples():
    """Load seed examples as [(label, text), ...]."""
    data = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    examples = []
    for label, texts in data.items():
        for text in texts:
            examples.append((label, text))
    return examples


def train_naive_bayes(examples):
    """Train a multinomial Naive Bayes model and return a JSON-safe dict."""
    label_counts = Counter()
    word_counts = defaultdict(Counter)
    vocab = set()
    for label, text in examples:
        label_counts[label] += 1
        tokens = tokenize(text)
        vocab.update(tokens)
        word_counts[label].update(tokens)
    total_docs = sum(label_counts.values()) or 1
    vocab_size = len(vocab) or 1
    model = {
        "labels": list(LABELS),
        "vocab_size": vocab_size,
        "label_log_prior": {},
        "word_log_prob": {},
        "default_log_prob": {},
        "trained_examples": len(examples),
    }
    for label in LABELS:
        docs = label_counts.get(label, 0)
        model["label_log_prior"][label] = math.log((docs + 1) / (total_docs + len(LABELS)))
        counts = word_counts.get(label, Counter())
        total_words = sum(counts.values())
        denom = total_words + vocab_size
        model["default_log_prob"][label] = math.log(1 / denom)
        model["word_log_prob"][label] = {
            word: math.log((count + 1) / denom)
            for word, count in counts.items()
        }
    return model


def load_model():
    """Load the trained artifact, or train from seed examples in memory."""
    try:
        if MODEL_PATH.exists():
            return json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return train_naive_bayes(load_examples())


_MODEL = None


def get_model():
    global _MODEL
    if _MODEL is None:
        _MODEL = load_model()
    return _MODEL


def predict_intent(text, model=None):
    """Predict one coarse intent label for a chat message."""
    model = model or get_model()
    tokens = tokenize(text)
    best_label = "GENERAL"
    best_score = None
    for label in model.get("labels", LABELS):
        score = model["label_log_prior"].get(label, 0.0)
        word_probs = model["word_log_prob"].get(label, {})
        default = model["default_log_prob"].get(label, -10.0)
        for token in tokens:
            score += word_probs.get(token, default)
        if best_score is None or score > best_score:
            best_label = label
            best_score = score
    return best_label


def classify_intent(text, previous_message=""):
    """Classify a message into ROADMAP/TASKS/PROGRESS/PROFILE/SETTINGS/GENERAL.

    Two plain rules protect the known Hunar edge cases: a question
    about a role/topic is GENERAL, while an explicit build/become/learn
    request is ROADMAP. The Naive Bayes model handles the rest.
    """
    raw = str(text or "").strip()
    lowered = raw.lower()
    if not raw or not tokenize(raw):
        return "GENERAL"
    if _CASUAL_GREETING_RE.match(raw):
        return "GENERAL"
    has_explicit_roadmap = bool(_EXPLICIT_ROADMAP_BUILD_RE.search(raw))
    if _GENERAL_QA_OR_CODING_RE.search(raw) and not re.search(
        r"\b(?:build|create|make|generate|replace|update)\b.*\b(?:roadmap|study plan)\b",
        lowered,
    ):
        return "GENERAL"
    if has_explicit_roadmap:
        return "ROADMAP"
    if any(p in lowered for p in ("today", "task", "mark done", "next task", "finished today's")):
        return "TASKS"
    if any(p in lowered for p in ("progress", "streak", "how am i doing", "behind schedule", "weekly report")):
        return "PROGRESS"
    if any(p in lowered for p in ("daily minutes", "study time", "timezone", "language to", "hours daily", "minutes daily")) and not _GENERAL_QA_OR_CODING_RE.search(raw):
        return "SETTINGS"
    if any(p in lowered for p in ("my name is", "i know ", "i am a beginner", "my goal is", "update my skills")):
        return "PROFILE"
    if _ROLE_TOPIC_RE.search(raw) and "roadmap" not in lowered:
        return "GENERAL"
    if previous_message and raw.lower() in {"yes", "ok", "okay", "sure", "build it", "do it"}:
        return classify_intent(previous_message)
    return predict_intent(raw)


def _detect_sentiment(text):
    lowered = str(text or "").lower()
    if any(w in lowered for w in ("frustrated", "angry", "stuck", "not working")):
        return "frustrated"
    if any(w in lowered for w in ("confused", "don't understand", "do not understand", "hard")):
        return "confused"
    if any(w in lowered for w in ("worried", "anxious", "scared", "nervous")):
        return "anxious"
    if any(w in lowered for w in ("overwhelmed", "too much", "can't cope", "cannot cope")):
        return "overwhelmed"
    if any(w in lowered for w in ("excited", "ready", "let's go", "lets go", "motivated")):
        return "motivated"
    return "neutral"


def extract_profile_updates(text):
    """Extract only profile facts explicitly stated in this message."""
    raw = str(text or "")
    lowered = raw.lower()
    updates = {"goal": "", "level": "", "skills": [], "daily_minutes": None, "about": ""}
    if not (_GENERAL_QA_OR_CODING_RE.search(raw) and not re.search(r"\b(?:roadmap|become|goal is)\b", lowered)):
        goal_match = re.search(
            r"(?<![a-z-])\b(?:i want to become|become a|become an|goal is|want to be a|want to be an)\s+([a-z][a-z /-]{2,40})",
            lowered,
        )
        if goal_match:
            updates["goal"] = goal_match.group(1).strip(" .")
    if "beginner" in lowered:
        updates["level"] = "beginner"
    elif "intermediate" in lowered:
        updates["level"] = "intermediate"
    elif "advanced" in lowered:
        updates["level"] = "advanced"
    minutes = re.search(r"(\d{1,3})\s*(?:minutes|min)\b", lowered)
    hours = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours|hour|hrs)\b", lowered)
    if minutes:
        updates["daily_minutes"] = int(minutes.group(1))
    elif hours:
        updates["daily_minutes"] = int(float(hours.group(1)) * 60)
    skill_words = ("python", "sql", "excel", "javascript", "html", "css", "react", "django", "java", "c++", "git")
    updates["skills"] = [s for s in skill_words if s in lowered]
    return updates


def classify_chat_brain(text, *, has_roadmap=False):
    """Return the Chat Brain JSON shape used by agents/chat_brain.py."""
    raw = str(text or "").strip()
    lowered = raw.lower()
    coarse = classify_intent(raw)
    if any(p in lowered for p in ("show my roadmap", "view my roadmap", "open roadmap", "my roadmap")) and has_roadmap:
        intent, action = "VIEW_ROADMAP", "view_roadmap"
    elif any(p in lowered for p in ("today", "what should i do today", "today's tasks")):
        intent, action = "VIEW_TODAY", "view_today"
    elif coarse == "ROADMAP":
        intent, action = "BUILD_ROADMAP", "build_roadmap"
    elif coarse == "PROFILE":
        intent, action = "UPDATE_PROFILE", "update_profile"
    elif coarse in {"TASKS", "PROGRESS"}:
        intent, action = "COACH", "coach"
    else:
        intent, action = "GENERAL", "answer"
    needs_live = any(w in lowered for w in ("latest", "salary", "job market", "official docs", "compare", "vs", "news"))
    return {
        "intent": intent,
        "sentiment": _detect_sentiment(raw),
        "underlying_need": "User needs a clear next step." if intent != "GENERAL" else "User needs a direct answer.",
        "profile_updates": extract_profile_updates(raw),
        "needs_live_info": bool(needs_live),
        "search_query": raw[:140] if needs_live else "",
        "action": action,
    }
