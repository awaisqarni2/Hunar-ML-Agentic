"""Deterministic, date-free day scheduler for Hunar's Roadmap Agent (Stage 8).

What it does:
- Topologically orders modules by prerequisites (preserving author order on ties).
- Packs atomic tasks (est_minutes 5-120) sequentially into Day 1, Day 2, ...
  NEVER exceeding `daily_minutes` on any day.
- Splits tasks larger than `daily_minutes` across consecutive days ("Part 1/2").
- Inserts a spaced review day every ~6 learning days and a checkpoint/project
  day at the end of each phase.
- Emits ZERO calendar dates, weekdays, or months anywhere in its output.

Receives: phases list + daily_minutes (int).
Returns: {total_days, daily_minutes, days, phase_ranges, module_ranges, tasks}.
Pure Python — no Django, no LLM — fast and deterministically unit-testable.
"""
from collections import deque
import math

VALID_TASK_TYPES = frozenset({
    "learn", "practice", "build", "review", "quiz", "interview-prep",
})


def _norm_key(text):
    """Normalise a title for prerequisite matching."""
    return " ".join(str(text or "").strip().lower().split())


def topological_order_modules(modules):
    """Order modules so every internal prerequisite precedes its dependent.

    Receives: list of module dicts ({title, prerequisites, ...}).
    Returns: reordered list (all modules preserved; ties keep original order;
    cycles are broken gracefully in original order).
    """
    n = len(modules)
    if n <= 1:
        return list(modules)

    title_to_idx = {}
    for idx, mod in enumerate(modules):
        key = _norm_key(mod.get("title", ""))
        if key and key not in title_to_idx:
            title_to_idx[key] = idx

    in_degree = [0] * n
    dependents = [[] for _ in range(n)]
    for idx, mod in enumerate(modules):
        prereqs = mod.get("prerequisites") or []
        seen_p = set()
        for prereq in prereqs:
            p_idx = title_to_idx.get(_norm_key(prereq))
            if p_idx is not None and p_idx != idx and p_idx not in seen_p:
                seen_p.add(p_idx)
                dependents[p_idx].append(idx)
                in_degree[idx] += 1

    # Min-index priority queue (simple sorted deque since module counts are small)
    ready = deque(sorted(i for i in range(n) if in_degree[i] == 0))
    ordered_indices = []
    visited = set()

    while len(ordered_indices) < n:
        if not ready:
            # Break any remaining cycle by taking the earliest unvisited module
            for i in range(n):
                if i not in visited:
                    ready.append(i)
                    break
        cur = ready.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        ordered_indices.append(cur)
        newly_ready = []
        for dep in dependents[cur]:
            in_degree[dep] -= 1
            if in_degree[dep] <= 0 and dep not in visited:
                newly_ready.append(dep)
        if newly_ready:
            merged = sorted(list(ready) + newly_ready)
            ready = deque(merged)

    return [modules[i] for i in ordered_indices]


def _extract_module_tasks(phase_number, mod_number, mod):
    """Extract normalized atomic tasks from one module dict."""
    mod_title = str(mod.get("title") or f"Module {mod_number}").strip()
    raw_tasks = mod.get("tasks")
    out = []

    if isinstance(raw_tasks, list) and raw_tasks:
        for t in raw_tasks:
            if isinstance(t, dict):
                t_title = str(t.get("title") or "").strip()
                if not t_title:
                    continue
                est = int(t.get("est_minutes") or t.get("minutes") or 30)
                est = max(5, min(120, est))
                t_type = str(t.get("type") or "learn").strip().lower()
                if t_type not in VALID_TASK_TYPES:
                    t_type = "learn"
                out.append({
                    "title": t_title,
                    "est_minutes": est,
                    "type": t_type,
                    "resource_links": list(t.get("resource_links") or []),
                    "completion_criteria": str(
                        t.get("completion_criteria")
                        or f"Complete and summarize {t_title} in your own words."
                    ).strip(),
                    "phase_number": phase_number,
                    "module_number": mod_number,
                    "module_title": mod_title,
                })
    else:
        # Derive atomic tasks from topics + module estimated_hours
        topics = [
            (t.get("title") if isinstance(t, dict) else str(t)).strip()
            for t in (mod.get("topics") or [])
        ]
        topics = [t for t in topics if t]
        if not topics:
            topics = [mod_title]
        est_hours = float(mod.get("estimated_hours") or 0)
        total_mod_mins = int(round(est_hours * 60)) if est_hours > 0 else len(topics) * 35
        per_topic = max(15, min(120, int(round(total_mod_mins / max(1, len(topics))))))
        res_links = [
            r.get("url") for r in (mod.get("resources") or [])
            if isinstance(r, dict) and r.get("url")
        ][:2]
        for idx, topic_title in enumerate(topics):
            t_type = "practice" if idx == len(topics) - 1 and len(topics) >= 3 else "learn"
            out.append({
                "title": topic_title,
                "est_minutes": per_topic,
                "type": t_type,
                "resource_links": list(res_links),
                "completion_criteria": f"Explain {topic_title} clearly and complete a hands-on check.",
                "phase_number": phase_number,
                "module_number": mod_number,
                "module_title": mod_title,
            })
        project = str(mod.get("project") or "").strip()
        if project:
            out.append({
                "title": f"Build: {project[:120]}",
                "est_minutes": min(90, max(30, per_topic)),
                "type": "build",
                "resource_links": list(res_links),
                "completion_criteria": "Ship working code/output and document what you built.",
                "phase_number": phase_number,
                "module_number": mod_number,
                "module_title": mod_title,
            })
    return out


def _split_oversized_task(task, daily_minutes):
    """Split a task whose est_minutes > daily_minutes into Part 1/N .. Part N/N."""
    est = int(task["est_minutes"])
    if est <= daily_minutes:
        return [dict(task)]
    parts_count = math.ceil(est / daily_minutes)
    base_title = task["title"]
    remaining = est
    parts = []
    for idx in range(1, parts_count + 1):
        chunk = min(daily_minutes, remaining)
        remaining -= chunk
        part = dict(task)
        part["title"] = f"{base_title} (Part {idx}/{parts_count})"
        part["est_minutes"] = chunk
        part["part_index"] = idx
        part["part_total"] = parts_count
        parts.append(part)
    return parts


def schedule_roadmap_days(phases, daily_minutes=60, review_every=6):
    """Deterministically pack phases -> modules -> tasks into Day 1..N (no dates).

    Guarantees:
    - Every day's total_minutes <= daily_minutes.
    - Module prerequisites are satisfied before dependent modules.
    - Tasks exceeding daily_minutes are split ("Part 1/2", "Part 2/2").
    - A spaced review day is inserted after every `review_every` learning days.
    - A phase checkpoint/project day is placed at the end of each phase.
    - ZERO calendar dates, weekdays, or month strings anywhere in the output.
    """
    budget = max(15, min(1080, int(daily_minutes or 60)))
    review_cadence = max(2, int(review_every or 6))

    days = []  # [{day_number, total_minutes, kind, tasks}]
    flat_tasks = []
    phase_bounds = {}   # phase_number -> [min_day, max_day]
    module_bounds = {}  # (phase_number, mod_number, title) -> [min_day, max_day]

    cur_day_num = 1
    cur_tasks = []
    cur_used = 0
    learning_days_since_review = 0

    def _record_bounds(task_obj, day_num):
        pn = task_obj.get("phase_number")
        if pn is not None:
            if pn not in phase_bounds:
                phase_bounds[pn] = [day_num, day_num]
            else:
                phase_bounds[pn][0] = min(phase_bounds[pn][0], day_num)
                phase_bounds[pn][1] = max(phase_bounds[pn][1], day_num)
        mn = task_obj.get("module_number")
        mt = task_obj.get("module_title")
        if pn is not None and mn is not None and mt:
            mkey = (pn, mn, mt)
            if mkey not in module_bounds:
                module_bounds[mkey] = [day_num, day_num]
            else:
                module_bounds[mkey][0] = min(module_bounds[mkey][0], day_num)
                module_bounds[mkey][1] = max(module_bounds[mkey][1], day_num)

    def _flush_day(kind="study"):
        nonlocal cur_day_num, cur_tasks, cur_used, learning_days_since_review
        if not cur_tasks:
            return
        days.append({
            "day_number": cur_day_num,
            "total_minutes": cur_used,
            "kind": kind,
            "tasks": list(cur_tasks),
        })
        cur_day_num += 1
        cur_tasks = []
        cur_used = 0
        if kind == "study":
            learning_days_since_review += 1

    def _insert_review_day(phase_number):
        nonlocal cur_day_num, learning_days_since_review
        review_mins = min(budget, max(15, int(round(budget * 0.75))))
        review_task = {
            "day_index": cur_day_num,
            "title": f"Spaced Review & Recall Checkpoint (Phase {phase_number})",
            "est_minutes": review_mins,
            "type": "review",
            "resource_links": [],
            "completion_criteria": "Recall key concepts without notes and re-solve 2 tricky problems.",
            "phase_number": phase_number,
            "module_number": None,
            "module_title": "",
        }
        days.append({
            "day_number": cur_day_num,
            "total_minutes": review_mins,
            "kind": "review",
            "tasks": [review_task],
        })
        flat_tasks.append(review_task)
        _record_bounds(review_task, cur_day_num)
        cur_day_num += 1
        learning_days_since_review = 0

    def _insert_checkpoint_day(phase_number, phase_title, exit_criteria):
        nonlocal cur_day_num, learning_days_since_review
        cp_mins = min(budget, max(20, budget))
        cp_title = (
            f"Phase {phase_number} Checkpoint: {exit_criteria[:90]}"
            if exit_criteria
            else f"Phase {phase_number} Checkpoint Project — {phase_title}"
        )
        cp_task = {
            "day_index": cur_day_num,
            "title": cp_title,
            "est_minutes": cp_mins,
            "type": "build",
            "resource_links": [],
            "completion_criteria": exit_criteria or f"Verify all Phase {phase_number} outcomes before advancing.",
            "phase_number": phase_number,
            "module_number": None,
            "module_title": "",
        }
        days.append({
            "day_number": cur_day_num,
            "total_minutes": cp_mins,
            "kind": "checkpoint",
            "tasks": [cp_task],
        })
        flat_tasks.append(cp_task)
        _record_bounds(cp_task, cur_day_num)
        cur_day_num += 1
        learning_days_since_review = 0

    for p_idx, phase in enumerate(phases or []):
        phase_number = int(phase.get("phase_number") or (p_idx + 1))
        phase_title = str(phase.get("title") or f"Phase {phase_number}").strip()
        exit_criteria = str(
            phase.get("exit_criteria")
            or phase.get("checkpoint_project")
            or ""
        ).strip()
        ordered_mods = topological_order_modules(list(phase.get("modules") or []))

        for m_idx, mod in enumerate(ordered_mods):
            mod_number = m_idx + 1
            mod_tasks = _extract_module_tasks(phase_number, mod_number, mod)
            for raw_t in mod_tasks:
                for piece in _split_oversized_task(raw_t, budget):
                    mins = int(piece["est_minutes"])
                    if cur_used + mins > budget and cur_tasks:
                        _flush_day("study")
                        if learning_days_since_review >= review_cadence:
                            _insert_review_day(phase_number)
                    entry = dict(piece)
                    entry["day_index"] = cur_day_num
                    cur_tasks.append(entry)
                    cur_used += mins
                    flat_tasks.append(entry)
                    _record_bounds(entry, cur_day_num)
                    if cur_used >= budget:
                        _flush_day("study")
                        if learning_days_since_review >= review_cadence:
                            _insert_review_day(phase_number)

        # Finish any open study day at phase boundary, then place phase checkpoint day
        _flush_day("study")
        _insert_checkpoint_day(phase_number, phase_title, exit_criteria)

    phase_ranges = []
    for p_idx, phase in enumerate(phases or []):
        pn = int(phase.get("phase_number") or (p_idx + 1))
        lo, hi = phase_bounds.get(pn, (1, max(1, len(days))))
        phase_ranges.append({
            "phase_number": pn,
            "title": str(phase.get("title") or f"Phase {pn}").strip(),
            "day_start": lo,
            "day_end": hi,
            "day_range": f"Day {lo}" if lo == hi else f"Day {lo}-{hi}",
        })

    module_ranges = []
    for (pn, mn, mt), (lo, hi) in sorted(module_bounds.items()):
        module_ranges.append({
            "phase_number": pn,
            "module_number": mn,
            "title": mt,
            "day_start": lo,
            "day_end": hi,
            "day_range": f"Day {lo}" if lo == hi else f"Day {lo}-{hi}",
        })

    return {
        "total_days": len(days),
        "daily_minutes": budget,
        "days": days,
        "phase_ranges": phase_ranges,
        "module_ranges": module_ranges,
        "tasks": flat_tasks,
    }
