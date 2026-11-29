"""SRS v1.1: durations in DAYS, roadmap source + style fields.

What it does:
- Roadmap.total_weeks -> total_days, values converted weeks * 7
  (a 12-week plan becomes an 84-day plan, same length).
- Roadmap.custom_requirements -> custom_style (same text, new name).
- Adds Roadmap.source (Generated / Uploaded) and
  Roadmap.recommendations (the upload recommendations list).
- PendingRoadmapRequest.weeks -> duration_days (weeks * 7),
  custom_requirements -> custom_style_description, and its
  daily_minutes default 120 -> 60.
Reverse: days // 7 back to weeks (whole weeks only — a plan whose
days are not a whole number of weeks loses the remainder on undo).
"""
from django.db import migrations, models


def weeks_to_days(apps, schema_editor):
    """Convert stored weeks into days (multiply by 7)."""
    Roadmap = apps.get_model("roadmaps", "Roadmap")
    for row in Roadmap.objects.all():
        row.total_days = int(row.total_days or 0) * 7
        row.save(update_fields=["total_days"])
    Pending = apps.get_model("roadmaps", "PendingRoadmapRequest")
    for row in Pending.objects.all():
        row.duration_days = int(row.duration_days or 0) * 7
        row.save(update_fields=["duration_days"])


def days_to_weeks(apps, schema_editor):
    """Reverse: convert stored days back into whole weeks."""
    Roadmap = apps.get_model("roadmaps", "Roadmap")
    for row in Roadmap.objects.all():
        row.total_days = max(1, int(row.total_days or 0) // 7)
        row.save(update_fields=["total_days"])
    Pending = apps.get_model("roadmaps", "PendingRoadmapRequest")
    for row in Pending.objects.all():
        row.duration_days = max(1, int(row.duration_days or 0) // 7)
        row.save(update_fields=["duration_days"])


class Migration(migrations.Migration):

    dependencies = [
        ("roadmaps", "0003_roadmap_style_milestone_details"),
    ]

    operations = [
        migrations.RenameField(
            model_name="roadmap",
            old_name="total_weeks",
            new_name="total_days",
        ),
        migrations.RenameField(
            model_name="roadmap",
            old_name="custom_requirements",
            new_name="custom_style",
        ),
        migrations.RenameField(
            model_name="pendingroadmaprequest",
            old_name="weeks",
            new_name="duration_days",
        ),
        migrations.RenameField(
            model_name="pendingroadmaprequest",
            old_name="custom_requirements",
            new_name="custom_style_description",
        ),
        migrations.AlterField(
            model_name="roadmap",
            name="total_days",
            field=models.IntegerField(default=84),
        ),
        migrations.AlterField(
            model_name="pendingroadmaprequest",
            name="duration_days",
            field=models.IntegerField(default=84),
        ),
        migrations.AlterField(
            model_name="pendingroadmaprequest",
            name="daily_minutes",
            field=models.IntegerField(default=60),
        ),
        migrations.AddField(
            model_name="roadmap",
            name="source",
            field=models.CharField(
                choices=[("Generated", "Generated"), ("Uploaded", "Uploaded")],
                default="Generated", max_length=10),
        ),
        migrations.AddField(
            model_name="roadmap",
            name="recommendations",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.RunPython(weeks_to_days, days_to_weeks),
    ]
