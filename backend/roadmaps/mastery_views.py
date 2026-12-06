"""REST API views for normalized activity progress, quiz grading, and skill mastery."""

from __future__ import annotations

import json
from pathlib import Path

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from hunar_ml.llama_client import qwen_health_status

from .mastery import (
    compute_roadmap_mastery_summary,
    grade_and_record_quiz,
    record_activity_progress,
)
from .models import Roadmap, TopicActivityProgress

_DATASET_STATS_PATH = Path(__file__).resolve().parents[2] / "hunar_lm" / "data" / "dataset_stats.json"


def _load_rag_stats() -> dict[str, int]:
    defaults = {
        "verified_roadmaps": 100,
        "scraped_web_docs": 114,
        "dataset_samples": 5400,
    }
    if not _DATASET_STATS_PATH.is_file():
        return defaults
    try:
        stats = json.loads(_DATASET_STATS_PATH.read_text(encoding="utf-8"))
        return {
            "verified_roadmaps": int(stats.get("unique_tracks") or defaults["verified_roadmaps"]),
            "scraped_web_docs": int(stats.get("scraped_web_docs_used") or defaults["scraped_web_docs"]),
            "dataset_samples": int(stats.get("total_samples") or defaults["dataset_samples"]),
        }
    except Exception:
        return defaults


class SystemModelStatusView(APIView):
    """GET /api/v1/system/model-status/ — live AI engine + Hybrid RAG telemetry."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        health = qwen_health_status(timeout=6.0)
        return Response({**health, "rag": _load_rag_stats()})


class RoadmapMasteryView(APIView):
    """GET /api/v1/roadmaps/<id>/mastery/ — effort completion, skill mastery & next CTA."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id):
        roadmap = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        return Response(compute_roadmap_mastery_summary(request.user, roadmap))


class TopicActivityProgressView(APIView):
    """POST /api/v1/roadmaps/<id>/activities/progress/ — log activity progress."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        roadmap = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        data = request.data or {}
        topic_title = str(data.get("topic_title") or "").strip()
        activity_type = str(data.get("activity_type") or "read").strip().lower()
        act_status = str(data.get("status") or "completed").strip().lower()

        if not topic_title:
            return Response(
                {"detail": "topic_title is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if activity_type not in TopicActivityProgress.ActivityType.values:
            return Response(
                {"detail": f"Invalid activity_type '{activity_type}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if act_status not in TopicActivityProgress.Status.values:
            return Response(
                {"detail": f"Invalid status '{act_status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        summary = record_activity_progress(
            request.user,
            roadmap,
            topic_title=topic_title,
            activity_type=activity_type,
            status=act_status,
            module_title=str(data.get("module_title") or "").strip(),
            milestone_index=int(data.get("milestone_index") or 0),
            time_spent_minutes=int(data.get("time_spent_minutes") or 0),
            score=data.get("score"),
        )
        return Response(summary)


class QuizSubmitView(APIView):
    """POST /api/v1/roadmaps/<id>/quizzes/submit/ — grade quiz & update skill mastery."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        roadmap = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        data = request.data or {}
        topic_title = str(data.get("topic_title") or "").strip()
        if not topic_title:
            return Response(
                {"detail": "topic_title is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        submitted_answers = data.get("answers")
        score = data.get("score")
        if submitted_answers is None and score is None:
            return Response(
                {"detail": "Provide either 'answers' or numeric 'score'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = grade_and_record_quiz(
            request.user,
            roadmap,
            topic_title=topic_title,
            module_title=str(data.get("module_title") or "").strip(),
            milestone_index=int(data.get("milestone_index") or 0),
            submitted_answers=submitted_answers,
            score=score,
            missed_concepts=data.get("missed_concepts"),
            questions=data.get("questions"),
        )
        return Response(result)
