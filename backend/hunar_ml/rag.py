"""Hybrid RAG intelligence for Hunar-Qwen (BM25 + Char/Word TF-IDF + RRF).

Uses verified scraped web knowledge (`hunar_lm/data/scraped_web_knowledge.jsonl`)
and the cleaned unified KB (`hunar_lm/data/verified_kb_v3.json`) with zero
external API calls and pure Python stdlib math.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from .text import BM25Index, tokenize

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "hunar_lm" / "data"
SCRAPED_JSONL = DATA_DIR / "scraped_web_knowledge.jsonl"
VERIFIED_KB_JSON = DATA_DIR / "verified_kb_v3.json"

_SYNONYM_MAP = {
    "ml": "machine learning",
    "ai": "artificial intelligence llm",
    "dl": "deep learning",
    "k8s": "kubernetes",
    "js": "javascript",
    "ts": "typescript",
    "db": "database sql",
    "dsa": "data structure algorithm",
    "oop": "object oriented programming",
    "cv": "computer vision",
    "nlp": "natural language processing",
    "sec": "cybersecurity security",
    "banna": "become roadmap",
    "seekhna": "learn roadmap",
    "samjhao": "explain",
    "smjhao": "explain",
    "btao": "explain",
    "batao": "explain",
    "farq": "difference compare",
    "kesy": "how",
    "kaisy": "how",
    "madad": "help",
}

_RELEVANCE_STOPWORDS = {
    "a", "an", "and", "ap", "aap", "are", "as", "at", "be", "bhai", "by", "can",
    "do", "does", "for", "from", "guide", "hai", "hain", "hal", "haal", "hello",
    "hey", "hi", "ho", "hota", "hoti", "how", "i", "in", "is", "it", "ka", "kaise",
    "kaisy", "kar", "karein", "karo", "karoon", "karun", "ke", "kesy", "ki", "kia",
    "ko", "kya", "lekin", "me", "mein", "mera", "meri", "mjhe", "mujhe", "my",
    "nahi", "nhi", "of", "on", "or", "par", "pe", "please", "plz", "r", "salam",
    "se", "tell", "thank", "thanks", "that", "the", "theek", "this", "to", "u",
    "what", "who", "why", "with", "write", "yaar", "yar", "you", "your",
}


def _expand_query(query: str) -> str:
    raw = str(query or "").strip()
    tokens = re.findall(r"[a-zA-Z0-9+#.-]+", raw.lower())
    extras = [_SYNONYM_MAP[t] for t in tokens if t in _SYNONYM_MAP]
    if extras:
        return f"{raw} {' '.join(extras)}"
    return raw


def _char_ngrams(text: str, n: int = 3) -> list[str]:
    clean = " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))
    if len(clean) < n:
        return [clean] if clean else []
    return [clean[i : i + n] for i in range(len(clean) - n + 1)]


class _HybridTfidfCosine:
    """Lightweight word + char-3gram TF-IDF cosine index in pure Python."""

    def __init__(self, documents: list[dict[str, Any]], text_key: str = "text") -> None:
        self.documents = list(documents or [])
        self.doc_vecs: list[dict[str, float]] = []
        self.doc_norms: list[float] = []

        doc_freq: Counter[str] = Counter()
        term_lists: list[Counter[str]] = []
        for doc in self.documents:
            txt = str(doc.get(text_key, ""))
            words = tokenize(txt)
            ngrams = _char_ngrams(txt, 3)
            tf = Counter(words)
            for ng, cnt in Counter(ngrams).items():
                tf[f"g3:{ng}"] += cnt * 0.45
            term_lists.append(tf)
            doc_freq.update(tf.keys())

        total = max(1, len(self.documents))
        self.idf = {
            term: math.log((total + 1.0) / (freq + 1.0)) + 1.0
            for term, freq in doc_freq.items()
        }

        for tf in term_lists:
            vec: dict[str, float] = {}
            sq = 0.0
            for term, count in tf.items():
                weight = (1.0 + math.log(count)) * self.idf.get(term, 1.0)
                vec[term] = weight
                sq += weight * weight
            self.doc_vecs.append(vec)
            self.doc_norms.append(math.sqrt(sq) or 1.0)

    def search(self, query: str, *, top_k: int = 12) -> list[tuple[float, int]]:
        if not self.documents:
            return []
        words = tokenize(query)
        ngrams = _char_ngrams(query, 3)
        q_tf = Counter(words)
        for ng, cnt in Counter(ngrams).items():
            q_tf[f"g3:{ng}"] += cnt * 0.45
        if not q_tf:
            return []

        q_vec: dict[str, float] = {}
        q_sq = 0.0
        for term, count in q_tf.items():
            if term not in self.idf:
                continue
            w = (1.0 + math.log(count)) * self.idf[term]
            q_vec[term] = w
            q_sq += w * w
        q_norm = math.sqrt(q_sq)
        if q_norm <= 0.0:
            return []

        scored: list[tuple[float, int]] = []
        for idx, d_vec in enumerate(self.doc_vecs):
            dot = 0.0
            for term, qw in q_vec.items():
                dw = d_vec.get(term)
                if dw:
                    dot += qw * dw
            if dot > 0.0:
                sim = dot / (q_norm * self.doc_norms[idx])
                scored.append((sim, idx))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[:top_k]


def _load_rag_documents() -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    if SCRAPED_JSONL.exists():
        for line in SCRAPED_JSONL.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except Exception:
                continue
            title = str(item.get("title") or item.get("topic") or "").strip()
            summary = str(item.get("summary") or "").strip()
            headings = " ".join(item.get("headings") or [])
            track = str(item.get("track") or "").strip()
            docs.append(
                {
                    "id": str(item.get("id") or f"web_{len(docs)}"),
                    "title": title,
                    "url": str(item.get("url") or "").strip(),
                    "snippet": summary[:420],
                    "track": track,
                    "source_name": str(item.get("source_name") or "Web"),
                    "text": f"{track.replace('_', ' ')} {item.get('topic', '')} {title} {headings} {summary}",
                }
            )

    roadmaps: list[dict[str, Any]] = []
    if VERIFIED_KB_JSON.exists():
        try:
            kb_data = json.loads(VERIFIED_KB_JSON.read_text(encoding="utf-8"))
            roadmaps = kb_data.get("roadmaps") or []
        except Exception:
            roadmaps = []
    if not roadmaps:
        try:
            from knowledge.kb_build import build_kb

            roadmaps = build_kb()[0]
        except Exception:
            roadmaps = []

    for rm in roadmaps:
        rm_id = str(rm.get("id") or "").strip()
        rm_title = (rm.get("title") or {}).get("en", rm_id) if isinstance(rm.get("title"), dict) else str(rm.get("title") or rm_id)
        for phase in rm.get("phases") or []:
            p_title = (phase.get("title") or {}).get("en", "") if isinstance(phase.get("title"), dict) else str(phase.get("title") or "")
            for mod in phase.get("modules") or []:
                mod_id = str(mod.get("id") or "m")
                mod_title = (mod.get("title") or {}).get("en", "") if isinstance(mod.get("title"), dict) else str(mod.get("title") or "")
                mod_desc = (mod.get("description") or {}).get("en", "") if isinstance(mod.get("description"), dict) else str(mod.get("description") or "")
                topics = [
                    (t.get("title") or {}).get("en", "") if isinstance(t.get("title"), dict) else str(t.get("title") or "")
                    for t in (mod.get("topics") or [])
                ]
                res_url = ""
                for candidate in (mod.get("docs") or []) + (mod.get("videos") or []):
                    if isinstance(candidate, dict) and candidate.get("url"):
                        res_url = str(candidate["url"])
                        break
                snippet = f"{rm_title} ({p_title}) -> {mod_title}: {mod_desc} Topics: {', '.join(topics[:8])}."
                docs.append(
                    {
                        "id": f"kb_{rm_id}_{mod_id}",
                        "title": f"{rm_title} — {mod_title}",
                        "url": res_url,
                        "snippet": snippet[:420],
                        "track": rm_id,
                        "source_name": "Hunar Verified KB",
                        "text": f"{rm_id.replace('_', ' ')} {rm_title} {p_title} {mod_title} {mod_desc} {' '.join(topics)}",
                    }
                )
    return docs


@lru_cache(maxsize=1)
def _rag_indices() -> tuple[list[dict[str, Any]], BM25Index, _HybridTfidfCosine]:
    docs = _load_rag_documents()
    indexed_docs = [{"idx": i, **d} for i, d in enumerate(docs)]
    bm25 = BM25Index(indexed_docs, text_key="text")
    tfidf = _HybridTfidfCosine(indexed_docs, text_key="text")
    return indexed_docs, bm25, tfidf


def clear_rag_cache() -> None:
    """Clear cached RAG indices (e.g., after scraping new knowledge)."""
    _rag_indices.cache_clear()


def retrieve_rag_evidence(
    query: str,
    *,
    track: str | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Retrieve top_k evidence chunks using BM25 + TF-IDF Cosine + RRF."""
    docs, bm25, tfidf = _rag_indices()
    if not docs or not str(query or "").strip():
        return []

    expanded = _expand_query(query)
    pool_k = max(top_k * 4, 16)
    bm25_hits = bm25.search(expanded, top_k=pool_k)
    tfidf_hits = tfidf.search(expanded, top_k=pool_k)

    rrf_k = 40.0
    scores: dict[int, float] = {}
    for rank, (_score, doc) in enumerate(bm25_hits, start=1):
        idx = int(doc["idx"])
        scores[idx] = scores.get(idx, 0.0) + 1.0 / (rrf_k + rank)

    for rank, (_sim, idx) in enumerate(tfidf_hits, start=1):
        scores[idx] = scores.get(idx, 0.0) + 1.0 / (rrf_k + rank)

    norm_track = str(track or "").strip().lower().replace(" ", "_")
    for idx in list(scores.keys()):
        doc = docs[idx]
        if norm_track and doc.get("track", "").lower() == norm_track:
            scores[idx] += 0.015
        if doc.get("source_name") not in {"Hunar Verified KB", ""}:
            scores[idx] += 0.005

    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    out: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for idx, score in ranked:
        doc = docs[idx]
        dedupe_key = f"{doc['title'].lower()}|{doc['url']}"
        if dedupe_key in seen_titles:
            continue
        seen_titles.add(dedupe_key)
        out.append(
            {
                "id": doc["id"],
                "title": doc["title"],
                "url": doc["url"],
                "snippet": doc["snippet"],
                "track": doc["track"],
                "source_name": doc["source_name"],
                "score": round(score, 5),
            }
        )
        if len(out) >= top_k:
            break
    return out


def filter_relevant_evidence(
    query: str,
    evidence: list[dict[str, Any]] | None,
    *,
    min_overlap: int = 1,
) -> list[dict[str, Any]]:
    """Drop unrelated KB hits (e.g. on casual greetings) so Sources stay clean and relevant."""
    items = list(evidence or [])
    if not items:
        return []
    expanded = _expand_query(query)
    q_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", expanded.lower())
        if len(tok) >= 2 and tok not in _RELEVANCE_STOPWORDS
    }
    if not q_tokens:
        return []

    filtered: list[dict[str, Any]] = []
    for item in items:
        src_name = str(item.get("source_name") or "").lower()
        if "live web" in src_name:
            filtered.append(item)
            continue
        blob = " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("snippet") or ""),
                str(item.get("track") or "").replace("_", " "),
            ]
        ).lower()
        doc_tokens = set(re.findall(r"[a-z0-9]+", blob))
        if len(q_tokens & doc_tokens) >= min_overlap:
            filtered.append(item)
    return filtered


def retrieve_with_live_web(
    query: str,
    *,
    track: str | None = None,
    top_k: int = 6,
    allow_live_scrape: bool = True,
    live_timeout: float = 4.5,
) -> list[dict[str, Any]]:
    """Retrieve local Hybrid RAG evidence and live-scraped web docs in parallel."""
    import os
    from concurrent.futures import ThreadPoolExecutor

    if not allow_live_scrape or os.environ.get("HUNAR_ML_OFFLINE") == "1":
        return retrieve_rag_evidence(query, track=track, top_k=top_k)

    def _run_live() -> list[dict[str, Any]]:
        try:
            from .live_scraper import live_scrape_goal_resources

            return live_scrape_goal_resources(query, max_results=max(2, top_k // 2))
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=2) as pool:
        local_fut = pool.submit(retrieve_rag_evidence, query, track=track, top_k=top_k)
        live_fut = pool.submit(_run_live)
        hits = local_fut.result()
        try:
            live_hits = live_fut.result(timeout=live_timeout)
        except Exception:
            live_hits = []

    if not live_hits:
        return hits

    unique_live: list[dict[str, Any]] = []
    seen_live_urls: set[str] = set()
    for live in live_hits:
        url = str(live.get("url") or "").strip()
        if url and url in seen_live_urls:
            continue
        if url:
            seen_live_urls.add(url)
        unique_live.append(
            {
                "id": live.get("id", "live"),
                "title": live.get("title", ""),
                "url": url,
                "snippet": live.get("snippet", ""),
                "track": track or "",
                "source_name": live.get("source_name", "Live Web"),
                "score": 0.045,
            }
        )

    live_slots = min(len(unique_live), max(1, top_k // 3))
    local_slots = max(1, top_k - live_slots)

    merged: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for item in hits[:local_slots]:
        url = str(item.get("url") or "").strip()
        if url:
            seen_urls.add(url)
        merged.append(item)

    for item in unique_live:
        url = item["url"]
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        merged.append(item)
        if len(merged) >= top_k:
            break

    for item in hits[local_slots:]:
        if len(merged) >= top_k:
            break
        url = str(item.get("url") or "").strip()
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        merged.append(item)

    return merged[:top_k]


def extract_verified_urls(evidence_list: list[dict[str, Any]] | None) -> set[str]:
    """Return all valid http(s) URLs present in retrieved evidence."""
    urls: set[str] = set()
    for item in evidence_list or []:
        url = str(item.get("url") or "").strip()
        if url.startswith(("http://", "https://")):
            urls.add(url)
    return urls


def format_rag_context(
    evidence_list: list[dict[str, Any]] | None,
    user_profile: dict[str, Any] | None = None,
) -> str:
    """Format compact grounded RAG + user profile block for Hunar-Qwen prompts."""
    lines: list[str] = []
    if user_profile:
        goal = user_profile.get("goal") or "Not set"
        level = user_profile.get("level") or "Beginner"
        skills = ", ".join(user_profile.get("skills") or []) or "None listed"
        daily = user_profile.get("daily_minutes") or 60
        weak = ", ".join(user_profile.get("identified_weaknesses") or []) or "None"
        lines.append(
            f"User Profile: Goal={goal} | Level={level} | DailyMinutes={daily} | KnownSkills={skills} | Weaknesses={weak}"
        )
    if evidence_list:
        lines.append("Verified Hunar RAG Context (cite ONLY URLs listed below; never invent URLs):")
        for item in evidence_list:
            url_part = f" | URL: {item['url']}" if item.get("url") else ""
            lines.append(
                f"- [{item.get('id', 'kb')}] {item.get('title', 'Resource')} ({item.get('source_name', 'KB')}){url_part}: {item.get('snippet', '')}"
            )
    return "\n".join(lines)
