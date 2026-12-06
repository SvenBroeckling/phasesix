"""The rehearsal's checks for the Taflor switch (``apps.table_links.rehearsal``).

    manage.py table_rehearsal schema OUT.json [--db-name NAME]
    manage.py table_rehearsal schema-diff EXPECTED.json ACTUAL.json
    manage.py table_rehearsal snapshot OUT.json [--tables 1,3,5] [--no-masters]
    manage.py table_rehearsal compare BEFORE.json AFTER.json

``schema`` writes the schema of the ``table_*`` tables of this database, or of
another database on the same server (``--db-name``, e.g. a scratch database that
Taflor's ``0001_taflor_initial`` migrated). ``schema-diff`` compares two of them.
``snapshot`` writes the protected tables (1, 3, 5 and every master plot's table)
object by object and every table's counts; take one before pass 1 and one after
the switch. ``compare`` names every difference, after replaying the data
migrations of the ``table`` app that ran in between on the "before" side. Both
diffs exit with status 1 when they find a difference.
"""

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.loader import MigrationLoader

from apps.table_links import rehearsal


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write(path, value):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=1, sort_keys=True, default=str)


class Command(BaseCommand):
    help = "Schema diff and table snapshots for the Taflor switch's rehearsal."

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="command", required=True)
        schema = commands.add_parser("schema")
        schema.add_argument("out")
        schema.add_argument("--db-name", help="Another database on the same server.")
        diff = commands.add_parser("schema-diff")
        diff.add_argument("expected")
        diff.add_argument("actual")
        snapshot = commands.add_parser("snapshot")
        snapshot.add_argument("out")
        snapshot.add_argument(
            "--tables",
            default=",".join(map(str, rehearsal.PROTECTED_TABLES)),
            help="Table ids compared object by object besides the master tables.",
        )
        snapshot.add_argument("--no-masters", action="store_true")
        compare = commands.add_parser("compare")
        compare.add_argument("before")
        compare.add_argument("after")

    def handle(self, *args, command, **options):
        getattr(self, command.replace("-", "_"))(**options)

    def schema(self, out, db_name=None, **options):
        if db_name:
            other = connection.copy()
            other.settings_dict = {**connection.settings_dict, "NAME": db_name}
            try:
                result = rehearsal.schema(other)
            finally:
                other.close()
        else:
            result = rehearsal.schema(connection)
        _write(out, result)
        self.stdout.write(f"{len(result)} tables written to {out}.")

    def schema_diff(self, expected, actual, **options):
        self._report(rehearsal.schema_differences(_read(expected), _read(actual)))

    def snapshot(self, out, tables, no_masters, **options):
        try:
            ids = [int(pk) for pk in tables.split(",") if pk.strip()]
        except ValueError as error:
            raise CommandError("--tables takes table ids like 1,3,5.") from error
        result = rehearsal.snapshot(connection, ids, masters=not no_masters)
        _write(out, result)
        objects = sum(len(t["objects"]) for t in result["protected"].values())
        self.stdout.write(
            f"{len(result['protected'])} protected tables ({objects} objects) and"
            f" counts of {len(result['counts'])} tables written to {out}."
        )

    def compare(self, before, after, **options):
        before, after = _read(before), _read(after)
        loader = MigrationLoader(connection, ignore_no_migrations=True)
        migrations = rehearsal.migrations_between(loader, before, after)
        if migrations:
            names = ", ".join(m.name for m in migrations)
            self.stdout.write(f"Replayed on the before side: {names}")
        self._report(rehearsal.compare(before, after, migrations))

    def _report(self, lines):
        for line in lines:
            self.stdout.write(line)
        if lines:
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS("No differences."))
