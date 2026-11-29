"""DailyTask + CheckIn models (CONTRACT §2).
What they do: DailyTask is one dated study item; CheckIn records a
missed-days review (carry over or assign again).
Receives: a User (and a Milestone for tasks). Returns: the rows.
"""
from django.conf import settings
from django.db import models


class DailyTask(models.Model):
    """One task on one day, linked to a milestone when it comes from one."""

    class Status(models.TextChoices):
        # SRS v1.1 §3.3.1: Pending / Done / Dismissed (+ Skipped alias for
        # tracker pace shifts; existing callers continue using Dismissed).
        PENDING = "Pending", "Pending"
        DONE = "Done", "Done"
        DISMISSED = "Dismissed", "Dismissed"
        SKIPPED = "Skipped", "Skipped"

    class Method(models.TextChoices):
        CALENDAR = "Calendar", "Calendar"
        CHAT = "Chat", "Chat"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="tasks")
    milestone = models.ForeignKey("roadmaps.Milestone", on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name="tasks")
    title = models.CharField(max_length=200)
    date = models.DateField()
    minutes = models.IntegerField(default=30)
    # Planned day number from the date-free roadmap (1-based) and actual
    # current assigned day number (shifts forward on missed/replan days).
    day_index = models.IntegerField(null=True, blank=True)
    assigned_day = models.IntegerField(null=True, blank=True)
    est_minutes = models.IntegerField(default=30)
    actual_minutes = models.IntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices,
                              default=Status.PENDING)
    completion_method = models.CharField(max_length=10, choices=Method.choices,
                                         null=True, blank=True)
    verification_score = models.IntegerField(null=True, blank=True)
    verification_feedback = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["date", "id"]

    def __str__(self):
        """Return date + title, for admin lists."""
        return f"{self.date} — {self.title}"


class CheckIn(models.Model):
    """A review of missed days: the user picks CarryOver or AssignAgain."""

    class Choice(models.TextChoices):
        CARRY_OVER = "CarryOver", "CarryOver"
        ASSIGN_AGAIN = "AssignAgain", "AssignAgain"

    class Status(models.TextChoices):
        PENDING = "Pending", "Pending"
        DONE = "Done", "Done"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="checkins")
    date_from = models.DateField()
    date_to = models.DateField()
    reason = models.TextField(blank=True, default="")
    choice = models.CharField(max_length=12, choices=Choice.choices,
                              null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices,
                              default=Status.PENDING)
    recommendations = models.JSONField(default=list, blank=True)

    def __str__(self):
        """Return the date range, for admin lists."""
        return f"Check-in {self.date_from} to {self.date_to}"
