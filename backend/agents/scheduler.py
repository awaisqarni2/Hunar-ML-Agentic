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
import re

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


def pack_module_topics_into_days(
    modules: list[dict],
    daily_minutes: int = 60,
    *,
    start_global_day: int = 1,
    review_cadence: int = 6,
) -> dict:
    """Deterministically pack V2 Stage-A/B modules & topics into module-local D1, D2... + global day_index.

    Rules:
    - Never split a topic below 15 minutes; split larger ones as "(Part 1/2)".
    - Build day title by joining distinct topic names (e.g. "Basic Syntax, Data Types").
    - Insert a review day every ~6 learning days and a checkpoint day at each phase end.
    - Un-detailed modules render as placeholders sized deterministically by `est_hours`.
    - Zero calendar dates anywhere in output.
    """
    budget = max(15, min(480, int(daily_minutes or 60)))
    global_day = max(1, int(start_global_day or 1))
    learning_days_since_review = 0

    all_days: list[dict] = []
    module_views: list[dict] = []

    def _split_for_budget(topic_title: str, mins: int, ttype: str) -> list[tuple[str, int, str]]:
        m = max(5, int(mins or 30))
        if m <= budget or m < 30:
            return [(topic_title, min(m, budget), ttype)]
        chunk = max(15, budget)
        n_parts = int(math.ceil(m / chunk))
        per = max(15, int(math.ceil(m / n_parts)))
        out_parts = []
        rem = m
        for p in range(1, n_parts + 1):
            take = min(per, rem, budget)
            if rem - take < 15 and rem - take > 0:
                take = min(budget, rem)
            rem = max(0, rem - take)
            out_parts.append((f"{topic_title} (Part {p}/{n_parts})", max(15, take), ttype))
            if rem <= 0:
                break
        return out_parts

    total_mods = len(modules or [])
    for m_idx, raw_mod in enumerate(modules or []):
        mod = dict(raw_mod or {})
        mod_id = str(mod.get("id") or f"m{m_idx + 1}")
        mod_title = str(mod.get("title") or f"Module {m_idx + 1}").strip()
        phase_num = int(mod.get("phase_number") or 1)
        est_hours = max(1, int(round(float(mod.get("est_hours") or 4))))
        raw_topics = list(mod.get("topics") or [])

        local_days: list[dict] = []
        local_day_num = 1

        if not raw_topics:
            # Un-detailed Stage-A outline module -> deterministic placeholder span by est_hours
            placeholder_days = max(1, int(math.ceil((est_hours * 60) / budget)))
            start_g = global_day
            for pd in range(placeholder_days):
                d_label = f"D{local_day_num}"
                day_entry = {
                    "module_id": mod_id,
                    "module_title": mod_title,
                    "phase_number": phase_num,
                    "day_label": d_label,
                    "local_day_number": local_day_num,
                    "day_index": global_day,
                    "title": f"{mod_title} — Planned Study (Part {pd + 1}/{placeholder_days})" if placeholder_days > 1 else f"{mod_title} — Planned Study",
                    "kind": "placeholder",
                    "is_placeholder": True,
                    "total_minutes": min(budget, est_hours * 60),
                    "topics": [],
                }
                local_days.append(day_entry)
                all_days.append(day_entry)
                local_day_num += 1
                global_day += 1
            module_views.append({
                **mod,
                "id": mod_id,
                "title": mod_title,
                "detailed": False,
                "day_start": start_g,
                "day_end": global_day - 1,
                "day_count": len(local_days),
                "days": local_days,
            })
            continue

        # Detailed Stage-B module -> pack topics strictly within daily_minutes budget
        cur_items: list[dict] = []
        cur_used = 0
        mod_start_g = global_day

        def _flush_local_day(kind: str = "study"):
            nonlocal cur_items, cur_used, local_day_num, global_day, learning_days_since_review
            if not cur_items:
                return
            joined_names = ", ".join(
                dict.fromkeys(
                    re.sub(r"\s*\(Part\s+\d+/\d+\)$", "", it["title"]).strip()
                    for it in cur_items
                )
            )
            day_entry = {
                "module_id": mod_id,
                "module_title": mod_title,
                "phase_number": phase_num,
                "day_label": f"D{local_day_num}",
                "local_day_number": local_day_num,
                "day_index": global_day,
                "title": joined_names[:140],
                "kind": kind,
                "is_placeholder": False,
                "total_minutes": cur_used,
                "topics": cur_items,
            }
            local_days.append(day_entry)
            all_days.append(day_entry)
            local_day_num += 1
            global_day += 1
            if kind == "study":
                learning_days_since_review += 1
            cur_items = []
            cur_used = 0

            if learning_days_since_review >= review_cadence:
                rev_mins = min(budget, max(15, int(round(budget * 0.75))))
                rev_entry = {
                    "module_id": mod_id,
                    "module_title": mod_title,
                    "phase_number": phase_num,
                    "day_label": f"D{local_day_num}",
                    "local_day_number": local_day_num,
                    "day_index": global_day,
                    "title": f"Spaced Review — {mod_title}",
                    "kind": "review",
                    "is_placeholder": False,
                    "total_minutes": rev_mins,
                    "topics": [{"title": f"Review & Recall: {mod_title}", "est_minutes": rev_mins, "type": "review"}],
                }
                local_days.append(rev_entry)
                all_days.append(rev_entry)
                local_day_num += 1
                global_day += 1
                learning_days_since_review = 0

        for t_idx, raw_t in enumerate(raw_topics):
            t_dict = raw_t if isinstance(raw_t, dict) else {"title": str(raw_t)}
            t_title = str(t_dict.get("title") or f"Topic {t_idx + 1}").strip()
            t_mins = max(5, int(t_dict.get("est_minutes") or t_dict.get("minutes") or 30))
            t_type = str(t_dict.get("type") or "learn").strip().lower()
            for part_title, part_mins, part_type in _split_for_budget(t_title, t_mins, t_type):
                if cur_used + part_mins > budget and cur_items:
                    _flush_local_day("study")
                entry_t = dict(t_dict)
                entry_t["title"] = part_title
                entry_t["est_minutes"] = part_mins
                entry_t["type"] = part_type
                cur_items.append(entry_t)
                cur_used += part_mins
                if cur_used >= budget:
                    _flush_local_day("study")

        _flush_local_day("study")

        # Phase-end checkpoint day when next module enters a new phase or at final module
        next_phase = int((modules[m_idx + 1] or {}).get("phase_number") or phase_num) if m_idx + 1 < total_mods else None
        if next_phase is None or next_phase != phase_num:
            cp_mins = min(budget, max(20, budget))
            cp_entry = {
                "module_id": mod_id,
                "module_title": mod_title,
                "phase_number": phase_num,
                "day_label": f"D{local_day_num}",
                "local_day_number": local_day_num,
                "day_index": global_day,
                "title": f"Phase {phase_num} Checkpoint Project",
                "kind": "checkpoint",
                "is_placeholder": False,
                "total_minutes": cp_mins,
                "topics": [{"title": f"Phase {phase_num} Checkpoint Build", "est_minutes": cp_mins, "type": "build"}],
            }
            local_days.append(cp_entry)
            all_days.append(cp_entry)
            local_day_num += 1
            global_day += 1
            learning_days_since_review = 0

        module_views.append({
            **mod,
            "id": mod_id,
            "title": mod_title,
            "detailed": True,
            "day_start": mod_start_g,
            "day_end": global_day - 1,
            "day_count": len(local_days),
            "days": local_days,
        })

    return {
        "total_days": len(all_days),
        "daily_minutes": budget,
        "days": all_days,
        "modules": module_views,
    }


def repack_after_module_expand(
    modules: list[dict],
    expanded_module_index: int,
    daily_minutes: int = 60,
) -> dict:
    """Preserve earlier module days and deterministically re-pack from `expanded_module_index` onward."""
    idx = max(0, min(len(modules), int(expanded_module_index)))
    prev_pack = pack_module_topics_into_days(modules, daily_minutes=daily_minutes)
    prefix_mods = list(modules[:idx])
    suffix_mods = list(modules[idx:])

    prefix_pack = pack_module_topics_into_days(prefix_mods, daily_minutes=daily_minutes, start_global_day=1)
    next_day = prefix_pack["total_days"] + 1
    suffix_pack = pack_module_topics_into_days(suffix_mods, daily_minutes=daily_minutes, start_global_day=next_day)

    combined_days = list(prefix_pack["days"]) + list(suffix_pack["days"])
    combined_modules = list(prefix_pack["modules"]) + list(suffix_pack["modules"])
    return {
        "previous_total_days": prev_pack["total_days"],
        "new_total_days": len(combined_days),
        "delta_days": len(combined_days) - prev_pack["total_days"],
        "daily_minutes": prefix_pack["daily_minutes"],
        "days": combined_days,
        "modules": combined_modules,
    }


def apply_video_duration_and_repack(
    modules: list[dict],
    target_id: str,
    video_duration_minutes: float,
    daily_minutes: int = 60,
) -> dict:
    """Update matching topic/module est_minutes = max(ceil(video_mins * 1.3), original) and re-pack."""
    updated_mods = []
    expanded_idx = 0
    matched = False
    new_video_mins = max(5, int(math.ceil(float(video_duration_minutes or 0) * 1.3)))
    target_low = str(target_id or "").strip().lower()

    for m_idx, raw_m in enumerate(modules or []):
        mod = dict(raw_m or {})
        topics = [dict(t) if isinstance(t, dict) else {"title": str(t)} for t in (mod.get("topics") or [])]
        mod_hit = str(mod.get("id") or "").lower() == target_low
        for t in topics:
            t_id = str(t.get("id") or "").lower()
            t_title = str(t.get("title") or "").lower()
            if mod_hit or (target_low and (t_id == target_low or target_low in t_title)):
                orig = int(t.get("est_minutes") or t.get("minutes") or 30)
                t["est_minutes"] = max(new_video_mins, orig)
                if not matched:
                    expanded_idx = m_idx
                    matched = True
        mod["topics"] = topics
        updated_mods.append(mod)

    res = repack_after_module_expand(updated_mods, expanded_idx, daily_minutes=daily_minutes)
    res["applied_minutes"] = new_video_mins
    res["matched"] = matched
    return res
