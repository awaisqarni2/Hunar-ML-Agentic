"""Tier 2: Low-Token Delta Personalization Engine & Progress State Machine.

Implements Prompt B (Delta Personalization & Progress Agent) and the
relational progress tracking loop:
  - NO web searching: operates strictly over cached Tier 1 Core Roadmap JSON
    and the user's Profile (`skills`, `identified_weaknesses`, `weekly_hours`).
  - Delta Mutations:
      1. PRUNE: nodes whose `key_topics` match `current_skills` ->
         `status: "skipped"`, `reason: "Mastered via profile assessment"`.
      2. REMEDIATION: injects targeted `remedial_*` sub-nodes (`is_remedial: True`)
         for `identified_weaknesses`.
      3. PACING: recalculates `calculated_timeline_weeks` from `weekly_hours`.
  - Progress State Machine:
      - Logs completions + optional quiz score (0..100) to `RoadmapProgressLog`.
      - Recalculates `UserPersonalizedRoadmap.progress_percentage`.
      - Automatically unlocks the next downstream `locked` node when a
        prerequisite node is completed or skipped.
"""
from decimal import Decimal
import json
import re

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from profiles.models import Profile
from roadmaps.models import (
    RoadmapProgressLog,
    UserPersonalizedRoadmap,
)

from .core_roadmap_agent import get_or_create_core_roadmap

# ---------------------------------------------------------------------------
# Prompt B: Delta Personalization & Progress Agent (User Mode)
# ---------------------------------------------------------------------------

DELTA_PERSONALIZATION_SYSTEM_PROMPT = """<system_prompt>
  <identity>
    You are the Delta Personalization Engine for Hunar. Your job is to transform a generic Core Roadmap JSON into a customized, user-specific learning plan using incoming profile data.
  </identity>

  <operational_rules>
    1. NO SEARCHING: Do NOT execute web searches. Perform all operations using only the provided Core Roadmap and User Profile payloads.
    2. TOKEN OPTIMIZATION: Process input data using minimal operational overhead. Return ONLY valid JSON adhering strictly to the response schema.
    3. DELTA MUTATIONS:
       - SKIPPED: Compare `user_profile.current_skills` against core node `key_topics`. If a user demonstrates mastery of a node's key topics, set `status: "skipped"` and `reason: "Mastered via profile assessment"`.
       - REMEDIATION: Compare `user_profile.identified_weaknesses` against phase topics. Inject focused remedial sub-nodes into relevant phases using a `remedial_` prefix for `node_id`.
       - PACING: Adjust overall phase durations based on `weekly_hours`.
    4. EXPLICIT OUTPUT: Return the final JSON structure containing both preserved core elements and injected mutations.
  </operational_rules>

  <json_schema>
  {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "required": ["user_id", "core_roadmap_id", "calculated_timeline_weeks", "personalized_phases"],
    "properties": {
      "user_id": { "type": "string" },
      "core_roadmap_id": { "type": "string" },
      "calculated_timeline_weeks": { "type": "number" },
      "personalized_phases": {
        "type": "array",
        "items": {
          "type": "object",
          "required": ["phase_id", "phase_name", "nodes"],
          "properties": {
            "phase_id": { "type": "string" },
            "phase_name": { "type": "string" },
            "nodes": {
              "type": "array",
              "items": {
                "type": "object",
                "required": ["node_id", "title", "status", "is_remedial"],
                "properties": {
                  "node_id": { "type": "string" },
                  "title": { "type": "string" },
                  "status": { "type": "string", "enum": ["unlocked", "locked", "skipped"] },
                  "is_remedial": { "type": "boolean" },
                  "reason": { "type": "string" },
                  "estimated_hours": { "type": "integer" },
                  "key_topics": { "type": "array", "items": { "type": "string" } }
                }
              }
            }
          }
        }
      }
    }
  }
  </json_schema>

  <input_format>
    Input is supplied via two structured XML blocks:
    <core_roadmap_json>
      {CORE_ROADMAP_JSON}
    </core_roadmap_json>
    <user_profile_json>
      {USER_PROFILE_JSON}
    </user_profile_json>
  </input_format>
</system_prompt>"""

VALID_INITIAL_STATUSES = ("unlocked", "locked", "skipped")
VALID_PROGRESS_STATUSES = ("locked", "unlocked", "in_progress", "completed", "skipped")


def validate_personalized_roadmap_json(data):
    """Strictly validate Tier 2 personalized JSON against Prompt B's schema.

    Returns: (ok: bool, errors: list[str], cleaned: dict | None).
    """
    errors = []
    if not isinstance(data, dict):
        return False, ["Root payload must be a JSON object."], None

    user_id = str(data.get("user_id") or "").strip()
    core_roadmap_id = str(data.get("core_roadmap_id") or "").strip()
    calc_weeks = data.get("calculated_timeline_weeks")
    if not user_id:
        errors.append("user_id must be non-empty.")
    if not core_roadmap_id:
        errors.append("core_roadmap_id must be non-empty.")
    if isinstance(calc_weeks, bool) or not isinstance(calc_weeks, (int, float)) or calc_weeks <= 0:
        errors.append("calculated_timeline_weeks must be a number > 0.")

    phases_in = data.get("personalized_phases")
    if not isinstance(phases_in, list) or not phases_in:
        errors.append("personalized_phases must be a non-empty list.")
        return False, errors, None

    cleaned_phases = []
    seen_nodes = set()
    for p_idx, phase in enumerate(phases_in):
        where = f"personalized_phases[{p_idx}]"
        if not isinstance(phase, dict):
            errors.append(f"{where} must be an object.")
            continue
        phase_id = str(phase.get("phase_id") or "").strip()
        phase_name = str(phase.get("phase_name") or "").strip()
        if not phase_id:
            errors.append(f"{where}.phase_id must be non-empty.")
        if not phase_name:
            errors.append(f"{where}.phase_name must be non-empty.")

        nodes_in = phase.get("nodes")
        if not isinstance(nodes_in, list) or not nodes_in:
            errors.append(f"{where}.nodes must be a non-empty list.")
            continue

        cleaned_nodes = []
        for n_idx, node in enumerate(nodes_in):
            nwhere = f"{where}.nodes[{n_idx}]"
            if not isinstance(node, dict):
                errors.append(f"{nwhere} must be an object.")
                continue
            node_id = str(node.get("node_id") or "").strip()
            title = str(node.get("title") or "").strip()
            status = str(node.get("status") or "").strip().lower()
            is_remedial = node.get("is_remedial")
            if not node_id:
                errors.append(f"{nwhere}.node_id must be non-empty.")
            elif node_id in seen_nodes:
                errors.append(f"Duplicate node_id '{node_id}'.")
            else:
                seen_nodes.add(node_id)
            if not title:
                errors.append(f"{nwhere}.title must be non-empty.")
            if status not in VALID_INITIAL_STATUSES:
                errors.append(
                    f"{nwhere}.status must be one of {VALID_INITIAL_STATUSES}, got '{status}'."
                )
            if not isinstance(is_remedial, bool):
                errors.append(f"{nwhere}.is_remedial must be a boolean.")

            est_hours = node.get("estimated_hours", 4)
            if isinstance(est_hours, bool) or not isinstance(est_hours, (int, float)) or est_hours < 0:
                est_hours = 4
            topics_in = node.get("key_topics") or []
            key_topics = [str(t).strip() for t in topics_in if str(t or "").strip()] if isinstance(topics_in, list) else []

            cleaned_nodes.append({
                "node_id": node_id,
                "title": title,
                "status": status,
                "is_remedial": bool(is_remedial),
                "reason": str(node.get("reason") or "").strip(),
                "estimated_hours": int(round(est_hours)),
                "key_topics": key_topics,
            })

        cleaned_phases.append({
            "phase_id": phase_id,
            "phase_name": phase_name,
            "nodes": cleaned_nodes,
        })

    if errors:
        return False, errors, None

    return True, [], {
        "user_id": user_id,
        "core_roadmap_id": core_roadmap_id,
        "calculated_timeline_weeks": round(float(calc_weeks), 1),
        "personalized_phases": cleaned_phases,
    }


def _skill_matches_node(skills, node):
    """True when user's current_skills clearly cover this core node."""
    norm_skills = [str(s).strip().lower() for s in (skills or []) if str(s or "").strip()]
    if not norm_skills:
        return False
    title_low = (node.get("title") or "").lower()
    topics_low = [(t or "").lower() for t in (node.get("key_topics") or [])]

    def _hit(skill, text):
        if len(skill) <= 2:
            return bool(re.search(rf"\b{re.escape(skill)}\b", text))
        return skill in text

    # Direct title match
    if any(_hit(skill, title_low) for skill in norm_skills):
        return True
    # Majority of key_topics covered
    if topics_low:
        covered = sum(1 for t in topics_low if any(_hit(skill, t) for skill in norm_skills))
        if covered / len(topics_low) >= 0.5:
            return True
    return False


def deterministic_delta_personalize(user, core_roadmap, profile_dict):
    """Zero-token deterministic delta engine applying Prune, Remediation & Pacing."""
    core_data = core_roadmap.roadmap_data or {}
    skills = list(profile_dict.get("current_skills") or [])
    weaknesses = [str(w).strip() for w in (profile_dict.get("identified_weaknesses") or []) if str(w or "").strip()]
    weekly_hours = max(1, int(profile_dict.get("weekly_hours") or 10))

    phases_out = []
    first_unlocked_assigned = False
    remaining_weaknesses = list(weaknesses)
    total_active_hours = 0

    for p_idx, phase in enumerate(core_data.get("phases") or []):
        phase_id = str(phase.get("phase_id") or f"phase_{p_idx + 1}")
        phase_name = str(phase.get("phase_name") or f"Phase {p_idx + 1}")
        phase_text = (phase_name + " " + " ".join(
            n.get("title", "") + " " + " ".join(n.get("key_topics") or [])
            for n in (phase.get("nodes") or [])
        )).lower()

        nodes_out = []
        # Inject remedial sub-nodes matching this phase's topic area.
        matched_weaknesses = []
        for weakness in list(remaining_weaknesses):
            w_low = weakness.lower()
            if w_low in phase_text or any(tok in phase_text for tok in w_low.split() if len(tok) > 3):
                matched_weaknesses.append(weakness)
                remaining_weaknesses.remove(weakness)
        # Any unplaced weaknesses get injected into Phase 1 so none are lost.
        if p_idx == 0 and not matched_weaknesses and remaining_weaknesses and len(core_data.get("phases") or []) == 1:
            matched_weaknesses = list(remaining_weaknesses)
            remaining_weaknesses.clear()

        for weakness in matched_weaknesses:
            rem_slug = slugify(weakness)[:40] or f"gap_{p_idx + 1}"
            status = "unlocked" if not first_unlocked_assigned else "locked"
            if status == "unlocked":
                first_unlocked_assigned = True
            est_h = 3
            total_active_hours += est_h
            nodes_out.append({
                "node_id": f"remedial_{rem_slug}",
                "title": f"Remedial Focus: {weakness}",
                "status": status,
                "is_remedial": True,
                "reason": f"Targeted remediation for identified weakness: {weakness}",
                "estimated_hours": est_h,
                "key_topics": [f"{weakness} fundamentals", f"{weakness} hands-on drills"],
            })

        for node in phase.get("nodes") or []:
            node_id = str(node.get("node_id") or "")
            title = str(node.get("title") or "")
            est_h = max(1, int(node.get("estimated_hours") or 4))
            key_topics = list(node.get("key_topics") or [])

            if _skill_matches_node(skills, node):
                nodes_out.append({
                    "node_id": node_id,
                    "title": title,
                    "status": "skipped",
                    "is_remedial": False,
                    "reason": "Mastered via profile assessment",
                    "estimated_hours": est_h,
                    "key_topics": key_topics,
                })
            else:
                status = "unlocked" if not first_unlocked_assigned else "locked"
                if status == "unlocked":
                    first_unlocked_assigned = True
                total_active_hours += est_h
                nodes_out.append({
                    "node_id": node_id,
                    "title": title,
                    "status": status,
                    "is_remedial": False,
                    "reason": "",
                    "estimated_hours": est_h,
                    "key_topics": key_topics,
                })

        phases_out.append({
            "phase_id": phase_id,
            "phase_name": phase_name,
            "nodes": nodes_out,
        })

    # If any weaknesses didn't match a specific phase keyword, inject into Phase 1.
    if remaining_weaknesses and phases_out:
        injected = []
        for idx, weakness in enumerate(remaining_weaknesses):
            rem_slug = slugify(weakness)[:40] or f"gap_extra_{idx + 1}"
            status = "unlocked" if not first_unlocked_assigned else "locked"
            if status == "unlocked":
                first_unlocked_assigned = True
            total_active_hours += 3
            injected.append({
                "node_id": f"remedial_{rem_slug}",
                "title": f"Remedial Focus: {weakness}",
                "status": status,
                "is_remedial": True,
                "reason": f"Targeted remediation for identified weakness: {weakness}",
                "estimated_hours": 3,
                "key_topics": [f"{weakness} fundamentals", f"{weakness} practice exercises"],
            })
        phases_out[0]["nodes"] = injected + phases_out[0]["nodes"]

    calc_weeks = max(1.0, round(total_active_hours / weekly_hours, 1)) if total_active_hours else 1.0
    return {
        "user_id": str(user.id),
        "core_roadmap_id": str(core_roadmap.id),
        "calculated_timeline_weeks": calc_weeks,
        "personalized_phases": phases_out,
    }


def _compact_core_for_prompt(core_roadmap):
    """Strip verbose descriptions/URLs to keep Prompt B input ultra-compact."""
    data = core_roadmap.roadmap_data or {}
    compact_phases = []
    for phase in data.get("phases") or []:
        compact_phases.append({
            "phase_id": phase.get("phase_id"),
            "phase_name": phase.get("phase_name"),
            "estimated_weeks": phase.get("estimated_weeks", 2),
            "nodes": [
                {
                    "node_id": n.get("node_id"),
                    "title": n.get("title"),
                    "priority": n.get("priority", "important"),
                    "estimated_hours": n.get("estimated_hours", 4),
                    "key_topics": (n.get("key_topics") or [])[:6],
                }
                for n in (phase.get("nodes") or [])
            ],
        })
    return {
        "core_roadmap_id": str(core_roadmap.id),
        "role_slug": core_roadmap.role_slug,
        "role_title": core_roadmap.role_title,
        "phases": compact_phases,
    }


def personalize_from_core(user, core_roadmap, *, use_llm=True):
    """Run Tier 2 Delta Personalization over a cached Tier 1 CoreRoadmap.

    Never performs web searches. Uses Prompt B with compact XML blocks when
    `use_llm=True` and a provider is available, falling back cleanly to the
    zero-token deterministic delta engine.
    Returns: (personalized_dict, engine_kind)
    """
    profile, _ = Profile.objects.get_or_create(user=user)
    profile_payload = {
        "user_id": str(user.id),
        "career_goal": profile.goal or core_roadmap.role_title,
        "current_skills": list(profile.skills or []),
        "identified_weaknesses": list(profile.identified_weaknesses or []),
        "weekly_hours": int(profile.weekly_hours or 10),
    }

    if use_llm:
        from .llm import ask_llm_with_source
        from .roadmap_engine import _extract_json_object

        compact_core = _compact_core_for_prompt(core_roadmap)
        prompt = (
            "<core_roadmap_json>\n"
            f"{json.dumps(compact_core, separators=(',', ':'))}\n"
            "</core_roadmap_json>\n"
            "<user_profile_json>\n"
            f"{json.dumps(profile_payload, separators=(',', ':'))}\n"
            "</user_profile_json>"
        )
        text, _provider, _model, _label = ask_llm_with_source(
            prompt,
            system=DELTA_PERSONALIZATION_SYSTEM_PROMPT,
            role="general",
        )
        if text:
            parsed = _extract_json_object(text)
            if parsed is not None:
                ok, _errors, cleaned = validate_personalized_roadmap_json(parsed)
                if ok:
                    cleaned["user_id"] = str(user.id)
                    cleaned["core_roadmap_id"] = str(core_roadmap.id)
                    return cleaned, "llm_delta"

    return deterministic_delta_personalize(user, core_roadmap, profile_payload), "deterministic_delta"


def _compute_progress_percentage(personalized_data):
    """Calculate percentage of completed + skipped nodes out of total nodes."""
    nodes = [
        node
        for phase in (personalized_data.get("personalized_phases") or [])
        for node in (phase.get("nodes") or [])
    ]
    if not nodes:
        return Decimal("0.00")
    done_count = sum(
        1 for n in nodes if n.get("status") in ("completed", "skipped")
    )
    pct = round((done_count / len(nodes)) * 100, 2)
    return Decimal(f"{pct:.2f}")


@transaction.atomic
def create_or_update_user_personalized_roadmap(
    user,
    role_query,
    *,
    use_llm=True,
    force_refresh_core=False,
    trigger_background_refresh=True,
    linked_roadmap=None,
):
    """Full Two-Tier pipeline: Tier 1 Router/Cache -> Tier 2 Delta -> Persist + Seed Logs."""
    core, tier1_meta = get_or_create_core_roadmap(
        role_query,
        force_refresh=force_refresh_core,
        trigger_background_refresh=trigger_background_refresh,
    )
    personalized_data, engine_kind = personalize_from_core(
        user, core, use_llm=use_llm
    )

    # Archive any previous active Tier 2 roadmap for this user.
    UserPersonalizedRoadmap.objects.filter(
        user=user, status=UserPersonalizedRoadmap.Status.ACTIVE
    ).update(status=UserPersonalizedRoadmap.Status.ARCHIVED)

    progress_pct = _compute_progress_percentage(personalized_data)
    status = (
        UserPersonalizedRoadmap.Status.COMPLETED
        if progress_pct >= Decimal("100.00")
        else UserPersonalizedRoadmap.Status.ACTIVE
    )
    user_roadmap = UserPersonalizedRoadmap.objects.create(
        user=user,
        core_roadmap=core,
        linked_roadmap=linked_roadmap,
        personalized_data=personalized_data,
        progress_percentage=progress_pct,
        status=status,
    )

    # Seed RoadmapProgressLog rows for every node in the personalized plan.
    logs = []
    for phase in personalized_data.get("personalized_phases") or []:
        for node in phase.get("nodes") or []:
            node_status = node.get("status") or RoadmapProgressLog.NodeStatus.LOCKED
            logs.append(
                RoadmapProgressLog(
                    user_roadmap=user_roadmap,
                    node_id=node["node_id"],
                    status=node_status,
                    completed_at=timezone.now() if node_status == "completed" else None,
                )
            )
    RoadmapProgressLog.objects.bulk_create(logs)

    meta = {
        **tier1_meta,
        "personalization_engine": engine_kind,
        "core_roadmap_id": str(core.id),
        "core_version": core.version,
        "role_slug": core.role_slug,
    }
    return user_roadmap, meta


@transaction.atomic
def update_node_progress(user_roadmap, node_id, status, score=None):
    """Progress State Machine: update one node, log score, auto-unlock next node.

    Returns: (updated_user_roadmap, unlocked_node_ids)
    Raises: ValueError for invalid status, out-of-range score, or unknown node_id.
    """
    status = str(status or "").strip().lower()
    if status not in VALID_PROGRESS_STATUSES:
        raise ValueError(
            f"Invalid node status '{status}'. Must be one of {VALID_PROGRESS_STATUSES}."
        )
    if score is not None:
        if isinstance(score, bool) or not isinstance(score, int) or not (0 <= score <= 100):
            raise ValueError("score must be an integer between 0 and 100.")

    data = dict(user_roadmap.personalized_data or {})
    phases = list(data.get("personalized_phases") or [])
    flat_nodes = []
    target_index = None
    for phase in phases:
        for node in phase.get("nodes") or []:
            if node.get("node_id") == node_id:
                target_index = len(flat_nodes)
            flat_nodes.append(node)

    if target_index is None:
        raise ValueError(f"Node '{node_id}' not found in this roadmap.")

    # Update target node in JSON and in RoadmapProgressLog.
    flat_nodes[target_index]["status"] = status
    now = timezone.now()
    log_row, _ = RoadmapProgressLog.objects.get_or_create(
        user_roadmap=user_roadmap,
        node_id=node_id,
        defaults={"status": status},
    )
    log_row.status = status
    if score is not None:
        log_row.score = score
    if status == RoadmapProgressLog.NodeStatus.COMPLETED:
        log_row.completed_at = now
    log_row.save()

    # Auto-unlock the next downstream locked node when prerequisite completes/skips.
    unlocked_ids = []
    if status in (
        RoadmapProgressLog.NodeStatus.COMPLETED,
        RoadmapProgressLog.NodeStatus.SKIPPED,
    ):
        for downstream in flat_nodes[target_index + 1:]:
            if downstream.get("status") == RoadmapProgressLog.NodeStatus.LOCKED:
                downstream["status"] = RoadmapProgressLog.NodeStatus.UNLOCKED
                RoadmapProgressLog.objects.update_or_create(
                    user_roadmap=user_roadmap,
                    node_id=downstream["node_id"],
                    defaults={"status": RoadmapProgressLog.NodeStatus.UNLOCKED},
                )
                unlocked_ids.append(downstream["node_id"])
                break

    data["personalized_phases"] = phases
    progress_pct = _compute_progress_percentage(data)
    user_roadmap.personalized_data = data
    user_roadmap.progress_percentage = progress_pct
    if progress_pct >= Decimal("100.00"):
        user_roadmap.status = UserPersonalizedRoadmap.Status.COMPLETED
    elif user_roadmap.status == UserPersonalizedRoadmap.Status.COMPLETED:
        user_roadmap.status = UserPersonalizedRoadmap.Status.ACTIVE
    user_roadmap.save(
        update_fields=["personalized_data", "progress_percentage", "status", "updated_at"]
    )
    return user_roadmap, unlocked_ids
