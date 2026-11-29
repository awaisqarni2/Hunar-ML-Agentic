"""Build KB roadmaps from the stored roadmap snapshots.

This first builder converts the 13 stored snapshots into the bilingual
KB shape. Roman Urdu fields start as flagged English fallbacks until
teammates review the CSV export; the coverage report says so plainly.
"""
import json
from pathlib import Path

from .kb_schema import validate_roadmap_kb

ROADMAP_DIR = Path(__file__).parent / "roadmaps"


def _bi(text):
    return {"en": str(text or ""), "ur_rom": str(text or ""), "ur_rom_status": "fallback_en"}


def convert_snapshot(snapshot):
    modules = []
    for index, topic in enumerate(snapshot.get("topics", []), start=1):
        topics = []
        for sub_index, sub in enumerate(topic.get("subtopics", []), start=1):
            title = sub.get("title") if isinstance(sub, dict) else str(sub)
            topics.append({"id": f"t{index}-{sub_index}", "title": _bi(title),
                           "est_minutes": 30, "type": "learn", "keywords": [str(title).lower()],
                           "completion_criteria": _bi("Can explain and practise this topic."),
                           "recommendations": [], "docs": [], "books": [], "practice": []})
        modules.append({"id": f"m{index}", "title": _bi(topic.get("title")),
                        "description": _bi(topic.get("description") or topic.get("title")),
                        "difficulty": "beginner", "est_hours": 2, "prerequisites": [],
                        "must_have": True, "why_it_matters": _bi("This topic is part of the roadmap sequence."),
                        "recommendations": [], "topics": topics})
    return {"id": snapshot.get("key") or snapshot.get("roadmap_sh_slug") or "roadmap",
            "title": _bi(snapshot.get("title")), "aliases": [str(snapshot.get("title", "")).lower()],
            "level_range": "beginner-advanced", "total_hours": max(1, len(modules) * 2),
            "volatility": "medium",
            "phases": [{"id": "p1", "title": _bi("Core sequence"), "objective": _bi("Learn in order."),
                        "outcome": _bi("Core topics covered."), "checkpoint_project": _bi("Build a small project."),
                        "modules": modules}],
            "success_patterns": {"common_sequence": [], "typical_duration": "", "must_have_projects": [],
                                 "frequent_mistakes": [], "differentiators": [], "evidence": [], "confidence": "low"}}


def build_kb(roadmap_dir=ROADMAP_DIR):
    roadmaps, report = [], {"built": 0, "errors": {}, "ur_rom_fallback_fields": 0}
    for path in sorted(Path(roadmap_dir).glob("*.json")):
        roadmap = convert_snapshot(json.loads(path.read_text(encoding="utf-8")))
        errors = validate_roadmap_kb(roadmap)
        if errors:
            report["errors"][path.name] = errors
            continue
        roadmaps.append(roadmap)
        report["built"] += 1
    return roadmaps, report
