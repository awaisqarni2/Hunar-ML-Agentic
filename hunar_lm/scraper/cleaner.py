"""Deterministic cleaner and normalizer for scraped web text and Hunar KB roadmaps."""

from __future__ import annotations

import copy
import html
import re
from typing import Any
from urllib.parse import urlparse

CURRENT_YEAR = "2026"

_YOUTUBE_CHROME_PATTERNS = [
    re.compile(r"^\s*(?:[A-Z]{2}\s+)?Skip navigation\b.*?\bAvatar image\b\s*", re.IGNORECASE),
    re.compile(r"\bSkip navigation\b", re.IGNORECASE),
    re.compile(r"\bAvatar image\b", re.IGNORECASE),
    re.compile(r"^\s*(?:[A-Z]{2}\s+)?Create\s+Avatar\s*", re.IGNORECASE),
    re.compile(r"\bSearch\s+Info\s+Shopping\s+Tap to unmute\b", re.IGNORECASE),
]

_EMPTY_IN_ORDER_RE = re.compile(r"Cover\s+([^:.]+?)\s+in\s+order:\s*\.", re.IGNORECASE)
_IN_ORDER_TRAILING_COMMA_RE = re.compile(r"\bin\s+order:\s*,+", re.IGNORECASE)
_MULTI_SPACE_RE = re.compile(r"\s+")


def clean_text(text: Any) -> str:
    """Strip HTML/YouTube ARIA chrome, replace template tokens, and normalize whitespace."""
    if text is None:
        return ""
    value = html.unescape(str(text))
    value = value.replace("@currentYear@", CURRENT_YEAR)
    value = value.replace("@currentyear@", CURRENT_YEAR)
    for pattern in _YOUTUBE_CHROME_PATTERNS:
        value = pattern.sub(" ", value)
    value = _EMPTY_IN_ORDER_RE.sub(lambda m: f"Cover {m.group(1).strip()} core concepts in structured order.", value)
    value = _IN_ORDER_TRAILING_COMMA_RE.sub("in order:", value)
    value = value.replace("..", ".")
    value = re.sub(r"\s+([.,;:])", r"\1", value)
    value = _MULTI_SPACE_RE.sub(" ", value).strip()
    return value


def is_valid_url(url: Any) -> bool:
    """Return True if url is a well-formed http(s) URL without placeholders or spaces."""
    if not isinstance(url, str):
        return False
    candidate = url.strip()
    if not candidate or any(ch.isspace() for ch in candidate):
        return False
    if "@" in candidate and "currentYear" in candidate:
        return False
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    if "." not in parsed.netloc:
        return False
    return True


def _clean_bi(value: Any) -> Any:
    """Clean a string or bilingual dict {en, ur_rom}."""
    if isinstance(value, dict):
        out = dict(value)
        for key in ("en", "ur_rom"):
            if key in out:
                out[key] = clean_text(out[key])
        return out
    return clean_text(value)


def _en_text(value: Any) -> str:
    if isinstance(value, dict):
        return clean_text(value.get("en") or value.get("ur_rom") or "")
    return clean_text(value)


def _clean_resource_list(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Deduplicate and validate resource entries."""
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not is_valid_url(url) or url in seen_urls:
            continue
        title = clean_text(item.get("title") or "")
        if not title or len(title) < 3:
            title = urlparse(url).netloc
        seen_urls.add(url)
        cleaned_item = dict(item)
        cleaned_item["url"] = url
        cleaned_item["title"] = title
        out.append(cleaned_item)
    return out


def default_activities_for_topic(
    topic_title: str,
    module_title: str,
    resources: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return a clean 4-activity template for a learning topic."""
    first_url = ""
    for res in resources or []:
        if is_valid_url(res.get("url")):
            first_url = res["url"]
            break
    return [
        {
            "type": "read",
            "title": f"Understand {topic_title}",
            "instructions": f"Read core concepts and examples for {topic_title} inside {module_title}.",
            "est_minutes": 15,
            "effort_weight": 1.0,
            "is_required": True,
            "resource_url": first_url or None,
        },
        {
            "type": "practice",
            "title": f"Hands-on {topic_title} drill",
            "instructions": f"Complete 2-3 guided exercises applying {topic_title} without copying solutions blindly.",
            "est_minutes": 25,
            "effort_weight": 1.5,
            "is_required": True,
            "resource_url": None,
        },
        {
            "type": "quiz",
            "title": f"{topic_title} concept check",
            "instructions": f"Answer 3-5 diagnostic questions on {topic_title} (70%+ required for skill mastery).",
            "est_minutes": 10,
            "effort_weight": 1.5,
            "is_required": True,
            "resource_url": None,
        },
        {
            "type": "project",
            "title": f"Mini task: {topic_title}",
            "instructions": f"Build a small verifiable output demonstrating {topic_title} in practice.",
            "est_minutes": 30,
            "effort_weight": 2.0,
            "is_required": False,
            "resource_url": None,
        },
    ]


def _match_scraped_docs(
    roadmap_id: str,
    roadmap_title: str,
    module_title: str,
    scraped_docs: list[dict[str, Any]] | None,
    limit: int = 2,
) -> list[dict[str, Any]]:
    """Find top matching scraped official/encyclopedic docs for a module."""
    if not scraped_docs:
        return []
    mod_tokens = {
        tok for tok in re.findall(r"[a-z0-9]+", f"{roadmap_title} {module_title}".lower())
        if len(tok) > 2
    }
    if not mod_tokens:
        return []
    scored: list[tuple[float, dict[str, Any]]] = []
    for doc in scraped_docs:
        track = str(doc.get("track") or "").lower()
        doc_text = f"{doc.get('topic', '')} {doc.get('title', '')} {track}".lower()
        doc_tokens = set(re.findall(r"[a-z0-9]+", doc_text))
        overlap = len(mod_tokens & doc_tokens)
        if track == roadmap_id.lower():
            overlap += 1.5
        if overlap >= 1.5 and is_valid_url(doc.get("url")):
            scored.append((overlap, doc))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for _, doc in scored:
        url = doc["url"]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        results.append(
            {
                "title": clean_text(doc.get("title") or doc.get("topic") or url),
                "url": url,
                "kind": "doc",
                "source_name": doc.get("source_name", "web"),
                "summary": clean_text(doc.get("summary") or "")[:280],
            }
        )
        if len(results) >= limit:
            break
    return results


def clean_kb_roadmap(
    roadmap: dict[str, Any],
    scraped_docs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return a deeply cleaned, 5-level-ready copy of a Hunar KB roadmap."""
    cleaned = copy.deepcopy(roadmap)
    roadmap_id = str(cleaned.get("id") or "roadmap").strip()
    cleaned["title"] = _clean_bi(cleaned.get("title") or roadmap_id)
    roadmap_title = _en_text(cleaned["title"])
    cleaned["description"] = _clean_bi(
        cleaned.get("description") or f"Structured step-by-step learning roadmap for {roadmap_title}."
    )
    cleaned["provenance"] = clean_text(cleaned.get("provenance") or "")

    phases_out: list[dict[str, Any]] = []
    for phase in cleaned.get("phases") or []:
        p = dict(phase)
        p["title"] = _clean_bi(p.get("title") or "Phase")
        p_title = _en_text(p["title"])
        p["description"] = _clean_bi(p.get("description") or f"Master core competencies in {p_title}.")
        p["objective"] = _clean_bi(p.get("objective") or p["description"])

        modules_out: list[dict[str, Any]] = []
        for mod in p.get("modules") or []:
            m = dict(mod)
            m["title"] = _clean_bi(m.get("title") or "Module")
            mod_title = _en_text(m["title"])
            m["description"] = _clean_bi(
                m.get("description") or f"Build practical skills in {mod_title} through guided concepts and exercises."
            )
            m["how_to_learn"] = clean_text(m.get("how_to_learn") or _en_text(m["description"]))
            m["why_it_matters"] = _clean_bi(m.get("why_it_matters") or f"{mod_title} is essential for {roadmap_title}.")
            m["project"] = _clean_bi(m.get("project") or f"Build a small practical {mod_title} project.")
            m["assessment"] = _clean_bi(m.get("assessment") or f"Complete the {mod_title} concept check and exercise.")
            m["outcomes"] = [_clean_bi(o) for o in (m.get("outcomes") or [])] or [
                {"en": f"Apply {mod_title} concepts in real tasks.", "ur_rom": f"{mod_title} ko real tasks mein apply karein."}
            ]
            m["practice_tasks"] = [_clean_bi(t) for t in (m.get("practice_tasks") or [])] or [
                {"en": f"Complete guided practice for {mod_title}.", "ur_rom": f"{mod_title} ki guided practice mukammal karein."}
            ]

            videos = _clean_resource_list(m.get("videos"))
            docs = _clean_resource_list(m.get("docs"))
            extra_docs = _match_scraped_docs(roadmap_id, roadmap_title, mod_title, scraped_docs, limit=2)
            seen_doc_urls = {d["url"] for d in docs}
            for ed in extra_docs:
                if ed["url"] not in seen_doc_urls:
                    docs.append({"title": ed["title"], "url": ed["url"], "kind": "doc"})
                    seen_doc_urls.add(ed["url"])

            m["videos"] = videos[:3]
            m["docs"] = docs[:4]
            m["recommendations"] = _clean_resource_list(videos[:2] + docs[:3])

            topics_out: list[dict[str, Any]] = []
            for topic in m.get("topics") or []:
                t = dict(topic)
                t["title"] = _clean_bi(t.get("title") or mod_title)
                t_title = _en_text(t["title"])
                t_details = clean_text(t.get("details") or "")
                t["details"] = t_details
                t["description"] = _clean_bi(
                    t.get("description") or t_details or f"Learn {t_title} inside {mod_title} and apply it with hands-on practice."
                )
                t["completion_criteria"] = _clean_bi(
                    t.get("completion_criteria") or f"Can explain and apply {t_title} in practice."
                )
                t["videos"] = _clean_resource_list(t.get("videos"))[:2]
                t["docs"] = _clean_resource_list(t.get("docs"))[:2]
                if not t["docs"] and docs:
                    t["docs"] = docs[:1]
                t["recommendations"] = _clean_resource_list(t["videos"] + t["docs"])
                t["activities"] = default_activities_for_topic(
                    t_title, mod_title, t["docs"] or t["videos"] or m["recommendations"]
                )
                topics_out.append(t)

            if not topics_out:
                topics_out.append(
                    {
                        "id": f"{m.get('id', 'm')}-1",
                        "title": {"en": f"{mod_title} Fundamentals", "ur_rom": f"{mod_title} Fundamentals"},
                        "description": {
                            "en": f"Learn and practice the essentials of {mod_title}.",
                            "ur_rom": f"{mod_title} ke bunyadi concepts seekhein aur practice karein.",
                        },
                        "est_minutes": 45,
                        "type": "learn",
                        "keywords": [mod_title.lower()],
                        "completion_criteria": {"en": f"Can explain and apply {mod_title}.", "ur_rom": f"{mod_title} samjha sakein."},
                        "videos": m["videos"][:1],
                        "docs": m["docs"][:1],
                        "recommendations": m["recommendations"][:2],
                        "activities": default_activities_for_topic(mod_title, mod_title, m["recommendations"]),
                    }
                )

            m["topics"] = topics_out
            modules_out.append(m)

        p["modules"] = modules_out
        phases_out.append(p)

    cleaned["phases"] = phases_out
    return cleaned
