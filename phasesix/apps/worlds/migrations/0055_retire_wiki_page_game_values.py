from django.db import migrations

# (table, column, table it refers to, what its rows do when that row goes)
FOREIGN_KEYS = [
    ("worlds_wikipagegamevalues", "wiki_page_id", "worlds_wikipage", "CASCADE"),
    (
        "worlds_wikipagegamevalues_resistances",
        "wikipagegamevalues_id",
        "worlds_wikipagegamevalues",
        "CASCADE",
    ),
    (
        "worlds_wikipagegamevalues_weaknesses",
        "wikipagegamevalues_id",
        "worlds_wikipagegamevalues",
        "CASCADE",
    ),
    ("worlds_wikipageembedding", "character_id", "characters_character", "SET NULL"),
]


def set_on_delete(schema_editor, in_database):
    """Have the database (or again Django) do what ``on_delete`` said."""
    quote = schema_editor.quote_name
    for table, column, target, action in FOREIGN_KEYS:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.conname FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND c.conkey = ARRAY[a.attnum]
                WHERE c.contype = 'f' AND c.conrelid = %s::regclass AND a.attname = %s
                """,
                [table, column],
            )
            ((name,),) = cursor.fetchall()
        schema_editor.execute(
            f"ALTER TABLE {quote(table)} DROP CONSTRAINT {quote(name)}, "
            f"ADD CONSTRAINT {quote(name)} FOREIGN KEY ({quote(column)}) "
            f"REFERENCES {quote(target)} (id) "
            + (f"ON DELETE {action} " if in_database else "")
            + "DEFERRABLE INITIALLY DEFERRED"
        )


def forwards(apps, schema_editor):
    set_on_delete(schema_editor, in_database=True)


def backwards(apps, schema_editor):
    set_on_delete(schema_editor, in_database=False)


class Migration(migrations.Migration):
    """Django forgets the old game values and the embedded characters, their tables
    and rows stay until a later release drops them (RELEASING.md, "Removing the old
    game values of wiki pages").

    Without the models Django no longer clears their rows when a wiki page or a
    character is deleted, and the foreign keys would refuse it. So the database does
    it. The code before this migration works with that too.
    """

    dependencies = [
        ("worlds", "0054_persons"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(forwards, backwards)],
            state_operations=[
                migrations.RemoveField(
                    model_name="wikipageembedding", name="character"
                ),
                migrations.DeleteModel(name="WikiPageGameValues"),
                migrations.DeleteModel(name="WikiPageFoeType"),
                migrations.DeleteModel(name="WikiPageFoeResistanceOrWeakness"),
            ],
        ),
    ]
