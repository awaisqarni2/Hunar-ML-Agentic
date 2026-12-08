"""Freshness & volatility classification for Hunar V2 web search and SQLite cache TTLs."""

from __future__ import annotations

import re

FRESH_TRIGGER_WORDS = frozenset({
    "latest", "news", "price", "pricing", "version", "release", "releases",
    "trending", "today", "recent", "currently", "current", "salary", "salaries",
    "2025", "2026", "2027", "this year", "update", "updated", "new in", "benchmark",
    "benchmarks", "changelog",
})

FAST_VOLATILITY_TTL = 86400       # 1 day for news/prices/versions/trending
MEDIUM_VOLATILITY_TTL = 604800    # 7 days for job roles/market/tools
EVERGREEN_VOLATILITY_TTL = 2592000  # 30 days for fundamentals/syntax/concepts


def needs_fresh_web(query: str) -> tuple[bool, list[str]]:
    """Return (True, matched_triggers) when query signals time-sensitive facts."""
    low = " ".join(re.findall(r"[a-z0-9]+", str(query or "").lower()))
    padded = f" {low} "
    hits: list[str] = []
    for kw in sorted(FRESH_TRIGGER_WORDS):
        if f" {kw} " in padded:
            hits.append(kw)
    return bool(hits), hits


def classify_volatility(query: str) -> tuple[str, int]:
    """Return (volatility_label, ttl_seconds) for cache storage."""
    is_fresh, _ = needs_fresh_web(query)
    if is_fresh:
        return "fast", FAST_VOLATILITY_TTL
    low = str(query or "").lower()
    if any(w in low for w in ("framework", "library", "interview", "job", "requirements", "roadmap", "syllabus")):
        return "medium", MEDIUM_VOLATILITY_TTL
    return "evergreen", EVERGREEN_VOLATILITY_TTL
