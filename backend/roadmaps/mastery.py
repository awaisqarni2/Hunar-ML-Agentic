"""Normalized activity progress, diagnostic quiz grading, and skill mastery engine.

Separates:
- Completion % (effort-weighted over required activities: read, practice, quiz)
- Skill Mastery % (earned from diagnostic assessments & evaluations, >=70% pass bar)
"""

from __future__ import annotations

import re
from typing import Any

from django.utils import timezone

from .models import (
    AssessmentAttempt,
    SkillMastery,
    TopicActivityProgress,
    TopicLessonCache,
)

MASTERY_PASS_THRESHOLD = 70
DEFAULT_ACTIVITY_SPECS: list[tuple[str, float, bool]] = [
    ("read", 1.0, True),
    ("practice", 1.5, True),
    ("quiz", 1.5, True),
    ("project", 2.0, False),
]


def normalize_key(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")
    return slug[:150] or "topic"


def _iter_roadmap_topics(roadmap) -> list[tuple[int, str, str]]:
    """Return [(milestone_index, module_title, topic_title), ...] in curriculum order."""
    entries: list[tuple[int, str, str]] = []
    seen_keys: set[str] = set()
    for ms_idx, milestone in enumerate(roadmap.milestones.order_by("order", "id")):
        for item in milestone.items or []:
            if not isinstance(item, dict):
                continue
            mod_title = str(item.get("title") or milestone.title or "Module").strip()
            subtopics = item.get("subtopics") or []
            if subtopics:
                for sub in subtopics:
                    t_title = str(sub.get("title") if isinstance(sub, dict) else sub).strip()
                    if not t_title:
                        continue
                    t_key = normalize_key(t_title)
                    if t_key not in seen_keys:
                        seen_keys.add(t_key)
                        entries.append((ms_idx, mod_title, t_title))
            else:
                t_key = normalize_key(mod_title)
                if t_key not in seen_keys:
                    seen_keys.add(t_key)
                    entries.append((ms_idx, mod_title, mod_title))
    return entries


def ensure_roadmap_activity_rows(user, roadmap) -> None:
    """Idempotently seed default 4-activity rows and SkillMastery rows for a roadmap."""
    if roadmap is None or user is None:
        return
    topics = _iter_roadmap_topics(roadmap)
    if not topics:
        return

    existing_activities = {
        (row.topic_key, row.activity_type)
        for row in TopicActivityProgress.objects.filter(user=user, roadmap=roadmap)
    }
    to_create: list[TopicActivityProgress] = []
    seen_skills: dict[str, str] = {}
    for ms_idx, mod_title, topic_title in topics:
        t_key = normalize_key(topic_title)
        s_key = normalize_key(mod_title)
        seen_skills.setdefault(s_key, mod_title)
        for act_type, weight, is_req in DEFAULT_ACTIVITY_SPECS:
            if (t_key, act_type) not in existing_activities:
                existing_activities.add((t_key, act_type))
                to_create.append(
                    TopicActivityProgress(
                        user=user,
                        roadmap=roadmap,
                        milestone_index=ms_idx,
                        topic_key=t_key,
                        topic_title=topic_title[:200],
                        module_title=mod_title[:200],
                        activity_type=act_type,
                        status=TopicActivityProgress.Status.NOT_STARTED,
                        is_required=is_req,
                        effort_weight=weight,
                    )
                )
    if to_create:
        TopicActivityProgress.objects.bulk_create(to_create, ignore_conflicts=True)

    existing_skills = set(
        SkillMastery.objects.filter(user=user, roadmap=roadmap).values_list("skill_key", flat=True)
    )
    skill_rows = [
        SkillMastery(
            user=user,
            roadmap=roadmap,
            skill_key=s_key,
            skill_name=s_name[:200],
        )
        for s_key, s_name in seen_skills.items()
        if s_key not in existing_skills
    ]
    if skill_rows:
        SkillMastery.objects.bulk_create(skill_rows, ignore_conflicts=True)


def _refresh_skill_completion(user, roadmap, module_title: str) -> None:
    s_key = normalize_key(module_title)
    rows = list(
        TopicActivityProgress.objects.filter(
            user=user, roadmap=roadmap, module_title__iexact=module_title, is_required=True
        )
    )
    if not rows:
        return
    total_w = sum(max(0.1, r.effort_weight) for r in rows)
    done_w = sum(
        max(0.1, r.effort_weight)
        for r in rows
        if r.status == TopicActivityProgress.Status.COMPLETED
    )
    comp_pct = round((done_w / total_w) * 100.0, 1) if total_w > 0 else 0.0
    skill_obj, _ = SkillMastery.objects.get_or_create(
        user=user,
        roadmap=roadmap,
        skill_key=s_key,
        defaults={"skill_name": module_title[:200]},
    )
    skill_obj.completion_score = comp_pct
    if skill_obj.attempts_count == 0 and comp_pct > 0 and skill_obj.status == SkillMastery.Status.NOT_STARTED:
        skill_obj.status = SkillMastery.Status.LEARNING
    skill_obj.save(update_fields=["completion_score", "status", "updated_at"])


def record_activity_progress(
    user,
    roadmap,
    *,
    topic_title: str,
    activity_type: str,
    status: str,
    module_title: str = "",
    milestone_index: int = 0,
    time_spent_minutes: int = 0,
    score: int | None = None,
) -> dict[str, Any]:
    """Update a single activity's progress and return the recalculated mastery summary."""
    ensure_roadmap_activity_rows(user, roadmap)
    t_key = normalize_key(topic_title)
    weight_map = {t: (w, req) for t, w, req in DEFAULT_ACTIVITY_SPECS}
    weight, is_req = weight_map.get(activity_type, (1.0, True))

    row, _ = TopicActivityProgress.objects.get_or_create(
        user=user,
        roadmap=roadmap,
        topic_key=t_key,
        activity_type=activity_type,
        defaults={
            "milestone_index": int(milestone_index),
            "topic_title": topic_title[:200],
            "module_title": (module_title or topic_title)[:200],
            "is_required": is_req,
            "effort_weight": weight,
        },
    )
    row.status = status
    if module_title:
        row.module_title = module_title[:200]
    if time_spent_minutes and int(time_spent_minutes) > 0:
        row.time_spent_minutes = int(row.time_spent_minutes or 0) + int(time_spent_minutes)
    if score is not None:
        row.score = max(0, min(100, int(score)))
    if status == TopicActivityProgress.Status.COMPLETED and row.completed_at is None:
        row.completed_at = timezone.now()
    row.save()

    _refresh_skill_completion(user, roadmap, row.module_title or topic_title)
    return compute_roadmap_mastery_summary(user, roadmap)


def _find_cached_quiz_questions(user, topic_title: str) -> list[dict[str, Any]]:
    t_key = topic_title.strip().lower()
    cached = TopicLessonCache.objects.filter(user=user, topic_key=t_key).order_by("-updated_at").first()
    if not cached or not isinstance(cached.payload, dict):
        return []
    for act in cached.payload.get("activities") or []:
        if isinstance(act, dict) and act.get("type") == "quiz" and act.get("questions"):
            return list(act["questions"])
    return []


def grade_and_record_quiz(
    user,
    roadmap,
    *,
    topic_title: str,
    module_title: str = "",
    milestone_index: int = 0,
    submitted_answers: list[int] | None = None,
    score: int | None = None,
    missed_concepts: list[str] | None = None,
    questions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministically grade a quiz attempt, update mastery, and adapt if < 70%."""
    ensure_roadmap_activity_rows(user, roadmap)
    t_key = normalize_key(topic_title)
    effective_module = (module_title or topic_title).strip()

    q_list = list(questions or [])
    if not q_list and submitted_answers is not None:
        q_list = _find_cached_quiz_questions(user, topic_title)

    derived_missed: list[str] = list(missed_concepts or [])
    total_q = len(q_list)
    correct_q = 0

    if submitted_answers is not None and total_q > 0:
        for idx, q in enumerate(q_list):
            chosen = submitted_answers[idx] if idx < len(submitted_answers) else -1
            expected = int(q.get("correct_index", 0))
            if int(chosen) == expected:
                correct_q += 1
            else:
                q_text = str(q.get("question") or topic_title).strip()
                if q_text not in derived_missed:
                    derived_missed.append(q_text[:160])
        final_score = round((correct_q / total_q) * 100)
    else:
        final_score = max(0, min(100, int(score if score is not None else 0)))

    passed = final_score >= MASTERY_PASS_THRESHOLD
    needs_review = not passed
    if needs_review and not derived_missed:
        derived_missed = [topic_title]

    feedback = (
        f"Great mastery on {topic_title} ({final_score}%). Ready to advance to the next topic."
        if passed
        else (
            f"Scored {final_score}% on {topic_title} (below {MASTERY_PASS_THRESHOLD}% mastery bar). "
            f"Marked Needs Review—revisit {', '.join(derived_missed[:2])} and complete practice before advancing."
        )
    )

    attempt = AssessmentAttempt.objects.create(
        user=user,
        roadmap=roadmap,
        topic_key=t_key,
        topic_title=topic_title[:200],
        module_title=effective_module[:200],
        score=final_score,
        passed=passed,
        total_questions=total_q,
        correct_answers=correct_q,
        answers=list(submitted_answers or []),
        missed_concepts=derived_missed,
        feedback=feedback,
    )

    act_status = (
        TopicActivityProgress.Status.COMPLETED
        if passed
        else TopicActivityProgress.Status.NEEDS_REVIEW
    )
    record_activity_progress(
        user,
        roadmap,
        topic_title=topic_title,
        activity_type=TopicActivityProgress.ActivityType.QUIZ,
        status=act_status,
        module_title=effective_module,
        milestone_index=milestone_index,
        score=final_score,
    )

    s_key = normalize_key(effective_module)
    skill_obj, _ = SkillMastery.objects.get_or_create(
        user=user,
        roadmap=roadmap,
        skill_key=s_key,
        defaults={"skill_name": effective_module[:200]},
    )
    if skill_obj.attempts_count > 0:
        new_mastery = round(0.65 * final_score + 0.35 * float(skill_obj.mastery_score), 1)
    else:
        new_mastery = float(final_score)

    skill_obj.mastery_score = new_mastery
    skill_obj.attempts_count = int(skill_obj.attempts_count or 0) + 1
    skill_obj.last_assessed_at = timezone.now()
    if new_mastery >= 80.0:
        skill_obj.status = SkillMastery.Status.MASTERED
    elif new_mastery >= MASTERY_PASS_THRESHOLD:
        skill_obj.status = SkillMastery.Status.LEARNING
    else:
        skill_obj.status = SkillMastery.Status.NEEDS_REVIEW

    existing_weak = list(skill_obj.weak_concepts or [])
    if needs_review:
        for mc in derived_missed:
            if mc not in existing_weak:
                existing_weak.append(mc)
    elif passed and final_score >= 85:
        existing_weak = []
    skill_obj.weak_concepts = existing_weak[:8]
    skill_obj.save()

    # Feed weak concepts into Profile.identified_weaknesses for future adaptation
    if needs_review:
        try:
            profile = user.profile
            prof_weak = list(profile.identified_weaknesses or [])
            seen_lower = {str(w).lower() for w in prof_weak}
            changed = False
            for item in [topic_title] + derived_missed[:2]:
                clean_item = str(item or "").strip()
                if clean_item and clean_item.lower() not in seen_lower:
                    prof_weak.append(clean_item[:120])
                    seen_lower.add(clean_item.lower())
                    changed = True
            if changed:
                profile.identified_weaknesses = prof_weak[-12:]
                profile.save(update_fields=["identified_weaknesses"])
        except Exception:
            pass

    summary = compute_roadmap_mastery_summary(user, roadmap)
    return {
        "attempt_id": attempt.id,
        "topic_title": topic_title,
        "score": final_score,
        "passed": passed,
        "needs_review": needs_review,
        "unlock_next": passed,
        "missed_concepts": derived_missed,
        "feedback": feedback,
        "next_recommended_activity": summary["next_recommended_activity"],
        "summary": summary,
    }


def compute_roadmap_mastery_summary(user, roadmap) -> dict[str, Any]:
    """Compute completion %, separate skill mastery %, time spent, and next CTA."""
    ensure_roadmap_activity_rows(user, roadmap)
    rows = list(TopicActivityProgress.objects.filter(user=user, roadmap=roadmap).order_by("milestone_index", "id"))
    required_rows = [r for r in rows if r.is_required]

    total_w = sum(max(0.1, r.effort_weight) for r in required_rows)
    done_w = sum(
        max(0.1, r.effort_weight)
        for r in required_rows
        if r.status == TopicActivityProgress.Status.COMPLETED
    )
    completion_percent = round((done_w / total_w) * 100.0, 1) if total_w > 0 else 0.0
    activities_completed = sum(1 for r in required_rows if r.status == TopicActivityProgress.Status.COMPLETED)
    needs_review_count = sum(1 for r in rows if r.status == TopicActivityProgress.Status.NEEDS_REVIEW)
    time_spent_minutes = sum(int(r.time_spent_minutes or 0) for r in rows)

    skills_qs = list(SkillMastery.objects.filter(user=user, roadmap=roadmap).order_by("skill_name"))
    assessed_skills = [s for s in skills_qs if s.attempts_count > 0]
    skill_mastery_percent = (
        round(sum(s.mastery_score for s in assessed_skills) / len(assessed_skills), 1)
        if assessed_skills
        else 0.0
    )

    # Prominent Next Recommended Activity:
    # 1) Needs Review first, 2) In Progress, 3) First Not Started required activity
    next_row = (
        next((r for r in rows if r.status == TopicActivityProgress.Status.NEEDS_REVIEW), None)
        or next((r for r in rows if r.status == TopicActivityProgress.Status.IN_PROGRESS), None)
        or next((r for r in required_rows if r.status == TopicActivityProgress.Status.NOT_STARTED), None)
    )
    next_recommended = None
    if next_row is not None:
        next_recommended = {
            "topic_title": next_row.topic_title,
            "module_title": next_row.module_title,
            "activity_type": next_row.activity_type,
            "status": next_row.status,
            "milestone_index": next_row.milestone_index,
            "reason": (
                "Scored below 70% mastery threshold — complete targeted review before advancing."
                if next_row.status == TopicActivityProgress.Status.NEEDS_REVIEW
                else "Pick up where you left off."
                if next_row.status == TopicActivityProgress.Status.IN_PROGRESS
                else "Next step in your personalized roadmap sequence."
            ),
        }

    return {
        "roadmap_id": roadmap.id,
        "completion_percent": completion_percent,
        "skill_mastery_percent": skill_mastery_percent,
        "time_spent_minutes": time_spent_minutes,
        "activities_completed": activities_completed,
        "activities_total_required": len(required_rows),
        "needs_review_count": needs_review_count,
        "next_recommended_activity": next_recommended,
        "skills": [
            {
                "skill_key": s.skill_key,
                "skill_name": s.skill_name,
                "completion_score": s.completion_score,
                "mastery_score": s.mastery_score,
                "status": s.status,
                "attempts_count": s.attempts_count,
                "weak_concepts": s.weak_concepts or [],
            }
            for s in skills_qs
        ],
    }
