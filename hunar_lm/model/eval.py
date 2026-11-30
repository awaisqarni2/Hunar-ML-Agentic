"""Small evaluation helpers for Hunar-LM checkpoints."""


def perplexity_from_loss(loss):
    import math
    return math.exp(loss)


def roadmap_draft_score(valid_json, placeholders_used, invented_urls):
    score = 0.0
    score += 0.5 if valid_json else 0.0
    score += 0.3 if placeholders_used else 0.0
    score += 0.2 if invented_urls == 0 else 0.0
    return score


def schema_valid_rate(outputs, validator):
    """Fraction of outputs accepted by validator; 0.0 for no outputs."""
    outputs = list(outputs or [])
    if not outputs:
        return 0.0
    return sum(1 for item in outputs if validator(item)) / len(outputs)


def invented_url_rate(texts, allowed_urls):
    """Fraction of texts containing a URL outside the allowed set."""
    import re
    texts = list(texts or [])
    if not texts:
        return 0.0
    allowed = set(allowed_urls or [])
    bad = 0
    for text in texts:
        urls = re.findall(r"https?://[^\s)]+", str(text))
        if any(url.rstrip(".,") not in allowed for url in urls):
            bad += 1
    return bad / len(texts)


def placeholder_correctness(texts):
    """Fraction of texts with no leftover [[...]] placeholders."""
    texts = list(texts or [])
    if not texts:
        return 0.0
    return sum(1 for text in texts if "[[" not in str(text)) / len(texts)


def module_precision_recall_f1(predicted_ids, gold_ids):
    """Roadmap module quality against a gold module set."""
    predicted = list(predicted_ids or [])
    gold = set(gold_ids or [])
    if not predicted and not gold:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    hits = sum(1 for item in predicted if item in gold)
    precision = hits / len(predicted) if predicted else 0.0
    recall = hits / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def invented_resource_rate(texts, allowed_ids):
    """Fraction of texts with a [RES:id] outside the whitelist."""
    import re
    texts = list(texts or [])
    if not texts:
        return 0.0
    allowed = set(allowed_ids or [])
    bad = 0
    for text in texts:
        ids = re.findall(r"\[RES:([^\]]+)\]", str(text))
        if any(item not in allowed for item in ids):
            bad += 1
    return bad / len(texts)


def language_consistency(module_ids_en, module_ids_ur_rom):
    """Jaccard overlap: same profile should select same modules."""
    en = set(module_ids_en or [])
    ur = set(module_ids_ur_rom or [])
    if not en and not ur:
        return 1.0
    return round(len(en & ur) / len(en | ur), 4)


def kb_coverage(roadmaps):
    """Count KB roles/modules/topics and bilingual coverage honestly."""
    roles = list(roadmaps or [])
    modules = topics = ur_rom_topics = modules_with_video = topics_with_video = videos = 0
    for roadmap in roles:
        for phase in roadmap.get("phases") or []:
            for module in phase.get("modules") or []:
                modules += 1
                if module.get("videos"):
                    modules_with_video += 1
                videos += len(module.get("videos") or [])
                for topic in module.get("topics") or []:
                    topics += 1
                    if topic.get("videos"):
                        topics_with_video += 1
                    videos += len(topic.get("videos") or [])
                    title = topic.get("title") or {}
                    if isinstance(title, dict) and title.get("ur_rom") and title.get("ur_rom") != title.get("en"):
                        ur_rom_topics += 1
    return {"roles": len(roles), "modules": modules, "topics": topics, "videos": videos,
            "modules_with_video_percent": round(100 * modules_with_video / modules, 2) if modules else 0.0,
            "topics_with_video_percent": round(100 * topics_with_video / topics, 2) if topics else 0.0,
            "ur_rom_topic_percent": round(100 * ur_rom_topics / topics, 2) if topics else 0.0,
            "avg_modules_per_role": round(modules / len(roles), 2) if roles else 0.0}
