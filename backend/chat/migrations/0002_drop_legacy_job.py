"""Drop the deleted Job model's leftovers (23 Nov 2026).

What it does: on a database that still has the old jobs tables
(the live dev database, or the user's laptop database), drop the
jobs_job table and the chat_message.job_id column the deleted Job
model used to own. On a fresh database neither exists, so this
does nothing.

Why raw introspection instead of RemoveField / a dependency on
jobs: the jobs app is deleted, so no migration may depend on it,
and the edited 0001_initial no longer has the job field in its
state — a RemoveField would fail on a fresh database. Checking
the real tables first keeps both cases working.
"""
from django.db import migrations


def _drop_job_leftovers(apps, schema_editor):
    """Drop jobs_job + chat_message.job_id when they exist."""
    connection = schema_editor.connection
    tables = set(connection.introspection.table_names())
    with connection.cursor() as cursor:
        if "chat_message" in tables:
            columns = [c.name for c in
                       connection.introspection.get_table_description(
                           cursor, "chat_message")]
            if "job_id" in columns:
                # SQLite cannot drop a column that still has an
                # index on it ("error in index ... after drop
                # column"), so drop any index covering job_id
                # first, then the column itself.
                for name, details in connection.introspection.get_constraints(
                        cursor, "chat_message").items():
                    if details.get("index") and "job_id" in (
                            details.get("columns") or []):
                        cursor.execute(f'DROP INDEX "{name}"')
                cursor.execute('ALTER TABLE chat_message DROP COLUMN "job_id"')
        if "jobs_job" in tables:
            cursor.execute("DROP TABLE jobs_job")


def _no_reverse(apps, schema_editor):
    """Reverse: nothing to undo (the Job model is gone for good)."""


class Migration(migrations.Migration):

    dependencies = [
        ("chat", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(_drop_job_leftovers, _no_reverse),
    ]
