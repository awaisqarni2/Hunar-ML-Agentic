"""Manual research for HunarML.

This module keeps the old Tavily return shapes, but the evidence comes
from Hunar's local corpus plus a small public-page crawler. The crawler
uses urllib only, checks robots.txt best-effort, sends a browser-like
User-Agent, and caches fetched text in memory for the process. Offline,
it simply returns local corpus evidence.
"""

import html
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser
from urllib import robotparser

from .corpus import find_stored_roadmap, search_corpus

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
FETCH_TIMEOUT = 8
_CACHE = {}

_OFFICIAL_DOCS = {
    "python": ("Python official tutorial", "https://docs.python.org/3/tutorial/"),
    "sql": ("PostgreSQL tutorial", "https://www.postgresql.org/docs/current/tutorial.html"),
    "javascript": ("MDN JavaScript guide", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide"),
    "html": ("MDN HTML basics", "https://developer.mozilla.org/en-US/docs/Learn/HTML"),
    "css": ("MDN CSS basics", "https://developer.mozilla.org/en-US/docs/Learn/CSS"),
    "react": ("React official learn guide", "https://react.dev/learn"),
    "django": ("Django official tutorial", "https://docs.djangoproject.com/en/stable/intro/tutorial01/"),
    "pytorch": ("PyTorch tutorials", "https://pytorch.org/tutorials/"),
    "machine learning": ("scikit-learn user guide", "https://scikit-learn.org/stable/user_guide.html"),
}


class _TextParser(HTMLParser):
    """Extract readable text from HTML without external libraries."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.skip = True

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            text = " ".join(str(data or "").split())
            if text:
                self.parts.append(text)


def _robots_allowed(url):
    """Best-effort robots.txt check; failures allow the fetch attempt."""
    try:
        parsed = urllib.parse.urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        parser = robotparser.RobotFileParser()
        parser.set_url(robots_url)
        parser.read()
        return parser.can_fetch(USER_AGENT, url)
    except Exception:
        return True


def fetch_public_text(url, *, max_chars=2400):
    """Fetch one public page and return readable text, or "" on failure."""
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return ""
    if os.environ.get("HUNAR_ML_OFFLINE") == "1":
        return ""
    if url in _CACHE:
        return _CACHE[url]
    if not _robots_allowed(url):
        _CACHE[url] = ""
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
            raw = resp.read(250_000)
            charset = resp.headers.get_content_charset() or "utf-8"
        text = raw.decode(charset, errors="ignore")
        if "<html" in text[:500].lower() or "<body" in text[:2000].lower():
            parser = _TextParser()
            parser.feed(text)
            text = " ".join(parser.parts)
        text = html.unescape(" ".join(text.split()))[:max_chars]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        text = ""
    _CACHE[url] = text
    return text


def _domain(url):
    return urllib.parse.urlparse(str(url or "")).netloc.lower().replace("www.", "")


def _dedupe_sources(sources, *, max_per_domain=2, limit=16):
    seen_urls = set()
    domain_counts = {}
    out = []
    for source in sorted(sources, key=lambda s: -float(s.get("score") or 0)):
        url = str(source.get("url") or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen_urls:
            continue
        domain = _domain(url)
        if domain_counts.get(domain, 0) >= max_per_domain:
            continue
        seen_urls.add(url)
        domain_counts[domain] = domain_counts.get(domain, 0) + 1
        out.append(source)
        if len(out) >= limit:
            break
    return out


def _official_doc_sources(query):
    lowered = str(query or "").lower()
    sources = []
    for key, (title, url) in _OFFICIAL_DOCS.items():
        if key in lowered:
            text = fetch_public_text(url)
            sources.append({
                "title": title,
                "url": url,
                "content": text or f"Official documentation for {key}.",
                "score": 3.0,
                "category": "docs",
                "retrieved_at": date.today().isoformat(),
            })
    return sources


def quick_search(query, *, max_results=4, time_range="year", include_domains=None):
    """Local replacement for Tavily quick_search. Never raises."""
    q = str(query or "").strip()
    if not q:
        return []
    try:
        results = search_corpus(q, top_k=max_results, include_domains=include_domains)
        results.extend(_official_doc_sources(q))
        try:
            from .live_scraper import live_scrape_goal_resources

            for live_item in live_scrape_goal_resources(q, max_results=min(3, max_results)):
                results.append({
                    "title": live_item["title"],
                    "url": live_item["url"],
                    "content": live_item["snippet"],
                    "score": 3.5,
                    "category": live_item.get("category", "live_web"),
                    "retrieved_at": live_item.get("retrieved_at", date.today().isoformat()),
                })
        except Exception:
            pass
        return _dedupe_sources(results, max_per_domain=3, limit=max_results)
    except Exception:
        return []


def research_goal(goal_text):
    """Return {"sources", "sources_used"} like the old research_with_tavily."""
    goal = str(goal_text or "").strip() or "software engineering"
    sources_used = []
    sources = []
    try:
        local = search_corpus(f"{goal} roadmap skills topics resources", top_k=12)
        sources.extend(local)
        sources_used.append({
            "kind": "hunar_ml",
            "url": "local://hunar-ml/corpus",
            "status": "used" if local else "failed",
            "detail": f"local corpus returned {len(local)} source(s) for {goal!r}",
        })
        roadmap = find_stored_roadmap(goal)
        if roadmap and roadmap.get("source_url"):
            topics = ", ".join(str(t.get("title")) for t in roadmap.get("topics", [])[:40] if isinstance(t, dict))
            sources.append({
                "title": roadmap.get("title") or goal,
                "url": roadmap.get("source_url"),
                "content": f"Stored roadmap topics: {topics}",
                "score": 5.0,
                "category": "roadmap_sh",
                "retrieved_at": date.today().isoformat(),
            })
            sources_used.append({
                "kind": "hunar_ml",
                "url": roadmap.get("source_url"),
                "status": "used",
                "detail": "stored roadmap.sh snapshot used as local evidence",
            })
        sources.extend(_official_doc_sources(goal))
        try:
            from .live_scraper import live_scrape_goal_resources

            for live_item in live_scrape_goal_resources(goal, max_results=4):
                sources.append({
                    "title": live_item["title"],
                    "url": live_item["url"],
                    "content": live_item["snippet"],
                    "score": 4.2,
                    "category": live_item.get("category", "live_web"),
                    "retrieved_at": live_item.get("retrieved_at", date.today().isoformat()),
                })
                sources_used.append({
                    "kind": "hunar_ml:live_scraper",
                    "url": live_item["url"],
                    "status": "used",
                    "detail": f"live/cached web scrape from {live_item.get('source_name', 'web')}",
                })
        except Exception:
            pass
    except Exception as exc:
        sources_used.append({
            "kind": "hunar_ml",
            "url": "local://hunar-ml/corpus",
            "status": "failed",
            "detail": f"local research failed: {str(exc)[:120]}",
        })
    picked = _dedupe_sources(sources, max_per_domain=1, limit=8)
    if 0 < len(picked) < 5:
        sources_used.append({
            "kind": "hunar_ml",
            "url": "local://hunar-ml/corpus",
            "status": "used",
            "detail": f"only {len(picked)} distinct source(s) found — fewer than the 5 expected",
        })
    return {
        "sources": [{"title": s["title"], "url": s["url"], "content": s.get("content", "")} for s in picked],
        "sources_used": sources_used,
    }


def deep_research(goal_text, extra_queries=None, max_workers=8):
    """Return the deep-research bundle shape used by the roadmap pipeline."""
    goal = str(goal_text or "").strip() or "software engineering"
    queries = [
        ("skills", f"{goal} roadmap required skills"),
        ("jobs", f"{goal} job requirements skills employers"),
        ("docs", f"{goal} official documentation curriculum"),
        ("roadmap_sh", f"{goal} roadmap topics"),
        ("resources", f"{goal} courses tutorials resources"),
        ("mistakes", f"{goal} beginner mistakes"),
        ("case_study", f"how I became {goal} projects timeline"),
    ]
    for q in (extra_queries or [])[:4]:
        if str(q or "").strip():
            queries.append(("custom", str(q).strip()))
    sources = []
    sources_used = []
    for kind, query in queries:
        found = quick_search(query, max_results=4)
        sources_used.append({
            "kind": f"hunar_ml:{kind}",
            "url": "local://hunar-ml/corpus",
            "status": "used" if found else "failed",
            "detail": f"local search {query[:60]!r} returned {len(found)} result(s)",
        })
        for item in found:
            item = dict(item)
            item["category"] = kind
            sources.append(item)
    base = research_goal(goal)
    sources.extend(base["sources"])
    sources_used.extend(base["sources_used"])
    deduped = _dedupe_sources(sources, max_per_domain=2, limit=16)
    return {
        "sources": deduped,
        "case_study_sources": [s for s in deduped if s.get("category") == "case_study"],
        "job_sources": [s for s in deduped if s.get("category") == "jobs"],
        "sources_used": sources_used,
        "allowed_urls": {s["url"] for s in deduped},
    }
