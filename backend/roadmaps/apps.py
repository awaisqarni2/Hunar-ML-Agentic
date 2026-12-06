"""App config for roadmaps.
What it does: registers the roadmaps app with Django and performs crash
recovery for any RoadmapGeneration rows left stuck in `processing` on boot.
"""
import sys
from django.apps import AppConfig


class RoadmapsConfig(AppConfig):
    """Django app config for the roadmaps app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "roadmaps"

    def ready(self):
        """Recover stuck processing builds when running the web server."""
        skip_cmds = {
            "migrate",
            "makemigrations",
            "collectstatic",
            "check",
            "test",
            "showmigrations",
            "shell",
            "dbshell",
            "flush",
        }
        if "pytest" in sys.modules or any(cmd in sys.argv for cmd in skip_cmds):
            return
        try:
            from .worker import recover_stuck_generations

            recover_stuck_generations(resume=False)
        except Exception:
            pass

