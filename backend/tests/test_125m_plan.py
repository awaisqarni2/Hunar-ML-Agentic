"""Tests for the confirmed 125M offline LLM plan."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_lm.data.build_pretrain_corpus import DATASET_SOURCES, build_corpus, corpus_stats
from hunar_lm.data.build_sft_data import build_sft
from hunar_lm.data.core_samples import build_sft_roadmap_samples
from hunar_lm.data.transliterate import transliterate_urdu
from hunar_lm.model.config import CONFIGS
from hunar_lm.model.eval import invented_resource_rate, language_consistency, module_precision_recall_f1
from knowledge.kb_build import build_kb
from knowledge.planner import plan_roadmap, substitute_resources, validate_plan


def test_main_config_is_in_planned_band():
    params = CONFIGS["main_125m"].estimate_params()
    assert 110_000_000 <= params <= 135_000_000
    assert CONFIGS["main_125m"].max_position_embeddings == 1024
    assert 60_000_000 <= CONFIGS["fallback_70m"].estimate_params() <= 80_000_000


def test_kb_has_100_roadmaps_with_provenance():
    roadmaps, report = build_kb()
    assert report["roles"] == 100
    assert all(roadmap.get("provenance") for roadmap in roadmaps)
    assert all(roadmap.get("sources") for roadmap in roadmaps)


def test_planner_grounds_roadmap_in_python():
    roadmaps, _report = build_kb()
    plan = plan_roadmap("mujhe AI Engineer ka roadmap banao", roadmaps, hours_per_week=5)
    assert plan["language"] == "ur_rom"
    assert plan["roadmap_id"] == "ai_engineer"
    assert validate_plan(plan, roadmaps) == []
    assert "http" not in plan["fallback_text"]
    cleaned = substitute_resources("Use [RES:m1] and https://bad.example", {"m1": {"title": "Python docs"}})
    assert "Python docs" in cleaned and "bad.example" not in cleaned


def test_kb_has_descriptions_and_video_links():
    roadmaps, _report = build_kb()
    roadmap = next(item for item in roadmaps if item["id"] == "ai_engineer")
    assert roadmap["description"]["en"]
    phase = roadmap["phases"][0]
    assert phase["description"]["en"]
    module = phase["modules"][0]
    assert module["description"]["en"]
    assert module["topics"][0]["description"]["en"]
    assert any(topic.get("videos") for mod in phase["modules"] for topic in mod["topics"])
    plan = plan_roadmap("make a roadmap for ai engineer", roadmaps)
    assert plan["description_en"]
    assert any(topic.get("videos") for mod in plan["modules"] for topic in mod["topics"])


def test_sft_samples_are_diverse_and_valid():
    samples = build_sft_roadmap_samples(build_kb()[0])
    valid, rejected = build_sft(samples)
    assert len(samples) >= 8000
    assert len(valid) == len(samples)
    assert rejected == []
    assert {sample["language_tag"] for sample in samples} >= {"<|lang:en|>", "<|lang:ur_rom|>"}


def test_corpus_builder_and_eval_helpers():
    docs = [{"text": "python loops and functions practice " * 8, "topic": "python"},
            {"text": "mujhe python seekhna hai aur roadmap banana hai " * 6, "topic": "urdu"}]
    train, holdout = build_corpus(docs, min_words=5)
    assert train and corpus_stats(train + holdout)["documents"] == 2
    assert DATASET_SOURCES and all("license" in source for source in DATASET_SOURCES)
    assert transliterate_urdu("اردو") == "urdu"
    assert module_precision_recall_f1(["m1", "m2"], ["m1", "m3"])["precision"] == 0.5
    assert invented_resource_rate(["[RES:m1]", "[RES:bad]"], ["m1"]) == 0.5
    assert language_consistency(["m1", "m2"], ["m2", "m1"]) == 1.0
