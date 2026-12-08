"""HOD-approved Tavily web search/extract wrapper + ddgs fallback + offline RAG chain.

Hard constraints:
- TAVILY_API_KEY comes ONLY from os.environ (or an explicitly ignored backend/.env loader),
  NEVER hardcoded, logged, returned in error messages, or written to datasets.
- Tavily's LLM-generated `answer` field is NEVER requested (`include_answer=False`) and NEVER
  stored or used as a fact source/target. Only raw retrieval fields (title, url, content, score,
  raw_content) are used as input context.
- Every call enforces a timeout, throttle, credit budget guard, and writes through to SQLite cache
  and the offline BM25 RAG index.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
from typing import Any
import urllib.error
import urllib.request

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from hunar_lm.rag.cache import MultiLayerCache
from hunar_lm.rag.freshness import classify_volatility
from hunar_lm.rag.index import OfflineRAGIndex

TAVILY_SEARCH_ENDPOINT = "https://api.tavily.com/search"
TAVILY_EXTRACT_ENDPOINT = "https://api.tavily.com/extract"
DEFAULT_CREDIT_DB = _REPO_ROOT / "hunar_lm" / "data" / "tavily_credits.sqlite3"
HONEST_ABSTAIN_MSG = (
    "I don't have reliable information; connect to the internet for a better answer."
)

_THROTTLE_LOCK = threading.Lock()
_LAST_CALL_TS = 0.0
_ONLINE_CACHE: tuple[float, bool] | None = None


def _utc_now_iso() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today_str() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _month_str() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m")


def _redact_secret(text: str, secret: str | None) -> str:
    out = str(text or "")
    if secret:
        out = out.replace(secret, "[REDACTED]")
    return out


def get_tavily_api_key_from_env(*, allow_dotenv_fallback: bool = False) -> str:
    """Read TAVILY_API_KEY from os.environ only (optional .env read only when requested locally)."""
    val = str(os.environ.get("TAVILY_API_KEY") or "").strip()
    if val:
        return val
    if allow_dotenv_fallback:
        env_path = _REPO_ROOT / "backend" / ".env"
        if env_path.exists():
            for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "TAVILY_API_KEY":
                    return v.strip().strip('"').strip("'")
    return ""


class TavilyCreditTracker:
    """Persistent SQLite credit counter preventing daily/monthly overruns."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_CREDIT_DB,
        *,
        daily_limit: int = 80,
        monthly_limit: int = 900,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.daily_limit = int(os.environ.get("TAVILY_DAILY_CREDIT_LIMIT", daily_limit))
        self.monthly_limit = int(os.environ.get("TAVILY_MONTHLY_CREDIT_LIMIT", monthly_limit))
        self._lock = threading.Lock()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tavily_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day TEXT NOT NULL,
                    month TEXT NOT NULL,
                    credits INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def usage(self) -> dict[str, int]:
        day = _today_str()
        month = _month_str()
        with self._lock, self._connect() as conn:
            d_used = conn.execute(
                "SELECT COALESCE(SUM(credits), 0) FROM tavily_usage WHERE day = ?", (day,)
            ).fetchone()[0]
            m_used = conn.execute(
                "SELECT COALESCE(SUM(credits), 0) FROM tavily_usage WHERE month = ?", (month,)
            ).fetchone()[0]
        return {
            "daily_used": int(d_used),
            "daily_limit": self.daily_limit,
            "monthly_used": int(m_used),
            "monthly_limit": self.monthly_limit,
        }

    def can_spend(self, cost: int = 1) -> tuple[bool, str | None]:
        u = self.usage()
        if (u["daily_used"] + cost) > self.daily_limit:
            return False, f"daily_credit_limit_reached ({u['daily_used']}/{self.daily_limit})"
        if (u["monthly_used"] + cost) > self.monthly_limit:
            return False, f"monthly_credit_limit_reached ({u['monthly_used']}/{self.monthly_limit})"
        return True, None

    def record(self, cost: int, kind: str = "search") -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO tavily_usage (day, month, credits, kind, created_at) VALUES (?, ?, ?, ?, ?)",
                (_today_str(), _month_str(), int(cost), str(kind), _utc_now_iso()),
            )


def _throttle(min_interval_sec: float = 0.25) -> None:
    global _LAST_CALL_TS
    if min_interval_sec <= 0:
        return
    with _THROTTLE_LOCK:
        now = time.monotonic()
        wait = (_LAST_CALL_TS + min_interval_sec) - now
        if wait > 0:
            time.sleep(wait)
        _LAST_CALL_TS = time.monotonic()


def _default_post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = int(getattr(resp, "status", 200))
        body = json.loads(resp.read().decode("utf-8"))
        return status, body


def check_online(
    timeout: float = 2.0,
    *,
    cache_ttl_sec: float = 20.0,
    force_refresh: bool = False,
) -> bool:
    """Fast cached network connectivity check honoring explicit short timeout."""
    global _ONLINE_CACHE
    now = time.monotonic()
    if not force_refresh and _ONLINE_CACHE is not None:
        cached_at, cached_val = _ONLINE_CACHE
        if (now - cached_at) < cache_ttl_sec:
            return cached_val
    ok = False
    try:
        import socket

        with socket.create_connection(("1.1.1.1", 443), timeout=timeout):
            ok = True
    except Exception:
        ok = False
    _ONLINE_CACHE = (now, ok)
    return ok


def _sanitize_tavily_results(raw_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for item in raw_results or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        cleaned.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": url,
                "content": str(item.get("content") or "").strip(),
                "score": float(item.get("score") or 0.0),
                "raw_content": item.get("raw_content"),
            }
        )
    return cleaned


def tavily_search(
    query: str,
    *,
    search_depth: str = "basic",
    max_results: int = 5,
    topic: str = "general",
    time_range: str | None = None,
    include_domains: list[str] | None = None,
    include_raw_content: bool = False,
    timeout: float = 12.0,
    max_retries: int = 2,
    throttle_sec: float = 0.2,
    cache: MultiLayerCache | None = None,
    rag_index: OfflineRAGIndex | None = None,
    credit_tracker: TavilyCreditTracker | None = None,
    offline: bool = False,
    http_post: Any = None,
    allow_dotenv_fallback: bool = False,
) -> dict[str, Any]:
    """Search web via Tavily REST API with include_answer=False, credit guard, cache, and write-through RAG."""
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "data": [], "source_urls": [], "fetched_at": _utc_now_iso(), "error": "empty_query"}

    depth = "advanced" if str(search_depth).lower() == "advanced" else "basic"
    t_topic = str(topic or "general").lower()
    if t_topic not in ("general", "news", "finance"):
        t_topic = "general"

    params = {
        "search_depth": depth,
        "max_results": int(max(1, min(10, max_results))),
        "topic": t_topic,
        "time_range": time_range,
        "include_domains": list(include_domains) if include_domains else None,
        "include_raw_content": bool(include_raw_content),
    }

    if cache is not None:
        cached = cache.get_query(q, tool="tavily_search", params=params, allow_stale=False)
        if cached is not None:
            results = cached["data"]
            return {
                "ok": True,
                "data": results,
                "source_urls": [r["url"] for r in results if r.get("url")],
                "fetched_at": cached["fetched_at"],
                "error": None,
                "cached": True,
                "provider": "cache",
            }

    if offline:
        return {"ok": False, "data": [], "source_urls": [], "fetched_at": _utc_now_iso(), "error": "offline"}

    api_key = get_tavily_api_key_from_env(allow_dotenv_fallback=allow_dotenv_fallback)
    if not api_key:
        return {
            "ok": False,
            "data": [],
            "source_urls": [],
            "fetched_at": _utc_now_iso(),
            "error": "missing_tavily_api_key",
        }

    cost = 2 if depth == "advanced" else 1
    tracker = credit_tracker or TavilyCreditTracker()
    allowed, budget_reason = tracker.can_spend(cost)
    if not allowed:
        return {
            "ok": False,
            "data": [],
            "source_urls": [],
            "fetched_at": _utc_now_iso(),
            "error": budget_reason,
        }

    payload: dict[str, Any] = {
        "query": q,
        "search_depth": depth,
        "max_results": params["max_results"],
        "topic": t_topic,
        "include_answer": False,  # HARD CONSTRAINT: Never request/use Tavily LLM-generated answer
        "include_images": False,
        "include_raw_content": bool(include_raw_content),
    }
    if time_range:
        payload["time_range"] = time_range
    if include_domains:
        payload["include_domains"] = list(include_domains)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "HunarV2/1.0",
    }
    post_fn = http_post or _default_post_json
    last_err = "tavily_request_failed"

    for attempt in range(max_retries + 1):
        _throttle(throttle_sec)
        try:
            status, body = post_fn(TAVILY_SEARCH_ENDPOINT, payload, headers, timeout)
            if status == 429:
                last_err = "rate_limited_429"
                if attempt < max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** attempt)))
                    continue
                break
            if status >= 400:
                last_err = f"http_error_{status}"
                break

            # Intentionally ignore any `answer` field if returned by mock/server
            results = _sanitize_tavily_results((body or {}).get("results") or [])
            tracker.record(cost, kind=f"search_{depth}")
            fetched_at = _utc_now_iso()

            vol, ttl = classify_volatility(q)
            if cache is not None and results:
                fetched_at = cache.set_query(
                    q,
                    results,
                    tool="tavily_search",
                    params=params,
                    volatility=vol,
                    ttl_seconds=ttl,
                )
                for r in results:
                    txt = str(r.get("raw_content") or r.get("content") or "")
                    if txt:
                        cache.set_page(r["url"], title=r.get("title", ""), text=txt, ttl_seconds=ttl)

            if rag_index is not None and results:
                rag_index.index_web_results(q, results, volatility=vol, fetched_at=fetched_at)

            return {
                "ok": bool(results),
                "data": results,
                "source_urls": [r["url"] for r in results if r.get("url")],
                "fetched_at": fetched_at,
                "error": None if results else "empty_results",
                "credits_used": cost,
                "provider": "tavily",
            }
        except urllib.error.HTTPError as exc:
            last_err = f"http_error_{exc.code}"
            if exc.code == 429 and attempt < max_retries:
                time.sleep(min(2.0, 0.25 * (2 ** attempt)))
                continue
            break
        except TimeoutError:
            last_err = "timeout"
            if attempt < max_retries:
                time.sleep(min(1.5, 0.2 * (2 ** attempt)))
                continue
            break
        except Exception as exc:
            err_msg = _redact_secret(str(exc), api_key)
            last_err = "timeout" if "timed out" in err_msg.lower() else f"request_error:{err_msg[:120]}"
            if attempt < max_retries:
                time.sleep(min(1.5, 0.2 * (2 ** attempt)))
                continue
            break

    return {
        "ok": False,
        "data": [],
        "source_urls": [],
        "fetched_at": _utc_now_iso(),
        "error": _redact_secret(last_err, api_key),
    }


def tavily_extract(
    urls: list[str],
    *,
    timeout: float = 15.0,
    cache: MultiLayerCache | None = None,
    rag_index: OfflineRAGIndex | None = None,
    credit_tracker: TavilyCreditTracker | None = None,
    offline: bool = False,
    http_post: Any = None,
    allow_dotenv_fallback: bool = False,
) -> dict[str, Any]:
    """Extract clean page content for selected URLs with page caching and credit budget control."""
    clean_urls = [str(u).strip() for u in (urls or []) if str(u).strip().startswith(("http://", "https://"))]
    if not clean_urls:
        return {"ok": False, "data": [], "source_urls": [], "fetched_at": _utc_now_iso(), "error": "no_urls"}

    cached_pages: list[dict[str, Any]] = []
    missing_urls: list[str] = []
    for u in clean_urls:
        hit = cache.get_page(u, allow_stale=False) if cache is not None else None
        if hit and hit.get("text"):
            cached_pages.append(
                {"url": hit["url"], "title": hit["title"], "raw_content": hit["text"], "content": hit["text"][:400]}
            )
        else:
            missing_urls.append(u)

    if not missing_urls:
        return {
            "ok": True,
            "data": cached_pages,
            "source_urls": [p["url"] for p in cached_pages],
            "fetched_at": _utc_now_iso(),
            "error": None,
            "cached": True,
        }

    if offline:
        return {
            "ok": bool(cached_pages),
            "data": cached_pages,
            "source_urls": [p["url"] for p in cached_pages],
            "fetched_at": _utc_now_iso(),
            "error": None if cached_pages else "offline",
        }

    api_key = get_tavily_api_key_from_env(allow_dotenv_fallback=allow_dotenv_fallback)
    if not api_key:
        return {
            "ok": False,
            "data": cached_pages,
            "source_urls": [p["url"] for p in cached_pages],
            "fetched_at": _utc_now_iso(),
            "error": "missing_tavily_api_key",
        }

    cost = max(1, (len(missing_urls) + 4) // 5)
    tracker = credit_tracker or TavilyCreditTracker()
    allowed, reason = tracker.can_spend(cost)
    if not allowed:
        return {
            "ok": bool(cached_pages),
            "data": cached_pages,
            "source_urls": [p["url"] for p in cached_pages],
            "fetched_at": _utc_now_iso(),
            "error": reason,
        }

    post_fn = http_post or _default_post_json
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "HunarV2/1.0",
    }
    try:
        _throttle(0.2)
        status, body = post_fn(TAVILY_EXTRACT_ENDPOINT, {"urls": missing_urls}, headers, timeout)
        if status >= 400:
            raise RuntimeError(f"http_error_{status}")
        tracker.record(cost, kind="extract")
        extracted: list[dict[str, Any]] = []
        fetched_at = _utc_now_iso()
        for item in (body or {}).get("results") or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            raw_txt = str(item.get("raw_content") or item.get("content") or "").strip()
            if not url or not raw_txt:
                continue
            title = str(item.get("title") or url).strip()
            rec = {"url": url, "title": title, "raw_content": raw_txt, "content": raw_txt[:450], "score": 1.0}
            extracted.append(rec)
            if cache is not None:
                cache.set_page(url, title=title, text=raw_txt)
        if rag_index is not None and extracted:
            rag_index.index_web_results("extract", extracted, fetched_at=fetched_at)
        combined = cached_pages + extracted
        return {
            "ok": bool(combined),
            "data": combined,
            "source_urls": [r["url"] for r in combined],
            "fetched_at": fetched_at,
            "error": None if combined else "empty_extract",
            "credits_used": cost,
        }
    except Exception as exc:
        err = _redact_secret(str(exc), api_key)
        return {
            "ok": bool(cached_pages),
            "data": cached_pages,
            "source_urls": [p["url"] for p in cached_pages],
            "fetched_at": _utc_now_iso(),
            "error": err or "extract_failed",
        }


def ddgs_search_with_extract(
    query: str,
    *,
    max_results: int = 5,
    timeout: float = 10.0,
    extract_top: int = 2,
    cache: MultiLayerCache | None = None,
    rag_index: OfflineRAGIndex | None = None,
    ddgs_fn: Any = None,
    trafilatura_fetch_fn: Any = None,
) -> dict[str, Any]:
    """Free ddgs + trafilatura fallback returning the exact same shape as tavily_search."""
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "data": [], "source_urls": [], "fetched_at": _utc_now_iso(), "error": "empty_query"}

    try:
        if ddgs_fn is not None:
            raw_hits = list(ddgs_fn(q, max_results))
        else:
            from ddgs import DDGS  # type: ignore

            raw_hits = list(DDGS(timeout=int(max(3, timeout))).text(q, max_results=max_results))
    except Exception as exc:
        return {"ok": False, "data": [], "source_urls": [], "fetched_at": _utc_now_iso(), "error": f"ddgs_error:{str(exc)[:100]}"}

    results: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_hits):
        if not isinstance(item, dict):
            continue
        url = str(item.get("href") or item.get("url") or "").strip()
        if not url:
            continue
        title = str(item.get("title") or "").strip()
        snippet = str(item.get("body") or item.get("snippet") or item.get("content") or "").strip()
        raw_content = None
        if idx < extract_top:
            try:
                if trafilatura_fetch_fn is not None:
                    raw_content = trafilatura_fetch_fn(url, timeout)
                else:
                    import trafilatura  # type: ignore

                    downloaded = trafilatura.fetch_url(url)
                    if downloaded:
                        raw_content = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
            except Exception:
                raw_content = None
        results.append(
            {
                "title": title,
                "url": url,
                "content": snippet,
                "score": round(max(0.1, 0.9 - idx * 0.1), 3),
                "raw_content": raw_content,
            }
        )

    fetched_at = _utc_now_iso()
    vol, ttl = classify_volatility(q)
    if cache is not None and results:
        cache.set_query(q, results, tool="ddgs_search", params={"max_results": max_results}, volatility=vol, ttl_seconds=ttl)
    if rag_index is not None and results:
        rag_index.index_web_results(q, results, volatility=vol, fetched_at=fetched_at)

    return {
        "ok": bool(results),
        "data": results,
        "source_urls": [r["url"] for r in results],
        "fetched_at": fetched_at,
        "error": None if results else "ddgs_empty",
        "provider": "ddgs",
    }


def web_search_with_fallback(
    query: str,
    *,
    max_results: int = 5,
    search_depth: str = "basic",
    include_raw_content: bool = False,
    cache: MultiLayerCache | None = None,
    rag_index: OfflineRAGIndex | None = None,
    credit_tracker: TavilyCreditTracker | None = None,
    offline: bool | None = None,
    http_post: Any = None,
    ddgs_fn: Any = None,
    trafilatura_fetch_fn: Any = None,
    allow_dotenv_fallback: bool = False,
) -> dict[str, Any]:
    """V2 fallback chain: Cache -> Tavily -> ddgs+trafilatura -> Offline RAG/stale cache -> Honest abstention."""
    is_offline = (not check_online()) if offline is None else bool(offline)
    q = str(query or "").strip()

    # 1. Fresh cache lookup across query_cache
    if cache is not None:
        for tool_name in ("tavily_search", "ddgs_search"):
            hit = cache.get_query(q, tool=tool_name, params=None, allow_stale=False)
            if hit is not None and hit.get("data"):
                rows = hit["data"]
                return {
                    "ok": True,
                    "data": rows,
                    "source_urls": [r.get("url", "") for r in rows if r.get("url")],
                    "fetched_at": hit["fetched_at"],
                    "error": None,
                    "provider": "cache",
                    "offline": is_offline,
                    "as_of": hit["as_of"],
                }

    # 2. Online path: Tavily first, then ddgs + trafilatura
    tavily_err: str | None = None
    if not is_offline:
        tav = tavily_search(
            q,
            search_depth=search_depth,
            max_results=max_results,
            include_raw_content=include_raw_content,
            cache=cache,
            rag_index=rag_index,
            credit_tracker=credit_tracker,
            offline=False,
            http_post=http_post,
            allow_dotenv_fallback=allow_dotenv_fallback,
        )
        if tav.get("ok") and tav.get("data"):
            tav["offline"] = False
            return tav
        tavily_err = tav.get("error")

        dd = ddgs_search_with_extract(
            q,
            max_results=max_results,
            cache=cache,
            rag_index=rag_index,
            ddgs_fn=ddgs_fn,
            trafilatura_fetch_fn=trafilatura_fetch_fn,
        )
        if dd.get("ok") and dd.get("data"):
            dd["offline"] = False
            dd["fallback_from"] = tavily_err or "tavily_unavailable"
            return dd

    # 3. Offline or live failure fallback: OfflineRAGIndex + stale cache
    if rag_index is not None:
        rag_res = rag_index.search(q, top_k=max_results, min_score=0.8)
        if not rag_res["abstain"] and rag_res["chunks"]:
            as_of = rag_res.get("as_of") or _today_str()
            rows = [
                {
                    "title": c["title"],
                    "url": c["url"],
                    "content": c["text"],
                    "score": c["score"],
                    "source_type": c["source_type"],
                    "as_of": c["as_of"],
                }
                for c in rag_res["chunks"]
            ]
            return {
                "ok": True,
                "data": rows,
                "source_urls": [r["url"] for r in rows if r.get("url")],
                "fetched_at": _utc_now_iso(),
                "error": None,
                "provider": "offline_rag",
                "offline": True,
                "as_of": as_of,
                "offline_note": f"Offline: based on stored data as of {as_of}",
            }

    if cache is not None:
        stale = cache.get_query(q, tool="tavily_search", params=None, allow_stale=True) or cache.get_query(
            q, tool="ddgs_search", params=None, allow_stale=True
        )
        if stale and stale.get("data"):
            rows = stale["data"]
            as_of = stale.get("as_of") or _today_str()
            return {
                "ok": True,
                "data": rows,
                "source_urls": [r.get("url", "") for r in rows if r.get("url")],
                "fetched_at": stale["fetched_at"],
                "error": None,
                "provider": "stale_cache",
                "offline": True,
                "as_of": as_of,
                "offline_note": f"Offline: based on stored data as of {as_of}",
            }

    # 4. Honest abstention
    return {
        "ok": False,
        "data": {"message": HONEST_ABSTAIN_MSG},
        "source_urls": [],
        "fetched_at": _utc_now_iso(),
        "error": tavily_err or ("offline_no_reliable_info" if is_offline else "no_reliable_info"),
        "provider": "abstain",
        "offline": is_offline,
    }
