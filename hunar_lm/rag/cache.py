"""4-layer SQLite cache for Hunar V2: query, page/extract, module/lesson content, and verified media."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import urlparse

from hunar_lm.rag.freshness import EVERGREEN_VOLATILITY_TTL, classify_volatility

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DB = ROOT / "hunar_lm" / "data" / "hunar_v2_cache.sqlite3"


def _utc_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts or time.time(), tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_query(query: str) -> str:
    return " ".join(str(query or "").strip().lower().split())


def _normalize_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    clean = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path}"
    if parsed.query:
        clean += f"?{parsed.query}"
    return clean.rstrip("/")


def make_query_cache_key(query: str, tool: str = "web_search", params: dict[str, Any] | None = None) -> str:
    norm_q = _normalize_query(query)
    canon_params = json.dumps(params or {}, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(f"{tool}|{norm_q}|{canon_params}".encode("utf-8")).hexdigest()[:24]
    return f"{tool}:{digest}"


class MultiLayerCache:
    """Thread-safe 4-layer SQLite cache supporting volatility TTLs and offline stale fallback."""

    def __init__(self, db_path: str | Path = DEFAULT_CACHE_DB) -> None:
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
                CREATE TABLE IF NOT EXISTS query_cache (
                    cache_key TEXT PRIMARY KEY,
                    tool TEXT NOT NULL,
                    normalized_query TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    volatility TEXT NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    fetched_ts REAL NOT NULL,
                    fetched_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_query_norm ON query_cache(normalized_query, tool);

                CREATE TABLE IF NOT EXISTS page_cache (
                    url TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    title TEXT NOT NULL,
                    text TEXT NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    fetched_ts REAL NOT NULL,
                    fetched_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS content_cache (
                    item_key TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    fetched_ts REAL NOT NULL,
                    fetched_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS media_cache (
                    url TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    verified_at TEXT NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    fetched_ts REAL NOT NULL
                );
                """
            )

    # Layer (a): query cache
    def get_query(
        self,
        query: str,
        tool: str = "web_search",
        params: dict[str, Any] | None = None,
        *,
        allow_stale: bool = False,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        key = make_query_cache_key(query, tool=tool, params=params)
        now = time.time() if now_ts is None else float(now_ts)
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM query_cache WHERE cache_key = ?", (key,)).fetchone()
        if row is None:
            return None
        age = max(0.0, now - float(row["fetched_ts"]))
        expired = age > float(row["ttl_seconds"])
        if expired and not allow_stale:
            return None
        return {
            "data": json.loads(row["payload_json"]),
            "fetched_at": row["fetched_at"],
            "as_of": row["fetched_at"][:10],
            "volatility": row["volatility"],
            "is_stale": expired,
        }

    def set_query(
        self,
        query: str,
        payload: Any,
        *,
        tool: str = "web_search",
        params: dict[str, Any] | None = None,
        volatility: str | None = None,
        ttl_seconds: int | None = None,
        now_ts: float | None = None,
    ) -> str:
        auto_vol, auto_ttl = classify_volatility(query)
        vol = volatility or auto_vol
        ttl = int(ttl_seconds if ttl_seconds is not None else auto_ttl)
        now = time.time() if now_ts is None else float(now_ts)
        fetched_at = _utc_iso(now)
        key = make_query_cache_key(query, tool=tool, params=params)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO query_cache (
                    cache_key, tool, normalized_query, params_json, payload_json,
                    volatility, ttl_seconds, fetched_ts, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload_json=excluded.payload_json,
                    volatility=excluded.volatility,
                    ttl_seconds=excluded.ttl_seconds,
                    fetched_ts=excluded.fetched_ts,
                    fetched_at=excluded.fetched_at
                """,
                (
                    key,
                    tool,
                    _normalize_query(query),
                    json.dumps(params or {}, sort_keys=True),
                    json.dumps(payload, ensure_ascii=False),
                    vol,
                    ttl,
                    now,
                    fetched_at,
                ),
            )
        return fetched_at

    # Layer (b): page / extract cache
    def get_page(
        self,
        url: str,
        *,
        allow_stale: bool = False,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        norm = _normalize_url(url)
        if not norm:
            return None
        now = time.time() if now_ts is None else float(now_ts)
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM page_cache WHERE url = ?", (norm,)).fetchone()
        if row is None:
            return None
        expired = (now - float(row["fetched_ts"])) > float(row["ttl_seconds"])
        if expired and not allow_stale:
            return None
        return {
            "url": row["url"],
            "domain": row["domain"],
            "title": row["title"],
            "text": row["text"],
            "fetched_at": row["fetched_at"],
            "as_of": row["fetched_at"][:10],
            "is_stale": expired,
        }

    def set_page(
        self,
        url: str,
        *,
        title: str = "",
        text: str = "",
        ttl_seconds: int = EVERGREEN_VOLATILITY_TTL,
        now_ts: float | None = None,
    ) -> str:
        norm = _normalize_url(url)
        if not norm:
            return ""
        domain = (urlparse(norm).hostname or "").lower().removeprefix("www.")
        now = time.time() if now_ts is None else float(now_ts)
        fetched_at = _utc_iso(now)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO page_cache (url, domain, title, text, ttl_seconds, fetched_ts, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    title=excluded.title,
                    text=excluded.text,
                    ttl_seconds=excluded.ttl_seconds,
                    fetched_ts=excluded.fetched_ts,
                    fetched_at=excluded.fetched_at
                """,
                (norm, domain, str(title or "").strip(), str(text or "").strip(), int(ttl_seconds), now, fetched_at),
            )
        return fetched_at

    # Layer (c): module_details and topic_lesson cache
    def get_content(
        self,
        kind: str,
        key: str,
        *,
        allow_stale: bool = True,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        item_key = f"{kind.strip().lower()}:{_normalize_query(key)}"
        now = time.time() if now_ts is None else float(now_ts)
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM content_cache WHERE item_key = ?", (item_key,)).fetchone()
        if row is None:
            return None
        expired = (now - float(row["fetched_ts"])) > float(row["ttl_seconds"])
        if expired and not allow_stale:
            return None
        return {
            "data": json.loads(row["payload_json"]),
            "fetched_at": row["fetched_at"],
            "as_of": row["fetched_at"][:10],
            "is_stale": expired,
        }

    def set_content(
        self,
        kind: str,
        key: str,
        payload: dict[str, Any],
        *,
        ttl_seconds: int = EVERGREEN_VOLATILITY_TTL,
        now_ts: float | None = None,
    ) -> str:
        item_key = f"{kind.strip().lower()}:{_normalize_query(key)}"
        now = time.time() if now_ts is None else float(now_ts)
        fetched_at = _utc_iso(now)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO content_cache (item_key, kind, payload_json, ttl_seconds, fetched_ts, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_key) DO UPDATE SET
                    payload_json=excluded.payload_json,
                    ttl_seconds=excluded.ttl_seconds,
                    fetched_ts=excluded.fetched_ts,
                    fetched_at=excluded.fetched_at
                """,
                (item_key, kind.strip().lower(), json.dumps(payload, ensure_ascii=False), int(ttl_seconds), now, fetched_at),
            )
        return fetched_at

    # Layer (d): video/doc metadata cache with verified_at
    def get_media(
        self,
        url: str,
        *,
        allow_stale: bool = True,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        norm = _normalize_url(url)
        now = time.time() if now_ts is None else float(now_ts)
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM media_cache WHERE url = ?", (norm,)).fetchone()
        if row is None:
            return None
        expired = (now - float(row["fetched_ts"])) > float(row["ttl_seconds"])
        if expired and not allow_stale:
            return None
        return {
            "url": row["url"],
            "kind": row["kind"],
            "metadata": json.loads(row["metadata_json"]),
            "status": row["status"],
            "verified_at": row["verified_at"],
            "is_stale": expired,
        }

    def set_media(
        self,
        url: str,
        *,
        kind: str = "video",
        metadata: dict[str, Any] | None = None,
        status: str = "ok",
        verified_at: str | None = None,
        ttl_seconds: int = 604800,
        now_ts: float | None = None,
    ) -> str:
        norm = _normalize_url(url)
        now = time.time() if now_ts is None else float(now_ts)
        v_at = verified_at or _utc_iso(now)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO media_cache (url, kind, metadata_json, status, verified_at, ttl_seconds, fetched_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    kind=excluded.kind,
                    metadata_json=excluded.metadata_json,
                    status=excluded.status,
                    verified_at=excluded.verified_at,
                    ttl_seconds=excluded.ttl_seconds,
                    fetched_ts=excluded.fetched_ts
                """,
                (norm, kind, json.dumps(metadata or {}, ensure_ascii=False), status, v_at, int(ttl_seconds), now),
            )
        return v_at

    def stats(self) -> dict[str, int]:
        with self._lock, self._connect() as conn:
            return {
                "query_cache": conn.execute("SELECT COUNT(*) FROM query_cache").fetchone()[0],
                "page_cache": conn.execute("SELECT COUNT(*) FROM page_cache").fetchone()[0],
                "content_cache": conn.execute("SELECT COUNT(*) FROM content_cache").fetchone()[0],
                "media_cache": conn.execute("SELECT COUNT(*) FROM media_cache").fetchone()[0],
            }
