"""Pass 1 of the Taflor switch, contract (SPEC §14.3 P1-f, P1-g).

``Table.game`` becomes NOT NULL. The old foreign keys (now in ``table_links``), their
checks and the translated prop names go, ``kind`` takes 80 characters, and the check
``table_object_source_ref`` and the partial index ``table_object_source`` come in,
copied verbatim from Taflor's frozen ``0001_taflor_initial``. ``TableProp.extensions``
leaves the state only: ``table_links.PropExtension`` (its 0002) keeps the table.
The two preference tables go in 0038, after their rows moved.
"""

import django.db.models.deletion
import django.db.models.lookups
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0036_pass1_backfill"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="table",
            name="table_table_campaign_xor_plot",
        ),
        migrations.RemoveConstraint(
            model_name="tableobject",
            name="table_object_one_plot_item",
        ),
        migrations.RemoveField(model_name="table", name="campaign"),
        migrations.RemoveField(model_name="table", name="plot"),
        migrations.RemoveField(model_name="tableobject", name="character"),
        migrations.RemoveField(model_name="tableobject", name="foe"),
        migrations.RemoveField(model_name="tableobject", name="character_foe"),
        migrations.RemoveField(model_name="tableobject", name="character_vehicle"),
        migrations.RemoveField(model_name="tableobject", name="handout"),
        migrations.RemoveField(model_name="tableobject", name="location"),
        migrations.RemoveField(model_name="tableprop", name="name_de"),
        migrations.RemoveField(model_name="tableprop", name="name_en"),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="tableprop", name="extensions"),
            ],
            database_operations=[],
        ),
        migrations.AlterField(
            model_name="table",
            name="game",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="tables",
                to="table.game",
                verbose_name="game",
            ),
        ),
        migrations.AlterField(
            model_name="tableobject",
            name="kind",
            field=models.CharField(max_length=80, verbose_name="kind"),
        ),
        migrations.AddIndex(
            model_name="tableobject",
            index=models.Index(
                condition=models.Q(("source__isnull", False)),
                fields=["source"],
                name="table_object_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="tableobject",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("source__isnull", True),
                    django.db.models.lookups.Exact(
                        models.Func(
                            models.F("source"),
                            output_field=models.BooleanField(),
                            template="COALESCE((jsonb_typeof(%(expressions)s -> 'provider') = 'string' AND (%(expressions)s ->> 'provider') <> '' AND jsonb_typeof(%(expressions)s -> 'kind') = 'string' AND (%(expressions)s ->> 'kind') <> '' AND jsonb_typeof(%(expressions)s -> 'id') = 'string' AND (%(expressions)s ->> 'id') <> '' AND %(expressions)s <@ jsonb_build_object('provider', %(expressions)s -> 'provider', 'kind', %(expressions)s -> 'kind', 'id', %(expressions)s -> 'id')), false)",
                        ),
                        True,
                    ),
                    _connector="OR",
                ),
                name="table_object_source_ref",
            ),
        ),
    ]
