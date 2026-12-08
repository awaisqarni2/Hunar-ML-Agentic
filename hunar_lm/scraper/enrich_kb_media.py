"""Gate 3 resumable KB media enricher (10-roadmap pilot -> verified_kb_v4_media.json).

Reads `verified_kb_v3.json` strictly read-only, enriches modules & topics with verified docs
(>= 2 per module) and up to 3 slot-diverse ranked & oEmbed-verified YouTube videos,
and writes `verified_kb_v4_media.json` + `gate3_media_coverage_report.json`.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .cache import MediaCache, utc_now_iso
from .cleaner import clean_text, is_valid_url
from .link_verifier import summarize_link_checks, verify_doc_url, verify_video_url
from .tools import fetch_page, web_search, youtube_search, youtube_transcript, youtube_video_details
from .video_ranker import (
    extract_matching_chapter_candidates,
    pre_score_candidate,
    score_video,
    select_top_3_videos,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "hunar_lm" / "data"
SOURCE_KB_JSON = DATA_DIR / "verified_kb_v3.json"
DEFAULT_OUT_KB_JSON = DATA_DIR / "verified_kb_v4_media.json"
DEFAULT_REPORT_JSON = DATA_DIR / "gate3_media_coverage_report.json"

PILOT_10_TRACKS: tuple[str, ...] = (
    "python_developer",
    "frontend_developer",
    "backend_developer",
    "data_analyst",
    "machine_learning_engineer",
    "ai_engineer",
    "devops_engineer",
    "cyber_security",
    "ux_design_research",
    "digital_marketing",
)


def _en(val: Any) -> str:
    if isinstance(val, dict):
        return str(val.get("en") or val.get("ur_rom") or "").strip()
    return str(val or "").strip()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _keywords_for(title: str, extra: str = "", goal: str = "") -> list[str]:
    words = re.findall(r"[A-Za-z0-9_+#.-]{2,}", f"{title} {extra} {goal}")
    stop = {"with", "from", "into", "core", "basics", "and", "the", "for", "developer", "engineer"}
    out: list[str] = []
    seen: set[str] = set()
    for w in words:
        wl = w.lower().strip(".")
        if len(wl) >= 2 and wl not in stop and wl not in seen:
            seen.add(wl)
            out.append(w.strip("."))
        if len(out) >= 8:
            break
    return out or [title]


def _enrich_module_docs(
    mod: dict[str, Any],
    goal_title: str,
    *,
    cache: MediaCache,
    offline: bool,
    doc_checks: list[dict[str, Any]],
    failures: list[str],
) -> list[dict[str, Any]]:
    """Verify existing module docs and discover extra official docs via ddgs so alive >= 2 when possible."""
    verified_docs: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for d in list(mod.get("docs") or []):
        if not isinstance(d, dict):
            continue
        url = str(d.get("url") or "").strip()
        if not is_valid_url(url) or url in seen_urls:
            continue
        seen_urls.add(url)
        chk = verify_doc_url(url, offline=offline, cache=cache)
        doc_checks.append(chk)
        if chk.get("alive"):
            entry = dict(d)
            entry["verified_at"] = chk["verified_at"]
            entry["verified"] = True
            verified_docs.append(entry)
        else:
            failures.append(f"dead_doc:{url}:{chk.get('error')}")

    if len(verified_docs) < 2 and not offline:
        mod_title = _en(mod.get("title"))
        queries = [
            f"{mod_title} {goal_title} official documentation tutorial",
            f"{mod_title} developer guide documentation",
        ]
        for q in queries:
            if len(verified_docs) >= 3:
                break
            sr = web_search(q, max_results=5, offline=offline, cache=cache)
            if not sr["ok"]:
                failures.append(f"web_search:{q}:{sr['error']}")
                continue
            for item in sr["data"]:
                if len(verified_docs) >= 3:
                    break
                cand_u = str(item.get("url") or "").strip()
                if not cand_u or cand_u in seen_urls:
                    continue
                seen_urls.add(cand_u)
                chk = verify_doc_url(cand_u, offline=offline, cache=cache)
                doc_checks.append(chk)
                if chk.get("alive"):
                    page_meta = fetch_page(cand_u, offline=offline, cache=cache)
                    doc_title = clean_text(
                        (page_meta["data"].get("title") if page_meta["ok"] else "") or item.get("title") or cand_u
                    )
                    verified_docs.append(
                        {
                            "title": doc_title[:140],
                            "url": cand_u,
                            "source": "web_discovered",
                            "verified": True,
                            "verified_at": chk["verified_at"],
                        }
                    )
    return verified_docs


def _clean_query_phrase(text: str) -> str:
    """Expand compact domain shorthand and strip punctuation clutter into crisp search terms."""
    s = str(text or "").strip()
    replacements = (
        (r"\bWCAG\s*AA/AAA\b", "WCAG web accessibility"),
        (r"\bWCAG\b", "WCAG web accessibility"),
        (r"\bIA\b", "information architecture"),
        (r"\bHappy/Sad\s*Flows\b", "user flows edge cases"),
        (r"\bCI/CD\b", "CI CD"),
        (r"\bOAuth/OIDC\b", "OAuth OIDC"),
        (r"\bCRO\b", "conversion rate optimization"),
        (r"\bICP\b", "ideal customer profile"),
        (r"\bUTM\b", "UTM parameters"),
        (r"\bKPI\b", "KPI metrics"),
        (r"\bRAG\b", "RAG retrieval augmented generation"),
        (r"\bLLM\b", "LLM"),
    )
    for pat, rep in replacements:
        s = re.sub(pat, rep, s, flags=re.IGNORECASE)
    s = re.sub(r"[&/,():;+|]+", " ", s)
    return " ".join(s.split()).strip()


def build_search_queries(title: str, context_title: str = "", *, is_module: bool = False) -> list[str]:
    """Generate 2-3 clean, distinct fallback YouTube search queries from dense/noisy curriculum titles."""
    t_clean = _clean_query_phrase(title)
    ctx_clean = _clean_query_phrase(context_title)

    # Trim context anchor to first 3 informative words so queries don't get over-constrained
    ctx_words = [w for w in ctx_clean.split() if w.lower() not in {"and", "the", "for", "with", "into"}]
    ctx_anchor = " ".join(ctx_words[:3])

    raw_clauses = [c.strip() for c in re.split(r"[,&/]+", str(title or "")) if c.strip()]
    first_clause = _clean_query_phrase(raw_clauses[0]) if raw_clauses else t_clean
    second_clause = _clean_query_phrase(raw_clauses[1]) if len(raw_clauses) > 1 else ""

    suffix = "course tutorial" if is_module else "tutorial"
    candidates = [
        " ".join(f"{t_clean} {ctx_anchor}".split()[:7]) + f" {suffix}",
        " ".join(f"{first_clause} {ctx_anchor} {suffix}".split()[:7]),
        (" ".join(f"{second_clause} {ctx_anchor} guide".split()[:7]) if second_clause else f"{first_clause} explained"),
        " ".join(f"{t_clean} explained".split()[:6]),
    ]

    queries: list[str] = []
    seen: set[str] = set()
    for q in candidates:
        qn = " ".join(q.split()).strip()
        if qn and qn.lower() not in seen:
            seen.add(qn.lower())
            queries.append(qn)
    return queries[:3]


def _rank_select_and_verify_videos(
    query: str | list[str],
    keywords: list[str],
    *,
    target_level: str,
    cache: MediaCache,
    offline: bool,
    global_reuse_counts: dict[str, int],
    video_checks: list[dict[str, Any]],
    transcript_stats: dict[str, int],
    failures: list[str],
    module_chapter_candidates: list[dict[str, Any]] | None = None,
    existing_recs: list[dict[str, Any]] | None = None,
    rate_limit_state: dict[str, Any] | None = None,
    max_search_candidates: int = 12,
    detail_top_k: int = 4,
    fetch_full_details: bool = True,
    min_quality: float = 0.36,
) -> list[dict[str, Any]]:
    """Multi-query search -> pre-score -> detail/transcript -> score -> diversity select -> oEmbed verify."""
    query_list = [query] if isinstance(query, str) else [q for q in query if str(q).strip()]
    scored_by_id: dict[str, dict[str, Any]] = {}
    for ex in existing_recs or []:
        vid_ex = str(ex.get("video_id") or "")
        if vid_ex:
            scored_by_id[vid_ex] = dict(ex)

    verified_recs: list[dict[str, Any]] = []
    dead_urls: set[str] = set()
    seen_cand_ids: set[str] = set(scored_by_id.keys())

    for q_idx, cur_query in enumerate(query_list):
        sr = youtube_search(cur_query, max_candidates=max_search_candidates, offline=offline, cache=cache)
        raw_cands = list(sr["data"]) if sr["ok"] else []
        if not sr["ok"]:
            failures.append(f"yt_search:{cur_query}:{sr['error']}")

        fresh_cands = [c for c in raw_cands if str(c.get("video_id") or "") not in seen_cand_ids]
        ranked_pre = sorted(
            fresh_cands,
            key=lambda c: pre_score_candidate(c, keywords, target_level=target_level),
            reverse=True,
        )[:detail_top_k]

        for cand in ranked_pre:
            vid = str(cand["video_id"])
            seen_cand_ids.add(vid)
            if fetch_full_details or int(cand.get("duration") or 0) <= 0:
                det_res = youtube_video_details(vid, offline=offline, cache=cache)
                merged = {**cand, **(det_res["data"] or {})} if det_res["ok"] else dict(cand)
            else:
                merged = dict(cand)

            transcript_stats["attempted"] += 1
            tx_res = youtube_transcript(vid, offline=offline, cache=cache, rate_limit_state=rate_limit_state)
            tx_text = str((tx_res["data"] or {}).get("text") or "") if tx_res["ok"] else ""
            if tx_text:
                transcript_stats["available"] += 1
            else:
                transcript_stats["unavailable"] += 1
                reason = str((tx_res.get("data") or {}).get("reason") or tx_res.get("error") or "other")
                if reason == "transcript_disabled":
                    transcript_stats["transcript_disabled"] = transcript_stats.get("transcript_disabled", 0) + 1
                elif reason == "no_english_transcript":
                    transcript_stats["no_english_transcript"] = transcript_stats.get("no_english_transcript", 0) + 1
                elif reason == "rate_limited":
                    transcript_stats["rate_limited"] = transcript_stats.get("rate_limited", 0) + 1
                else:
                    transcript_stats["other_unavailable"] = transcript_stats.get("other_unavailable", 0) + 1

            scored_by_id[vid] = score_video(
                merged,
                query_keywords=keywords,
                transcript_text=tx_text,
                target_level=target_level,
            )

        # Select top distinct candidates from cumulative pool and oEmbed-verify any unverified picks
        for _pass in range(2):
            remaining_scored = [s for s in scored_by_id.values() if s["url"] not in dead_urls]
            remaining_chapters = [c for c in (module_chapter_candidates or []) if c["url"] not in dead_urls]
            picks = select_top_3_videos(
                remaining_scored,
                min_quality=min_quality,
                global_reuse_counts=global_reuse_counts,
                module_chapter_candidates=remaining_chapters,
            )
            verified_recs = []
            any_dead = False
            for pick in picks:
                if pick.get("verified_at"):
                    verified_recs.append(pick)
                    continue
                vchk = verify_video_url(pick["url"], offline=offline, cache=cache)
                video_checks.append(vchk)
                if vchk.get("alive"):
                    pick["verified_at"] = vchk["verified_at"]
                    verified_recs.append(pick)
                else:
                    any_dead = True
                    dead_urls.add(pick["url"])
                    failures.append(f"dead_video:{pick['url']}:{vchk.get('error')}")
            if not any_dead:
                break

        # Stop trying broader fallback queries once we already achieved strong coverage
        needed = 3 if q_idx == 0 else 2
        if len(verified_recs) >= needed:
            break

    return verified_recs


def enrich_pilot_roadmaps(
    *,
    tracks: tuple[str, ...] = PILOT_10_TRACKS,
    source_kb_path: Path = SOURCE_KB_JSON,
    output_kb_path: Path = DEFAULT_OUT_KB_JSON,
    report_path: Path = DEFAULT_REPORT_JSON,
    cache_db_path: Path | None = None,
    offline: bool = False,
    retry_low_coverage: bool = False,
) -> dict[str, Any]:
    """Run resumable Gate 3 media enrichment on selected pilot tracks, keeping source_kb untouched."""
    t0 = time.perf_counter()
    source_sha = file_sha256(source_kb_path)
    kb = copy.deepcopy(json.loads(source_kb_path.read_text(encoding="utf-8")))

    target_set = set(tracks)
    cache = MediaCache(cache_db_path)
    cleared_untyped = cache.clear_untyped_transcript_misses() if (retry_low_coverage and not offline) else 0
    global_reuse_counts: dict[str, int] = {}
    video_checks: list[dict[str, Any]] = []
    doc_checks: list[dict[str, Any]] = []
    rate_limit_state: dict[str, Any] = {"blocked": False}
    transcript_stats: dict[str, Any] = {
        "attempted": 0,
        "available": 0,
        "unavailable": 0,
        "transcript_disabled": 0,
        "no_english_transcript": 0,
        "rate_limited": 0,
        "other_unavailable": 0,
        "cleared_untyped_misses": cleared_untyped,
    }
    failures: list[str] = []

    module_counts: Counter[int] = Counter()
    topic_counts: Counter[int] = Counter()
    module_doc_counts: list[int] = []
    per_track: dict[str, Any] = {}

    try:
        for rm in kb.get("roadmaps") or []:
            rm_id = str(rm.get("id") or "")
            if rm_id not in target_set:
                continue
            goal_title = _en(rm.get("title"))
            rm_mod_buckets: Counter[int] = Counter()
            rm_top_buckets: Counter[int] = Counter()
            rm_doc_totals: list[int] = []

            for ph in rm.get("phases") or []:
                for mod in ph.get("modules") or []:
                    mod_id = str(mod.get("id") or "")
                    mod_title = _en(mod.get("title"))
                    mod_level = str(mod.get("difficulty") or "beginner").lower()
                    mod_key = f"mod:{rm_id}:{mod_id}"

                    saved_mod = cache.get_progress(mod_key)
                    prev_mod_recs = list((saved_mod or {}).get("payload", {}).get("recommendations") or [])
                    should_run_mod = (
                        not (saved_mod and saved_mod["status"] == "done")
                        or (retry_low_coverage and len(prev_mod_recs) < 2)
                    )
                    if not should_run_mod and saved_mod:
                        mod_payload = saved_mod["payload"]
                        mod["docs"] = mod_payload["docs"]
                        mod["recommendations"] = mod_payload["recommendations"]
                        mod["videos"] = mod_payload["videos"]
                        for d_item in mod["docs"]:
                            doc_checks.append({"url": d_item.get("url"), "alive": bool(d_item.get("verified_at")), "verified_at": d_item.get("verified_at", "")})
                        for r_item in mod["recommendations"]:
                            video_checks.append({"url": r_item.get("url"), "alive": bool(r_item.get("verified_at")), "verified_at": r_item.get("verified_at", "")})
                            if not r_item.get("chapter_start_seconds"):
                                global_reuse_counts[str(r_item.get("video_id") or "")] = global_reuse_counts.get(str(r_item.get("video_id") or ""), 0) + 1
                    else:
                        if saved_mod and saved_mod.get("payload", {}).get("docs"):
                            v_docs = list(saved_mod["payload"]["docs"])
                            for d_item in v_docs:
                                doc_checks.append({"url": d_item.get("url"), "alive": bool(d_item.get("verified_at")), "verified_at": d_item.get("verified_at", "")})
                        else:
                            v_docs = _enrich_module_docs(
                                mod, goal_title, cache=cache, offline=offline, doc_checks=doc_checks, failures=failures
                            )
                        kws = _keywords_for(mod_title, _en(mod.get("description")), goal_title)
                        queries = build_search_queries(mod_title, goal_title, is_module=True)
                        mod_recs = _rank_select_and_verify_videos(
                            queries,
                            kws,
                            target_level=mod_level,
                            cache=cache,
                            offline=offline,
                            global_reuse_counts=global_reuse_counts,
                            video_checks=video_checks,
                            transcript_stats=transcript_stats,
                            failures=failures,
                            existing_recs=prev_mod_recs,
                            rate_limit_state=rate_limit_state,
                            max_search_candidates=12,
                            detail_top_k=4,
                        )
                        if len(mod_recs) < len(prev_mod_recs):
                            mod_recs = prev_mod_recs
                        mod_videos = [
                            {
                                "slot": r["slot"],
                                "video_id": r["video_id"],
                                "title": r["title"],
                                "url": r["url"],
                                "channel": r["channel"],
                                "duration": r["duration"],
                                "verified_at": r["verified_at"],
                            }
                            for r in mod_recs
                        ]
                        mod["docs"] = v_docs
                        mod["recommendations"] = mod_recs
                        mod["videos"] = mod_videos
                        cache.save_progress(
                            mod_key,
                            rm_id,
                            "done",
                            {"docs": v_docs, "recommendations": mod_recs, "videos": mod_videos},
                        )

                    n_mv = len(mod.get("recommendations") or [])
                    module_counts[min(3, n_mv)] += 1
                    rm_mod_buckets[min(3, n_mv)] += 1
                    module_doc_counts.append(len(mod.get("docs") or []))
                    rm_doc_totals.append(len(mod.get("docs") or []))

                    for top in mod.get("topics") or []:
                        top_id = str(top.get("id") or "")
                        top_title = _en(top.get("title"))
                        top_key = f"top:{rm_id}:{mod_id}:{top_id}"
                        saved_top = cache.get_progress(top_key)
                        prev_top_recs = list((saved_top or {}).get("payload", {}).get("recommendations") or [])
                        should_run_top = (
                            not (saved_top and saved_top["status"] == "done")
                            or (retry_low_coverage and len(prev_top_recs) < 2)
                        )
                        if not should_run_top and saved_top:
                            tp = saved_top["payload"]
                            top["recommendations"] = tp["recommendations"]
                            top["videos"] = tp["videos"]
                            for r_item in top["recommendations"]:
                                video_checks.append({"url": r_item.get("url"), "alive": bool(r_item.get("verified_at")), "verified_at": r_item.get("verified_at", "")})
                                if not r_item.get("chapter_start_seconds"):
                                    global_reuse_counts[str(r_item.get("video_id") or "")] = global_reuse_counts.get(str(r_item.get("video_id") or ""), 0) + 1
                        else:
                            tkws = _keywords_for(top_title, str(top.get("details") or ""), mod_title)
                            ch_cands = extract_matching_chapter_candidates(
                                mod.get("recommendations") or [], top_title, tkws
                            )
                            t_queries = build_search_queries(top_title, f"{mod_title} {goal_title}", is_module=False)
                            top_recs = _rank_select_and_verify_videos(
                                t_queries,
                                tkws,
                                target_level=mod_level,
                                cache=cache,
                                offline=offline,
                                global_reuse_counts=global_reuse_counts,
                                video_checks=video_checks,
                                transcript_stats=transcript_stats,
                                failures=failures,
                                module_chapter_candidates=ch_cands,
                                existing_recs=prev_top_recs,
                                rate_limit_state=rate_limit_state,
                                max_search_candidates=10,
                                detail_top_k=3,
                                fetch_full_details=False,
                            )
                            if len(top_recs) < len(prev_top_recs):
                                top_recs = prev_top_recs
                            top_videos = [
                                {
                                    "slot": r["slot"],
                                    "video_id": r["video_id"],
                                    "title": r["title"],
                                    "url": r["url"],
                                    "channel": r["channel"],
                                    "duration": r["duration"],
                                    "chapter_start_seconds": r.get("chapter_start_seconds"),
                                    "verified_at": r["verified_at"],
                                }
                                for r in top_recs
                            ]
                            top["recommendations"] = top_recs
                            top["videos"] = top_videos
                            cache.save_progress(
                                top_key,
                                rm_id,
                                "done",
                                {"recommendations": top_recs, "videos": top_videos},
                            )

                        n_tv = len(top.get("recommendations") or [])
                        topic_counts[min(3, n_tv)] += 1
                        rm_top_buckets[min(3, n_tv)] += 1

            per_track[rm_id] = {
                "title": goal_title,
                "modules_video_buckets": {str(k): rm_mod_buckets.get(k, 0) for k in (3, 2, 1, 0)},
                "topics_video_buckets": {str(k): rm_top_buckets.get(k, 0) for k in (3, 2, 1, 0)},
                "min_docs_per_module": min(rm_doc_totals) if rm_doc_totals else 0,
                "avg_docs_per_module": round(sum(rm_doc_totals) / len(rm_doc_totals), 2) if rm_doc_totals else 0.0,
            }
            print(
                f"[Gate3] {len(per_track)}/{len(target_set)} {rm_id}: mods={per_track[rm_id]['modules_video_buckets']} "
                f"tops={per_track[rm_id]['topics_video_buckets']} min_docs={per_track[rm_id]['min_docs_per_module']} "
                f"({round(time.perf_counter() - t0, 1)}s)",
                flush=True,
            )
        transcript_stats["cache_summary"] = cache.summarize_transcript_cache()
    finally:
        cache.close()

    kb["media_enrichment"] = {
        "gate": "Gate 3 (10-roadmap pilot)",
        "source_kb": source_kb_path.name,
        "source_kb_sha256": source_sha,
        "enriched_tracks": list(tracks),
        "enriched_at": utc_now_iso(),
        "offline": bool(offline),
    }
    output_kb_path.parent.mkdir(parents=True, exist_ok=True)
    output_kb_path.write_text(json.dumps(kb, ensure_ascii=False, indent=2), encoding="utf-8")

    # Verify source KB was never altered
    after_sha = file_sha256(source_kb_path)
    if after_sha != source_sha:
        raise RuntimeError(f"Source KB SHA-256 changed unexpectedly! {source_sha} -> {after_sha}")

    all_checks = video_checks + doc_checks
    report = {
        "generated_at": utc_now_iso(),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "offline": bool(offline),
        "retry_low_coverage": bool(retry_low_coverage),
        "source_kb": str(source_kb_path),
        "source_kb_sha256": source_sha,
        "source_kb_unchanged": after_sha == source_sha,
        "output_kb": str(output_kb_path),
        "pilot_tracks_count": len(per_track),
        "pilot_tracks": list(tracks),
        "modules_total": sum(module_counts.values()),
        "modules_video_buckets": {str(k): module_counts.get(k, 0) for k in (3, 2, 1, 0)},
        "topics_total": sum(topic_counts.values()),
        "topics_video_buckets": {str(k): topic_counts.get(k, 0) for k in (3, 2, 1, 0)},
        "docs_per_module": {
            "total_verified_docs": sum(module_doc_counts),
            "min": min(module_doc_counts) if module_doc_counts else 0,
            "avg": round(sum(module_doc_counts) / len(module_doc_counts), 2) if module_doc_counts else 0.0,
            "modules_with_ge_2_docs": sum(1 for c in module_doc_counts if c >= 2),
        },
        "link_verification": {
            "video": summarize_link_checks(video_checks),
            "doc": summarize_link_checks(doc_checks),
            "overall": summarize_link_checks(all_checks),
        },
        "transcript_stats": transcript_stats,
        "failures_count": len(failures),
        "sample_failures": failures[:25],
        "per_track_breakdown": per_track,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate 3 resumable media & doc enrichment for Hunar KB.")
    parser.add_argument("--pilot10", action="store_true", help="Run the 10-roadmap pilot (default).")
    parser.add_argument("--offline", action="store_true", help="Serve strictly from SQLite cache with zero network.")
    parser.add_argument("--retry-low-coverage", action="store_true", help="Retry only <2-video modules/topics preserving existing >=2 items.")
    parser.add_argument("--output", default=str(DEFAULT_OUT_KB_JSON))
    parser.add_argument("--report", default=str(DEFAULT_REPORT_JSON))
    args = parser.parse_args()

    res = enrich_pilot_roadmaps(
        tracks=PILOT_10_TRACKS,
        output_kb_path=Path(args.output),
        report_path=Path(args.report),
        offline=args.offline,
        retry_low_coverage=args.retry_low_coverage,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
