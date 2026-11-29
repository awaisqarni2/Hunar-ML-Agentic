"""Tests for parallel research execution and fast low-latency Supervisor chat paths."""
import threading
import time

import pytest

from agents.chat_brain import analyze_message
from agents.deep_roadmap_pipeline import _stage3_deep_research
from agents.supervisor import is_obvious_general_chat
from knowledge import tavily as tavily_mod
from tests.test_agents import make_user

pytestmark = pytest.mark.django_db


def test_is_obvious_general_chat_skips_llm_for_greetings_and_coding_queries():
    assert is_obvious_general_chat("hi") is True
    assert is_obvious_general_chat("Hello!") is True
    assert is_obvious_general_chat("PostgreSQL vs MySQL indexing") is True
    assert is_obvious_general_chat("Fix python TypeError in async function") is True

    # Ambiguous planning/roadmap phrasing still returns False so LLM classifier can route
    assert is_obvious_general_chat("I need a study schedule") is False
    assert is_obvious_general_chat("I want to become a designer") is False


def test_analyze_message_defaults_to_fast_zero_llm_mode(monkeypatch):
    def fail_llm(*args, **kwargs):
        raise AssertionError("Chat Brain should not burn an LLM call on normal fast path")

    monkeypatch.setattr("agents.llm.ask_llm_with_source", fail_llm)
    monkeypatch.setattr("agents.llm.llm_available", lambda: True)

    user = make_user("fast_chat_user")
    res = analyze_message(user, "PostgreSQL vs MySQL comparison docs")
    assert res["needs_live_info"] is True
    assert res["sentiment"] == "neutral"


def test_select_best_module_video_runs_queries_and_transcripts_in_parallel(monkeypatch):
    threads_used = set()

    def fake_quick_search(q, max_results=5, time_range="year", include_domains=None):
        threads_used.add(threading.current_thread().ident)
        if "full tutorial" in q:
            return [
                {"title": "Python Full Tutorial 2026", "url": "https://www.youtube.com/watch?v=PyVid000001", "content": "variables data types functions", "score": 0.9},
                {"title": "Python Complete Course 2026", "url": "https://www.youtube.com/watch?v=PyVid000002", "content": "lists tuples dicts", "score": 0.85},
            ]
        return [
            {"title": "Python Course 2026", "url": "https://www.youtube.com/watch?v=PyVid000003", "content": "python syntax loops", "score": 0.8},
            {"title": "Python Explained 2026", "url": "https://www.youtube.com/watch?v=PyVid000004", "content": "python classes oop", "score": 0.75},
        ]

    def fake_transcript(url, max_chars=2400):
        threads_used.add(threading.current_thread().ident)
        return "Learn python variables data types functions lists dicts OOP classes in 2026. Build real python projects step by step."

    monkeypatch.setattr(tavily_mod, "quick_search", fake_quick_search)
    monkeypatch.setattr(tavily_mod, "fetch_youtube_transcript", fake_transcript)

    best = tavily_mod.select_best_module_video(
        "Backend Developer",
        "Python",
        target_topics=["Variables & Data Types", "Lists & Dictionaries", "Functions & OOP"],
        min_candidates=4,
    )
    assert best is not None
    assert best["video_id"] == "PyVid000001"
    assert len(best["recommended_videos"]) >= 2
    assert len(threads_used) >= 2


@pytest.mark.django_db(transaction=True)
def test_stage3_deep_research_runs_all_four_tracks_in_parallel(monkeypatch):
    user = make_user("stage3_parallel_user")
    threads_used = set()

    def fake_deep_tavily(goal, extra_queries=None, max_workers=8):
        time.sleep(0.04)
        threads_used.add(threading.current_thread().ident)
        return {
            "sources": [{"title": "Official Docs", "url": "https://docs.python.org/", "content": "Official Python documentation covering async, packaging, typing, and testing best practices.", "category": "docs"}],
            "case_study_sources": [{"title": "Story", "url": "https://dev.to/story", "content": "How I got hired as a Python backend engineer by building REST APIs and SQL services."}],
            "job_sources": [{"title": "Jobs", "url": "https://jobs.example.com/", "content": "Hiring Python Backend Engineer with Django, PostgreSQL, Docker, and testing skills."}],
            "sources_used": [{"kind": "tavily:docs", "url": "https://api.tavily.com/search", "status": "used", "detail": "ok"}],
            "allowed_urls": {"https://docs.python.org/", "https://dev.to/story", "https://jobs.example.com/"},
        }

    def fake_roadmap_sh(goal):
        time.sleep(0.04)
        threads_used.add(threading.current_thread().ident)
        return {"title": "Python", "url": "https://roadmap.sh/python", "topics": ["Python Syntax", "Object-Oriented Programming", "Django & FastAPI", "PostgreSQL Indexing"]}

    def fake_jobs(goal, limit=8):
        time.sleep(0.04)
        threads_used.add(threading.current_thread().ident)
        return {"titles": ["Backend Python Engineer"], "url": "https://remoteok.com/"}

    def fake_yt(goal, max_videos=2):
        time.sleep(0.04)
        threads_used.add(threading.current_thread().ident)
        return [{"title": "Python 2026 Roadmap", "url": "https://www.youtube.com/watch?v=RmVid000001", "transcript": "Start with fundamentals then build APIs."}]

    monkeypatch.setattr(tavily_mod, "deep_research_with_tavily", fake_deep_tavily)
    monkeypatch.setattr(tavily_mod, "research_goal_youtube_roadmaps", fake_yt)
    monkeypatch.setattr("knowledge.live_fetch.fetch_roadmap_sh", fake_roadmap_sh)
    monkeypatch.setattr("knowledge.live_fetch.fetch_job_requirements", fake_jobs)

    state = {
        "user": user,
        "goal": "Python Backend Developer",
        "competency_tree": {"research_questions": ["Python backend skills 2026"]},
        "gen_row": None,
    }
    out = _stage3_deep_research(state)
    rb = out["research_bundle"]
    assert len(rb["sources"]) >= 2
    assert "https://roadmap.sh/python" in rb["allowed_urls"]
    assert "Backend Python Engineer" in rb["job_titles"]
    assert len(rb["rag_chunks"]) >= 2
    assert len(threads_used) >= 2
