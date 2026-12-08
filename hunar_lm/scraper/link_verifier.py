"""Link verifier for YouTube videos (oEmbed) and documentation pages (HTTP HEAD/GET).

Respects offline mode (SQLite cache only, zero network calls), robots.txt, and timeouts.
Never invents titles or statuses; drops dead links and stamps verified_at in ISO UTC.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from .cache import MediaCache, utc_now_iso
from .cleaner import clean_text, is_valid_url
from .web_scraper import USER_AGENT, _robots_allowed

_YT_ID_RE = re.compile(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{6,16})")


def _v_cache_key(kind: str, url: str) -> str:
    return f"verify_{kind}:{hashlib.sha256(url.encode('utf-8')).hexdigest()}"


def extract_youtube_id(url: str) -> str:
    m = _YT_ID_RE.search(str(url or ""))
    return m.group(1) if m else ""


def _default_http_get(url: str, timeout: int) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            body = resp.read(64_000).decode("utf-8", errors="ignore")
            return status, body, ""
    except urllib.error.HTTPError as exc:
        return int(exc.code), "", f"http_{exc.code}"
    except Exception as exc:
        return 0, "", str(exc)[:120]


def _default_http_request(url: str, method: str, timeout: int) -> tuple[int, str]:
    headers = {"User-Agent": USER_AGENT}
    if method.upper() == "GET":
        headers["Range"] = "bytes=0-2048"
    req = urllib.request.Request(url, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200) or 200), ""
    except urllib.error.HTTPError as exc:
        return int(exc.code), f"http_{exc.code}"
    except Exception as exc:
        return 0, str(exc)[:120]


def verify_video_url(
    url: str,
    *,
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 8,
    http_get: Callable[[str, int], tuple[int, str, str]] | None = None,
) -> dict[str, Any]:
    """Verify a YouTube video URL via oEmbed (supports chapter links &t= by stripping &t for oEmbed)."""
    target = str(url or "").strip()
    if not is_valid_url(target):
        return {
            "ok": False,
            "alive": False,
            "url": target,
            "status_code": 0,
            "oembed_title": "",
            "author_name": "",
            "verified_at": "",
            "error": "invalid_url",
        }

    vid = extract_youtube_id(target)
    canonical_watch = f"https://www.youtube.com/watch?v={vid}" if vid else target

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _v_cache_key("video", canonical_watch)
    try:
        hit = mc.get_cached(ck, volatility="medium", offline=offline)
        if hit is not None:
            res = dict(hit["data"])
            res["url"] = target
            res["from_cache"] = True
            return res
        if offline:
            return {
                "ok": False,
                "alive": False,
                "url": target,
                "status_code": 0,
                "oembed_title": "",
                "author_name": "",
                "verified_at": "",
                "error": "offline_cache_miss",
            }

        getter = http_get or _default_http_get
        oembed_url = f"https://www.youtube.com/oembed?url={urllib.parse.quote(canonical_watch, safe='')}&format=json"
        status, body, err = getter(oembed_url, timeout)
        verified_at = utc_now_iso()
        alive = False
        oembed_title = ""
        author_name = ""
        if status == 200 and body:
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and parsed.get("title"):
                    alive = True
                    oembed_title = clean_text(parsed.get("title"))
                    author_name = clean_text(parsed.get("author_name") or "")
            except Exception as exc:
                err = f"bad_oembed_json:{str(exc)[:80]}"

        payload = {
            "ok": alive,
            "alive": alive,
            "url": target,
            "status_code": int(status),
            "oembed_title": oembed_title,
            "author_name": author_name,
            "verified_at": verified_at if alive else "",
            "error": "" if alive else (err or f"oembed_status_{status}"),
        }
        mc.set_cached(
            ck,
            "verify_video",
            payload,
            [target],
            volatility="medium" if alive else "high",
            fetched_at=verified_at,
        )
        return payload
    finally:
        if own_cache:
            mc.close()


def verify_doc_url(
    url: str,
    *,
    offline: bool = False,
    cache: MediaCache | None = None,
    timeout: int = 8,
    http_request: Callable[[str, str, int], tuple[int, str]] | None = None,
) -> dict[str, Any]:
    """Verify documentation URL using HEAD with ranged-GET fallback on 403/405/501."""
    target = str(url or "").strip()
    if not is_valid_url(target):
        return {
            "ok": False,
            "alive": False,
            "url": target,
            "status_code": 0,
            "verified_at": "",
            "error": "invalid_url",
        }

    own_cache = cache is None
    mc = cache or MediaCache()
    ck = _v_cache_key("doc", target)
    try:
        hit = mc.get_cached(ck, volatility="medium", offline=offline)
        if hit is not None:
            res = dict(hit["data"])
            res["from_cache"] = True
            return res
        if offline:
            return {
                "ok": False,
                "alive": False,
                "url": target,
                "status_code": 0,
                "verified_at": "",
                "error": "offline_cache_miss",
            }

        if http_request is None and not _robots_allowed(target):
            return {
                "ok": False,
                "alive": False,
                "url": target,
                "status_code": 403,
                "verified_at": "",
                "error": "blocked_by_robots",
            }

        requester = http_request or _default_http_request
        status, err = requester(target, "HEAD", timeout)
        if status in {0, 403, 405, 501}:
            status2, err2 = requester(target, "GET", timeout)
            if status2 > 0:
                status, err = status2, err2

        alive = 200 <= int(status) < 400
        verified_at = utc_now_iso()
        payload = {
            "ok": alive,
            "alive": alive,
            "url": target,
            "status_code": int(status),
            "verified_at": verified_at if alive else "",
            "error": "" if alive else (err or f"http_{status}"),
        }
        mc.set_cached(
            ck,
            "verify_doc",
            payload,
            [target],
            volatility="medium" if alive else "high",
            fetched_at=verified_at,
        )
        return payload
    finally:
        if own_cache:
            mc.close()


def summarize_link_checks(checks: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute alive/dead totals and dead-link rate over verification responses."""
    checked = len(checks)
    alive = sum(1 for c in checks if c.get("alive"))
    dead = checked - alive
    return {
        "checked": checked,
        "alive": alive,
        "dead": dead,
        "dead_link_rate": round(dead / checked, 4) if checked else 0.0,
    }
