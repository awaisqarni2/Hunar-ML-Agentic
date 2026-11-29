# Migration 0010 (Nov 2026): delete the old stored roadmaps.
#
# What it deletes: EVERY StandardRoadmap row with source="vendored"
# — all 13 rows migration 0007 seeded in a fresh install (the 9
# seeded from the curated TEMPLATES, and the 4 built from the
# snapshots themselves: full_stack, android, qa, technical_writer).
# Why deleting all 13 loses no content: the 9 template-seeded rows
# are exact duplicates of the hardcoded TEMPLATES in
# agents/roadmap_engine.py, so all_templates() falls back to the
# template for those 9 keys; the 4 snapshot-built rows are replaced
# by reading the vendored snapshot files straight (build_roadmap's
# standard branch falls back to them).
#
# What it KEEPS: rows with source="agent" (built by the agent, e.g.
# via admin "build with agent") and source="uploaded" (admin
# uploads) — admin work is never deleted. The Roadmap table (user
# roadmaps, e.g. Ayesha's AI Engineer roadmap) is never touched,
# and the JSON snapshot files in backend/knowledge/roadmaps/ stay.
#
# Consequence to know about: the 4 vendored-only keys (android,
# full_stack, qa, technical_writer) leave the standard library
# (standard_library() reads all_templates() only) — standard builds
# for those goals now come from the snapshot files instead.
#
# Idempotent: re-running deletes nothing new (the filter simply
# matches zero rows). The count + keys are printed, so the
# Codespace start log shows what the migration did.
#
# Reverse: a no-op. Deleted rows cannot be restored from this
# migration — but a fresh install re-seeds them via migration
# 0007, so rolling back to before 0010 and re-running 0007 would
# bring them back; this migration itself restores nothing.
from django.db import migrations


def delete_vendored_rows(apps, schema_editor):
    """Forward: delete every vendored StandardRoadmap row."""
    # The shared helper lives in the management command module
    # (one copy of the filter, used by both) — the model itself
    # comes from apps.get_model, never from a live import.
    from roadmaps.management.commands.delete_vendored_roadmaps \
        import delete_vendored_standard_roadmaps

    StandardRoadmap = apps.get_model("roadmaps", "StandardRoadmap")
    count, keys = delete_vendored_standard_roadmaps(StandardRoadmap)
    print(f"Migration 0010: deleted {count} vendored "
          f"StandardRoadmap row(s): "
          f"{', '.join(keys) if keys else 'none'}.")


def _noop_reverse(apps, schema_editor):
    """Reverse: a no-op (see the header comment)."""
    return None


class Migration(migrations.Migration):

    dependencies = [
        ('roadmaps', '0009_roadmap_updated_at_roadmapgeneration'),
    ]

    operations = [
        migrations.RunPython(delete_vendored_rows, _noop_reverse),
    ]
