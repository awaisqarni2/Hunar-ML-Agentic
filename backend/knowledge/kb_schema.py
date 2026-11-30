"""Bilingual Hunar knowledge-base schema validation.

Every text field that learners see carries English and Roman Urdu.
Missing Roman Urdu is allowed only as a flagged fallback to English;
empty English is never valid.
"""
TEXT_FIELDS = ("title", "description", "why_it_matters")


def _is_bilingual(value):
    return isinstance(value, dict) and bool(str(value.get("en", "")).strip()) and "ur_rom" in value


def validate_roadmap_kb(roadmap):
    errors = []
    for field in ("id", "title", "phases"):
        if not roadmap.get(field):
            errors.append(f"missing {field}")
    if roadmap.get("title") and not _is_bilingual(roadmap["title"]):
        errors.append("roadmap title must have en and ur_rom")
    if roadmap.get("description") and not _is_bilingual(roadmap["description"]):
        errors.append("roadmap description must have en and ur_rom")
    seen_ids = set()
    for phase in roadmap.get("phases", []):
        if phase.get("description") and not _is_bilingual(phase["description"]):
            errors.append(f"phase {phase.get('id')} description must be bilingual")
        if not phase.get("modules"):
            errors.append(f"phase {phase.get('id')} has no modules")
        for module in phase.get("modules", []):
            if module.get("id") in seen_ids:
                errors.append(f"duplicate module id {module.get('id')}")
            seen_ids.add(module.get("id"))
            for field in TEXT_FIELDS:
                if field in module and not _is_bilingual(module[field]):
                    errors.append(f"module {module.get('id')} field {field} must be bilingual")
            for topic in module.get("topics", []):
                if topic.get("description") and not _is_bilingual(topic["description"]):
                    errors.append(f"topic {topic.get('id')} description must be bilingual")
                if not topic.get("est_minutes"):
                    errors.append(f"topic {topic.get('id')} missing est_minutes")
                for resource in (topic.get("recommendations") or []) + (topic.get("videos") or []):
                    if isinstance(resource, dict) and resource.get("url") and not str(resource["url"]).startswith("http"):
                        errors.append(f"topic {topic.get('id')} resource url must start with http")
    return errors
