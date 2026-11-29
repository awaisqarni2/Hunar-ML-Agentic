"""Report + progress views (CONTRACT §3).
What they do: list/get daily reports, generate today's report
synchronously (via reports/services when it exists, else a basic
numbers-only fallback), and compute the progress summary (percent,
streak, 7-day rate, scores).
Receives: the authenticated, unlocked user. Returns: report/progress JSON.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUnlocked
from tasks.models import DailyTask
from .models import DailyReport, ReportRequest
from .serializers import DailyReportSerializer, ReportRequestSerializer


def _streak_for(user, up_to):
    """Count consecutive days (ending `up_to`) with at least one Done task."""
    streak = 0
    day = up_to
    while True:
        done = DailyTask.objects.filter(
            user=user, date=day, status=DailyTask.Status.DONE).exists()
        if not done:
            break
        streak += 1
        day -= timedelta(days=1)
    return streak


def _basic_report(user, report_date):
    """Build (or rebuild) a Basic report from the day's tasks in Python.

    Numbers only + a template summary/tip — this is the fallback used
    when reports/services.py (the full AI service) is not available.
    Returns the saved DailyReport.
    """
    tasks = DailyTask.objects.filter(user=user, date=report_date)
    assigned = tasks.count()
    completed = tasks.filter(status=DailyTask.Status.DONE).count()
    rate = round(completed / assigned * 100, 1) if assigned else 0.0
    scores = list(tasks.filter(verification_score__isnull=False)
                  .values_list("verification_score", flat=True))
    avg = round(sum(scores) / len(scores), 1) if scores else None
    streak = _streak_for(user, report_date)
    if assigned == 0:
        summary = "No tasks were assigned today."
        tip = "Ask Hunar in chat to build you a roadmap for tomorrow."
    elif rate >= 80:
        summary = f"Great day — you finished {completed} of {assigned} tasks."
        tip = "Keep the momentum: tackle the hardest task first tomorrow."
    elif rate >= 50:
        summary = f"Steady progress — {completed} of {assigned} tasks done."
        tip = "Try shorter focused blocks tomorrow and mark tasks done in chat."
    else:
        summary = f"Only {completed} of {assigned} tasks done today."
        tip = "Pick one small task to finish first — a small win restarts the habit."
    report, _ = DailyReport.objects.update_or_create(
        user=user, report_date=report_date,
        defaults={"assigned": assigned, "completed": completed,
                  "completion_rate": rate, "avg_score": avg,
                  "streak": streak, "summary": summary, "tip": tip,
                  "summary_type": DailyReport.SummaryType.BASIC},
    )
    return report


class ReportListView(APIView):
    """GET /reports/ — the user's reports, newest first."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List the user's reports (never anyone else's)."""
        reports = DailyReport.objects.filter(user=request.user)
        return Response(DailyReportSerializer(reports, many=True).data)


class ReportDetailView(APIView):
    """GET /reports/<date>/ — one report; marks it viewed."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, report_date):
        """Return the report for this date, or 404; mark it viewed."""
        report = DailyReport.objects.filter(
            user=request.user, report_date=report_date).first()
        if report is None:
            return Response({"detail": "Report not found."},
                            status=status.HTTP_404_NOT_FOUND)
        if not report.viewed:
            report.viewed = True
            report.save(update_fields=["viewed"])
        return Response(DailyReportSerializer(report).data)


class ReportGenerateView(APIView):
    """POST /reports/generate/ — create today's report (demo/testing).

    Tries reports.services.generate_daily_report first (lazy import so
    this works while that file is still being written); falls back to
    the basic numbers-only report above.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        """Generate today's report and return it."""
        today = timezone.localdate()
        report = None
        try:
            from reports import services as report_services

            generate = getattr(report_services, "generate_daily_report", None)
            if generate is not None:
                try:
                    report = generate(request.user, today)
                except TypeError:
                    report = generate(request.user)
        except Exception:
            report = None
        if report is None:
            report = _basic_report(request.user, today)
        # After every report, check for weak performance (CONTRACT §4):
        # 3 weak days in a row rebuilds the roadmap. Guarded so a
        # replan problem can never break the report response itself.
        try:
            from reports import services as report_services

            evaluate = getattr(report_services, "evaluate_performance", None)
            if evaluate is not None:
                evaluate(request.user)
        except Exception:
            pass
        return Response(DailyReportSerializer(report).data,
                        status=status.HTTP_201_CREATED)


class ReportRequestView(APIView):
    """POST /reports/request/ — ask for today's report (on demand).

    The scheduled report is gone (Nov 2026): the Dashboard asks
    here instead. One request per user per day — asking twice
    returns the same queue entry. The entry is created as queued,
    generation runs synchronously inside this request (there is no
    worker yet), and the entry ends done with the finished report
    attached (or failed when generation raises). The Dashboard
    polls GET /reports/queue/ until status is done.
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def post(self, request):
        """Create (or return) today's queue entry and generate it."""
        today = timezone.localdate()
        existing = ReportRequest.objects.filter(
            user=request.user, report_date=today).first()
        if existing is not None and existing.status in (
                ReportRequest.Status.DONE,
                ReportRequest.Status.QUEUED,
                ReportRequest.Status.PROCESSING):
            # Done (or already being made): asking twice returns the
            # same queue entry, never a duplicate request.
            code = (status.HTTP_200_OK if existing.status
                    == ReportRequest.Status.DONE
                    else status.HTTP_201_CREATED)
            return Response(ReportRequestSerializer(existing).data,
                            status=code)
        if existing is not None:
            # A failed entry: retry on the same row (fresh attempt).
            entry = existing
        else:
            entry = ReportRequest.objects.create(
                user=request.user, report_date=today,
                status=ReportRequest.Status.QUEUED)
        entry.status = ReportRequest.Status.PROCESSING
        entry.report = None
        entry.save(update_fields=["status", "report"])
        try:
            report = None
            try:
                from reports import services as report_services

                generate = getattr(report_services,
                                   "generate_daily_report", None)
                if generate is not None:
                    try:
                        report = generate(request.user, today)
                    except TypeError:
                        report = generate(request.user)
            except Exception:
                report = None
            if report is None:
                report = _basic_report(request.user, today)
            # Same weak-performance check as the old generate view:
            # guarded so a replan problem never breaks the response.
            try:
                from reports import services as report_services

                evaluate = getattr(report_services,
                                   "evaluate_performance", None)
                if evaluate is not None:
                    evaluate(request.user)
            except Exception:
                pass
        except Exception:
            entry.status = ReportRequest.Status.FAILED
            entry.save(update_fields=["status"])
            return Response(
                {"detail": "Report generation failed. Try again."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        entry.report = report
        entry.status = ReportRequest.Status.DONE
        entry.save(update_fields=["report", "status"])
        return Response(ReportRequestSerializer(entry).data,
                        status=status.HTTP_201_CREATED)


class ReportQueueListView(APIView):
    """GET /reports/queue/ — the user's report requests, newest first."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """List the user's queue entries (never anyone else's)."""
        entries = ReportRequest.objects.filter(user=request.user)
        return Response(ReportRequestSerializer(entries, many=True).data)


class ReportQueueDetailView(APIView):
    """GET /reports/queue/<id>/ — one queue entry + its report."""

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request, request_id):
        """Return the entry, or 404 when it is not this user's."""
        entry = ReportRequest.objects.filter(
            id=request_id, user=request.user).first()
        if entry is None:
            return Response({"detail": "Report request not found."},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(ReportRequestSerializer(entry).data)


class ProgressView(APIView):
    """GET /progress/ — roadmap %, streak, 7-day rate, avg score, per-day
    and per-milestone breakdowns (CONTRACT §3).
    """

    permission_classes = [IsAuthenticated, IsUnlocked]

    def get(self, request):
        """Compute progress numbers from the user's tasks and roadmap."""
        from roadmaps.models import Milestone, Roadmap

        today = timezone.localdate()
        week_ago = today - timedelta(days=6)
        # Per-day completion rate for the last 7 days.
        per_day = []
        for i in range(7):
            day = week_ago + timedelta(days=i)
            day_tasks = DailyTask.objects.filter(user=request.user, date=day)
            assigned = day_tasks.count()
            done = day_tasks.filter(status=DailyTask.Status.DONE).count()
            per_day.append({"date": str(day),
                            "rate": round(done / assigned * 100, 1) if assigned else 0.0})
        last7 = DailyTask.objects.filter(user=request.user, date__gte=week_ago)
        assigned7 = last7.count()
        done7 = last7.filter(status=DailyTask.Status.DONE).count()
        rate7 = round(done7 / assigned7 * 100, 1) if assigned7 else 0.0
        scores = list(last7.filter(verification_score__isnull=False)
                      .values_list("verification_score", flat=True))
        avg = round(sum(scores) / len(scores), 1) if scores else None
        # Roadmap percent: done tasks across the active roadmap's milestones.
        # Newest version first: if two Active rows ever exist, the
        # newest one is the roadmap in use (same rule as
        # models.active_roadmap).
        roadmap = Roadmap.objects.filter(
            user=request.user, status=Roadmap.Status.ACTIVE).order_by(
                "-version").first()
        roadmap_percent = 0.0
        per_milestone = []
        if roadmap:
            milestones = Milestone.objects.filter(roadmap=roadmap)
            all_tasks = DailyTask.objects.filter(
                user=request.user, milestone__roadmap=roadmap)
            total = all_tasks.count()
            done_total = all_tasks.filter(status=DailyTask.Status.DONE).count()
            roadmap_percent = round(done_total / total * 100, 1) if total else 0.0
            for ms in milestones:
                ms_tasks = DailyTask.objects.filter(
                    user=request.user, milestone=ms)
                ms_total = ms_tasks.count()
                ms_done = ms_tasks.filter(status=DailyTask.Status.DONE).count()
                per_milestone.append({
                    "title": ms.title,
                    "percent": round(ms_done / ms_total * 100, 1) if ms_total else 0.0,
                })
        return Response({
            "roadmap_percent": roadmap_percent,
            "streak": _streak_for(request.user, today),
            "completion_rate_7d": rate7,
            "avg_score": avg,
            "per_day": per_day,
            "per_milestone": per_milestone,
        })
