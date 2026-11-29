"""Add Roadmap.description (exactly 3 lines) + backfill old rows.

What it does: adds the description TextField, then fills it for
every roadmap that has none yet. The backfill uses the same 3-line
shape build_description() writes for new builds (line 1: what + how
long; line 2: the ground it covers, from its milestone titles;
line 3: style + practice) — but from the stored row alone, so it
needs no LLM and no vendored file. New builds always write their
own description at build time; this migration only covers rows
that were built before the field existed.
"""
from django.db import migrations, models

_STYLE_LABELS = {"detailed": "Detailed", "80_20": "80/20 rule",
                 "custom": "Custom"}


def _backfill_description(apps, schema_editor):
    """Fill a 3-line description on every roadmap that lacks one."""
    Roadmap = apps.get_model("roadmaps", "Roadmap")
    Milestone = apps.get_model("roadmaps", "Milestone")
    for roadmap in Roadmap.objects.all():
        if (roadmap.description or "").strip():
            continue
        goal = (roadmap.title or "").replace(" Roadmap", "").strip() \
            or "your goal"
        style_label = _STYLE_LABELS.get(roadmap.style or "", "Detailed")
        line1 = (f"Learn {goal} in {roadmap.total_days} days, step "
                 "by step, from the basics to job-ready skills.")
        names = list(Milestone.objects.filter(roadmap=roadmap)
                     .order_by("order", "id")
                     .values_list("title", flat=True)[:4])
        if names:
            line2 = "Covers " + ", ".join(names) + "."
        else:
            line2 = f"Covers the {goal} path, in learning order."
        line3 = (f"Built in the {style_label} style, with hands-on "
                 "practice for every topic.")
        roadmap.description = "\n".join([line1, line2, line3])
        roadmap.save(update_fields=["description"])


def _no_backfill(apps, schema_editor):
    """Reverse migration: nothing to undo (descriptions stay)."""


class Migration(migrations.Migration):

    dependencies = [
        ("roadmaps", "0005_roadmap_build_mode"),
    ]

    operations = [
        migrations.AddField(
            model_name="roadmap",
            name="description",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.RunPython(_backfill_description, _no_backfill),
    ]
