"""Binary plot visibility: a part and each of its links are hidden or visible.

The six G/P/A section flags of a plot element become ``PlotElement.is_visible``
(from the player summary flag) and ``is_visible`` on every link (from the flag
of its section). GM notes are always GM-only now. The four M2M relations get
through models that keep the existing tables and rows.
"""

import django.db.models.deletion
from django.db import migrations, models

# Through model -> (PlotElement relation, target field, target model, table).
LINKS = {
    "PlotElementNpc": ("npc", "character", "characters.character", "npc"),
    "PlotElementFoe": ("foes", "foe", "rules.foe", "foes"),
    "PlotElementHandout": ("handouts", "handout", "plots.handout", "handouts"),
    "PlotElementLocation": ("locations", "location", "plots.location", "locations"),
}
SHOWN = ("P", "A")


def _fire_pending_triggers(schema_editor):
    # Postgres refuses to alter a table with pending deferred FK checks, and
    # the schema changes after the data updates run in the same transaction.
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def to_binary(apps, schema_editor):
    PlotElement = apps.get_model("plots", "PlotElement")
    PlotElement.objects.filter(player_summary_visibility__in=SHOWN).update(
        is_visible=True
    )
    for model_name, (relation, *_rest) in LINKS.items():
        apps.get_model("plots", model_name).objects.filter(
            **{f"plotelement__{relation}_visibility__in": SHOWN}
        ).update(is_visible=True)
    _fire_pending_triggers(schema_editor)


def to_levels(apps, schema_editor):
    """Back to section flags: a section is shown to all if one of its links is."""
    PlotElement = apps.get_model("plots", "PlotElement")
    PlotElement.objects.filter(is_visible=True).update(player_summary_visibility="A")
    for model_name, (relation, *_rest) in LINKS.items():
        PlotElement.objects.filter(
            id__in=apps.get_model("plots", model_name)
            .objects.filter(is_visible=True)
            .values("plotelement_id")
        ).update(**{f"{relation}_visibility": "A"})
    _fire_pending_triggers(schema_editor)


def link_operations(model_name, relation, target, to, table):
    return [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name=model_name,
                    fields=[
                        ("id", models.AutoField(primary_key=True, serialize=False)),
                        (
                            "plotelement",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                to="plots.plotelement",
                            ),
                        ),
                        (
                            target,
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE, to=to
                            ),
                        ),
                    ],
                    options={
                        "db_table": f"plots_plotelement_{table}",
                        "unique_together": {("plotelement", target)},
                    },
                ),
                migrations.AlterField(
                    model_name="plotelement",
                    name=relation,
                    field=models.ManyToManyField(
                        blank=True, through=f"plots.{model_name}", to=to
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name=model_name.lower(),
            name="is_visible",
            field=models.BooleanField(
                default=False, verbose_name="visible to players"
            ),
        ),
    ]


class Migration(migrations.Migration):
    dependencies = [
        ("plots", "0028_remove_foundry_export"),
        ("characters", "0041_remove_character_npc_campaign"),
        ("rules", "0028_remove_lineage_essential_benefit_de_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="plotelement",
            name="is_visible",
            field=models.BooleanField(
                default=False, verbose_name="visible to players"
            ),
        ),
        *[
            operation
            for model_name, (relation, target, to, table) in LINKS.items()
            for operation in link_operations(model_name, relation, target, to, table)
        ],
        migrations.RunPython(to_binary, to_levels),
        *[
            migrations.RemoveField(model_name="plotelement", name=name)
            for name in (
                "player_summary_visibility",
                "gm_notes_visibility",
                "npc_visibility",
                "foes_visibility",
                "handouts_visibility",
                "locations_visibility",
            )
        ],
    ]
