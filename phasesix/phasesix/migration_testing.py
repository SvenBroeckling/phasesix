from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

# NOT NULL columns of older schemas that the current models no longer have. Tests
# that create rows with the current models on an older schema would leave them
# empty, so they get a database default while the schema is migrated back.
REMOVED_COLUMN_DEFAULTS = (
    ("campaigns_campaign", "foundry_token", "gen_random_uuid()"),
    ("plots_plot", "export_version", "1"),
    ("table_table", "cloth_mode", "'cover'"),
    *(
        ("plots_plotelement", f"{section}_visibility", "'G'")
        for section in (
            "player_summary",
            "gm_notes",
            "npc",
            "foes",
            "handouts",
            "locations",
        )
    ),
)

# Columns of the current models that older schemas do not have yet. They are
# added while the schema is migrated back, so the current models can read and
# write rows, and dropped again before the latest migrations run.
ADDED_COLUMNS = (
    *(
        (table, "is_visible", "boolean NOT NULL DEFAULT false")
        for table in (
            "plots_plotelement",
            "plots_plotelement_npc",
            "plots_plotelement_foes",
            "plots_plotelement_handouts",
            "plots_plotelement_locations",
        )
    ),
    ("campaigns_campaign", "visibility", "varchar(20) NOT NULL DEFAULT 'public'"),
    ("campaigns_campaign", "getting_started_hidden", "boolean NOT NULL DEFAULT false"),
    ("campaigns_campaign", "world_id", "integer NULL"),
    ("worlds_world", "is_core", "boolean NOT NULL DEFAULT false"),
    *(
        (table, column, "bigint NULL")
        for column in ("homebrew_plot_id", "copied_from_id")
        for table in (
            "armory_item",
            "armory_riotgear",
            "armory_weapon",
            "body_modifications_bodymodification",
            "horror_quirk",
            "magic_basespell",
            "pantheon_entity",
            "pantheon_priestaction",
            "potions_recipe",
            "rulebook_book",
            "rulebook_chapter",
            "rules_foe",
            "rules_foeaction",
            "rules_lineage",
            "rules_template",
            "vehicles_mountpoint",
            "vehicles_vehicle",
            "vehicles_vehiclemachinery",
            "vehicles_vehicletype",
            "worlds_language",
        )
    ),
)


def _columns(cursor, table):
    return {
        col.name
        for col in connection.introspection.get_table_description(cursor, table)
    }


def _default_removed_columns():
    with connection.cursor() as cursor:
        for table, column, default in REMOVED_COLUMN_DEFAULTS:
            if column in _columns(cursor, table):
                cursor.execute(
                    f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET DEFAULT {default}'
                )


def _add_missing_columns():
    """Add the ``ADDED_COLUMNS`` the schema lacks; returns what was added."""
    added = []
    with connection.cursor() as cursor:
        for table, column, definition in ADDED_COLUMNS:
            if column not in _columns(cursor, table):
                cursor.execute(
                    f'ALTER TABLE "{table}" ADD COLUMN "{column}" {definition}'
                )
                added.append((table, column))
    return added


def _drop_columns(columns):
    with connection.cursor() as cursor:
        for table, column in columns:
            cursor.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')


@tag("slow")
class MigratedBackTestCase(TransactionTestCase):
    """Run a test against the schema of older migrations.

    ``setUp`` migrates the database back to ``migrate_to`` and exposes the
    historical models of that state as ``self.old_apps``; the database goes
    back to the latest migrations afterwards.
    """

    migrate_to = []
    # Add the ``ADDED_COLUMNS`` while migrated back; a test that migrates
    # forward itself turns this off.
    add_missing_columns = True

    def setUp(self):
        super().setUp()
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(self.migrate_to)
        _default_removed_columns()
        if self.add_missing_columns:
            # Cleanups run last in, first out: these go before migrating forward.
            self.addCleanup(_drop_columns, _add_missing_columns())
        self.old_apps = executor.loader.project_state(self.migrate_to).apps
