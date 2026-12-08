"""Roadmap views (CONTRACT §3).
What they do: list the user's roadmaps, return the active one, create
a new roadmap (built synchronously, in the request — the finished
roadmap comes back directly, no job to poll), and request an
update/replan (also built synchronously, same way). Every query
filters by request.user, so a cross-user id simply returns 404.
Receives: the authenticated, unlocked user. Returns: roadmap JSON.
"""
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from .models import UserVideoChoice, Milestone, PendingRoadmapRequest, Roadmap, RoadmapGeneration
from .serializers import (
    MilestoneCreateSerializer,
    MilestonePatchSerializer,
    RecommendationApplySerializer,
    RoadmapCreateSerializer,
    RoadmapGenerateSerializer,
    RoadmapGenerationSerializer,
    RoadmapPatchSerializer,
    RoadmapProgressSerializer,
    RoadmapSerializer,
    RoadmapUpdateSerializer,
    SubtopicCreateSerializer,
    SubtopicPatchSerializer,
    TopicCreateSerializer,
    TopicPatchSerializer,
)
from .versions import new_version_from


class RoadmapListView(APIView):
    """GET /roadmaps/ — list; POST /roadmaps/ — build a roadmap now.

    One view handles both methods on the same path (CONTRACT §3).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List the user's roadmaps (never anyone else's)."""
        roadmaps = Roadmap.objects.filter(user=request.user).order_by("-created_at")
        return Response(RoadmapSerializer(roadmaps, many=True).data)

    def post(self, request):
        """Build a roadmap now and return it (see RoadmapCreateView)."""
        return RoadmapCreateView().post(request)


class RoadmapActiveView(APIView):
    """GET /roadmaps/active/ — the user's active roadmap, or 404."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return the active roadmap with milestones, or 404 if none."""
        # Highest version first, like _models.active_roadmap():
        # one roadmap per user means there is normally a single
        # Active roadmap; ordering by -version keeps this endpoint
        # agreeing with active_roadmap() if an old account still
        # holds two (from before the one-roadmap rule).
        roadmap = Roadmap.objects.filter(
            user=request.user, status=Roadmap.Status.ACTIVE
        ).order_by("-version").first()
        if roadmap is None:
            return Response({"detail": "No active roadmap."},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(RoadmapSerializer(roadmap).data)


class RoadmapCreateView(APIView):
    """POST /roadmaps/ — build a roadmap now, return it finished.

    Returns the completed roadmap object directly (201) — the
    build runs synchronously inside this request (CONTRACT §3):
    SmartLocal builds take seconds, and an LLM build uses the
    provider with a timeout. A goal with no template and no LLM
    answering is a 400 with a plain message, never a silent
    other-goal roadmap. A standard build needs a real template key
    (400 otherwise) and uses the standard defaults (84 days, 60
    minutes a day); a customised build saves the daily minutes on
    PlanSettings first, so the engine budgets from them.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        """Validate, build synchronously, return the roadmap."""
        from agents.roadmap_engine import all_templates, build_roadmap

        serializer = RoadmapCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        build_mode = data.get("build_mode", "customised")
        standard_key = (data.get("standard_key") or "").strip()
        if build_mode == "standard":
            # The one registry (hardcoded + stored): an uploaded
            # or agent-built template is a valid standard_key too.
            # Vendored-only goals have no standard build — the
            # vendored rows were deleted (migration 0010) and the
            # snapshot files are not library entries.
            if standard_key not in all_templates():
                return Response(
                    {"detail": "Unknown standard roadmap. Pick one from "
                               "GET /api/v1/roadmaps/standard/."},
                    status=status.HTTP_400_BAD_REQUEST)
            days = 84
            daily_minutes = 60
        else:
            from profiles.models import PlanSettings

            days = data["days"]
            daily_minutes = data["daily_minutes"]
            settings_obj, _ = PlanSettings.objects.get_or_create(
                user=request.user)
            settings_obj.daily_minutes = daily_minutes
            # The form states the minutes, so this is a real choice now.
            settings_obj.daily_minutes_explicit = True
            settings_obj.save(update_fields=["daily_minutes",
                                             "daily_minutes_explicit"])
        try:
            roadmap = build_roadmap(
                request.user, goal=data["goal"], days=days,
                style=data["style"],
                custom_requirements=data.get("custom_style", ""),
                build_mode=build_mode, standard_key=standard_key)
        except ValueError as exc:
            return Response({"detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response(RoadmapSerializer(roadmap).data,
                        status=status.HTTP_201_CREATED)


class GenerateRoadmapThrottle(UserRateThrottle):
    """At most 5 roadmap builds per user per hour.

    A build is the most expensive thing Hunar does (research +
    LLM), so one user cannot hammer it. Defined here, not in
    settings.py — the project has no throttling configured there
    and this throttle belongs to this one endpoint only.
    """

    rate = "5/hour"


class RoadmapGenerateView(APIView):
    """POST /roadmaps/generate/ — queue a roadmap build, build it now.

    The build runs synchronously inside this request (there is no
    worker yet), exactly like POST /reports/request/ does: a
    RoadmapGeneration row is created first, the generation
    service (agents.roadmap_engine.generate_roadmap_for_user)
    updates the row's step fields as it goes, and the row ends
    done with the built Roadmap attached — or failed with a plain
    error message. A client that times out can keep polling
    GET /roadmaps/generate/<id>/ and still see the result.
    GET on this path lists the user's own queue rows, newest first.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get_throttles(self):
        """Throttle the POST only — listing the queue is free."""
        if self.request.method == "POST":
            return [GenerateRoadmapThrottle()]
        return []

    def get(self, request):
        """List the user's generation rows, newest first."""
        rows = RoadmapGeneration.objects.filter(
            user=request.user).order_by("-created_at")
        return Response(RoadmapGenerationSerializer(rows, many=True).data)

    def post(self, request):
        """Create a queue row and run asynchronously (default in server) or synchronously."""
        import sys
        from django.conf import settings as django_settings
        from agents.deep_roadmap_pipeline import initial_deep_steps

        serializer = RoadmapGenerateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Determine async vs sync: async by default in real server; overridable
        # via settings.ROADMAP_ASYNC_ENABLED or explicit async_mode in body.
        default_async = getattr(
            django_settings, "ROADMAP_ASYNC_ENABLED", "pytest" not in sys.modules
        )
        run_async = (
            bool(data["async_mode"])
            if data.get("async_mode") is not None
            else bool(default_async)
        )

        start_date_str = (
            data["start_date"].isoformat()
            if data.get("start_date") is not None
            else None
        )
        params = {
            "days": data["days"],
            "daily_minutes": data["daily_minutes"],
            "working_days": data.get("working_days"),
            "start_date": start_date_str,
            "level": data.get("level") or "",
            "hours_per_week": data.get("hours_per_week"),
            "replace_old": True,
        }

        if run_async:
            from .worker import submit_generation

            row = RoadmapGeneration.objects.create(
                user=request.user,
                goal=data["goal"],
                status=RoadmapGeneration.Status.QUEUED,
                steps=initial_deep_steps(),
                percent=0,
                params=params,
            )
            submit_generation(row.id)
            return Response(
                RoadmapGenerationSerializer(row).data,
                status=status.HTTP_202_ACCEPTED,
            )

        # Legacy synchronous path (used by existing synchronous test suite)
        row = RoadmapGeneration.objects.create(
            user=request.user, goal=data["goal"],
            status=RoadmapGeneration.Status.QUEUED,
            params=params)
        row.status = RoadmapGeneration.Status.PROCESSING
        row.save(update_fields=["status"])
        try:
            from agents import roadmap_engine

            generate = getattr(roadmap_engine,
                               "generate_roadmap_for_user", None)
            if generate is None:
                raise ValueError(
                    "Roadmap generation is not available yet.")
            roadmap = generate(
                request.user, goal=data["goal"], days=data["days"],
                daily_minutes=data["daily_minutes"],
                level=data.get("level") or "",
                hours_per_week=data.get("hours_per_week"),
                generation_row=row)
        except ValueError as exc:
            row.status = RoadmapGeneration.Status.FAILED
            row.error = str(exc)
            row.save(update_fields=["status", "error"])
            return Response(
                {"detail": str(exc),
                 "generation": RoadmapGenerationSerializer(row).data},
                status=status.HTTP_400_BAD_REQUEST)
        row.roadmap = roadmap
        row.status = RoadmapGeneration.Status.DONE
        row.percent = 100
        row.save(update_fields=["roadmap", "status", "percent"])
        return Response(RoadmapGenerationSerializer(row).data,
                        status=status.HTTP_202_ACCEPTED)


class RoadmapGenerationCancelView(APIView):
    """POST /roadmaps/generate/<id>/cancel/ — cancel a queued or running build."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, pk):
        from django.utils import timezone as _tz

        row = RoadmapGeneration.objects.filter(id=pk, user=request.user).first()
        if row is None:
            return Response({"detail": "Roadmap generation not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if row.status in (RoadmapGeneration.Status.DONE, RoadmapGeneration.Status.FAILED):
            return Response(RoadmapGenerationSerializer(row).data)
        row.cancelled = True
        if row.status == RoadmapGeneration.Status.QUEUED:
            row.status = RoadmapGeneration.Status.CANCELLED
            row.finished_at = _tz.now()
            row.save(update_fields=["cancelled", "status", "finished_at"])
        else:
            row.save(update_fields=["cancelled"])
        return Response(RoadmapGenerationSerializer(row).data)


class RoadmapGenerationStreamView(APIView):
    """GET /roadmaps/generate/<id>/stream/ — SSE progress stream (with polling fallback)."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, pk):
        import json as _json
        import time as _time
        from django.http import StreamingHttpResponse

        row = RoadmapGeneration.objects.filter(id=pk, user=request.user).first()
        if row is None:
            return Response({"detail": "Roadmap generation not found."},
                            status=status.HTTP_404_NOT_FOUND)

        terminal = {
            RoadmapGeneration.Status.DONE,
            RoadmapGeneration.Status.FAILED,
            RoadmapGeneration.Status.CANCELLED,
        }

        def event_stream():
            last_sig = None
            max_ticks = 180  # up to ~3 minutes per SSE connection
            for tick in range(max_ticks):
                cur = RoadmapGeneration.objects.filter(
                    id=pk, user=request.user
                ).first()
                if cur is None:
                    break
                payload = RoadmapGenerationSerializer(cur).data
                sig = (
                    payload["status"],
                    payload["percent"],
                    payload["current_step"],
                    _json.dumps(payload.get("steps") or [], sort_keys=True),
                )
                if sig != last_sig:
                    last_sig = sig
                    ev_name = payload["status"] if payload["status"] in terminal else "progress"
                    yield f"event: {ev_name}\ndata: {_json.dumps(payload)}\n\n"
                if cur.status in terminal:
                    break
                _time.sleep(0.5 if tick < 10 else 1.0)

        resp = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
        resp["Cache-Control"] = "no-cache"
        resp["X-Accel-Buffering"] = "no"
        return resp


class RoadmapGenerationDetailView(APIView):
    """GET /roadmaps/generate/<id>/ — one queue row, owner only."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, pk):
        """Return the row, or 404 when it is not this user's."""
        row = RoadmapGeneration.objects.filter(
            id=pk, user=request.user).first()
        if row is None:
            return Response({"detail": "Roadmap generation not found."},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(RoadmapGenerationSerializer(row).data)


class RoadmapGenerationLatestView(APIView):
    """GET /roadmaps/generate/latest/ — the newest queue row, or 404."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return the newest row, or 404 when the user has none."""
        row = RoadmapGeneration.objects.filter(
            user=request.user).order_by("-created_at").first()
        if row is None:
            return Response({"detail": "No roadmap generation yet."},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(RoadmapGenerationSerializer(row).data)


class RoadmapProgressView(APIView):
    """PATCH /roadmaps/<id>/progress/ — mark one topic Done / Pending.

    Moves the topic's REAL tasks, never a separate dead state
    (the same pattern as TopicStatusView): done=True marks every
    DailyTask for the item's base title Done; done=False puts
    them back to Pending. Tasks are never deleted here. Returns
    the new overall progress, recomputed the same way the
    Roadmap serializer does it. Owner only (404 otherwise);
    an out-of-range item index is a 400.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def patch(self, request, roadmap_id):
        """Apply done/pending to the item's tasks; return progress."""
        serializer = RoadmapProgressSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        milestone = Milestone.objects.filter(
            id=data["milestone_id"], roadmap=roadmap).first()
        if milestone is None:
            return Response({"detail": "Milestone not found."},
                            status=status.HTTP_404_NOT_FOUND)
        items = milestone.items or []
        item_index = data["item_index"]
        if item_index < 0 or item_index >= len(items):
            return Response({"detail": "Item not found."},
                            status=status.HTTP_400_BAD_REQUEST)
        item = items[item_index]
        # The item's tasks, matched by base title (a split item's
        # " (continued)" parts count as the same topic).
        from tasks.models import DailyTask
        from tasks.services import _base_title

        base = (item.get("title") or "").strip()
        tasks = [task for task in DailyTask.objects.filter(user=request.user)
                 if _base_title(task.title) == base] if base else []
        done = data["done"]
        for task in tasks:
            if done:
                task.status = "Done"
                task.completion_method = "Chat"
            else:
                task.status = "Pending"
                task.completion_method = None
            task.save(update_fields=["status", "completion_method"])
        # Recomputed through the serializer itself, so this number
        # can never drift from the one the Roadmap page shows.
        overall = RoadmapSerializer(roadmap).data["overall_progress"]
        return Response({
            "roadmap_id": roadmap.id,
            "milestone_id": milestone.id,
            "item_index": item_index,
            "done": done,
            "overall_progress": overall,
        })


class RoadmapUpdateView(APIView):
    """POST /roadmaps/<id>/update/ — replan now, return it finished.

    The replan rebuilds THIS roadmap (its goal, days and style —
    never the profile goal at a default length) synchronously, in
    this request, and returns the new version directly (201).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        """Validate reason, rebuild synchronously, return the roadmap."""
        from agents.roadmap_engine import build_roadmap

        serializer = RoadmapUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # get_object_or_404 scoped to this user: cross-user -> 404.
        roadmap = Roadmap.objects.filter(id=roadmap_id, user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        goal = roadmap.title.replace(" Roadmap", "")
        try:
            new_roadmap = build_roadmap(
                request.user, goal=goal, days=roadmap.total_days,
                reason=serializer.validated_data["reason_text"],
                style=roadmap.style,
                custom_requirements=roadmap.custom_style or "")
        except ValueError as exc:
            return Response({"detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response(RoadmapSerializer(new_roadmap).data,
                        status=status.HTTP_201_CREATED)


class RoadmapPendingView(APIView):
    """GET /roadmaps/pending/ — the unanswered replace-or-keep question.

    Returns {"pending": null} when nothing is waiting, else
    {"pending": {"goal": ..., "duration_days": ..., "daily_minutes": ...}}.
    The frontend calls this after a page refresh so it can show the
    question again with its two quick-reply buttons.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return the user's pending roadmap request, or null."""
        pending = PendingRoadmapRequest.objects.filter(
            user=request.user).first()
        if pending is None:
            return Response({"pending": None})
        return Response({"pending": {
            "goal": pending.goal,
            "duration_days": pending.duration_days,
            "weeks": pending.weeks,
            "daily_minutes": pending.daily_minutes,
            "style": pending.style,
            "custom_style_description": pending.custom_style_description,
            "custom_requirements": pending.custom_style_description,
            # "standard" or "customised" ("" = mode not picked yet).
            "build_mode": pending.build_mode,
            # The setup stage chat is waiting on: "mode", "skills",
            # "minutes", "daysmins", or "" (waiting on the
            # replace-confirmation answer).
            "awaiting": pending.awaiting,
        }})


class RoadmapActivateView(APIView):
    """POST /roadmaps/<id>/activate/ — make this roadmap the Active one.

    Sets the named roadmap Active and archives the user's other
    Active roadmaps, so the Roadmap page can switch to an archived
    roadmap (for example, back to the one a replace archived).
    Returns the roadmap JSON. A roadmap id that is not this user's
    returns 404.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        """Activate one roadmap, archive the user's other Active ones."""
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        Roadmap.objects.filter(user=request.user,
                               status=Roadmap.Status.ACTIVE).exclude(
            id=roadmap.id).update(status=Roadmap.Status.ARCHIVED)
        roadmap.status = Roadmap.Status.ACTIVE
        roadmap.save(update_fields=["status"])
        # The tasks on Today / the Dashboard still belong to the
        # roadmap that was Active before this switch: rebuild the
        # next 7 days from the roadmap that is Active now, or Today
        # keeps showing the old roadmap's work.
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(roadmap).data)


class MilestoneDetailsView(APIView):
    """POST /roadmaps/<id>/milestones/<index>/details/ — deep research.

    Breaks one big milestone into a DETAILED study guide: first the
    milestone's main topics/headings, then under EACH topic ALL the
    sub-topics the user must cover, in order — the full detail, not
    just recommended videos and docs (resources are supporting
    material per topic, never the content itself). The guide also
    says why the milestone matters for jobs, what mistakes to
    avoid, and the effective way to cover it. The guide is cached
    on the Milestone row (`details`), so a second click is instant
    and never calls the LLM again — but a cache in the OLD shape
    (a plain topic list with no sub-topics) is regenerated on the
    next click, so existing roadmaps get the detailed structure
    too. The milestone's own study guidance ("mistakes to avoid" /
    "effective way") rides along in the reply. `index` is the
    milestone's 0-based position in the roadmap (the order the
    Roadmap page shows). A roadmap id that is not this user's, or
    an index out of range, returns 404. No provider or model name
    ever appears in the reply — Hunar never tells the user which
    model researched anything.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, index):
        """Research (or return the cached) guide for one milestone."""
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        milestones = list(Milestone.objects.filter(
            roadmap=roadmap).order_by("order", "id"))
        if index < 0 or index >= len(milestones):
            return Response({"detail": "Milestone not found."},
                            status=status.HTTP_404_NOT_FOUND)
        milestone = milestones[index]
        from agents.roadmap_engine import _guide_is_detailed

        cached = milestone.details or {}
        if _guide_is_detailed(cached):
            # Already researched in the detailed shape: instant,
            # no LLM call.
            return Response(_details_reply(milestone, cached, "cached"))
        # No cache, or an OLD-shape cache (plain topic list, no
        # sub-topics): research the detailed guide and save it.
        from agents.roadmap_engine import research_milestone_topics

        goal = roadmap.title.replace(" Roadmap", "")
        guide, source = research_milestone_topics(
            milestone, goal, roadmap.title)
        milestone.details = guide
        milestone.save(update_fields=["details"])
        return Response(_details_reply(milestone, guide, source))


def _details_reply(milestone, guide, source):
    """Build the Details reply from a guide dict (cached or fresh).

    Receives: the Milestone row, the guide dict, and the source
    ("llm" / "offline" / "cached"). Returns: the reply dict —
    why it matters, the sequenced topics with their sub-topics,
    mistakes to avoid, and the effective way. `topics` is kept as
    an alias for `sequence` so older readers of this endpoint
    still find the list. Never includes a provider/model name.
    """
    sequence = guide.get("sequence") or []
    return {
        "milestone": milestone.title,
        "why_it_matters": guide.get("why_it_matters") or "",
        "sequence": sequence,
        "topics": sequence,
        "mistakes_to_avoid": guide.get("mistakes_to_avoid")
                              or milestone.mistakes_to_avoid,
        "effective_way": guide.get("effective_way")
                         or milestone.effective_way,
        "source": source,
    }


class RoadmapPatchView(APIView):
    """PATCH /roadmaps/<id>/ — edit title / goal / style by hand.

    SRS §3.2.5: a manual edit is saved as a NEW roadmap version
    (reason "User Request") and the old version is archived — the
    old row is never overwritten in place. Owner only (cross-user
    id -> 404). A goal change also updates the Profile goal.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id):
        """Return the full nested roadmap (Roadmap -> Milestone ->
        Day -> Topic -> Sub-topic) for the owner; 404 otherwise.

        CONTRACT §6: this is the shape the Roadmap page reads.
        Any version can be fetched by id (the active one is
        /roadmaps/active/); cross-user id -> 404.
        """
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(RoadmapSerializer(roadmap).data)

    def patch(self, request, roadmap_id):
        """Validate, save the edit as a new version, return it."""
        serializer = RoadmapPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        data = serializer.validated_data
        new_roadmap = new_version_from(
            request.user, roadmap,
            title=data.get("title"),
            description=data.get("description"),
            goal=data.get("goal"),
            style=data.get("style"),
            change_reason="User Request",
            change_summary="Edited by hand on the Roadmap page.",
        )
        # A hand edit saves a NEW version with NEW milestone rows:
        # rebuild the next 7 days of tasks from it, or Today keeps
        # showing tasks tied to the archived version's milestones.
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data)


class MilestonePatchView(APIView):
    """PATCH /roadmaps/<id>/milestones/<milestone_id>/ — edit a milestone.

    SRS §3.2.5: title, description, duration_days (moves end_date)
    and items can all be edited; like any manual edit, the change
    is saved as a NEW roadmap version and the old one is archived.
    `order` (0-based) moves the milestone inside the roadmap.
    DELETE removes the milestone (its topics' Pending tasks are
    deleted; Done tasks stay as completed history). Owner only
    (cross-user id -> 404).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def patch(self, request, roadmap_id, milestone_id):
        """Validate, save the edit as a new version, return the roadmap."""
        serializer = MilestonePatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        milestone = Milestone.objects.filter(
            id=milestone_id, roadmap=roadmap).first()
        if milestone is None:
            return Response({"detail": "Milestone not found."},
                            status=status.HTTP_404_NOT_FOUND)
        validated = dict(serializer.validated_data)
        if "items" in validated and isinstance(validated["items"], list):
            from knowledge.tavily import extract_youtube_id, normalize_youtube_url

            old_items = [it for it in (milestone.items or []) if isinstance(it, dict)]
            old_by_title = {
                (it.get("title") or "").strip().lower(): it
                for it in old_items if it.get("title")
            }
            norm_items = []
            for idx, raw_it in enumerate(validated["items"]):
                if not isinstance(raw_it, dict):
                    norm_items.append(raw_it)
                    continue
                it = dict(raw_it)
                prev = old_by_title.get((it.get("title") or "").strip().lower())
                if prev is None and idx < len(old_items):
                    prev = old_items[idx]
                prev_vid = extract_youtube_id((prev or {}).get("video_url") or "")

                if "video_url" in it:
                    raw_v = str(it.get("video_url") or "").strip()
                    new_vid = extract_youtube_id(raw_v) if raw_v else ""
                    if new_vid:
                        canon_url = normalize_youtube_url(new_vid)
                        it["video_url"] = canon_url
                        v_title = (it.get("video_title") or it.get("title") or "Module Video").strip()
                        it["video_title"] = v_title
                        other_res = [
                            r for r in (it.get("resources") or [])
                            if isinstance(r, dict) and r.get("type") != "video"
                        ]
                        it["resources"] = [{
                            "title": v_title,
                            "url": canon_url,
                            "type": "video",
                            "is_free": True,
                            "is_search_suggestion": False,
                        }] + other_res
                        if new_vid != prev_vid:
                            it.pop("video_topics", None)
                            it.pop("video_selection_reason", None)
                            it.pop("video_candidates_compared", None)
                            it.pop("recommended_videos", None)
                            it["transcript_extracted"] = False
                    elif raw_v == "":
                        it["video_url"] = ""
                        it["resources"] = [
                            r for r in (it.get("resources") or [])
                            if isinstance(r, dict) and r.get("type") != "video"
                        ]
                norm_items.append(it)
            validated["items"] = norm_items

        new_roadmap = new_version_from(
            request.user, roadmap,
            milestone_overrides={milestone.id: validated},
            change_reason="User Request",
            change_summary=f"Milestone '{milestone.title}' edited by hand.",
        )
        # The edit may have changed the milestone's topics: rebuild
        # the next 7 days of tasks from the new version, or Today
        # keeps showing the old topics and never schedules the new
        # ones (the week view only refreshes when its window is
        # empty, so a stale list would sit there for days).
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data)

    def delete(self, request, roadmap_id, milestone_id):
        """Delete the milestone as a new version; drop its tasks."""
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        milestone = Milestone.objects.filter(
            id=milestone_id, roadmap=roadmap).first()
        if milestone is None:
            return Response({"detail": "Milestone not found."},
                            status=status.HTTP_404_NOT_FOUND)
        _drop_topic_tasks(request.user, milestone)
        new_roadmap = new_version_from(
            request.user, roadmap,
            milestone_overrides={"__delete__": [milestone.id]},
            change_reason="User Request",
            change_summary=f"Milestone '{milestone.title}' deleted.",
        )
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data)


class MilestoneListView(APIView):
    """POST /roadmaps/<id>/milestones/ — add a milestone.

    The new milestone is appended at the end (dated after the last
    one) and saved as a NEW roadmap version (reason "User Request").
    Owner only (cross-user id -> 404).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        """Validate, add the milestone as a new version, return it."""
        serializer = MilestoneCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        data = serializer.validated_data
        new_roadmap = new_version_from(
            request.user, roadmap,
            milestone_overrides={"__add__": [{
                "title": data["title"],
                "description": data.get("description", ""),
                "duration_days": data.get("duration_days", 7),
                "items": list(data.get("items") or []),
            }]},
            change_reason="User Request",
            change_summary=f"Milestone '{data['title']}' added.",
        )
        # The new milestone's topics need scheduling: rebuild the
        # next 7 days, or the added topics never appear on Today.
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data,
                        status=status.HTTP_201_CREATED)


class RoadmapUploadView(APIView):
    """POST /roadmaps/upload/ — build a roadmap from the user's file.

    SRS §3.2.13: the user uploads a custom roadmap file (PDF or
    plain text, at most 5 MB). The system reads the file and builds
    the roadmap EXACTLY as written, as a new version (source
    "Uploaded"). The Roadmap Agent then compares it with the goal
    and skills and returns recommendations — each one is applied
    ONLY when the user accepts it (see RecommendationView).
    Returns {roadmap, recommendations: [{index, text}]}.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        """Parse the file, save the roadmap as written, recommend gaps."""
        uploaded = request.FILES.get("file") or request.FILES.get("roadmap")
        if uploaded is None:
            return Response(
                {"detail": "No file uploaded. Send it as 'file'."},
                status=status.HTTP_400_BAD_REQUEST)
        if uploaded.size > 5 * 1024 * 1024:
            return Response(
                {"detail": "Roadmap files must be 5MB or smaller."},
                status=status.HTTP_400_BAD_REQUEST)
        name = (uploaded.name or "").lower()
        if name.endswith(".pdf"):
            from profiles.views import _extract_pdf_text

            text, error = _extract_pdf_text(uploaded)
            if error:
                return Response({"detail": error},
                                status=status.HTTP_400_BAD_REQUEST)
        elif name.endswith(".txt"):
            try:
                text = uploaded.read().decode("utf-8")
            except UnicodeDecodeError:
                return Response(
                    {"detail": "This text file is not UTF-8 text."},
                    status=status.HTTP_400_BAD_REQUEST)
        else:
            return Response(
                {"detail": "Only PDF or plain-text (.txt) files are "
                           "accepted."},
                status=status.HTTP_400_BAD_REQUEST)
        from agents import _models as _agent_models
        from agents import tools
        from tasks.services import assign_tasks
        from .upload import build_recommendations, parse_uploaded_text

        profile = _agent_models.get_profile(request.user)
        try:
            plan = parse_uploaded_text(text, goal=profile.goal or "")
        except ValueError as exc:
            return Response({"detail": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
        # Milestone dates: spread over the plan's total days, in order.
        from datetime import date as _date
        from datetime import timedelta as _timedelta
        from knowledge.tavily import (
            get_tavily_api_key,
            research_module_unique_topics,
            select_best_module_video,
            sequence_module_topics,
        )

        cursor = _date.today()
        has_tavily = bool(get_tavily_api_key())
        goal_hint = profile.goal or ""
        for milestone in plan["milestones"]:
            span = max(1, int(milestone.get("duration_days") or 7))
            milestone["start_date"] = cursor
            milestone["end_date"] = cursor + _timedelta(days=span - 1)
            for item in milestone.get("items") or []:
                mod_title = (item.get("title") or goal_hint or "Module").strip()
                subs = list(item.get("subtopics") or [])
                if len(subs) < 4:
                    tr = research_module_unique_topics(goal_hint, mod_title, existing_topics=subs, allow_llm=False)
                    subs = tr.get("topics") or subs
                item["subtopics"] = [s["title"] for s in sequence_module_topics(mod_title, subs, goal_text=goal_hint, allow_llm=False)][:12]
                if not item.get("video_url") and has_tavily:
                    best = select_best_module_video(goal_hint, mod_title, target_topics=item["subtopics"], allow_llm=False)
                    if best:
                        item["video_url"] = best["url"]
                        item["video_title"] = best["title"]
                        item["recommended_videos"] = list(best.get("recommended_videos") or [])[:3]
            cursor = milestone["end_date"] + _timedelta(days=1)
        plan["source"] = "Uploaded"
        roadmap = tools.save_roadmap(
            request.user.id, plan,
            change_reason="Uploaded by user",
            change_summary="Roadmap built exactly as written in the "
                           "uploaded file.",
            style="custom",
            custom_requirements="Uploaded by user — kept exactly as "
                                "written in the file.",
        )
        recommendations = build_recommendations(
            plan, profile.goal or "", list(profile.skills or []))
        roadmap.recommendations = recommendations
        roadmap.save(update_fields=["recommendations"])
        assign_tasks(request.user, days_ahead=7)
        return Response({
            "roadmap": RoadmapSerializer(roadmap).data,
            "recommendations": [
                {"index": rec["index"], "text": rec["text"]}
                for rec in recommendations
            ],
        }, status=status.HTTP_201_CREATED)


class RecommendationView(APIView):
    """POST /roadmaps/<id>/recommendations/ — accept or reject one.

    SRS §3.2.13: a recommendation is applied ONLY when the user
    agrees (accept=true). Rejecting (accept=false) keeps the
    uploaded roadmap exactly as written. Accepting an "add
    milestone" / "add item" recommendation saves a NEW roadmap
    version (reason "Recommendation accepted") with the change
    applied; a "note" recommendation has nothing to apply, so
    accepting it only marks it read. Owner only (404 otherwise).
    Returns {roadmap, recommendations: [{index, text, status}],
    applied: bool}.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        """Apply or reject the recommendation at `index`."""
        serializer = RecommendationApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        index = serializer.validated_data["index"]
        accept = serializer.validated_data["accept"]
        recs = list(roadmap.recommendations or [])
        rec = next((r for r in recs if r.get("index") == index), None)
        if rec is None:
            return Response({"detail": "Recommendation not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if not accept:
            rec["status"] = "rejected"
            roadmap.recommendations = recs
            roadmap.save(update_fields=["recommendations"])
            return Response({
                "roadmap": RoadmapSerializer(roadmap).data,
                "recommendations": _public_recs(recs),
                "applied": False,
            })
        action = rec.get("action") or {}
        kind = action.get("type")
        if kind == "note":
            # Nothing to change — accepting only marks it read.
            rec["status"] = "applied"
            roadmap.recommendations = recs
            roadmap.save(update_fields=["recommendations"])
            return Response({
                "roadmap": RoadmapSerializer(roadmap).data,
                "recommendations": _public_recs(recs),
                "applied": True,
            })
        if kind == "add_milestone":
            overrides = {"__add__": [{
                "title": action.get("title", "New milestone"),
                "description": action.get("description", ""),
                "duration_days": 7,
                "items": action.get("items", []),
            }]}
            new_recs = [dict(r) for r in recs]
            for r in new_recs:
                if r.get("index") == index:
                    r["status"] = "applied"
            new_roadmap = new_version_from(
                request.user, roadmap,
                milestone_overrides=overrides,
                recommendations=new_recs,
                change_reason="Recommendation accepted",
                change_summary=f"Added milestone "
                               f"'{action.get('title', '')}' from a "
                               "recommendation.",
            )
        elif kind == "add_item":
            milestones = list(Milestone.objects.filter(
                roadmap=roadmap).order_by("order", "id"))
            position = int(action.get("milestone_index") or 0)
            if position < 0 or position >= len(milestones):
                return Response(
                    {"detail": "Recommendation target not found."},
                    status=status.HTTP_400_BAD_REQUEST)
            target = milestones[position]
            items = list(target.items or [])
            items.append(action.get("item") or {})
            new_recs = [dict(r) for r in recs]
            for r in new_recs:
                if r.get("index") == index:
                    r["status"] = "applied"
            new_roadmap = new_version_from(
                request.user, roadmap,
                milestone_overrides={target.id: {"items": items}},
                recommendations=new_recs,
                change_reason="Recommendation accepted",
                change_summary="Added a topic from a recommendation.",
            )
        else:
            return Response(
                {"detail": "Unknown recommendation action."},
                status=status.HTTP_400_BAD_REQUEST)
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response({
            "roadmap": RoadmapSerializer(new_roadmap).data,
            "recommendations": _public_recs(new_roadmap.recommendations),
            "applied": True,
        })


def _public_recs(recs):
    """The user-facing shape of recommendations: index, text, status."""
    return [{"index": r.get("index"), "text": r.get("text"),
             "status": r.get("status", "pending")} for r in (recs or [])]


# ---------------------------------------------------------------------------
# Standard roadmaps library + per-topic view (roadmap.sh-style depth).
# ---------------------------------------------------------------------------

class StandardLibraryView(APIView):
    """GET /roadmaps/standard/ — every standard roadmap, in full.

    Any logged-in, unlocked user can browse it: the full detail of
    the whole standard library — the 9 curated templates, the
    vendored-only roles, and any admin-uploaded template that is
    active — straight from the one registry
    (agents.roadmap_engine.standard_library), so the frontend can
    show a standard roadmap without building it. Deactivated
    templates are hidden here. Nothing here touches user roadmaps.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return {standards: [...]} with every template in full."""
        from agents.roadmap_engine import standard_library

        return Response({"standards": standard_library()})


def _topic_search_url(item):
    """A YouTube search link for one topic (never an invented video).

    Receives: an item dict. Returns: a youtube.com results URL for
    the item's title + channel. Used when the template carries no
    verified video_url for the topic.
    """
    from urllib.parse import quote_plus

    query = f"{item.get('title', '')} {item.get('video_channel', '')} tutorial".strip()
    return ("https://www.youtube.com/results?search_query="
            + quote_plus(query))


def _matching_tasks(user, item_title):
    """The user's DailyTasks for one roadmap item, in date order.

    Receives: a User + an item title. Returns: the matching task
    rows. A task matches when its title, with every trailing
    " (continued)" stripped, is the item title — assign_tasks
    splits a big item across days that way, and rows made before
    the stacking fix may carry the suffix twice ("X (continued)
    (continued)"), so the match is by base title, not by one exact
    suffix. Matching is by title, not by milestone: a new roadmap
    version gets new Milestone rows, but work the user already did
    on a topic still counts for that topic.
    """
    from tasks.models import DailyTask
    from tasks.services import _base_title

    base = (item_title or "").strip()
    if not base:
        return []
    rows = DailyTask.objects.filter(user=user).order_by("date", "id")
    return [row for row in rows if _base_title(row.title) == base]


def _topic_status(tasks):
    """The topic's status from its real tasks: "Done" or "Learning".

    Receives: the matching DailyTask rows. Returns: "Done" only
    when tasks exist and every one of them is Done; anything else
    (no tasks yet, or any still Pending) is "Learning".
    """
    if not tasks:
        return "Learning"
    return "Done" if all(task.status == "Done" for task in tasks) \
        else "Learning"


def _topic_payload(user, roadmap, milestone, item_index, item):
    """The topic reply: video, docs, sub-topics, practice, live status.

    Receives: the User, the Roadmap + Milestone rows, the item's
    0-based index in the milestone, and the item dict itself.
    Returns: the topic dict — video (a real link only when the
    template carries a verified video_url, else a search link),
    docs, sub-topics, practice, status, and the matching tasks.
    Sub-topics come from the item's stored list when one exists
    (RAG enrichment / hand edits), else derived from its
    description — the same helper the nested serializer uses.
    """
    from agents.roadmap_engine import item_subtopics_list

    tasks = _matching_tasks(user, item.get("title", ""))
    video_url = (item.get("video_url") or "").strip() or None
    doc_url = (item.get("doc_url") or "").strip()
    return {
        "roadmap_id": roadmap.id,
        "milestone_id": milestone.id,
        "milestone_title": milestone.title,
        "item_index": item_index,
        "topic": item.get("title", ""),
        "description": item.get("description", ""),
        "minutes": item.get("minutes", 0),
        "video": {
            "title": item.get("video_title", ""),
            "channel": item.get("video_channel", ""),
            "url": video_url,
            "search_url": _topic_search_url(item),
        },
        "docs": ([{"title": item.get("doc_title", "")
                            or "Official docs",
                    "url": doc_url}] if doc_url else []),
        "sub_topics": item_subtopics_list(item),
        "practice": item.get("practice", ""),
        "status": _topic_status(tasks),
        "tasks": [{"id": task.id, "title": task.title,
                   "date": str(task.date), "status": task.status}
                  for task in tasks],
    }


def _get_topic(request, roadmap_id, milestone_id, item_index):
    """Load one topic for the topic endpoints, or None.

    Receives: the request + roadmap id, milestone id, item index.
    Returns: (roadmap, milestone, item) on success, else None —
    a roadmap that is not this user's, a missing milestone, and
    an out-of-range item all read as the same 404, so another
    user's roadmap is never distinguishable from a missing one.
    """
    roadmap = Roadmap.objects.filter(id=roadmap_id,
                                     user=request.user).first()
    if roadmap is None:
        return None
    milestone = Milestone.objects.filter(id=milestone_id,
                                         roadmap=roadmap).first()
    if milestone is None:
        return None
    items = milestone.items or []
    if item_index < 0 or item_index >= len(items):
        return None
    return roadmap, milestone, items[item_index]


class RoadmapTopicView(APIView):
    """GET /roadmaps/<id>/milestones/<milestone_id>/topics/<item_index>/.

    One topic of a roadmap: its video, docs, sub-topics, practice
    and status, from the user's real tasks. `?day=<n>` addresses
    the panel by day as well — the reply then also carries
    day_number + date (400 when that day is not in this milestone).
    PATCH renames/edits the topic (title, description, minutes) or
    moves it (`order`: its new 0-based position in the milestone);
    DELETE removes it. PATCH/DELETE save a NEW roadmap version
    (reason "User Request") and keep tasks consistent: renaming a
    topic renames its tasks' titles, deleting one deletes its
    Pending tasks (Done tasks stay as completed history). Owner
    only (404 otherwise).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id, milestone_id, item_index):
        """Return the topic payload, or 404."""
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        payload = _topic_payload(request.user, roadmap, milestone,
                                 item_index, item)
        day_no = request.query_params.get("day")
        if day_no is not None:
            from tasks.services import roadmap_day_plan

            plan = roadmap_day_plan(request.user, roadmap)
            day = next((d for d in plan.get(milestone.id, [])
                        if str(d["day_number"]) == str(day_no)), None)
            if day is None:
                return Response(
                    {"detail": f"Day {day_no} is not in this milestone."},
                    status=status.HTTP_400_BAD_REQUEST)
            payload["day_number"] = day["day_number"]
            payload["date"] = day["date"].isoformat()
        return Response(payload)

    def patch(self, request, roadmap_id, milestone_id, item_index):
        """Edit/move the topic as a new version; return the roadmap."""
        serializer = TopicPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        data = serializer.validated_data
        items = [dict(i) for i in (milestone.items or [])]
        old_title = (item.get("title") or "").strip()
        new_item = dict(items[item_index])
        if data.get("title"):
            new_item["title"] = data["title"]
        if data.get("description") is not None:
            new_item["description"] = data["description"]
        if data.get("minutes") is not None:
            new_item["minutes"] = data["minutes"]
        items[item_index] = new_item
        if data.get("order") is not None:
            # Move the topic: pull it out, insert at the new spot.
            moved = items.pop(item_index)
            position = max(0, min(int(data["order"]), len(items)))
            items.insert(position, moved)
        new_roadmap = new_version_from(
            request.user, roadmap,
            milestone_overrides={milestone.id: {"items": items}},
            change_reason="User Request",
            change_summary=f"Topic '{old_title}' edited.",
        )
        if data.get("title") and data["title"] != old_title:
            _rename_topic_tasks(request.user, old_title, data["title"])
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data)

    def delete(self, request, roadmap_id, milestone_id, item_index):
        """Delete the topic as a new version; drop its Pending tasks."""
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        items = [dict(i) for i in (milestone.items or [])]
        removed = items.pop(item_index)
        new_roadmap = new_version_from(
            request.user, roadmap,
            milestone_overrides={milestone.id: {"items": items}},
            change_reason="User Request",
            change_summary=f"Topic '{removed.get('title', '')}' deleted.",
        )
        _delete_topic_tasks(request.user, removed.get("title", ""))
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data)


class TopicStatusView(APIView):
    """POST .../topics/<item_index>/status/ {status: Done|Learning}.

    Moves the topic's REAL tasks, never a separate dead state:
    "Done" marks every matching DailyTask Done (method Chat), and
    creates one for today first when the topic has no task yet;
    "Learning" puts Done tasks back to Pending. Returns the updated
    topic payload plus the user's progress numbers. Owner only
    (404 otherwise). Task status stays only Pending/Done/Dismissed.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, milestone_id, item_index):
        """Apply the status to the topic's tasks; return the payload."""
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        wanted = (request.data.get("status") or "").strip()
        if wanted not in ("Done", "Learning"):
            return Response(
                {"detail": "status must be Done or Learning."},
                status=status.HTTP_400_BAD_REQUEST)
        from datetime import date as _date

        from tasks.models import DailyTask

        tasks = _matching_tasks(request.user, item.get("title", ""))
        if wanted == "Done":
            if not tasks:
                # No task exists yet for this topic: make one for
                # today (Pending), then mark it Done below — the
                # status always lands on a real task.
                tasks = [DailyTask.objects.create(
                    user=request.user, milestone=milestone,
                    title=item.get("title", ""),
                    date=_date.today(),
                    minutes=int(item.get("minutes") or 30),
                    status="Pending")]
            for task in tasks:
                task.status = "Done"
                task.completion_method = "Chat"
                task.save(update_fields=["status", "completion_method"])
        else:
            for task in tasks:
                if task.status == "Done":
                    task.status = "Pending"
                    task.completion_method = None
                    task.save(update_fields=["status",
                                             "completion_method"])
        from agents.tools import get_progress

        payload = _topic_payload(request.user, roadmap, milestone,
                                 item_index, item)
        payload["progress"] = get_progress(request.user.id)
        return Response(payload)


# ---------------------------------------------------------------------------
# Day / topic / sub-topic editing (hierarchy API, Nov 2026).
#
# Rules, kept in one place so the chat action layer reuses them:
# - Every edit saves a NEW roadmap version (reason "User Request")
#   and archives the old one — the old row is never overwritten.
# - Renaming a topic renames ALL of its tasks' titles (Pending and
#   Done), so the topic's status history follows the new name.
# - Deleting a topic deletes its Pending tasks; Done tasks stay as
#   completed history. Deleting a milestone does the same for all
#   its topics.
# - Reorder is by `order`: a milestone PATCH with order moves the
#   milestone; a topic PATCH with order moves the topic inside its
#   milestone (0-based position, the others shift around it).
# - Sub-topics live on the item as an explicit "subtopics" list
#   (created on first edit from the derived list), so a hand edit
#   never has to re-derive them from the description.
# ---------------------------------------------------------------------------

def _rename_topic_tasks(user, old_title, new_title):
    """Rename every task of one topic (all statuses, both parts).

    Receives: a User, the old topic title, the new one. A split
    topic has one task per part ("X" and "X (continued)" — and
    rows made before the stacking fix may carry the suffix twice,
    which are renamed to a single " (continued)" here). Returns:
    how many tasks were renamed.
    """
    from tasks.models import DailyTask
    from tasks.services import _base_title

    base = (old_title or "").strip()
    if not base or base == (new_title or "").strip():
        return 0
    renamed = 0
    for task in DailyTask.objects.filter(user=user):
        if _base_title(task.title) != base:
            continue
        # A split part keeps exactly one " (continued)"; the
        # first part keeps the plain title.
        task.title = (new_title if task.title == base
                      else new_title + " (continued)")
        task.save(update_fields=["title"])
        renamed += 1
    return renamed


def _delete_topic_tasks(user, title):
    """Delete one topic's Pending tasks (Done history stays).

    Receives: a User + a topic title. Returns: how many Pending
    tasks were deleted. Split parts count too — matched by base
    title, so a row made before the stacking fix ("X (continued)
    (continued)") is deleted just like "X (continued)".
    """
    from tasks.models import DailyTask
    from tasks.services import _base_title

    base = (title or "").strip()
    if not base:
        return 0
    rows = DailyTask.objects.filter(user=user, status=DailyTask.Status.PENDING)
    ids = [row.id for row in rows if _base_title(row.title) == base]
    count, _ = DailyTask.objects.filter(id__in=ids).delete()
    return count


def _drop_topic_tasks(user, milestone):
    """Delete a whole milestone's Pending tasks (Done history stays).

    Receives: a User + a Milestone row. Returns: how many Pending
    tasks were deleted.
    """
    from tasks.models import DailyTask

    count = 0
    for item in milestone.items or []:
        count += _delete_topic_tasks(user, item.get("title", ""))
    return count


def _subtopic_list(item):
    """The item's sub-topic titles: stored list wins, else derived."""
    from agents.roadmap_engine import item_subtopics_list

    return list(item_subtopics_list(item))


def _save_items(user, roadmap, milestone, items, summary):
    """Save a changed items list as a new roadmap version.

    Receives: the User, Roadmap + Milestone rows, the new items
    list, and the change summary. Returns: the new Roadmap row.
    """
    return new_version_from(
        user, roadmap,
        milestone_overrides={milestone.id: {"items": items}},
        change_reason="User Request",
        change_summary=summary,
    )


class TopicAddView(APIView):
    """POST .../milestones/<id>/days/<day_no>/topics/ — add a topic.

    The day belongs to exactly one milestone (tasks.services.
    milestone_for_day): the topic is appended to THAT milestone's
    items, and the URL's milestone must be the same one (400 when
    the day is not in it). Saved as a new roadmap version; the
    next 7 days of tasks are then reassigned so the new topic gets
    scheduled. Owner only (404 otherwise).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, milestone_id, day_no):
        """Validate, append the topic, return the new roadmap."""
        serializer = TopicCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        roadmap = Roadmap.objects.filter(id=roadmap_id,
                                         user=request.user).first()
        if roadmap is None:
            return Response({"detail": "Roadmap not found."},
                            status=status.HTTP_404_NOT_FOUND)
        milestone = Milestone.objects.filter(
            id=milestone_id, roadmap=roadmap).first()
        if milestone is None:
            return Response({"detail": "Milestone not found."},
                            status=status.HTTP_404_NOT_FOUND)
        from tasks.services import milestone_for_day

        day_milestone, day_date = milestone_for_day(
            request.user, roadmap, day_no)
        if day_milestone is None:
            return Response(
                {"detail": f"Day {day_no} does not exist on this roadmap."},
                status=status.HTTP_404_NOT_FOUND)
        if day_milestone.id != milestone.id:
            return Response(
                {"detail": f"Day {day_no} is not in this milestone."},
                status=status.HTTP_400_BAD_REQUEST)
        data = serializer.validated_data
        items = [dict(i) for i in (milestone.items or [])]
        items.append({
            "title": data["title"],
            "description": data.get("description", ""),
            "minutes": data.get("minutes", 60),
            "video_title": "",
            "video_channel": "",
            "doc_title": "",
            "doc_url": "",
            "practice": f"Practise: {data['title']}.",
            "subtopics": list(data.get("subtopics") or []),
        })
        # The reason names the milestone, not the day: the topic
        # is appended last in its milestone, so it lands on that
        # milestone's last day — not necessarily the day asked for.
        new_roadmap = _save_items(
            request.user, roadmap, milestone, items,
            f"Topic '{data['title']}' added to "
            f"'{milestone.title}' (from day {day_no}).")
        from tasks.services import assign_tasks

        assign_tasks(request.user, days_ahead=7)
        return Response(RoadmapSerializer(new_roadmap).data,
                        status=status.HTTP_201_CREATED)


class SubtopicView(APIView):
    """GET / PATCH / DELETE .../topics/<idx>/subtopics/<sidx>/.

    One sub-topic of a topic: its title, the topic's video/docs/
    practice (a sub-topic has no video of its own — it shares the
    topic's), and its status (its topic's status: Done when every
    task for the topic is Done, else Learning). `?day=<n>` addresses
    it by day too. PATCH renames it; DELETE removes it. Both save
    a NEW roadmap version (reason "User Request"). Owner only.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id, milestone_id, item_index,
            sub_index):
        """Return the sub-topic payload, or 404."""
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        subs = _subtopic_list(item)
        if sub_index < 0 or sub_index >= len(subs):
            return Response({"detail": "Sub-topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        payload = _topic_payload(request.user, roadmap, milestone,
                                 item_index, item)
        day_no = request.query_params.get("day")
        if day_no is not None:
            from tasks.services import roadmap_day_plan

            plan = roadmap_day_plan(request.user, roadmap)
            day = next((d for d in plan.get(milestone.id, [])
                        if str(d["day_number"]) == str(day_no)), None)
            if day is None:
                return Response(
                    {"detail": f"Day {day_no} is not in this milestone."},
                    status=status.HTTP_400_BAD_REQUEST)
            payload["day_number"] = day["day_number"]
            payload["date"] = day["date"].isoformat()
        payload["subtopic_index"] = sub_index
        payload["subtopic"] = subs[sub_index]
        payload["subtopics"] = [
            {"index": i, "title": title, "description": "",
             "status": payload["status"]}
            for i, title in enumerate(subs)
        ]
        return Response(payload)

    def patch(self, request, roadmap_id, milestone_id, item_index,
              sub_index):
        """Rename the sub-topic as a new version; return the roadmap."""
        serializer = SubtopicPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        subs = _subtopic_list(item)
        if sub_index < 0 or sub_index >= len(subs):
            return Response({"detail": "Sub-topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        old = subs[sub_index]
        subs[sub_index] = serializer.validated_data["title"]
        items = [dict(i) for i in (milestone.items or [])]
        items[item_index] = dict(items[item_index])
        items[item_index]["subtopics"] = subs
        new_roadmap = _save_items(
            request.user, roadmap, milestone, items,
            f"Sub-topic '{old}' renamed to '{subs[sub_index]}'.")
        return Response(RoadmapSerializer(new_roadmap).data)

    def delete(self, request, roadmap_id, milestone_id, item_index,
               sub_index):
        """Delete the sub-topic as a new version; return the roadmap."""
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        subs = _subtopic_list(item)
        if sub_index < 0 or sub_index >= len(subs):
            return Response({"detail": "Sub-topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        removed = subs.pop(sub_index)
        items = [dict(i) for i in (milestone.items or [])]
        items[item_index] = dict(items[item_index])
        items[item_index]["subtopics"] = subs
        new_roadmap = _save_items(
            request.user, roadmap, milestone, items,
            f"Sub-topic '{removed}' deleted.")
        return Response(RoadmapSerializer(new_roadmap).data)


class SubtopicAddView(APIView):
    """POST .../topics/<idx>/subtopics/ {title} — add a sub-topic.

    Appends the title to the topic's explicit sub-topics list and
    saves a NEW roadmap version (reason "User Request"). Owner only.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, milestone_id, item_index):
        """Validate, append the sub-topic, return the new roadmap."""
        serializer = SubtopicCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        found = _get_topic(request, roadmap_id, milestone_id, item_index)
        if found is None:
            return Response({"detail": "Topic not found."},
                            status=status.HTTP_404_NOT_FOUND)
        roadmap, milestone, item = found
        subs = _subtopic_list(item)
        subs.append(serializer.validated_data["title"])
        items = [dict(i) for i in (milestone.items or [])]
        items[item_index] = dict(items[item_index])
        items[item_index]["subtopics"] = subs
        new_roadmap = _save_items(
            request.user, roadmap, milestone, items,
            f"Sub-topic '{subs[-1]}' added to "
            f"'{item.get('title', '')}'.")
        return Response(RoadmapSerializer(new_roadmap).data,
                        status=status.HTTP_201_CREATED)


class ModuleEnrichView(APIView):
    """POST /roadmaps/<id>/milestones/<mid>/modules/<idx>/enrich/

    Supports two focused modes via JSON body `{"mode": "..."}`:
    - `topics_only` ("Research Topics"):
      Researches ONLY all unique topics & official docs for this module without
      searching or replacing the YouTube video.
    - `video_and_topics` ("Recommend Video & Topics", default):
      1. Cleans the module title to standard concise format.
      2. Researches all unique topics to learn in this module.
      3. Compares transcripts of multiple recent YouTube videos to pick the best fit.
      4. Extracts a brief description, timestamped list of important topics discussed
         in the video (`video_topics`), AND important module topics NOT covered in
         the video (`missing_topics`), plus official docs.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, milestone_id, item_index):
        from knowledge.tavily import (
            extract_video_summary_and_topics,
            research_module_unique_topics,
            select_best_module_video,
            sequence_module_topics,
        )
        from tasks.forecast import recompute_roadmap_day_spans
        from .serializers import clean_module_title

        roadmap = Roadmap.objects.filter(id=roadmap_id, user=request.user).first()
        if roadmap is None:
            return Response(
                {"detail": "Roadmap not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        milestone = Milestone.objects.filter(id=milestone_id, roadmap=roadmap).first()
        if milestone is None:
            return Response(
                {"detail": "Milestone not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        items = [dict(i) for i in (milestone.items or []) if isinstance(i, dict)]
        if item_index < 0 or item_index >= len(items):
            return Response(
                {"detail": "Module index out of range."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        mode = str((request.data or {}).get("mode") or "video_and_topics").strip().lower()
        if mode not in ("video_and_topics", "topics_only"):
            mode = "video_and_topics"

        item = dict(items[item_index])
        goal_text = (roadmap.title or "").replace(" Roadmap", "").strip()
        clean_title = clean_module_title(item.get("title") or "", goal_text)

        allow_llm = False
        try:
            from agents.llm import llm_available
            allow_llm = bool(llm_available())
        except Exception:
            allow_llm = False

        raw_mins = int(item.get("minutes") or round(float(item.get("estimated_hours") or 2.0) * 60))
        clamped_mins = max(60, min(420, raw_mins))
        item["title"] = clean_title
        item["minutes"] = clamped_mins
        item["estimated_hours"] = round(clamped_mins / 60.0, 1)

        # 1. Research all unique topics for this module
        topic_research = research_module_unique_topics(
            goal_text,
            clean_title,
            existing_topics=item.get("subtopics") or item.get("sub_topics") or [],
            allow_llm=allow_llm,
        )
        researched_topics = topic_research.get("topics") or []

        if mode == "topics_only":
            existing_videos = [
                r for r in (item.get("resources") or [])
                if isinstance(r, dict) and r.get("type") == "video"
            ]
            doc_pool = [
                r for r in (item.get("resources") or [])
                if isinstance(r, dict) and r.get("type") != "video"
            ]
            for d in list(topic_research.get("docs") or []):
                if d.get("url") and not any(r.get("url") == d["url"] for r in doc_pool):
                    doc_pool.insert(0, d)
            sequenced_entries = sequence_module_topics(
                clean_title,
                researched_topics,
                video_topics=item.get("video_topics") or [],
                missing_topics=item.get("missing_topics") or [],
                goal_text=goal_text,
                allow_llm=allow_llm,
            )
            item["subtopics"] = [e["title"] for e in sequenced_entries][:12]
            item["topics_sequenced"] = bool(allow_llm and sequenced_entries)
            item["resources"] = existing_videos[:1] + doc_pool[:4]
            if topic_research.get("research_summary") and not item.get("video_summary"):
                item["video_summary"] = topic_research["research_summary"]
            # If video_topics already exist, refresh missing_topics against researched_topics
            existing_vt = item.get("video_topics") or []
            if existing_vt:
                vt_titles = {str(v.get("title", "")).lower() for v in existing_vt if isinstance(v, dict)}
                item["missing_topics"] = [
                    {"title": t, "in_video": False}
                    for t in researched_topics
                    if t.lower() not in vt_titles
                ][:8]
        else:
            # 2. Fetch transcripts of multiple recent YouTube videos & pick the best fit
            best_vid = select_best_module_video(
                goal_text,
                clean_title,
                target_topics=researched_topics,
                allow_llm=allow_llm,
            )
            vid_url = best_vid["url"] if best_vid else (item.get("video_url") or "")
            vid_title = best_vid["title"] if best_vid else (item.get("video_title") or "")
            vid_reason = best_vid.get("selection_reason") or "" if best_vid else ""
            vid_compared = int(best_vid.get("candidates_compared") or 0) if best_vid else 0
            vid_recommended = list(best_vid.get("recommended_videos") or [])[:3] if best_vid else []
            vid_transcript = (best_vid.get("transcript") or "") if best_vid else ""
            vid_segments = (best_vid.get("segments") or []) if best_vid else []

            # 3. Extract brief description + timestamped video topics + missing module topics
            media = extract_video_summary_and_topics(
                goal_text,
                clean_title,
                video_url=vid_url,
                existing_topics=researched_topics,
                allow_llm=allow_llm,
                prefetched_transcript=vid_transcript,
                prefetched_segments=vid_segments,
                module_topics=researched_topics,
            )

            sequenced_entries = sequence_module_topics(
                clean_title,
                researched_topics,
                video_topics=media.get("video_topics") or [],
                missing_topics=media.get("missing_topics") or [],
                goal_text=goal_text,
                allow_llm=allow_llm,
            )
            merged_topics = [e["title"] for e in sequenced_entries]

            doc_pool = []
            for d in (
                list(topic_research.get("docs") or [])
                + list(media.get("docs") or [])
                + [
                    r for r in (item.get("resources") or [])
                    if isinstance(r, dict) and r.get("type") != "video"
                ]
            ):
                if isinstance(d, dict) and d.get("url") and not any(r.get("url") == d["url"] for r in doc_pool):
                    doc_pool.append(d)
            resources = doc_pool[:4]
            if vid_url:
                resources.insert(0, {
                    "title": vid_title or clean_title,
                    "url": vid_url,
                    "type": "video",
                    "is_free": True,
                    "is_search_suggestion": False,
                })

            item["video_url"] = vid_url
            item["video_title"] = vid_title
            item["recommended_videos"] = vid_recommended
            item["video_summary"] = (
                media.get("video_summary")
                or topic_research.get("research_summary")
                or item.get("video_summary")
                or ""
            )
            item["video_selection_reason"] = vid_reason
            item["video_candidates_compared"] = vid_compared
            item["transcript_extracted"] = bool(media.get("transcript_extracted", False))
            item["video_topics"] = list(media.get("video_topics") or [])
            item["missing_topics"] = list(media.get("missing_topics") or [])
            item["subtopics"] = merged_topics[:12]
            item["topics_sequenced"] = bool(allow_llm and merged_topics)
            item["resources"] = resources

        items[item_index] = item
        milestone.items = items
        milestone.save(update_fields=["items"])

        recompute_roadmap_day_spans(request.user)
        roadmap.refresh_from_db()
        return Response(RoadmapSerializer(roadmap).data)


def _video_candidates(roadmap, target_type, target_id):
    """Collect real video candidates from roadmap items; never invent URLs."""
    candidates = []
    milestones = list(roadmap.milestones.all())
    wanted_milestone = None
    wanted_index = None
    if ":" in str(target_id):
        wanted_milestone, wanted_index = str(target_id).split(":", 1)
    for milestone in milestones:
        for index, item in enumerate(milestone.items or []):
            url = item.get("video_url") or ""
            if not url:
                continue
            video_id = url.rstrip("/").split("v=")[-1].split("/")[-1][:80] or f"video-{milestone.id}-{index}"
            # Honest metadata only: unknown views/year/language stay
            # empty instead of being invented for the card UI.
            duration = int(item.get("video_duration_seconds") or (int(item.get("minutes") or 30) * 60))
            candidates.append({
                "video_id": video_id, "url": url,
                "thumbnail_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if len(video_id) == 11 else "",
                "title": item.get("video_title") or item.get("title") or "",
                "channel": item.get("video_channel") or "",
                "duration_seconds": duration,
                "planned_minutes": max(int(duration / 60 * 1.3), 1),
                "views": int(item.get("views") or 0), "likes": int(item.get("likes") or 0),
                "year": item.get("video_year") or item.get("year") or None,
                "transcript": f"{item.get('title', '')} {item.get('description', '')}",
                "channel_trusted": bool(item.get("channel_trusted", False)),
                "language": item.get("video_language") or item.get("language") or "",
                "verified_at": item.get("verified_at") or item.get("video_verified_at") or "",
                "chapter_timestamp": item.get("chapter_timestamp") or "",
                "milestone_id": milestone.id, "item_index": index,
                "topic_title": item.get("title") or "",
            })
    if target_type == "topic" and wanted_milestone is not None:
        candidates.sort(key=lambda c: 0 if str(c["milestone_id"]) == wanted_milestone and str(c["item_index"]) == wanted_index else 1)
    return candidates


def _offered_videos(roadmap, target_type, target_id):
    from tools.selector.video_selector import select_three
    candidates = _video_candidates(roadmap, target_type, target_id)
    keywords = []
    for candidate in candidates[:1]:
        keywords = [word.lower() for word in candidate.get("topic_title", "").split()[:4]]
    offered = select_three(candidates, keywords or ["learn"], target=target_type, min_score=0.2)
    return offered


class VideoRecommendationsView(APIView):
    """GET three video slots for one module/topic target."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id, target_type, target_id):
        roadmap = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        offered = _offered_videos(roadmap, target_type, target_id)
        choice = UserVideoChoice.objects.filter(user=request.user, roadmap=roadmap,
                                                target_type=target_type, target_id=target_id).first()
        return Response({"videos": offered, "count": len(offered),
                         "note": "" if len(offered) >= 3 else "No more good videos found",
                         "chosen_video_id": choice.video_id if choice else None})


class VideoChoiceView(APIView):
    """PUT the learner's chosen video; rejects videos not offered."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def put(self, request, roadmap_id):
        roadmap = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        target_type = request.data.get("target_type")
        target_id = str(request.data.get("target_id") or "")
        video_id = str(request.data.get("video_id") or "")
        offered = _offered_videos(roadmap, target_type, target_id)
        match = next((v for v in offered if v.get("video_id") == video_id), None)
        if match is None:
            return Response({"detail": "video was not offered for this target"}, status=400)
        choice, created = UserVideoChoice.objects.get_or_create(
            user=request.user, roadmap=roadmap, target_type=target_type,
            target_id=target_id, defaults={"video_id": video_id})
        if not created and choice.video_id != video_id:
            choice.video_id = video_id
            choice.changed_count += 1
            choice.save(update_fields=["video_id", "changed_count", "chosen_at"])
        # Apply the chosen video length to matching pending learn tasks.
        from tasks.models import DailyTask
        from agents.scheduler import apply_video_duration_and_repack

        dur_secs = int(match.get("duration_seconds") or 0)
        new_minutes = max(int((dur_secs / 60) * 1.3), 1)
        updated = 0
        for task in DailyTask.objects.filter(user=request.user, status="Pending"):
            if match.get("topic_title") and match["topic_title"].lower() in task.title.lower():
                task.est_minutes = max(new_minutes, task.est_minutes or task.minutes or 1)
                task.minutes = task.est_minutes
                task.save(update_fields=["est_minutes", "minutes"])
                updated += 1

        repacked_days = None
        extras = dict(roadmap.extras or {})
        details_map = dict(extras.get("module_details") or {})
        if details_map:
            mods_for_pack = []
            for m_id_k, m_val in details_map.items():
                mods_for_pack.append({
                    "id": m_id_k,
                    "title": m_val.get("title") or m_id_k,
                    "topics": m_val.get("topics") or [],
                    "est_hours": m_val.get("est_hours") or 6,
                })
            rp = apply_video_duration_and_repack(
                mods_for_pack,
                target_id=target_id,
                video_duration_minutes=max(5, dur_secs / 60.0),
            )
            repacked_days = rp["new_total_days"]
            extras["repacked_schedule"] = {
                "total_days": repacked_days,
                "delta_days": rp["delta_days"],
                "daily_minutes": rp["daily_minutes"],
            }
            roadmap.extras = extras
            roadmap.save(update_fields=["extras"])

        return Response({
            "chosen_video_id": video_id,
            "tasks_updated": updated,
            "repacked_days": repacked_days,
            "effect": f"Video chosen: {new_minutes} min planned.",
        })


class ModuleDetailV2View(APIView):
    """POST/GET /roadmaps/<id>/modules/<mid>/details/ — queue or read single-worker Stage-B module details."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id, mid):
        from .module_queue import get_module_job_status

        get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        return Response(get_module_job_status(roadmap_id, mid))

    def post(self, request, roadmap_id, mid):
        from .module_queue import enqueue_module_details
        from chat.models import AgentLog

        rm = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        daily_mins = int((request.data or {}).get("daily_minutes") or 60)
        sync_mode = bool((request.data or {}).get("sync", False))
        AgentLog.objects.create(
            user=request.user,
            agent="roadmap",
            event_type="module_details_enqueue",
            detail=f"roadmap={rm.id}|module={mid}",
        )
        job = enqueue_module_details(
            rm.id,
            mid,
            request.user.id,
            daily_minutes=daily_mins,
            sync_for_test=sync_mode,
        )
        return Response(job, status=status.HTTP_202_ACCEPTED if not sync_mode else status.HTTP_200_OK)


class ModuleDetailStreamView(APIView):
    """GET /roadmaps/<id>/modules/<mid>/details/stream/ — SSE progress with polling-compatible JSON payloads."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id, mid):
        import json as _json
        import time as _time
        from django.http import StreamingHttpResponse
        from .module_queue import get_module_job_status

        get_object_or_404(Roadmap, id=roadmap_id, user=request.user)

        def _events():
            for _ in range(12):
                st = get_module_job_status(roadmap_id, mid)
                yield f"data: {_json.dumps(st)}\n\n"
                if st.get("status") in ("done", "failed", "cancelled", "idle"):
                    break
                _time.sleep(0.25)

        return StreamingHttpResponse(_events(), content_type="text/event-stream")


class ModuleDetailCancelView(APIView):
    """POST /roadmaps/<id>/modules/<mid>/details/cancel/ — cancel queued/processing module or Detail All."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, mid):
        from .module_queue import cancel_module_job

        rm = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        return Response(cancel_module_job(rm.id, mid, user_id=request.user.id))


class RoadmapDetailAllView(APIView):
    """POST /roadmaps/<id>/details/all/ — queue all un-detailed modules on single worker (cancellable)."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id):
        from .module_queue import enqueue_detail_all
        from chat.models import AgentLog

        rm = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        daily_mins = int((request.data or {}).get("daily_minutes") or 60)
        sync_mode = bool((request.data or {}).get("sync", False))
        AgentLog.objects.create(
            user=request.user,
            agent="roadmap",
            event_type="detail_all_enqueue",
            detail=f"roadmap={rm.id}",
        )
        jobs = enqueue_detail_all(rm.id, request.user.id, daily_minutes=daily_mins, sync_for_test=sync_mode)
        return Response({"queued": len(jobs), "jobs": jobs}, status=status.HTTP_202_ACCEPTED if not sync_mode else status.HTTP_200_OK)


class TopicLessonView(APIView):
    """GET /roadmaps/<id>/topics/<tid>/lesson/ — level-adaptive lesson, 3 videos, docs & 3 MCQs."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, roadmap_id, tid):
        from pathlib import Path
        import sys

        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))

        from agents import _models as _agent_models
        from hunar_lm.rag.cache import MultiLayerCache
        from hunar_lm.rag.index import OfflineRAGIndex
        from tools.tavily_tool import web_search_with_fallback

        rm = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        prof = _agent_models.get_profile(request.user)
        level = str(getattr(prof, "level", "") or request.query_params.get("level") or "Beginner")

        topic_title = str(tid).replace("_", " ").strip()
        module_title = rm.title
        docs = []
        videos = []

        # Search module_details and milestone items for the matching topic id or slug
        details_map = dict((rm.extras or {}).get("module_details") or {})
        for m_val in details_map.values():
            for t in m_val.get("topics") or []:
                if str(t.get("id") or "") == str(tid) or str(t.get("title") or "").lower().replace(" ", "_") == str(tid).lower():
                    topic_title = str(t.get("title") or topic_title)
                    module_title = str(m_val.get("title") or module_title)
                    break

        for ms in rm.milestones.all():
            for idx, it in enumerate(ms.items or []):
                if not isinstance(it, dict):
                    continue
                if f"{ms.id}:{idx}" == str(tid) or str(it.get("id") or "") == str(tid) or str(it.get("title") or "").lower().replace(" ", "_") == str(tid).lower():
                    topic_title = str(it.get("title") or topic_title)
                    module_title = ms.title
                    if it.get("doc_url"):
                        docs.append({"title": f"{topic_title} Official Reference", "url": it["doc_url"]})

        videos = _offered_videos(rm, "topic", str(tid))[:3]

        cache = MultiLayerCache()
        cached_lesson = cache.get_content("topic_lesson", f"{rm.id}:{tid}")
        if cached_lesson:
            payload = dict(cached_lesson["data"])
            payload["cached"] = True
            payload["as_of"] = cached_lesson["as_of"]
            return Response(payload)

        rag = OfflineRAGIndex()
        search_res = web_search_with_fallback(f"{topic_title} {rm.title} tutorial", max_results=3, cache=cache, rag_index=rag)
        snippets = search_res.get("data") if isinstance(search_res.get("data"), list) else []
        lead_text = str(snippets[0].get("content") or "")[:240] if snippets else (
            f"{topic_title} is a core practical building block in {module_title} for {rm.title}."
        )
        for s in snippets[:2]:
            if s.get("url"):
                docs.append({"title": s.get("title") or "Reference Guide", "url": s["url"]})

        mcqs = [
            {
                "id": "q1",
                "question": f"What is the primary purpose of {topic_title} in {rm.title}?",
                "options": [
                    f"Implement core {topic_title} workflows reliably",
                    "Bypass all input validation and error checks",
                    "Hardcode static credentials in frontend files",
                    "Skip testing before production deployment",
                ],
                "correct_index": 0,
                "explanation": f"{topic_title} builds reliable core execution within {module_title}.",
                "reexplain": f"Think of {topic_title} in simple words: it gives your code a clear, predictable rule before handling bigger steps.",
            },
            {
                "id": "q2",
                "question": f"Which common mistake should beginners avoid when learning {topic_title}?",
                "options": [
                    "Testing small examples step by step",
                    "Skipping small verification checks on edge cases",
                    "Reading official documentation signatures",
                    "Practicing one focused exercise after reading",
                ],
                "correct_index": 1,
                "explanation": "Skipping small edge-case checks leads to silent bugs later in the module.",
                "reexplain": f"When trying {topic_title}, always test one tiny working example first instead of guessing a huge block at once.",
            },
            {
                "id": "q3",
                "question": f"What is the recommended next step after studying {topic_title}?",
                "options": [
                    "Memorize syntax without writing code",
                    "Apply it in a small hands-on exercise and pass the quick check",
                    "Jump directly to unrelated advanced topics",
                    "Ignore prerequisites cleanly",
                ],
                "correct_index": 1,
                "explanation": "Applying one practical exercise cements understanding before advancing.",
                "reexplain": f"Practice one 15-minute mini exercise on {topic_title} right after reading to lock it in.",
            },
        ]
        payload = {
            "roadmap_id": rm.id,
            "topic_id": str(tid),
            "topic": topic_title,
            "module": module_title,
            "goal": rm.title,
            "level": level,
            "what_it_is": lead_text,
            "why_it_matters": f"Mastering {topic_title} at the {level} level prevents common mistakes inside {module_title}.",
            "example": f"# Practice focus ({level}):\n# Verify {topic_title} with one small reproducible example.",
            "common_mistake": f"Trying to memorize syntax in {topic_title} without running a small test case.",
            "next_step": f"Run one quick practice task on {topic_title}, then complete the 3-question check below.",
            "videos": videos,
            "docs": docs[:3],
            "mcqs": mcqs,
            "offline": bool(search_res.get("offline", False)),
            "as_of": search_res.get("as_of") or timezone.localdate().isoformat(),
        }
        cache.set_content("topic_lesson", f"{rm.id}:{tid}", payload)
        return Response(payload)


class TopicQuizAnswerView(APIView):
    """POST /roadmaps/<id>/topics/<tid>/quiz/answer/ — score 3 MCQs in Python, re-explain misses & save mastery."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, roadmap_id, tid):
        from chat.models import AgentLog
        from hunar_lm.rag.cache import MultiLayerCache

        rm = get_object_or_404(Roadmap, id=roadmap_id, user=request.user)
        answers = (request.data or {}).get("answers")
        if not isinstance(answers, list) or len(answers) != 3:
            return Response(
                {"detail": "Provide exactly 3 answers as integers [0..3]."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cache = MultiLayerCache()
        cached_lesson = cache.get_content("topic_lesson", f"{rm.id}:{tid}")
        if not cached_lesson:
            # Generate deterministic lesson first so MCQs exist even before GET lesson in tests
            TopicLessonView().get(request, roadmap_id, tid)
            cached_lesson = cache.get_content("topic_lesson", f"{rm.id}:{tid}")

        mcqs = (cached_lesson or {}).get("data", {}).get("mcqs") or []
        correct_count = 0
        breakdown = []
        for idx, user_ans in enumerate(answers):
            q_obj = mcqs[idx] if idx < len(mcqs) else {"correct_index": 0, "explanation": "Review core concept.", "reexplain": "Focus on one simple example first."}
            expected_idx = int(q_obj.get("correct_index", 0))
            is_correct = str(user_ans).isdigit() and int(user_ans) == expected_idx
            if is_correct:
                correct_count += 1
            entry = {
                "question_index": idx,
                "submitted": user_ans,
                "correct_index": expected_idx,
                "is_correct": is_correct,
                "explanation": q_obj.get("explanation") or "",
            }
            if not is_correct:
                entry["reexplain"] = q_obj.get("reexplain") or f"In simpler words: {q_obj.get('explanation', '')}"
            breakdown.append(entry)

        score_pct = int(round((correct_count / 3.0) * 100))
        mastery_status = "mastered" if score_pct >= 70 else "needs_review"

        extras = dict(rm.extras or {})
        mastery = dict(extras.get("topic_mastery") or {})
        mastery[str(tid)] = {
            "score": score_pct,
            "correct": correct_count,
            "total": 3,
            "status": mastery_status,
            "updated_at": timezone.now().isoformat(),
        }
        extras["topic_mastery"] = mastery
        rm.extras = extras
        rm.save(update_fields=["extras"])

        AgentLog.objects.create(
            user=request.user,
            agent="teacher",
            event_type="topic_quiz_scored",
            detail=f"roadmap={rm.id}|score={score_pct}|status={mastery_status}",
        )
        return Response(
            {
                "roadmap_id": rm.id,
                "topic_id": str(tid),
                "correct": correct_count,
                "total": 3,
                "score": score_pct,
                "passed": score_pct >= 70,
                "mastery_status": mastery_status,
                "results": breakdown,
            }
        )
