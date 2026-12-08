"""Fuzzy + alias KB lookup returning closest roadmaps, scores, and standard tool envelope."""

from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any

from hunar_lm.understand.normalizer import PHRASE_ALIASES, normalize_user_message

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KB_JSON = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"

GOAL_FILLER = frozenset({
    "build", "make", "create", "generate", "give", "me", "my", "a", "an", "the",
    "for", "to", "become", "learn", "personalised", "personalized", "personal",
    "custom", "customised", "roadmap", "plan", "career", "path", "study", "please",
    "want", "need", "i", "help", "with", "track", "curriculum",
})


@lru_cache(maxsize=4)
def _load_kb_entries(kb_path_str: str) -> list[dict[str, Any]]:
    data = json.loads(Path(kb_path_str).read_text(encoding="utf-8"))
    entries: list[dict[str, Any]] = []
    for rm in data.get("roadmaps", []):
        title = rm["title"]["en"] if isinstance(rm.get("title"), dict) else str(rm.get("title") or rm.get("id"))
        entries.append(
            {
                "id": str(rm.get("id") or ""),
                "title": title.strip(),
                "category": str(rm.get("category") or ""),
                "search_blob": f"{rm.get('id', '').replace('_', ' ')} {title}".lower(),
            }
        )
    return entries


def extract_goal_phrase(text: str) -> str:
    """Extract clean target goal phrase after normalizing typos/aliases."""
    norm = normalize_user_message(text)["normalized"]
    low = norm.lower().strip()
    for alias, canon in sorted(PHRASE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", low):
            return canon

    words = re.findall(r"[a-zA-Z0-9+#/.-]+", norm)
    kept = [w for w in words if w.lower().strip(",.?!") not in GOAL_FILLER]
    if not kept:
        return ""
    return " ".join(kept[:5]).strip()


def kb_lookup(
    goal: str,
    *,
    top_k: int = 3,
    kb_path: str | Path = DEFAULT_KB_JSON,
) -> dict[str, Any]:
    """Check if a matching roadmap/skill exists in KB (fuzzy + alias) and return closest matches + scores."""
    fetched_at = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_goal = str(goal or "").strip()
    if not raw_goal:
        return {
            "ok": True,
            "data": {"query_goal": "", "exists": False, "best_match": None, "matches": []},
            "source_urls": [],
            "fetched_at": fetched_at,
            "error": None,
        }

    cleaned = extract_goal_phrase(raw_goal) or normalize_user_message(raw_goal)["normalized"]
    q_low = cleaned.lower().strip()
    q_toks = set(re.findall(r"[a-z0-9+#]+", q_low)) - GOAL_FILLER

    entries = _load_kb_entries(str(Path(kb_path).resolve()))
    scored: list[dict[str, Any]] = []
    for e in entries:
        t_low = e["title"].lower()
        id_low = e["id"].replace("_", " ").lower()
        t_toks = set(re.findall(r"[a-z0-9+#]+", e["search_blob"]))

        if q_low == t_low or q_low == id_low:
            score = 1.0
        else:
            seq = max(
                SequenceMatcher(None, q_low, t_low).ratio(),
                SequenceMatcher(None, q_low, id_low).ratio(),
            )
            overlap = (len(q_toks & t_toks) / max(1, len(q_toks))) if q_toks else 0.0
            contains = 0.25 if (q_low and (q_low in t_low or t_low in q_low)) else 0.0
            score = min(0.99, round(0.45 * overlap + 0.45 * seq + contains, 4))

        if score >= 0.28:
            scored.append(
                {
                    "id": e["id"],
                    "title": e["title"],
                    "category": e["category"],
                    "score": round(float(score), 4),
                }
            )

    scored.sort(key=lambda x: x["score"], reverse=True)
    top = scored[:top_k]
    best = top[0] if top else None
    exists = bool(best and best["score"] >= 0.62)

    return {
        "ok": True,
        "data": {
            "query_goal": cleaned,
            "exists": exists,
            "best_match": best,
            "matches": top,
        },
        "source_urls": [],
        "fetched_at": fetched_at,
        "error": None,
    }
