"""Compact TF-IDF + Multinomial Logistic Regression intent router (< 5 MB) + disagreement policy."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
from typing import Any

from hunar_lm.understand.normalizer import normalize_user_message

ROUTER_INTENTS: tuple[str, ...] = (
    "NEW_ROADMAP",
    "TEACH_TOPIC",
    "GENERAL_QUESTION",
    "FIND_VIDEO",
    "PROGRESS_TODAY",
    "EDIT_ROADMAP",
    "CHAT",
)

DEFAULT_ROUTER_MODEL_PATH = Path(__file__).resolve().parent / "router_model.json"

_DEFAULT_TRAINING_EXAMPLES: list[tuple[str, str]] = [
    # NEW_ROADMAP
    ("build personalised roadmap for ai engineer", "NEW_ROADMAP"),
    ("create a new career roadmap for python developer", "NEW_ROADMAP"),
    ("make me a 12 week learning plan for backend web development", "NEW_ROADMAP"),
    ("design a study plan to become a data analyst", "NEW_ROADMAP"),
    ("generate roadmap for frontend developer from scratch", "NEW_ROADMAP"),
    ("i want a career path for machine learning engineer", "NEW_ROADMAP"),
    ("help me plan my devops learning journey", "NEW_ROADMAP"),
    ("start a new cybersecurity roadmap 60 minutes daily", "NEW_ROADMAP"),
    ("build roadmap for ui ux designer beginner", "NEW_ROADMAP"),
    ("can you make a digital marketing roadmap for me", "NEW_ROADMAP"),
    ("build me a structured plan to learn duckdb analytics", "NEW_ROADMAP"),
    ("create personalised roadmap for mobile app developer", "NEW_ROADMAP"),
    ("make a roadmap", "NEW_ROADMAP"),
    ("help me learn something new", "NEW_ROADMAP"),

    # TEACH_TOPIC
    ("teach me python decorators simply", "TEACH_TOPIC"),
    ("explain async await with an example", "TEACH_TOPIC"),
    ("open topic lesson for pydantic request validation", "TEACH_TOPIC"),
    ("walk me through sql window functions step by step", "TEACH_TOPIC"),
    ("teach me gradient descent for a beginner", "TEACH_TOPIC"),
    ("give me a lesson and quiz on docker networking", "TEACH_TOPIC"),
    ("i clicked on binary search topic please teach it", "TEACH_TOPIC"),
    ("reexplain closures in simpler words i missed the quiz", "TEACH_TOPIC"),
    ("help me understand jwt authentication and test me with 3 mcqs", "TEACH_TOPIC"),
    ("explain react hooks common mistakes and worked example", "TEACH_TOPIC"),
    ("can you teach recursion with a small example", "TEACH_TOPIC"),
    ("quiz me on pandas joins", "TEACH_TOPIC"),

    # GENERAL_QUESTION
    ("what is the latest version of fastapi in 2026", "GENERAL_QUESTION"),
    ("compare uv lockfiles vs pip requirements txt", "GENERAL_QUESTION"),
    ("what is the difference between rest api and graphql", "GENERAL_QUESTION"),
    ("why do teams use postgresql instead of sqlite in production", "GENERAL_QUESTION"),
    ("what salary skills are employers asking for in devops trending now", "GENERAL_QUESTION"),
    ("explain difference between overfitting and underfitting briefly", "GENERAL_QUESTION"),
    ("is rust faster than go for microservices", "GENERAL_QUESTION"),
    ("what is current pricing for cloud gpu instances", "GENERAL_QUESTION"),
    ("how does bm25 ranking work in search", "GENERAL_QUESTION"),
    ("what does rag stand for in ai applications", "GENERAL_QUESTION"),
    ("latest python release features this year", "GENERAL_QUESTION"),

    # FIND_VIDEO
    ("find best youtube video to learn kubernetes networking", "FIND_VIDEO"),
    ("recommend 3 videos on fastapi dependencies", "FIND_VIDEO"),
    ("show me a quick overview video for sql joins", "FIND_VIDEO"),
    ("search youtube deep dive video on transformers attention", "FIND_VIDEO"),
    ("any good tutorial videos for figma auto layout", "FIND_VIDEO"),
    ("give me video links to watch on git branching", "FIND_VIDEO"),
    ("find a crash course video on linux bash scripting", "FIND_VIDEO"),
    ("looking for top youtube channels and tutorials on pytorch", "FIND_VIDEO"),

    # PROGRESS_TODAY
    ("what should i study today", "PROGRESS_TODAY"),
    ("show my today tasks and carried over topics", "PROGRESS_TODAY"),
    ("how am i doing on my learning forecast", "PROGRESS_TODAY"),
    ("what is my current streak and completion percent", "PROGRESS_TODAY"),
    ("when will i finish my roadmap at my current pace", "PROGRESS_TODAY"),
    ("mark task 2 complete for today", "PROGRESS_TODAY"),
    ("i skipped yesterday check today progress", "PROGRESS_TODAY"),
    ("show my progress tracker and remaining days", "PROGRESS_TODAY"),
    ("complete my overdue task from day 3", "PROGRESS_TODAY"),

    # EDIT_ROADMAP
    ("edit my roadmap to skip basic html module", "EDIT_ROADMAP"),
    ("change my daily study time to 45 minutes and replan", "EDIT_ROADMAP"),
    ("remove module 2 from my active roadmap", "EDIT_ROADMAP"),
    ("make my roadmap easier and extend timeline", "EDIT_ROADMAP"),
    ("add a fastapi project module to my current plan", "EDIT_ROADMAP"),
    ("rename milestone 3 in my roadmap", "EDIT_ROADMAP"),
    ("replan my roadmap schedule around my exams", "EDIT_ROADMAP"),
    ("update my roadmap difficulty to intermediate", "EDIT_ROADMAP"),

    # CHAT
    ("hello hunar how are you today", "CHAT"),
    ("hi there", "CHAT"),
    ("good morning", "CHAT"),
    ("i feel overwhelmed and missed 3 days of study", "CHAT"),
    ("i am stuck and losing motivation right now", "CHAT"),
    ("thanks that helped a lot", "CHAT"),
    ("feeling tired after work today", "CHAT"),
    ("ok got it thank you", "CHAT"),
    ("bye see you tomorrow", "CHAT"),
    ("sounds good thanks", "CHAT"),
]

# Maps model-proposed tool names to compatible router intents
TOOL_EXPECTED_INTENTS: dict[str, set[str]] = {
    "kb_lookup": {"NEW_ROADMAP", "GENERAL_QUESTION"},
    "kb_search": {"GENERAL_QUESTION", "TEACH_TOPIC", "NEW_ROADMAP"},
    "web_search": {"GENERAL_QUESTION", "NEW_ROADMAP"},
    "fetch_page": {"GENERAL_QUESTION"},
    "youtube_search_rank": {"FIND_VIDEO", "TEACH_TOPIC"},
    "get_module_details": {"EDIT_ROADMAP", "TEACH_TOPIC"},
    "get_topic_lesson": {"TEACH_TOPIC"},
    "get_today_tasks": {"PROGRESS_TODAY", "CHAT"},
    "tracker_forecast": {"PROGRESS_TODAY"},
    "calculator": {"GENERAL_QUESTION", "PROGRESS_TODAY"},
}


def _extract_features(text: str) -> list[str]:
    low = normalize_user_message(text)["normalized"].lower()
    words = re.findall(r"[a-z0-9+#]+", low)
    feats = [f"w:{w}" for w in words]
    for i in range(len(words) - 1):
        feats.append(f"b:{words[i]}_{words[i+1]}")
    padded = f" {' '.join(words)} "
    for i in range(max(0, len(padded) - 3)):
        feats.append(f"c:{padded[i:i+3]}")
    return feats


class IntentRouter:
    """Pure-Python TF-IDF + L2 Multinomial Logistic Regression classifier (< 250 KB serialized)."""

    def __init__(self, *, classes: tuple[str, ...] = ROUTER_INTENTS) -> None:
        self.classes = list(classes)
        self.vocab: dict[str, int] = {}
        self.idf: list[float] = []
        self.weights: list[list[float]] = []  # [n_classes][n_feats]
        self.bias: list[float] = []

    def _vectorize(self, text: str) -> dict[int, float]:
        feats = _extract_features(text)
        counts: dict[int, float] = {}
        for f in feats:
            idx = self.vocab.get(f)
            if idx is not None:
                counts[idx] = counts.get(idx, 0.0) + 1.0
        if not counts:
            return {}
        vec: dict[int, float] = {}
        sq = 0.0
        for idx, c in counts.items():
            val = (1.0 + math.log(c)) * self.idf[idx]
            vec[idx] = val
            sq += val * val
        norm = math.sqrt(sq) or 1.0
        return {idx: val / norm for idx, val in vec.items()}

    def fit(
        self,
        examples: list[tuple[str, str]] | None = None,
        *,
        epochs: int = 120,
        lr: float = 0.65,
        l2: float = 1e-4,
    ) -> "IntentRouter":
        data = examples or _DEFAULT_TRAINING_EXAMPLES
        class_to_idx = {c: i for i, c in enumerate(self.classes)}
        doc_feats = [_extract_features(txt) for txt, _ in data]
        df: dict[str, int] = {}
        for feats in doc_feats:
            for f in set(feats):
                df[f] = df.get(f, 0) + 1

        self.vocab = {f: i for i, f in enumerate(sorted(df.keys()))}
        n_docs = len(data)
        self.idf = [math.log((n_docs + 1.0) / (df[f] + 1.0)) + 1.0 for f in sorted(df.keys())]
        n_feats = len(self.vocab)
        n_cls = len(self.classes)
        self.weights = [[0.0] * n_feats for _ in range(n_cls)]
        self.bias = [0.0] * n_cls

        vecs = [self._vectorize(txt) for txt, _ in data]
        targets = [class_to_idx[lbl] for _, lbl in data]

        for _ in range(epochs):
            grad_w = [[self.weights[c][j] * l2 for j in range(n_feats)] for c in range(n_cls)]
            grad_b = [0.0] * n_cls
            for vec, y in zip(vecs, targets):
                logits = [self.bias[c] + sum(self.weights[c][j] * v for j, v in vec.items()) for c in range(n_cls)]
                m_log = max(logits)
                exps = [math.exp(z - m_log) for z in logits]
                s_exp = sum(exps) or 1.0
                probs = [e / s_exp for e in exps]
                for c in range(n_cls):
                    err = probs[c] - (1.0 if c == y else 0.0)
                    grad_b[c] += err / n_docs
                    for j, v in vec.items():
                        grad_w[c][j] += (err * v) / n_docs
            for c in range(n_cls):
                self.bias[c] -= lr * grad_b[c]
                wc = self.weights[c]
                gc = grad_w[c]
                for j in range(n_feats):
                    wc[j] -= lr * gc[j]
        return self

    def predict(self, text: str) -> dict[str, Any]:
        if not self.weights:
            self.fit()
        vec = self._vectorize(text)
        if not vec:
            uniform = round(1.0 / max(1, len(self.classes)), 4)
            return {
                "intent": "CHAT",
                "confidence": uniform,
                "scores": {c: uniform for c in self.classes},
            }
        logits = [
            self.bias[c] + sum(self.weights[c][j] * v for j, v in vec.items())
            for c in range(len(self.classes))
        ]
        m_log = max(logits)
        exps = [math.exp(z - m_log) for z in logits]
        s_exp = sum(exps) or 1.0
        probs = [e / s_exp for e in exps]
        best_i = max(range(len(self.classes)), key=lambda i: probs[i])
        return {
            "intent": self.classes[best_i],
            "confidence": round(float(probs[best_i]), 4),
            "scores": {self.classes[i]: round(float(probs[i]), 4) for i in range(len(self.classes))},
        }

    def save(self, path: str | Path = DEFAULT_ROUTER_MODEL_PATH) -> Path:
        out_p = Path(path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "classes": self.classes,
            "vocab": self.vocab,
            "idf": [round(x, 6) for x in self.idf],
            "weights": [[round(w, 6) for w in row] for row in self.weights],
            "bias": [round(b, 6) for b in self.bias],
        }
        out_p.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        return out_p

    @classmethod
    def load(cls, path: str | Path = DEFAULT_ROUTER_MODEL_PATH) -> "IntentRouter":
        p = Path(path)
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            obj = cls(classes=tuple(data["classes"]))
            obj.vocab = {str(k): int(v) for k, v in data["vocab"].items()}
            obj.idf = [float(x) for x in data["idf"]]
            obj.weights = [[float(w) for w in row] for row in data["weights"]]
            obj.bias = [float(b) for b in data["bias"]]
            return obj
        obj = cls().fit()
        obj.save(p)
        return obj


def reconcile_intent_and_tool(
    router_result: dict[str, Any],
    model_tool_name: str | None,
) -> dict[str, Any]:
    """Second-opinion policy: if router intent and model tool call disagree, take the safer path."""
    intent = str(router_result.get("intent") or "CHAT")
    conf = float(router_result.get("confidence") or 0.0)
    if not model_tool_name:
        return {"action": "follow_router", "intent": intent, "tool": None, "disagreed": False}

    expected = TOOL_EXPECTED_INTENTS.get(model_tool_name, set())
    if intent in expected:
        return {"action": "allow_tool", "intent": intent, "tool": model_tool_name, "disagreed": False}

    # Disagreement: take the safer non-mutating lookup/clarify path
    if intent in {"NEW_ROADMAP", "EDIT_ROADMAP"} or model_tool_name in {"get_module_details"} or conf < 0.72:
        return {
            "action": "clarify",
            "intent": intent,
            "tool": "kb_lookup" if intent == "NEW_ROADMAP" else None,
            "disagreed": True,
            "reason": f"Router intent ({intent}, conf={conf:.2f}) disagreed with model tool ({model_tool_name}).",
        }
    return {
        "action": "use_safe_tool",
        "intent": intent,
        "tool": model_tool_name if model_tool_name in {"kb_lookup", "kb_search", "get_today_tasks", "tracker_forecast"} else "kb_search",
        "disagreed": True,
        "reason": f"Router ({intent}) vs tool ({model_tool_name}) reconciled to safe read tool.",
    }
