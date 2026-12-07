"""Polite stdlib web scraper for Hunar RAG intelligence and Qwen SFT dataset.

Fetches verified, robots-respecting content from:
1. Wikipedia REST API summaries (CC BY-SA 4.0) across core CS/AI/Data/Cloud/Web topics.
2. Official technical documentation pages (Python, MDN, Django, React, FastAPI,
   PostgreSQL, Docker, Kubernetes, PyTorch, scikit-learn, Git, OWASP, etc.).

Caches fetched responses in SQLite, records full provenance in
`hunar_lm/data/sources_manifest.json`, writes `hunar_lm/data/scraped_web_knowledge.jsonl`,
and builds the cleaned 5-level `hunar_lm/data/verified_kb_v3.json`.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import html
import json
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

from .cleaner import clean_kb_roadmap, clean_text, is_valid_url

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
DATA_DIR = ROOT / "hunar_lm" / "data"
CACHE_DB = DATA_DIR / "scrape_cache.sqlite3"
SCRAPED_JSONL = DATA_DIR / "scraped_web_knowledge.jsonl"
VERIFIED_KB_JSON = DATA_DIR / "verified_kb_v3.json"
MANIFEST_JSON = DATA_DIR / "sources_manifest.json"

USER_AGENT = "HunarCareerCoachFYP/1.0 (+https://github.com/hunar-fyp; Educational BSIT Research)"
REQUEST_TIMEOUT = 10
CACHE_TTL_SECONDS = 7 * 24 * 3600

# Core career & technical concepts from Wikipedia REST API (reliable, structured, CC BY-SA).
WIKIPEDIA_TARGETS: list[tuple[str, str, str]] = [
    ("ai_engineer", "Large language model", "Large_language_model"),
    ("ai_engineer", "Retrieval-augmented generation", "Retrieval-augmented_generation"),
    ("ai_engineer", "Prompt engineering", "Prompt_engineering"),
    ("ai_engineer", "Intelligent agent", "Intelligent_agent"),
    ("ai_engineer", "Vector database", "Vector_database"),
    ("ai_engineer", "Word embedding", "Word_embedding"),
    ("ml_engineer", "Machine learning", "Machine_learning"),
    ("ml_engineer", "Supervised learning", "Supervised_learning"),
    ("ml_engineer", "Unsupervised learning", "Unsupervised_learning"),
    ("ml_engineer", "Deep learning", "Deep_learning"),
    ("ml_engineer", "Transformer (deep learning architecture)", "Transformer_(deep_learning_architecture)"),
    ("ml_engineer", "Cross-validation (statistics)", "Cross-validation_(statistics)"),
    ("ml_engineer", "Feature engineering", "Feature_engineering"),
    ("ml_engineer", "Gradient descent", "Gradient_descent"),
    ("mlops", "MLOps", "MLOps"),
    ("nlp_engineer", "Natural language processing", "Natural_language_processing"),
    ("computer_vision", "Computer vision", "Computer_vision"),
    ("data_science", "Data science", "Data_science"),
    ("data_analyst", "Data analysis", "Data_analysis"),
    ("data_analyst", "Business intelligence", "Business_intelligence"),
    ("data_analyst", "Exploratory data analysis", "Exploratory_data_analysis"),
    ("data_engineering", "Data engineering", "Data_engineering"),
    ("data_engineering", "Extract, transform, load", "Extract,_transform,_load"),
    ("python", "Python (programming language)", "Python_(programming_language)"),
    ("python", "Object-oriented programming", "Object-oriented_programming"),
    ("backend", "Application programming interface", "API"),
    ("backend", "Representational state transfer", "REST"),
    ("backend", "Django (web framework)", "Django_(web_framework)"),
    ("backend", "FastAPI", "FastAPI"),
    ("backend", "Microservices", "Microservices"),
    ("backend", "GraphQL", "GraphQL"),
    ("sql_databases", "SQL", "SQL"),
    ("sql_databases", "PostgreSQL", "PostgreSQL"),
    ("sql_databases", "Relational database", "Relational_database"),
    ("sql_databases", "Database normalization", "Database_normalization"),
    ("frontend", "HTML", "HTML"),
    ("frontend", "CSS", "CSS"),
    ("frontend", "JavaScript", "JavaScript"),
    ("frontend", "TypeScript", "TypeScript"),
    ("frontend", "React (software)", "React_(software)"),
    ("frontend", "Responsive web design", "Responsive_web_design"),
    ("full_stack", "Web development", "Web_development"),
    ("full_stack", "Node.js", "Node.js"),
    ("devops", "DevOps", "DevOps"),
    ("devops", "Docker (software)", "Docker_(software)"),
    ("devops", "Kubernetes", "Kubernetes"),
    ("devops", "CI/CD", "CI/CD"),
    ("devops", "Linux", "Linux"),
    ("devops", "Terraform (software)", "Terraform_(software)"),
    ("cloud", "Cloud computing", "Cloud_computing"),
    ("cloud", "Amazon Web Services", "Amazon_Web_Services"),
    ("cyber_security", "Computer security", "Computer_security"),
    ("cyber_security", "OWASP", "OWASP"),
    ("cyber_security", "Public-key cryptography", "Public-key_cryptography"),
    ("cyber_security", "Penetration test", "Penetration_test"),
    ("cyber_security", "Security information and event management", "Security_information_and_event_management"),
    ("git_github", "Git", "Git"),
    ("qa", "Software testing", "Software_testing"),
    ("qa", "Unit testing", "Unit_testing"),
    ("qa", "Test automation", "Test_automation"),
    ("android", "Android software development", "Android_software_development"),
    ("android", "Kotlin (programming language)", "Kotlin_(programming_language)"),
    ("flutter", "Flutter (software)", "Flutter_(software)"),
    ("ui_ux", "User experience design", "User_experience_design"),
    ("ui_ux", "User interface design", "User_interface_design"),
    ("cpp_dsa", "Data structure", "Data_structure"),
    ("cpp_dsa", "Algorithm", "Algorithm"),
    ("interview_prep", "Systems design", "Systems_design"),
    # Management, Strategy, Operations & Finance
    ("management", "Management", "Management"),
    ("product_manager", "Product management", "Product_management"),
    ("project_manager", "Project management", "Project_management"),
    ("agile", "Agile software development", "Agile_software_development"),
    ("agile", "Scrum (software development)", "Scrum_(software_development)"),
    ("management", "Strategic management", "Strategic_management"),
    ("management", "Lean Six Sigma", "Lean_Six_Sigma"),
    ("supply_chain", "Supply chain management", "Supply_chain_management"),
    ("finance", "Financial modeling", "Financial_modeling"),
    ("finance", "Corporate finance", "Corporate_finance"),
    ("accounting", "Financial accounting", "Financial_accounting"),
    # Marketing, Sales, SEO & CRM
    ("marketing", "Digital marketing", "Digital_marketing"),
    ("seo", "Search engine optimization", "Search_engine_optimization"),
    ("marketing", "Content marketing", "Content_marketing"),
    ("marketing", "Copywriting", "Copywriting"),
    ("sales", "Sales", "Sales"),
    ("crm", "Customer relationship management", "Customer_relationship_management"),
    ("negotiation", "Negotiation", "Negotiation"),
    # Communication, Soft Skills & Design
    ("communication", "Public speaking", "Public_speaking"),
    ("soft_skills", "Emotional intelligence", "Emotional_intelligence"),
    ("soft_skills", "Critical thinking", "Critical_thinking"),
    ("technical_writing", "Technical writing", "Technical_writing"),
    ("design", "Graphic design", "Graphic_design"),
    ("video_editing", "Video editing", "Video_editing"),
]

# Official docs & educational pages (parsed cleanly via HTMLParser).
OFFICIAL_DOC_TARGETS: list[tuple[str, str, str, str, str]] = [
    ("python", "Python Official Tutorial", "https://docs.python.org/3/tutorial/", "Python Software Foundation", "PSF License"),
    ("python", "Python Data Structures", "https://docs.python.org/3/tutorial/datastructures.html", "Python Software Foundation", "PSF License"),
    ("python", "Python Virtual Environments", "https://docs.python.org/3/tutorial/venv.html", "Python Software Foundation", "PSF License"),
    ("backend", "Django Official Tutorial", "https://docs.djangoproject.com/en/stable/intro/tutorial01/", "Django Software Foundation", "BSD-3-Clause"),
    ("backend", "Django Models & ORM", "https://docs.djangoproject.com/en/stable/topics/db/models/", "Django Software Foundation", "BSD-3-Clause"),
    ("backend", "Django REST Framework Guide", "https://www.django-rest-framework.org/", "Encode OSS", "BSD-3-Clause"),
    ("backend", "FastAPI Official Docs", "https://fastapi.tiangolo.com/", "Tiangolo / FastAPI", "MIT"),
    ("backend", "FastAPI Tutorial User Guide", "https://fastapi.tiangolo.com/tutorial/", "Tiangolo / FastAPI", "MIT"),
    ("frontend", "MDN HTML Basics", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content", "MDN Web Docs", "CC BY-SA 2.5"),
    ("frontend", "MDN CSS Styling Basics", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics", "MDN Web Docs", "CC BY-SA 2.5"),
    ("frontend", "MDN CSS Flexbox Layout", "https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_flexible_box_layout/Basic_concepts_of_flexbox", "MDN Web Docs", "CC BY-SA 2.5"),
    ("frontend", "MDN JavaScript Guide", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide", "MDN Web Docs", "CC BY-SA 2.5"),
    ("frontend", "MDN Asynchronous JavaScript", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Async_JS", "MDN Web Docs", "CC BY-SA 2.5"),
    ("frontend", "MDN HTTP Overview", "https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview", "MDN Web Docs", "CC BY-SA 2.5"),
    ("frontend", "React Official Learn Guide", "https://react.dev/learn", "Meta Open Source", "CC BY 4.0"),
    ("frontend", "React Describing the UI", "https://react.dev/learn/describing-the-ui", "Meta Open Source", "CC BY 4.0"),
    ("frontend", "TypeScript Handbook", "https://www.typescriptlang.org/docs/handbook/intro.html", "Microsoft TypeScript", "Apache-2.0"),
    ("sql_databases", "PostgreSQL Official Tutorial", "https://www.postgresql.org/docs/current/tutorial.html", "PostgreSQL Global Development Group", "PostgreSQL License"),
    ("sql_databases", "PostgreSQL SQL Select Queries", "https://www.postgresql.org/docs/current/tutorial-select.html", "PostgreSQL Global Development Group", "PostgreSQL License"),
    ("sql_databases", "PostgreSQL Indexes", "https://www.postgresql.org/docs/current/indexes-intro.html", "PostgreSQL Global Development Group", "PostgreSQL License"),
    ("ml_engineer", "scikit-learn User Guide", "https://scikit-learn.org/stable/user_guide.html", "scikit-learn developers", "BSD-3-Clause"),
    ("ml_engineer", "scikit-learn Supervised Learning", "https://scikit-learn.org/stable/supervised_learning.html", "scikit-learn developers", "BSD-3-Clause"),
    ("ml_engineer", "scikit-learn Cross-Validation", "https://scikit-learn.org/stable/modules/cross_validation.html", "scikit-learn developers", "BSD-3-Clause"),
    ("ml_engineer", "PyTorch Official Tutorials", "https://pytorch.org/tutorials/", "PyTorch Foundation", "BSD-3-Clause"),
    ("ml_engineer", "PyTorch Tensors Quickstart", "https://pytorch.org/tutorials/beginner/basics/tensorqs_tutorial.html", "PyTorch Foundation", "BSD-3-Clause"),
    ("ml_engineer", "NumPy Quickstart", "https://numpy.org/doc/stable/user/quickstart.html", "NumPy Developers", "BSD-3-Clause"),
    ("data_analyst", "Pandas Getting Started", "https://pandas.pydata.org/docs/getting_started/index.html", "pandas development team", "BSD-3-Clause"),
    ("data_analyst", "Pandas 10 Minutes Tutorial", "https://pandas.pydata.org/docs/user_guide/10min.html", "pandas development team", "BSD-3-Clause"),
    ("ai_engineer", "Hugging Face NLP Course", "https://huggingface.co/learn/nlp-course/chapter1/1", "Hugging Face", "Apache-2.0"),
    ("ai_engineer", "Hugging Face Transformers Intro", "https://huggingface.co/docs/transformers/index", "Hugging Face", "Apache-2.0"),
    ("ai_engineer", "Prompt Engineering Guide", "https://www.promptingguide.ai/", "DAIR.AI", "MIT"),
    ("devops", "Docker Get Started", "https://docs.docker.com/get-started/", "Docker Docs", "Apache-2.0"),
    ("devops", "Docker Compose Overview", "https://docs.docker.com/compose/", "Docker Docs", "Apache-2.0"),
    ("devops", "Kubernetes Concepts Overview", "https://kubernetes.io/docs/concepts/overview/", "CNCF Kubernetes", "CC BY 4.0"),
    ("devops", "Kubernetes Pods", "https://kubernetes.io/docs/concepts/workloads/pods/", "CNCF Kubernetes", "CC BY 4.0"),
    ("git_github", "Pro Git Book", "https://git-scm.com/book/en/v2", "Git Community", "CC BY-NC-SA 3.0"),
    ("git_github", "Git Branching Basics", "https://git-scm.com/book/en/v2/Git-Branching-Branches-in-a-Nutshell", "Git Community", "CC BY-NC-SA 3.0"),
    ("cyber_security", "OWASP Top Ten Web Risks", "https://owasp.org/www-project-top-ten/", "OWASP Foundation", "CC BY-SA 4.0"),
    ("cyber_security", "OWASP API Security Top 10", "https://owasp.org/API-Security/", "OWASP Foundation", "CC BY-SA 4.0"),
    ("qa", "Playwright Python Docs", "https://playwright.dev/python/docs/intro", "Microsoft Playwright", "Apache-2.0"),
    ("qa", "Pytest Official Docs", "https://docs.pytest.org/en/stable/getting-started.html", "pytest-dev", "MIT"),
    ("android", "Android Developer Guides", "https://developer.android.com/guide", "Google Android Developers", "CC BY 4.0"),
    ("flutter", "Flutter Official Docs", "https://docs.flutter.dev/get-started/learn-flutter", "Flutter / Google", "CC BY 4.0"),
    ("python", "Python Functions & Control Flow", "https://docs.python.org/3/tutorial/controlflow.html", "Python Software Foundation", "PSF License"),
    ("python", "Python Errors & Exceptions", "https://docs.python.org/3/tutorial/errors.html", "Python Software Foundation", "PSF License"),
    ("python", "Python Classes & OOP", "https://docs.python.org/3/tutorial/classes.html", "Python Software Foundation", "PSF License"),
    ("cloud", "AWS Well-Architected Overview", "https://docs.aws.amazon.com/wellarchitected/latest/framework/welcome.html", "AWS Docs", "Apache-2.0"),
    ("agile", "Atlassian Agile Coach", "https://www.atlassian.com/agile", "Atlassian", "Public Educational"),
    ("seo", "Google Search Central SEO Starter Guide", "https://developers.google.com/search/docs/fundamentals/seo-starter-guide", "Google Search Central", "CC BY 4.0"),
    ("marketing", "HubSpot Marketing Resources", "https://blog.hubspot.com/marketing", "HubSpot", "Public Educational"),
    ("sales", "HubSpot Sales Resources", "https://blog.hubspot.com/sales", "HubSpot", "Public Educational"),
    ("ui_ux", "W3C Web Accessibility Introduction", "https://www.w3.org/WAI/fundamentals/accessibility-intro/", "W3C WAI", "W3C Document License"),
    ("ui_ux", "Figma Learn Design Basics", "https://help.figma.com/hc/en-us/categories/360002051613", "Figma Help Center", "Public Educational"),
]


class _DocHTMLParser(HTMLParser):
    """Extract title, meta description, headings, and readable paragraph text."""

    def __init__(self) -> None:
        super().__init__()
        self.in_title = False
        self.skip_depth = 0
        self.current_heading: str | None = None
        self.in_paragraph = False
        self.title_parts: list[str] = []
        self.meta_description = ""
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
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").lower() == "description" and not self.meta_description:
                self.meta_description = clean_text(attr_map.get("content", ""))
        elif tag in {"h1", "h2", "h3"}:
            self.current_heading = tag
            self._buf = []
        elif tag == "p":
            self.in_paragraph = True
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
        elif tag in {"h1", "h2", "h3"} and self.current_heading == tag:
            text = clean_text(" ".join(self._buf))
            if 3 <= len(text) <= 120 and text not in self.headings:
                self.headings.append(text)
            self.current_heading = None
            self._buf = []
        elif tag == "p" and self.in_paragraph:
            text = clean_text(" ".join(self._buf))
            if len(text) >= 45:
                self.paragraphs.append(text)
            self.in_paragraph = False
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.in_title:
            self.title_parts.append(data)
        elif self.current_heading or self.in_paragraph:
            self._buf.append(data)


def _init_cache(db_path: Path = CACHE_DB) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS http_cache (
            url TEXT PRIMARY KEY,
            status INTEGER,
            body TEXT,
            fetched_at REAL
        )
        """
    )
    conn.commit()
    return conn


_ROBOTS_CACHE: dict[str, robotparser.RobotFileParser | None] = {}


def _robots_allowed(url: str) -> bool:
    """Best-effort robots.txt check per origin."""
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in _ROBOTS_CACHE:
        rp = robotparser.RobotFileParser()
        rp.set_url(f"{origin}/robots.txt")
        try:
            req = urllib.request.Request(f"{origin}/robots.txt", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read(64_000).decode("utf-8", errors="ignore")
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


def _fetch_url(url: str, cache_conn: sqlite3.Connection | None = None) -> tuple[int, str, str]:
    """Fetch URL with SQLite cache + retries. Returns (status_code, body_text, error)."""
    now = time.time()
    if cache_conn is not None:
        row = cache_conn.execute(
            "SELECT status, body, fetched_at FROM http_cache WHERE url = ?", (url,)
        ).fetchone()
        if row and (now - float(row[2])) < CACHE_TTL_SECONDS and int(row[0]) == 200 and row[1]:
            return int(row[0]), str(row[1]), ""

    if not _robots_allowed(url):
        return 403, "", "Blocked by robots.txt"

    last_err = ""
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                raw = resp.read(450_000)
                charset = resp.headers.get_content_charset() or "utf-8"
                body = raw.decode(charset, errors="ignore")
                status = getattr(resp, "status", 200) or 200
                return int(status), body, ""
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP {exc.code}"
            if exc.code in {403, 404, 410}:
                return int(exc.code), "", last_err
        except Exception as exc:
            last_err = str(exc)[:120]
        time.sleep(0.4 * (attempt + 1))
    return 0, "", last_err


def _scrape_wikipedia_one(track: str, topic: str, slug: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    page_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(slug, safe='()_-,')}"
    fetched_at = datetime.now(timezone.utc).isoformat()
    status, body, err = _fetch_url(page_url)
    if status != 200 or not body:
        return None, {
            "url": page_url,
            "source_name": "Wikipedia",
            "license": "CC BY-SA 4.0",
            "status": "failed",
            "http_status": status,
            "error": err,
            "fetched_at": fetched_at,
        }
    parser = _DocHTMLParser()
    try:
        parser.feed(body)
    except Exception as exc:
        return None, {
            "url": page_url,
            "source_name": "Wikipedia",
            "license": "CC BY-SA 4.0",
            "status": "failed",
            "http_status": status,
            "error": f"Parse error: {exc}",
            "fetched_at": fetched_at,
        }
    raw_title = clean_text(" ".join(parser.title_parts))
    title = re.sub(r"\s*-\s*Wikipedia$", "", raw_title).strip() or topic
    clean_paras = []
    for p in parser.paragraphs:
        p_clean = re.sub(r"\[(?:\d+|[a-z]|citation needed|edit)\]", "", p, flags=re.IGNORECASE)
        p_clean = clean_text(p_clean)
        if len(p_clean) >= 75 and "coordinates:" not in p_clean.lower():
            clean_paras.append(p_clean)
        if len(clean_paras) >= 3:
            break
    summary = clean_text(" ".join(clean_paras))[:900]
    headings = [
        clean_text(re.sub(r"\[edit\]", "", h, flags=re.IGNORECASE))
        for h in parser.headings
        if h.lower() not in {"contents", "see also", "references", "external links", "notes", "bibliography"}
    ][:8]
    if len(summary) < 60 or not is_valid_url(page_url):
        return None, {
            "url": page_url,
            "source_name": "Wikipedia",
            "license": "CC BY-SA 4.0",
            "status": "skipped_short",
            "http_status": status,
            "error": "Extract too short",
            "fetched_at": fetched_at,
        }
    doc_id = "wiki_" + hashlib.sha1(page_url.encode("utf-8")).hexdigest()[:10]
    entry = {
        "id": doc_id,
        "track": track,
        "topic": topic,
        "title": title,
        "summary": summary,
        "headings": headings or [title],
        "url": page_url,
        "source_name": "Wikipedia",
        "license": "CC BY-SA 4.0",
        "fetched_at": fetched_at,
    }
    manifest_row = {
        "url": page_url,
        "source_name": "Wikipedia",
        "license": "CC BY-SA 4.0",
        "status": "ok",
        "http_status": status,
        "fetched_at": fetched_at,
    }
    return entry, manifest_row


def _scrape_official_doc_one(
    track: str,
    topic: str,
    url: str,
    source_name: str,
    license_name: str,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    fetched_at = datetime.now(timezone.utc).isoformat()
    status, body, err = _fetch_url(url)
    if status != 200 or not body:
        return None, {
            "url": url,
            "source_name": source_name,
            "license": license_name,
            "status": "failed",
            "http_status": status,
            "error": err,
            "fetched_at": fetched_at,
        }
    parser = _DocHTMLParser()
    try:
        parser.feed(body)
    except Exception as exc:
        return None, {
            "url": url,
            "source_name": source_name,
            "license": license_name,
            "status": "failed",
            "http_status": status,
            "error": f"Parse error: {exc}",
            "fetched_at": fetched_at,
        }
    title = clean_text(" ".join(parser.title_parts)) or topic
    paragraphs = [p for p in parser.paragraphs if "cookie" not in p.lower()[:40]]
    summary_parts = []
    if parser.meta_description:
        summary_parts.append(parser.meta_description)
    for p in paragraphs[:3]:
        if p not in summary_parts:
            summary_parts.append(p)
    summary = clean_text(" ".join(summary_parts))[:900]
    if len(summary) < 60:
        return None, {
            "url": url,
            "source_name": source_name,
            "license": license_name,
            "status": "skipped_short",
            "http_status": status,
            "error": "Insufficient readable text",
            "fetched_at": fetched_at,
        }
    doc_id = "doc_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    entry = {
        "id": doc_id,
        "track": track,
        "topic": topic,
        "title": title[:140],
        "summary": summary,
        "headings": parser.headings[:8] or [topic],
        "url": url,
        "source_name": source_name,
        "license": license_name,
        "fetched_at": fetched_at,
    }
    manifest_row = {
        "url": url,
        "source_name": source_name,
        "license": license_name,
        "status": "ok",
        "http_status": status,
        "fetched_at": fetched_at,
    }
    return entry, manifest_row


def run_scraper(max_workers: int = 8) -> dict[str, Any]:
    """Run polite live web scraping + build cleaned verified_kb_v3.json."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache_conn = _init_cache(CACHE_DB)

    # Pre-warm cache hits from sqlite before threaded network calls
    cached_docs: dict[str, tuple[int, str]] = {}
    now = time.time()
    for row in cache_conn.execute("SELECT url, status, body, fetched_at FROM http_cache").fetchall():
        if (now - float(row[3])) < CACHE_TTL_SECONDS and int(row[1]) == 200 and row[2]:
            cached_docs[str(row[0])] = (int(row[1]), str(row[2]))

    scraped_entries: list[dict[str, Any]] = []
    manifest_rows: list[dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        wiki_futures = [
            pool.submit(_scrape_wikipedia_one, track, topic, slug)
            for track, topic, slug in WIKIPEDIA_TARGETS
        ]
        doc_futures = [
            pool.submit(_scrape_official_doc_one, track, topic, url, src, lic)
            for track, topic, url, src, lic in OFFICIAL_DOC_TARGETS
        ]
        for fut in concurrent.futures.as_completed(wiki_futures + doc_futures):
            entry, manifest_row = fut.result()
            manifest_rows.append(manifest_row)
            if entry is not None:
                scraped_entries.append(entry)

    # Sort deterministically for clean diffs/reproducibility
    scraped_entries.sort(key=lambda item: (item["track"], item["topic"], item["url"]))
    manifest_rows.sort(key=lambda item: (item["source_name"], item["url"]))

    # Save into SQLite cache metadata for ok records
    for row in manifest_rows:
        if row["status"] == "ok":
            cache_conn.execute(
                "INSERT OR REPLACE INTO http_cache (url, status, body, fetched_at) VALUES (?, ?, ?, ?)",
                (row["url"], int(row.get("http_status") or 200), "cached_ok", time.time()),
            )
    cache_conn.commit()
    cache_conn.close()

    with SCRAPED_JSONL.open("w", encoding="utf-8") as fh:
        for entry in scraped_entries:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # Build deeply researched Top 100 Skills unified KB + freshly scraped docs
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from hunar_lm.data.curricula import build_top100_roadmaps  # noqa: E402

    raw_roadmaps = build_top100_roadmaps(scraped_docs=scraped_entries)
    cleaned_roadmaps = [clean_kb_roadmap(rm, scraped_docs=scraped_entries) for rm in raw_roadmaps]

    kb_payload = {
        "version": "4.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "roadmap_count": len(cleaned_roadmaps),
        "scraped_web_doc_count": len(scraped_entries),
        "source_report": {
            "total_roadmaps": len(cleaned_roadmaps),
            "domains": sorted({r.get("category", "General") for r in raw_roadmaps}),
            "scraped_ok": sum(1 for r in manifest_rows if r["status"] == "ok"),
        },
        "roadmaps": cleaned_roadmaps,
    }
    VERIFIED_KB_JSON.write_text(json.dumps(kb_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    ok_count = sum(1 for r in manifest_rows if r["status"] == "ok")
    manifest_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_targets": len(manifest_rows),
        "ok_count": ok_count,
        "failed_or_skipped": len(manifest_rows) - ok_count,
        "roadmaps_cleaned": len(cleaned_roadmaps),
        "entries": manifest_rows,
    }
    MANIFEST_JSON.write_text(json.dumps(manifest_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "scraped_ok": ok_count,
        "scraped_total": len(manifest_rows),
        "roadmaps_cleaned": len(cleaned_roadmaps),
        "scraped_jsonl": str(SCRAPED_JSONL),
        "verified_kb": str(VERIFIED_KB_JSON),
        "manifest": str(MANIFEST_JSON),
    }


if __name__ == "__main__":
    summary = run_scraper()
    print(json.dumps(summary, indent=2))
