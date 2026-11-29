"""Local RAG retriever over the vendored roadmap.sh snapshots.

What it does: finds the vendored roadmap.sh roadmap for a goal, and
ranks its topics/sub-topics for a query — all in plain Python, with
no dependencies and no network. Storage is vendored JSON files in
this repo (backend/knowledge/roadmaps/*.json, written by
refresh.py); retrieval is a small keyword/BM25-style scorer over
those files. Admin-uploaded roadmaps (StandardRoadmap rows) extend
it: a goal with no vendored snapshot is matched against the stored
rows' keywords, and a stored key with no vendored file loads
straight from its row (fresh on every call, never cached). The 13
vendored files stay authoritative for their own keys — their exact
topic order is what search and grounding pin — so a stored row
never shadows a vendored file. No embeddings, no external API key, no runtime
scraping, no fetch at request time — deterministic and fully
offline, so a build works exactly the same with no key at all.

Receives: goal text / a roadmap key + a query. Returns: plain
dicts (a snapshot, or ranked nodes with topic, sub-topics, links).
Never raises on a missing file — a goal with no vendored roadmap
reads as None, and the engine falls back to its curated template.

Video rule (HARD, same as the engine): only a REAL YouTube URL
that roadmap.sh's own content published may be embedded. A node
link with kind "video" and a youtube.com/watch URL is such a link;
everything else is a doc/article link, and a node with no video
link gets video_url None + a YouTube search link at display time.
Nothing here ever invents a URL.
"""
import json
import math
import re
from pathlib import Path

# Snapshots live next to this file: backend/knowledge/roadmaps/.
_DIR = Path(__file__).resolve().parent / "roadmaps"

# Stop-words: too common to count for ranking.
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "how", "what", "why", "when", "your",
    "you", "are", "is", "to", "of", "a", "an", "in", "on", "learn",
    "learning", "introduction", "basics", "basic", "guide", "using",
    "use", "from", "into", "about", "that", "this", "roadmap",
})

# Typo-tolerant matching: a goal is accepted as a known goal only
# when it is BOTH close enough AND clearly the closest one. The two
# numbers below are the whole rule — the engine
# (agents/roadmap_engine.match_template) uses the same values, so a
# goal is matched the same way everywhere. A score of 0.80 means
# roughly "every word right, or one small typo per word"; a margin
# of 0.15 means the winner must beat the runner-up by that much, so
# "engineer" (every *-engineer template scores 1.0) and "data"
# (Data Science and Data Analyst tie) never match — the user is
# asked instead of being given the wrong roadmap.
FUZZY_MIN_SCORE = 0.80
FUZZY_MIN_MARGIN = 0.15


def _edit_distance(a, b):
    """Damerau-Levenshtein distance between two short words.

    Plain edit distance, except an adjacent swap of two letters
    ("andriod" vs "android") costs 1, not 2 — swapped letters are
    the most common typo. Words here are goal words (a few letters),
    so the small table is cheap. Returns 0 for identical words.
    """
    if a == b:
        return 0
    len_a, len_b = len(a), len(b)
    if len_a == 0:
        return len_b
    if len_b == 0:
        return len_a
    prev_row = list(range(len_b + 1))
    prev_prev_row = None
    for i in range(1, len_a + 1):
        row = [i] + [0] * len_b
        for j in range(1, len_b + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            row[j] = min(prev_row[j] + 1,      # delete
                         row[j - 1] + 1,       # insert
                         prev_row[j - 1] + cost)  # substitute
            if (i > 1 and j > 1 and prev_prev_row is not None
                    and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]):
                row[j] = min(row[j], prev_prev_row[j - 2] + 1)
        prev_prev_row, prev_row = prev_row, row
    return prev_row[len_b]


def _goal_words(text):
    """Word tokens of a goal phrase (no stop-word removal).

    Stop-words are NOT dropped here: "machine learning" must keep
    both words, or "Machine Learning Enginer" could never match the
    "machine learning engineer" keyword. Short words stay too —
    "ai" and "ml" are real goal words.
    """
    return re.findall(r"[a-z0-9][a-z0-9+#.]*", (text or "").lower())


def _word_match(word, candidate):
    """How well one goal word matches one known word, 0..1.

    Exact = 1.0 (any length — "ai", "ml", "qa" count). One edit
    ("enginer" vs "engineer", "scienc" vs "science") = 0.8, but
    only for words of 3+ letters, so a 2-letter word ("ai" vs
    "ui") can never fuzzy-match — "AI Designer" must not become a
    UI/UX roadmap. Two edits = 0.6, only for words of 6+ letters.
    Anything further apart = 0.
    """
    if word == candidate:
        return 1.0
    if len(word) < 3 or len(candidate) < 3:
        return 0.0
    distance = _edit_distance(word, candidate)
    if distance == 1:
        return 0.8
    if distance == 2 and len(word) >= 6 and len(candidate) >= 6:
        return 0.6
    return 0.0


def _phrase_match_score(goal_words, candidate_words):
    """Score a goal phrase against a known phrase, 0..1.

    Every goal word is matched against its BEST candidate word
    (not in order — "Enginer AI" still matches "AI Engineer"),
    and the scores are averaged. A word with no close match scores
    0 and drags the average down, so "blockchain developer"
    scores only 0.5 against "Backend Developer" ("developer"
    matches, "blockchain" does not) and never matches.
    """
    if not goal_words or not candidate_words:
        return 0.0
    total = 0.0
    for word in goal_words:
        total += max(_word_match(word, cand) for cand in candidate_words)
    return total / len(goal_words)


def fuzzy_goal_score(goal_text, candidate_text):
    """How well a goal phrase matches a known goal name, 0..1.

    Receives: the goal as typed ("But AI Enginer") and one known
    goal name ("AI Engineer", or a keyword like "ai engineering").
    Returns: the best phrase score over the goal as typed and with
    up to 2 stray LEADING words dropped ("But AI Enginer" -> "AI
    Enginer"), so a stray word at the front ("But", "please") never
    blocks a match. A dropped variant must still hold at least 2
    words — dropping to a single word ("Enginer") would match
    every *-engineer goal at 0.8 and destroy the margin that keeps
    ambiguous goals unmatched (a one-word goal on its own is
    scored as-is instead).
    """
    goal_words = _goal_words(goal_text)
    candidate_words = _goal_words(candidate_text)
    if not goal_words or not candidate_words:
        return 0.0
    best = 0.0
    for drop in range(3):
        words = goal_words[drop:]
        if not words:
            break
        if len(words) < 2 and len(goal_words) > 1:
            break  # too short to tell goals apart — stop dropping
        best = max(best, _phrase_match_score(words, candidate_words))
    return best

_CACHE = {}  # key -> snapshot dict (loaded once per process)


def stored_snapshot(key):
    """The stored admin roadmap for a key, as a snapshot dict.

    Receives: a key like "quantum-computing". Returns: a snapshot
    shaped exactly like a vendored file {key, title, source_url,
    topics: [{title, subtopics: [{title}], links: [...]}]}, built
    from the ACTIVE StandardRoadmap row — or None when there is no
    such row. Read FRESH on every call and never cached: an admin
    edit or deactivation must show at once, and the per-process
    _CACHE below holds vendored files only. Never raises: no table
    yet, or any database error, reads as None. A video link is
    kept only when it is a real youtube.com/watch URL; a doc link
    only when it starts with https:// — never an invented link.
    """
    try:
        from roadmaps.models import StandardRoadmap

        row = StandardRoadmap.objects.filter(
            key=key, is_active=True).first()
    except Exception:
        return None
    if row is None:
        return None
    topics = []
    for milestone in (row.milestones or []):
        if not isinstance(milestone, dict):
            continue
        for item in milestone.get("items") or []:
            if not isinstance(item, dict):
                continue
            subs = item.get("subtopics")
            sub_list = []
            if isinstance(subs, list):
                sub_list = [{"title": str(sub).strip()}
                            for sub in subs if str(sub or "").strip()]
            links = []
            video_url = (item.get("video_url") or "").strip()
            if video_url and "youtube.com/watch" in video_url:
                links.append({
                    "title": item.get("video_title") or "Video",
                    "url": video_url, "kind": "video"})
            doc_url = (item.get("doc_url") or "").strip()
            if doc_url.startswith("http://") \
                    or doc_url.startswith("https://"):
                links.append({
                    "title": item.get("doc_title") or "Guide",
                    "url": doc_url, "kind": "article"})
            topics.append({
                "title": (item.get("title") or "").strip(),
                "subtopics": sub_list,
                "links": links,
            })
    return {
        "key": row.key,
        "title": row.title,
        "source_url": (row.sources or {}).get("roadmap_sh", ""),
        "topics": topics,
        "vendored_at": "",
    }


def stored_roadmaps():
    """The active stored roadmaps: [{key, title, keywords}].

    Receives: nothing. Returns: one small dict per active
    StandardRoadmap row, in key order — the list find_roadmap
    matches stored keywords against. Never raises: database
    trouble reads as [].
    """
    try:
        from roadmaps.models import StandardRoadmap

        return [{"key": row.key, "title": row.title,
                 "keywords": list(row.keywords or [])}
                for row in StandardRoadmap.objects.filter(
                    is_active=True).order_by("key")]
    except Exception:
        return []


def _words(text):
    """Lowercase word tokens of a text, stop-words dropped."""
    found = re.findall(r"[a-z0-9][a-z0-9+#.]*", (text or "").lower())
    return [word for word in found if word not in _STOPWORDS]


def _load(key):
    """Load one snapshot (cached), or None when missing.

    A vendored file wins for its key: the 13 vendored snapshots
    are the pinned roadmap.sh content (search and grounding tests
    pin their exact topic order), so a stored row never shadows
    one — the file is cached per process, as before. A key with NO
    vendored file (an admin upload) reads its ACTIVE stored row
    instead, fresh on every call and never cached, so an edit or
    a deactivation shows at once. Never raises on a missing file.
    """
    if key in _CACHE:
        return _CACHE[key]
    path = _DIR / f"{key}.json"
    if not path.exists():
        # No vendored file — an admin-uploaded stored roadmap, if
        # one is active. Not cached (see stored_snapshot).
        return stored_snapshot(key)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    _CACHE[key] = data
    return data


def available_keys():
    """The vendored roadmap keys + active stored keys, sorted."""
    try:
        keys = {path.stem for path in _DIR.glob("*.json")}
    except OSError:
        keys = set()
    try:
        keys |= {row["key"] for row in stored_roadmaps()}
    except Exception:
        pass
    return sorted(keys)


def list_roadmaps():
    """One-line summary of every vendored roadmap (for tests/admin).

    Receives: nothing. Returns: [{key, title, source_url,
    topics, subtopics, vendored_at}] — no node detail, so it is
    cheap to call. The 13 vendored summaries come first, in file
    order; stored roadmaps with NO vendored file (admin uploads)
    are appended, counted from their stored milestones. A stored
    row never replaces a vendored summary for the same key, so the
    vendored counts stay exactly as vendored.
    """
    out = []
    for key in available_keys():
        data = _load(key)
        if data is None:
            continue
        topics = data.get("topics") or []
        out.append({
            "key": key,
            "title": data.get("title", ""),
            "source_url": data.get("source_url", ""),
            "topics": len(topics),
            "subtopics": sum(len(t.get("subtopics") or [])
                             for t in topics),
            "vendored_at": data.get("vendored_at", ""),
        })
    return out


# Goal words -> vendored key. The same phrases the curated
# templates match on (agents/roadmap_engine.TEMPLATES keywords),
# plus the extra roles that only exist as vendored roadmaps.
# A goal that matches nothing here reads as "no vendored roadmap".
_GOAL_WORDS = (
    (("frontend", "front-end", "front end"), "frontend"),
    (("backend", "back-end", "back end"), "backend"),
    (("data analyst", "data analysis"), "data_analyst"),
    (("ui/ux", "ui ux", "ux design", "ux designer", "ui designer",
      "product design"), "ui_ux"),
    (("devops", "dev ops"), "devops"),
    (("ai engineer", "ai engineering"), "ai_engineer"),
    (("machine learning", "ml engineer"), "ml_engineer"),
    (("data science", "data scientist", "ai and data scientist"),
     "data_science"),
    (("cyber security", "cybersecurity", "cyber-security",
      "security engineer", "penetration tester", "ethical hacker"),
     "cyber_security"),
    (("full stack", "full-stack", "fullstack"), "full_stack"),
    (("android",), "android"),
    (("qa engineer", "qa", "quality assurance", "software tester",
      "test engineer"), "qa"),
    (("technical writer", "technical writing"), "technical_writer"),
)


def find_roadmap(goal_text):
    """The vendored roadmap.sh snapshot for a goal, or None.

    Receives: goal text like "Frontend Developer". Returns: the
    snapshot dict (key, title, topics with sub-topics and links),
    or None when no vendored roadmap matches the goal. The match
    is by phrase, longest phrase first within a group — "data
    science" must not fall through to "data analyst". When no
    phrase matches exactly, a typo-tolerant match is tried
    (fuzzy_goal_score, same rule as the curated templates): "But
    AI Enginer" still finds the AI Engineer snapshot, but a goal
    equally close to two snapshots ("engineer" alone) matches
    nothing — the caller asks the user instead of building the
    wrong roadmap. When no vendored snapshot matches at all, the
    ACTIVE stored roadmaps are tried the same way (their admin-set
    keywords, then a typo-tolerant match over keywords + title) —
    so an uploaded roadmap is found by the goal it was uploaded
    for, even though it has no vendored file.
    """
    lowered = (goal_text or "").lower()
    if not lowered.strip():
        return None
    for phrases, key in _GOAL_WORDS:
        if any(phrase in lowered for phrase in phrases):
            return _load(key)
    found = _find_roadmap_fuzzy(goal_text)
    if found is not None:
        return found
    return _find_stored_roadmap(goal_text)


def _find_stored_roadmap(goal_text):
    """The stored admin roadmap for a goal, or None. Never raises.

    Receives: goal text with no vendored match. Returns: the
    stored snapshot whose keywords (or title) match best — an
    exact keyword phrase in the goal wins outright; otherwise the
    typo-tolerant rule (FUZZY_MIN_SCORE + FUZZY_MIN_MARGIN, over
    the stored rows only, since the vendored pool already said
    no). A goal equally close to two stored rows matches nothing.
    """
    try:
        lowered = (goal_text or "").lower()
        rows = stored_roadmaps()
        for row in rows:
            if any((word or "").strip()
                   and (word or "").lower() in lowered
                   for word in row.get("keywords") or []):
                return stored_snapshot(row["key"])
        scored = []
        for row in rows:
            names = [row.get("title", "")]
            names.extend(row.get("keywords") or [])
            best = max((fuzzy_goal_score(goal_text, name)
                        for name in names if name), default=0.0)
            scored.append((best, row["key"]))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        if not scored:
            return None
        best = scored[0][0]
        second = scored[1][0] if len(scored) > 1 else 0.0
        if best >= FUZZY_MIN_SCORE and best - second >= FUZZY_MIN_MARGIN:
            return stored_snapshot(scored[0][1])
    except Exception:
        return None
    return None


def _find_roadmap_fuzzy(goal_text):
    """Typo-tolerant vendored match, or None. Never raises.

    Receives: goal text with no exact phrase match. Returns: the
    snapshot whose phrases/title score highest by fuzzy_goal_score
    — only when the best score reaches FUZZY_MIN_SCORE and beats
    the runner-up by FUZZY_MIN_MARGIN. A goal that is genuinely
    unknown, or equally close to two roadmaps, returns None.
    """
    try:
        scored = []
        for phrases, key in _GOAL_WORDS:
            snapshot = _load(key)
            names = list(phrases)
            if snapshot is not None and snapshot.get("title"):
                names.append(snapshot["title"])
            best = max((fuzzy_goal_score(goal_text, name)
                        for name in names), default=0.0)
            scored.append((best, key))
        scored.sort(key=lambda row: (-row[0], row[1]))
        if not scored:
            return None
        best = scored[0][0]
        second = scored[1][0] if len(scored) > 1 else 0.0
        if best >= FUZZY_MIN_SCORE and best - second >= FUZZY_MIN_MARGIN:
            return _load(scored[0][1])
    except Exception:
        return None
    return None


def find_roadmap_key(goal_text):
    """The vendored key for a goal, or None (find_roadmap's key)."""
    snapshot = find_roadmap(goal_text)
    return snapshot.get("key") if snapshot else None


def search_nodes(roadmap_key, query, limit=5):
    """Rank a vendored roadmap's nodes for a query.

    Receives: a vendored key (e.g. "frontend"), a query like
    "React hooks", and how many nodes to return. Returns: a list
    of {topic, subtopics, links, score} in rank order — the topic
    title, its sub-topic titles in roadmap.sh order, its real
    resource links (video/article, as vendored), and the BM25-style
    score. A topic matches on its own title AND its sub-topics'
    titles, so "HTTP" finds the Internet topic even though the word
    sits in a sub-topic. An empty query returns the first topics
    in roadmap order (score 0.0). Never raises.
    """
    data = _load(roadmap_key) if roadmap_key else None
    if data is None:
        return []
    topics = data.get("topics") or []
    query_words = _words(query)
    # Each topic is one document: its title + its sub-topic titles.
    docs = []
    for topic in topics:
        text = topic.get("title", "") + " " + " ".join(
            sub.get("title", "") for sub in topic.get("subtopics") or [])
        docs.append(_words(text))
    avg_len = (sum(len(d) for d in docs) / len(docs)) if docs else 1.0
    # Document frequency per word, for the IDF part.
    doc_freq = {}
    for doc in docs:
        for word in set(doc):
            doc_freq[word] = doc_freq.get(word, 0) + 1
    ranked = []
    for position, topic in enumerate(topics):
        if not query_words:
            score = 0.0
        else:
            # BM25-style score (k1=1.2, b=0.75): term frequency,
            # saturated and length-normalised, times inverse
            # document frequency — a word in every node is worth
            # almost nothing, a rare word is worth a lot.
            score = 0.0
            counts = {}
            for word in docs[position]:
                counts[word] = counts.get(word, 0) + 1
            doc_len = len(docs[position])
            for word in set(query_words):
                freq = counts.get(word, 0)
                if not freq:
                    continue
                dfreq = doc_freq.get(word, 1)
                idf = math.log(1.0 + (len(docs) - dfreq + 0.5)
                               / (dfreq + 0.5))
                denom = freq + 1.2 * (1 - 0.75 + 0.75 * doc_len
                                      / max(avg_len, 1))
                score += idf * (freq * 2.2) / denom
        ranked.append((score, position, topic))
    # Best score first; ties keep roadmap.sh order (position).
    ranked.sort(key=lambda row: (-row[0], row[1]))
    out = []
    for score, _position, topic in ranked[:max(1, int(limit))]:
        if query_words and score <= 0:
            continue  # a query with no match returns nothing
        out.append({
            "topic": topic.get("title", ""),
            "subtopics": [sub.get("title", "")
                          for sub in topic.get("subtopics") or []],
            "links": list(topic.get("links") or []),
            "score": round(score, 3),
        })
    return out


def roadmap_topics_in_order(goal_text, limit=None):
    """Every topic of the vendored roadmap for a goal, in order.

    Receives: goal text + an optional cap. Returns: a list of
    {topic, subtopics, links} in roadmap.sh order — the grounding
    the engine feeds to the LLM, and the base the offline build
    assembles from. [] when no vendored roadmap matches the goal.
    """
    snapshot = find_roadmap(goal_text)
    if snapshot is None:
        return []
    topics = []
    for topic in snapshot.get("topics") or []:
        topics.append({
            "topic": topic.get("title", ""),
            "subtopics": [sub.get("title", "")
                          for sub in topic.get("subtopics") or []],
            "links": list(topic.get("links") or []),
        })
    return topics[:limit] if limit else topics


def grounding_text(goal_text, query="", limit=8):
    """Short grounding text for an LLM prompt, from vendored nodes.

    Receives: goal text + an optional query (a milestone title, or
    ""). Returns: plain lines like "Topic: Sub-topic, Sub-topic
    (links: title — url)". With a query it returns the best-ranked
    nodes; without one it returns the first topics in order. "" when
    no vendored roadmap matches — the caller then prompts without
    grounding instead of inventing any.
    """
    snapshot = find_roadmap(goal_text)
    if snapshot is None:
        return ""
    if (query or "").strip():
        nodes = search_nodes(snapshot.get("key"), query, limit=limit)
    else:
        nodes = roadmap_topics_in_order(goal_text, limit=limit)
    lines = []
    for node in nodes:
        line = node["topic"]
        if node.get("subtopics"):
            line += ": " + ", ".join(node["subtopics"])
        if node.get("links"):
            bits = []
            for link in node["links"][:2]:
                bits.append(f"{link.get('title', '')} — "
                            f"{link.get('url', '')}")
            line += " (resources: " + "; ".join(bits) + ")"
        lines.append(line)
    return "\n".join(lines)


def video_url_for_topic(goal_text, topic_title):
    """A REAL YouTube URL for a topic, or None.

    Receives: goal text + a topic title. Returns: the vendored
    video link (a youtube.com/watch URL published by roadmap.sh's
    own content) for the best-matching topic, or None when the
    vendored data has no video for it. Only this — a link that came
    from the vendored content — may ever be embedded as video_url.
    """
    snapshot = find_roadmap(goal_text)
    if snapshot is None:
        return None
    wanted = (topic_title or "").strip().lower()
    best = None
    for topic in snapshot.get("topics") or []:
        title = (topic.get("title") or "").strip().lower()
        if title == wanted:
            best = topic
            break
        if wanted and (wanted in title or title in wanted) \
                and best is None:
            best = topic
    if best is None:
        return None
    for link in best.get("links") or []:
        url = (link.get("url") or "").strip()
        if link.get("kind") == "video" \
                and "youtube.com/watch" in url:
            return url
    return None
