"""Explainable multi-signal educational video ranker and diversity-aware 3-slot selector."""

from __future__ import annotations

import math
import re
from typing import Any

TRUSTED_CHANNELS: set[str] = {
    "freecodecamp.org",
    "freecodecamp",
    "cs50",
    "harvard cs50",
    "traversy media",
    "corey schafer",
    "techworld with nana",
    "fireship",
    "3blue1brown",
    "statquest with josh starmer",
    "sentdex",
    "programming with mosh",
    "net ninja",
    "the net ninja",
    "kevin powell",
    "networkchuck",
    "john hammond",
    "david bombal",
    "luke barousse",
    "alex the analyst",
    "andrej karpathy",
    "hugging face",
    "krish naik",
    "campusx",
    "tech with tim",
    "arjancodes",
    "mcoding",
    "bytebytego",
    "ibm technology",
    "microsoft developer",
    "google developers",
    "google for developers",
    "aws developers",
    "nngroup",
    "nielsen norman group",
    "flux academy",
    "figma",
    "ahrefs",
    "semrush",
    "hubspot marketing",
    "mit opencourseware",
    "stanford online",
    "deeplearning.ai",
    "deeplearningai",
    "liveoverflow",
    "ippsec",
    "pwnfunction",
    "hussein nasser",
}

CLICKBAIT_RE = re.compile(
    r"\b(?:get rich|secret hack|nobody tells you|1000x|make money fast|#shorts|click now|insane trick)\b",
    re.IGNORECASE,
)

_STRUCTURE_CUES = (
    "step", "example", "demo", "code", "project", "tutorial", "architecture",
    "exercise", "chapter", "setup", "install", "practice", "summary",
)
_FILLER_CUES = ("like and subscribe", "smash the like", "sponsor", "merch", "patreon")


def _tok(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]{2,}", str(text or "").lower())


def _title_jaccard(a: str, b: str) -> float:
    sa, sb = set(_tok(a)), set(_tok(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def is_trusted_channel(channel: str) -> bool:
    norm = " ".join(str(channel or "").lower().split())
    if not norm:
        return False
    return norm in TRUSTED_CHANNELS or any(tc in norm for tc in TRUSTED_CHANNELS)


def pre_score_candidate(
    cand: dict[str, Any],
    query_keywords: list[str],
    *,
    target_level: str = "beginner",
) -> float:
    """Fast metadata-only score for narrowing 15-20 candidates to top ~6 before transcript fetch."""
    title = str(cand.get("title") or "")
    channel = str(cand.get("channel") or "")
    dur = int(cand.get("duration") or 0)
    views = int(cand.get("views") or 0)

    if CLICKBAIT_RE.search(title) or (0 < dur < 110):
        return 0.05

    q_set = {w.lower() for k in query_keywords for w in _tok(k) if len(w) >= 2}
    t_set = set(_tok(f"{title} {cand.get('description') or ''}"))
    title_cov = len(q_set & t_set) / max(1, len(q_set))

    trust = 0.95 if is_trusted_channel(channel) else 0.50
    pop = min(1.0, math.log10(max(10, views)) / 6.5) if views > 0 else 0.35
    dur_ok = 1.0 if (180 <= dur <= 7200) or dur == 0 else (0.55 if dur <= 18000 else 0.25)

    return round(0.45 * title_cov + 0.25 * trust + 0.15 * pop + 0.15 * dur_ok, 4)


def score_video(
    cand: dict[str, Any],
    *,
    query_keywords: list[str],
    transcript_text: str = "",
    target_level: str = "beginner",
    volatility: str = "medium",
    now_year: int = 2026,
) -> dict[str, Any]:
    """Compute explainable weighted quality score, breakdown, and one-line 'why' rationale."""
    title = str(cand.get("title") or "")
    channel = str(cand.get("channel") or "")
    dur = int(cand.get("duration") or 0)
    views = int(cand.get("views") or 0)
    likes = int(cand.get("likes") or 0)
    pub = str(cand.get("published") or "")
    chapters = cand.get("chapters") or []
    desc = str(cand.get("description") or "")

    # 1. Recency [0, 1]
    recency = 0.55
    if len(pub) >= 4 and pub[:4].isdigit():
        age_years = max(0.0, float(now_year - int(pub[:4])))
        decay = 0.22 if volatility == "high" else (0.14 if volatility == "medium" else 0.09)
        recency = max(0.25, min(1.0, 1.0 - max(0.0, age_years - 1.0) * decay))

    # 2. Popularity (log views + like ratio) [0, 1]
    if views > 0:
        view_score = min(1.0, math.log10(max(10, views)) / 6.5)
        like_ratio = (likes / views) if likes > 0 else 0.025
        like_score = min(1.0, like_ratio / 0.04)
        popularity = round(0.70 * view_score + 0.30 * like_score, 4)
    else:
        popularity = 0.40

    # 3. Channel trust & anti-clickbait penalty [0, 1]
    trusted = is_trusted_channel(channel)
    channel_trust = 0.95 if trusted else (0.58 if channel else 0.40)
    has_clickbait = bool(CLICKBAIT_RE.search(title))
    if has_clickbait:
        channel_trust = max(0.05, channel_trust - 0.55)

    # 4. Transcript / metadata keyword coverage + density per minute [0, 1]
    q_tokens = {w for k in query_keywords for w in _tok(k) if len(w) >= 3}
    meta_blob = f"{title} {desc} " + " ".join(str(c.get("title") or "") for c in chapters)
    meta_tokens = set(_tok(meta_blob))
    meta_cov = len(q_tokens & meta_tokens) / max(1, len(q_tokens))

    tx_clean = str(transcript_text or "").strip()
    transcript_available = bool(tx_clean)
    if transcript_available:
        tx_words = _tok(tx_clean)
        tx_set = set(tx_words)
        kw_cov = len(q_tokens & tx_set) / max(1, len(q_tokens))
        hits = sum(1 for w in tx_words if w in q_tokens)
        mins = max(1.0, dur / 60.0) if dur > 0 else max(1.0, len(tx_words) / 140.0)
        density = min(1.0, (hits / mins) / 8.0)
        transcript_cov = round(0.65 * max(kw_cov, meta_cov * 0.85) + 0.25 * meta_cov + 0.10 * density, 4)
    else:
        # Honest fallback using title + chapter overlap, slightly discounted without transcript
        transcript_cov = round(0.82 * meta_cov, 4)

    # 5. Structure (chapters, pedagogical cues, low filler) [0, 1]
    chapter_bonus = 0.45 if len(chapters) >= 3 else (0.20 if chapters else 0.0)
    probe_text = (tx_clean or meta_blob).lower()
    cue_hits = sum(1 for cue in _STRUCTURE_CUES if cue in probe_text)
    filler_hits = sum(1 for f in _FILLER_CUES if f in probe_text)
    cue_score = min(0.55, cue_hits * 0.11)
    filler_pen = min(0.25, filler_hits * 0.08)
    structure = round(max(0.10, min(1.0, 0.25 + chapter_bonus + cue_score - filler_pen)), 4)

    # 6. Duration fit by target_level [0, 1]
    if dur <= 0:
        duration_fit = 0.55
    elif dur < 110:
        duration_fit = 0.10  # YouTube Shorts / too tiny
    elif dur <= 1080:  # <= 18 min (quick overview sweet spot)
        duration_fit = 0.90 if target_level == "beginner" else 0.85
    elif dur <= 5400:  # 18-90 min (deep dive sweet spot)
        duration_fit = 0.92
    elif dur <= 14400:  # 90m-4h full course (usable, best with chapters)
        duration_fit = 0.80 if chapters else 0.65
    else:
        duration_fit = 0.45 if chapters else 0.25

    breakdown = {
        "recency": round(recency, 4),
        "popularity": round(popularity, 4),
        "channel_trust": round(channel_trust, 4),
        "transcript_coverage": round(transcript_cov, 4),
        "structure": round(structure, 4),
        "duration_fit": round(duration_fit, 4),
    }

    raw_score = (
        0.13 * breakdown["recency"]
        + 0.15 * breakdown["popularity"]
        + 0.19 * breakdown["channel_trust"]
        + 0.28 * breakdown["transcript_coverage"]
        + 0.13 * breakdown["structure"]
        + 0.12 * breakdown["duration_fit"]
    )
    if has_clickbait or meta_cov == 0.0 and not transcript_available:
        raw_score *= 0.55
    rank_score = round(max(0.0, min(1.0, raw_score)), 4)

    reasons: list[str] = []
    if trusted:
        reasons.append(f"trusted channel ({channel})")
    if transcript_available and breakdown["transcript_coverage"] >= 0.55:
        reasons.append("strong transcript keyword match")
    elif meta_cov >= 0.5:
        reasons.append("direct topic-title relevance")
    if chapters:
        reasons.append(f"{len(chapters)} structured chapters")
    if views >= 50_000:
        reasons.append(f"{views:,} views")
    if dur > 0:
        reasons.append(f"{max(1, round(dur / 60))}m duration")
    why = "; ".join(reasons[:3]).capitalize() or "Relevant educational walkthrough."

    return {
        **cand,
        "transcript_score": breakdown["transcript_coverage"],
        "transcript_available": transcript_available,
        "rank_score": rank_score,
        "score_breakdown": breakdown,
        "why": why,
    }


def extract_matching_chapter_candidates(
    module_videos: list[dict[str, Any]],
    topic_title: str,
    topic_keywords: list[str],
) -> list[dict[str, Any]]:
    """Build chapter-linked topic video candidates (&t=SECONDS) from parent module course videos."""
    q_toks = {w for k in ([topic_title] + topic_keywords) for w in _tok(k) if len(w) >= 3}
    chapter_cands: list[dict[str, Any]] = []
    for mv in module_videos:
        chapters = mv.get("chapters") or []
        base_url = str(mv.get("url") or "").split("&t=")[0]
        if not chapters or not base_url:
            continue
        best_ch = None
        best_overlap = 0.0
        for ch in chapters:
            ch_toks = set(_tok(ch.get("title") or ""))
            if not ch_toks or not q_toks:
                continue
            ov = len(q_toks & ch_toks) / len(q_toks)
            if ov > best_overlap:
                best_overlap = ov
                best_ch = ch
        if best_ch and best_overlap >= 0.45 and int(best_ch.get("start_time") or 0) > 0:
            sec = int(best_ch["start_time"])
            end_sec = int(best_ch.get("end_time") or 0)
            seg_dur = (end_sec - sec) if end_sec > sec else max(300, min(1500, int(mv.get("duration") or 900)))
            chapter_cands.append(
                {
                    **mv,
                    "url": f"{base_url}&t={sec}s",
                    "title": f"{mv['title']} — Chapter: {best_ch['title']}",
                    "duration": seg_dur,
                    "chapter_start_seconds": sec,
                    "rank_score": min(1.0, round(float(mv.get("rank_score") or 0.55) + 0.04, 4)),
                    "why": f"Exact course chapter '{best_ch['title']}' at {sec // 60}m{sec % 60:02d}s in {mv.get('channel') or 'module course'}.",
                }
            )
    return chapter_cands


def select_top_3_videos(
    scored_candidates: list[dict[str, Any]],
    *,
    min_quality: float = 0.38,
    global_reuse_counts: dict[str, int] | None = None,
    max_global_reuse: int = 3,
    module_chapter_candidates: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Select up to 3 distinct slot-diverse videos without padding weak candidates."""
    reuse = global_reuse_counts if global_reuse_counts is not None else {}

    pool: list[dict[str, Any]] = []
    seen_url: set[str] = set()
    for c in list(module_chapter_candidates or []) + list(scored_candidates):
        score = float(c.get("rank_score") or 0.0)
        vid = str(c.get("video_id") or "")
        url = str(c.get("url") or "")
        if score < min_quality or not vid or not url or url in seen_url:
            continue
        is_chapter = int(c.get("chapter_start_seconds") or 0) > 0
        if not is_chapter and reuse.get(vid, 0) >= max_global_reuse:
            continue
        seen_url.add(url)
        pool.append(dict(c))

    pool.sort(key=lambda x: (float(x["rank_score"]), int(x.get("views") or 0)), reverse=True)
    if not pool:
        return []

    selected: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    used_channels: set[str] = set()

    def _can_pick(cand: dict[str, Any], *, require_new_channel: bool) -> bool:
        vid = str(cand["video_id"])
        if vid in used_ids and int(cand.get("chapter_start_seconds") or 0) == 0:
            return False
        if any(s["url"] == cand["url"] for s in selected):
            return False
        if any(_title_jaccard(cand["title"], s["title"]) >= 0.75 for s in selected):
            return False
        ch_low = str(cand.get("channel") or "").lower().strip()
        if require_new_channel and ch_low and ch_low in used_channels:
            return False
        return True

    def _commit(cand: dict[str, Any], slot: str) -> None:
        item = {
            "slot": slot,
            "video_id": str(cand["video_id"]),
            "url": str(cand["url"]),
            "title": str(cand["title"]),
            "channel": str(cand.get("channel") or ""),
            "language": str(cand.get("language") or "en"),
            "published": str(cand.get("published") or ""),
            "views": int(cand.get("views") or 0),
            "duration": int(cand.get("duration") or 0),
            "chapter_start_seconds": int(cand.get("chapter_start_seconds") or 0) or None,
            "chapters": cand.get("chapters") or [],
            "transcript_score": float(cand.get("transcript_score") or 0.0),
            "rank_score": float(cand["rank_score"]),
            "score_breakdown": dict(cand.get("score_breakdown") or {}),
            "why": str(cand.get("why") or ""),
            "verified_at": str(cand.get("verified_at") or ""),
        }
        selected.append(item)
        used_ids.add(item["video_id"])
        if item["channel"]:
            used_channels.add(item["channel"].lower().strip())
        if not item["chapter_start_seconds"]:
            reuse[item["video_id"]] = reuse.get(item["video_id"], 0) + 1

    # Slot 1: best_overall
    for c in pool:
        if _can_pick(c, require_new_channel=False):
            _commit(c, "best_overall")
            break

    # Slot 2: quick_overview (<= 18 min / 1080s preferred, distinct channel first)
    quick_picked = False
    for require_new in (True, False):
        short_cands = [c for c in pool if 0 < int(c.get("duration") or 0) <= 1080]
        for c in short_cands or pool:
            if _can_pick(c, require_new_channel=require_new):
                _commit(c, "quick_overview")
                quick_picked = True
                break
        if quick_picked:
            break

    # Slot 3: deep_dive (>= 18 min preferred, distinct channel first)
    deep_picked = False
    for require_new in (True, False):
        long_cands = [c for c in pool if int(c.get("duration") or 0) >= 1080]
        for c in long_cands or pool:
            if _can_pick(c, require_new_channel=require_new):
                _commit(c, "deep_dive")
                deep_picked = True
                break
        if deep_picked:
            break

    return selected
