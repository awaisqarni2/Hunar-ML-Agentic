# Hunar roadmap knowledge (RAG) — vendored roadmap.sh snapshots

## The decision

- **Storage: vendored JSON files in this repo** (`roadmaps/*.json`, one
  file per roadmap, plus `MANIFEST.json`).
- **Retrieval: a LOCAL keyword/BM25-style retriever** over those files
  (`retrieve.py` — pure Python, no dependencies).
- **No embeddings, no external API key, no runtime scraping, no fetch
  at request time** — deterministic and fully offline. A build works
  exactly the same with no LLM key at all.

The only network use is `refresh.py`, run by hand when the snapshots
need refreshing. It re-downloads the public roadmap.sh structure
(`https://roadmap.sh/<slug>.json` — the live JSON the roadmap.sh site
itself serves) and the per-topic resource links from the public
content repo (`nilbuild/developer-roadmap`,
`roadmaps/<slug>/content/<topic>@<node-id>.md`).

## What the repo used to publish

Verified live on 23 Nov 2026: the old layout the task brief named
(`kamranahmedse/developer-roadmap`, `src/data/roadmaps/*.json`) no
longer exists. The repo moved to `nilbuild/developer-roadmap`, its
root now holds `roadmaps/<slug>/content/<topic>@<node-id>.md` (one
Markdown file per topic, with a "Visit the following resources"
section), and the roadmap structure itself is served by the site as
`https://roadmap.sh/<slug>.json` (nodes with x/y positions + edges
from a topic to its sub-topics). The snapshots are stripped from
that JSON, so they keep the real roadmap.sh topics, sub-topics and
order — and only the resource links from the content files.

## Files

- `roadmaps/<key>.json` — one snapshot per roadmap: `{key,
  roadmap_sh_slug, title, description, source_url, source_json_url,
  content_repo, vendored_at, topics: [{id, title, slug, links:
  [{title, url, kind}], subtopics: [{id, title, slug, links}]}]}`.
  A link with `kind: "video"` and a `youtube.com/watch` URL is a
  real YouTube video published by roadmap.sh's own content — the
  only videos the engine may ever embed (see the video rule below).
- `MANIFEST.json` — what was vendored, from where, and when.
- `retrieve.py` — `find_roadmap(goal_text)`, `search_nodes(key,
  query, limit)`, `roadmap_topics_in_order(goal_text)`,
  `grounding_text(goal_text, query)`, `video_url_for_topic(...)`.
- `refresh.py` — re-downloads everything (`python
  backend/knowledge/refresh.py`).

## Video rule (hard)

Only a REAL YouTube URL that roadmap.sh's own content published may
be embedded as `video_url`. Everything else gets `video_url: null`
plus a YouTube search link at display time. Nothing in this folder
— or anywhere in Hunar — ever invents a video URL.

## Refresh

```bash
python backend/knowledge/refresh.py   # from the repo root
```

It prints one line per roadmap (topics / sub-topics / links) and
rewrites `MANIFEST.json`. A failed topic file is skipped (that node
just has no links); only a failed roadmap JSON stops the run.
