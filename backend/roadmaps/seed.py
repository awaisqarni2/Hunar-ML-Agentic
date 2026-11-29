"""Seed the stored standard roadmaps (idempotent).

What it does: make sure one StandardRoadmap row exists for every
vendored roadmap.sh snapshot (13 keys) — the 9 curated-template
keys seeded from TEMPLATES, the rest from the snapshot files.
Rows that already exist are left alone, so running it twice (or
after an admin edited a row) never duplicates or overwrites.

Why this module exists: migration 0007 seeds the same rows on
`migrate`, and a fresh database gets them that way. But
pytest-django creates the test database inside the first
`transaction=True` test's transaction, so the rows the migration
seeded are rolled back with that first test — later tests see an
empty table. Tests that need the stored rows re-seed them through
here, inside their own transaction, where the rows stay visible.
(The migration keeps its OWN copy of the seeding logic, because
migrations must stay self-contained; this module just calls it.)
"""
import importlib


def seed_standard_roadmaps():
    """Create any missing vendored StandardRoadmap rows.

    Receives: nothing. Returns: nothing. Never raises for a
    missing knowledge folder — the migration's seed function
    already guards that — but a real database error does raise,
    so a test fails loudly instead of silently testing an empty
    library.
    """
    migration = importlib.import_module(
        "roadmaps.migrations.0007_standardroadmap")
    from django.apps import apps

    migration._seed_standard_roadmaps(apps, None)
