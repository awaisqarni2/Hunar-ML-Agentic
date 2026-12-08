# Hunar Scraper, Ranker, Selector & Link Verifier (`hunar_lm/scraper/`)

> **Educational & Research Notice (Terms & Fragility):** Web scraping and third-party metadata/transcript extraction can break whenever external websites or YouTube markup change, and automated scraping may conflict with third-party Terms of Service. Hunar uses these tools strictly for **BSIT Final Year Project (FYP) educational research** with zero commercial AI APIs and no API keys, caches verified results in SQLite for offline viva demos, **never downloads video files** (`skip_download=True`), checks `robots.txt` on web pages, and obeys rate delays, retries, and explicit timeouts.

---

## 1. Architecture & Tool Contract
Every scraping wrapper in `hunar_lm/scraper/tools.py` returns a standardized JSON-safe dictionary and never raises uncaught exceptions into callers or agents:

```json
{
  "ok": true,
  "data": "...",
  "source_urls": ["https://..."],
  "fetched_at": "2026-12-07T16:30:00Z",
  "error": ""
}
```

### Components
- **`tools.py`**:
  - `web_search`: DuckDuckGo search via `ddgs` with random polite delay, backoff retry, timeout, and SQLite cache.
  - `fetch_page`: `robots.txt`-checked page fetch + `trafilatura` main-text extraction (clean HTMLParser fallback) + deterministic text cleaning (`cleaner.py`).
  - `youtube_search` & `youtube_video_details`: Metadata & chapter inspection via `yt-dlp` (`skip_download=True`, `download=False`) — **video media is never downloaded**.
  - `youtube_transcript`: Fetches English captions via `youtube-transcript-api` and degrades cleanly (`ok=False, error="transcript_unavailable"`) when captions are disabled or blocked.
- **`cache.py` (`MediaCache`)**:
  - SQLite store at `hunar_lm/data/media_cache.sqlite3` with volatility-based TTLs: `high` (3 days), `medium` (14 days), `low` (30 days).
  - **`offline=True` guarantee:** Serves cached records with `fetched_at` timestamps regardless of TTL expiry and **never issues network requests**.
  - **Resumable progress (`enrichment_progress` table):** Saves completion state after every module and topic so interrupted runs pick up cleanly where they stopped.
- **`link_verifier.py`**:
  - `verify_video_url`: Verifies YouTube availability via oEmbed (stripping `&t=` chapter offsets cleanly).
  - `verify_doc_url`: Verifies documentation URLs via HTTP `HEAD` with ranged `GET` fallback (`Range: bytes=0-2048`) and `robots.txt` compliance. Drops dead URLs and stamps `verified_at` (ISO UTC).
- **`video_ranker.py`**:
  - Fast metadata pre-score (`pre_score_candidate`) narrows candidates before fetching video details & transcripts.
  - Explainable `score_video` scores `recency`, `popularity` (log10 views + like ratio), `channel_trust` (educational channel whitelist + anti-clickbait penalty), `transcript_coverage` (keyword overlap + density/minute, cleanly degrading when transcripts are unavailable), `structure` (chapters + pedagogical cues), and `duration_fit`, producing `score_breakdown` + a one-line `why`.
  - Diversity selector (`select_top_3_videos`) picks up to **3 distinct videos**: `best_overall`, `quick_overview` (`<= 18 min`), and `deep_dive` (`>= 18 min`), preferring different channels, rejecting near-duplicate titles, permitting topic chapter links (`&t=SECONDS`), capping global reuse, and **returning fewer than 3 rather than padding weak videos**.
- **`enrich_kb_media.py`**:
  - Reads `hunar_lm/data/verified_kb_v3.json` **strictly read-only** (asserting identical SHA-256 before and after).
  - Enriches selected tracks cleanly into a new output artifact: `hunar_lm/data/verified_kb_v4_media.json` + `hunar_lm/data/gate3_media_coverage_report.json`.

---

## 2. Running the 10-Roadmap Pilot

```powershell
# Online resumable run (pilot 10 tracks -> verified_kb_v4_media.json)
.\backend\.venv\Scripts\python.exe -m hunar_lm.scraper.enrich_kb_media --pilot10

# Strictly offline replay from SQLite cache (0 network calls)
.\backend\.venv\Scripts\python.exe -m hunar_lm.scraper.enrich_kb_media --pilot10 --offline
```
