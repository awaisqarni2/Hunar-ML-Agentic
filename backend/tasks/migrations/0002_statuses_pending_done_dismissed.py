"""SRS v1.1: DailyTask status is ONLY Pending / Done / Dismissed.

What it does, for every existing task row:
- Declined -> Dismissed (the user said no to the task).
- Missed -> Dismissed (the user did not do the task).
- CarriedOver -> a NEW Pending task is created on the same date
  (same user, milestone, title, minutes), and the old CarriedOver
  row is deleted. Carrying over is an ACTION that creates a new
  Pending task, not a status — so the carried work survives as a
  fresh Pending task, and no CarriedOver row is left behind. (A
  task always has a date, so the "no date -> Dismissed" fallback
  in the task description never applies here; it is documented
  only for completeness.)
Reverse: Dismissed rows cannot be told apart again, so the reverse
is a no-op — the old statuses are gone for good, on purpose.
"""
from django.db import migrations, models


def map_old_statuses(apps, schema_editor):
    """Map Declined/Missed to Dismissed; rebuild CarriedOver as Pending."""
    DailyTask = apps.get_model("tasks", "DailyTask")
    DailyTask.objects.filter(status="Declined").update(status="Dismissed")
    DailyTask.objects.filter(status="Missed").update(status="Dismissed")
    for old in list(DailyTask.objects.filter(status="CarriedOver")):
        DailyTask.objects.create(
            user_id=old.user_id, milestone_id=old.milestone_id,
            title=old.title, date=old.date, minutes=old.minutes,
            status="Pending",
            completion_method=old.completion_method,
            verification_score=old.verification_score,
            verification_feedback=old.verification_feedback,
        )
        old.delete()


def noop(apps, schema_editor):
    """Reverse is a no-op: old statuses cannot be recovered."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("tasks", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(map_old_statuses, noop),
        migrations.AlterField(
            model_name="dailytask",
            name="status",
            field=models.CharField(
                choices=[("Pending", "Pending"), ("Done", "Done"),
                         ("Dismissed", "Dismissed")],
                default="Pending", max_length=12),
        ),
    ]
