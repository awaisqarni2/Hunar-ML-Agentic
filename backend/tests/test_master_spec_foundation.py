"""Foundation tests for the master-spec Hunar-LM build."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_ml.flags import external_ai_enabled, external_search_enabled
from hunar_lm.model.config import CONFIGS
from hunar_lm.tokenizer.train_tokenizer import encode, train_bpe
from hunar_lm.data.build_sft_data import build_sft
from knowledge.kb_build import build_kb
from knowledge.kb_search import search_kb
from tools.freshness import needs_latest
from tools.lang.detector import detect_language
from tools.router import route
from tools.scraper.cache import ScraperCache
from tools.selector.video_selector import select_three
from tools.tool_registry import validate_tool_call


def test_external_ai_flags_default_off(monkeypatch):
    monkeypatch.delenv("HUNAR_EXTERNAL_AI_ENABLED", raising=False)
    monkeypatch.delenv("HUNAR_EXTERNAL_SEARCH_ENABLED", raising=False)
    assert external_ai_enabled() is False
    assert external_search_enabled() is False


def test_model_configs_are_from_scratch_sizes():
    assert CONFIGS["toy"].estimate_params() < CONFIGS["mini"].estimate_params()
    assert 25_000_000 < CONFIGS["mini"].estimate_params() < 45_000_000


def test_tokenizer_round_trip_tokens_exist():
    tokenizer = train_bpe(["python loops seekhna hai", "python functions seekhna hai"], vocab_size=80)
    ids = encode("python loops", tokenizer)
    assert ids
    assert "<|lang:ur_rom|>" in tokenizer["vocab"]


def test_sft_rejects_raw_urls():
    valid, rejected = build_sft([{
        "language_tag": "<|lang:en|>", "system": "s", "user": "u",
        "assistant": "see https://example.com", "topic": "python"}])
    assert valid == []
    assert rejected


def test_kb_builds_and_searches_stored_roadmaps():
    roadmaps, report = build_kb()
    assert report["built"] >= 13
    results = search_kb("python", roadmaps)
    assert results


def test_language_freshness_router_and_tools():
    assert detect_language("python seekhna hai") == "ur_rom"
    assert needs_latest("aaj ki khabar") is True
    assert route("show videos for loops")["intent"] == "FIND_VIDEO"
    assert validate_tool_call("kb_search", {"query": "loops"}) == []
    assert validate_tool_call("kb_search", {}) != []


def test_video_selector_returns_distinct_slots():
    videos = [
        {"video_id": "a", "channel": "One", "views": 1000000, "likes": 50000,
         "duration_seconds": 900, "transcript": "loops examples practice", "channel_trusted": True},
        {"video_id": "b", "channel": "Two", "views": 500000, "likes": 20000,
         "duration_seconds": 500, "transcript": "loops quick overview", "channel_trusted": True},
        {"video_id": "c", "channel": "Three", "views": 200000, "likes": 10000,
         "duration_seconds": 1800, "transcript": "loops examples practice deep dive", "channel_trusted": True},
    ]
    chosen = select_three(videos, ["loops", "examples"])
    assert {item["slot"] for item in chosen} == {"best_overall", "quick_overview", "deep_dive"}


def test_scraper_cache_offline_round_trip(tmp_path):
    cache = ScraperCache(tmp_path / "cache.sqlite3")
    assert cache.get("https://example.org")["ok"] is False
    cache.put("https://example.org", "cached text")
    assert cache.get("https://example.org")["data"] == "cached text"
