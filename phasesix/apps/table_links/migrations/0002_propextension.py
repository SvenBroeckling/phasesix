"""``PropExtension`` takes over the table of the gone ``TableProp.extensions``
(SPEC §14.3 P1-g), state only: the table, its columns, the unique pair and the
indexes stay as they are; table 0037 removed the field from the state.

After the switch the ``table`` dependency points at Taflor's ``0001_taflor_initial`` (SW2).
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rules", "0044_alter_templatemodifier_aspect"),
        # Was apps.table's 0037_pass1_contract; Taflor's 0001 holds that schema now.
        ("table", "0001_taflor_initial"),
        ("table_links", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="PropExtension",
                    fields=[
                        (
                            "id",
                            models.AutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        (
                            "prop",
                            models.ForeignKey(
                                db_column="tableprop_id",
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="+",
                                to="table.tableprop",
                                verbose_name="prop",
                            ),
                        ),
                        (
                            "extension",
                            models.ForeignKey(
                                db_column="extension_id",
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="+",
                                to="rules.extension",
                                verbose_name="extension",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "prop extension",
                        "verbose_name_plural": "prop extensions",
                        "db_table": "table_tableprop_extensions",
                        "unique_together": {("prop", "extension")},
                    },
                ),
            ],
            database_operations=[],
        ),
    ]
