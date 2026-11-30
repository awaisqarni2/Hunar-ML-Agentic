"""Deterministic roadmap planner.

Python owns roadmap truth: BM25 finds candidate modules, prerequisite
order decides sequence, and resources stay as placeholders until a
verified whitelist entry replaces them. The LLM only explains this
plan; it never invents modules or links.
"""
import re

from hunar_ml.text import BM25Index

ROMAN_URDU_WORDS = {
    "hai", "hain", "karna", "karo", "seekhna", "seekho", "mujhe", "mera",
    "meri", "aap", "tum", "yeh", "woh", "aur", "ke", "ki", "ka", "se",
    "mein", "par", "bhi", "nahi", "chahiye", "kaise", "kya", "banao",
}
VARIANTS = {
    "krna": "karna", "krni": "karni", "chahye": "chahiye", "seekhnaa": "seekhna",
    "mujhy": "mujhe", "ap": "aap", "ye": "yeh", "wo": "woh",
}
_URL_RE = re.compile(r"https?://[^\s)]+")
_RES_RE = re.compile(r"\[RES:([^\]]+)\]")


def detect_language(text):
    words = [w.strip(".,!?;:()[]{}\"'").lower() for w in str(text or "").split()]
    score = sum(1 for word in words if word in ROMAN_URDU_WORDS)
    return "ur_rom" if score >= 2 else "en"


def normalize_query(text):
    words = []
    for word in re.findall(r"[a-z0-9+#.-]+", str(text or "").lower()):
        words.append(VARIANTS.get(word, word))
    return " ".join(words)


def _text(value):
    if isinstance(value, dict):
        return f"{value.get('en', '')} {value.get('ur_rom', '')}"
    return str(value or "")


def _modules(roadmap):
    modules = []
    for phase in roadmap.get("phases") or []:
        modules.extend(phase.get("modules") or [])
    return modules


def search_modules(query, roadmaps, limit=8):
    docs = []
    for roadmap in roadmaps or []:
        for module in _modules(roadmap):
            text = " ".join([
                _text(roadmap.get("title")), _text(roadmap.get("description")), " ".join(roadmap.get("aliases") or []),
                _text(module.get("title")), _text(module.get("description")),
                " ".join(_text(topic.get("title")) + " " + _text(topic.get("description")) for topic in module.get("topics") or []),
            ])
            docs.append({"text": text, "roadmap": roadmap, "module": module})
    index = BM25Index(docs)
    return [{"score": score, "roadmap": doc["roadmap"], "module": doc["module"]}
            for score, doc in index.search(normalize_query(query), top_k=limit)]


def _topological(modules):
    by_id = {module.get("id"): module for module in modules}
    ordered, seen, visiting = [], set(), set()

    def visit(module):
        module_id = module.get("id")
        if module_id in seen or module_id in visiting:
            return
        visiting.add(module_id)
        for prereq in module.get("prerequisites") or []:
            if prereq in by_id:
                visit(by_id[prereq])
        visiting.discard(module_id)
        seen.add(module_id)
        ordered.append(module)

    for module in modules:
        visit(module)
    return ordered


def _choose_roadmap(query, roadmaps):
    normalized = normalize_query(query)
    for roadmap in roadmaps or []:
        phrases = [(roadmap.get("title") or {}).get("en", ""), roadmap.get("id", "").replace("_", " ")]
        phrases.extend(roadmap.get("aliases") or [])
        if any(normalize_query(phrase) and normalize_query(phrase) in normalized for phrase in phrases):
            return roadmap, 999.0
    results = search_modules(query, roadmaps, limit=12)
    if results:
        scores = {}
        for result in results:
            scores[result["roadmap"]["id"]] = scores.get(result["roadmap"]["id"], 0) + result["score"]
        best_id = max(scores, key=scores.get)
        roadmap = next(r for r in roadmaps if r["id"] == best_id)
        return roadmap, round(scores[best_id], 4)
    return (roadmaps[0], 0.0) if roadmaps else (None, 0.0)


def plan_roadmap(query, roadmaps, known_skills=None, hours_per_week=5, language=None):
    language = language or detect_language(query)
    roadmap, confidence = _choose_roadmap(query, roadmaps or [])
    if not roadmap:
        return {"language": language, "roadmap_id": None, "modules": [], "weeks": [], "confidence": 0.0}
    known = {normalize_query(skill) for skill in known_skills or []}
    modules = []
    for module in _topological(_modules(roadmap)):
        title = _text(module.get("title")).lower()
        if any(skill and skill in title for skill in known):
            continue
        modules.append(module)
    weeks, current, used = [], [], 0
    planned = []
    for module in modules:
        hours = int(module.get("est_hours") or 1)
        if current and used + hours > int(hours_per_week):
            weeks.append(current); current, used = [], 0
        current.append(module["id"]); used += hours
        planned.append({"id": module["id"], "title_en": (module.get("title") or {}).get("en", ""),
                        "title_ur_rom": (module.get("title") or {}).get("ur_rom", ""),
                        "description_en": (module.get("description") or {}).get("en", ""),
                        "description_ur_rom": (module.get("description") or {}).get("ur_rom", ""),
                        "videos": list(module.get("videos") or [])[:3],
                        "topics": [{"id": topic.get("id"), "title_en": (topic.get("title") or {}).get("en", ""),
                                    "description_en": (topic.get("description") or {}).get("en", ""),
                                    "videos": list(topic.get("videos") or [])[:3]} for topic in module.get("topics") or []],
                        "est_hours": hours, "week": len(weeks) + 1,
                        "resource_placeholder": f"[RES:{module['id']}]"})
    if current:
        weeks.append(current)
    plan = {"language": language, "roadmap_id": roadmap["id"],
            "title_en": (roadmap.get("title") or {}).get("en", ""),
            "title_ur_rom": (roadmap.get("title") or {}).get("ur_rom", ""),
            "description_en": (roadmap.get("description") or {}).get("en", ""),
            "description_ur_rom": (roadmap.get("description") or {}).get("ur_rom", ""),
            "modules": planned, "weeks": weeks, "confidence": confidence}
    plan["fallback_text"] = render_plan(plan, language)
    return plan


def render_plan(plan, language=None):
    language = language or plan.get("language", "en")
    titles = [m["title_ur_rom"] if language == "ur_rom" else m["title_en"] for m in plan.get("modules") or []]
    order = ", ".join(titles)
    if language == "ur_rom":
        return f"Ye order follow karo: {order}. Har module ki practice karo aur resources ke liye [RES:best] dekho."
    return f"Follow this order: {order}. Practise each module and use [RES:best] for resources."


def substitute_resources(text, whitelist):
    """Replace known [RES:id] placeholders; strip unknown ones and raw URLs."""
    whitelist = whitelist or {}

    def replace(match):
        item = whitelist.get(match.group(1))
        if not item:
            return ""
        return item.get("title", "") if isinstance(item, dict) else str(item)

    clean = _RES_RE.sub(replace, str(text or ""))
    allowed = {str(v.get("url")) for v in whitelist.values() if isinstance(v, dict) and v.get("url")}
    return _URL_RE.sub(lambda m: m.group(0) if m.group(0).rstrip(".,") in allowed else "", clean).strip()


def validate_plan(plan, roadmaps):
    roadmap = next((r for r in roadmaps or [] if r.get("id") == plan.get("roadmap_id")), None)
    if not roadmap:
        return ["unknown roadmap"]
    valid_ids = {module.get("id") for module in _modules(roadmap)}
    errors = [f"unknown module {m.get('id')}" for m in plan.get("modules") or [] if m.get("id") not in valid_ids]
    if _URL_RE.search(plan.get("fallback_text", "")):
        errors.append("fallback text contains a raw URL")
    return errors
