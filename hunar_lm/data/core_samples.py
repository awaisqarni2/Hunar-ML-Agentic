"""Core roadmap samples for offline training.

Samples are templated from Hunar's KB roadmaps. They are not external
AI output: every assistant answer names the KB module sequence for
that role and uses placeholders for videos.
"""
import json
from pathlib import Path


def _module_titles(roadmap):
    titles = []
    for phase in roadmap.get("phases") or []:
        for module in phase.get("modules") or []:
            title = (module.get("title") or {}).get("en", "")
            if title:
                titles.append(title)
    return titles


def build_core_roadmap_samples(roadmaps):
    """Return at least 100 bilingual roadmap samples from KB roles."""
    samples = []
    for roadmap in roadmaps or []:
        role = (roadmap.get("title") or {}).get("en", roadmap.get("id", "this role"))
        modules = _module_titles(roadmap)
        sequence = ", ".join(modules[:5]) or "fundamentals, practice, projects"
        first = modules[0] if modules else "fundamentals"
        samples.append({
            "language_tag": "<|lang:en|>", "topic": roadmap.get("id", "roadmap"),
            "system": "Answer only from Hunar context. Use placeholders for videos.",
            "user": f"Make a roadmap for {role}",
            "assistant": f"Start with {first}. Follow this order: {sequence}. Practise each module and watch [[video:best]] for the overview.",
        })
        samples.append({
            "language_tag": "<|lang:ur_rom|>", "topic": roadmap.get("id", "roadmap"),
            "system": "Sirf Hunar context se jawab do. Video ke liye placeholder use karo.",
            "user": f"{role} ka roadmap banao",
            "assistant": f"{first} se start karo. Ye order follow karo: {sequence}. Har module ki practice karo aur overview ke liye [[video:best]] dekho.",
        })
        samples.append({
            "language_tag": "<|lang:en|>", "topic": roadmap.get("id", "roadmap"),
            "system": "Teach briefly from Hunar context.",
            "user": f"What should I learn first for {role}?",
            "assistant": f"Learn {first} first, then continue in order: {sequence}. Build a small project after the basics.",
        })
    return samples


def write_core_samples(path, roadmaps):
    samples = build_core_roadmap_samples(roadmaps)
    Path(path).write_text("\n".join(json.dumps(sample, ensure_ascii=False) for sample in samples) + "\n", encoding="utf-8")
    return samples
