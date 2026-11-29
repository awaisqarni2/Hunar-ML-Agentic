"""100+ core roadmap samples power offline answers and SFT data."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_lm.data.build_sft_data import build_sft
from hunar_lm.data.core_samples import build_core_roadmap_samples
from hunar_ml.corpus import search_corpus
from hunar_ml.generator import generate_text
from hunar_ml.training import core_examples
from knowledge.kb_build import build_kb


def test_at_least_100_core_samples_validate():
    samples = build_core_roadmap_samples(build_kb()[0])
    valid, rejected = build_sft(samples)
    assert len(samples) >= 100
    assert len(valid) == len(samples)
    assert rejected == []
    assert len(core_examples()) >= 100


def test_offline_corpus_covers_catalogue_roles():
    for query in ("Flutter roadmap", "DevOps roadmap", "Data Analyst roadmap"):
        results = search_corpus(query, top_k=3)
        assert results
        assert any(result["category"] in {"kb_core", "roadmap_sh"} for result in results)


def test_offline_general_answer_is_grounded():
    reply = generate_text("What should I learn first for Flutter?")
    assert reply
    assert "local evidence" in reply or "Flutter" in reply
