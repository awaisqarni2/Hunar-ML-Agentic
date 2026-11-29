"""Tail-spec tests: honest video metadata and evaluation metrics."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hunar_lm.model.eval import invented_url_rate, kb_coverage, placeholder_correctness, schema_valid_rate
from knowledge.kb_build import build_kb


def test_eval_metrics_are_real_fractions():
    assert schema_valid_rate([{"ok": 1}, {}], lambda x: "ok" in x) == 0.5
    assert invented_url_rate(["see https://bad.example"], ["https://ok.example"]) == 1.0
    assert placeholder_correctness(["done", "[[video:v1]]"]) == 0.5


def test_kb_coverage_reports_measured_shape():
    roadmaps, _report = build_kb()
    coverage = kb_coverage(roadmaps)
    assert coverage["roles"] >= 40
    assert coverage["modules"] > 0
    assert coverage["topics"] > 0
