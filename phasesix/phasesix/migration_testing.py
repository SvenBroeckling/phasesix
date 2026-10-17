from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

# NOT NULL columns of older schemas that the current models no longer have. Tests
# that create rows with the current models on an older schema would leave them
# empty, so they get a database default while the schema is migrated back.
REMOVED_COLUMN_DEFAULTS = (
    ("campaigns_campaign", "foundry_token", "gen_random_uuid()"),
    ("plots_plot", "export_version", "1"),
)


def _default_removed_columns():
    with connection.cursor() as cursor:
        for table, column, default in REMOVED_COLUMN_DEFAULTS:
            columns = {
                col.name
                for col in connection.introspection.get_table_description(cursor, table)
            }
            if column in columns:
                cursor.execute(
                    f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET DEFAULT {default}'
                )


@tag("slow")
class MigratedBackTestCase(TransactionTestCase):
    """Run a test against the schema of older migrations.

    ``setUp`` migrates the database back to ``migrate_to`` and exposes the
    historical models of that state as ``self.old_apps``; the database goes
    back to the latest migrations afterwards.
    """

    migrate_to = []

    def setUp(self):
        super().setUp()
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(self.migrate_to)
        _default_removed_columns()
        self.old_apps = executor.loader.project_state(self.migrate_to).apps
