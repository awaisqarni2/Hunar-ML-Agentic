"""Dynamic zero-API live web scraper for Hunar runtime RAG & custom roadmaps.

Respects `robots.txt`, honours `HUNAR_ML_OFFLINE=1`, caches scraped summaries
in SQLite (`hunar_lm/data/live_scrape_cache.sqlite3`) with a 7-day TTL, cleans
text via `hunar_lm.scraper.cleaner`, and never raises into callers.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib import robotparser

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from hunar_lm.scraper.cleaner import clean_text, is_valid_url  # noqa: E402

CACHE_DB = _ROOT / "hunar_lm" / "data" / "live_scrape_cache.sqlite3"
USER_AGENT = "HunarCareerCoachFYP/1.0 (+https://github.com/awaisqarni2/Hunar-ML-Agentic)"
REQUEST_TIMEOUT = 6
CACHE_TTL_SECONDS = 7 * 24 * 3600

# Curated official documentation & canonical tech guides (36+ domains/topics).
OFFICIAL_DOC_CATALOG: list[tuple[tuple[str, ...], str, str, str]] = [
    (("python", "oop", "pandas", "numpy"), "Python Official Tutorial", "https://docs.python.org/3/tutorial/", "Python Software Foundation"),
    (("python", "data structures", "list", "dict"), "Python Data Structures", "https://docs.python.org/3/tutorial/datastructures.html", "Python Software Foundation"),
    (("django", "orm", "backend"), "Django Official Tutorial", "https://docs.djangoproject.com/en/stable/intro/tutorial01/", "Django Software Foundation"),
    (("django rest", "drf", "api"), "Django REST Framework Docs", "https://www.django-rest-framework.org/", "Encode OSS"),
    (("fastapi", "async api", "pydantic"), "FastAPI Official Docs", "https://fastapi.tiangolo.com/", "Tiangolo / FastAPI"),
    (("react", "jsx", "hooks", "frontend"), "React Official Learn Guide", "https://react.dev/learn", "Meta Open Source"),
    (("typescript", "ts", "frontend"), "TypeScript Handbook", "https://www.typescriptlang.org/docs/handbook/intro.html", "Microsoft TypeScript"),
    (("javascript", "js", "dom", "frontend"), "MDN JavaScript Guide", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide", "MDN Web Docs"),
    (("html", "semantic", "web"), "MDN HTML Basics", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content", "MDN Web Docs"),
    (("css", "flexbox", "grid", "responsive"), "MDN CSS Styling Basics", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics", "MDN Web Docs"),
    (("http", "rest", "api", "cors"), "MDN HTTP Overview", "https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview", "MDN Web Docs"),
    (("node", "nodejs", "express"), "Node.js Official Learn", "https://nodejs.org/en/learn/getting-started/introduction-to-nodejs", "OpenJS Foundation"),
    (("postgresql", "postgres", "sql", "database"), "PostgreSQL Official Tutorial", "https://www.postgresql.org/docs/current/tutorial.html", "PostgreSQL Global Development Group"),
    (("mysql", "sql", "database"), "MySQL Tutorial", "https://dev.mysql.com/doc/refman/8.4/en/tutorial.html", "Oracle MySQL Docs"),
    (("mongodb", "nosql", "database"), "MongoDB Manual Introduction", "https://www.mongodb.com/docs/manual/introduction/", "MongoDB Docs"),
    (("redis", "caching", "cache"), "Redis Documentation", "https://redis.io/docs/latest/develop/", "Redis Docs"),
    (("docker", "container", "devops"), "Docker Get Started", "https://docs.docker.com/get-started/", "Docker Docs"),
    (("kubernetes", "k8s", "containers", "devops"), "Kubernetes Concepts Overview", "https://kubernetes.io/docs/concepts/overview/", "CNCF Kubernetes"),
    (("terraform", "iac", "infrastructure", "devops"), "Terraform Introduction", "https://developer.hashicorp.com/terraform/intro", "HashiCorp Docs"),
    (("aws", "cloud", "architecture"), "AWS Well-Architected Overview", "https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html", "AWS Docs"),
    (("linux", "bash", "shell", "sysadmin"), "Ubuntu / Linux Command Line", "https://ubuntu.com/tutorials/command-line-for-beginners", "Ubuntu Tutorials"),
    (("git", "github", "version control"), "Pro Git Book", "https://git-scm.com/book/en/v2", "Git Community"),
    (("pytorch", "deep learning", "neural"), "PyTorch Official Tutorials", "https://pytorch.org/tutorials/", "PyTorch Foundation"),
    (("tensorflow", "keras", "deep learning"), "TensorFlow Tutorials", "https://www.tensorflow.org/tutorials", "TensorFlow / Google"),
    (("scikit", "machine learning", "ml", "regression", "classification"), "scikit-learn User Guide", "https://scikit-learn.org/stable/user_guide.html", "scikit-learn developers"),
    (("huggingface", "transformers", "llm", "nlp", "ai engineer"), "Hugging Face NLP Course", "https://huggingface.co/learn/nlp-course/chapter1/1", "Hugging Face"),
    (("prompt", "rag", "agent", "llm", "ai engineer"), "Prompt Engineering Guide", "https://www.promptingguide.ai/", "DAIR.AI"),
    (("pandas", "data analyst", "data science", "dataframe"), "Pandas Getting Started", "https://pandas.pydata.org/docs/getting_started/index.html", "pandas development team"),
    (("numpy", "linear algebra", "array"), "NumPy Quickstart", "https://numpy.org/doc/stable/user/quickstart.html", "NumPy Developers"),
    (("owasp", "cyber", "security", "pentest", "soc"), "OWASP Top Ten Web Risks", "https://owasp.org/www-project-top-ten/", "OWASP Foundation"),
    (("playwright", "qa", "e2e", "testing"), "Playwright Python Docs", "https://playwright.dev/python/docs/intro", "Microsoft Playwright"),
    (("pytest", "unit test", "qa", "testing"), "Pytest Official Docs", "https://docs.pytest.org/en/stable/getting-started.html", "pytest-dev"),
    (("flutter", "dart", "mobile"), "Flutter Official Docs", "https://docs.flutter.dev/get-started/learn-flutter", "Flutter / Google"),
    (("android", "kotlin", "mobile"), "Android Developer Guides", "https://developer.android.com/guide", "Google Android Developers"),
    (("rust", "systems", "cargo"), "The Rust Programming Language", "https://doc.rust-lang.org/book/", "Rust Foundation"),
    (("go", "golang", "microservices"), "Go Official Documentation", "https://go.dev/doc/", "Go Team"),
    (("java", "spring", "oop"), "Java Official Tutorials", "https://dev.java/learn/", "Oracle Java"),
    (("c++", "cpp", "dsa", "algorithms"), "cppreference Main Page", "https://en.cppreference.com/w/", "cppreference"),
]


class _HTMLSnippetParser(HTMLParser):
    """Extract page title, headings, and readable paragraph text."""

    def __init__(self) -> None:
        super().__init__()
        self.skip_depth = 0
        self.in_title = False
        self.heading_tag: str | None = None
        self.in_p = False
        self.title_parts: list[str] = []
        self.meta_desc = ""
        self.headings: list[str] = []
        self.paragraphs: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "nav", "footer", "svg"}:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            amap = {k.lower(): (v or "") for k, v in attrs}
            if amap.get("name", "").lower() == "description" and not self.meta_desc:
                self.meta_desc = clean_text(amap.get("content", ""))
        elif tag in {"h1", "h2", "h3"}:
            self.heading_tag = tag
            self._buf = []
        elif tag == "p":
            self.in_p = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "nav", "footer", "svg"}:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if tag == "title":
            self.in_title = False
        elif tag in {"h1", "h2", "h3"} and self.heading_tag == tag:
            txt = clean_text(" ".join(self._buf))
            if 3 <= len(txt) <= 120 and txt not in self.headings:
                self.headings.append(txt)
            self.heading_tag = None
            self._buf = []
        elif tag == "p" and self.in_p:
            txt = clean_text(" ".join(self._buf))
            txt = re.sub(r"\[(?:\d+|[a-z]|citation needed|edit)\]", "", txt, flags=re.IGNORECASE)
            txt = clean_text(txt)
            if len(txt) >= 55 and "coordinates:" not in txt.lower():
                self.paragraphs.append(txt)
            self.in_p = False
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.in_title:
            self.title_parts.append(data)
        elif self.heading_tag or self.in_p:
            self._buf.append(data)


_ROBOTS_CACHE: dict[str, robotparser.RobotFileParser | None] = {}


def _robots_allowed(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in _ROBOTS_CACHE:
        rp = robotparser.RobotFileParser()
        rp.set_url(f"{origin}/robots.txt")
        try:
            req = urllib.request.Request(f"{origin}/robots.txt", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=4) as resp:
                raw = resp.read(48_000).decode("utf-8", errors="ignore")
            rp.parse(raw.splitlines())
            _ROBOTS_CACHE[origin] = rp
        except Exception:
            _ROBOTS_CACHE[origin] = None
    cached = _ROBOTS_CACHE[origin]
    if cached is None:
        return True
    try:
        return cached.can_fetch(USER_AGENT, url)
    except Exception:
        return True


def _open_cache() -> sqlite3.Connection | None:
    try:
        CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(CACHE_DB))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS live_pages (
                url TEXT PRIMARY KEY,
                title TEXT,
                summary TEXT,
                headings TEXT,
                source_name TEXT,
                fetched_at REAL
            )
            """
        )
        conn.commit()
        return conn
    except Exception:
        return None


def _fetch_and_parse(url: str, source_name: str, *, timeout: int = REQUEST_TIMEOUT) -> dict[str, Any] | None:
    """Fetch one allowed public HTML page with SQLite TTL caching."""
    if not is_valid_url(url):
        return None

    now = time.time()
    conn = _open_cache()
    if conn is not None:
        try:
            row = conn.execute(
                "SELECT title, summary, headings, source_name, fetched_at FROM live_pages WHERE url = ?",
                (url,),
            ).fetchone()
            if row and (now - float(row[4])) < CACHE_TTL_SECONDS and row[1]:
                return {
                    "id": "live_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10],
                    "title": str(row[0]),
                    "url": url,
                    "snippet": str(row[1]),
                    "headings": json.loads(row[2] or "[]"),
                    "source_name": str(row[3] or source_name),
                    "category": "live_web",
                    "retrieved_at": datetime.fromtimestamp(float(row[4]), tz=timezone.utc).date().isoformat(),
                }
        except Exception:
            pass

    if os.environ.get("HUNAR_ML_OFFLINE") == "1":
        if conn is not None:
            conn.close()
        return None

    if not _robots_allowed(url):
        if conn is not None:
            conn.close()
        return None

    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            raw = resp.read(350_000)
            charset = resp.headers.get_content_charset() or "utf-8"
        html_text = raw.decode(charset, errors="ignore")
        parser = _HTMLSnippetParser()
        parser.feed(html_text)
        title = clean_text(" ".join(parser.title_parts))
        title = re.sub(r"\s*-\s*Wikipedia$", "", title).strip() or urllib.parse.urlparse(url).netloc
        parts = [parser.meta_desc] if parser.meta_desc else []
        for p in parser.paragraphs[:3]:
            if p not in parts:
                parts.append(p)
        summary = clean_text(" ".join(parts))[:700]
        if len(summary) < 55:
            return None
        headings = [
            h for h in parser.headings
            if h.lower() not in {"contents", "see also", "references", "external links", "navigation"}
        ][:6]

        if conn is not None:
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO live_pages (url, title, summary, headings, source_name, fetched_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (url, title[:160], summary, json.dumps(headings), source_name, now),
                )
                conn.commit()
            except Exception:
                pass
        return {
            "id": "live_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10],
            "title": title[:160],
            "url": url,
            "snippet": summary,
            "headings": headings,
            "source_name": source_name,
            "category": "live_web",
            "retrieved_at": datetime.now(timezone.utc).date().isoformat(),
        }
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _candidate_wiki_urls(query: str) -> list[str]:
    clean_q = re.sub(r"\b(roadmap|learn|become|guide|course|tutorial|career|official|documentation|for|in)\b", " ", str(query or ""), flags=re.IGNORECASE)
    words = [w for w in re.findall(r"[a-zA-Z0-9+#-]+", clean_q) if len(w) > 1]
    if not words:
        return []
    slug_phrase = "_".join(words[:4])
    title_phrase = "_".join(w.capitalize() if not w.isupper() else w for w in words[:4])
    urls = [f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title_phrase, safe='()_-,')}"]
    if slug_phrase != title_phrase:
        urls.append(f"https://en.wikipedia.org/wiki/{urllib.parse.quote(slug_phrase, safe='()_-,')}")
    return urls


def live_scrape_goal_resources(
    query: str,
    *,
    max_results: int = 5,
    timeout: int = REQUEST_TIMEOUT,
) -> list[dict[str, Any]]:
    """Scrape fresh official docs + Wikipedia HTML pages for any goal/topic query.

    Uses SQLite caching (7-day TTL), respects `robots.txt` and `HUNAR_ML_OFFLINE=1`,
    and never raises on network or parsing errors.
    """
    q = str(query or "").strip()
    if not q:
        return []
    lowered = q.lower()
    q_tokens = set(re.findall(r"[a-z0-9+#]+", lowered))

    targets: list[tuple[float, str, str]] = []
    for keywords, _title, url, src in OFFICIAL_DOC_CATALOG:
        score = 0.0
        for kw in keywords:
            if kw in lowered:
                score += 2.0
            elif set(kw.split()) & q_tokens:
                score += 1.0
        if score > 0:
            targets.append((score, url, src))
    targets.sort(key=lambda pair: pair[0], reverse=True)

    candidate_urls: list[tuple[str, str]] = [(url, src) for _, url, src in targets[: max_results]]
    for wiki_url in _candidate_wiki_urls(q):
        candidate_urls.append((wiki_url, "Wikipedia"))

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for url, src in candidate_urls:
        if url in seen:
            continue
        seen.add(url)
        item = _fetch_and_parse(url, src, timeout=timeout)
        if item is not None:
            results.append(item)
        if len(results) >= max_results:
            break
    return results
