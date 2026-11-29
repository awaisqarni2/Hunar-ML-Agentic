"""Delete the vendored StandardRoadmap rows, on demand.

Why this exists: migration 0010 deletes every StandardRoadmap row
with source="vendored" (the 13 rows migration 0007 seeded from the
curated templates + vendored snapshots). This command does the
same deletion by hand, for any environment where the migration
already ran but the rows came back (a re-seed, a restored backup)
— run: python manage.py delete_vendored_roadmaps.

What it deletes: ONLY rows with source="vendored". Agent-built
rows (source="agent") and uploaded rows (source="uploaded") are
kept — they are admin work, never deleted. User roadmaps (the
Roadmap table) are never touched. The vendored JSON files in
backend/knowledge/roadmaps/ are never touched either: standard
builds for the four vendored-only roles still read them straight
from the files. Re-running deletes nothing new (idempotent).
"""
from django.core.management.base import BaseCommand


def delete_vendored_standard_roadmaps(model):
    """Delete every vendored StandardRoadmap row.

    Receives: the StandardRoadmap model class — the live model
    for this command, the historical model for migration 0010
    (a migration must never import the live models file, so the
    model is passed in instead). Returns: (count, [keys]) — how
    many rows were deleted, and their keys in order. Never
    raises for an empty set: zero rows is a clean no-op.
    """
    keys = list(model.objects.filter(source="vendored")
                .order_by("key").values_list("key", flat=True))
    deleted, _ = model.objects.filter(source="vendored").delete()
    return deleted, keys


class Command(BaseCommand):
    """python manage.py delete_vendored_roadmaps."""
    help = ("Delete StandardRoadmap rows seeded from the vendored "
            "snapshots (source='vendored'). Agent-built and "
            "uploaded rows are kept.")

    def handle(self, *args, **options):
        from roadmaps.models import StandardRoadmap

        count, keys = delete_vendored_standard_roadmaps(
            StandardRoadmap)
        self.stdout.write(
            f"Deleted {count} vendored StandardRoadmap row(s): "
            f"{', '.join(keys) if keys else 'none'}.")
