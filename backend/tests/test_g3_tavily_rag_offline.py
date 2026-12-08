"""Gate G3 tests: Tavily wrapper (never `answer`), ddgs fallback, 4-layer SQLite cache, write-through RAG, and viva_selftest."""

from __future__ import annotations

import json
import logging
from io import StringIO
from pathlib import Path
import time

import pytest
from django.core.management import call_command

from hunar_lm.rag import (
    EVERGREEN_VOLATILITY_TTL,
    FAST_VOLATILITY_TTL,
    MultiLayerCache,
    OfflineRAGIndex,
    build_context_pack,
    classify_volatility,
    needs_fresh_web,
)
from tools.tavily_tool import (
    HONEST_ABSTAIN_MSG,
    TavilyCreditTracker,
    tavily_extract,
    tavily_search,
    web_search_with_fallback,
)

ROOT = Path(__file__).resolve().parents[2]


def test_g3_freshness_detector_and_volatility_ttl():
    fresh1, hits1 = needs_fresh_web("What is the latest FastAPI version in 2026?")
    assert fresh1 is True and "latest" in hits1 and "version" in hits1

    fresh2, _ = needs_fresh_web("Explain Python dictionary comprehensions")
    assert fresh2 is False

    vol_fast, ttl_fast = classify_volatility("trending AI engineering frameworks pricing today")
    assert vol_fast == "fast" and ttl_fast == FAST_VOLATILITY_TTL

    vol_ev, ttl_ev = classify_volatility("How binary search works")
    assert vol_ev == "evergreen" and ttl_ev == EVERGREEN_VOLATILITY_TTL


def test_g3_tavily_wrapper_fake_responses_credit_budget_and_secret_safety(tmp_path, monkeypatch, caplog):
    secret = "tvly-TEST_SECRET_DO_NOT_LEAK_999"
    monkeypatch.setenv("TAVILY_API_KEY", secret)

    cache = MultiLayerCache(tmp_path / "cache.sqlite3")
    rag = OfflineRAGIndex(tmp_path / "rag.sqlite3")
    tracker = TavilyCreditTracker(tmp_path / "credits.sqlite3", daily_limit=2, monthly_limit=5)

    captured_payloads = []

    def _ok_post(url, payload, headers, timeout):
        captured_payloads.append(payload)
        assert headers["Authorization"] == f"Bearer {secret}"
        assert timeout > 0
        # Explicitly verify include_answer=False is sent, and even if server returns 'answer', wrapper ignores it
        return 200, {
            "answer": "FORBIDDEN_LLM_SYNTHESIZED_ANSWER",
            "results": [
                {
                    "title": "Python Packaging Guide",
                    "url": "https://packaging.python.org/en/latest/guides/writing-pyproject-toml/",
                    "content": "Standard pyproject.toml files specify PEP 621 metadata and dependencies cleanly.",
                    "score": 0.92,
                    "raw_content": "Standard pyproject.toml files specify PEP 621 metadata, build backends, and dependencies cleanly.",
                }
            ],
        }

    with caplog.at_level(logging.DEBUG):
        res1 = tavily_search(
            "python pyproject toml guide",
            cache=cache,
            rag_index=rag,
            credit_tracker=tracker,
            http_post=_ok_post,
            throttle_sec=0.0,
        )
    assert res1["ok"] is True
    assert captured_payloads[0]["include_answer"] is False
    assert "FORBIDDEN_LLM_SYNTHESIZED_ANSWER" not in json.dumps(res1)
    assert secret not in json.dumps(res1)
    assert secret not in caplog.text
    assert tracker.usage()["daily_used"] == 1

    # Write-through RAG indexed it immediately for offline retrieval
    rag_hit = rag.search("pyproject PEP 621 dependencies", min_score=0.2)
    assert rag_hit["abstain"] is False and len(rag_hit["chunks"]) >= 1

    # Empty response test
    res_empty = tavily_search(
        "empty query case",
        credit_tracker=tracker,
        http_post=lambda u, p, h, t: (200, {"results": []}),
        throttle_sec=0.0,
    )
    assert res_empty["ok"] is False and res_empty["error"] == "empty_results"
    assert tracker.usage()["daily_used"] == 2

    # Credit budget limit reached -> stops BEFORE calling network
    called_after_limit = []
    res_cap = tavily_search(
        "should not call network",
        credit_tracker=tracker,
        http_post=lambda u, p, h, t: called_after_limit.append(1) or (200, {"results": []}),
        throttle_sec=0.0,
    )
    assert res_cap["ok"] is False and "daily_credit_limit_reached" in res_cap["error"]
    assert called_after_limit == []

    # 429 rate-limit and timeout with fresh tracker (verify key never leaks in error strings)
    tracker2 = TavilyCreditTracker(tmp_path / "credits2.sqlite3", daily_limit=10, monthly_limit=50)
    res_429 = tavily_search(
        "rate limited test",
        credit_tracker=tracker2,
        max_retries=1,
        http_post=lambda u, p, h, t: (429, {}),
        throttle_sec=0.0,
    )
    assert res_429["ok"] is False and res_429["error"] == "rate_limited_429"

    def _timeout_post(u, p, h, t):
        raise TimeoutError(f"timed out calling {secret}")

    res_to = tavily_search(
        "timeout test",
        credit_tracker=tracker2,
        max_retries=0,
        http_post=_timeout_post,
        throttle_sec=0.0,
    )
    assert res_to["ok"] is False and res_to["error"] == "timeout"
    assert secret not in str(res_to)

    # Extract test (cache miss -> post -> cache hit)
    ext1 = tavily_extract(
        ["https://docs.python.org/3/tutorial/"],
        cache=cache,
        rag_index=rag,
        credit_tracker=tracker2,
        http_post=lambda u, p, h, t: (200, {"results": [{"url": "https://docs.python.org/3/tutorial/", "title": "Python Tutorial", "raw_content": "Official Python 3 tutorial covering syntax and data structures."}]}),
    )
    assert ext1["ok"] is True and len(ext1["data"]) == 1
    ext2 = tavily_extract(["https://docs.python.org/3/tutorial/"], cache=cache, credit_tracker=tracker2)
    assert ext2["ok"] is True and ext2.get("cached") is True

    # Missing key behavior
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    res_nokey = tavily_search("missing key test", credit_tracker=tracker2, throttle_sec=0.0)
    assert res_nokey["ok"] is False and res_nokey["error"] == "missing_tavily_api_key"


def test_g3_ddgs_fallback_cache_ttl_offline_chain_and_write_through_rag(tmp_path, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    cache = MultiLayerCache(tmp_path / "cache_fb.sqlite3")
    rag = OfflineRAGIndex(tmp_path / "rag_fb.sqlite3")

    # Online without Tavily key -> falls back cleanly to ddgs + trafilatura and writes through to RAG & cache
    res = web_search_with_fallback(
        "FastAPI dependency injection tutorial",
        cache=cache,
        rag_index=rag,
        offline=False,
        ddgs_fn=lambda q, n: [
            {
                "title": "FastAPI Depends Guide",
                "href": "https://fastapi.tiangolo.com/tutorial/dependencies/",
                "body": "FastAPI Depends injects database sessions and auth guards cleanly.",
            }
        ],
        trafilatura_fetch_fn=lambda url, t: "FastAPI Depends provides hierarchical dependency injection and automatic cleanup via yield.",
    )
    assert res["ok"] is True and res["provider"] == "ddgs"

    # Now go OFFLINE -> RAG index already has the write-through result!
    offline_hit = web_search_with_fallback(
        "FastAPI dependency injection yield cleanup",
        cache=cache,
        rag_index=rag,
        offline=True,
    )
    assert offline_hit["ok"] is True
    assert offline_hit["provider"] == "offline_rag"
    assert offline_hit["offline"] is True
    assert "Offline: based on stored data as of" in offline_hit["offline_note"]

    # Shared Context-Pack Builder turns either live or offline hits into [ctx:c1] chunks with zero raw URLs inside text
    pack = build_context_pack("FastAPI dependencies", offline_hit["data"])
    assert pack["chunk_ids"] == ["c1"]
    assert "[ctx:c1]" in pack["context_text"]
    assert "https://" not in pack["context_text"]

    # Unknown query offline -> honest abstention
    abstain = web_search_with_fallback(
        "completely unrelated quantum banana matrix 999",
        cache=cache,
        rag_index=rag,
        offline=True,
    )
    assert abstain["ok"] is False
    assert abstain["data"]["message"] == HONEST_ABSTAIN_MSG

    # Cache TTL expiry vs allow_stale check
    t0 = time.time() - 500
    cache.set_query("fast price query", [{"url": "https://x.test", "title": "Price", "content": "Cost"}], ttl_seconds=60, now_ts=t0)
    assert cache.get_query("fast price query", allow_stale=False) is None
    stale = cache.get_query("fast price query", allow_stale=True)
    assert stale is not None and stale["is_stale"] is True


@pytest.mark.django_db
def test_g3_prewarm_and_viva_selftest_offline_command(tmp_path):
    out1 = StringIO()
    call_command(
        "prewarm_offline",
        goals=["Python Developer"],
        offline_kb_only=True,
        cache_db=str(tmp_path / "pw_cache.sqlite3"),
        rag_db=str(tmp_path / "pw_rag.sqlite3"),
        stdout=out1,
    )
    summary = json.loads(out1.getvalue())
    assert summary["kb_chunks_indexed"] > 100
    assert summary["cached_modules"] >= 1
    assert summary["cached_lessons"] >= 1

    out2 = StringIO()
    call_command("viva_selftest", stdout=out2)
    text = out2.getvalue()
    assert "[PASS] 1_kb_rag_index" in text
    assert "[PASS] 2_offline_rag_and_pack" in text
    assert "[PASS] 3_cached_module_and_lesson" in text
    assert "[PASS] 4_offline_abstention" in text
    assert "[PASS] 5_tracker_forecast_offline" in text
