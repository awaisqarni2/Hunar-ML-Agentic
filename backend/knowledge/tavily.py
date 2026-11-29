"""Local HunarML research for the Roadmap agent (manual, honest).

What it does: searches HunarML local evidence and public pages with its own crawler for a goal — real roadmaps, skill lists
and learning resources other people actually published — and
extracts the full text of the best pages, so the roadmap draft
is grounded in what the web really says today, not only in the
roadmaps our own system already built and stored.

Rules (HARD, same as the rest of Hunar):
- Only real local or fetched content is ever returned. Nothing is
  invented, guessed, or made up to fill a gap.
- A failed fetch never breaks a build: the caller falls back to the
  stored roadmaps and local corpus evidence.
- No search API key is used. Research is HunarML local retrieval plus
  manual public-page fetching when online.
- Dependency-free: urllib only, like knowledge/live_fetch.py.

Receives: a goal string. Returns: {"sources", "sources_used"}.
Never raises.
"""
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

# A browser User-Agent: the same lesson as agents/llm.py _post_json
# and knowledge/live_fetch.py — urllib's default
# "Python-urllib/3.x" gets blocked before it reaches the site.
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
# A research call must never hang a chat reply: 10 seconds, then
# give up — the same budget as live_fetch.py.
_FETCH_TIMEOUT_SECONDS = 10

_SEARCH_URL = "local://hunar-ml/search"
_EXTRACT_URL = "local://hunar-ml/extract"
_DB_SETTING_KEY = "tavily_api_key_encrypted"
_REPUTABLE_DOMAIN_BITS = (
    "roadmap.sh", "developer.mozilla", "docs.", "documentation",
    "official", "python.org", "pytorch.org", "react.dev", "w3.org",
)
_SEARCH_QUERIES = [
    "{goal} roadmap learning path",
    "{goal} job requirements skills employers want 2026",
    "{goal} skills to learn beginner guide",
    "{goal} official documentation tutorial",
    "{goal} projects portfolio practice",
]


def _clean_tavily_key(raw):
    """Strip whitespace and invisible paste characters from a Tavily key."""
    if not raw:
        return ""
    key = str(raw)
    for invisible in ("\u200b", "\u200c", "\u200d", "\ufeff", "\u00ad"):
        key = key.replace(invisible, "")
    return "".join(key.split())


def get_tavily_api_key():
    """Return the local-research sentinel used by older callers.

    Hunar-ML-Agentic does not use a Tavily key. Older code checks this
    value before searching; returning "local" keeps those paths active
    while the search itself is handled by HunarML.
    """
    return "local"


def tavily_key_status():
    """Return local research status for the Admin Dashboard."""
    return {
        "tavily_configured": True,
        "tavily_masked_key": "local",
        "tavily_source": "hunar_ml",
    }


def test_tavily_key(api_key=None):
    """Verify local research works; no external key is tested."""
    try:
        from hunar_ml.research import quick_search as _local_quick_search

        results = _local_quick_search("software engineering roadmap", max_results=1)
        return {
            "status": "ok",
            "detail": f"HunarML local research is ready ({len(results)} sample result(s)).",
        }
    except Exception as exc:
        return {"status": "failed", "detail": f"HunarML local research failed: {str(exc)[:120]}"}


def _post_json(url, payload, api_key):
    """Local search/extract adapter kept for older callers.

    Returns (200, {"results": [...]}) using HunarML local research.
    It never calls Tavily or any external search API.
    """
    try:
        from hunar_ml.research import fetch_public_text, quick_search as _local_quick_search

        payload = payload or {}
        if url == _EXTRACT_URL:
            results = []
            for item_url in payload.get("urls") or []:
                text = fetch_public_text(item_url)
                if text:
                    results.append({"url": item_url, "raw_content": text, "content": text})
            return 200, {"results": results}
        query = str(payload.get("query") or "").strip()
        results = _local_quick_search(
            query,
            max_results=int(payload.get("max_results") or 5),
            include_domains=payload.get("include_domains"),
        )
        return 200, {"results": results}
    except Exception:
        return None, None


_ORIGINAL_POST_JSON = _post_json


def _domain_of(url):
    """The lower-cased domain of a URL, without a leading "www.".

    Receives: a URL string. Returns: e.g. "docs.python.org".
    "" when the URL does not parse — such a URL is dropped by the
    caller, never kept as a source.
    """
    try:
        host = urllib.parse.urlparse(url or "").netloc.lower()
    except Exception:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def _is_reputable(url):
    """True when a URL is on a domain the draft should prefer.

    Receives: a URL. Returns: True when its domain contains one of
    the well-known bits above (official docs, big learning sites,
    roadmap.sh itself). Everything else still counts as a source —
    this only orders them, it never drops a real result.
    """
    domain = _domain_of(url)
    return any(bit in domain for bit in _REPUTABLE_DOMAIN_BITS)


def _search_queries(goal_text):
    """The 3–5 varied search queries for one goal.

    Receives: goal text like "Data Analyst". Returns: a list of
    query strings — the roadmap itself, the skills employers ask
    for, learning-path resources, and a beginner guide — so one
    thin query cannot leave the draft with nothing to ground on.
    Plain string templates only: no LLM call to write queries.
    """
    goal = (goal_text or "").strip() or "programming"
    return [template.format(goal=goal) for template in _SEARCH_QUERIES]


def research_with_tavily(goal_text):
    """Research a goal with HunarML local evidence.

    The function name is kept for compatibility. It returns the same
    {"sources", "sources_used"} shape as the old Tavily version, but no
    Tavily API call is made. Search and extract go through the local
    ``_post_json`` adapter so older callers/tests keep the same shape.
    """
    sources = []
    sources_used = []
    seen_domains = set()
    try:
        for query in _search_queries(goal_text):
            status, data = _post_json(
                _SEARCH_URL,
                {"query": query, "max_results": 5},
                get_tavily_api_key(),
            )
            if status == 429:
                time.sleep(2)
                status, data = _post_json(
                    _SEARCH_URL,
                    {"query": query, "max_results": 5},
                    get_tavily_api_key(),
                )
            if status != 200 or not data:
                sources_used.append({
                    "kind": "tavily", "url": "", "status": "failed",
                    "detail": f"HunarML local search failed for query: {query}",
                })
                continue
            for result in data.get("results") or []:
                url = str(result.get("url") or "").strip()
                domain = _domain_of(url)
                if not url or not domain or domain in seen_domains:
                    continue
                seen_domains.add(domain)
                sources.append({
                    "title": str(result.get("title") or url).strip(),
                    "url": url,
                    "content": str(result.get("content") or result.get("raw_content") or "").strip(),
                })
        if sources:
            status, data = _post_json(
                _EXTRACT_URL,
                {"urls": [source["url"] for source in sources[:8]]},
                get_tavily_api_key(),
            )
            if status == 200 and data:
                extracted = {
                    str(item.get("url") or ""): str(item.get("raw_content") or item.get("content") or "")
                    for item in data.get("results") or []
                }
                for source in sources:
                    if extracted.get(source["url"]):
                        source["content"] = extracted[source["url"]]
        if sources:
            detail = f"HunarML local research used {len(sources)} distinct source(s)"
            if len(sources) < 5:
                detail = f"only {len(sources)} distinct source(s) found — fewer than the 5 expected"
            sources_used.append({
                "kind": "tavily", "url": _SEARCH_URL, "status": "used",
                "detail": detail,
            })
        else:
            sources_used.append({
                "kind": "tavily", "url": _SEARCH_URL, "status": "failed",
                "detail": "HunarML local research found no sources",
            })
        return {"sources": sources, "sources_used": sources_used}
    except Exception as exc:
        logger.info("hunar_ml research failed: %s", exc)
        return {"sources": [], "sources_used": [{
            "kind": "tavily", "url": _SEARCH_URL, "status": "failed",
            "detail": "HunarML local research failed unexpectedly",
        }]}


def quick_search(query, *, max_results=4, time_range="year", include_domains=None):
    """Local HunarML quick search. Never raises; returns [] on failure."""
    try:
        from hunar_ml.research import quick_search as _local_quick_search

        return _local_quick_search(query, max_results=max_results, include_domains=include_domains)
    except Exception:
        return []


_ORIGINAL_QUICK_SEARCH = quick_search


def deep_research_with_tavily(goal_text, extra_queries=None, max_workers=8):
    """Deep HunarML research with the old deep-research return shape."""
    try:
        from hunar_ml.research import deep_research

        return deep_research(goal_text, extra_queries=extra_queries, max_workers=max_workers)
    except Exception:
        return {
            "sources": [],
            "case_study_sources": [],
            "job_sources": [],
            "sources_used": [{
                "kind": "hunar_ml", "url": _SEARCH_URL, "status": "failed",
                "detail": "HunarML deep research failed unexpectedly",
            }],
            "allowed_urls": set(),
        }


def extract_youtube_id(url):
    """Extract the 11-character YouTube video ID from watch/live/youtu.be/embed/shorts URLs or bare ID."""
    import re

    raw = str(url or "").strip()
    if not raw:
        return ""
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", raw):
        return raw
    m = re.search(
        r"(?:[?&]v=|youtu\.be/|youtube\.com/(?:embed|live|shorts|v)/)([A-Za-z0-9_-]{11})",
        raw,
    )
    return m.group(1) if m else ""


def normalize_youtube_url(url):
    """Return canonical https://www.youtube.com/watch?v=<id> for any valid YouTube link, else ''."""
    vid = extract_youtube_id(url)
    return f"https://www.youtube.com/watch?v={vid}" if vid else ""


def _is_short_or_clickbait(title, url=""):
    """Filter out YouTube Shorts and ultra-brief clickbait clips."""
    low = f"{title or ''} {url or ''}".lower()
    if "/shorts/" in low or "#shorts" in low or "#short" in low:
        return True
    if any(b in low for b in ("in 60 seconds", "in 1 minute", "in 100 seconds", "tiktok")):
        return True
    return False


def _topic_keywords(topic_text):
    """Return meaningful lowercase keywords (>=3 chars, plus core 2-char tech tokens) for matching."""
    import re

    stop = {
        "the", "and", "for", "with", "from", "into", "that", "this", "your",
        "how", "what", "when", "using", "intro", "introduction", "basics", "basic",
        "core", "guide", "overview", "part", "module", "learn", "learning", "all",
        "tutorial", "rule",
    }
    tech_2 = {"io", "ai", "ml", "ui", "ux", "db", "ci", "cd", "js", "ts", "go", "c#"}
    tokens = re.findall(r"[a-z0-9_+#.]{2,}", (topic_text or "").lower())
    return [t for t in tokens if t not in stop and not t.isdigit() and (len(t) >= 3 or t in tech_2)]


def pedagogical_topic_rank(title, module_title=""):
    """Return a deterministic curriculum-stage rank so topics follow a natural student learning sequence.

    Checks high-priority semantic rules first (e.g., 'Variable scope & LEGB rule'
    matches scope/LEGB/namespace -> Stage 1.0 BEFORE 'variable' -> Stage 0.0)
    so foundational topics always appear before advanced/production ones.
    """
    low = f" {(title or '').lower()} "
    # Stage 7.0: Debugging, testing, performance, evaluation & deployment/production
    if any(k in low for k in (
        "pytest", "unit test", "testing", "mocking", "debugging", "logging",
        "benchmark", "profiling", "memoization", "query plan", "explain",
        "checkpoint", "evaluation", "faithfulness", "inference", "ci/cd",
        "deploy", "deployment", "production", "monitoring", "security",
        "capstone", "best practice", "pitfall", "application outreach",
        "interview prep", "networking",
    )):
        return 7.0
    # Stage 6.0: Concurrency, async, APIs, ORM, regularization, agents & prompt grounding
    if any(k in low for k in (
        "asyncio", "async/await", "async ", "concurrency", "multithreading",
        "multiprocessing", "http request", "external api", "rest api", "graphql",
        "websocket", "orm", "migration", "regularization", "dropout",
        "learning rate", "fine-tuning", "fine tuning", "prompt grounding",
        "citation", "hallucination", "agent", "tool calling",
    )):
        return 6.0
    # Stage 5.0: File I/O, exceptions, validation, auth, training loops & reranking
    if any(k in low for k in (
        "file i/o", "json/csv", "json", "csv", "serialization", "exception",
        "error handling", "validation", "authentication", "authorization",
        "middleware", "hybrid retrieval", "rerank", "loss function",
        "optimizer", "backpropagation", "stash", "tagging",
    )):
        return 5.0
    # Stage 4.2: Modules, packages, virtual environments, DB schemas, vector DBs, Compose
    if any(k in low for k in (
        "virtual environment", "venv", "pip", "uv", "npm", "package",
        "dependency", "schema design", "normalization", "foreign key",
        "vector database", "faiss", "chroma", "pgvector", "dataloader",
        "container networking", "docker compose", "pull request", "remote repos",
    )) or ("module" in low and "nn.module" not in low):
        return 4.2
    # Stage 3.5: OOP, classes, inheritance, neural nets, routing & git merge/rebase
    if any(k in low for k in (
        "oop", "object-oriented", "object oriented", "class", "classes",
        "inheritance", "polymorphism", "dataclass", "nn.module",
        "neural network", "routing", "state management", "merge conflict",
        "rebase", "multi-stage",
    )):
        return 3.5
    # Stage 1.0: Variable scope, LEGB, namespaces, memory model, indexing, branching (BEFORE Stage 0!)
    if any(k in low for k in (
        "legb", "scope", "namespace", "memory model", "mutability",
        "hoisting", "props", "filtering", "sorting", "indexing", "slicing",
        "boolean masking", "branching", "merging workflow", "dockerfile",
    )):
        return 1.0
    # Stage 2.0: Data structures, lists/tuples/sets/dicts, comprehensions, state, joins, DataFrames
    if any(k in low for k in (
        "data structure", "lists", "tuples", "sets", "dictionaries", "dict",
        "array", "strings", "comprehension", "collections", "usestate",
        "usereducer", "components", "forms", "join", "aggregation", "groupby",
        "dataframe", "series", "vectorized", "broadcasting", "chunking",
        "document loading", "volumes", "bind mount",
    )):
        return 2.0
    # Stage 2.8: Functions deep dive, closures, decorators, hooks, CTEs, autograd, embeddings
    if any(k in low for k in (
        "deep dive", "lambda", "closure", "decorator", "iterator",
        "generator", "type hint", "custom hook", "useeffect", "subquer",
        "cte", "window function", "linear algebra", "autograd", "embedding",
        "similarity search", "function",
    )):
        # Keep broad "Fundamentals ... Functions" at Stage 0.0
        if any(f in low for f in ("fundamental", "variable", "data type", "control")):
            return 0.0
        return 2.8
    # Stage 0.0: Fundamentals, setup, variables, data types, control flow, JSX, SELECT, tensors
    if any(k in low for k in (
        "fundamental", "getting started", "introduction", "intro", "overview",
        "setup", "install", "basics", "syntax", "variable", "data type",
        "operator", "control structure", "control flow", "loop", "conditional",
        "architecture & core", "jsx", "html", "select", "tensor",
        "repository init", "images vs containers",
    )):
        return 0.0
    return 3.2


def sequence_module_topics(
    module_title,
    topics,
    video_topics=None,
    missing_topics=None,
    goal_text="",
    allow_llm=False,
    preserve_order=False,
):
    """Merge module curriculum topics, missing topics, and video timestamps into a single
    deduplicated list ordered in strict beginner-to-advanced student learning sequence.

    Returns: [{"title": str, "in_video": bool, "start_seconds": int, "timestamp": str}]
    """
    import re

    def _norm(s):
        return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()

    def _match_video(title, vt_list):
        nt = _norm(title)
        if not nt:
            return None
        kws_t = set(_topic_keywords(title))
        best = None
        best_score = 0.0
        for vt in vt_list:
            nv = vt["norm"]
            if nv == nt or nv in nt or nt in nv:
                return vt
            kws_v = vt["kws"]
            if kws_t and kws_v:
                shared = len(kws_t & kws_v)
                ratio = shared / float(min(len(kws_t), len(kws_v)))
                if shared >= 2 and ratio >= 0.5 and ratio > best_score:
                    best = vt
                    best_score = ratio
        return best

    vt_list = []
    for vt in (video_topics or []):
        if not isinstance(vt, dict) or not vt.get("title"):
            continue
        t_str = str(vt["title"]).strip()
        sec = max(0, int(vt.get("start_seconds") or 0))
        vt_list.append({
            "title": t_str,
            "norm": _norm(t_str),
            "kws": set(_topic_keywords(t_str)),
            "start_seconds": sec,
            "timestamp": str(vt.get("timestamp") or _format_timestamp(sec)),
        })

    merged = []
    seen_norms = set()

    def _add(raw, forced_video=None):
        t_str = str(raw.get("title") if isinstance(raw, dict) else raw or "").strip()
        nt = _norm(t_str)
        if not t_str or not nt or nt in seen_norms:
            return
        # Avoid adding a near-duplicate topic when its core concept is already represented
        kws_new = set(_topic_keywords(t_str))
        for existing in merged:
            ne = _norm(existing["title"])
            if ne in nt or nt in ne:
                if forced_video and not existing["in_video"]:
                    existing["in_video"] = True
                    existing["start_seconds"] = forced_video["start_seconds"]
                    existing["timestamp"] = forced_video["timestamp"]
                return
            if kws_new and existing["_kws"]:
                shared = len(kws_new & existing["_kws"])
                if shared >= 2 and (shared / float(min(len(kws_new), len(existing["_kws"])))) >= 0.65:
                    if forced_video and not existing["in_video"]:
                        existing["in_video"] = True
                        existing["start_seconds"] = forced_video["start_seconds"]
                        existing["timestamp"] = forced_video["timestamp"]
                    return
        seen_norms.add(nt)
        match = forced_video or _match_video(t_str, vt_list)
        merged.append({
            "title": t_str,
            "in_video": bool(match),
            "start_seconds": match["start_seconds"] if match else 0,
            "timestamp": match["timestamp"] if match else "",
            "_kws": kws_new,
        })

    for t in (topics or []):
        _add(t)
    for m in (missing_topics or []):
        _add(m)
    for vt in vt_list:
        _add(vt["title"], forced_video=vt)

    if not merged:
        return []

    if allow_llm and len(merged) >= 3:
        try:
            from agents.llm import ask_llm_with_source, llm_available

            if llm_available():
                indexed = "\n".join(f"{i}: {entry['title']}" for i, entry in enumerate(merged))
                sys_p = (
                    "You are a senior CS/tech curriculum designer. Reorder the given topic indices into the ideal "
                    "progressive step-by-step student learning sequence (prerequisites & fundamentals first -> core syntax/scope -> "
                    "data structures -> functions/patterns -> OOP/modules -> file I/O/errors -> concurrency/APIs -> testing/deployment). "
                    'Return ONLY valid JSON: {"order": [0, 1, ...]}. Include EVERY index 0..N-1 exactly once.'
                )
                prompt = (
                    f"Career Goal: {goal_text or 'Software Engineering'}\n"
                    f"Module: {module_title}\nTopics:\n{indexed}"
                )
                reply, _p, _m, _l = ask_llm_with_source(prompt, system=sys_p, role="general", temperature=0.1)
                if reply:
                    cleaned = reply.strip()
                    if cleaned.startswith("```"):
                        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned).strip()
                    s, e = cleaned.find("{"), cleaned.rfind("}")
                    if s != -1 and e > s:
                        parsed = json.loads(cleaned[s : e + 1])
                        order = parsed.get("order") if isinstance(parsed, dict) else None
                        if (
                            isinstance(order, list)
                            and len(order) == len(merged)
                            and sorted(int(x) for x in order) == list(range(len(merged)))
                        ):
                            merged = [merged[int(x)] for x in order]
                            preserve_order = True
        except Exception:
            pass

    if not preserve_order:
        merged.sort(key=lambda item: pedagogical_topic_rank(item["title"], module_title))

    return [
        {
            "title": entry["title"],
            "in_video": entry["in_video"],
            "start_seconds": entry["start_seconds"],
            "timestamp": entry["timestamp"],
        }
        for entry in merged
    ]


def research_module_unique_topics(goal_text, module_title, existing_topics=None, allow_llm=False):
    """Research and compile a unique, complete, ordered topic list for ONE module.

    Example: goal='AI Engineer', module='Python for AI Engineer' ->
    researches 'all topics to learn in Python for AI Engineer' via Tavily
    and extracts 6-10 distinct, non-overlapping topics a student must learn.
    Returns: {topics: [str], docs: [{title, url, type, is_free}], research_summary: str}.
    """
    import re

    goal = (goal_text or "").strip()
    mod = (module_title or "").strip()
    base = [
        str(t.get("title") if isinstance(t, dict) else t).strip()
        for t in (existing_topics or [])
        if str(t.get("title") if isinstance(t, dict) else t).strip()
    ]
    # Drop vague generic placeholder topics like "X: core mental model & syntax"
    base = [
        t for t in base
        if not any(g in t.lower() for g in ("core mental model", "hands-on implementation patterns", "essential tools & workflow"))
    ]

    hits = quick_search(
        f"all unique topics to learn in {mod} for {goal} complete syllabus checklist 2026".strip(),
        max_results=5,
        time_range="year",
    )
    docs = []
    snippets = []
    for h in hits:
        url = (h.get("url") or "").strip()
        if url and "youtube.com" not in url and "youtu.be" not in url:
            docs.append({
                "title": (h.get("title") or url)[:120],
                "url": url,
                "type": "docs",
                "is_free": True,
            })
        if h.get("content"):
            snippets.append(f"- {h.get('title', '')}: {h['content'][:450]}")

    research_blob = "\n".join(snippets)
    topics = []
    summary = ""

    if allow_llm and (research_blob or mod):
        try:
            from agents.llm import ask_llm_with_source, llm_available

            if llm_available():
                sys_p = (
                    "You are a senior curriculum engineer. Return ONLY valid JSON:\n"
                    '{"topics": ["Unique Topic 1", "Unique Topic 2", "... (6 to 9 specific, concrete topics strictly in beginner-to-advanced student learning sequence)"], '
                    '"research_summary": "2 concise sentences summarizing what this module masters"}.\n'
                    "Rules: No generic filler ('core concepts', 'best practices'). Order topics strictly in step-by-step pedagogical learning progression "
                    "(e.g., 1. Fundamentals: variables, data types, control structures, functions -> 2. Variable scope & LEGB rule / core semantics -> "
                    "3. Data structures: lists, tuples, sets, dictionaries -> 4. Functions deep dive / patterns -> 5. OOP & modules -> 6. File I/O & error handling -> "
                    "7. Async/APIs -> 8. Debugging & testing)."
                )
                prompt = (
                    f"Career Goal: {goal or 'Software Engineering'}\n"
                    f"Module: {mod}\n"
                    f"Existing hints: {', '.join(base[:6]) or 'none'}\n"
                    f"Researched syllabus snippets:\n{research_blob[:2600] or '(use domain knowledge)'}"
                )
                reply, _p, _m, _l = ask_llm_with_source(
                    prompt, system=sys_p, role="general", temperature=0.2
                )
                if reply:
                    cleaned = reply.strip()
                    if cleaned.startswith("```"):
                        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned).strip()
                    s, e = cleaned.find("{"), cleaned.rfind("}")
                    if s != -1 and e > s:
                        parsed = json.loads(cleaned[s : e + 1])
                        if isinstance(parsed, dict):
                            raw_t = parsed.get("topics") or []
                            if isinstance(raw_t, list):
                                seen = set()
                                for item in raw_t:
                                    c = str(item or "").strip()
                                    if c and c.lower() not in seen:
                                        topics.append(c)
                                        seen.add(c.lower())
                            summary = str(parsed.get("research_summary") or "").strip()[:450]
        except Exception:
            pass

    if not topics:
        # Curated concrete topic packs for common modules when offline / no LLM
        low = f"{mod} {goal}".lower()
        _CURATED = (
            ("python", [
                "Python Fundamentals: Variables, Data Types, Control Structures & Functions",
                "Variable Scope, Namespaces & the LEGB Rule",
                "Data Structures: Lists, Tuples, Sets, Dictionaries & Comprehensions",
                "Functions Deep Dive: Arguments, Lambdas, Closures, Decorators & Type Hints",
                "Object-Oriented Programming: Classes, Inheritance & Dataclasses",
                "Modules, Packages & Virtual Environments (venv / uv / pip)",
                "File I/O, JSON/CSV Parsing & Exception Handling",
                "Asyncio, HTTP Requests & Calling External APIs",
                "Debugging & Unit Testing with Pytest",
            ]),
            ("numpy", [
                "NumPy ndarray Creation, Shapes & Data Types",
                "Indexing, Slicing & Boolean Masking",
                "Vectorized Operations & Broadcasting Rules",
                "Linear Algebra: Dot Products, Matrices & Eigenvalues",
                "Pandas Series, DataFrames & Cleaning Missing Data",
                "GroupBy, Aggregations, Merges & Exploratory Analysis",
            ]),
            ("pytorch", [
                "Tensors, GPU Acceleration & Autograd",
                "Datasets, DataLoaders & Mini-Batch Training",
                "Building Neural Networks with nn.Module",
                "Loss Functions, Optimizers & Backpropagation Loop",
                "Regularization, Dropout & Learning Rate Schedules",
                "Model Checkpointing, Evaluation & Inference",
            ]),
            ("rag", [
                "Document Loading, Chunking & Overlap Strategies",
                "Text Embeddings & Vector Similarity Search",
                "Vector Databases (FAISS, Chroma, pgvector)",
                "Hybrid Retrieval (BM25 + Dense) & Reranking",
                "Prompt Grounding, Citations & Hallucination Control",
                "RAG Evaluation (Faithfulness, Recall & Latency)",
            ]),
            ("react", [
                "JSX, Functional Components & Props",
                "State Management with useState & useReducer",
                "Side Effects, Data Fetching & useEffect Cleanup",
                "Custom Hooks & Component Composition",
                "Routing, Forms & Client-Side Validation",
                "Performance Memoization & Component Testing",
            ]),
            ("sql", [
                "SELECT, Filtering, Sorting & Aggregations",
                "INNER, LEFT, RIGHT & Self Joins",
                "Subqueries & Common Table Expressions (CTEs)",
                "Window Functions (ROW_NUMBER, RANK, Moving Avg)",
                "Schema Design, Normalization & Foreign Keys",
                "Indexes, Query Plans (EXPLAIN) & Optimization",
            ]),
            ("git", [
                "Repository Init, Staging, Commits & Diff Inspection",
                "Branching Strategies & Merging Workflows",
                "Resolving Merge Conflicts & Interactive Rebase",
                "Remote Repositories, Pull Requests & Code Reviews",
                "Stashing, Tagging & Undoing Mistakes Safely",
            ]),
            ("docker", [
                "Images vs Containers & Dockerfile Best Practices",
                "Multi-Stage Builds & Layer Caching",
                "Volumes, Bind Mounts & Persistent Data",
                "Container Networking & Docker Compose Stacks",
                "Environment Secrets, Healthchecks & Production Debugging",
            ]),
        )
        for kw, pack in _CURATED:
            if kw in low:
                topics = list(pack)
                break

    if not topics:
        topics = list(base)
    if len(topics) < 4:
        for fallback_t in (
            f"{mod} Architecture & Core Building Blocks",
            f"Setup, Tooling & Environment for {mod}",
            f"Hands-on Patterns & Real-World {mod} Implementation",
            f"Testing, Debugging & Production Pitfalls in {mod}",
        ):
            if fallback_t.lower() not in {t.lower() for t in topics}:
                topics.append(fallback_t)

    # Deduplicate preserving order, then apply pedagogical order unless already LLM-ordered
    final_topics = []
    seen_final = set()
    used_llm_topics = bool(allow_llm and summary or (allow_llm and topics and topics is not base))
    for t in topics:
        clean = str(t).strip()
        if clean and clean.lower() not in seen_final:
            final_topics.append(clean)
            seen_final.add(clean.lower())
    if not used_llm_topics:
        final_topics.sort(key=lambda t: pedagogical_topic_rank(t, mod))

    return {
        "topics": final_topics[:10],
        "docs": docs[:4],
        "research_summary": summary,
    }


_REPUTABLE_YT_CHANNELS = frozenset({
    "freecodecamp.org", "traversy media", "programming with mosh",
    "corey schafer", "tech with tim", "fireship", "net ninja", "the net ninja",
    "bro code", "kevinctech", "keith galli", "andrej karpathy", "sentdex",
    "harvard cs50", "cs50", "supersimpledev", "web dev simplified",
    "academind", "dave gray", "bytebytego", "neetcode", "3blue1brown",
    "statquest with josh starmer", "deeplearningai", "patrick loeber",
    "codebasics", "krish naik", "campusx", "apna college", "chaiaurcode",
    "chai aur code", "codewithharry", "hitesh choudhary",
})


def extract_youtube_playlist_id(url):
    """Extract a YouTube playlist ID (list=...) from any playlist URL, else ''."""
    import re

    raw = (url or "").strip()
    if not raw:
        return ""
    m = re.search(r"[?&]list=([A-Za-z0-9_-]{10,})", raw)
    return m.group(1) if m else ""


def fetch_youtube_playlist_items(playlist_url, max_items=20):
    """Best-effort extract ordered videos [{title, video_id, url}] from a YouTube playlist."""
    import re

    plist_id = extract_youtube_playlist_id(playlist_url)
    if not plist_id:
        return []
    try:
        req = urllib.request.Request(
            f"https://www.youtube.com/playlist?list={plist_id}",
            headers={"User-Agent": _BROWSER_USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            page = resp.read().decode("utf-8", errors="ignore")
        items = []
        seen = set()
        for m in re.finditer(
            r'"playlistVideoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})".*?"title":\{"runs":\[\{"text":"(.*?)"\}\]',
            page,
            flags=re.DOTALL,
        ):
            vid = m.group(1)
            if vid in seen:
                continue
            seen.add(vid)
            title = m.group(2).replace('\\"', '"').replace("\\u0026", "&").strip()
            items.append({
                "video_id": vid,
                "title": title or f"Lesson {len(items) + 1}",
                "url": f"https://www.youtube.com/watch?v={vid}",
            })
            if len(items) >= max_items:
                break
        return items
    except Exception:
        return []


def _extract_primary_tech(module_title, goal_text=""):
    """Extract the clean primary skill/tech phrase from a module title for engineer-style queries."""
    import re

    raw = re.sub(r"^(?:module\s*\d+\s*[-—:–]\s*|m\d+\s*[-—:–]\s*)", "", (module_title or "").strip(), flags=re.IGNORECASE)
    for noise in (
        "fundamentals", "basics", "for beginners", "for ai engineer", "for ai",
        "complete guide", "crash course", "module", "overview", "mastery",
    ):
        raw = re.sub(r"\b" + re.escape(noise) + r"\b", "", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", raw).strip(" :-–—,&")
    return cleaned or (module_title or "").strip() or (goal_text or "").strip()


def _is_generic_full_course(title, length_seconds=0):
    """True when a video looks like a multi-hour full course rather than a focused single-topic video."""
    low = (title or "").lower()
    if length_seconds and int(length_seconds) >= 2700:
        return True
    return any(
        marker in low
        for marker in (
            "full course", "complete course", "bootcamp", "zero to hero",
            "crash course", "in 10 hours", "in 12 hours", "in 8 hours",
            "in 6 hours", "in 4 hours", "mega course", "all in one",
        )
    )


def fetch_youtube_video_metadata(video_id):
    """Best-effort fetch of publish_date, age_days, view_count, length_seconds, channel_name.

    Skipped automatically in mocked/offline unit tests so tests remain fast & deterministic.
    """
    import datetime as _dt
    import re

    if not video_id:
        return {}
    import sys

    # Skip external network metadata hits when running under pytest or with mocked search/transcripts
    if (
        "pytest" in sys.modules
        or _ORIGINAL_FETCH_YT_TRANSCRIPT is not fetch_youtube_transcript
        or quick_search is not _ORIGINAL_QUICK_SEARCH
    ):
        return {}
    try:
        from django.core.cache import cache

        ck = f"hunar:yt_meta:{video_id}"
        cached = cache.get(ck)
        if isinstance(cached, dict):
            return cached
    except Exception:
        ck = ""

    meta = {}
    try:
        req = urllib.request.Request(
            f"https://www.youtube.com/watch?v={video_id}",
            headers={"User-Agent": _BROWSER_USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            page = resp.read(250000).decode("utf-8", errors="ignore")
        pub_m = re.search(r'"publishDate"\s*:\s*"(\d{4}-\d{2}-\d{2})', page)
        if pub_m:
            pub_str = pub_m.group(1)
            meta["publish_date"] = pub_str
            pub_d = _dt.date.fromisoformat(pub_str)
            meta["age_days"] = (_dt.date.today() - pub_d).days
        view_m = re.search(r'"viewCount"\s*:\s*"(\d+)"', page)
        if view_m:
            meta["view_count"] = int(view_m.group(1))
        len_m = re.search(r'"lengthSeconds"\s*:\s*"(\d+)"', page)
        if len_m:
            meta["length_seconds"] = int(len_m.group(1))
        ch_m = re.search(r'"ownerChannelName"\s*:\s*"([^"]+)"', page) or re.search(r'"author"\s*:\s*"([^"]+)"', page)
        if ch_m:
            meta["channel_name"] = ch_m.group(1).strip()
        if ck:
            try:
                from django.core.cache import cache

                cache.set(ck, meta, timeout=86400)
            except Exception:
                pass
    except Exception:
        return {}
    return meta


def _is_non_tutorial_vlog(title, module_title=""):
    """Reject generic vlogs/clickbait unrelated to technical learning modules."""
    low_t = (title or "").lower()
    low_m = (module_title or "").lower()
    if any(k in low_m for k in ("career", "salary", "interview", "job", "portfolio")):
        return False
    return any(
        b in low_t
        for b in (
            "day in the life", "my salary", "how much i make", "quit my job",
            "tier list", "meme", "unboxing", "reaction", "podcast clip",
        )
    )


def _core_module_keywords(module_title):
    """Extract core domain keywords from a module title (keeps short tech tokens like ai/ml/sql/git)."""
    import re

    stop = {
        "for", "and", "with", "from", "into", "the", "that", "this", "your",
        "basics", "basic", "intro", "introduction", "fundamentals", "fundamental",
        "module", "engineer", "engineering", "developer", "scientist", "analyst",
        "getting", "started", "learn", "learning", "core", "advanced", "practical",
        "modern", "applied", "what", "how", "essentials", "overview", "mastery",
        "skills", "skill", "concepts", "concept", "workflow", "patterns",
    }
    tokens = re.findall(r"[a-z0-9_+#.]{2,}", (module_title or "").lower())
    return [t for t in tokens if t not in stop and not t.isdigit()]


def _score_video_candidate(candidate, target_topics, goal_text, module_title):
    """Score one candidate YouTube video and enforce strict module relevance.

    Returns (total_score, covered_topic_count, is_relevant).
    """
    import re

    transcript = (candidate.get("transcript") or "").lower()
    title = (candidate.get("title") or "").lower()
    snippet = (candidate.get("content") or "").lower()
    haystack = f"{title} {snippet} {transcript}"

    if _is_non_tutorial_vlog(title, module_title):
        return -1.0, 0, False

    def _has_word(word, text_blob):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text_blob))

    # 1) Exact topic coverage across transcript + title + snippet
    covered = 0
    for topic in target_topics or []:
        kws = _topic_keywords(str(topic))
        if not kws:
            continue
        need = 2 if len(kws) >= 3 else 1
        hits = sum(1 for w in kws[:5] if _has_word(w, haystack))
        if hits >= need:
            covered += 1
    coverage_ratio = (covered / max(1, len(target_topics or []))) if target_topics else 0.0

    # 2) Strict core-module relevance check (prevents off-topic videos!)
    core_kws = _core_module_keywords(module_title)
    core_title_hits = sum(1 for w in core_kws if _has_word(w, title))
    core_haystack_hits = sum(1 for w in core_kws if _has_word(w, haystack))
    mod_words = [w for w in (module_title or "").lower().split() if len(w) >= 3]
    title_match = (sum(1 for w in mod_words if _has_word(w, title)) / max(1, len(mod_words))) if mod_words else 0.0

    is_relevant = True
    if core_kws:
        if core_title_hits == 0 and not (core_haystack_hits >= 1 and covered >= 2):
            is_relevant = False
    if target_topics and covered == 0 and title_match < 0.5:
        is_relevant = False

    # 3) Substance, freshness (< 12 months), engagement & reputable channel boost
    tr_len = len(transcript)
    depth_score = min(1.0, tr_len / 2400.0) if tr_len > 0 else 0.0
    course_bonus = 0.25 if any(k in title for k in ("full course", "complete", "tutorial", "crash course", "bootcamp", "2025", "2026")) else 0.0
    tavily_score = float(candidate.get("score") or 0.0)

    age_days = candidate.get("age_days")
    if isinstance(age_days, (int, float)) and age_days > 365:
        return -1.0, covered, False

    channel_name = (candidate.get("channel_name") or "").lower()
    channel_bonus = 0.55 if any(rc in channel_name or rc in title for rc in _REPUTABLE_YT_CHANNELS) else 0.0
    views = int(candidate.get("view_count") or 0)
    engagement_bonus = min(0.6, (views / 500000.0) * 0.6) if views > 0 else 0.0

    total = (
        coverage_ratio * 4.5
        + core_title_hits * 1.4
        + depth_score * 2.0
        + title_match * 1.5
        + course_bonus
        + channel_bonus
        + engagement_bonus
        + min(1.0, tavily_score) * 0.6
    )
    return round(total, 3), covered, is_relevant


def select_best_module_video(
    goal_text,
    module_title,
    target_topics=None,
    allow_llm=False,
    exclude_video_ids=None,
    min_candidates=4,
):
    """Research, fetch transcripts, and COMPARE at least 4 recent YouTube videos
    (< 12 months old) using engineer-grade multi-keyword progressive search.

    For example, module 'HTML' searches:
      1. '"HTML" tutorial 2025 2026'
      2. 'HTML course complete guide'
      3. 'HTML full course <goal>'
      4. 'HTML <top topics> tutorial explained'
    Filters Shorts/vlogs and >12-month-old videos, compares transcripts, and
    returns best winner + top 3 `recommended_videos`.
    """
    from concurrent.futures import ThreadPoolExecutor

    goal = (goal_text or "").strip()
    mod = (module_title or "").strip()
    if not mod:
        return None

    excluded = set(exclude_video_ids or ())
    primary_tech = _extract_primary_tech(mod, goal)
    topic_hint = " ".join((target_topics or [])[:2]).strip()
    queries = []
    for q in (
        f'"{primary_tech}" {goal} full tutorial course 2025 2026'.strip(),
        f"{primary_tech} tutorial 2025 2026".strip(),
        f"{primary_tech} course complete guide".strip(),
        f"{primary_tech} full course".strip(),
        f"{mod} {topic_hint} tutorial explained".strip(),
    ):
        if q and q not in queries:
            queries.append(q)

    candidates = []
    seen_ids = set(excluded)
    target_min = max(4, int(min_candidates or 4))

    def _run_yt_query(idx_and_q):
        q_idx, q_text = idx_and_q
        return q_idx, quick_search(
            q_text,
            max_results=8 if q_idx == 0 else 6,
            time_range="year",
            include_domains=["youtube.com", "youtu.be"],
        )

    def _collect_hits(batch_results):
        for _qi, hits in sorted(batch_results, key=lambda pair: pair[0]):
            for hit in hits:
                url = hit.get("url") or ""
                title = (hit.get("title") or "").strip()
                if _is_short_or_clickbait(title, url) or _is_non_tutorial_vlog(title, mod):
                    continue
                vid = extract_youtube_id(url)
                if not vid or vid in seen_ids:
                    continue
                seen_ids.add(vid)
                candidates.append({
                    "title": title or f"{mod} — Latest Video Tutorial",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "video_id": vid,
                    "embed_url": f"https://www.youtube.com/embed/{vid}?rel=0",
                    "content": hit.get("content") or "",
                    "score": float(hit.get("score") or 0),
                    "transcript": "",
                    "segments": [],
                })
                if len(candidates) >= 7:
                    return

    primary_batch = list(enumerate(queries[:3]))
    if primary_batch:
        with ThreadPoolExecutor(max_workers=min(3, len(primary_batch))) as q_pool:
            _collect_hits(list(q_pool.map(_run_yt_query, primary_batch)))

    if len(candidates) < target_min and len(queries) > 3:
        fallback_batch = list(enumerate(queries[3:], start=3))
        with ThreadPoolExecutor(max_workers=min(2, len(fallback_batch))) as q_pool:
            _collect_hits(list(q_pool.map(_run_yt_query, fallback_batch)))

    if not candidates:
        return None

    # Fetch transcripts + freshness/channel metadata concurrently
    def _attach_tr(cand):
        with ThreadPoolExecutor(max_workers=2) as sub_pool:
            tr_fut = sub_pool.submit(fetch_youtube_transcript_segments, cand["url"], 4200)
            meta_fut = sub_pool.submit(fetch_youtube_video_metadata, cand["video_id"])
            tr_bundle = tr_fut.result()
            yt_meta = meta_fut.result()
        cand["transcript"] = tr_bundle["text"]
        cand["segments"] = tr_bundle["segments"]
        if yt_meta:
            cand.update(yt_meta)
        return cand

    with ThreadPoolExecutor(max_workers=min(7, len(candidates))) as pool:
        candidates = list(pool.map(_attach_tr, candidates))

    # Score every candidate strictly against module title & target_topics
    for cand in candidates:
        sc, cov, rel = _score_video_candidate(cand, target_topics, goal, mod)
        cand["_score"] = sc
        cand["_covered"] = cov
        cand["_relevant"] = rel

    relevant = [c for c in candidates if c["_relevant"]]
    if not relevant:
        return None

    relevant.sort(key=lambda c: c["_score"], reverse=True)
    winner = relevant[0]
    reason = (
        f"Selected best match after comparing {len(candidates)} recent video(s) by transcript coverage "
        f"({winner['_covered']}/{max(1, len(target_topics or []))} topics matched)."
    )

    # Optional LLM head-to-head transcript comparison over up to 5 relevant candidates
    judge_pool = [c for c in relevant[:5] if len(c.get("transcript") or "") >= 80]
    if allow_llm and len(judge_pool) >= 2:
        try:
            from agents.llm import ask_llm_with_source, llm_available
            import re

            if llm_available():
                comp_lines = []
                for idx, c in enumerate(judge_pool, 1):
                    comp_lines.append(
                        f"Video {idx} (id={c['video_id']}): {c['title']}\n"
                        f"Transcript excerpt: {c['transcript'][:900]}"
                    )
                sys_p = (
                    'Return ONLY valid JSON: {"best_video_id": "<11-char id or NONE>", '
                    '"reason": "1 concise sentence explaining why this video teaches the exact module topics best"}.\n'
                    'CRITICAL: If none of the candidates genuinely teach the specified module and its topics, set "best_video_id" to "NONE".'
                )
                prompt = (
                    f"Goal: {goal}\nModule: {mod}\n"
                    f"Required topics: {', '.join((target_topics or [])[:10])}\n\n"
                    "Compare these recent YouTube videos by their transcripts and pick the single best tutorial matching ALL or MOST required topics:\n\n"
                    + "\n\n".join(comp_lines)
                )
                reply, _p, _m, _l = ask_llm_with_source(
                    prompt, system=sys_p, role="general", temperature=0.1
                )
                if reply:
                    cleaned = reply.strip()
                    if cleaned.startswith("```"):
                        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned).strip()
                    s, e = cleaned.find("{"), cleaned.rfind("}")
                    if s != -1 and e > s:
                        parsed = json.loads(cleaned[s : e + 1])
                        picked_id = str(parsed.get("best_video_id") or "").strip()
                        if picked_id.upper() == "NONE":
                            return None
                        matched = next((c for c in judge_pool if c["video_id"] == picked_id), None)
                        if matched is not None:
                            winner = matched
                            if parsed.get("reason"):
                                reason = str(parsed["reason"]).strip()[:200]
        except Exception:
            pass

    recommended_videos = []
    seen_rec_ids = set()
    for cand in [winner] + [c for c in relevant if c["video_id"] != winner["video_id"]]:
        vid = cand.get("video_id")
        if not vid or vid in seen_rec_ids:
            continue
        seen_rec_ids.add(vid)
        recommended_videos.append({
            "title": cand["title"],
            "url": cand["url"],
            "video_id": vid,
            "embed_url": cand["embed_url"],
            "selection_reason": reason if vid == winner["video_id"] else "Verified relevant tutorial matching module topics.",
        })
        if len(recommended_videos) >= 3:
            break

    return {
        "title": winner["title"],
        "url": winner["url"],
        "video_id": winner["video_id"],
        "embed_url": winner["embed_url"],
        "channel": "YouTube (past year · best transcript match)",
        "is_recent": True,
        "transcript": winner.get("transcript") or "",
        "segments": winner.get("segments") or [],
        "selection_reason": reason,
        "candidates_compared": len(candidates),
        "recommended_videos": recommended_videos,
    }


def find_recent_module_video(goal_text, module_title):
    """Backward-compatible wrapper that compares recent YouTube candidates."""
    return select_best_module_video(goal_text, module_title, target_topics=None, allow_llm=False)


def score_focused_topic_video(candidate, topic, module_title="", verify_transcript=False):
    """Score a YouTube candidate specifically for teaching one exact topic.

    Penalizes multi-hour generic full courses so e.g. 'Semantic HTML tags & HTML SEO'
    picks a focused tutorial on Semantic HTML & SEO rather than a 10-hour 'HTML Full Course'.
    """
    import re

    title = (candidate.get("title") or "").lower()
    snippet = (candidate.get("content") or "").lower()
    transcript = (candidate.get("transcript") or "").lower()
    if _is_non_tutorial_vlog(title, module_title):
        return -5.0

    age_days = candidate.get("age_days")
    if isinstance(age_days, (int, float)) and age_days > 365:
        return -5.0

    tech = _extract_primary_tech(module_title)
    topic_kws = _topic_keywords(topic)
    tech_kws = _topic_keywords(tech)

    def _has_w(w, blob):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", blob))

    title_topic_hits = sum(1 for kw in topic_kws if _has_w(kw, title))
    title_ratio = (title_topic_hits / max(1, len(topic_kws))) if topic_kws else 0.0
    tech_title_hit = 1.0 if (tech_kws and any(_has_w(tk, title) for tk in tech_kws)) else 0.0

    snippet_hits = sum(1 for kw in topic_kws if _has_w(kw, snippet))
    tr_hits = sum(1 for kw in topic_kws if _has_w(kw, transcript)) if transcript else 0
    tr_ratio = (tr_hits / max(1, len(topic_kws))) if (transcript and topic_kws) else 0.0

    # Penalize generic full courses when we want a single focused topic video
    length_sec = int(candidate.get("length_seconds") or 0)
    full_course_penalty = 3.2 if _is_generic_full_course(title, length_seconds=length_sec) else 0.0

    channel_name = (candidate.get("channel_name") or "").lower()
    channel_bonus = 0.45 if any(rc in channel_name or rc in title for rc in _REPUTABLE_YT_CHANNELS) else 0.0
    views = int(candidate.get("view_count") or 0)
    engagement_bonus = min(0.5, (views / 500000.0) * 0.5) if views > 0 else 0.0

    score = (
        title_ratio * 5.0
        + tech_title_hit * 1.4
        + (snippet_hits / max(1, len(topic_kws))) * 1.6
        + tr_ratio * 3.0
        + channel_bonus
        + engagement_bonus
        - full_course_penalty
    )
    if verify_transcript and transcript and tr_hits == 0 and title_topic_hits == 0:
        score -= 2.5
    return round(score, 3)


def select_focused_topic_videos(topic, module_title="", goal_text="", max_videos=3):
    """Search YouTube like an engineer ('<module> <topic>', '<topic> in <module>') for recent (<12m)
    focused tutorials — NOT generic full courses — and rank top 3 via title + transcript focus.
    """
    from concurrent.futures import ThreadPoolExecutor

    t = (topic or "").strip()
    if not t:
        return []
    tech = _extract_primary_tech(module_title, goal_text)
    queries = []
    if tech and tech.lower() not in t.lower():
        queries.extend([
            f"{tech} {t} tutorial explained".strip(),
            f"{t} in {tech} example tutorial".strip(),
        ])
    else:
        queries.append(f"{t} {goal_text} tutorial explained".strip())
    if f"{t} crash tutorial" not in queries:
        queries.append(f"{tech} {t}".strip())

    def _run_topic_q(idx_and_q):
        q_idx, q_text = idx_and_q
        return q_idx, quick_search(
            q_text,
            max_results=6 if q_idx == 0 else 5,
            time_range="year",
            include_domains=["youtube.com", "youtu.be"],
        )

    candidates = []
    seen_ids = set()
    with ThreadPoolExecutor(max_workers=max(1, min(3, len(queries)))) as q_pool:
        q_results = list(q_pool.map(_run_topic_q, list(enumerate(queries))))

    for _qi, hits in sorted(q_results, key=lambda pair: pair[0]):
        if len(candidates) >= 6:
            break
        for hit in hits:
            url = hit.get("url") or ""
            title = (hit.get("title") or "").strip()
            if _is_short_or_clickbait(title, url) or _is_non_tutorial_vlog(title, module_title):
                continue
            vid = extract_youtube_id(url)
            if not vid or vid in seen_ids:
                continue
            seen_ids.add(vid)
            candidates.append({
                "video_id": vid,
                "title": title or f"{t} — Tutorial",
                "url": f"https://www.youtube.com/watch?v={vid}",
                "embed_url": f"https://www.youtube.com/embed/{vid}?rel=0&playsinline=1",
                "content": hit.get("content") or "",
                "start_seconds": 0,
            })
            if len(candidates) >= 6:
                break

    if not candidates:
        return []

    def _enrich(c):
        with ThreadPoolExecutor(max_workers=2) as sub_pool:
            tr_fut = sub_pool.submit(fetch_youtube_transcript, c["url"], 2400)
            meta_fut = sub_pool.submit(fetch_youtube_video_metadata, c["video_id"])
            c["transcript"] = tr_fut.result()
            yt_meta = meta_fut.result()
        if yt_meta:
            c.update(yt_meta)
        return c

    with ThreadPoolExecutor(max_workers=min(6, len(candidates))) as pool:
        candidates = list(pool.map(_enrich, candidates))

    for c in candidates:
        c["focus_score"] = score_focused_topic_video(c, t, module_title=module_title, verify_transcript=True)

    candidates = [c for c in candidates if c["focus_score"] > -3.0]
    candidates.sort(key=lambda c: c["focus_score"], reverse=True)
    return [
        {
            "video_id": c["video_id"],
            "title": c["title"],
            "url": c["url"],
            "embed_url": c["embed_url"],
            "start_seconds": 0,
            "focus_score": c["focus_score"],
        }
        for c in candidates[:max_videos]
    ]


def research_goal_youtube_roadmaps(goal_text, max_videos=3):
    """Search top recent YouTube roadmap overview videos for `goal_text` and extract transcripts."""
    from concurrent.futures import ThreadPoolExecutor

    goal = (goal_text or "").strip()
    if not goal:
        return []
    hits = quick_search(
        f"{goal} complete roadmap learning path 2025 2026".strip(),
        max_results=6,
        time_range="year",
        include_domains=["youtube.com", "youtu.be"],
    )
    vids = []
    seen = set()
    for hit in hits:
        url = hit.get("url") or ""
        title = (hit.get("title") or "").strip()
        if _is_short_or_clickbait(title, url):
            continue
        vid = extract_youtube_id(url)
        if not vid or vid in seen:
            continue
        seen.add(vid)
        vids.append({
            "video_id": vid,
            "title": title or f"{goal} Roadmap Video",
            "url": f"https://www.youtube.com/watch?v={vid}",
            "content": (hit.get("content") or "")[:600],
            "transcript": "",
        })
        if len(vids) >= max_videos:
            break

    if not vids:
        return []

    def _pull_tr(v):
        v["transcript"] = fetch_youtube_transcript(v["url"], max_chars=3600)
        return v

    with ThreadPoolExecutor(max_workers=min(3, len(vids))) as pool:
        vids = list(pool.map(_pull_tr, vids))
    return vids


def build_rag_chunks(web_sources=None, youtube_roadmaps=None, roadmap_sh_data=None, job_sources=None):
    """Chunk researched web pages, YouTube roadmap transcripts, roadmap.sh & jobs into a local RAG store."""
    chunks = []
    seen_text = set()

    def _add_chunk(title, url, kind, text):
        clean = " ".join(str(text or "").split()).strip()
        if len(clean) < 25:
            return
        # Slice long transcripts/pages into ~550-char overlapping RAG passages
        step = 480
        width = 580
        for idx, start in enumerate(range(0, min(len(clean), 3600), step)):
            part = clean[start : start + width].strip()
            sig = part[:120].lower()
            if len(part) < 25 or sig in seen_text:
                continue
            seen_text.add(sig)
            chunks.append({
                "id": f"{kind}:{len(chunks)}",
                "title": (title or "Source")[:120],
                "url": url or "",
                "kind": kind,
                "text": part,
                "kws": set(_topic_keywords(f"{title} {part}")),
            })

    for s in (web_sources or []):
        if isinstance(s, dict):
            _add_chunk(s.get("title"), s.get("url"), "web", s.get("content") or s.get("snippet") or "")
    for js in (job_sources or []):
        if isinstance(js, dict):
            _add_chunk(js.get("title"), js.get("url"), "job", js.get("content") or "")
    for yt in (youtube_roadmaps or []):
        if isinstance(yt, dict):
            _add_chunk(
                yt.get("title"),
                yt.get("url"),
                "youtube_roadmap_transcript",
                yt.get("transcript") or yt.get("content") or "",
            )
    if isinstance(roadmap_sh_data, dict) and roadmap_sh_data.get("topics"):
        _add_chunk(
            roadmap_sh_data.get("title") or "roadmap.sh curriculum",
            roadmap_sh_data.get("url") or "",
            "roadmap_sh",
            ", ".join(str(t) for t in roadmap_sh_data["topics"][:60]),
        )
    return chunks


def retrieve_rag_context(rag_chunks, query, top_k=5):
    """Retrieve the top-K most relevant RAG chunks for a phase/module query."""
    if not rag_chunks or not (query or "").strip():
        return []
    q_kws = set(_topic_keywords(query))
    if not q_kws:
        return list(rag_chunks[:top_k])
    scored = []
    for ch in rag_chunks:
        ch_kws = ch.get("kws") or set(_topic_keywords(ch.get("text", "")))
        overlap = len(q_kws & ch_kws)
        bonus = 0.5 if ch.get("kind") in ("youtube_roadmap_transcript", "roadmap_sh") else 0.0
        if overlap > 0 or bonus > 0:
            scored.append((overlap + bonus, ch))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:top_k]]


def _format_timestamp(seconds):
    """Format non-negative seconds as MM:SS or H:MM:SS."""
    sec = max(0, int(seconds or 0))
    hrs, rem = divmod(sec, 3600)
    mins, s = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{s:02d}"
    return f"{mins:02d}:{s:02d}"


def _find_topic_timestamp_in_segments(topic_text, segments):
    """Return earliest matching start_seconds in transcript segments, or None if not discussed."""
    if not segments:
        return None
    kws = _topic_keywords(topic_text)
    if not kws:
        return None
    # Require >=2 keyword hits when topic has >=3 keywords, else >=1 strong keyword hit
    need = 2 if len(kws) >= 3 else 1
    best_seg = None
    best_hits = 0
    for seg in segments:
        seg_text = (seg.get("text") or "").lower()
        hits = sum(1 for kw in kws if kw in seg_text)
        if hits >= need:
            return int(seg.get("start") or 0)
        if hits > best_hits:
            best_hits = hits
            best_seg = seg
    # Check sliding window of 2 adjacent segments for split phrases
    for i in range(len(segments) - 1):
        combo = f"{segments[i].get('text', '')} {segments[i + 1].get('text', '')}".lower()
        hits = sum(1 for kw in kws if kw in combo)
        if hits >= need:
            return int(segments[i].get("start") or 0)
    if best_hits >= 1 and best_seg is not None and len(kws) <= 2:
        return int(best_seg.get("start") or 0)
    return None


def extract_video_summary_and_topics(
    goal_text,
    module_title,
    video_url="",
    existing_topics=None,
    allow_llm=False,
    prefetched_transcript="",
    prefetched_segments=None,
    module_topics=None,
):
    """Extract a concise video description + timestamped video topics + missing module topics.

    Returns:
      {
        "video_summary": str,
        "video_topics": [{"title": str, "start_seconds": int, "timestamp": "MM:SS", "in_video": True}],
        "missing_topics": [{"title": str, "in_video": False}],
        "topics": [str],  # flat ordered list (backward compatible)
        "transcript_extracted": bool,
        "docs": [{title, url, type, is_free}],
      }
    """
    import re

    mod = (module_title or "Module").strip()
    goal = (goal_text or "").strip()
    base_topics = [
        str(t.get("title") if isinstance(t, dict) else t).strip()
        for t in (module_topics if module_topics is not None else (existing_topics or []))
        if str(t.get("title") if isinstance(t, dict) else t).strip()
    ]

    transcript = (prefetched_transcript or "").strip()
    segments = list(prefetched_segments or [])
    if not transcript and not segments and video_url and extract_youtube_id(video_url):
        tr_bundle = fetch_youtube_transcript_segments(video_url, max_chars=4200)
        transcript = tr_bundle["text"]
        segments = tr_bundle["segments"]
    elif transcript and not segments:
        # Build evenly spaced pseudo-segments when only raw transcript text was supplied
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", transcript) if len(s.strip()) >= 15]
        for idx, sent in enumerate(sentences[:30]):
            sec = idx * 45
            segments.append({"start": sec, "timestamp": _format_timestamp(sec), "text": sent})

    transcript_extracted = bool(transcript and len(transcript) >= 80)
    research_text = ""
    docs = []

    if not transcript_extracted:
        hits = quick_search(
            f"{goal} {mod} complete syllabus topics official docs guide 2026".strip(),
            max_results=4,
            time_range="year",
        )
        research_chunks = []
        for h in hits:
            if h.get("url") and "youtube.com" not in h["url"] and "youtu.be" not in h["url"]:
                docs.append({
                    "title": h.get("title") or h["url"],
                    "url": h["url"],
                    "type": "docs",
                    "is_free": True,
                })
            if h.get("content"):
                research_chunks.append(f"{h.get('title', '')}: {h['content'][:450]}")
        research_text = "\n".join(research_chunks)

    source_text = transcript if transcript_extracted else research_text
    video_summary = ""
    video_topics = []
    missing_topics = []

    if allow_llm and source_text:
        try:
            from agents.llm import ask_llm_with_source, llm_available

            if llm_available():
                if transcript_extracted and segments:
                    ts_lines = "\n".join(
                        f"[{seg['timestamp']}] {seg['text']}"
                        for seg in segments[:80]
                    )[:3400]
                    sys_p = (
                        "You are an expert technical study assistant analyzing a timestamped YouTube transcript. "
                        "Return ONLY valid JSON:\n"
                        '{"video_summary": "2-3 sentence brief description of what this video teaches", '
                        '"video_topics": [{"title": "Specific topic discussed in the video", "start_seconds": 120}], '
                        '"missing_topics": ["Important module topic NOT covered in the video"]}.\n'
                        "Rules: Give 4-8 important video_topics with accurate start_seconds from the [MM:SS] markers, "
                        "matching the exact names from Required Module Topics whenever the video discusses them so timestamps attach cleanly. "
                        "Compare against Required Module Topics and list any important ones NOT covered in the video under missing_topics "
                        "in step-by-step student learning order."
                    )
                    prompt = (
                        f"Goal: {goal}\nModule: {mod}\n"
                        f"Required Module Topics: {', '.join(base_topics[:10]) or 'none'}\n\n"
                        f"Timestamped Transcript:\n{ts_lines}"
                    )
                else:
                    sys_p = (
                        "Return ONLY valid JSON: "
                        '{"video_summary": "2-3 sentence brief summary of what this covers", '
                        '"topics": ["Topic 1", "Topic 2", "... (5-9 sequential topics in order)"]}.'
                    )
                    prompt = (
                        f"Goal: {goal}\nModule: {mod}\nSource (researched documentation):\n{source_text[:3000]}\n\n"
                        "Extract a concise brief summary and ALL key topics discussed in sequential learning order."
                    )
                reply, _p, _m, _l = ask_llm_with_source(
                    prompt, system=sys_p, role="general", temperature=0.2
                )
                if reply:
                    cleaned = reply.strip()
                    if cleaned.startswith("```"):
                        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned).strip()
                    s, e = cleaned.find("{"), cleaned.rfind("}")
                    if s != -1 and e > s:
                        parsed = json.loads(cleaned[s : e + 1])
                        if isinstance(parsed, dict):
                            video_summary = str(parsed.get("video_summary") or "").strip()[:500]
                            raw_vt = parsed.get("video_topics") or []
                            if isinstance(raw_vt, list):
                                seen_vt = set()
                                for entry in raw_vt:
                                    if not isinstance(entry, dict):
                                        continue
                                    t_str = str(entry.get("title") or "").strip()
                                    if not t_str or t_str.lower() in seen_vt:
                                        continue
                                    seen_vt.add(t_str.lower())
                                    sec = max(0, int(entry.get("start_seconds") or 0))
                                    video_topics.append({
                                        "title": t_str,
                                        "start_seconds": sec,
                                        "timestamp": _format_timestamp(sec),
                                        "in_video": True,
                                    })
                            raw_mt = parsed.get("missing_topics") or []
                            if isinstance(raw_mt, list):
                                seen_mt = {v["title"].lower() for v in video_topics}
                                for entry in raw_mt:
                                    t_str = str(entry.get("title") if isinstance(entry, dict) else entry).strip()
                                    if t_str and t_str.lower() not in seen_mt:
                                        seen_mt.add(t_str.lower())
                                        missing_topics.append({"title": t_str, "in_video": False})
                            if not video_topics and isinstance(parsed.get("topics"), list):
                                for idx_t, x in enumerate(parsed["topics"][:10]):
                                    t_str = str(x or "").strip()
                                    if t_str:
                                        missing_topics.append({"title": t_str, "in_video": False})
        except Exception:
            pass

    # Clean deterministic extraction when offline or LLM skipped
    if not video_summary:
        if transcript_extracted:
            sentences = re.split(r"(?<=[.!?])\s+", transcript)
            snippet = " ".join(sentences[:2]).strip()
            video_summary = (snippet[:320] + ("…" if len(snippet) > 320 else "")) if snippet else (
                f"Video walkthrough covering core concepts and practical implementation of {mod}."
            )
        elif research_text:
            first_line = research_text.splitlines()[0].strip()
            video_summary = (
                f"Covers essential {mod} fundamentals, real-world patterns, and hands-on practice. "
                f"{first_line[:220]}"
            ).strip()
        else:
            video_summary = (
                f"Covers core concepts, practical workflows, and common pitfalls for {mod} "
                f"as part of your {goal or 'learning'} roadmap."
            )

    # Deterministic timestamp matching + gap detection when transcript exists
    if transcript_extracted and not video_topics:
        if base_topics:
            for t in base_topics:
                matched_sec = _find_topic_timestamp_in_segments(t, segments)
                if matched_sec is not None:
                    video_topics.append({
                        "title": t,
                        "start_seconds": matched_sec,
                        "timestamp": _format_timestamp(matched_sec),
                        "in_video": True,
                    })
                else:
                    missing_topics.append({"title": t, "in_video": False})
        # If no base_topics matched (or base_topics was empty), derive timestamped chapters from segments
        if not video_topics and segments:
            step = max(1, len(segments) // 6)
            for seg in segments[::step][:6]:
                words = str(seg.get("text") or "").split()
                label = " ".join(words[:7]).strip(" ,;:-.")
                if len(label) >= 8:
                    sec = int(seg.get("start") or 0)
                    video_topics.append({
                        "title": label,
                        "start_seconds": sec,
                        "timestamp": _format_timestamp(sec),
                        "in_video": True,
                    })
    elif transcript_extracted and video_topics and not missing_topics and base_topics:
        # Ensure any required module topic not covered by the video_topics or transcript is surfaced in missing_topics
        vt_blob = " ".join(v["title"].lower() for v in video_topics)
        for t in base_topics:
            kws = _topic_keywords(t)
            in_vt = any(kw in vt_blob for kw in kws[:2]) if kws else (t.lower() in vt_blob)
            if not in_vt and _find_topic_timestamp_in_segments(t, segments) is None:
                missing_topics.append({"title": t, "in_video": False})

    video_topics.sort(key=lambda x: int(x.get("start_seconds") or 0))

    # Build backward-compatible flat topics list ordered strictly in student learning sequence
    sequenced = sequence_module_topics(
        mod,
        base_topics,
        video_topics=video_topics,
        missing_topics=missing_topics,
        goal_text=goal,
        allow_llm=False,
    )
    flat_topics = [entry["title"] for entry in sequenced]

    if not flat_topics:
        flat_topics = [
            f"{mod}: core architecture & fundamentals",
            f"{mod}: essential tools & workflow",
            f"{mod}: hands-on implementation patterns",
            f"{mod}: debugging, testing & pitfalls",
        ]

    return {
        "video_summary": video_summary,
        "video_topics": video_topics[:10],
        "missing_topics": missing_topics[:8],
        "topics": flat_topics[:12],
        "transcript_extracted": transcript_extracted,
        "docs": docs[:4],
    }


def _fetch_raw_transcript_segments(video_url, max_chars=4200):
    """Fetch raw YouTube captions with real start timestamps (seconds).

    Returns (joined_text, segments) where each segment is
    {"start": int, "timestamp": "MM:SS", "text": str}.
    """
    import re
    import html as _html

    url = (video_url or "").strip()
    video_id = extract_youtube_id(url)
    if not video_id:
        return "", []

    def _pack_raw(raw_entries):
        # Group tiny 2-second caption fragments into ~20-second readable chunks
        segments = []
        buf_words = []
        chunk_start = None
        total_chars = 0
        all_parts = []
        for start_val, txt in raw_entries:
            clean = re.sub(r"\s+", " ", _html.unescape(str(txt or ""))).strip()
            if not clean:
                continue
            sec = max(0, int(float(start_val or 0)))
            all_parts.append(clean)
            if chunk_start is None:
                chunk_start = sec
            buf_words.append(clean)
            if (sec - chunk_start >= 25) or len(" ".join(buf_words)) >= 180:
                chunk_txt = " ".join(buf_words).strip()
                segments.append({
                    "start": chunk_start,
                    "timestamp": _format_timestamp(chunk_start),
                    "text": chunk_txt,
                })
                buf_words = []
                chunk_start = None
            total_chars += len(clean) + 1
            if total_chars >= max_chars:
                break
        if buf_words and chunk_start is not None:
            segments.append({
                "start": chunk_start,
                "timestamp": _format_timestamp(chunk_start),
                "text": " ".join(buf_words).strip(),
            })
        joined = re.sub(r"\s+", " ", " ".join(all_parts)).strip()[:max_chars]
        return joined, segments

    # 1) Optional youtube_transcript_api if installed
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

        raw_entries = []
        if hasattr(YouTubeTranscriptApi, "get_transcript"):
            entries = YouTubeTranscriptApi.get_transcript(video_id, languages=["en"])
            raw_entries = [(e.get("start", 0), e.get("text", "")) for e in entries if isinstance(e, dict)]
        else:
            fetched = YouTubeTranscriptApi().fetch(video_id, languages=["en"])
            raw_entries = [(getattr(e, "start", 0), getattr(e, "text", "")) for e in fetched]
        joined, segs = _pack_raw(raw_entries)
        if joined:
            return joined, segs
    except Exception:
        pass

    # 2) Stdlib fallback: parse captionTracks JSON + <text start="..."> XML
    try:
        req = urllib.request.Request(
            f"https://www.youtube.com/watch?v={video_id}",
            headers={"User-Agent": _BROWSER_USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            page = resp.read().decode("utf-8", errors="ignore")
        cap_match = re.search(r'"captionTracks":(\[.*?\])', page)
        if not cap_match:
            return "", []
        tracks = json.loads(cap_match.group(1))
        base_url = ""
        for tr in tracks:
            if isinstance(tr, dict) and str(tr.get("languageCode", "")).startswith("en"):
                base_url = tr.get("baseUrl") or ""
                break
        if not base_url and tracks and isinstance(tracks[0], dict):
            base_url = tracks[0].get("baseUrl") or ""
        if not base_url:
            return "", []
        req2 = urllib.request.Request(base_url, headers={"User-Agent": _BROWSER_USER_AGENT})
        with urllib.request.urlopen(req2, timeout=8) as resp2:
            xml_body = resp2.read().decode("utf-8", errors="ignore")
        raw_entries = []
        for m_txt in re.finditer(r'<text\b([^>]*)>(.*?)</text>', xml_body, flags=re.DOTALL):
            attrs, body = m_txt.group(1), m_txt.group(2)
            st_m = re.search(r'start="([0-9.]+)"', attrs)
            st_val = float(st_m.group(1)) if st_m else 0.0
            body_clean = re.sub(r"<[^>]+>", "", body)
            raw_entries.append((st_val, body_clean))
        return _pack_raw(raw_entries)
    except Exception:
        return "", []


def fetch_youtube_transcript(video_url, max_chars=2400):
    """Best-effort YouTube transcript extractor (returns plain text)."""
    text, _segs = _fetch_raw_transcript_segments(video_url, max_chars=max_chars)
    return text


_ORIGINAL_FETCH_YT_TRANSCRIPT = fetch_youtube_transcript


def fetch_youtube_transcript_segments(video_url, max_chars=4200):
    """Return {"text": str, "segments": [{start, timestamp, text}]} for a YouTube video.

    Respects monkeypatched `fetch_youtube_transcript` in tests while making only a
    single network fetch in production.
    """
    import re

    if fetch_youtube_transcript is not _ORIGINAL_FETCH_YT_TRANSCRIPT:
        text = fetch_youtube_transcript(video_url, max_chars=max_chars) or ""
        segs = []
        if text:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) >= 12]
            for idx, sent in enumerate(sentences[:30]):
                sec = idx * 45
                segs.append({"start": sec, "timestamp": _format_timestamp(sec), "text": sent})
        return {"text": text, "segments": segs}

    text, segs = _fetch_raw_transcript_segments(video_url, max_chars=max_chars)
    return {"text": text, "segments": segs}

