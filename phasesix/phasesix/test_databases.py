"""Test databases cloned from a migrated template.

Applying all migrations takes minutes, so the runner does it once per set of
migration files: it migrates a template database, empties it and clones every
test database from it. A test database is reused as long as it was cloned
from the current template and the run that used it last ended cleanly.

The template keeps the rows that ``post_migrate`` creates (content types and
permissions) and nothing else, so tests never see rows from data migrations.
A ``TransactionTestCase`` flush empties the same tables: afterwards a database
is as clean as the template, and no ``post_migrate`` has to run again.
"""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from django.apps import apps
from django.core.management.color import no_style
from django.db import connections
from django.test import TransactionTestCase
from psycopg import sql

TEMPLATE_PREFIX = "phasesix_test_template_"
# What post_migrate creates; a flush keeps it, so it never has to run again.
KEPT_TABLES = frozenset({"django_migrations", "django_content_type", "auth_permission"})
# Templates no run has used for this long are dropped.
TEMPLATE_MAX_AGE_DAYS = 7

_flushed_tables = {}


def migrations_fingerprint():
    """A hash of every installed app's migration files."""
    digest = hashlib.sha1()
    for app_config in sorted(apps.get_app_configs(), key=lambda c: c.label):
        for path in sorted(Path(app_config.path, "migrations").glob("**/*.py")):
            digest.update(str(path.relative_to(app_config.path)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def flush(connection):
    """Empty every table except those ``post_migrate`` fills."""
    if connection.alias not in _flushed_tables:
        _flushed_tables[connection.alias] = [
            table
            for table in connection.introspection.django_table_names(
                only_existing=True, include_views=False
            )
            if table not in KEPT_TABLES
        ]
    # Cascade: the tables ``worlds.0055`` left without a model refer to the wiki pages.
    statements = connection.ops.sql_flush(
        no_style(), _flushed_tables[connection.alias], allow_cascade=True
    )
    connection.ops.execute_sql_flush(statements)


_django_fixture_teardown = TransactionTestCase._fixture_teardown


def _fixture_teardown(self):
    # available_apps and serialized_rollback need Django's own flush.
    if self.available_apps is not None or self.serialized_rollback:
        return _django_fixture_teardown(self)
    for alias in self._databases_names(include_mirrors=False):
        flush(connections[alias])


def patch_transaction_test_case():
    """Flush ``TransactionTestCase`` databases without re-running post_migrate.

    Django's flush empties the content types and permissions too and has every
    app recreate them, which took half a second per test.
    """
    TransactionTestCase._fixture_teardown = _fixture_teardown


class TestDatabases:
    """The template and the test databases of one connection."""

    def __init__(self, connection, log):
        self.connection = connection
        self.log = log
        self.fingerprint = migrations_fingerprint()
        self.template = TEMPLATE_PREFIX + self.fingerprint
        self.test_name = connection.creation._get_test_db_name()

    def names(self, parallel):
        clones = [f"{self.test_name}_{index}" for index in range(1, parallel + 1)]
        return [self.test_name] + (clones if parallel > 1 else [])

    def _admin(self):
        params = self.connection.get_connection_params()
        params["dbname"] = "postgres"
        params.pop("cursor_factory", None)
        params.pop("context", None)
        return psycopg.connect(**params, autocommit=True)

    @staticmethod
    def _comments(admin, names):
        rows = admin.execute(
            "SELECT datname, shobj_description(oid, 'pg_database') "
            "FROM pg_database WHERE datname = ANY(%s)",
            [list(names)],
        ).fetchall()
        return dict(rows)

    @staticmethod
    def _comment(admin, name, text):
        admin.execute(
            f"COMMENT ON DATABASE {sql.Identifier(name).as_string(admin)} "
            f"IS {sql.Literal(text).as_string(admin)}"
        )

    def _state(self, status):
        return f"{self.fingerprint} {status}"

    def prepare(self, parallel, verbosity):
        """Make sure the template and the run's databases exist and are clean."""
        with self._admin() as admin:
            if self.template not in self._comments(admin, [self.template]):
                self._build_template(admin, verbosity)
            self._comment(admin, self.template, self._today(admin))
            names = self.names(parallel)
            comments = self._comments(admin, names)
            stale = [n for n in names if comments.get(n) != self._state("clean")]
            if stale:
                self.log(
                    f"Cloning {len(stale)} test database(s) from {self.template}..."
                )
                with ThreadPoolExecutor(max_workers=len(stale)) as pool:
                    list(pool.map(lambda n: self._clone(n, n in comments), stale))
            for name in names:
                self._comment(admin, name, self._state("in use"))

    def finish(self, parallel):
        """Mark the run's databases clean: the next run may reuse them."""
        with self._admin() as admin:
            for name in self.names(parallel):
                self._comment(admin, name, self._state("clean"))

    def _clone(self, name, exists):
        quoted = f'"{name}"'
        with self._admin() as admin:
            if exists:
                admin.execute(f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)")
            admin.execute(f'CREATE DATABASE {quoted} TEMPLATE "{self.template}"')

    @staticmethod
    def _today(admin):
        return admin.execute("SELECT current_date::text").fetchone()[0]

    def _build_template(self, admin, verbosity):
        """Migrate a new database, empty it and rename it to the template."""
        build = f"{self.template}_build"
        self.log(f"Migrating the test database template {self.template}...")
        settings_dict = self.connection.settings_dict
        name, test_settings = settings_dict["NAME"], dict(settings_dict["TEST"])
        settings_dict["TEST"]["NAME"] = build
        try:
            self.connection.creation.create_test_db(
                verbosity=max(verbosity - 1, 0),
                autoclobber=True,
                serialize=False,
                keepdb=False,
            )
            flush(self.connection)
            _flushed_tables.pop(self.connection.alias, None)
        finally:
            self.connection.close()
            from django.conf import settings

            settings_dict["NAME"] = name
            settings_dict["TEST"] = test_settings
            settings.DATABASES[self.connection.alias]["NAME"] = name
        admin.execute(f'ALTER DATABASE "{build}" RENAME TO "{self.template}"')
        self._drop_unused_templates(admin)

    def _drop_unused_templates(self, admin):
        rows = admin.execute(
            "SELECT datname, shobj_description(oid, 'pg_database') FROM pg_database "
            "WHERE datname LIKE %s AND datname <> %s",
            [TEMPLATE_PREFIX + "%", self.template],
        ).fetchall()
        today = self._today(admin)
        for name, last_used in rows:
            age = admin.execute(
                "SELECT %s::date - %s::date", [today, last_used or "1970-01-01"]
            ).fetchone()[0]
            if age > TEMPLATE_MAX_AGE_DAYS:
                self.log(f"Dropping the unused test database template {name}...")
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
