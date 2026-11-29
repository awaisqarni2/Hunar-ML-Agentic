"""ReportRequest queue rows (Nov 2026).

What it does: creates the ReportRequest model — the on-demand
report queue that replaces the deleted scheduled report. One row
per request, with a real status (queued / processing / done /
failed) and a link to the finished DailyReport once it is done.
"""
from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ReportRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("report_date", models.DateField()),
                ("status", models.CharField(
                    choices=[("queued", "Queued"), ("processing", "Processing"),
                             ("done", "Done"), ("failed", "Failed")],
                    default="queued", max_length=12)),
                ("requested_at", models.DateTimeField(auto_now_add=True)),
                ("report", models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name="requests", to="reports.dailyreport")),
                ("user", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="report_requests",
                    to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["-requested_at"],
            },
        ),
    ]
