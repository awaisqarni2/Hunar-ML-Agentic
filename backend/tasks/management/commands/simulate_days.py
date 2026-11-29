"""Simulate days passing for one user (CONTRACT §6).
What it does: moves that user's Pending tasks and last_active_at back
by <days>, so the weak-performance / check-in logic can be demoed.
Receives: <username> <days> on the command line.
Returns: prints how many tasks were moved.
Usage: python manage.py simulate_days ayesha 3
"""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User
from tasks.models import DailyTask


class Command(BaseCommand):
    """Management command: python manage.py simulate_days <user> <days>."""

    help = "Move a user's Pending tasks and last_active_at back by N days."

    def add_arguments(self, parser):
        """Add the <username> and <days> positional arguments."""
        parser.add_argument("username", type=str, help="Username to simulate for")
        parser.add_argument("days", type=int, help="Days to move back")

    def handle(self, *args, **options):
        """Shift Pending tasks and last_active_at back by the given days."""
        try:
            user = User.objects.get(username=options["username"])
        except User.DoesNotExist:
            raise CommandError(f"No user named {options['username']!r}.")
        days = options["days"]
        moved = 0
        for task in DailyTask.objects.filter(
                user=user, status=DailyTask.Status.PENDING):
            task.date = task.date - timedelta(days=days)
            task.save(update_fields=["date"])
            moved += 1
        if user.last_active_at:
            user.last_active_at = user.last_active_at - timedelta(days=days)
            user.save(update_fields=["last_active_at"])
        self.stdout.write(
            f"Moved {moved} pending task(s) for {user.username} back "
            f"by {days} day(s).")
