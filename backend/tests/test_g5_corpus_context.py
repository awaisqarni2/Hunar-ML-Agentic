"""Gate G5 tests: Resumable Tavily/ddgs corpus collector, split isolation, Context-Pack Builder parity, and media KB."""

from __future__ import annotations

import json
from pathlib import Path

from hunar_lm.data.split_guard import HELD_OUT_TEST_TRACKS, HELD_OUT_VAL_TRACKS
from hunar_lm.data.tavily_corpus import (
    QUERY_FAMILIES,
    build_query_plan,
    collect_tavily_corpus,
    load_corpus_by_split,
)
from hunar_lm.rag.context_pack import build_context_pack

ROOT = Path(__file__).resolve().parents[2]


def test_g5_query_plan_covers_8_families_and_isolates_heldout_splits():
    jobs = build_query_plan()
    assert len(jobs) > 200
    assert set(QUERY_FAMILIES) <= {j["family"] for j in jobs}

    test_set = set(HELD_OUT_TEST_TRACKS)
    val_set = set(HELD_OUT_VAL_TRACKS)
    for j in jobs:
        if j["track_id"] in test_set:
            assert j["split"] == "test"
        elif j["track_id"] in val_set:
            assert j["split"] == "val"


def test_g5_collector_resume_credit_cap_ddgs_fallback_and_never_stores_answer(tmp_path):
    out_jsonl = tmp_path / "raw_corpus.jsonl"
    prog_db = tmp_path / "progress.sqlite3"
    rep_json = tmp_path / "coverage.json"

    jobs = [
        {"split": "train", "track_id": "python_developer", "goal": "Python Developer", "family": "goal_roadmap", "query": "Python Developer roadmap"},
        {"split": "val", "track_id": "golang_developer", "goal": "Go Developer", "family": "module_syllabus", "query": "Concurrency for Go syllabus"},
        {"split": "test", "track_id": "cyber_security", "goal": "Cyber Security", "family": "topic_latest", "query": "Zero trust latest"},
    ]

    tav_calls = []

    def _fake_tavily(q, **kw):
        tav_calls.append(q)
        return {
            "ok": True,
            "credits_used": 1,
            "answer": "MUST_NEVER_BE_STORED_BY_COLLECTOR",
            "data": [{"title": f"Guide for {q}", "url": f"https://example.org/{len(tav_calls)}", "content": f"Detailed curriculum guide covering {q}.", "score": 0.91}],
        }

    ddgs_calls = []

    def _fake_ddgs(q):
        ddgs_calls.append(q)
        return {
            "ok": True,
            "data": [{"title": f"DDGS {q}", "url": f"https://ddgs.org/{len(ddgs_calls)}", "content": f"Fallback passage about {q}.", "score": 0.7}],
        }

    # Budget max_credits=1 -> first job uses Tavily, remaining jobs fall back cleanly to ddgs!
    rep1 = collect_tavily_corpus(
        jobs=jobs,
        max_credits=1,
        max_ddgs_queries=5,
        output_jsonl=out_jsonl,
        progress_db=prog_db,
        report_path=rep_json,
        ingest_scraped=False,
        tavily_fn=_fake_tavily,
        ddgs_fn=_fake_ddgs,
    )
    assert rep1["total_records"] == 3
    assert rep1["by_provider"].get("tavily") == 1
    assert rep1["by_provider"].get("ddgs") == 2
    assert "MUST_NEVER_BE_STORED_BY_COLLECTOR" not in out_jsonl.read_text(encoding="utf-8")

    # Second run resumes -> 0 duplicate/re-run jobs!
    rep2 = collect_tavily_corpus(
        jobs=jobs,
        max_credits=10,
        max_ddgs_queries=5,
        output_jsonl=out_jsonl,
        progress_db=prog_db,
        report_path=rep_json,
        ingest_scraped=False,
        tavily_fn=_fake_tavily,
        ddgs_fn=_fake_ddgs,
    )
    assert rep2["new_records_this_run"] == 0
    assert rep2["total_records"] == 3

    by_split = load_corpus_by_split(out_jsonl)
    assert len(by_split["train"]) == 1
    assert len(by_split["val"]) == 1
    assert len(by_split["test"]) == 1


def test_g5_context_pack_builder_deterministic_train_serve_parity_and_10_roadmap_media():
    raw_results = [
        {
            "title": "FastAPI Docs",
            "url": "https://fastapi.tiangolo.com/tutorial/",
            "content": "Cookie Policy | Accept All Cookies\nSubscribe to Newsletter\nFastAPI validates incoming request bodies with Pydantic BaseModel and automatic OpenAPI docs.",
            "score": 0.95,
        },
        {
            "title": "FastAPI Docs Duplicate",
            "url": "https://fastapi.tiangolo.com/tutorial/",
            "content": "Duplicate URL should be ignored.",
            "score": 0.9,
        },
        {
            "title": "Pytest Guide",
            "url": "https://docs.pytest.org/en/stable/",
            "content": "Use TestClient and pytest fixtures to verify FastAPI route status codes, auth dependencies, and error responses.",
            "score": 0.88,
        },
    ]
    pack_train = build_context_pack("FastAPI Pydantic validation pytest", raw_results, max_tokens=1500)
    pack_runtime = build_context_pack("FastAPI Pydantic validation pytest", raw_results, max_tokens=1500)
    assert pack_train == pack_runtime
    assert pack_train["chunk_ids"] == ["c1", "c2"]
    assert "Accept All Cookies" not in pack_train["context_text"]
    assert "https://" not in pack_train["context_text"]
    assert len(pack_train["source_urls"]) == 2
    assert pack_train["approx_tokens"] <= 1500

    # Verify Gate 3 10-roadmap media enrichment report & verified_kb_v4_media.json exist intact
    cov_path = ROOT / "hunar_lm" / "data" / "gate3_media_coverage_report.json"
    v4_media_path = ROOT / "hunar_lm" / "data" / "verified_kb_v4_media.json"
    assert cov_path.exists() and v4_media_path.exists()
    cov = json.loads(cov_path.read_text(encoding="utf-8"))
    assert cov["pilot_tracks_count"] == 10
    assert cov["modules_total"] == 41
