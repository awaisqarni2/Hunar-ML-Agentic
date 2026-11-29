"""Custom User model (CONTRACT §2).
What it does: extends Django's AbstractUser with a role, a hashed PIN,
PIN lockout counters, last-active tracking, and a plan name.
Receives: normal user fields plus role / plan at creation.
Returns: the User model used by AUTH_USER_MODEL.
"""
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """One account. `pin_hash` stores the PIN hashed like a password.

    PIN rules (CONTRACT §3): 5 wrong tries lock the account for 5 minutes.
    `pin_failed_attempts` counts consecutive failures; `pin_locked_until`
    is set when the limit is hit and cleared on a correct PIN.
    """

    class Role(models.TextChoices):
        USER = "User", "User"
        ADMIN = "Admin", "Admin"

    class Plan(models.TextChoices):
        FREE = "Free", "Free"
        PRO = "Pro", "Pro"
        TEAM = "Team", "Team"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.USER)
    pin_hash = models.CharField(max_length=128, blank=True, default="")
    pin_failed_attempts = models.IntegerField(default=0)
    pin_locked_until = models.DateTimeField(null=True, blank=True)
    last_active_at = models.DateTimeField(null=True, blank=True)
    plan = models.CharField(max_length=10, choices=Plan.choices, default=Plan.FREE)

    def __str__(self):
        """Return the username, for admin lists and logs."""
        return self.username
