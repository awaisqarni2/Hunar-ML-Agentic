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


EN_TEMPLATES = [
    "Make a roadmap for {role}", "I want to become a {role}", "Plan my {role} learning path",
    "How do I start {role}?", "Give me a step-by-step {role} roadmap", "What should I learn for {role}?",
    "Build a study plan for {role}", "I am a beginner in {role}", "Show the order for {role}",
    "Make a weekly plan for {role}", "Guide me for {role}", "What comes first in {role}?",
    "Create a career roadmap for {role}", "Help me learn {role} from zero", "List {role} modules in order",
    "I have little time for {role}", "Make a practical {role} plan", "What skills do I need for {role}?",
    "Start my {role} journey", "Give a simple {role} roadmap",
]
RU_TEMPLATES = [
    "{role} ka roadmap banao", "Mujhe {role} seekhna hai", "{role} ka plan banao",
    "{role} start kaise karun?", "{role} step by step batao", "{role} ke liye kya seekhun?",
    "{role} ka study plan do", "Main {role} mein beginner hun", "{role} ka order batao",
    "{role} ka weekly plan banao", "{role} mein guide karo", "{role} mein pehle kya aata hai?",
    "{role} ka career roadmap do", "{role} zero se seekhna hai", "{role} modules order mein batao",
    "Mere paas {role} ke liye kam time hai", "{role} ka practical plan do", "{role} ke skills batao",
    "{role} journey start karo", "{role} ka simple roadmap do",
]


def _module_rows(roadmap):
    rows = []
    for phase in roadmap.get("phases") or []:
        for module in phase.get("modules") or []:
            title = module.get("title") or {}
            desc = module.get("description") or {}
            rows.append({"id": module.get("id"), "en": title.get("en", ""),
                         "ur_rom": title.get("ur_rom", title.get("en", "")),
                         "desc_en": desc.get("en", ""), "desc_ur_rom": desc.get("ur_rom", desc.get("en", ""))})
    return rows


def build_sft_roadmap_samples(roadmaps):
    """Build 8k+ diverse SFT samples from the structured KB.

    Variants are programmatic templates over team-written KB fields.
    They are not external AI output.
    """
    samples = []

    def add(lang, topic, system, user, assistant):
        samples.append({"language_tag": "<|lang:en|>" if lang == "en" else "<|lang:ur_rom|>",
                        "topic": topic, "system": system, "user": user, "assistant": assistant})

    for r_index, roadmap in enumerate(roadmaps or []):
        role = (roadmap.get("title") or {}).get("en", roadmap.get("id", "this role"))
        topic = roadmap.get("id", "roadmap")
        modules = _module_rows(roadmap)
        ids = [m["id"] for m in modules]
        seq_en = ", ".join(m["en"] for m in modules)
        seq_ru = ", ".join(m["ur_rom"] for m in modules)
        first = modules[0] if modules else {"en": "fundamentals", "ur_rom": "fundamentals", "id": "m1"}
        for variant in range(2):
            en_user = EN_TEMPLATES[(r_index + variant) % len(EN_TEMPLATES)].format(role=role)
            ru_user = RU_TEMPLATES[(r_index + variant) % len(RU_TEMPLATES)].format(role=role)
            add("en", topic, "Return only JSON slots for Hunar planning.", en_user,
                json.dumps({"goal": role, "roadmap_id": topic, "language": "en", "module_ids": ids}, ensure_ascii=False))
            add("ur_rom", topic, "Sirf JSON slots do Hunar planning ke liye.", ru_user,
                json.dumps({"goal": role, "roadmap_id": topic, "language": "ur_rom", "module_ids": ids}, ensure_ascii=False))
            add("en", topic, f"Selected modules: {seq_en}. Explain only these modules.", en_user,
                f"Follow this order: {seq_en}. Practise each module and use [RES:{first['id']}] for the first resource.")
            add("ur_rom", topic, f"Selected modules: {seq_ru}. Sirf in modules ko explain karo.", ru_user,
                f"Ye order follow karo: {seq_ru}. Har module ki practice karo aur pehle resource ke liye [RES:{first['id']}] dekho.")
            add("en", topic, "Teach briefly from Hunar context.", f"What should I learn first for {role}?",
                f"Learn {first['en']} first. Then continue in order: {seq_en}.")
            add("ur_rom", topic, "Hunar context se short jawab do.", f"{role} mein pehle kya seekhun?",
                f"Pehle {first['ur_rom']} seekho. Phir ye order follow karo: {seq_ru}.")
        for m_index, module in enumerate(modules):
            nxt = modules[m_index + 1] if m_index + 1 < len(modules) else {"en": "review and portfolio polish", "ur_rom": "review aur portfolio polish"}
            add("en", topic, f"Selected module: {module['en']}. {module['desc_en']}",
                f"Explain {module['en']} for {role}",
                f"{module['en']}: {module['desc_en']} Use [RES:{module['id']}] and finish with practice.")
            add("ur_rom", topic, f"Selected module: {module['ur_rom']}. {module['desc_ur_rom']}",
                f"{role} mein {module['ur_rom']} samjhao",
                f"{module['ur_rom']}: {module['desc_ur_rom']} [RES:{module['id']}] use karo aur practice se finish karo.")
            add("en", topic, "Answer from the selected roadmap order.", f"After {module['en']}, what is next in {role}?",
                f"Next is {nxt['en']}. Keep the same order and practise before moving on.")
            add("ur_rom", topic, "Selected roadmap order se jawab do.", f"{module['ur_rom']} ke baad {role} mein kya hai?",
                f"Agla step {nxt['ur_rom']} hai. Order same rakho aur aage badhne se pehle practice karo.")
            add("en", topic, "Translate the module meaning, keep technical terms.", f"Say this in Roman Urdu: {module['en']}",
                f"Roman Urdu: {module['ur_rom']}. {module['desc_ur_rom']}")
            add("ur_rom", topic, "Module ka matlab English mein batao, technical terms same rakho.", f"English mein batao: {module['ur_rom']}",
                f"English: {module['en']}. {module['desc_en']}")
    for i in range(20):
        add("en", "clarification", "Ask one short clarifying question.", "Make a roadmap",
            "Which career goal should I plan for: AI Engineer, Frontend Developer, or Data Analyst?")
        add("ur_rom", "clarification", "Ek short sawal poochho.", "Roadmap banao",
            "Kis career ke liye roadmap banaun: AI Engineer, Frontend Developer, ya Data Analyst?")
    return samples


def write_sft_samples(path, roadmaps):
    samples = build_sft_roadmap_samples(roadmaps)
    Path(path).write_text("\n".join(json.dumps(sample, ensure_ascii=False) for sample in samples) + "\n", encoding="utf-8")
    return samples
