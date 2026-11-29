"""SystemSetting model (moved here from billing, 23 Nov 2026).

What it does: one key/value row per tunable rule, e.g.
weak_window_days=3. The Admin Dashboard System Settings tab reads
and writes these rows, and the weak-performance rule in
reports/services.py reads them too.

Why this home: SystemSetting was the only LIVE model left in the
billing app (the Subscription model was dormant and is now deleted,
so the billing app is gone). Its only readers are the admin
dashboard and the reports rule, so it lives with the admin
dashboard now — no new app was needed for one small model.
Receives: a key/value pair. Returns: the stored row.
"""
from django.db import models


class SystemSetting(models.Model):
    """A single key/value rule, e.g. weak_window_days=3 (CONTRACT §2)."""

    key = models.CharField(max_length=100, unique=True)
    value = models.CharField(max_length=500)

    def __str__(self):
        """Return key=value, for admin lists."""
        return f"{self.key}={self.value}"
