"""Polite, cache-backed scraping tools returning {ok, data, source_urls, fetched_at, error}.

Never raises uncaught exceptions, never downloads YouTube media, respects robots.txt,
applies random polite delays + backoff retries, enforces explicit network timeouts,
and guarantees zero network calls when offline=True.
"""

from __future__ import annotations

import hashlib
import random
import re
import time
import urllib.error
import urllib.request
from typing import Any

from .cache import MediaCache, utc_now_iso
from .cleaner import clean_text, is_valid_url
from .web_scraper import USER_AGENT, _DocHTMLParser, _robots_allowed

DEFAULT_DELAY_RANGE = (0.12, 0.30)


def _tool_result(
    ok: bool,
    data: Any,
    source_urls: list[str] | None = None,
    *,
    error: str = "",
    fetched_at: str | None = None,
) -> dict[str, Any]:
    return {
        "ok": bool(ok),
        "data": data,
        "source_urls": [u for u in (source_urls or []) if isinstance(u, str) and u],
        "fetched_at": fetched_at or utc_now_iso(),
        "error": str(error or ""),
    }


def _cache_key(namespace: str, raw: str) -> str:
    digest = hashlib.sha256(f"{namespace}:{raw}".encode("utf-8")).hexdigest()
    return f"{namespace}:{digest}"


def _polite_sleep(delay_range: tuple[float, float] = DEFAULT_DELAY_RANGE) -> None:
    lo, hi = delay_range
    if hi > 0:
        time.sleep(random.uniform(max(0.0, lo), max(lo, hi)))


def web_search(
    query: str,
    *,
    max_results: int = 6,
    volatility: str = "medium",
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 10,
    delay_range: tuple[float, float] = DEFAULT_DELAY_RANGE,
) -> dict[str, Any]:
    """Search the web via ddgs with SQLite TTL caching and strict offline guard."""
    clean_q = " ".join(str(query or "").split()).strip()
    if not clean_q:
        return _tool_result(False, [], error="empty_query")

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _cache_key("ddgs", f"{max_results}:{clean_q.lower()}")
    try:
        hit = mc.get_cached(ck, volatility=volatility, offline=offline)
        if hit is not None:
            return _tool_result(True, hit["data"], hit["source_urls"], fetched_at=hit["fetched_at"])
        if offline:
            return _tool_result(False, [], error="offline_cache_miss")

        try:
            from ddgs import DDGS  # type: ignore
        except ImportError:
            from duckduckgo_search import DDGS  # type: ignore

        last_err = ""
        for attempt in range(2):
            try:
                _polite_sleep(delay_range)
                backend_arg = "auto" if attempt == 0 else "bing"
                try:
                    rows_raw = list(DDGS(timeout=timeout).text(clean_q, max_results=max_results, backend=backend_arg) or [])
                except TypeError:
                    rows_raw = list(DDGS(timeout=timeout).text(clean_q, max_results=max_results) or [])
                items: list[dict[str, str]] = []
                urls: list[str] = []
                seen: set[str] = set()
                for row in rows_raw:
                    if not isinstance(row, dict):
                        continue
                    u = str(row.get("href") or row.get("url") or "").strip()
                    if not is_valid_url(u) or u in seen:
                        continue
                    seen.add(u)
                    urls.append(u)
                    items.append(
                        {
                            "title": clean_text(row.get("title") or u),
                            "url": u,
                            "snippet": clean_text(row.get("body") or row.get("snippet") or "")[:320],
                        }
                    )
                if items:
                    ts = mc.set_cached(ck, "ddgs", items, urls, volatility=volatility)
                    return _tool_result(True, items, urls, fetched_at=ts)
                last_err = "no_results"
            except Exception as exc:
                last_err = f"ddgs_error:{str(exc)[:120]}"
                time.sleep(0.6 * (attempt + 1))
        return _tool_result(False, [], error=last_err or "ddgs_failed")
    finally:
        if own_cache:
            mc.close()


def fetch_page(
    url: str,
    *,
    volatility: str = "medium",
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 10,
    delay_range: tuple[float, float] = DEFAULT_DELAY_RANGE,
) -> dict[str, Any]:
    """Fetch and extract clean page text with robots.txt check and trafilatura."""
    target = str(url or "").strip()
    if not is_valid_url(target):
        return _tool_result(False, {}, error="invalid_url")

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _cache_key("page", target)
    try:
        hit = mc.get_cached(ck, volatility=volatility, offline=offline)
        if hit is not None:
            return _tool_result(True, hit["data"], hit["source_urls"], fetched_at=hit["fetched_at"])
        if offline:
            return _tool_result(False, {}, error="offline_cache_miss")

        if not _robots_allowed(target):
            return _tool_result(False, {}, error="blocked_by_robots")

        last_err = ""
        for attempt in range(2):
            try:
                _polite_sleep(delay_range)
                req = urllib.request.Request(
                    target,
                    headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    status = getattr(resp, "status", 200) or 200
                    if int(status) >= 400:
                        return _tool_result(False, {}, error=f"http_{status}")
                    raw_html = resp.read(600_000).decode(resp.headers.get_content_charset() or "utf-8", errors="ignore")

                extracted = ""
                title = ""
                try:
                    import trafilatura  # type: ignore

                    extracted = clean_text(trafilatura.extract(raw_html, include_comments=False, include_tables=True) or "")
                    meta = trafilatura.extract_metadata(raw_html)
                    if meta and getattr(meta, "title", None):
                        title = clean_text(meta.title)
                except Exception:
                    extracted = ""

                if not extracted or not title:
                    parser = _DocHTMLParser()
                    parser.feed(raw_html)
                    if not title:
                        title = clean_text(" ".join(parser.title_parts))
                    if not extracted:
                        extracted = clean_text(" ".join(parser.paragraphs[:12]))

                if not extracted:
                    return _tool_result(False, {}, error="empty_extracted_text")

                payload = {
                    "url": target,
                    "title": title or target,
                    "text": extracted[:6000],
                    "word_count": len(extracted.split()),
                }
                ts = mc.set_cached(ck, "page", payload, [target], volatility=volatility)
                return _tool_result(True, payload, [target], fetched_at=ts)
            except urllib.error.HTTPError as exc:
                last_err = f"http_{exc.code}"
                if exc.code in {401, 403, 404, 410, 429}:
                    break
            except Exception as exc:
                last_err = f"fetch_error:{str(exc)[:120]}"
                time.sleep(0.5 * (attempt + 1))
        return _tool_result(False, {}, error=last_err or "fetch_failed")
    finally:
        if own_cache:
            mc.close()


def _normalize_yt_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    vid = str(entry.get("id") or "").strip()
    if not vid or len(vid) < 6:
        raw_url = str(entry.get("url") or entry.get("webpage_url") or "")
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{6,16})", raw_url)
        vid = m.group(1) if m else ""
    if not vid:
        return None

    canonical_url = f"https://www.youtube.com/watch?v={vid}"
    title = clean_text(entry.get("title") or "")
    if not title:
        return None
    channel = clean_text(entry.get("channel") or entry.get("uploader") or entry.get("channel_id") or "")
    chapters_raw = entry.get("chapters") or []
    chapters: list[dict[str, Any]] = []
    if isinstance(chapters_raw, list):
        for ch in chapters_raw:
            if isinstance(ch, dict) and ch.get("title"):
                chapters.append(
                    {
                        "title": clean_text(ch["title"]),
                        "start_time": int(float(ch.get("start_time") or 0)),
                        "end_time": int(float(ch.get("end_time") or 0)),
                    }
                )
    return {
        "video_id": vid,
        "url": canonical_url,
        "title": title,
        "channel": channel,
        "duration": int(float(entry.get("duration") or 0)) if entry.get("duration") else 0,
        "views": int(float(entry.get("view_count") or 0)) if entry.get("view_count") else 0,
        "likes": int(float(entry.get("like_count") or 0)) if entry.get("like_count") else 0,
        "published": str(entry.get("upload_date") or ""),
        "language": str(entry.get("language") or "en"),
        "description": clean_text(entry.get("description") or "")[:400],
        "chapters": chapters,
    }


def youtube_search(
    query: str,
    *,
    max_candidates: int = 15,
    volatility: str = "medium",
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 12,
    delay_range: tuple[float, float] = DEFAULT_DELAY_RANGE,
) -> dict[str, Any]:
    """Search YouTube metadata only via yt-dlp (skip_download=True, download=False)."""
    clean_q = " ".join(str(query or "").split()).strip()
    if not clean_q:
        return _tool_result(False, [], error="empty_query")

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _cache_key("yt_search", f"{max_candidates}:{clean_q.lower()}")
    try:
        hit = mc.get_cached(ck, volatility=volatility, offline=offline)
        if hit is not None:
            return _tool_result(True, hit["data"], hit["source_urls"], fetched_at=hit["fetched_at"])
        if offline:
            return _tool_result(False, [], error="offline_cache_miss")

        import yt_dlp  # type: ignore

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "socket_timeout": timeout,
            "ignoreerrors": True,
            "noplaylist": True,
        }
        last_err = ""
        for attempt in range(2):
            try:
                _polite_sleep(delay_range)
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(f"ytsearch{max_candidates}:{clean_q}", download=False)
                entries = (info or {}).get("entries") or []
                candidates: list[dict[str, Any]] = []
                urls: list[str] = []
                seen_ids: set[str] = set()
                for ent in entries:
                    norm = _normalize_yt_entry(ent)
                    if norm and norm["video_id"] not in seen_ids:
                        seen_ids.add(norm["video_id"])
                        candidates.append(norm)
                        urls.append(norm["url"])
                if candidates:
                    ts = mc.set_cached(ck, "yt_search", candidates, urls, volatility=volatility)
                    return _tool_result(True, candidates, urls, fetched_at=ts)
                last_err = "no_youtube_candidates"
            except Exception as exc:
                last_err = f"ytdlp_search_error:{str(exc)[:120]}"
                time.sleep(0.6 * (attempt + 1))
        return _tool_result(False, [], error=last_err or "ytdlp_search_failed")
    finally:
        if own_cache:
            mc.close()


def youtube_video_details(
    video_id: str,
    *,
    volatility: str = "low",
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 12,
    delay_range: tuple[float, float] = DEFAULT_DELAY_RANGE,
) -> dict[str, Any]:
    """Fetch single-video full metadata & chapters via yt-dlp without downloading video bytes."""
    vid = str(video_id or "").strip()
    if not vid:
        return _tool_result(False, {}, error="empty_video_id")

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _cache_key("yt_detail", vid)
    watch_url = f"https://www.youtube.com/watch?v={vid}"
    try:
        hit = mc.get_cached(ck, volatility=volatility, offline=offline)
        if hit is not None:
            return _tool_result(True, hit["data"], hit["source_urls"], fetched_at=hit["fetched_at"])
        if offline:
            return _tool_result(False, {}, error="offline_cache_miss")

        import yt_dlp  # type: ignore

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "socket_timeout": timeout,
            "ignoreerrors": True,
        }
        try:
            _polite_sleep(delay_range)
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(watch_url, download=False)
            norm = _normalize_yt_entry(info or {})
            if not norm:
                return _tool_result(False, {}, error="video_metadata_unavailable")
            ts = mc.set_cached(ck, "yt_detail", norm, [watch_url], volatility=volatility)
            return _tool_result(True, norm, [watch_url], fetched_at=ts)
        except Exception as exc:
            return _tool_result(False, {}, error=f"ytdlp_detail_error:{str(exc)[:120]}")
    finally:
        if own_cache:
            mc.close()


def _classify_transcript_error(exc: Exception) -> str:
    """Classify youtube_transcript_api exceptions into permanent vs transient rate-limit reasons."""
    cname = type(exc).__name__
    msg = str(exc or "").lower()
    if any(k in cname for k in ("RequestBlocked", "IpBlocked", "TooManyRequests", "CookieError")) or "429" in msg or "blocking requests" in msg or "too many requests" in msg:
        return "rate_limited"
    if "TranscriptsDisabled" in cname or "subtitles are disabled" in msg or "transcripts are disabled" in msg:
        return "transcript_disabled"
    if "NoTranscriptFound" in cname or "no transcripts were found" in msg:
        return "no_english_transcript"
    if "VideoUnavailable" in cname or "unavailable" in msg:
        return "video_unavailable"
    return f"transcript_error:{cname}"


def youtube_transcript(
    video_id: str,
    *,
    volatility: str = "low",
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 10,
    rate_limit_state: dict[str, Any] | None = None,
    delay_range: tuple[float, float] = (0.75, 1.35),
) -> dict[str, Any]:
    """Fetch available YouTube transcript cleanly; caches permanent outcomes but NEVER caches rate-limit errors."""
    vid = str(video_id or "").strip()
    if not vid:
        return _tool_result(False, {"text": "", "available": False, "reason": "empty_video_id"}, error="empty_video_id")

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _cache_key("yt_transcript", vid)
    watch_url = f"https://www.youtube.com/watch?v={vid}"
    try:
        hit = mc.get_cached(ck, volatility=volatility, offline=offline)
        if hit is not None:
            data = dict(hit["data"] or {})
            ok = bool(data.get("available"))
            reason = str(data.get("reason") or ("" if ok else "transcript_unavailable"))
            return _tool_result(
                ok,
                data,
                hit["source_urls"],
                error="" if ok else reason,
                fetched_at=hit["fetched_at"],
            )
        if offline:
            return _tool_result(False, {"text": "", "available": False, "reason": "offline_cache_miss"}, error="offline_cache_miss")

        if rate_limit_state and rate_limit_state.get("blocked"):
            return _tool_result(
                False,
                {"video_id": vid, "text": "", "word_count": 0, "language": "", "available": False, "reason": "rate_limited"},
                [watch_url],
                error="rate_limited",
            )

        try:
            from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

            _polite_sleep(delay_range)
            raw_segments: Any = None
            api_obj = YouTubeTranscriptApi()
            if hasattr(api_obj, "fetch"):
                raw_segments = api_obj.fetch(vid, languages=["en", "en-US", "en-GB"])
            elif hasattr(YouTubeTranscriptApi, "get_transcript"):
                raw_segments = YouTubeTranscriptApi.get_transcript(vid, languages=["en", "en-US", "en-GB"])

            pieces: list[str] = []
            for seg in raw_segments or []:
                txt = seg.get("text") if isinstance(seg, dict) else getattr(seg, "text", "")
                if txt:
                    pieces.append(str(txt))
            full_text = clean_text(" ".join(pieces))
            if full_text:
                payload = {
                    "video_id": vid,
                    "text": full_text[:12000],
                    "word_count": len(full_text.split()),
                    "language": "en",
                    "available": True,
                    "reason": "available",
                }
                ts = mc.set_cached(ck, "yt_transcript", payload, [watch_url], volatility=volatility)
                return _tool_result(True, payload, [watch_url], fetched_at=ts)

            reason = "no_english_transcript"
        except Exception as exc:
            reason = _classify_transcript_error(exc)
            if reason == "rate_limited":
                if rate_limit_state is not None:
                    rate_limit_state["blocked"] = True
                # Never poison SQLite cache on transient YouTube rate limits
                return _tool_result(
                    False,
                    {"video_id": vid, "text": "", "word_count": 0, "language": "", "available": False, "reason": "rate_limited"},
                    [watch_url],
                    error="rate_limited",
                )

        payload = {"video_id": vid, "text": "", "word_count": 0, "language": "", "available": False, "reason": reason}
        mc.set_cached(ck, "yt_transcript", payload, [watch_url], volatility="medium")
        return _tool_result(False, payload, [watch_url], error=reason)
    finally:
        if own_cache:
            mc.close()
