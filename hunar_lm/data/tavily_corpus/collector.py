"""Resumable Tavily/ddgs corpus collector (raw unstructured context only; never Tavily `answer`)."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from hunar_lm.data.split_guard import (
    HELD_OUT_TEST_DOC_ALIASES,
    HELD_OUT_TEST_TRACKS,
    HELD_OUT_VAL_DOC_ALIASES,
    HELD_OUT_VAL_TRACKS,
)
from hunar_lm.rag.cache import MultiLayerCache
from hunar_lm.rag.index import OfflineRAGIndex
from tools.tavily_tool import (
    TavilyCreditTracker,
    ddgs_search_with_extract,
    tavily_extract,
    tavily_search,
)

DEFAULT_KB_JSON = ROOT / "hunar_lm" / "data" / "verified_kb_v3.json"
DEFAULT_UNSEEN_JSON = ROOT / "hunar_lm" / "eval" / "unseen_goals.json"
DEFAULT_SCRAPED_JSONL = ROOT / "hunar_lm" / "data" / "scraped_web_knowledge.jsonl"
CORPUS_DIR = Path(__file__).resolve().parent
DEFAULT_RAW_CORPUS_JSONL = CORPUS_DIR / "raw_corpus.jsonl"
DEFAULT_COVERAGE_REPORT = CORPUS_DIR / "corpus_coverage_report.json"
DEFAULT_PROGRESS_DB = ROOT / "hunar_lm" / "data" / "tavily_corpus_progress.sqlite3"

QUERY_FAMILIES = (
    "goal_roadmap",
    "module_syllabus",
    "module_beginner_to_advanced",
    "topic_tutorial",
    "job_requirements",
    "career_switch_story",
    "topic_mistakes",
    "topic_latest",
)


def _en(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("en") or v.get("ur_rom") or "").strip()
    return str(v or "").strip()


def _track_split(track_id: str) -> str:
    tid = str(track_id or "").lower().strip()
    if tid in HELD_OUT_TEST_DOC_ALIASES or tid in set(HELD_OUT_TEST_TRACKS):
        return "test"
    if tid in HELD_OUT_VAL_DOC_ALIASES or tid in set(HELD_OUT_VAL_TRACKS):
        return "val"
    if tid.startswith("unseen_"):
        return "unseen"
    return "train"


def build_query_plan(
    *,
    kb_path: str | Path = DEFAULT_KB_JSON,
    unseen_path: str | Path = DEFAULT_UNSEEN_JSON,
) -> list[dict[str, Any]]:
    """Build deterministic multi-family search jobs across KB roadmaps + unseen goals with split tags."""
    kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
    unseen = json.loads(Path(unseen_path).read_text(encoding="utf-8")) if Path(unseen_path).exists() else []
    jobs: list[dict[str, Any]] = []

    for rm in kb.get("roadmaps", []):
        tid = str(rm.get("id") or "")
        goal = _en(rm.get("title")) or tid
        split = _track_split(tid)
        jobs.append({"split": split, "track_id": tid, "goal": goal, "family": "goal_roadmap", "query": f"{goal} roadmap"})
        jobs.append({"split": split, "track_id": tid, "goal": goal, "family": "job_requirements", "query": f"{goal} job requirements skills"})
        jobs.append({"split": split, "track_id": tid, "goal": goal, "family": "career_switch_story", "query": f"{goal} how I became career switch"})

        for ph in (rm.get("phases") or [])[:2]:
            for mod in (ph.get("modules") or [])[:2]:
                m_title = _en(mod.get("title"))
                if not m_title:
                    continue
                jobs.append({"split": split, "track_id": tid, "goal": goal, "module": m_title, "family": "module_syllabus", "query": f"{m_title} for {goal} syllabus"})
                jobs.append({"split": split, "track_id": tid, "goal": goal, "module": m_title, "family": "module_beginner_to_advanced", "query": f"what to learn in {m_title} beginner to advanced"})
                topics = mod.get("topics") or []
                if topics:
                    t_title = _en(topics[0].get("title") if isinstance(topics[0], dict) else topics[0])
                    if t_title:
                        jobs.append({"split": split, "track_id": tid, "goal": goal, "module": m_title, "topic": t_title, "family": "topic_tutorial", "query": f"{t_title} tutorial explained"})
                        jobs.append({"split": split, "track_id": tid, "goal": goal, "module": m_title, "topic": t_title, "family": "topic_mistakes", "query": f"{t_title} common mistakes"})
                        jobs.append({"split": split, "track_id": tid, "goal": goal, "module": m_title, "topic": t_title, "family": "topic_latest", "query": f"{t_title} latest"})

    for u in unseen:
        uid = str(u.get("id") or "")
        goal = str(u.get("goal") or uid)
        m_title = str(u.get("module_title") or "")
        jobs.append({"split": "unseen", "track_id": uid, "goal": goal, "family": "goal_roadmap", "query": f"{goal} roadmap"})
        if m_title:
            jobs.append({"split": "unseen", "track_id": uid, "goal": goal, "module": m_title, "family": "module_syllabus", "query": f"{m_title} for {goal} syllabus"})

    return jobs


def _job_key(job: dict[str, Any]) -> str:
    sig = f"{job.get('split')}|{job.get('track_id')}|{job.get('family')}|{job.get('query', '').lower().strip()}"
    return hashlib.sha1(sig.encode("utf-8")).hexdigest()[:24]


class CorpusProgressStore:
    """Resumable SQLite progress store for corpus collection."""

    def __init__(self, db_path: str | Path = DEFAULT_PROGRESS_DB) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS corpus_jobs (
                    job_key TEXT PRIMARY KEY,
                    split TEXT NOT NULL,
                    track_id TEXT NOT NULL,
                    family TEXT NOT NULL,
                    query TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_count INTEGER NOT NULL,
                    credits_used INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def is_done(self, job_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT status FROM corpus_jobs WHERE job_key = ?", (job_key,)).fetchone()
        return bool(row and row[0] == "done")

    def mark_done(
        self,
        job: dict[str, Any],
        *,
        provider: str,
        result_count: int,
        credits_used: int = 0,
    ) -> None:
        now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO corpus_jobs (
                    job_key, split, track_id, family, query, provider, status, result_count, credits_used, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'done', ?, ?, ?)
                ON CONFLICT(job_key) DO UPDATE SET
                    provider=excluded.provider,
                    status=excluded.status,
                    result_count=excluded.result_count,
                    credits_used=excluded.credits_used,
                    updated_at=excluded.updated_at
                """,
                (
                    _job_key(job),
                    str(job.get("split") or "train"),
                    str(job.get("track_id") or ""),
                    str(job.get("family") or ""),
                    str(job.get("query") or ""),
                    provider,
                    int(result_count),
                    int(credits_used),
                    now,
                ),
            )


def _strip_answer_and_secrets(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clean: list[dict[str, Any]] = []
    for r in results or []:
        if not isinstance(r, dict):
            continue
        url = str(r.get("url") or "").strip()
        if not url:
            continue
        clean.append(
            {
                "title": str(r.get("title") or "").strip(),
                "url": url,
                "content": str(r.get("content") or "").strip(),
                "score": float(r.get("score") or 0.0),
                "raw_content": r.get("raw_content"),
            }
        )
    return clean


def ingest_existing_scraped_docs(
    *,
    scraped_path: str | Path = DEFAULT_SCRAPED_JSONL,
    output_jsonl: str | Path = DEFAULT_RAW_CORPUS_JSONL,
    progress_db: str | Path = DEFAULT_PROGRESS_DB,
) -> int:
    """Import existing scraped_web_knowledge.jsonl into normalized split-tagged raw_corpus.jsonl rows."""
    src = Path(scraped_path)
    out_p = Path(output_jsonl)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        return 0

    store = CorpusProgressStore(progress_db)
    existing_keys: set[str] = set()
    if out_p.exists():
        for line in out_p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    existing_keys.add(json.loads(line).get("job_key", ""))
                except Exception:
                    pass

    added = 0
    lines_to_append: list[str] = []
    for raw_line in src.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        doc = json.loads(raw_line)
        trk = str(doc.get("track") or "general").strip()
        split = _track_split(trk)
        query = f"{doc.get('topic') or doc.get('title') or trk} explained"
        job = {"split": split, "track_id": trk, "goal": trk, "family": "existing_scrape", "query": query}
        jkey = _job_key(job)
        if jkey in existing_keys or store.is_done(jkey):
            continue
        rec = {
            "job_key": jkey,
            "split": split,
            "track_id": trk,
            "goal": trk,
            "family": "existing_scrape",
            "query": query,
            "params": {"source": "scraped_web_knowledge"},
            "source_provider": "existing_scrape",
            "fetched_at": str(doc.get("fetched_at") or "2026-12-01T00:00:00Z"),
            "results": [
                {
                    "title": str(doc.get("title") or "").strip(),
                    "url": str(doc.get("url") or "").strip(),
                    "content": str(doc.get("summary") or "").strip(),
                    "score": 0.8,
                    "raw_content": "\n".join(doc.get("headings") or []) + "\n" + str(doc.get("summary") or ""),
                }
            ],
        }
        lines_to_append.append(json.dumps(rec, ensure_ascii=False))
        store.mark_done(job, provider="existing_scrape", result_count=1, credits_used=0)
        existing_keys.add(jkey)
        added += 1

    if lines_to_append:
        with out_p.open("a", encoding="utf-8") as fh:
            for ln in lines_to_append:
                fh.write(ln + "\n")
    return added


def compute_corpus_coverage_report(
    corpus_jsonl: str | Path = DEFAULT_RAW_CORPUS_JSONL,
    *,
    report_path: str | Path | None = DEFAULT_COVERAGE_REPORT,
    credits_used_run: int = 0,
) -> dict[str, Any]:
    """Summarize collected corpus records: queries, results per roadmap, empty results, dupes, avg length, credits."""
    p = Path(corpus_jsonl)
    rows: list[dict[str, Any]] = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))

    by_split: Counter[str] = Counter()
    by_provider: Counter[str] = Counter()
    per_roadmap_results: Counter[str] = Counter()
    empty_results = 0
    seen_urls: set[str] = set()
    dup_urls = 0
    content_lengths: list[int] = []

    for row in rows:
        sp = str(row.get("split") or "train")
        prov = str(row.get("source_provider") or "unknown")
        trk = str(row.get("track_id") or "unknown")
        res_list = row.get("results") or []
        by_split[sp] += 1
        by_provider[prov] += 1
        per_roadmap_results[trk] += len(res_list)
        if not res_list:
            empty_results += 1
        for r in res_list:
            url = str(r.get("url") or "").lower().rstrip("/")
            if url:
                if url in seen_urls:
                    dup_urls += 1
                seen_urls.add(url)
            txt = str(r.get("raw_content") or r.get("content") or "")
            content_lengths.append(len(txt))

    avg_len = round(sum(content_lengths) / max(1, len(content_lengths)), 1)
    report = {
        "total_records": len(rows),
        "unique_urls": len(seen_urls),
        "duplicate_url_hits": dup_urls,
        "empty_result_queries": empty_results,
        "avg_content_chars": avg_len,
        "credits_used_this_run": int(credits_used_run),
        "by_split": dict(sorted(by_split.items())),
        "by_provider": dict(sorted(by_provider.items())),
        "roadmaps_covered": len(per_roadmap_results),
        "results_per_roadmap_sample": dict(per_roadmap_results.most_common(15)),
    }
    if report_path is not None:
        rp = Path(report_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def collect_tavily_corpus(
    *,
    jobs: list[dict[str, Any]] | None = None,
    max_credits: int = 30,
    max_ddgs_queries: int = 30,
    output_jsonl: str | Path = DEFAULT_RAW_CORPUS_JSONL,
    progress_db: str | Path = DEFAULT_PROGRESS_DB,
    report_path: str | Path = DEFAULT_COVERAGE_REPORT,
    ingest_scraped: bool = True,
    tavily_fn: Any = None,
    extract_fn: Any = None,
    ddgs_fn: Any = None,
    allow_dotenv_fallback: bool = True,
) -> dict[str, Any]:
    """Resumable corpus collector: uses Tavily within credit cap, then falls back cleanly to ddgs."""
    if ingest_scraped:
        ingest_existing_scraped_docs(output_jsonl=output_jsonl, progress_db=progress_db)

    all_jobs = jobs if jobs is not None else build_query_plan()
    store = CorpusProgressStore(progress_db)
    cache = MultiLayerCache()
    rag = OfflineRAGIndex()
    tracker = TavilyCreditTracker(daily_limit=max_credits, monthly_limit=max(max_credits, 900))

    # Interleave splits evenly so train, val, test, and unseen all get coverage inside bounded budgets
    ordered_jobs: list[dict[str, Any]] = []
    buckets: dict[str, list[dict[str, Any]]] = {}
    for j in all_jobs:
        buckets.setdefault(j["split"], []).append(j)
    idx = 0
    while True:
        added_any = False
        for sp in ("train", "val", "test", "unseen"):
            b = buckets.get(sp) or []
            if idx < len(b):
                ordered_jobs.append(b[idx])
                added_any = True
        if not added_any:
            break
        idx += 1

    out_p = Path(output_jsonl)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    credits_used_run = 0
    ddgs_used_run = 0
    new_records = 0

    for job in ordered_jobs:
        jkey = _job_key(job)
        if store.is_done(jkey):
            continue

        q = job["query"]
        provider = ""
        cleaned_results: list[dict[str, Any]] = []
        cost = 0
        topic_mode = "news" if job.get("family") == "topic_latest" else "general"
        params = {"max_results": 4, "search_depth": "basic", "topic": topic_mode, "include_raw_content": False}

        # Try Tavily while under run credit budget
        if credits_used_run < max_credits:
            if tavily_fn is not None:
                res = tavily_fn(q, **params)
            else:
                res = tavily_search(
                    q,
                    search_depth="basic",
                    max_results=4,
                    topic=topic_mode,
                    include_raw_content=False,
                    cache=cache,
                    rag_index=rag,
                    credit_tracker=tracker,
                    allow_dotenv_fallback=allow_dotenv_fallback,
                )
            if res.get("ok") and res.get("data"):
                provider = "tavily"
                cost = int(res.get("credits_used") or 0)
                credits_used_run += cost
                cleaned_results = _strip_answer_and_secrets(res["data"])

                # 1 extract call for best URL on syllabus/roadmap queries when budget permits
                if (
                    cleaned_results
                    and job.get("family") in ("goal_roadmap", "module_syllabus")
                    and (credits_used_run + 1) <= max_credits
                ):
                    top_url = cleaned_results[0]["url"]
                    ext_res = (
                        extract_fn([top_url])
                        if extract_fn is not None
                        else tavily_extract(
                            [top_url],
                            cache=cache,
                            rag_index=rag,
                            credit_tracker=tracker,
                            allow_dotenv_fallback=allow_dotenv_fallback,
                        )
                    )
                    if ext_res.get("ok") and ext_res.get("data"):
                        ext_cost = int(ext_res.get("credits_used") or 0)
                        credits_used_run += ext_cost
                        cost += ext_cost
                        ext_map = {x["url"]: x.get("raw_content") for x in ext_res["data"] if x.get("url")}
                        for item in cleaned_results:
                            if item["url"] in ext_map and ext_map[item["url"]]:
                                item["raw_content"] = ext_map[item["url"]]

        # Fallback to ddgs + trafilatura when Tavily budget exhausted/unavailable
        if not cleaned_results and ddgs_used_run < max_ddgs_queries:
            d_res = (
                ddgs_fn(q)
                if ddgs_fn is not None
                else ddgs_search_with_extract(q, max_results=4, extract_top=1, cache=cache, rag_index=rag)
            )
            ddgs_used_run += 1
            if d_res.get("ok") and d_res.get("data"):
                provider = "ddgs"
                cleaned_results = _strip_answer_and_secrets(d_res["data"])
            else:
                provider = "empty"

        if not provider:
            # Both budgets exhausted -> stop cleanly for next resumable run
            break

        rec = {
            "job_key": jkey,
            "split": job["split"],
            "track_id": job["track_id"],
            "goal": job["goal"],
            "family": job["family"],
            "query": q,
            "params": params,
            "source_provider": provider,
            "fetched_at": datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": cleaned_results,
        }
        with out_p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        store.mark_done(job, provider=provider, result_count=len(cleaned_results), credits_used=cost)
        new_records += 1

    report = compute_corpus_coverage_report(out_p, report_path=report_path, credits_used_run=credits_used_run)
    report["new_records_this_run"] = new_records
    report["ddgs_queries_this_run"] = ddgs_used_run
    return report


def load_corpus_by_split(corpus_jsonl: str | Path = DEFAULT_RAW_CORPUS_JSONL) -> dict[str, list[dict[str, Any]]]:
    """Load unstructured corpus records partitioned strictly by split (zero held-out leakage)."""
    by_split: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": [], "unseen": []}
    p = Path(corpus_jsonl)
    if not p.exists():
        return by_split
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        sp = str(row.get("split") or "train")
        by_split.setdefault(sp, []).append(row)
    return by_split


def main() -> None:
    parser = argparse.ArgumentParser(description="Resumable Tavily/ddgs unstructured corpus collector.")
    parser.add_argument("--max-credits", type=int, default=20)
    parser.add_argument("--max-ddgs-queries", type=int, default=20)
    parser.add_argument("--no-ingest-scraped", action="store_true", default=False)
    args = parser.parse_args()
    summary = collect_tavily_corpus(
        max_credits=args.max_credits,
        max_ddgs_queries=args.max_ddgs_queries,
        ingest_scraped=not args.no_ingest_scraped,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
