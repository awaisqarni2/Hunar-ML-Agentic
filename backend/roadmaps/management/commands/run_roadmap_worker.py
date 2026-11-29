"""Management command: run the DB-backed async roadmap worker in production.

Usage:
  python manage.py run_roadmap_worker              # continuous loop
  python manage.py run_roadmap_worker --once       # drain queued rows and exit
"""
import time

from django.core.management.base import BaseCommand

from roadmaps.models import RoadmapGeneration
from roadmaps.worker import execute_generation_row, recover_stuck_generations, submit_generation


class Command(BaseCommand):
    help = "Run the DB-backed async roadmap generation worker (no Redis/Celery)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process currently queued generations once and exit.",
        )
        parser.add_argument(
            "--interval",
            type=float,
            default=2.0,
            help="Polling interval in seconds (default: 2.0).",
        )

    def handle(self, *args, **options):
        recovered = recover_stuck_generations(resume=True)
        if recovered:
            self.stdout.write(f"Recovered {recovered} stuck generation(s).")
        once = bool(options.get("once"))
        interval = max(0.5, float(options.get("interval") or 2.0))

        self.stdout.write("Hunar roadmap worker started (max 2 concurrent builds).")
        while True:
            queued_ids = list(
                RoadmapGeneration.objects.filter(
                    status=RoadmapGeneration.Status.QUEUED,
                    cancelled=False,
                )
                .order_by("created_at")
                .values_list("id", flat=True)[:4]
            )
            if once:
                for gid in queued_ids:
                    execute_generation_row(gid)
                self.stdout.write(f"Processed {len(queued_ids)} queued build(s).")
                return
            for gid in queued_ids:
                submit_generation(gid)
            time.sleep(interval)
