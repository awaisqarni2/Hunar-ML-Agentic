"""Seed demo data (CONTRACT §6).
What it does: creates admin (admin/admin123, PIN 123456) and demo user
ayesha (ayesha/demo1234, PIN 123456) with a profile, an 84-day Frontend
roadmap + milestones + tasks for the next 7 days + one report.
Receives: nothing (run: python manage.py seed_demo).
Returns: prints what it created. Idempotent: re-running recreates the
demo user's roadmap/tasks/report from scratch.
"""
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User
from profiles.models import PlanSettings, Profile
from reports.models import DailyReport
from roadmaps.models import Milestone, Roadmap
from tasks.models import DailyTask


class Command(BaseCommand):
    """Management command: python manage.py seed_demo."""

    help = "Create admin + demo user ayesha with a Frontend roadmap and tasks."

    def handle(self, *args, **options):
        """Create/update the two accounts and the demo user's data."""
        # Admin: staff + superuser so /admin/ works, role Admin.
        admin, created = User.objects.get_or_create(
            username="admin",
            defaults={"email": "admin@hunar.local", "role": User.Role.ADMIN,
                      "is_staff": True, "is_superuser": True},
        )
        admin.set_password("admin123")
        admin.pin_hash = make_password("123456")
        admin.is_staff = True
        admin.is_superuser = True
        admin.role = User.Role.ADMIN
        admin.save()
        self.stdout.write(f"admin: {'created' if created else 'reset'}")

        # Demo user ayesha.
        ayesha, created = User.objects.get_or_create(
            username="ayesha",
            defaults={"email": "ayesha@hunar.local",
                      "first_name": "Ayesha"},
        )
        ayesha.set_password("demo1234")
        ayesha.pin_hash = make_password("123456")
        ayesha.save()
        Profile.objects.update_or_create(
            user=ayesha,
            defaults={"full_name": "Ayesha", "goal": "Frontend Developer",
                      "level": Profile.Level.BEGINNER,
                      "skills": ["html", "css"],
                      "onboarding_status": "done"},
        )
        PlanSettings.objects.get_or_create(user=ayesha)
        self.stdout.write(f"ayesha: {'created' if created else 'reset'}")

        # Fresh demo roadmap: delete old ones, then rebuild.
        Roadmap.objects.filter(user=ayesha).delete()
        DailyTask.objects.filter(user=ayesha).delete()
        DailyReport.objects.filter(user=ayesha).delete()
        roadmap = Roadmap.objects.create(
            user=ayesha, title="Frontend Developer", total_days=84,
            version=1, status=Roadmap.Status.ACTIVE,
            change_reason="Seed demo",
            change_summary="84-day Frontend Developer roadmap (demo data).",
            sources=[{"title": "roadmap.sh Frontend",
                      "url": "https://roadmap.sh/frontend"},
                     {"title": "MDN Web Docs",
                      "url": "https://developer.mozilla.org"}],
        )
        today = timezone.localdate()
        topics = [
            ("HTML Basics", "Structure pages with semantic HTML.", 60),
            ("CSS Basics", "Style pages: colours, layout, flexbox.", 60),
            ("CSS Flexbox & Grid", "Build responsive layouts.", 60),
            ("JavaScript Basics", "Variables, functions, and the DOM.", 90),
            ("JavaScript Practice", "Small DOM projects and exercises.", 90),
            ("React Basics", "Components, props, and state.", 90),
            ("React Practice", "Build a small React app.", 90),
        ]
        # 3 milestones, each holding some items; tasks for the next 7 days.
        for m in range(3):
            milestone = Milestone.objects.create(
                roadmap=roadmap, title=f"Milestone {m + 1}: {topics[m * 2][0]}",
                description="Demo milestone.", order=m,
                start_date=today + timedelta(days=m * 14),
                end_date=today + timedelta(days=m * 14 + 13),
                items=[{"title": t, "description": d, "minutes": mins,
                        "video_title": f"{t} — freeCodeCamp",
                        "video_channel": "freeCodeCamp",
                        "doc_title": "MDN Web Docs",
                        "doc_url": "https://developer.mozilla.org",
                        "practice": f"Practise: {t.lower()}."}
                       for t, d, mins in topics[m * 2:(m + 1) * 2]],
            )
            # One task per day for the first 7 days, from milestone items.
            for d in range(7):
                if m == 0 and d < len(topics):
                    title, _desc, mins = topics[d]
                    DailyTask.objects.create(
                        user=ayesha, milestone=milestone, title=title,
                        date=today + timedelta(days=d), minutes=mins)
        # One report for today (some tasks done, some pending).
        DailyReport.objects.create(
            user=ayesha, report_date=today, assigned=1, completed=0,
            completion_rate=0.0, avg_score=None, streak=0,
            summary="Demo report: your first day on the Frontend roadmap.",
            tip="Finish today's HTML task — a small win starts the streak.",
            summary_type=DailyReport.SummaryType.BASIC, viewed=False)
        self.stdout.write("Demo data ready: admin/admin123 PIN 123456, "
                          "ayesha/demo1234 PIN 123456")
