"""Copy SystemSetting rows out of the deleted billing app (23 Nov 2026).

What it does: on a database that still has the old billing tables
(the live dev database, or the user's laptop database), copy every
billing_systemsetting row into the new admin_dashboard_systemsetting
table, then drop the two old billing tables (billing_systemsetting
and billing_subscription — the Subscription model is deleted, so
its table is dead weight). On a fresh database the old tables do
not exist, so this does nothing.

Why raw SQL + introspection instead of a migration dependency on
billing: the billing app is deleted, so no migration may depend on
it — the copy must find the old table itself, or skip quietly.
"""
from django.db import migrations


def _copy_settings(apps, schema_editor):
    """Copy old billing settings rows, then drop the old tables."""
    connection = schema_editor.connection
    tables = set(connection.introspection.table_names())
    if "billing_systemsetting" in tables:
        # Plain SQL copy: the old table has the same columns
        # (id, key, value) as the new one, so INSERT ... SELECT
        # moves every row in one step. A key that already exists
        # in the new table is left alone (the new value wins).
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT OR IGNORE INTO admin_dashboard_systemsetting "
                "(id, key, value) "
                "SELECT id, key, value FROM billing_systemsetting"
                if connection.vendor == "sqlite" else
                "INSERT INTO admin_dashboard_systemsetting "
                "(id, key, value) "
                "SELECT id, key, value FROM billing_systemsetting "
                "ON CONFLICT (key) DO NOTHING"
            )
        with connection.cursor() as cursor:
            cursor.execute("DROP TABLE billing_systemsetting")
    if "billing_subscription" in tables:
        with connection.cursor() as cursor:
            cursor.execute("DROP TABLE billing_subscription")


def _uncopy_settings(apps, schema_editor):
    """Reverse: nothing to undo (the old tables are gone for good)."""


class Migration(migrations.Migration):

    dependencies = [
        ("admin_dashboard", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(_copy_settings, _uncopy_settings),
    ]
