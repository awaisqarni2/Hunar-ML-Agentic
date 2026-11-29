"""Data migration: backfill day_index, assigned_day, est_minutes on existing
DailyTask rows and start_date on existing Roadmap rows.
"""
from django.db import migrations


def backfill_day_index(apps, schema_editor):
    Roadmap = apps.get_model("roadmaps", "Roadmap")
    Milestone = apps.get_model("roadmaps", "Milestone")
    DailyTask = apps.get_model("tasks", "DailyTask")

    for rm in Roadmap.objects.filter(start_date__isnull=True):
        first_ms = Milestone.objects.filter(roadmap=rm).order_by("order", "id").first()
        anchor = (
            first_ms.start_date
            if first_ms is not None and first_ms.start_date is not None
            else (rm.created_at.date() if rm.created_at else None)
        )
        if anchor is not None:
            rm.start_date = anchor
            rm.save(update_fields=["start_date"])

    # Backfill day_index / assigned_day / est_minutes per user
    user_ids = DailyTask.objects.filter(day_index__isnull=True).values_list(
        "user_id", flat=True
    ).distinct()
    for uid in user_ids:
        tasks = list(
            DailyTask.objects.filter(user_id=uid).order_by("date", "id")
        )
        if not tasks:
            continue
        first_date = tasks[0].date
        distinct_dates = sorted({t.date for t in tasks if t.date is not None})
        date_to_day = {d: idx + 1 for idx, d in enumerate(distinct_dates)}
        for t in tasks:
            day_no = date_to_day.get(t.date, 1) if t.date else 1
            t.day_index = day_no
            if t.assigned_day is None:
                t.assigned_day = day_no
            if not t.est_minutes or t.est_minutes == 30:
                t.est_minutes = t.minutes or 30
            t.save(update_fields=["day_index", "assigned_day", "est_minutes"])


class Migration(migrations.Migration):
    dependencies = [
        ("tasks", "0003_dailytask_actual_minutes_dailytask_assigned_day_and_more"),
        ("roadmaps", "0014_roadmap_confidence_roadmap_proven_path_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_day_index, migrations.RunPython.noop),
    ]
