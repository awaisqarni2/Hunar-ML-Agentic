"""App config for roadmaps.
What it does: registers the roadmaps app with Django and performs crash
recovery for any RoadmapGeneration rows left stuck in `processing` on boot.
"""
import os
import sys
from django.apps import AppConfig


class RoadmapsConfig(AppConfig):
    """Django app config for the roadmaps app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "roadmaps"

    def ready(self):
        """Recover stuck processing builds only when serving HTTP traffic."""
        if "pytest" in sys.modules:
            return
        argv_joined = " ".join(sys.argv).lower()
        server_cmds = ("runserver", "gunicorn", "uvicorn", "daphne")
        if not any(cmd in argv_joined for cmd in server_cmds):
            return
        if "runserver" in argv_joined and os.environ.get("RUN_MAIN") != "true":
            return
        try:
            from .worker import recover_stuck_generations
            from .module_queue import recover_stuck_module_jobs

            recover_stuck_generations(resume=False)
            recover_stuck_module_jobs()
        except Exception:
            pass

