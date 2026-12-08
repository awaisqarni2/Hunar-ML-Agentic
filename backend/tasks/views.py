"""Task + check-in views (CONTRACT §3).
What they do: list/create/patch/complete the user's own daily tasks
(filtered by ?from=&to= dates), and list/resolve pending check-ins.
Every lookup is scoped to request.user, so cross-user ids give 404.
Receives: the authenticated, unlocked user. Returns: task/check-in JSON.
"""
from datetime import date as date_cls
from datetime import timedelta as _timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from .models import CheckIn, DailyTask
from .serializers import (
    CheckInResolveSerializer,
    CheckInSerializer,
    DailyTaskCreateSerializer,
    DailyTaskSerializer,
)

# Carry-over window (Nov 2026): the Today/Dashboard popup only
# lists pending tasks from the last 7 days. Older pending tasks
# stay in the task list (and in check-ins) but are not offered for
# carry-over — a month-old task is stale, not "missed yesterday".
CARRY_OVER_WINDOW_DAYS = 7


class TaskListView(APIView):
    """GET /tasks/?from=&to= — list; POST /tasks/ — create a task."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List the user's tasks in the date range (defaults: this week)."""
        tasks = DailyTask.objects.filter(user=request.user)
        date_from = request.query_params.get("from")
        date_to = request.query_params.get("to")
        if date_from:
            tasks = tasks.filter(date__gte=date_from)
        if date_to:
            tasks = tasks.filter(date__lte=date_to)
        return Response(DailyTaskSerializer(tasks, many=True).data)

    def post(self, request):
        """Create a task owned by this user."""
        serializer = DailyTaskCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        task = serializer.save(user=request.user)
        return Response(DailyTaskSerializer(task).data,
                        status=status.HTTP_201_CREATED)


class TaskWeekView(APIView):
    """GET /tasks/week/ — one week of tasks, 7 days in a row.

    Returns {"days": [{date, weekday, is_today, tasks: [...]}]} for
    the 3 past days, today, and the 3 upcoming days: past days show
    their done tasks, today shows what is due now, upcoming days
    show what is planned. Before answering, it makes sure the next
    7 days are actually assigned: when the user has an Active
    roadmap but NO Pending task is scheduled for today..today+6
    (days have moved on since the roadmap was built), it runs
    assign_tasks() first, so new days' tasks appear as time moves
    forward instead of the week running dry.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Return the 7-day window, assigning ahead when it is empty.

        When the user has NO active roadmap yet, returns `has_roadmap: False`
        with an empty task list for every day so Today never shows stale/orphan tasks.
        """
        from agents import _models as _agent_models
        from tasks.services import assign_tasks

        today = date_cls.today()
        start = today - _timedelta(days=3)
        end = today + _timedelta(days=3)
        active_rm = _agent_models.active_roadmap(request.user)
        if active_rm is None:
            days = [
                {
                    "date": (start + _timedelta(days=offset)).isoformat(),
                    "weekday": (start + _timedelta(days=offset)).strftime("%a"),
                    "is_today": (start + _timedelta(days=offset)) == today,
                    "tasks": [],
                }
                for offset in range(7)
            ]
            return Response({"has_roadmap": False, "days": days})

        has_future = DailyTask.objects.filter(
            user=request.user, status=DailyTask.Status.PENDING,
            date__gte=today,
            date__lte=today + _timedelta(days=6)).exists()
        if not has_future:
            assign_tasks(request.user, days_ahead=7)
        rows = DailyTask.objects.filter(
            user=request.user, date__gte=start, date__lte=end,
        ).filter(
            Q(milestone__isnull=True) | Q(milestone__roadmap=active_rm)
        ).order_by("date", "id")
        by_date = {}
        for row in rows:
            by_date.setdefault(str(row.date), []).append(
                DailyTaskSerializer(row).data)
        days = []
        for offset in range(7):
            day = start + _timedelta(days=offset)
            days.append({
                "date": day.isoformat(),
                "weekday": day.strftime("%a"),
                "is_today": day == today,
                "tasks": by_date.get(day.isoformat(), []),
            })
        return Response({"has_roadmap": True, "days": days})


class TaskNextDayView(APIView):
    """GET /tasks/next-day/?after=YYYY-MM-DD — return the next scheduled day's tasks.

    Used on the Today page once the user finishes all tasks for the currently
    viewed day: finds the earliest date strictly after `after` that has tasks
    (skipping empty non-working days), auto-assigns ahead from the active
    roadmap if needed, and returns {date, weekday, is_today, is_tomorrow,
    all_done, has_more, tasks}.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        from agents import _models as _agent_models
        from tasks.services import assign_tasks

        today = timezone.localdate()
        after_raw = (request.query_params.get("after") or "").strip()
        try:
            after_date = date_cls.fromisoformat(after_raw) if after_raw else today
        except ValueError:
            return Response(
                {"detail": "after must be YYYY-MM-DD."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        next_task = (
            DailyTask.objects.filter(user=request.user, date__gt=after_date)
            .exclude(status=DailyTask.Status.DISMISSED)
            .order_by("date", "id")
            .first()
        )
        if next_task is None and _agent_models.active_roadmap(request.user) is not None:
            assign_tasks(request.user, days_ahead=14)
            next_task = (
                DailyTask.objects.filter(user=request.user, date__gt=after_date)
                .exclude(status=DailyTask.Status.DISMISSED)
                .order_by("date", "id")
                .first()
            )

        target_date = next_task.date if next_task is not None else (after_date + _timedelta(days=1))
        rows = list(
            DailyTask.objects.filter(user=request.user, date=target_date)
            .exclude(status=DailyTask.Status.DISMISSED)
            .order_by("id")
        )
        all_done = bool(rows) and all(r.status == DailyTask.Status.DONE for r in rows)
        has_more = DailyTask.objects.filter(
            user=request.user, date__gt=target_date
        ).exclude(status=DailyTask.Status.DISMISSED).exists()

        return Response({
            "date": target_date.isoformat(),
            "weekday": target_date.strftime("%a"),
            "is_today": target_date == today,
            "is_tomorrow": target_date == (today + _timedelta(days=1)),
            "all_done": all_done,
            "has_more": has_more,
            "tasks": DailyTaskSerializer(rows, many=True).data,
        })


class TaskDetailView(APIView):
    """PATCH /tasks/<id>/ — update a task; DELETE — delete a task.

    Delete (SRS §3.2.6): only today's tasks and future tasks can be
    deleted, and only by their owner. A task that is not this user's
    returns 404; a past task returns 400.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def _get_task(self, request, task_id):
        """Fetch the task scoped to this user, or None (cross-user -> 404)."""
        return DailyTask.objects.filter(id=task_id, user=request.user).first()

    def patch(self, request, task_id):
        """Apply a partial update to the user's own task."""
        task = self._get_task(request, task_id)
        if task is None:
            return Response({"detail": "Task not found."},
                            status=status.HTTP_404_NOT_FOUND)
        serializer = DailyTaskSerializer(task, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(DailyTaskSerializer(task).data)

    def delete(self, request, task_id):
        """Delete the user's own task, when it is today or in future."""
        task = self._get_task(request, task_id)
        if task is None:
            return Response({"detail": "Task not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if task.date < timezone.localdate():
            return Response(
                {"detail": "Only today's tasks and future tasks "
                           "can be deleted."},
                status=status.HTTP_400_BAD_REQUEST)
        task.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class TaskCompleteView(APIView):
    """POST /tasks/<id>/complete/ {method} — mark a task Done.

    Verification (quiz question + score) lives in the agents module;
    this endpoint records the completion itself and leaves the score
    blank until verification runs.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, task_id):
        """Mark the user's task Done with the given method (Chat/Calendar)."""
        task = DailyTask.objects.filter(id=task_id, user=request.user).first()
        if task is None:
            return Response({"detail": "Task not found."},
                            status=status.HTTP_404_NOT_FOUND)
        method = request.data.get("method", "Chat")
        if method not in ("Chat", "Calendar"):
            return Response({"detail": "method must be Chat or Calendar."},
                            status=status.HTTP_400_BAD_REQUEST)
        task.status = DailyTask.Status.DONE
        task.completion_method = method
        task.save(update_fields=["status", "completion_method"])
        request.user.last_active_at = timezone.now()
        request.user.save(update_fields=["last_active_at"])
        return Response(DailyTaskSerializer(task).data)


class TrackerForecastView(APIView):
    """GET /tracker/forecast/ — dynamic goal-completion forecast + pace advice.

    Optional query param ?daily_minutes=N simulates a new study pace for the
    Dashboard's interactive pace slider without mutating saved settings.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        from .forecast import compute_user_forecast

        override = request.query_params.get("daily_minutes")
        override_int = None
        if override is not None and str(override).strip():
            try:
                override_int = max(60, min(1080, int(override)))
            except ValueError:
                return Response(
                    {"detail": "daily_minutes must be an integer between 60 and 1080."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        data = compute_user_forecast(request.user, override_daily_minutes=override_int)
        return Response(data)


class TrackerTaskCompleteView(APIView):
    """POST /tracker/tasks/<id>/complete/ — complete ANY day's task (past included)."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, task_id):
        from .forecast import compute_user_forecast

        task = DailyTask.objects.filter(id=task_id, user=request.user).first()
        if task is None:
            return Response({"detail": "Task not found."},
                            status=status.HTTP_404_NOT_FOUND)
        method = request.data.get("method", DailyTask.Method.CALENDAR)
        if method not in (DailyTask.Method.CALENDAR, DailyTask.Method.CHAT):
            method = DailyTask.Method.CALENDAR
        actual_minutes = request.data.get("actual_minutes")
        update_fields = ["status", "completion_method", "completed_at"]
        task.status = DailyTask.Status.DONE
        task.completion_method = method
        task.completed_at = timezone.now()
        if actual_minutes is not None:
            try:
                task.actual_minutes = max(1, min(600, int(actual_minutes)))
                update_fields.append("actual_minutes")
            except (TypeError, ValueError):
                pass
        task.save(update_fields=update_fields)
        request.user.last_active_at = timezone.now()
        request.user.save(update_fields=["last_active_at"])
        return Response({
            "task": DailyTaskSerializer(task).data,
            "forecast": compute_user_forecast(request.user),
        })


class TrackerReplanView(APIView):
    """POST /tracker/replan/ — re-pack remaining tasks with user confirmation (no new research)."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        from .forecast import replan_remaining_tasks

        confirmed = request.data.get("confirmed")
        if confirmed is not True:
            return Response(
                {"detail": "Re-plan requires explicit user confirmation (confirmed: true)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        new_daily = request.data.get("daily_minutes")
        new_daily_int = None
        if new_daily is not None:
            try:
                val = int(new_daily)
                if not 60 <= val <= 1080:
                    raise ValueError("out of range")
                new_daily_int = val
            except (TypeError, ValueError):
                return Response(
                    {"detail": "daily_minutes must be between 60 and 1080."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        result = replan_remaining_tasks(request.user, new_daily_minutes=new_daily_int)
        from .forecast import recompute_roadmap_day_spans
        recompute_roadmap_day_spans(request.user)
        return Response(result)


class CarryOverListView(APIView):
    """GET /tasks/carryover/ — pending tasks from recent days.

    The Today/Dashboard popup lists these: tasks that are still
    Pending, dated before today, and inside the carry-over window
    (last CARRY_OVER_WINDOW_DAYS days). Done and Dismissed tasks
    never appear, and neither do today's or future tasks.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List this user's carry-over candidates, oldest first."""
        today = timezone.localdate()
        start = today - _timedelta(days=CARRY_OVER_WINDOW_DAYS)
        tasks = DailyTask.objects.filter(
            user=request.user, status=DailyTask.Status.PENDING,
            date__lt=today, date__gte=start).order_by("date", "id")
        return Response(DailyTaskSerializer(tasks, many=True).data)


class CarryOverActionView(APIView):
    """POST /tasks/<id>/carryover/ — carry over or decline one task.

    Body: {"action": "carry_over"} or {"action": "decline"}.
    carry_over COPIES the task (never moves it): a fresh Pending
    task is created for today with the same title/minutes/milestone,
    and the old row is marked Dismissed — the same rule as the
    check-in carry-over (SRS §3.2.18). decline marks the old row
    Dismissed. Nothing is ever deleted here. Only Pending tasks
    from the carry-over window can be answered; anything else
    (Done, Dismissed, today/future, too old) is a 400, and another
    user's task is a 404.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, task_id):
        """Carry one task over to today, or decline it."""
        task = DailyTask.objects.filter(id=task_id, user=request.user).first()
        if task is None:
            return Response({"detail": "Task not found."},
                            status=status.HTTP_404_NOT_FOUND)
        action = request.data.get("action")
        if action not in ("carry_over", "decline", "swap"):
            return Response(
                {"detail": "action must be carry_over, decline, or swap."},
                status=status.HTTP_400_BAD_REQUEST)
        today = timezone.localdate()
        start = today - _timedelta(days=CARRY_OVER_WINDOW_DAYS)
        if (task.status != DailyTask.Status.PENDING
                or task.date >= today or task.date < start):
            return Response(
                {"detail": "Only pending tasks from the last "
                           f"{CARRY_OVER_WINDOW_DAYS} days can be carried "
                           "over, swapped, or declined."},
                status=status.HTTP_400_BAD_REQUEST)
        if action == "decline":
            task.status = DailyTask.Status.DISMISSED
            task.save(update_fields=["status"])
            return Response(DailyTaskSerializer(task).data)
        moved_today_count = 0
        if action == "swap":
            # Move today's currently Pending tasks to the next working day
            # so the user can focus on this overdue task today instead.
            from agents import _models
            from .services import normalize_working_days

            settings_row = _models.get_settings(request.user)
            working_days = normalize_working_days(settings_row.working_days)
            next_day = today + _timedelta(days=1)
            for _ in range(7):
                if next_day.weekday() in working_days:
                    break
                next_day += _timedelta(days=1)
            moved_today_count = DailyTask.objects.filter(
                user=request.user,
                status=DailyTask.Status.PENDING,
                date=today,
            ).update(date=next_day)
        # Carry over / swap = copy to today + dismiss the old row.
        new_task = DailyTask.objects.create(
            user=request.user, milestone=task.milestone,
            title=task.title, date=today, minutes=task.minutes)
        task.status = DailyTask.Status.DISMISSED
        task.save(update_fields=["status"])
        payload = {
            "task": DailyTaskSerializer(new_task).data,
            "original_task": DailyTaskSerializer(task).data,
        }
        if action == "swap":
            payload["moved_today_count"] = moved_today_count
        return Response(payload, status=status.HTTP_201_CREATED)


class CheckInPendingView(APIView):
    """GET /checkin/pending/ — the user's pending check-ins."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List pending check-ins for this user only.

        If none is pending but the user has Pending tasks dated
        before today, create one check-in for that missed range
        (at most one per day — a second call returns the same one).
        """
        today = timezone.localdate()
        already_pending = CheckIn.objects.filter(
            user=request.user, status=CheckIn.Status.PENDING).exists()
        missed = DailyTask.objects.filter(
            user=request.user, status=DailyTask.Status.PENDING,
            date__lt=today).order_by("date")
        if missed.exists() and not already_pending:
            first, last = missed.first().date, missed.last().date
            CheckIn.objects.create(
                user=request.user, date_from=first, date_to=last,
                status=CheckIn.Status.PENDING,
                recommendations=[
                    f"Carry over {missed.count()} missed task(s) to today, "
                    "or assign them again as fresh tasks."])
        checkins = CheckIn.objects.filter(user=request.user,
                                          status=CheckIn.Status.PENDING)
        return Response(CheckInSerializer(checkins, many=True).data)


class CheckInResolveView(APIView):
    """POST /checkin/<id>/resolve/ — resolve a check-in.

    done_task_ids: tasks the user finished late (marked Done).
    choice CarryOver: unfinished tasks move to a later date.
    choice AssignAgain: unfinished tasks are re-created as Pending today.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request, checkin_id):
        """Resolve the check-in and apply the chosen handling to its tasks."""
        checkin = CheckIn.objects.filter(id=checkin_id,
                                         user=request.user).first()
        if checkin is None:
            return Response({"detail": "Check-in not found."},
                            status=status.HTTP_404_NOT_FOUND)
        serializer = CheckInResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # Tasks the user says they finished: mark Done.
        DailyTask.objects.filter(
            user=request.user, id__in=data["done_task_ids"]
        ).update(status=DailyTask.Status.DONE)
        unfinished = DailyTask.objects.filter(
            user=request.user, date__gte=checkin.date_from,
            date__lte=checkin.date_to,
            status=DailyTask.Status.PENDING,
        ).exclude(id__in=data["done_task_ids"])
        today = timezone.localdate()
        if data["choice"] == "CarryOver":
            # Carry over is an ACTION, not a status (SRS §3.2.18):
            # the old row is marked Dismissed, and a fresh Pending
            # copy is created for today.
            for task in unfinished:
                DailyTask.objects.create(
                    user=request.user, milestone=task.milestone,
                    title=task.title, date=today, minutes=task.minutes)
                task.status = DailyTask.Status.DISMISSED
                task.save(update_fields=["status"])
        elif data["choice"] == "AssignAgain":
            # Re-create each unfinished task as a fresh Pending task today.
            for task in unfinished:
                DailyTask.objects.create(
                    user=request.user, milestone=task.milestone,
                    title=task.title, date=today, minutes=task.minutes)
                task.status = DailyTask.Status.DISMISSED
                task.save(update_fields=["status"])
        checkin.reason = data["reason"] or checkin.reason
        checkin.choice = data["choice"]
        checkin.status = CheckIn.Status.DONE
        checkin.save(update_fields=["reason", "choice", "status"])
        # After a check-in, check for weak performance too (CONTRACT §4).
        # Guarded so a replan problem never breaks the resolve response.
        try:
            from reports.services import evaluate_performance

            evaluate_performance(request.user)
        except Exception:
            pass
        return Response(CheckInSerializer(checkin).data)


class TrackerTodayView(APIView):
    """GET /tracker/today/ — Today's plan day (from start_date + working days), tasks + carry-over capped at daily_minutes + forecast."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        from agents import _models as _agent_models
        from .forecast import compute_user_forecast, count_working_days_between, normalize_working_days
        from .services import assign_tasks

        today = timezone.localdate()
        active_rm = _agent_models.active_roadmap(request.user)
        if active_rm is None:
            return Response(
                {
                    "has_roadmap": False,
                    "today_date": today.isoformat(),
                    "plan_day": 0,
                    "daily_minutes": 60,
                    "today_tasks": [],
                    "carried_over_tasks": [],
                    "total_minutes_planned": 0,
                    "forecast": None,
                }
            )

        settings_row = _agent_models.get_settings(request.user)
        daily_budget = max(15, int(getattr(settings_row, "daily_minutes", 60) or 60))
        working_days = normalize_working_days(getattr(settings_row, "working_days", None))
        start_date = getattr(active_rm, "start_date", None) or getattr(active_rm.created_at, "date", lambda: today)()
        plan_day = max(1, count_working_days_between(start_date, today, working_days))

        # Ensure Today's slice has assigned tasks if active roadmap exists
        if not DailyTask.objects.filter(user=request.user, date=today).exists():
            try:
                assign_tasks(request.user, days_ahead=7)
            except Exception:
                pass

        today_rows = list(
            DailyTask.objects.filter(user=request.user, date=today).filter(
                Q(milestone__isnull=True) | Q(milestone__roadmap=active_rm)
            ).order_by("id")
        )
        carry_candidates = list(
            DailyTask.objects.filter(
                user=request.user,
                status=DailyTask.Status.PENDING,
                date__gte=today - _timedelta(days=CARRY_OVER_WINDOW_DAYS),
                date__lt=today,
            ).filter(
                Q(milestone__isnull=True) | Q(milestone__roadmap=active_rm)
            ).order_by("date", "id")
        )

        used_mins = sum(int(getattr(t, "est_minutes", None) or t.minutes or 0) for t in today_rows)
        carried_capped = []
        for ct in carry_candidates:
            m = int(getattr(ct, "est_minutes", None) or ct.minutes or 30)
            if used_mins + m <= daily_budget:
                carried_capped.append(ct)
                used_mins += m

        forecast = compute_user_forecast(request.user, today=today)
        return Response(
            {
                "has_roadmap": True,
                "roadmap_id": active_rm.id,
                "roadmap_title": active_rm.title,
                "today_date": today.isoformat(),
                "start_date": start_date.isoformat() if hasattr(start_date, "isoformat") else str(start_date),
                "plan_day": plan_day,
                "daily_minutes": daily_budget,
                "today_tasks": DailyTaskSerializer(today_rows, many=True).data,
                "carried_over_tasks": DailyTaskSerializer(carried_capped, many=True).data,
                "total_minutes_planned": used_mins,
                "forecast": forecast,
            }
        )
