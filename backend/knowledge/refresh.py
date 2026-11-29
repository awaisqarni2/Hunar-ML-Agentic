"""Refresh the vendored roadmap.sh knowledge snapshots.

What it does: re-downloads the public roadmap.sh structure for each
role roadmap (https://roadmap.sh/<slug>.json — the live JSON the
roadmap.sh site itself serves) plus the per-topic resource links
from the public content repo (raw.githubusercontent.com /
nilbuild/developer-roadmap, roadmaps/<slug>/content/<topic>@<id>.md),
then writes one compact, stripped snapshot per roadmap into
backend/knowledge/roadmaps/<key>.json.

RAG decision (see backend/knowledge/README.md): storage is vendored
JSON files in this repo; retrieval is a LOCAL keyword/BM25-style
retriever over those files (backend/knowledge/retrieve.py). No
embeddings, no external API key, no runtime scraping, no fetch at
request time — deterministic and fully offline. This script is the
ONLY place that touches the network, and a human runs it by hand
when the snapshots need refreshing.

Run from the repo root (or backend/):  python backend/knowledge/refresh.py
Needs only the standard library. A failed topic file is skipped
(links=[] for that node) — only a failed roadmap JSON stops the run.
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

# Where this file lives: backend/knowledge/refresh.py, so the
# snapshots go in backend/knowledge/roadmaps/ next to it.
HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "roadmaps"

# (hunar key, roadmap.sh slug). Hunar keys match the curated
# template keys in agents/roadmap_engine.py where one exists, so
# find_roadmap() can line the vendored roadmap up with the template.
ROADMAPS = [
    ("frontend", "frontend"),
    ("backend", "backend"),
    ("data_analyst", "data-analyst"),
    ("ui_ux", "ux-design"),
    ("devops", "devops"),
    ("ai_engineer", "ai-engineer"),
    ("ml_engineer", "machine-learning"),
    ("data_science", "ai-data-scientist"),
    ("cyber_security", "cyber-security"),
    ("full_stack", "full-stack"),
    ("android", "android"),
    ("qa", "qa"),
    ("technical_writer", "technical-writer"),
]

REPO = "nilbuild/developer-roadmap"
BRANCH = "master"
_USER_AGENT = {"User-Agent": "Hunar/1.0 (refresh_roadmap_knowledge)"}
_MAX_LINKS_PER_NODE = 4

# Links look like "- [@video@Title](url)" or "- [@article@Title](url)"
# inside the "Visit the following resources" section of a topic file.
_LINK_RE = re.compile(
    r"\[@(video|article)@([^\]]+)\]\((https?://[^)\s]+)\)")
_PLAIN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def _fetch_text(url, timeout=20, tries=3):
    """GET one URL and return its text. Raises on HTTP/network error.

    Retries a few times: the sandbox proxy occasionally stalls a
    single request for minutes, and a fresh request for the same
    URL normally answers in about a second — so a stalled fetch
    is abandoned after `timeout` seconds and tried again instead
    of blocking the whole refresh.
    """
    last_error = None
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers=_USER_AGENT)
            with urllib.request.urlopen(request,
                                        timeout=timeout) as resp:
                return resp.read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - retry, then raise
            last_error = exc
            if attempt + 1 < tries:
                time.sleep(2)
    raise last_error


def _fetch_json(url, timeout=30):
    """GET one URL and return its parsed JSON."""
    return json.loads(_fetch_text(url, timeout=timeout))


def _node_label(node):
    """The display label of one roadmap.sh node, or ""."""
    return str(((node or {}).get("data") or {}).get("label") or "").strip()


def _node_pos(node):
    """Sort key for one node: top-to-bottom, then left-to-right."""
    pos = (node or {}).get("position") or {}
    return (pos.get("y", 0), pos.get("x", 0))


def _structure(roadmap_json):
    """Strip a roadmap.sh JSON to ordered topics + sub-topics.

    Receives: the full roadmap.sh JSON (nodes with x/y positions,
    edges from a topic to its sub-topics). Returns: a list of
    {id, title, subtopics: [{id, title}]} in the order the roadmap
    shows them (topics top-to-bottom; sub-topics the same, under
    their parent topic). Only "topic" and "subtopic" nodes are kept
    — buttons, sections, labels and dividers carry no learning
    content. A sub-topic with no parent edge is attached to the
    nearest topic above it, so nothing is silently dropped.
    """
    nodes = {n["id"]: n for n in roadmap_json.get("nodes", [])
             if isinstance(n, dict) and n.get("id")}
    children = {}
    for edge in roadmap_json.get("edges", []) or []:
        source = (edge or {}).get("source")
        target = (edge or {}).get("target")
        if source in nodes and target in nodes:
            children.setdefault(source, []).append(target)
    topics = [n for n in nodes.values() if n.get("type") == "topic"]
    topics.sort(key=_node_pos)
    subtopics = [n for n in nodes.values() if n.get("type") == "subtopic"]
    # Parent of each sub-topic, from the edges (topic -> subtopic).
    parent_of = {}
    for topic in topics:
        for child_id in children.get(topic["id"], []):
            child = nodes[child_id]
            if child.get("type") == "subtopic":
                parent_of[child_id] = topic["id"]
    # Orphans: attach to the nearest topic above them on the page.
    for sub in subtopics:
        if sub["id"] in parent_of:
            continue
        above = [t for t in topics
                 if _node_pos(t) <= _node_pos(sub)]
        if above:
            parent_of[sub["id"]] = above[-1]["id"]
    grouped = {t["id"]: [] for t in topics}
    for sub in sorted(subtopics, key=_node_pos):
        parent = parent_of.get(sub["id"])
        if parent in grouped:
            grouped[parent].append({"id": sub["id"],
                                    "title": _node_label(sub)})
    out = []
    for topic in topics:
        title = _node_label(topic)
        if not title:
            continue
        out.append({"id": topic["id"], "title": title,
                    "subtopics": grouped.get(topic["id"], [])})
    return out


def _content_map(slug):
    """Map roadmap.sh node id -> content-file slug for one roadmap.

    Receives: a roadmap.sh slug ("frontend"). Returns: {node_id:
    topic-slug} from the public repo's content listing
    (roadmaps/<slug>/content/<topic-slug>@<node-id>.md). The listing
    is paged (100 files a page); an empty result means "no content
    files found", not an error — the snapshot just has no links.
    """
    mapping = {}
    # The contents endpoint ignores ?page= (page 2 returns page 1's
    # entries again), so never loop on page numbers: fetch once, and
    # only follow a Link: rel="next" header when the API sends one.
    # The seen-set + page cap below stop the loop even if the API
    # ever hands us the same page twice.
    url = (f"https://api.github.com/repos/{REPO}/contents/"
           f"roadmaps/{slug}/content?per_page=100")
    seen_urls = set()
    for _page in range(10):
        if url in seen_urls:
            break
        seen_urls.add(url)
        try:
            request = urllib.request.Request(url, headers=_USER_AGENT)
            listing = None
            link_header = ""
            # Same stall-and-retry as _fetch_text: a hung listing
            # fetch is abandoned and tried again, up to 3 times.
            last_error = None
            for _attempt in range(3):
                try:
                    with urllib.request.urlopen(request,
                                                timeout=20) as resp:
                        listing = json.loads(
                            resp.read().decode("utf-8"))
                        link_header = resp.headers.get("Link", "")
                    break
                except Exception as exc:  # noqa: BLE001 - retry
                    last_error = exc
                    time.sleep(2)
            if listing is None:
                break
        except Exception:
            break  # API down / rate-limited: links stay empty
        if not isinstance(listing, list) or not listing:
            break
        for entry in listing:
            name = (entry or {}).get("name") or ""
            if not name.endswith(".md") or "@" not in name:
                continue
            topic_slug, node_id = name[:-3].rsplit("@", 1)
            mapping[node_id] = topic_slug
        next_url = None
        for part in link_header.split(","):
            if 'rel="next"' in part:
                next_url = part.split(";")[0].strip().strip("<>")
        if not next_url:
            break
        url = next_url
    return mapping


def _resource_links(slug, node_id, topic_slug):
    """Real resource links for one topic, from its content file.

    Receives: roadmap slug, node id, content-file slug. Returns: up
    to 4 {title, url, kind} links ("video" / "article") exactly as
    the roadmap.sh content file lists them under "Visit the
    following resources" — links are NEVER invented here, and a
    missing file just means no links for that node. A video link is
    a real YouTube URL published by roadmap.sh's own content, so
    the engine may embed it (see the video rule in retrieve.py).
    """
    if not topic_slug:
        return []
    url = (f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
           f"roadmaps/{slug}/content/{topic_slug}@{node_id}.md")
    try:
        text = _fetch_text(url)
    except Exception:
        return []
    # Only the resources section counts: the intro text above it
    # may link words that are not learning resources.
    marker = "Visit the following resources"
    if marker in text:
        text = text.split(marker, 1)[1]
    links = []
    seen = set()
    for kind, title, link_url in _LINK_RE.findall(text):
        if link_url in seen:
            continue
        seen.add(link_url)
        links.append({"title": title.strip(), "url": link_url,
                      "kind": kind})
        if len(links) >= _MAX_LINKS_PER_NODE:
            return links
    return links


def refresh_one(key, slug):
    """Vendor one roadmap. Returns (snapshot dict, stats dict)."""
    source_url = f"https://roadmap.sh/{slug}.json"
    raw = _fetch_json(source_url)
    title = ((raw.get("title") or {}).get("page")
             or (raw.get("title") or {}).get("card") or slug)
    description = str(raw.get("description") or "").strip()
    topics = _structure(raw)
    content = _content_map(slug)
    # Topic files are fetched in parallel (10 at a time): there are
    # ~100-300 small files per roadmap, and one-by-one takes many
    # minutes. Each fetch is independent, and a failed file just
    # means no links for that node.
    nodes = []
    for topic in topics:
        topic["slug"] = content.get(topic["id"], "")
        nodes.append(topic)
        for sub in topic["subtopics"]:
            sub["slug"] = content.get(sub["id"], "")
            nodes.append(sub)

    def _links_for(node):
        """(node, links) for one topic/sub-topic node."""
        return node, _resource_links(slug, node["id"],
                                     node.get("slug", ""))

    link_count = 0
    print(f"  {key}: {len(topics)} topics, {len(nodes)} nodes — "
          f"fetching topic files…", flush=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        for node, links in pool.map(_links_for, nodes):
            node["links"] = links
            link_count += len(links)
    snapshot = {
        "key": key,
        "roadmap_sh_slug": slug,
        "title": title,
        "description": description,
        "source_url": f"https://roadmap.sh/{slug}",
        "source_json_url": source_url,
        "content_repo": f"https://github.com/{REPO}/tree/{BRANCH}/"
                        f"roadmaps/{slug}/content",
        "vendored_at": date.today().isoformat(),
        "topics": topics,
    }
    stats = {"key": key, "slug": slug, "topics": len(topics),
             "subtopics": sum(len(t["subtopics"]) for t in topics),
             "links": link_count}
    return snapshot, stats


def main():
    """Refresh every snapshot + the manifest. Prints a summary."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    vendored_at = date.today().isoformat()
    manifest = {"vendored_at": vendored_at,
                "source_repo": f"https://github.com/{REPO}",
                "source_note": ("Structure from https://roadmap.sh/"
                                "<slug>.json; resource links from the "
                                "content files in the public repo. No "
                                "fetch happens at request time — see "
                                "backend/knowledge/README.md."),
                "roadmaps": []}
    failed = []
    for key, slug in ROADMAPS:
        if (OUT_DIR / f"{key}.json").exists():
            # Already vendored (an earlier run): keep the file and
            # record its counts in the manifest, don't re-download.
            print(f"{key}: already vendored, skipping", flush=True)
            existing = json.loads(
                (OUT_DIR / f"{key}.json").read_text(encoding="utf-8"))
            topics = existing.get("topics") or []
            manifest["roadmaps"].append({
                "key": key,
                "roadmap_sh_slug": slug,
                "source_url": f"https://roadmap.sh/{slug}",
                "source_json_url": f"https://roadmap.sh/{slug}.json",
                "file": f"roadmaps/{key}.json",
                "topics": len(topics),
                "subtopics": sum(len(t.get("subtopics") or [])
                                 for t in topics),
                "links": sum(len(t.get("links") or [])
                             + sum(len(s.get("links") or [])
                                   for s in t.get("subtopics") or [])
                             for t in topics),
                "vendored_at": existing.get("vendored_at", vendored_at),
            })
            continue
        print(f"{key}: downloading {slug}…", flush=True)
        try:
            snapshot, stats = refresh_one(key, slug)
        except Exception as exc:  # noqa: BLE001 - one bad roadmap
            # One bad roadmap must not abandon the rest: record the
            # failure and carry on; the summary at the end says so.
            print(f"FAILED {key} ({slug}): {exc}", file=sys.stderr)
            failed.append(key)
            continue
        path = OUT_DIR / f"{key}.json"
        path.write_text(json.dumps(snapshot, indent=1,
                                   ensure_ascii=False) + "\n",
                        encoding="utf-8")
        manifest["roadmaps"].append({
            "key": key,
            "roadmap_sh_slug": slug,
            "source_url": f"https://roadmap.sh/{slug}",
            "source_json_url": f"https://roadmap.sh/{slug}.json",
            "file": f"roadmaps/{key}.json",
            "topics": stats["topics"],
            "subtopics": stats["subtopics"],
            "links": stats["links"],
            "vendored_at": vendored_at,
        })
        print(f"{key}: {stats['topics']} topics, "
              f"{stats['subtopics']} sub-topics, {stats['links']} links "
              f"-> {path.name} ({path.stat().st_size // 1024} KB)")
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote {len(manifest['roadmaps'])} snapshots + MANIFEST.json")
    if failed:
        print(f"FAILED roadmaps (not vendored): {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
