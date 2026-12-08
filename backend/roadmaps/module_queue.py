"""Single-worker (T450-safe) DB-backed async queue for Stage-B per-module details and Detail All."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

from django.db import close_old_connections

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "backend"))

from agents.scheduler import repack_after_module_expand
from agents.verifier import run_verified_generation
from hunar_lm.prompts import get_prompt
from hunar_lm.rag.cache import MultiLayerCache
from hunar_lm.rag.context_pack import build_context_pack
from hunar_lm.rag.index import OfflineRAGIndex
from tools.tavily_tool import web_search_with_fallback

# Single worker on T450 (strictly 1 module generation at a time, DB-backed, no Redis)
_MODULE_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hunar-module-worker")
_STATE_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find_module_context_from_roadmap(roadmap, module_id: str) -> tuple[Any, int, dict[str, Any], list[dict[str, Any]]]:
    """Locate target module item + ordered list across Milestones for a Roadmap."""
    milestones = list(roadmap.milestones.order_by("order", "id"))
    flat_mods: list[dict[str, Any]] = []
    target_idx = -1
    target_ms = None
    target_mod: dict[str, Any] = {}

    for p_idx, ms in enumerate(milestones):
        for i_idx, item in enumerate(ms.items or []):
            if not isinstance(item, dict):
                continue
            cid = str(item.get("module_id") or item.get("id") or f"m{ms.id}_{i_idx}")
            entry = {
                "id": cid,
                "title": str(item.get("title") or f"Module {len(flat_mods) + 1}"),
                "phase_number": p_idx + 1,
                "est_hours": item.get("estimated_hours") or item.get("est_hours") or max(2, round(int(item.get("minutes") or 120) / 60)),
                "topics": list(item.get("topics") or []),
            }
            if cid == str(module_id) or str(i_idx) == str(module_id) and p_idx == 0:
                if target_idx == -1:
                    target_idx = len(flat_mods)
                    target_ms = ms
                    target_mod = entry
            flat_mods.append(entry)

    if target_idx == -1 and flat_mods:
        # Match by slug/title if mid is normalized title
        low_mid = str(module_id).lower().strip()
        for idx, m in enumerate(flat_mods):
            if m["id"].lower() == low_mid or m["title"].lower().replace(" ", "_") == low_mid:
                target_idx = idx
                target_mod = m
                break

    return target_ms, target_idx, target_mod, flat_mods


def _stored_template_fallback(goal: str, mod_entry: dict[str, Any], roadmap_ms: Any) -> dict[str, Any]:
    """Deterministic verified KB / milestone stored template fallback when model/network retries exhaust."""
    m_title = str(mod_entry.get("title") or "Core Module").strip()
    mod_id = str(mod_entry.get("id") or "m1")
    raw_topics: list[dict[str, Any]] = []

    if roadmap_ms is not None:
        for it in roadmap_ms.items or []:
            if isinstance(it, dict) and str(it.get("title") or "").strip().lower() == m_title.lower():
                for t in it.get("topics") or []:
                    t_title = t.get("title") if isinstance(t, dict) else str(t)
                    if str(t_title).strip():
                        raw_topics.append(
                            {
                                "id": f"{mod_id}_t{len(raw_topics) + 1}",
                                "title": str(t_title).strip(),
                                "search_query": f"{t_title} {goal}",
                                "details": f"Learn and apply {t_title} inside {m_title} for {goal}.",
                                "est_minutes": 45,
                                "type": "practice" if len(raw_topics) % 3 == 2 else "learn",
                                "level": "beginner" if len(raw_topics) < 2 else "intermediate",
                                "keywords": [w for w in str(t_title).lower().split()[:4]] or ["practice", "core"],
                                "prerequisite_topic_ids": [f"{mod_id}_t{len(raw_topics)}"] if raw_topics else [],
                                "source_chunk_ids": ["c1"],
                                "completion_criteria": f"Complete a hands-on exercise on {t_title}.",
                            }
                        )

    defaults = [
        (f"{m_title} Core Foundations", "learn", "beginner"),
        (f"{m_title} Guided Practice", "practice", "beginner"),
        (f"{m_title} Common Pitfalls & Debugging", "learn", "intermediate"),
        (f"{m_title} Integration Concepts", "learn", "intermediate"),
        (f"{m_title} Applied Mini-Build", "build", "advanced"),
        (f"{m_title} Readiness Checkpoint Quiz", "quiz", "advanced"),
    ]
    for title, ttype, lvl in defaults:
        if len(raw_topics) >= 6:
            break
        raw_topics.append(
            {
                "id": f"{mod_id}_t{len(raw_topics) + 1}",
                "title": title,
                "search_query": f"{title} {goal}",
                "details": f"Structured study step for {title} tailored to {goal}.",
                "est_minutes": 45,
                "type": ttype,
                "level": lvl,
                "keywords": [w for w in title.lower().split()[:4]] or ["practice", "build"],
                "prerequisite_topic_ids": [f"{mod_id}_t{len(raw_topics)}"] if raw_topics else [],
                "source_chunk_ids": ["c1"],
                "completion_criteria": f"Explain and demonstrate {title} without notes.",
            }
        )

    return {
        "source": "stored template",
        "cleaned_text": "",
        "parsed": {
            "status": "grounded",
            "module_id": mod_id,
            "overview": {
                "what_is_it": f"{m_title} builds essential capability for {goal}.",
                "how_to_learn": "Study concepts sequentially, complete hands-on exercises, and verify with a mini-build.",
            },
            "topics": raw_topics,
            "module_project": f"Build a verified mini-project demonstrating {m_title}.",
            "self_check": f"Score >= 70% on {m_title} quizzes.",
            "outcomes": [f"Apply {m_title} skills cleanly in {goal}."],
            "video_placeholders": ["[[video:v1]]"],
            "doc_placeholders": ["[[doc:d1]]"],
        },
    }


def _update_job_row(roadmap_id: int, module_id: str, **updates: Any) -> dict[str, Any]:
    from roadmaps.models import Roadmap

    with _STATE_LOCK:
        rm = Roadmap.objects.get(id=roadmap_id)
        extras = dict(rm.extras or {})
        jobs = dict(extras.get("module_jobs") or {})
        cur = dict(jobs.get(module_id) or {"module_id": module_id})
        cur.update(updates)
        cur["updated_at"] = _utc_now()
        jobs[module_id] = cur
        extras["module_jobs"] = jobs
        rm.extras = extras
        rm.save(update_fields=["extras"])
        return cur


def _is_cancelled(roadmap_id: int, module_id: str) -> bool:
    from roadmaps.models import Roadmap

    rm = Roadmap.objects.filter(id=roadmap_id).first()
    if rm is None:
        return True
    extras = dict(rm.extras or {})
    if extras.get("detail_all_cancelled"):
        return True
    job = (extras.get("module_jobs") or {}).get(module_id) or {}
    return str(job.get("status") or "") == "cancelled"


def _process_module_detail_job(
    roadmap_id: int,
    module_id: str,
    user_id: int,
    *,
    daily_minutes: int = 60,
    generate_fn: Callable[[list[dict[str, Any]]], str] | None = None,
    context_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute one queued Stage-B module research + verified topic build + deterministic day-repack."""
    from roadmaps.models import Roadmap

    close_old_connections()
    try:
        if _is_cancelled(roadmap_id, module_id):
            return _update_job_row(roadmap_id, module_id, status="cancelled", step="Cancelled")

        roadmap = Roadmap.objects.filter(id=roadmap_id, user_id=user_id).first()
        if roadmap is None:
            return {"status": "failed", "error": "Roadmap not found"}

        ms, mod_idx, mod_entry, flat_mods = _find_module_context_from_roadmap(roadmap, module_id)
        if not mod_entry:
            return _update_job_row(roadmap_id, module_id, status="failed", step="Failed", error="Module not found")

        _update_job_row(roadmap_id, module_id, status="processing", step="Gathering context")
        goal = roadmap.title
        m_title = mod_entry["title"]
        est_hours = max(2, min(40, int(round(float(mod_entry.get("est_hours") or 6)))))

        if context_results is None:
            cache = MultiLayerCache()
            rag = OfflineRAGIndex()
            search_res = web_search_with_fallback(
                f"{m_title} for {goal} syllabus",
                max_results=5,
                cache=cache,
                rag_index=rag,
            )
            raw_results = search_res.get("data") if isinstance(search_res.get("data"), list) else []
        else:
            raw_results = list(context_results)

        pack = build_context_pack(f"{m_title} {goal}", raw_results, max_tokens=1500, max_chunks=8)
        ctx_text = pack["context_text"] or f"[ctx:c1] [{m_title}] Core concepts and practical exercises for {m_title} in {goal}."
        ctx_text += "\n[[doc:d1]] Official Reference\n[[video:v1]] Core Walkthrough"
        allowed_urls = set(pack.get("source_urls") or [])
        chunk_ids = set(pack.get("chunk_ids") or ["c1"])

        if _is_cancelled(roadmap_id, module_id):
            return _update_job_row(roadmap_id, module_id, status="cancelled", step="Cancelled")

        _update_job_row(roadmap_id, module_id, status="processing", step="Verifying module topics")

        if generate_fn is None:
            # Offline/no-model path uses deterministic verified stored template directly
            verified = {
                "ok": True,
                "used_fallback": True,
                "source": "stored template",
                "attempts": 0,
                "errors": [],
                "parsed": _stored_template_fallback(goal, mod_entry, ms)["parsed"],
            }
        else:
            msgs = [
                {"role": "system", "content": get_prompt("core", compact=True)},
                {
                    "role": "user",
                    "content": (
                        f"Module Entry: id={module_id} | title={m_title} | goal={goal} | est_hours={est_hours}\n"
                        f"Retrieved Context Pack:\n{ctx_text}\n\n"
                        "Task: Generate the ordered module_topics JSON (beginner -> advanced)."
                    ),
                },
            ]
            verified = run_verified_generation(
                "module_topics",
                generate_fn,
                msgs,
                max_retries=2,
                fallback_fn=lambda errs: _stored_template_fallback(goal, mod_entry, ms),
                context_text=ctx_text,
                allowed_urls=allowed_urls,
                chunk_ids=chunk_ids,
                expected_est_hours=est_hours,
            )

        parsed = verified.get("parsed") or _stored_template_fallback(goal, mod_entry, ms)["parsed"]
        topics = parsed.get("topics") or []

        # Update module & deterministically re-pack only from expanded module onward
        flat_mods[mod_idx]["topics"] = topics
        repack = repack_after_module_expand(flat_mods, mod_idx, daily_minutes=daily_minutes)

        detail_record = {
            "module_id": module_id,
            "title": m_title,
            "source": verified["source"],
            "used_fallback": bool(verified.get("used_fallback")),
            "overview": parsed.get("overview") or {
                "what_is_it": f"{m_title} builds core {goal} capability.",
                "how_to_learn": "Follow each ordered topic step by step and finish the practice build.",
            },
            "topics": topics,
            "days": repack["modules"][mod_idx]["days"] if 0 <= mod_idx < len(repack["modules"]) else [],
            "day_impact": {
                "previous_total_days": repack["previous_total_days"],
                "new_total_days": repack["new_total_days"],
                "delta_days": repack["delta_days"],
            },
            "source_urls": sorted(allowed_urls),
            "updated_at": _utc_now(),
        }

        with _STATE_LOCK:
            rm = Roadmap.objects.get(id=roadmap_id)
            extras = dict(rm.extras or {})
            details_map = dict(extras.get("module_details") or {})
            details_map[module_id] = detail_record
            extras["module_details"] = details_map
            extras["repacked_schedule"] = {
                "total_days": repack["new_total_days"],
                "delta_days": repack["delta_days"],
                "daily_minutes": repack["daily_minutes"],
            }
            rm.extras = extras
            rm.save(update_fields=["extras"])

        return _update_job_row(
            roadmap_id,
            module_id,
            status="done",
            step="Completed",
            source=verified["source"],
            new_total_days=repack["new_total_days"],
            delta_days=repack["delta_days"],
        )
    except Exception as exc:
        return _update_job_row(roadmap_id, module_id, status="failed", step="Failed", error=str(exc)[:200])
    finally:
        close_old_connections()


def enqueue_module_details(
    roadmap_id: int,
    module_id: str,
    user_id: int,
    *,
    daily_minutes: int = 60,
    sync_for_test: bool = False,
    generate_fn: Callable[[list[dict[str, Any]]], str] | None = None,
    context_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Queue a single Stage-B module details job on the T450 single-worker executor."""
    from roadmaps.models import Roadmap

    with _STATE_LOCK:
        rm = Roadmap.objects.get(id=roadmap_id)
        extras = dict(rm.extras or {})
        extras["detail_all_cancelled"] = False
        rm.extras = extras
        rm.save(update_fields=["extras"])

    job = _update_job_row(
        roadmap_id,
        module_id,
        status="queued",
        step="Queued",
        error="",
        user_id=int(user_id),
    )
    if sync_for_test:
        return _process_module_detail_job(
            roadmap_id,
            module_id,
            user_id,
            daily_minutes=daily_minutes,
            generate_fn=generate_fn,
            context_results=context_results,
        )
    _MODULE_EXECUTOR.submit(
        _process_module_detail_job,
        roadmap_id,
        module_id,
        user_id,
        daily_minutes=daily_minutes,
        generate_fn=generate_fn,
        context_results=context_results,
    )
    return job


def enqueue_detail_all(
    roadmap_id: int,
    user_id: int,
    *,
    daily_minutes: int = 60,
    sync_for_test: bool = False,
    generate_fn: Callable[[list[dict[str, Any]]], str] | None = None,
) -> list[dict[str, Any]]:
    """Queue all un-detailed modules one at a time on the single-worker executor."""
    from roadmaps.models import Roadmap

    roadmap = Roadmap.objects.filter(id=roadmap_id, user_id=user_id).first()
    if roadmap is None:
        return []
    _, _, _, flat_mods = _find_module_context_from_roadmap(roadmap, "__all__")
    jobs: list[dict[str, Any]] = []
    for mod in flat_mods:
        jobs.append(
            enqueue_module_details(
                roadmap_id,
                mod["id"],
                user_id,
                daily_minutes=daily_minutes,
                sync_for_test=sync_for_test,
                generate_fn=generate_fn,
            )
        )
    return jobs


def cancel_module_job(roadmap_id: int, module_id: str | None = None, user_id: int | None = None) -> dict[str, Any]:
    """Cancel one module detail job (or the entire Detail All queue when module_id is None/all)."""
    from roadmaps.models import Roadmap

    with _STATE_LOCK:
        qs = Roadmap.objects.filter(id=roadmap_id)
        if user_id is not None:
            qs = qs.filter(user_id=user_id)
        rm = qs.first()
        if rm is None:
            return {"cancelled": False, "error": "Roadmap not found"}
        extras = dict(rm.extras or {})
        jobs = dict(extras.get("module_jobs") or {})
        if not module_id or module_id == "all":
            extras["detail_all_cancelled"] = True
            for mid, j in jobs.items():
                if j.get("status") in ("queued", "processing"):
                    j["status"] = "cancelled"
                    j["step"] = "Cancelled"
                    j["updated_at"] = _utc_now()
        elif module_id in jobs and jobs[module_id].get("status") in ("queued", "processing"):
            jobs[module_id]["status"] = "cancelled"
            jobs[module_id]["step"] = "Cancelled"
            jobs[module_id]["updated_at"] = _utc_now()
        else:
            jobs[module_id] = {"module_id": module_id, "status": "cancelled", "step": "Cancelled", "updated_at": _utc_now()}
        extras["module_jobs"] = jobs
        rm.extras = extras
        rm.save(update_fields=["extras"])
        return {"cancelled": True, "module_id": module_id or "all"}


def get_module_job_status(roadmap_id: int, module_id: str) -> dict[str, Any]:
    """Poll current DB-backed status + cached/expanded module details."""
    from roadmaps.models import Roadmap

    rm = Roadmap.objects.filter(id=roadmap_id).first()
    if rm is None:
        return {"status": "not_found"}
    extras = dict(rm.extras or {})
    job = dict((extras.get("module_jobs") or {}).get(module_id) or {"module_id": module_id, "status": "idle"})
    detail = (extras.get("module_details") or {}).get(module_id)
    if detail:
        job["details"] = detail
    return job


def recover_stuck_module_jobs() -> int:
    """Reset any module jobs left stuck in `queued` or `processing` across server restarts."""
    from roadmaps.models import Roadmap

    recovered = 0
    for rm in Roadmap.objects.all():
        extras = dict(rm.extras or {})
        jobs = dict(extras.get("module_jobs") or {})
        changed = False
        for mid, j in jobs.items():
            if isinstance(j, dict) and j.get("status") in ("queued", "processing"):
                j["status"] = "failed"
                j["step"] = "Recovered after restart"
                j["error"] = "Interrupted by server restart — click Get details to retry."
                j["updated_at"] = _utc_now()
                recovered += 1
                changed = True
        if changed:
            extras["module_jobs"] = jobs
            rm.extras = extras
            rm.save(update_fields=["extras"])
    return recovered
