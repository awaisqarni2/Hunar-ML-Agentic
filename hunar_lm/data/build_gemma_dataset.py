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
                "videos": _resources(module.get("videos")),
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


def _module_context(entry, limit=5):
    lines = []
    for phase in entry["phases"]:
        for module in phase["modules"][:limit]:
            videos = "; ".join(f"{v['title']} ({v['url']})" for v in module["videos"][:2])
            lines.append(f"{module['id']} {module['title']}: {module['description']} Videos: {videos or 'none'}")
    return "\n".join(lines)


def _roadmap_answer(entry, language="en"):
    lines = []
    if language == "ur_rom":
        lines.append(f"{entry['goal_ur_rom']} roadmap: {entry['description']}")
    else:
        lines.append(f"{entry['goal']} roadmap: {entry['description']}")
    for phase in entry["phases"]:
        lines.append(f"Phase: {phase['title']} — {phase['description']}")
        for module in phase["modules"]:
            video = module["videos"][0] if module["videos"] else None
            link = f" Video: {video['title']} ({video['url']})" if video else ""
            topics = ", ".join(topic["title"] for topic in module["topics"][:4])
            lines.append(f"- {module['title']}: {module['description']} Topics: {topics}.{link}")
    return "\n".join(lines)


def build_gemma_sft_samples(roadmaps):
    samples = []
    for roadmap in roadmaps or []:
        entry = roadmap_entry(roadmap)
        context = _module_context(entry)
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"Make a roadmap for {entry['goal']}. Use only these Hunar resources:\n{context}"},
            {"role": "assistant", "content": _roadmap_answer(entry, "en")}]})
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"{entry['goal_ur_rom']} ka roadmap banao. Sirf ye Hunar resources use karo:\n{context}"},
            {"role": "assistant", "content": _roadmap_answer(entry, "ur_rom")}]})
        module_ids = [module["id"] for phase in entry["phases"] for module in phase["modules"]]
        samples.append({"topic": entry["roadmap_id"], "messages": [
            {"role": "user", "content": f"Return JSON slots for a {entry['goal']} roadmap."},
            {"role": "assistant", "content": json.dumps({"goal": entry["goal"], "roadmap_id": entry["roadmap_id"],
                                                         "module_ids": module_ids}, ensure_ascii=False)}]})
        first = entry["phases"][0]["modules"][0] if entry["phases"] and entry["phases"][0]["modules"] else None
        if first:
            samples.append({"topic": entry["roadmap_id"], "messages": [
                {"role": "user", "content": f"Explain {first['title']} for {entry['goal']} briefly."},
                {"role": "assistant", "content": f"{first['title']}: {first['description']} Practise the topics in order and finish with a small project."}]})
    return samples


def write_jsonl(rows, path):
    Path(path).write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return str(path)
