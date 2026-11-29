"""SRS v1.1: daily-minutes default 120 -> 60 (SRS §3.2.7).

What it does: changes the PlanSettings.daily_minutes default to 60,
adds daily_minutes_explicit (True once the user really picked their
minutes), and moves existing rows that still hold the OLD default
(120) to the new default (60). A row holding any other value is a
real choice the user made, so it is left alone.
"""
from django.db import migrations, models


def old_default_to_new(apps, schema_editor):
    """Move rows still on the old 120 default to the new 60 default."""
    PlanSettings = apps.get_model("profiles", "PlanSettings")
    PlanSettings.objects.filter(daily_minutes=120).update(daily_minutes=60)


def new_default_to_old(apps, schema_editor):
    """Reverse: rows on 60 go back to 120 (best-effort undo)."""
    PlanSettings = apps.get_model("profiles", "PlanSettings")
    PlanSettings.objects.filter(daily_minutes=60).update(daily_minutes=120)


class Migration(migrations.Migration):

    dependencies = [
        ("profiles", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="plansettings",
            name="daily_minutes",
            field=models.IntegerField(default=60),
        ),
        migrations.AddField(
            model_name="plansettings",
            name="daily_minutes_explicit",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(old_default_to_new, new_default_to_old),
    ]
