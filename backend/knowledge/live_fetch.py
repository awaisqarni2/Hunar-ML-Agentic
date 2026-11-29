"""Live research fetches for the Roadmap agent (online, honest).

What it does: pulls REAL, current content from the public web so a
new roadmap is researched from today's sources, not only from the
vendored snapshots pinned in backend/knowledge/roadmaps/:
  (a) roadmap.sh — the live roadmap for a goal, from the public
      JSON the roadmap.sh site itself serves
      (https://roadmap.sh/<slug>.json). Its "nodes" are the real
      topics and sub-topics, in roadmap order.
  (b) Job listings — requirements text from public job-listing
      search pages (LinkedIn / Indeed-style pages the agent names
      for the goal). Only the text the page really returned.

Rules (HARD, same as the rest of Hunar):
- Only real fetched content is ever returned. Nothing is invented,
  guessed, or made up to fill a gap.
- A fetch that fails (no network, a 403, a timeout, a page that
  changed shape) returns None and says so in a log line — the
  caller then falls back SILENTLY to the vendored snapshots, and
  the roadmap still builds. A failed fetch never breaks a build.
- The browser User-Agent lesson from agents/llm.py _post_json:
  urllib's default "Python-urllib/3.x" User-Agent gets blocked by
  Cloudflare (error 1010) before it ever reaches the site, so every
  request here sends a browser User-Agent instead.
- Dependency-free: urllib only, like the rest of the backend.

Receives: a goal string. Returns: plain dicts, or None.
Never raises.
"""
import html as _html
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

# A browser User-Agent: the same lesson as agents/llm.py _post_json.
# urllib's default "Python-urllib/3.x" gets Cloudflare-blocked
# (HTTP 403, error 1010) before it reaches the site at all.
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
# A fetch must never hang a chat reply: 10 seconds, then give up.
_FETCH_TIMEOUT_SECONDS = 10

# Per-process cache of SUCCESSFUL live fetches, keyed by
# (kind, goal): a roadmap build runs the research on every build,
# and re-fetching the same goal's roadmap.sh page + job listings
# on every build would add seconds to every chat reply. One fetch
# per goal per process is enough — the vendored snapshots are the
# pinned fallback, and a server restart re-fetches. Failures are
# NOT cached: a transient network failure is retried on the next
# build instead of sticking for the life of the process.
_LIVE_CACHE = {}

# roadmap.sh slug per vendored key. The slug is the last part of
# the vendored snapshot's source_url (https://roadmap.sh/frontend
# -> "frontend"), so this table only covers keys whose snapshot
# has no source_url — the snapshot wins whenever it has one.
_SLUG_BY_KEY = {
    "frontend": "frontend",
    "backend": "backend",
    "data_analyst": "data-analyst",
    "ui_ux": "ux-design",
    "devops": "devops",
    "ai_engineer": "ai-engineer",
    "ml_engineer": "machine-learning",
    "data_science": "data-science",
    "cyber_security": "cyber-security",
    "full_stack": "full-stack",
    "android": "android",
    "qa": "qa",
    "technical_writer": "technical-writer",
}


def _fetch_text(url):
    """Fetch one URL as text, or None when it cannot be fetched.

    Receives: a URL. Returns: the decoded response text, or None
    when the request fails for any reason (network, HTTP error,
    timeout, bad encoding). The failure is logged at INFO level
    with the reason — the caller falls back to the snapshots —
    and never raised, so a dead network never breaks a build.
    """
    request = urllib.request.Request(
        url, headers={"User-Agent": _BROWSER_USER_AGENT})
    try:
        with urllib.request.urlopen(request,
                                    timeout=_FETCH_TIMEOUT_SECONDS) as resp:
            raw = resp.read()
    except (urllib.error.URLError, urllib.error.HTTPError,
            TimeoutError, OSError) as exc:
        # Honest note in the log, silent fallback for the user.
        logger.info("live fetch failed for %s: %s", url, exc)
        return None
    except Exception as exc:  # noqa: BLE001 - any fetch error is a miss
        logger.info("live fetch failed for %s: %s", url, exc)
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="ignore")


def _strip_html(text):
    """Plain readable text out of an HTML page (tags/scripts gone).

    Receives: raw HTML. Returns: the visible text, whitespace
    collapsed. Only used to read what a page REALLY says — job
    titles, company names, requirement words — never to invent any.
    """
    text = re.sub(r"<script.*?</script>", " ", text or "",
                  flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<style.*?</style>", " ", text,
                  flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _html_text_fragments(page):
    """The page's visible text, one fragment per HTML element.

    Receives: raw HTML. Returns: a list of short plain strings —
    the text between tags, in page order (scripts/styles dropped).
    Job titles live in their own elements on a listing page, so
    fragments (not the whole flattened page) are what carry them.
    Only the page's own words, nothing added. Never raises.
    """
    text = re.sub(r"<script.*?</script>", " ", page or "",
                  flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<style.*?</style>", " ", text,
                  flags=re.IGNORECASE | re.DOTALL)
    fragments = []
    for chunk in re.split(r"<[^>]+>", text):
        clean = _html.unescape(re.sub(r"\s+", " ", chunk)).strip()
        if clean:
            fragments.append(clean)
    return fragments


def _roadmap_sh_slug(goal_text):
    """The roadmap.sh slug for a goal, or None when unknown.

    Receives: goal text. Returns: e.g. "frontend" for
    "Frontend Developer". The vendored snapshot's source_url
    wins (it IS the roadmap.sh address for that goal); the small
    table above covers keys whose snapshot has no source_url.
    None when no vendored roadmap matches the goal at all — the
    live fetch then has no address to fetch from, and the caller
    falls back to the snapshots / LLM draft as before.
    """
    try:
        from knowledge.retrieve import find_roadmap, find_roadmap_key

        key = find_roadmap_key(goal_text)
        snapshot = find_roadmap(goal_text)
    except Exception:
        return None
    if snapshot is not None:
        source_url = (snapshot.get("source_url") or "").strip().rstrip("/")
        if source_url.startswith("https://roadmap.sh/"):
            slug = source_url.rsplit("/", 1)[-1].strip()
            if slug:
                return slug
    if key:
        return _SLUG_BY_KEY.get(key)
    return None


def fetch_roadmap_sh(goal_text):
    """The LIVE roadmap.sh roadmap for a goal, or None.

    Receives: goal text like "Frontend Developer". Returns:
    {source_url, title, description, updated_at, topics} where
    topics is [{title, subtopics: [...]}] in roadmap.sh order —
    the real nodes from the public JSON roadmap.sh serves for the
    goal (https://roadmap.sh/<slug>.json). A "topic" node is a
    main topic; a "subtopic" node belongs to the nearest topic
    above it (edges link them, but the y-order rule reads the
    same grouping and survives a shape change). Or None when the
    fetch failed, the JSON did not parse, or the page holds no
    usable topics — the caller then uses the vendored snapshot.
    Never raises.
    """
    slug = _roadmap_sh_slug(goal_text)
    if not slug:
        return None
    cache_key = ("roadmap", (goal_text or "").strip().lower())
    if cache_key in _LIVE_CACHE:
        return _LIVE_CACHE[cache_key]
    url = f"https://roadmap.sh/{slug}.json"
    text = _fetch_text(url)
    if not text:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        logger.info("live fetch for %s: roadmap.sh JSON did not parse",
                    url)
        return None
    nodes = data.get("nodes") or []
    if not isinstance(nodes, list) or not nodes:
        logger.info("live fetch for %s: no nodes in roadmap.sh JSON", url)
        return None
    # Topic nodes, in roadmap order (top to bottom on the page:
    # position "y" first, then "x" for side-by-side nodes).
    ordered = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_type = node.get("type")
        if node_type not in ("topic", "subtopic"):
            continue
        label = ((node.get("data") or {}).get("label") or "").strip()
        if not label:
            continue
        position = node.get("position") or {}
        try:
            sort_key = (float(position.get("y") or 0),
                        float(position.get("x") or 0))
        except (TypeError, ValueError):
            sort_key = (0.0, 0.0)
        ordered.append((sort_key, node_type, label))
    ordered.sort(key=lambda row: row[0])
    topics = []
    for _sort_key, node_type, label in ordered:
        if node_type == "topic":
            topics.append({"title": label, "subtopics": []})
        elif topics:
            # A sub-topic belongs to the nearest topic above it.
            if label.lower() not in {s.lower() for s in
                                     topics[-1]["subtopics"]}:
                topics[-1]["subtopics"].append(label)
    # De-duplicate topics (roadmap.sh repeats a few), keeping the
    # first occurrence and merging its sub-topics.
    deduped = []
    seen = {}
    for topic in topics:
        key = topic["title"].lower()
        if key in seen:
            have = {s.lower() for s in seen[key]["subtopics"]}
            for sub in topic["subtopics"]:
                if sub.lower() not in have:
                    seen[key]["subtopics"].append(sub)
                    have.add(sub.lower())
            continue
        seen[key] = topic
        deduped.append(topic)
    if not deduped:
        logger.info("live fetch for %s: no usable topics", url)
        return None
    result = {
        "source_url": f"https://roadmap.sh/{slug}",
        "title": (data.get("title") or {}).get("page") or goal_text,
        "description": (data.get("description") or "").strip(),
        "updated_at": data.get("updatedAt") or "",
        "topics": deduped,
    }
    _LIVE_CACHE[cache_key] = result  # a success is cached (see above)
    return result


def _job_search_urls(goal_text):
    """Job-listing search pages to try for a goal, in order.

    Receives: goal text. Returns: [(site, url), ...]. LinkedIn's
    public search page is tried first (it answers 200 with real
    job titles in the HTML); Indeed second (it often answers 403
    to a plain fetch — that failure is logged, not hidden, and
    the fetcher moves on). These are the listing pages the agent
    names for the goal — no invented URLs, only these two public
    search addresses with the goal as the query.
    """
    query = urllib.parse.quote_plus((goal_text or "").strip())
    return [
        ("LinkedIn",
         "https://www.linkedin.com/jobs/search/?keywords=" + query),
        ("Indeed",
         "https://www.indeed.com/jobs?q=" + query),
    ]


def fetch_job_requirements(goal_text, limit=10):
    """Real requirements text from job listings for a goal, or None.

    Receives: goal text + how many job titles to keep. Returns:
    {site, source_url, titles: [...], text: "..."} — the job
    titles the listing page REALLY returned (in page order), plus
    a short slice of the page's own text (the requirements words
    employers actually wrote). Or None when every listing page
    failed or returned no usable job titles — the caller then
    builds from the snapshots alone. Never invents a requirement,
    a title, or a company. Never raises.
    """
    for site, url in _job_search_urls(goal_text):
        cache_key = ("jobs", site,
                     (goal_text or "").strip().lower())
        if cache_key in _LIVE_CACHE:
            return _LIVE_CACHE[cache_key]
        page = _fetch_text(url)
        if not page:
            continue  # logged in _fetch_text; try the next site
        text = _strip_html(page)
        if not text:
            continue
        # LinkedIn's search page lists job titles in the visible
        # text; Indeed's too when it answers. Keep the first
        # `limit` fragments that look like a job title for this
        # goal (they carry the goal words) — the page's own words,
        # in the page's own order, nothing added.
        goal_words = [word for word in
                      re.findall(r"[a-z0-9]+", (goal_text or "").lower())
                      if len(word) > 2]
        titles = []
        for chunk in _html_text_fragments(page):
            chunk = chunk.strip()
            if not chunk or len(chunk) > 120:
                continue
            lowered = chunk.lower()
            if goal_words and not any(word in lowered
                                      for word in goal_words):
                continue
            if chunk.lower() in {t.lower() for t in titles}:
                continue
            titles.append(chunk)
            if len(titles) >= limit:
                break
        if not titles:
            logger.info("live job fetch (%s): no job titles on the page",
                        site)
            continue
        result = {
            "site": site,
            "source_url": url,
            "titles": titles,
            "text": text[:2000],
        }
        _LIVE_CACHE[cache_key] = result  # a success is cached
        return result
    logger.info("live job fetch for %r: every listing page failed",
                goal_text)
    return None
