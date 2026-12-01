"""Build Gemma QLoRA training data from Hunar's KB.

The dataset is team/KB data, not external AI output. Roadmap entries
keep direct resource links for reference; chat samples put selected
resources in context so Gemma learns to copy verified links instead
of inventing them.
"""
import json
from pathlib import Path


def _en(value):
    return (value or {}).get("en", "") if isinstance(value, dict) else str(value or "")


def _ur(value):
    return (value or {}).get("ur_rom", _en(value)) if isinstance(value, dict) else str(value or "")


def _resources(items):
    out = []
    for item in items or []:
        if isinstance(item, dict) and item.get("url"):
            out.append({"title": item.get("title", ""), "url": item["url"],
                        "kind": item.get("kind", "video" if item.get("video_id") else "article"),
                        "video_id": item.get("video_id", "")})
    return out


def roadmap_entry(roadmap):
    phases = []
    for phase in roadmap.get("phases") or []:
        modules = []
        for module in phase.get("modules") or []:
            topics = []
            for topic in module.get("topics") or []:
                topics.append({
                    "id": topic.get("id"), "title": _en(topic.get("title")),
                    "title_ur_rom": _ur(topic.get("title")),
                    "description": _en(topic.get("description")),
                    "est_minutes": topic.get("est_minutes"),
                    "videos": _resources(topic.get("videos")),
                    "docs": _resources(topic.get("docs")),
                })
            modules.append({
                "id": module.get("id"), "title": _en(module.get("title")),
                "title_ur_rom": _ur(module.get("title")),
                "description": _en(module.get("description")),
                "why_it_matters": _en(module.get("why_it_matters")),
                "est_hours": module.get("est_hours"),
                "prerequisites": module.get("prerequisites") or [],
                "outcomes": [_en(item) for item in module.get("outcomes") or []],
                "practice_tasks": [_en(item) for item in module.get("practice_tasks") or []],
                "project": _en(module.get("project")),
                "assessment": _en(module.get("assessment")),
                "videos": _resources(module.get("videos")),
                "docs": _resources(module.get("docs")),
                "topics": topics,
            })
        phases.append({"id": phase.get("id"), "title": _en(phase.get("title")),
                       "description": _en(phase.get("description")),
                       "objective": _en(phase.get("objective")), "modules": modules})
    return {"goal": _en(roadmap.get("title")), "goal_ur_rom": _ur(roadmap.get("title")),
            "roadmap_id": roadmap.get("id"), "description": _en(roadmap.get("description")),
            "phases": phases, "sources": roadmap.get("sources") or [],
            "provenance": roadmap.get("provenance", "")}


def build_roadmap_dataset(roadmaps):
    return [roadmap_entry(roadmap) for roadmap in roadmaps or []]


def _resource_text(module):
    resources = module.get("videos", [])[:2] + module.get("docs", [])[:2]
    return "; ".join(f"{item['title']} ({item['url']})" for item in resources) or "none"


def _outline_context(entry):
    lines = []
    for phase in entry["phases"]:
        modules = "; ".join(f"{module['id']} {module['title']}" for module in phase["modules"])
        lines.append(f"{phase['id']} {phase['title']}: {modules}")
    return "\n".join(lines)


def _outline_answer(entry, language="en"):
    lines = [f"{entry['goal_ur_rom'] if language == 'ur_rom' else entry['goal']} roadmap: {entry['description']}"]
    for phase in entry["phases"]:
        modules = ", ".join(module["title"] for module in phase["modules"])
        lines.append(f"Phase: {phase['title']} — {modules}.")
    return "\n".join(lines)


def _phase_context(entry, phase):
    lines = [f"Goal: {entry['goal']}", f"Phase: {phase['id']} {phase['title']} — {phase['description']}"]
    for module in phase["modules"]:
        topics = ", ".join(topic["title"] for topic in module["topics"])
        lines.append(f"{module['id']} {module['title']}: {module['description']} Topics: {topics}. Resources: {_resource_text(module)}")
    return "\n".join(lines)


def _phase_answer(phase):
    lines = [f"Phase: {phase['title']} — {phase['description']}"]
    for module in phase["modules"]:
        topics = ", ".join(topic["title"] for topic in module["topics"])
        lines.append(f"- {module['title']}: {module['description']} Topics: {topics}. Resources: {_resource_text(module)}")
    return "\n".join(lines)


def _module_context(module):
    topics = ", ".join(topic["title"] for topic in module["topics"])
    return f"{module['id']} {module['title']}: {module['description']} Topics: {topics}. Project: {module['project']} Resources: {_resource_text(module)}"


def build_gemma_sft_samples(roadmaps):
    samples = []
    for roadmap in roadmaps or []:
        entry = roadmap_entry(roadmap)
        outline = _outline_context(entry)
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"Make a roadmap outline for {entry['goal']}. Use only these Hunar phases and modules:\n{outline}"},
            {"role": "assistant", "content": _outline_answer(entry, "en")}]})
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"{entry['goal_ur_rom']} ka roadmap outline banao. Sirf ye Hunar phases aur modules use karo:\n{outline}"},
            {"role": "assistant", "content": _outline_answer(entry, "ur_rom")}]})
        for phase in entry["phases"]:
            samples.append({"topic": entry["roadmap_id"], "messages": [
                {"role": "user", "content": f"Plan the {phase['title']} phase for {entry['goal']}. Use only this Hunar context:\n{_phase_context(entry, phase)}"},
                {"role": "assistant", "content": _phase_answer(phase)}]})
        first = entry["phases"][0]["modules"][0] if entry["phases"] and entry["phases"][0]["modules"] else None
        if first:
            samples.append({"topic": entry["roadmap_id"], "messages": [
                {"role": "user", "content": f"Explain {first['title']} for {entry['goal']} briefly. Use only this Hunar context:\n{_module_context(first)}"},
                {"role": "assistant", "content": f"{first['title']}: {first['description']} Practise these topics in order: {', '.join(topic['title'] for topic in first['topics'])}. Finish with: {first['project']}"}]})
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"Return JSON slots for a {entry['goal']} roadmap outline."},
            {"role": "assistant", "content": json.dumps({"goal": entry["goal"], "roadmap_id": entry["roadmap_id"],
                                                         "phases": [{"id": phase["id"], "module_ids": [module["id"] for module in phase["modules"]]} for phase in entry["phases"]]}, ensure_ascii=False)}]})
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"Use only this Hunar outline. What is the latest salary for {entry['goal']}?\n{outline}"},
            {"role": "assistant", "content": "Hunar context does not include latest salary data, so I cannot answer that from the roadmap."}]})
    return samples


def write_jsonl(rows, path):
    Path(path).write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return str(path)
