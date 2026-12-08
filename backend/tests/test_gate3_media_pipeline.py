"""Offline unit & invariant tests for Gate 3 scraper cache, link verifier, ranker, selector, and KB isolation."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

from hunar_lm.scraper.cache import MediaCache
from hunar_lm.scraper.enrich_kb_media import (
    PILOT_10_TRACKS,
    build_search_queries,
    enrich_pilot_roadmaps,
    file_sha256,
)
from hunar_lm.scraper.link_verifier import summarize_link_checks, verify_doc_url, verify_video_url
from hunar_lm.scraper.tools import (
    _classify_transcript_error,
    fetch_page,
    web_search,
    youtube_search,
    youtube_transcript,
    youtube_video_details,
)
from hunar_lm.scraper.video_ranker import (
    extract_matching_chapter_candidates,
    pre_score_candidate,
    score_video,
    select_top_3_videos,
)

ROOT = Path(__file__).resolve().parents[2]
VERIFIED_KB_V3 = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"
VERIFIED_KB_V4 = ROOT / "hunar_lm" / "data" / "verified_kb_v4_media.json"
EXPECTED_V3_SHA256 = "C8F598BE9C82615F621B12303F7B532D47FE71ACEA8E40E17CA718588266B205"


def test_gate3_ranker_explains_scores_and_penalizes_clickbait():
    good = {
        "video_id": "good1234567",
        "url": "https://www.youtube.com/watch?v=good1234567",
        "title": "Python List Comprehensions & Dictionaries Complete Tutorial",
        "channel": "Corey Schafer",
        "duration": 900,
        "views": 420_000,
        "likes": 18_500,
        "published": "20250615",
        "chapters": [
            {"title": "Intro", "start_time": 0, "end_time": 120},
            {"title": "List Comprehensions", "start_time": 120, "end_time": 500},
            {"title": "Dictionary Loops", "start_time": 500, "end_time": 900},
        ],
    }
    bad_clickbait = {
        "video_id": "bad12345678",
        "url": "https://www.youtube.com/watch?v=bad12345678",
        "title": "SECRET HACK Get Rich With Coding #shorts",
        "channel": "RandomSpam",
        "duration": 45,
        "views": 120,
        "likes": 1,
        "published": "20200101",
        "chapters": [],
    }
    kws = ["python", "list", "comprehensions", "dictionaries"]
    assert pre_score_candidate(good, kws) > pre_score_candidate(bad_clickbait, kws)

    tx = "In this step by step Python tutorial we implement list comprehensions and dictionaries with clean code examples."
    s_good = score_video(good, query_keywords=kws, transcript_text=tx, target_level="beginner")
    s_bad = score_video(bad_clickbait, query_keywords=kws, transcript_text="", target_level="beginner")

    assert s_good["rank_score"] > 0.65
    assert s_bad["rank_score"] < 0.30
    assert s_good["transcript_available"] is True
    assert s_bad["transcript_available"] is False
    for key in ("recency", "popularity", "channel_trust", "transcript_coverage", "structure", "duration_fit"):
        assert key in s_good["score_breakdown"]
    assert "trusted channel" in s_good["why"].lower()

    # Graceful transcript fallback when transcript is missing
    s_no_tx = score_video(good, query_keywords=kws, transcript_text="", target_level="beginner")
    assert s_no_tx["transcript_available"] is False
    assert 0.35 <= s_no_tx["rank_score"] < s_good["rank_score"]


def test_gate3_selector_assigns_distinct_slots_channels_chapters_and_never_pads():
    kws = ["fastapi", "routing", "pydantic"]
    cands = [
        score_video(
            {
                "video_id": "vidA1111111",
                "url": "https://www.youtube.com/watch?v=vidA1111111",
                "title": "FastAPI Full Routing & Pydantic Deep Dive",
                "channel": "freeCodeCamp.org",
                "duration": 3600,
                "views": 500_000,
                "likes": 20_000,
                "published": "20250901",
                "chapters": [
                    {"title": "Setup", "start_time": 0, "end_time": 300},
                    {"title": "FastAPI Routing & Pydantic Validation", "start_time": 300, "end_time": 1800},
                    {"title": "Testing", "start_time": 1800, "end_time": 3600},
                ],
            },
            query_keywords=kws,
            transcript_text="FastAPI routing and Pydantic request validation step by step code example",
        ),
        score_video(
            {
                "video_id": "vidB2222222",
                "url": "https://www.youtube.com/watch?v=vidB2222222",
                "title": "FastAPI Routing & Pydantic in 10 Minutes",
                "channel": "Tech With Tim",
                "duration": 600,
                "views": 180_000,
                "likes": 7_500,
                "published": "20251010",
                "chapters": [],
            },
            query_keywords=kws,
            transcript_text="FastAPI routing path parameters and Pydantic BaseModel example",
        ),
        score_video(
            {
                "video_id": "vidC3333333",
                "url": "https://www.youtube.com/watch?v=vidC3333333",
                "title": "Production FastAPI Architecture & Pydantic Course",
                "channel": "ArjanCodes",
                "duration": 2400,
                "views": 220_000,
                "likes": 9_500,
                "published": "20250701",
                "chapters": [{"title": "Intro", "start_time": 0, "end_time": 200}],
            },
            query_keywords=kws,
            transcript_text="Production FastAPI routing Pydantic validation tutorial",
        ),
        # Weak candidate below min_quality must NOT be selected
        score_video(
            {
                "video_id": "weak4444444",
                "url": "https://www.youtube.com/watch?v=weak4444444",
                "title": "SECRET HACK Unrelated Video #shorts",
                "channel": "Spammer",
                "duration": 30,
                "views": 10,
                "likes": 0,
                "published": "20180101",
                "chapters": [],
            },
            query_keywords=kws,
            transcript_text="",
        ),
    ]

    picked = select_top_3_videos(cands, min_quality=0.40)
    assert len(picked) == 3
    assert [p["slot"] for p in picked] == ["best_overall", "quick_overview", "deep_dive"]
    assert len({p["channel"] for p in picked}) == 3
    assert len({p["video_id"] for p in picked}) == 3

    # Verify chapter link extraction (&t=300s) for topic reuse
    chapter_cands = extract_matching_chapter_candidates(picked, "FastAPI Routing & Pydantic", kws)
    assert chapter_cands
    assert "&t=300s" in chapter_cands[0]["url"]
    assert chapter_cands[0]["chapter_start_seconds"] == 300

    # When only 1 good video and 2 weak videos exist, selector returns 1 (never pads to 3!)
    only_one_good = select_top_3_videos([cands[0], cands[3]], min_quality=0.45)
    assert len(only_one_good) == 1


def test_gate3_link_verifier_with_fake_responses(tmp_path):
    cache = MediaCache(tmp_path / "verify_cache.sqlite3")
    try:
        def fake_oembed(url: str, timeout: int):
            if "dead9999999" in url:
                return 404, "", "http_404"
            return 200, json.dumps({"title": "Python Tutorial", "author_name": "Corey Schafer"}), ""

        ok_v = verify_video_url(
            "https://www.youtube.com/watch?v=good1234567&t=120s",
            cache=cache,
            http_get=fake_oembed,
        )
        dead_v = verify_video_url(
            "https://www.youtube.com/watch?v=dead9999999",
            cache=cache,
            http_get=fake_oembed,
        )
        assert ok_v["alive"] is True
        assert ok_v["verified_at"]
        assert ok_v["oembed_title"] == "Python Tutorial"
        assert dead_v["alive"] is False
        assert dead_v["verified_at"] == ""

        def fake_head_fallback(url: str, method: str, timeout: int):
            if "404" in url:
                return 404, "http_404"
            if method == "HEAD":
                return 405, "method_not_allowed"
            return 200, ""

        ok_d = verify_doc_url("https://docs.python.org/3/tutorial/", cache=cache, http_request=fake_head_fallback)
        dead_d = verify_doc_url("https://docs.python.org/404-missing", cache=cache, http_request=fake_head_fallback)
        assert ok_d["alive"] is True
        assert ok_d["verified_at"]
        assert dead_d["alive"] is False

        summary = summarize_link_checks([ok_v, dead_v, ok_d, dead_d])
        assert summary == {"checked": 4, "alive": 2, "dead": 2, "dead_link_rate": 0.5}
    finally:
        cache.close()


def test_gate3_cache_resume_and_offline_never_hits_network(tmp_path, monkeypatch):
    cache = MediaCache(tmp_path / "offline_test.sqlite3")
    try:
        # Warm cache manually with past TTL (> 30 days ago) to verify offline still serves it
        old_ts = 1_000_000.0
        cache.set_cached(
            "verify_doc:" + hashlib.sha256(b"https://docs.python.org/3/").hexdigest(),
            "verify_doc",
            {"ok": True, "alive": True, "url": "https://docs.python.org/3/", "status_code": 200, "verified_at": "2026-11-01T00:00:00Z"},
            ["https://docs.python.org/3/"],
            volatility="high",
            fetched_at="2026-11-01T00:00:00Z",
            fetched_ts=old_ts,
        )
        cache.save_progress("mod:python_developer:m1", "python_developer", "done", {"docs": [], "recommendations": [], "videos": []})
        assert "mod:python_developer:m1" in cache.list_completed_keys("python_developer")

        # Hard block all network calls
        def forbid_network(*args, **kwargs):
            raise AssertionError("Network call attempted while offline=True!")

        monkeypatch.setattr(urllib.request, "urlopen", forbid_network)

        # Warm cached doc verify succeeds offline without hitting network
        hit = verify_doc_url("https://docs.python.org/3/", offline=True, cache=cache)
        assert hit["alive"] is True
        assert hit["from_cache"] is True

        # Uncached offline calls gracefully return errors with ZERO network access
        assert web_search("python fastapi", offline=True, cache=cache)["error"] == "offline_cache_miss"
        assert fetch_page("https://example.org/docs", offline=True, cache=cache)["error"] == "offline_cache_miss"
        assert youtube_search("python", offline=True, cache=cache)["error"] == "offline_cache_miss"
        assert youtube_video_details("abc12345678", offline=True, cache=cache)["error"] == "offline_cache_miss"
        assert youtube_transcript("abc12345678", offline=True, cache=cache)["error"].startswith("offline_cache_miss")
        assert verify_video_url("https://www.youtube.com/watch?v=abc12345678", offline=True, cache=cache)["error"] == "offline_cache_miss"
    finally:
        cache.close()


def test_gate3_verified_kb_v3_sha256_unchanged_and_offline_enrichment_smoke(tmp_path):
    assert VERIFIED_KB_V3.exists()
    assert file_sha256(VERIFIED_KB_V3) == EXPECTED_V3_SHA256
    assert len(PILOT_10_TRACKS) == 10

    # Dry offline mini-enrichment onto temp file leaves v3 SHA-256 untouched
    out_tmp = tmp_path / "kb_v4_test.json"
    rep_tmp = tmp_path / "rep_test.json"
    report = enrich_pilot_roadmaps(
        tracks=("python_developer",),
        source_kb_path=VERIFIED_KB_V3,
        output_kb_path=out_tmp,
        report_path=rep_tmp,
        cache_db_path=tmp_path / "cache.sqlite3",
        offline=True,
    )
    assert report["source_kb_unchanged"] is True
    assert report["source_kb_sha256"] == EXPECTED_V3_SHA256
    assert out_tmp.exists()
    assert file_sha256(VERIFIED_KB_V3) == EXPECTED_V3_SHA256

    if VERIFIED_KB_V4.exists():
        kb4 = json.loads(VERIFIED_KB_V4.read_text(encoding="utf-8"))
        assert kb4["media_enrichment"]["source_kb_sha256"] == EXPECTED_V3_SHA256
        assert len(kb4["media_enrichment"]["enriched_tracks"]) == 10


def test_gate3_search_query_expansion_and_transcript_error_handling(tmp_path, monkeypatch):
    # 1. Clean expansion of dense UX/Data/AI titles without '/' or '&' noise
    ux_qs = build_search_queries("WCAG AA/AAA & Impact Metrics", "UX Design & User Research", is_module=True)
    ia_qs = build_search_queries("IA, Card Sorting & Happy/Sad Flows", "UX Design", is_module=True)
    xl_qs = build_search_queries("Formulas, XLOOKUP & Dynamic Arrays", "Excel Mastery & KPI Framing", is_module=False)
    assert len(ux_qs) >= 2 and all("/" not in q and "&" not in q for q in ux_qs)
    assert any("web accessibility" in q.lower() for q in ux_qs)
    assert any("information architecture" in q.lower() for q in ia_qs)
    assert any("xlookup" in q.lower() for q in xl_qs)

    # 2. Exception classification + non-poisoning cache on rate limits
    class RequestBlocked(Exception):
        pass

    class TranscriptsDisabled(Exception):
        pass

    assert _classify_transcript_error(RequestBlocked("IP blocked")) == "rate_limited"
    assert _classify_transcript_error(TranscriptsDisabled("disabled")) == "transcript_disabled"

    cache = MediaCache(tmp_path / "tx_cls.sqlite3")
    try:
        # Legacy untyped miss should be cleared, while available=True stays cached
        cache.set_cached("yt_transcript:legacy", "yt_transcript", {"video_id": "legacy", "available": False}, [])
        cache.set_cached("yt_transcript:good", "yt_transcript", {"video_id": "good", "available": True, "text": "hello"}, [])
        assert cache.clear_untyped_transcript_misses() == 1
        assert cache.get_cached("yt_transcript:legacy") is None
        assert cache.get_cached("yt_transcript:good")["data"]["available"] is True

        # Transient rate-limit must NOT cache available=False in SQLite
        class _FakeTxApiRateLimited:
            def fetch(self, vid, languages=None):
                if vid == "rate111":
                    raise RequestBlocked("429 Too Many Requests")
                raise TranscriptsDisabled("Subtitles are disabled")

        import youtube_transcript_api

        monkeypatch.setattr(youtube_transcript_api, "YouTubeTranscriptApi", _FakeTxApiRateLimited)
        rl_state = {"blocked": False}
        res_rl = youtube_transcript("rate111", cache=cache, rate_limit_state=rl_state, delay_range=(0.0, 0.0))
        assert res_rl["ok"] is False
        assert res_rl["error"] == "rate_limited"
        assert rl_state["blocked"] is True
        assert cache.summarize_transcript_cache()["cached_total"] == 1  # good only; rate111 not poisoned!

        res_dis = youtube_transcript("dis222", cache=cache, rate_limit_state={"blocked": False}, delay_range=(0.0, 0.0))
        assert res_dis["ok"] is False
        assert res_dis["error"] == "transcript_disabled"
        assert cache.summarize_transcript_cache()["cached_disabled"] == 1
    finally:
        cache.close()


def test_gate3_retry_low_coverage_preserves_existing_items(tmp_path, monkeypatch):
    # Mini KB with 1 module (already 2 vids preserved) + 1 low-coverage module (0 vids retried)
    mini_kb = {
        "roadmaps": [
            {
                "id": "ux_design_research",
                "title": {"en": "UX Design & User Research"},
                "phases": [
                    {
                        "id": "p1",
                        "title": "Core",
                        "modules": [
                            {
                                "id": "m1",
                                "title": {"en": "Existing Rich Module"},
                                "difficulty": "beginner",
                                "docs": [],
                                "topics": [],
                            },
                            {
                                "id": "m2",
                                "title": {"en": "IA, Card Sorting & Happy/Sad Flows"},
                                "difficulty": "beginner",
                                "docs": [],
                                "topics": [],
                            },
                        ],
                    }
                ],
            }
        ]
    }
    src = tmp_path / "mini_v3.json"
    out = tmp_path / "mini_v4.json"
    rep = tmp_path / "mini_rep.json"
    db = tmp_path / "mini_cache.sqlite3"
    src.write_text(json.dumps(mini_kb), encoding="utf-8")

    c = MediaCache(db)
    preserved_rec = {
        "slot": "best_overall",
        "video_id": "keep1111111",
        "url": "https://www.youtube.com/watch?v=keep1111111",
        "title": "Preserved Course",
        "channel": "NNgroup",
        "duration": 900,
        "rank_score": 0.85,
        "verified_at": "2026-12-07T17:00:00Z",
    }
    c.save_progress(
        "mod:ux_design_research:m1",
        "ux_design_research",
        "done",
        {"docs": [{"title": "Doc1", "url": "https://nngroup.com/a", "verified_at": "2026-12-07T17:00:00Z"}], "recommendations": [preserved_rec, dict(preserved_rec, slot="quick_overview", video_id="keep2222222", url="https://www.youtube.com/watch?v=keep2222222")], "videos": []},
    )
    c.save_progress(
        "mod:ux_design_research:m2",
        "ux_design_research",
        "done",
        {"docs": [{"title": "Doc2", "url": "https://nngroup.com/b", "verified_at": "2026-12-07T17:00:00Z"}], "recommendations": [], "videos": []},
    )
    c.close()

    searched_queries = []

    def fake_yt_search(q, **kwargs):
        searched_queries.append(q)
        return {
            "ok": True,
            "data": [
                {
                    "video_id": "newIA123456",
                    "url": "https://www.youtube.com/watch?v=newIA123456",
                    "title": "Information Architecture and Card Sorting UX Tutorial",
                    "channel": "Flux Academy",
                    "duration": 800,
                    "views": 120000,
                    "likes": 5000,
                    "published": "20250801",
                    "chapters": [],
                }
            ],
            "source_urls": [],
            "fetched_at": "2026-12-08T03:00:00Z",
            "error": "",
        }

    import hunar_lm.scraper.enrich_kb_media as ekm

    monkeypatch.setattr(ekm, "youtube_search", fake_yt_search)
    monkeypatch.setattr(ekm, "youtube_video_details", lambda vid, **kw: {"ok": False, "data": {}, "error": "skip"})
    monkeypatch.setattr(ekm, "youtube_transcript", lambda vid, **kw: {"ok": True, "data": {"text": "information architecture card sorting user flows tutorial"}, "error": ""})
    monkeypatch.setattr(ekm, "verify_video_url", lambda url, **kw: {"alive": True, "verified_at": "2026-12-08T03:00:00Z", "url": url})

    report = enrich_pilot_roadmaps(
        tracks=("ux_design_research",),
        source_kb_path=src,
        output_kb_path=out,
        report_path=rep,
        cache_db_path=db,
        retry_low_coverage=True,
    )
    # m1 (>=2 vids) was NOT re-queried; only m2 (0 vids) triggered queries!
    assert searched_queries and all("Existing Rich Module" not in q for q in searched_queries)
    assert report["modules_video_buckets"]["2"] == 1
    assert report["modules_video_buckets"]["1"] == 1
    assert report["modules_video_buckets"]["0"] == 0
