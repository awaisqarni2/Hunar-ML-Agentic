"""SQLite cache for scraped pages.

Tools return dictionaries and never raise into the agent. Offline
mode reads this cache; online mode refreshes stale rows.
"""
import sqlite3
import time
from pathlib import Path


class ScraperCache:
    def __init__(self, path):
        self.path = Path(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, fetched_at REAL, ttl INTEGER, text TEXT)")

    def get(self, url):
        row = self.conn.execute("SELECT fetched_at, ttl, text FROM pages WHERE url=?", (url,)).fetchone()
        if not row:
            return {"ok": False, "data": None, "source_urls": [url], "fetched_at": None, "error": "cache_miss"}
        fetched_at, ttl, text = row
        return {"ok": True, "data": text, "source_urls": [url], "fetched_at": fetched_at,
                "error": None, "stale": (time.time() - fetched_at) > ttl}

    def put(self, url, text, ttl=86400):
        self.conn.execute("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?)", (url, time.time(), ttl, text))
        self.conn.commit()
        return {"ok": True, "data": text, "source_urls": [url], "fetched_at": time.time(), "error": None}
