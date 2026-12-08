"""SQLite TTL cache and crash-resumable progress tracker for Gate 3 media enrichment."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MEDIA_CACHE_DB = ROOT / "hunar_lm" / "data" / "media_cache.sqlite3"

VOLATILITY_TTL_SECONDS: dict[str, int] = {
    "high": 3 * 24 * 3600,
    "medium": 14 * 24 * 3600,
    "low": 30 * 24 * 3600,
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in compact ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class MediaCache:
    """SQLite-backed TTL cache + resumable progress state for scraping and verification."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path or DEFAULT_MEDIA_CACHE_DB)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_cache (
                cache_key TEXT PRIMARY KEY,
                namespace TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                source_urls_json TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                fetched_ts REAL NOT NULL,
                volatility TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS enrichment_progress (
                target_key TEXT PRIMARY KEY,
                track_id TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def get_cached(
        self,
        cache_key: str,
        *,
        volatility: str = "medium",
        offline: bool = False,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        """Fetch cached entry. In offline=True mode, returns stored data regardless of TTL expiry."""
        row = self._conn.execute(
            "SELECT payload_json, source_urls_json, fetched_at, fetched_ts, volatility FROM tool_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if not row:
            return None
        payload_json, urls_json, fetched_at, fetched_ts, stored_vol = row
        vol = volatility or stored_vol or "medium"
        ttl = VOLATILITY_TTL_SECONDS.get(vol, VOLATILITY_TTL_SECONDS["medium"])
        now = float(now_ts if now_ts is not None else time.time())
        expired = (now - float(fetched_ts)) > ttl
        if expired and not offline:
            return None
        try:
            return {
                "data": json.loads(payload_json),
                "source_urls": json.loads(urls_json),
                "fetched_at": str(fetched_at),
                "stale": bool(expired),
            }
        except Exception:
            return None

    def set_cached(
        self,
        cache_key: str,
        namespace: str,
        data: Any,
        source_urls: list[str] | None = None,
        *,
        volatility: str = "medium",
        fetched_at: str | None = None,
        fetched_ts: float | None = None,
    ) -> str:
        """Store a JSON-serializable tool or verification result in SQLite cache."""
        ts_iso = fetched_at or utc_now_iso()
        ts_num = float(fetched_ts if fetched_ts is not None else time.time())
        self._conn.execute(
            """
            INSERT INTO tool_cache (cache_key, namespace, payload_json, source_urls_json, fetched_at, fetched_ts, volatility)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                namespace = excluded.namespace,
                payload_json = excluded.payload_json,
                source_urls_json = excluded.source_urls_json,
                fetched_at = excluded.fetched_at,
                fetched_ts = excluded.fetched_ts,
                volatility = excluded.volatility
            """,
            (
                cache_key,
                namespace,
                json.dumps(data, ensure_ascii=False),
                json.dumps(list(source_urls or []), ensure_ascii=False),
                ts_iso,
                ts_num,
                volatility,
            ),
        )
        self._conn.commit()
        return ts_iso

    def get_progress(self, target_key: str) -> dict[str, Any] | None:
        """Return saved enrichment checkpoint for a module or topic key, if any."""
        row = self._conn.execute(
            "SELECT status, payload_json, updated_at FROM enrichment_progress WHERE target_key = ?",
            (target_key,),
        ).fetchone()
        if not row:
            return None
        try:
            return {
                "status": str(row[0]),
                "payload": json.loads(row[1]),
                "updated_at": str(row[2]),
            }
        except Exception:
            return None

    def save_progress(
        self,
        target_key: str,
        track_id: str,
        status: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist module/topic progress so interrupted runs resume without redoing finished items."""
        self._conn.execute(
            """
            INSERT INTO enrichment_progress (target_key, track_id, status, payload_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(target_key) DO UPDATE SET
                track_id = excluded.track_id,
                status = excluded.status,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (target_key, track_id, status, json.dumps(payload, ensure_ascii=False), utc_now_iso()),
        )
        self._conn.commit()

    def list_completed_keys(self, track_id: str | None = None) -> set[str]:
        """Return target keys already marked 'done' in SQLite."""
        if track_id:
            rows = self._conn.execute(
                "SELECT target_key FROM enrichment_progress WHERE track_id = ? AND status = 'done'",
                (track_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT target_key FROM enrichment_progress WHERE status = 'done'"
            ).fetchall()
        return {str(r[0]) for r in rows}

    def clear_untyped_transcript_misses(self) -> int:
        """Delete only old yt_transcript cache rows where available=False had no typed 'reason' (prior rate limits)."""
        rows = self._conn.execute(
            "SELECT cache_key, payload_json FROM tool_cache WHERE namespace = 'yt_transcript'"
        ).fetchall()
        to_delete: list[str] = []
        for ck, pjson in rows:
            try:
                obj = json.loads(pjson)
                if not obj.get("available") and not obj.get("reason"):
                    to_delete.append(ck)
            except Exception:
                to_delete.append(ck)
        if to_delete:
            self._conn.executemany("DELETE FROM tool_cache WHERE cache_key = ?", [(k,) for k in to_delete])
            self._conn.commit()
        return len(to_delete)

    def summarize_transcript_cache(self) -> dict[str, int]:
        """Return counts of cached yt_transcript outcomes by availability and reason."""
        rows = self._conn.execute(
            "SELECT payload_json FROM tool_cache WHERE namespace = 'yt_transcript'"
        ).fetchall()
        summary = {"cached_total": len(rows), "cached_available": 0, "cached_disabled": 0, "cached_no_english": 0, "cached_other_unavail": 0}
        for (pjson,) in rows:
            try:
                obj = json.loads(pjson)
                if obj.get("available"):
                    summary["cached_available"] += 1
                elif obj.get("reason") == "transcript_disabled":
                    summary["cached_disabled"] += 1
                elif obj.get("reason") == "no_english_transcript":
                    summary["cached_no_english"] += 1
                else:
                    summary["cached_other_unavail"] += 1
            except Exception:
                summary["cached_other_unavail"] += 1
        return summary
