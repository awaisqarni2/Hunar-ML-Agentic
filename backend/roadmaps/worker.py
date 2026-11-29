"""In-process asynchronous roadmap worker (ThreadPoolExecutor, max 2 concurrent).

What it does:
- Dispatches queued `RoadmapGeneration` rows to a bounded 2-worker thread pool
  (no Redis/Celery required).
- Executes each row idempotently through the 9-stage deep-reasoning pipeline
  (`agents.deep_roadmap_pipeline.run_deep_roadmap_pipeline`).
- Provides startup crash recovery (`recover_stuck_generations`) so rows left
  in `processing` after a server crash are cleanly recovered or marked failed.
"""
from concurrent.futures import ThreadPoolExecutor
import logging
import threading

from django.db import close_old_connections
from django.utils import timezone

logger = logging.getLogger(__name__)

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hunar-rm-worker")
_IN_FLIGHT_LOCK = threading.Lock()
_IN_FLIGHT_IDS = set()


def execute_generation_row(generation_id):
    """Idempotently execute one RoadmapGeneration row in a worker thread."""
    from roadmaps.models import RoadmapGeneration
    from agents.deep_roadmap_pipeline import run_deep_roadmap_pipeline

    with _IN_FLIGHT_LOCK:
        if generation_id in _IN_FLIGHT_IDS:
            return None
        _IN_FLIGHT_IDS.add(generation_id)

    close_old_connections()
    try:
        row = RoadmapGeneration.objects.select_related("user").filter(
            id=generation_id
        ).first()
        if row is None:
            return None
        if row.status in (
            RoadmapGeneration.Status.DONE,
            RoadmapGeneration.Status.CANCELLED,
        ):
            return row.roadmap
        if row.cancelled:
            row.status = RoadmapGeneration.Status.CANCELLED
            row.finished_at = timezone.now()
            row.save(update_fields=["status", "finished_at"])
            return None

        params = dict(row.params or {})
        try:
            return run_deep_roadmap_pipeline(
                row.user,
                goal=row.goal,
                daily_minutes=params.get("daily_minutes", 60),
                working_days=params.get("working_days"),
                start_date=params.get("start_date"),
                level=params.get("level", ""),
                language=params.get("language"),
                replace_old=params.get("replace_old", True),
                session_id=params.get("session_id"),
                generation_row=row,
                custom_requirements=params.get("custom_requirements", ""),
                brief=params.get("brief", ""),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Roadmap generation %s failed: %s", generation_id, exc)
            return None
    finally:
        close_old_connections()
        with _IN_FLIGHT_LOCK:
            _IN_FLIGHT_IDS.discard(generation_id)


def submit_generation(generation_id):
    """Submit a RoadmapGeneration id to the bounded background ThreadPoolExecutor."""
    return _EXECUTOR.submit(execute_generation_row, generation_id)


def recover_stuck_generations(*, resume=False):
    """Crash recovery for rows stuck in `processing` on server boot.

    Idempotent:
    - When `resume=False`: marks stuck `processing` rows as `failed` with a clear
      plain-English message so the UI never hangs forever.
    - When `resume=True`: re-queues non-cancelled stuck rows and submits them to
      the worker pool.
    Returns the count of recovered rows.
    """
    from roadmaps.models import RoadmapGeneration

    stuck = list(
        RoadmapGeneration.objects.filter(
            status=RoadmapGeneration.Status.PROCESSING
        )
    )
    count = 0
    for row in stuck:
        with _IN_FLIGHT_LOCK:
            if row.id in _IN_FLIGHT_IDS:
                continue
        if row.cancelled:
            row.status = RoadmapGeneration.Status.CANCELLED
            row.finished_at = timezone.now()
            row.save(update_fields=["status", "finished_at"])
            count += 1
            continue
        if resume:
            row.status = RoadmapGeneration.Status.QUEUED
            row.save(update_fields=["status"])
            submit_generation(row.id)
        else:
            row.status = RoadmapGeneration.Status.FAILED
            row.error = "Build was interrupted by a server restart — please start a new build."
            row.finished_at = timezone.now()
            steps = list(row.steps or [])
            for st in steps:
                if st.get("status") == "active":
                    st["status"] = "failed"
            row.steps = steps
            row.save(update_fields=["status", "error", "finished_at", "steps"])
        count += 1
    return count
