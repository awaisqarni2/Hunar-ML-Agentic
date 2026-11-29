"""Remove the scheduled-report time (Nov 2026).

What it does: drops PlanSettings.report_time. The scheduled daily
report is gone — reports are now requested on demand from the
Dashboard (see reports/models.py ReportRequest) — so no time needs
storing. Rows lose the column; nothing else reads it.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("profiles", "0002_daily_minutes_60"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="plansettings",
            name="report_time",
        ),
    ]
