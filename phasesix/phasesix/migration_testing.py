from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag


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
        self.old_apps = executor.loader.project_state(self.migrate_to).apps
