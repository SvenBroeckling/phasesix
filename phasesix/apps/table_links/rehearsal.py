"""The rehearsal's checks for the Taflor switch (SPEC §14.3 runbook).

Everything reads the database with raw SQL, so the same code runs on the schema
before pass 1 (``apps.table`` up to 0034), after pass 1 and after the switch
(Taflor's ``table`` app): it never imports the table app's models or
``taflor_server``.

- ``schema(connection)``: the schema of the ``table_*`` tables (columns, constraints
  and indexes by name), for the diff against Taflor's ``0001_taflor_initial``.
- ``snapshot(connection)``: the protected tables object by object (positions,
  data, links, media files), all tables by counts.
- ``compare(before, after)``: what changed. The "before" side first goes through
  the data migrations of the ``table`` app that ran in between (Taflor's renames
  of kinds and ids), so a difference is a real change.
"""

import copy
import hashlib
import json
from types import SimpleNamespace

from django.core.files.storage import default_storage
from django.db.migrations.operations import RunPython

#: Kept out of the schema diff: ours, not Taflor's (``table_links``,
#: ``PropExtension``'s table).
OWN_TABLES = ("table_tableprop_extensions",)
OWN_PREFIX = "table_links_"
#: Pass 1 strips them (P1-j); the comparison ignores them.
STRAY_KEYS = ("salzSource", "t1")
#: Pass 1's own migrations, which the comparison never replays.
PASS1_MIGRATIONS = (
    "0035_pass1_expand",
    "0036_pass1_backfill",
    "0037_pass1_contract",
    "0038_pass1_userprefs",
)
#: The tables that must come through object by object besides the master
#: tables (plan-migration.md, "Must survive").
PROTECTED_TABLES = (1, 3, 5)
#: The old foreign keys of ``table_tableobject``, and ``ObjectLink``'s fields until
#: table_links 0004 (then the last two).
LINK_FIELDS = (
    "character",
    "foe",
    "character_foe",
    "character_vehicle",
    "handout",
    "location",
)
SOURCE_FIELDS = LINK_FIELDS[:4]
#: ``ObjectLink`` field -> the ``source["kind"]`` of its tokens.
SOURCE_KIND_NAMES = {
    "character": "character",
    "foe": "foe",
    "character_foe": "pet",
    "character_vehicle": "vehicle",
}
OBJECT_COLUMNS = (
    "kind",
    "name",
    "x",
    "y",
    "width",
    "height",
    "rotation",
    "z",
    "layer",
    "hidden",
    "locked",
    "file",
    "fogged",
    "created_by_id",
)
TABLE_COLUMNS = ("name", "background_color", "cloth_image", "settings", "start_view")


def _rows(cursor, sql, params=()):
    cursor.execute(sql, params)
    names = [column.name for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def _json(value):
    """A jsonb value: Django's PostgreSQL backend hands raw cursors the text."""
    return json.loads(value) if isinstance(value, str) else value


def _is_table_table(name):
    return (
        name.startswith("table_")
        and not name.startswith(OWN_PREFIX)
        and name not in OWN_TABLES
    )


# -- schema ------------------------------------------------------------------


def schema(connection):
    """``{table: {"columns", "constraints", "indexes"}}`` of the ``table_*``
    tables, ours left out. NOT NULL constraints (``contype = 'n'``, listed
    since PostgreSQL 18) are in the columns, not the constraints, so two
    servers of different versions compare equal."""
    with connection.cursor() as cursor:
        tables = [
            row["relname"]
            for row in _rows(
                cursor,
                "SELECT c.relname FROM pg_class c WHERE c.relkind IN ('r', 'p')"
                " AND pg_table_is_visible(c.oid) AND c.relname LIKE 'table\\_%%'",
            )
            if _is_table_table(row["relname"])
        ]
        result = {}
        for table in sorted(tables):
            columns = {
                row["attname"]: {
                    "type": row["type"],
                    "null": row["null"],
                    "default": row["default"],
                    "identity": row["identity"],
                }
                for row in _rows(
                    cursor,
                    "SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS type,"
                    " NOT a.attnotnull AS null, pg_get_expr(d.adbin, d.adrelid)"
                    " AS default, a.attidentity AS identity"
                    " FROM pg_attribute a LEFT JOIN pg_attrdef d"
                    " ON d.adrelid = a.attrelid AND d.adnum = a.attnum"
                    " WHERE a.attrelid = %s::regclass AND a.attnum > 0"
                    " AND NOT a.attisdropped",
                    [table],
                )
            }
            constraints = {
                row["conname"]: row["definition"]
                for row in _rows(
                    cursor,
                    "SELECT conname, pg_get_constraintdef(oid) AS definition"
                    " FROM pg_constraint WHERE conrelid = %s::regclass"
                    " AND contype <> 'n'",
                    [table],
                )
            }
            indexes = {
                row["indexname"]: row["indexdef"].replace(" public.", " ")
                for row in _rows(
                    cursor,
                    "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = %s",
                    [table],
                )
            }
            result[table] = {
                "columns": columns,
                "constraints": constraints,
                "indexes": indexes,
            }
    return result


PARTS = (("columns", "column"), ("constraints", "constraint"), ("indexes", "index"))


def schema_differences(expected, actual):
    """Lines naming every table, column, constraint and index that differs."""
    lines = []
    for table in sorted(set(expected) | set(actual)):
        if table not in actual:
            lines.append(f"{table}: missing")
            continue
        if table not in expected:
            lines.append(f"{table}: not expected")
            continue
        for part, label in PARTS:
            want, have = expected[table][part], actual[table][part]
            for name in sorted(set(want) | set(have)):
                if name not in have:
                    lines.append(f"{table} {label} {name}: missing")
                elif name not in want:
                    lines.append(f"{table} {label} {name}: not expected")
                elif want[name] != have[name]:
                    lines.append(
                        f"{table} {label} {name}: {have[name]!r},"
                        f" expected {want[name]!r}"
                    )
    return lines


# -- snapshot ----------------------------------------------------------------


def _has_column(cursor, table, column):
    cursor.execute(
        "SELECT 1 FROM information_schema.columns"
        " WHERE table_name = %s AND column_name = %s",
        [table, column],
    )
    return cursor.fetchone() is not None


def _has_table(cursor, table):
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [table])
    return cursor.fetchone()[0]


def _file(name):
    """``{"name", "exists"}`` of a stored file, or None for none."""
    if not name:
        return None
    return {"name": name, "exists": default_storage.exists(name)}


def _clean_data(data):
    data = dict(_json(data) or {})
    for key in STRAY_KEYS:
        data.pop(key, None)
    return data


def snapshot(connection, tables=PROTECTED_TABLES, masters=True):
    """The rehearsal's picture of the tables, before pass 1 or after the switch.

    ``protected``: ``tables`` and (``masters``) every master plot's table, each
    with its fields, scope and objects (``OBJECT_COLUMNS``, ``data`` without
    ``STRAY_KEYS``, link target, ``source``, controllers, fog hash, files and
    whether they exist). ``counts``: every table's objects, linked objects
    (any old foreign key, or an ``ObjectLink``) and objects with a source.
    ``migrations``: what the ``table`` app had applied.
    """
    with connection.cursor() as cursor:
        old = _has_column(cursor, "table_table", "campaign_id")
        if old:
            scope_sql = (
                "SELECT t.id, t.campaign_id, t.plot_id FROM table_table t ORDER BY t.id"
            )
        else:
            scope_sql = (
                "SELECT t.id, l.campaign_id, l.plot_id FROM table_table t"
                " LEFT JOIN table_links_gamelink l ON l.game_id = t.game_id"
                " ORDER BY t.id"
            )
        scopes = {
            row["id"]: (
                ("campaign", row["campaign_id"])
                if row["campaign_id"]
                else ("plot", row["plot_id"])
                if row["plot_id"]
                else None
            )
            for row in _rows(cursor, scope_sql)
        }
        master_plots = {
            row["id"]
            for row in _rows(
                cursor,
                "SELECT id FROM plots_plot"
                " WHERE campaign_id IS NULL AND cloned_from_id IS NULL",
            )
        }
        chosen = {pk for pk in tables if pk in scopes}
        if masters:
            chosen |= {
                pk
                for pk, scope in scopes.items()
                if scope and scope[0] == "plot" and scope[1] in master_plots
            }

        links = _links(cursor, old)
        sources = {}
        if not old:
            sources = {
                str(row["id"]): _json(row["source"])
                for row in _rows(
                    cursor,
                    "SELECT id, source FROM table_tableobject WHERE source IS NOT NULL",
                )
            }
            # Since table_links 0004 a token's source is its only link: an object
            # without a link row counts as linked to its source's record.
            fields = {kind: field for field, kind in SOURCE_KIND_NAMES.items()}
            for object_id, source in sources.items():
                field = fields.get((source or {}).get("kind"))
                if field and object_id not in links and str(source["id"]).isdigit():
                    links[object_id] = (field, int(source["id"]))
        counts = {
            str(row["table_id"]): {"objects": row["objects"]}
            for row in _rows(
                cursor,
                "SELECT table_id, count(*) AS objects FROM table_tableobject"
                " GROUP BY table_id",
            )
        }
        for pk in scopes:
            counts.setdefault(str(pk), {"objects": 0})
        object_tables = {
            str(row["id"]): str(row["table_id"])
            for row in _rows(cursor, "SELECT id, table_id FROM table_tableobject")
        }
        for count in counts.values():
            count.update(linked=0, sourced=0)
        for object_id, target in links.items():
            count = counts[object_tables[object_id]]
            count["linked"] += 1
            if target[0] in SOURCE_FIELDS:
                count["sourced"] += 1

        protected = {}
        for pk in sorted(chosen):
            table = _rows(
                cursor,
                f"SELECT {', '.join(TABLE_COLUMNS)} FROM table_table WHERE id = %s",
                [pk],
            )[0]
            table["settings"] = _json(table["settings"])
            table["start_view"] = _json(table["start_view"])
            table["cloth_image"] = _file(table["cloth_image"])
            table["scope"] = list(scopes[pk]) if scopes[pk] else None
            table["objects"] = _objects(cursor, pk, links, sources)
            protected[str(pk)] = table

        applied = sorted(
            row["name"]
            for row in _rows(
                cursor, "SELECT name FROM django_migrations WHERE app = 'table'"
            )
        )
    return {
        "schema": "old" if old else "new",
        "migrations": applied,
        "counts": counts,
        "protected": protected,
    }


def _links(cursor, old):
    """``{object id: (field, target id)}`` from the old foreign keys or ``ObjectLink``."""
    if old:
        columns = [
            field
            for field in LINK_FIELDS
            if _has_column(cursor, "table_tableobject", f"{field}_id")
        ]
        sql = (
            f"SELECT id, {', '.join(f'{f}_id' for f in columns)} FROM table_tableobject"
        )
    else:
        if not _has_table(cursor, "table_links_objectlink"):
            return {}
        # Since table_links 0004 only the plot items' columns are left.
        columns = [
            field
            for field in LINK_FIELDS
            if _has_column(cursor, "table_links_objectlink", f"{field}_id")
        ]
        sql = (
            "SELECT table_object_id AS id,"
            f" {', '.join(f'{f}_id' for f in columns)} FROM table_links_objectlink"
        )
    links = {}
    for row in _rows(cursor, sql):
        targets = [(f, row[f"{f}_id"]) for f in columns if row[f"{f}_id"] is not None]
        if targets:
            # Pass 1 refuses an object with two; show the first, the counts catch it.
            links[str(row["id"])] = targets[0]
    return links


def _objects(cursor, table_id, links, sources):
    rows = _rows(
        cursor,
        f"SELECT id, {', '.join(OBJECT_COLUMNS)}, data, fog_explored"
        " FROM table_tableobject WHERE table_id = %s ORDER BY id",
        [table_id],
    )
    controllers = {}
    for row in _rows(
        cursor,
        "SELECT c.tableobject_id, c.user_id FROM table_tableobject_controlled_by c"
        " JOIN table_tableobject o ON o.id = c.tableobject_id WHERE o.table_id = %s",
        [table_id],
    ):
        controllers.setdefault(str(row["tableobject_id"]), []).append(row["user_id"])
    objects = {}
    for row in rows:
        object_id = str(row.pop("id"))
        fog = bytes(row.pop("fog_explored") or b"")
        row["data"] = _clean_data(row["data"])
        row["file"] = _file(row["file"])
        row["fog_explored"] = hashlib.sha256(fog).hexdigest() if fog else None
        row["controlled_by"] = sorted(controllers.get(object_id, []))
        link = links.get(object_id)
        row["link"] = list(link) if link else None
        row["source"] = sources.get(object_id)
        objects[object_id] = row
    return objects


# -- comparison --------------------------------------------------------------


class _Rows:
    """Just enough of a queryset for a data migration's ``run(apps, …)``:
    ``all``, ``exclude`` by equality, ``only`` and ``iterator``; the rows
    are changed in place, so ``bulk_update`` has nothing to do."""

    def __init__(self, model, rows):
        self.model = model
        self.rows = rows

    def all(self):
        return self

    def exclude(self, **lookups):
        return _Rows(
            self.model,
            [
                row
                for row in self.rows
                if not all(getattr(row, k, None) == v for k, v in lookups.items())
            ],
        )

    def filter(self, **lookups):
        return _Rows(
            self.model,
            [
                row
                for row in self.rows
                if all(getattr(row, k, None) == v for k, v in lookups.items())
            ],
        )

    def only(self, *fields):
        return self

    def iterator(self, chunk_size=None):
        return iter(self.rows)

    def __iter__(self):
        return iter(self.rows)

    def bulk_update(self, rows, fields, batch_size=None):
        return len(rows)


class _Apps:
    """The ``apps`` a data migration of the ``table`` app gets during the
    comparison: its models over the rows of a snapshot."""

    def __init__(self, models):
        self.models = models

    def get_model(self, app_label, model_name):
        key = (app_label, model_name.lower())
        if key not in self.models:
            raise LookupError(f"The comparison has no rows of {app_label}.{model_name}")
        return self.models[key]


def _model(rows):
    model = SimpleNamespace()
    model.objects = _Rows(model, rows)
    return model


def replay(before, migrations):
    """``before`` (a snapshot, copied) after the ``RunPython`` operations of
    ``migrations`` (``Migration`` objects, in order): what pass 2's renames
    make of it."""
    before = copy.deepcopy(before)
    tables, objects = [], []
    for table in before["protected"].values():
        tables.append(SimpleNamespace(row=table, settings=table["settings"]))
        for row in table["objects"].values():
            objects.append(SimpleNamespace(row=row, kind=row["kind"], data=row["data"]))
    apps = _Apps(
        {
            ("table", "table"): _model(tables),
            ("table", "tableobject"): _model(objects),
            ("table", "tableprop"): _model([]),
            ("table", "userprefs"): _model([]),
        }
    )
    for migration in migrations:
        for operation in migration.operations:
            if isinstance(operation, RunPython):
                operation.code(apps, None)
    for table in tables:
        table.row["settings"] = table.settings
    for obj in objects:
        obj.row["kind"] = obj.kind
        obj.row["data"] = obj.data
    return before


def migrations_between(loader, before, after):
    """The ``table`` app's migrations on disk that ``after`` applied and
    ``before`` didn't, pass 1's own left out, in the graph's order."""
    new = set(after["migrations"]) - set(before["migrations"]) - set(PASS1_MIGRATIONS)
    plan = []
    for leaf in loader.graph.leaf_nodes("table"):
        plan += [
            key
            for key in loader.graph.forwards_plan(leaf)
            if key[0] == "table" and key[1] in new and key not in plan
        ]
    return [loader.get_migration(*key) for key in plan]


def compare(before, after, migrations=()):
    """Lines naming every difference between two snapshots, after replaying
    ``migrations`` on ``before``. ``source`` is compared only where both sides
    have it; the link target always."""
    before = replay(before, migrations)
    lines = []
    for pk in sorted(set(before["counts"]) | set(after["counts"]), key=int):
        want, have = before["counts"].get(pk), after["counts"].get(pk)
        if want != have:
            lines.append(f"table {pk}: counts {have}, before {want}")
    for pk in sorted(set(before["protected"]) | set(after["protected"]), key=int):
        if pk not in after["protected"]:
            lines.append(f"table {pk}: missing after")
            continue
        if pk not in before["protected"]:
            lines.append(f"table {pk}: protected after, not before")
            continue
        want, have = before["protected"][pk], after["protected"][pk]
        for field in (*TABLE_COLUMNS, "scope"):
            if _differs(field, want[field], have[field]):
                lines.append(
                    f"table {pk} {field}: {have[field]!r}, before {want[field]!r}"
                )
        lines += _file_lines(
            f"table {pk} cloth_image", want["cloth_image"], have["cloth_image"]
        )
        lines += _compare_objects(pk, want["objects"], have["objects"])
    return lines


#: Fields holding ``_file()``'s dict: compared by name, their files on their own.
FILE_FIELDS = ("file", "cloth_image")


def _differs(field, before, after):
    if field in FILE_FIELDS:
        before, after = (value and value["name"] for value in (before, after))
    return before != after


def _file_lines(label, before, after):
    """A file that was there before and is gone after (the field itself is
    compared on its own)."""
    if before and before["exists"] and not (after and after["exists"]):
        return [f"{label}: file {before['name']} gone"]
    return []


def _compare_objects(table, want, have):
    lines = []
    for object_id in sorted(set(want) | set(have)):
        label = f"table {table} object {object_id}"
        if object_id not in have:
            lines.append(f"{label}: missing after")
            continue
        if object_id not in want:
            lines.append(f"{label}: new after")
            continue
        before, after = want[object_id], have[object_id]
        for field in (*OBJECT_COLUMNS, "data", "fog_explored", "controlled_by", "link"):
            if _differs(field, before[field], after[field]):
                lines.append(
                    f"{label} {field}: {after[field]!r}, before {before[field]!r}"
                )
        lines += _file_lines(f"{label} file", before["file"], after["file"])
        if after["link"] and after["link"][0] in SOURCE_FIELDS:
            kind = SOURCE_KIND_NAMES[after["link"][0]]
            expected = {
                "provider": "phasesix",
                "kind": kind,
                "id": str(after["link"][1]),
            }
            if after["source"] is not None and after["source"] != expected:
                lines.append(
                    f"{label} source: {after['source']!r}, expected {expected!r}"
                )
    return lines
