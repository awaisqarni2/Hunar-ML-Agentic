"""Choose three distinct video slots: overall, quick, and deep."""
from ..ranker.video_score import score_video

SLOTS = ("best_overall", "quick_overview", "deep_dive")


def select_three(videos, topic_keywords, target="topic", min_score=0.35):
    scored = []
    for video in videos:
        result = score_video(video, topic_keywords)
        if result["score"] >= min_score:
            scored.append({**video, "rank_score": result["score"],
                           "score_breakdown": result["breakdown"],
                           "transcript_score": result["coverage"]})
    scored.sort(key=lambda v: v["rank_score"], reverse=True)
    chosen, used_channels = [], set()
    quick_limit = 1200 if target == "topic" else 3600
    deep_min = 1200 if target == "topic" else 7200
    pools = {
        "best_overall": scored,
        "quick_overview": [v for v in scored if int(v.get("duration_seconds") or 0) <= quick_limit],
        "deep_dive": sorted([v for v in scored if int(v.get("duration_seconds") or 0) >= deep_min],
                            key=lambda v: (v["transcript_score"], v["rank_score"]), reverse=True),
    }
    for slot in SLOTS:
        pick = None
        for video in pools[slot]:
            if video.get("video_id") in {c["video_id"] for c in chosen}:
                continue
            pick = video
            if video.get("channel") not in used_channels:
                break
        if pick:
            chosen.append({**pick, "slot": slot})
            used_channels.add(pick.get("channel"))
    return chosen
