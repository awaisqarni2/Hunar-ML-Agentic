"""SQLite-backed offline BM25 RAG index with 200-400 token chunking and write-through indexing."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAG_DB = ROOT / "hunar_lm" / "data" / "hunar_v2_rag.sqlite3"
DEFAULT_KB_JSON = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#._-]*")
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what",
    "which", "who", "with", "you", "your",
})


def _tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(str(text or "").lower()) if len(t) > 1 and t not in STOPWORDS]


def chunk_text(text: str, *, chunk_words: int = 240, overlap_words: int = 40) -> list[str]:
    """Split text into ~200-400 token overlapping chunks suitable for 1.7B context packs."""
    words = str(text or "").split()
    if not words:
        return []
    if len(words) <= chunk_words:
        return [" ".join(words)]
    step = max(40, chunk_words - overlap_words)
    chunks: list[str] = []
    for start in range(0, len(words), step):
        piece = words[start : start + chunk_words]
        if piece:
            chunks.append(" ".join(piece))
        if start + chunk_words >= len(words):
            break
    return chunks


class OfflineRAGIndex:
    """Lightweight SQLite BM25 index (< 60 MB footprint) with write-through web/KB/lesson storage."""

    def __init__(self, db_path: str | Path = DEFAULT_RAG_DB) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    volatility TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    text TEXT NOT NULL,
                    tokens_json TEXT NOT NULL,
                    word_count INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rag_type ON rag_chunks(source_type);
                CREATE INDEX IF NOT EXISTS idx_rag_topic ON rag_chunks(topic);
                """
            )

    def index_document(
        self,
        *,
        doc_id: str,
        text: str,
        title: str = "",
        source_url: str = "",
        topic: str = "",
        volatility: str = "medium",
        source_type: str = "web",
        fetched_at: str | None = None,
    ) -> int:
        """Chunk a document into overlapping passages and upsert into SQLite index."""
        clean_text = " ".join(str(text or "").split()).strip()
        if len(clean_text) < 20:
            return 0
        f_at = fetched_at or datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        domain = (urlparse(source_url).hostname or "").lower().removeprefix("www.") if source_url else "hunar-kb"
        pieces = chunk_text(clean_text, chunk_words=240, overlap_words=40)
        written = 0
        with self._lock, self._connect() as conn:
            for idx, piece in enumerate(pieces):
                toks = _tokenize(f"{title} {topic} {piece}")
                if not toks:
                    continue
                digest = hashlib.sha1(f"{doc_id}|{idx}".encode("utf-8")).hexdigest()[:16]
                cid = f"{source_type}_{digest}"
                conn.execute(
                    """
                    INSERT INTO rag_chunks (
                        chunk_id, doc_id, source_url, title, domain, fetched_at,
                        topic, volatility, source_type, text, tokens_json, word_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(chunk_id) DO UPDATE SET
                        text=excluded.text,
                        tokens_json=excluded.tokens_json,
                        fetched_at=excluded.fetched_at,
                        topic=excluded.topic
                    """,
                    (
                        cid,
                        doc_id,
                        source_url,
                        str(title or doc_id).strip(),
                        domain,
                        f_at,
                        str(topic or "").strip(),
                        volatility,
                        source_type,
                        piece,
                        json.dumps(toks),
                        len(piece.split()),
                    ),
                )
                written += 1
        return written

    def index_web_results(
        self,
        query: str,
        results: list[dict[str, Any]],
        *,
        volatility: str = "medium",
        fetched_at: str | None = None,
    ) -> int:
        """Write-through helper: index live Tavily/ddgs results so offline mode finds them later."""
        total = 0
        for r in results or []:
            if not isinstance(r, dict):
                continue
            url = str(r.get("url") or "").strip()
            title = str(r.get("title") or query).strip()
            body = str(r.get("raw_content") or r.get("content") or r.get("text") or "").strip()
            if not body:
                continue
            doc_id = hashlib.sha1((url or f"{title}:{body[:80]}").encode("utf-8")).hexdigest()[:16]
            total += self.index_document(
                doc_id=f"web_{doc_id}",
                text=body,
                title=title,
                source_url=url,
                topic=query,
                volatility=volatility,
                source_type="web",
                fetched_at=fetched_at,
            )
        return total

    def index_kb(self, kb_path: str | Path = DEFAULT_KB_JSON) -> int:
        """Index verified_kb_v3.json read-only without altering the KB file."""
        kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
        total = 0
        for rm in kb.get("roadmaps", []):
            rid = str(rm.get("id") or "")
            title = rm["title"]["en"] if isinstance(rm.get("title"), dict) else str(rm.get("title") or rid)
            cat = str(rm.get("category") or "")
            parts: list[str] = [f"{title} ({cat}) roadmap."]
            for ph in rm.get("phases") or []:
                ph_t = ph["title"]["en"] if isinstance(ph.get("title"), dict) else str(ph.get("title") or "")
                for m in ph.get("modules") or []:
                    m_t = m["title"]["en"] if isinstance(m.get("title"), dict) else str(m.get("title") or "")
                    htl = m.get("how_to_learn", {})
                    htl_txt = htl.get("en", "") if isinstance(htl, dict) else str(htl or "")
                    topics = []
                    for t in m.get("topics") or []:
                        t_t = t["title"]["en"] if isinstance(t.get("title"), dict) else str(t.get("title") or t)
                        if t_t:
                            topics.append(t_t)
                    mod_txt = f"Phase: {ph_t}. Module: {m_t}. Topics: {', '.join(topics[:12])}. {htl_txt}".strip()
                    total += self.index_document(
                        doc_id=f"kb_{rid}_{m.get('id', m_t)[:24]}",
                        text=mod_txt,
                        title=f"{title} — {m_t}",
                        source_url="",
                        topic=f"{title} {m_t}",
                        volatility="evergreen",
                        source_type="kb",
                        fetched_at="2026-12-01T00:00:00Z",
                    )
        return total

    def search(
        self,
        query: str,
        *,
        top_k: int = 6,
        min_score: float = 0.8,
        source_types: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """Search indexed chunks with Okapi BM25 and abstain below min_score."""
        q_tokens = _tokenize(query)
        if not q_tokens:
            return {"chunks": [], "max_score": 0.0, "abstain": True, "as_of": ""}

        with self._lock, self._connect() as conn:
            if source_types:
                placeholders = ",".join("?" for _ in source_types)
                rows = conn.execute(
                    f"SELECT * FROM rag_chunks WHERE source_type IN ({placeholders})",
                    tuple(source_types),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM rag_chunks").fetchall()

        n_docs = len(rows)
        if n_docs == 0:
            return {"chunks": [], "max_score": 0.0, "abstain": True, "as_of": ""}

        q_set = set(q_tokens)
        doc_tokens: list[list[str]] = []
        df: Counter[str] = Counter()
        total_len = 0
        for row in rows:
            toks = json.loads(row["tokens_json"])
            doc_tokens.append(toks)
            total_len += len(toks)
            for qt in q_set:
                if qt in toks:
                    df[qt] += 1

        avgdl = max(1.0, total_len / max(1, n_docs))
        k1 = 1.5
        b = 0.75

        scored: list[tuple[float, int, sqlite3.Row]] = []
        for idx, row in enumerate(rows):
            toks = doc_tokens[idx]
            tf = Counter(toks)
            dl = max(1, len(toks))
            bm25 = 0.0
            overlap = 0
            for qt in q_tokens:
                f = tf.get(qt, 0)
                if f <= 0:
                    continue
                overlap += 1
                idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
                bm25 += idf * ((f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avgdl)))
            # Boost exact topic/title overlap slightly
            title_low = str(row["title"] or "").lower()
            topic_low = str(row["topic"] or "").lower()
            exact_hits = sum(1 for qt in q_set if qt in title_low or qt in topic_low)
            score = bm25 + 0.45 * exact_hits
            if overlap > 0:
                scored.append((score, overlap, row))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        top_rows = scored[:top_k]
        max_score = round(float(top_rows[0][0]), 4) if top_rows else 0.0
        abstain = (not top_rows) or (max_score < float(min_score))

        out_chunks: list[dict[str, Any]] = []
        newest_date = ""
        for sc, ov, r in top_rows:
            f_date = str(r["fetched_at"] or "")[:10]
            if f_date > newest_date:
                newest_date = f_date
            out_chunks.append(
                {
                    "chunk_id": r["chunk_id"],
                    "doc_id": r["doc_id"],
                    "title": r["title"],
                    "url": r["source_url"],
                    "domain": r["domain"],
                    "source_type": r["source_type"],
                    "fetched_at": r["fetched_at"],
                    "as_of": f_date,
                    "text": r["text"],
                    "score": round(float(sc), 4),
                    "token_overlap": ov,
                }
            )

        return {
            "chunks": [] if abstain else out_chunks,
            "candidates_found": len(out_chunks),
            "max_score": max_score,
            "abstain": abstain,
            "as_of": newest_date,
        }

    def stats(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0]
            by_type = dict(
                conn.execute("SELECT source_type, COUNT(*) FROM rag_chunks GROUP BY source_type").fetchall()
            )
        db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {
            "total_chunks": int(total),
            "by_source_type": by_type,
            "db_size_mb": round(db_bytes / (1024 * 1024), 3),
        }
