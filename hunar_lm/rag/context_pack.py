"""ONE shared Context-Pack Builder used identically by V2 training data, evaluation, and runtime serving."""

from __future__ import annotations

from collections import Counter
import math
import re
from typing import Any
from urllib.parse import urlparse

_BOILERPLATE_LINE_RE = re.compile(
    r"(?:cookie\s*(?:policy|consent|settings)|accept\s+all\s+cookies|privacy\s+policy|"
    r"terms\s+of\s+(?:use|service)|subscribe\s+to\s+newsletter|sign\s+in\s*/\s*sign\s+up|"
    r"all\s+rights\s+reserved|navigation\s+menu|skip\s+to\s+content)",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://\S+")
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9+#._-]*")


def _clean_boilerplate(text: str) -> str:
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = " ".join(raw_line.split()).strip()
        if not line or len(line) < 12:
            continue
        if _BOILERPLATE_LINE_RE.search(line) and len(line) < 140:
            continue
        line = _URL_RE.sub("", line).strip()
        if line:
            lines.append(line)
    if not lines:
        fallback = _URL_RE.sub("", " ".join(str(text or "").split())).strip()
        return fallback
    return " ".join(lines)


def _best_bm25_passage(query: str, text: str, *, max_words: int = 180) -> str:
    """Extract the highest-scoring passage window inside a long document using BM25 overlap."""
    cleaned = _clean_boilerplate(text)
    words = cleaned.split()
    if len(words) <= max_words:
        return cleaned

    q_toks = [t for t in _WORD_RE.findall(str(query or "").lower()) if len(t) > 1]
    if not q_toks:
        return " ".join(words[:max_words])

    q_counts = Counter(q_toks)
    best_score = -1.0
    best_start = 0
    step = max(30, max_words // 3)
    for start in range(0, max(1, len(words) - max_words + step), step):
        win_words = words[start : start + max_words]
        w_toks = _WORD_RE.findall(" ".join(win_words).lower())
        tf = Counter(w_toks)
        score = 0.0
        for qt in q_counts:
            f = tf.get(qt, 0)
            if f > 0:
                score += (f * 2.5) / (f + 1.5)
        if score > best_score:
            best_score = score
            best_start = start

    snippet = " ".join(words[best_start : best_start + max_words]).strip()
    return snippet


def build_context_pack(
    query: str,
    raw_results: list[dict[str, Any]],
    *,
    kb_chunks: list[dict[str, Any]] | None = None,
    max_tokens: int = 1500,
    max_chunks: int = 8,
    per_chunk_max_words: int = 175,
) -> dict[str, Any]:
    """Deterministically build labeled [ctx:c1]..[ctx:cN] context packs shared by train, eval, and live runtime."""
    merged_candidates: list[dict[str, Any]] = []
    for item in kb_chunks or []:
        if isinstance(item, dict):
            merged_candidates.append(
                {
                    "title": str(item.get("title") or "Hunar KB"),
                    "url": str(item.get("url") or ""),
                    "domain": str(item.get("domain") or "hunar-kb"),
                    "text": str(item.get("text") or item.get("content") or ""),
                    "source_type": str(item.get("source_type") or "kb"),
                    "score": float(item.get("score") or 1.0),
                }
            )
    for item in raw_results or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        domain = str(item.get("domain") or (urlparse(url).hostname or "").lower().removeprefix("www.") or "web")
        body = str(item.get("raw_content") or item.get("content") or item.get("text") or "").strip()
        if not body:
            continue
        merged_candidates.append(
            {
                "title": str(item.get("title") or domain),
                "url": url,
                "domain": domain,
                "text": body,
                "source_type": str(item.get("source_type") or "web"),
                "score": float(item.get("score") or 0.5),
            }
        )

    seen_urls: set[str] = set()
    seen_texts: set[str] = set()
    chunks: list[dict[str, Any]] = []
    lines: list[str] = []
    total_est_tokens = 0
    source_urls: list[str] = []

    for cand in merged_candidates:
        if len(chunks) >= max_chunks:
            break
        u_key = cand["url"].lower().rstrip("/")
        if u_key and u_key in seen_urls:
            continue
        passage = _best_bm25_passage(query, cand["text"], max_words=per_chunk_max_words)
        if not passage or len(passage) < 20:
            continue
        text_sig = " ".join(passage.lower().split()[:18])
        if text_sig in seen_texts:
            continue

        cid = f"c{len(chunks) + 1}"
        est_tok = int(math.ceil(len(passage.split()) * 1.33)) + 12
        if chunks and (total_est_tokens + est_tok) > max_tokens:
            # Trim final chunk if enough room remains, otherwise stop cleanly inside budget
            remaining_words = int((max_tokens - total_est_tokens - 14) / 1.33)
            if remaining_words < 24:
                break
            passage = " ".join(passage.split()[:remaining_words]).strip()
            est_tok = int(math.ceil(len(passage.split()) * 1.33)) + 12

        if u_key:
            seen_urls.add(u_key)
            source_urls.append(cand["url"])
        seen_texts.add(text_sig)
        total_est_tokens += est_tok

        label_title = " ".join(cand["title"].split())[:80]
        domain = cand["domain"] or "source"
        chunk_obj = {
            "id": cid,
            "title": label_title,
            "domain": domain,
            "url": cand["url"],
            "source_type": cand["source_type"],
            "text": passage,
            "score": round(cand["score"], 4),
        }
        chunks.append(chunk_obj)
        lines.append(f"[ctx:{cid}] [{label_title} - {domain}] {passage}")

    return {
        "context_text": "\n".join(lines),
        "chunks": chunks,
        "chunk_ids": [c["id"] for c in chunks],
        "source_urls": source_urls,
        "approx_tokens": total_est_tokens,
    }
