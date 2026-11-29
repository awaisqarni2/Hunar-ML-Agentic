"""Profile + PlanSettings models (CONTRACT §2).
What they do: Profile holds the user's career goal/level/skills;
PlanSettings holds daily minutes, working days, timezone.
Receives: a User (one-to-one). Returns: the linked rows.
NOTE (Nov 2026): there is no scheduled daily report any more and no
report_time setting — reports are requested on demand from the
Dashboard (see reports/models.py ReportRequest). The old report_time
field was removed by migration 0003.
"""
from django.conf import settings
from django.db import models


class Profile(models.Model):
    """One profile per user: goal, level, skills, education, onboarding."""

    class Level(models.TextChoices):
        BEGINNER = "Beginner", "Beginner"
        INTERMEDIATE = "Intermediate", "Intermediate"
        ADVANCED = "Advanced", "Advanced"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="profile")
    full_name = models.CharField(max_length=150, blank=True, default="")
    goal = models.CharField(max_length=200, blank=True, default="")
    level = models.CharField(max_length=20, choices=Level.choices,
                             default=Level.BEGINNER)
    skills = models.JSONField(default=list, blank=True)
    identified_weaknesses = models.JSONField(default=list, blank=True)
    weekly_hours = models.IntegerField(default=10)
    education = models.JSONField(default=list, blank=True)
    # A short "about me" the Chat Agent learns from conversation
    # (background, situation, motivation) — fed into the Roadmap
    # Brief so the roadmap is built for the real person.
    about = models.TextField(blank=True, default="")
    onboarding_status = models.CharField(max_length=20, default="pending")
    edited_fields = models.JSONField(default=list, blank=True)

    def __str__(self):
        """Return the user's username plus goal, for admin lists."""
        return f"{self.user.username} — {self.goal or 'no goal yet'}"


class PlanSettings(models.Model):
    """One settings row per user: study plan + report preferences."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="plan_settings")
    # SRS §3.2.7: the default is 60 minutes a day (was 120).
    daily_minutes = models.IntegerField(default=60)
    # True once the user has actually picked their daily minutes
    # (settings page, chat, or roadmap form). False means the row
    # still holds the 60-minute default — chat then asks "how many
    # minutes a day?" instead of assuming the default is a choice.
    daily_minutes_explicit = models.BooleanField(default=False)
    # Timestamp of the last explicit change to daily_minutes (enforces
    # the once-per-week change cooldown so schedules stay stable).
    daily_minutes_updated_at = models.DateTimeField(null=True, blank=True)
    working_days = models.JSONField(
        default=list, blank=True,
        help_text='e.g. ["Mon","Tue","Wed","Thu","Fri","Sat"]')
    timezone = models.CharField(max_length=50, default="Asia/Karachi")
    language = models.CharField(max_length=5, default="en")

    def save(self, *args, **kwargs):
        """Fill the default Mon-Sat working days when none were given."""
        if not self.working_days:
            self.working_days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
        super().save(*args, **kwargs)

    def __str__(self):
        """Return the username, for admin lists."""
        return f"Settings for {self.user.username}"
