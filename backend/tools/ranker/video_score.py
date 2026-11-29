"""Explainable video scoring in pure Python.

The score is a weighted sum of small, named parts. The breakdown is
returned with every score so a learner or examiner can see why a
video ranked where it did.
"""
import math


def score_video(video, topic_keywords, volatility="medium"):
    views = max(0, int(video.get("views") or 0))
    likes = max(0, int(video.get("likes") or 0))
    duration = max(1, int(video.get("duration_seconds") or 1))
    transcript = str(video.get("transcript") or "").lower()
    keywords = [str(k).lower() for k in topic_keywords]
    coverage = (sum(1 for k in keywords if k in transcript) / len(keywords)) if keywords else 0
    popularity = min(1.0, math.log10(views + 1) / 7)
    like_ratio = (likes / views) if views else 0
    duration_fit = 1.0 if 300 <= duration <= 3600 else 0.5
    trust = 1.0 if video.get("channel_trusted") else 0.6
    clickbait = 0.7 if video.get("clickbait") else 1.0
    parts = {"coverage": round(coverage, 3), "popularity": round(popularity, 3),
             "like_ratio": round(min(1.0, like_ratio * 20), 3),
             "duration_fit": duration_fit, "trust": trust, "clickbait": clickbait}
    score = (0.35 * coverage + 0.2 * popularity + 0.1 * parts["like_ratio"]
             + 0.1 * duration_fit + 0.15 * trust + 0.1 * clickbait)
    return {"score": round(score, 4), "breakdown": parts, "coverage": coverage}
