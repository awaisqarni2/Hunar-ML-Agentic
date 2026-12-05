"""Local evidence corpus for HunarML.

The corpus is built from Hunar's stored roadmap.sh snapshots. Those
snapshots are real project data already in the repo, so the ML build
can answer and research offline without inventing sources.
"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

from .text import BM25Index, chunk_text

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROADMAP_DIR = BACKEND_DIR / "knowledge" / "roadmaps"


def _resource_text(topic):
    parts = []
    for sub in topic.get("subtopics") or []:
        if isinstance(sub, dict) and sub.get("title"):
            parts.append(str(sub["title"]))
    for res in topic.get("resources") or []:
        if isinstance(res, dict):
            title = str(res.get("title") or "").strip()
            url = str(res.get("url") or "").strip()
            if title or url:
                parts.append(f"{title} {url}".strip())
    return ", ".join(parts)


@lru_cache(maxsize=1)
def load_stored_roadmaps():
    """Load stored roadmap JSON files from backend/knowledge/roadmaps."""
    roadmaps = []
    for path in sorted(ROADMAP_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and data.get("topics"):
            roadmaps.append(data)
    return roadmaps


@lru_cache(maxsize=1)
def build_corpus():
    """Build searchable evidence chunks from stored roadmaps."""
    chunks = []
    today = date.today().isoformat()
    for roadmap in load_stored_roadmaps():
        title = str(roadmap.get("title") or roadmap.get("key") or "Roadmap")
        url = str(roadmap.get("source_url") or "")
        intro = f"{title}. {roadmap.get('description') or ''}"
        for part in chunk_text(intro):
            chunks.append({
                "title": title,
                "url": url,
                "content": part,
                "text": f"{title} {part}",
                "category": "roadmap_sh",
                "retrieved_at": today,
            })
        for topic in roadmap.get("topics") or []:
            if not isinstance(topic, dict):
                continue
            topic_title = str(topic.get("title") or "").strip()
            if not topic_title:
                continue
            detail = _resource_text(topic)
            text = f"{title}: {topic_title}. {detail}".strip()
            for part in chunk_text(text):
                chunks.append({
                    "title": f"{title} — {topic_title}",
                    "url": url,
                    "content": part,
                    "text": part,
                    "category": "roadmap_sh",
                    "retrieved_at": today,
                })
            for res in topic.get("resources") or []:
                if not isinstance(res, dict):
                    continue
                res_url = str(res.get("url") or "").strip()
                res_title = str(res.get("title") or "").strip()
                if res_url.startswith(("http://", "https://")) and res_title:
                    chunks.append({
                        "title": res_title,
                        "url": res_url,
                        "content": f"{topic_title} resource for {title}: {res_title}",
                        "text": f"{title} {topic_title} {res_title}",
                        "category": "resource",
                        "retrieved_at": today,
                    })
    # Add KB core roadmaps so offline answers cover every catalogue role,
    # not only the 13 stored snapshots.
    try:
        from knowledge.kb_build import build_kb
        for roadmap in build_kb()[0]:
            title = (roadmap.get("title") or {}).get("en", roadmap.get("id", "Roadmap"))
            for phase in roadmap.get("phases") or []:
                for module in phase.get("modules") or []:
                    module_title = (module.get("title") or {}).get("en", "")
                    desc = (module.get("description") or {}).get("en", "")
                    topics = ", ".join((topic.get("title") or {}).get("en", "") for topic in module.get("topics") or [])
                    content = f"{title}: {module_title}. {desc} Topics: {topics}.".strip()
                    chunks.append({"title": f"{title} — {module_title}", "url": "", "content": content,
                                   "text": content, "category": "kb_core", "retrieved_at": today})
    except Exception:
        pass
    # Also index freshly scraped verified web knowledge if available.
    try:
        scraped_path = BACKEND_DIR.parent / "hunar_lm" / "data" / "scraped_web_knowledge.jsonl"
        if scraped_path.exists():
            for line in scraped_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                title = str(item.get("title") or item.get("topic") or "").strip()
                summary = str(item.get("summary") or "").strip()
                url = str(item.get("url") or "").strip()
                if title and summary:
                    chunks.append({
                        "title": title,
                        "url": url,
                        "content": summary,
                        "text": f"{item.get('track', '')} {title} {summary}",
                        "category": "verified_web",
                        "retrieved_at": str(item.get("fetched_at") or today)[:10],
                    })
    except Exception:
        pass
    return chunks


@lru_cache(maxsize=1)
def _index():
    return BM25Index(build_corpus())


def search_corpus(query, *, top_k=8, include_domains=None):
    """Search the local corpus and return source dictionaries."""
    domains = {d.lower() for d in (include_domains or [])}
    results = []
    for score, doc in _index().search(query, top_k=max(top_k * 3, top_k)):
        url = str(doc.get("url") or "")
        if domains and not any(d in url.lower() for d in domains):
            continue
        results.append({
            "title": doc.get("title") or url,
            "url": url,
            "content": doc.get("content") or "",
            "score": float(score),
            "category": doc.get("category") or "local",
            "retrieved_at": doc.get("retrieved_at") or date.today().isoformat(),
        })
        if len(results) >= top_k:
            break
    return results


def find_stored_roadmap(goal_text):
    """Find the stored roadmap whose title/key best matches a goal."""
    goal = str(goal_text or "").lower()
    best = None
    best_score = 0
    for roadmap in load_stored_roadmaps():
        hay = f"{roadmap.get('key','')} {roadmap.get('title','')} {roadmap.get('roadmap_sh_slug','')}".lower()
        score = sum(1 for word in goal.replace("-", " ").split() if word and word in hay)
        if score > best_score:
            best = roadmap
            best_score = score
    return best if best_score else None
