"""Pass 1 of the Taflor switch, expand (SPEC §14.3 P1-a): Taflor's ``table_game``,
and the nullable ``Table.game``, ``TableObject.source`` and ``TableProp.names``.

The fields are copied from Taflor's frozen ``0001_taflor_initial``; 0036 fills them,
0037 drops the old columns and makes ``game`` NOT NULL.
"""

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0034_tableobject_character_vehicle"),
    ]

    operations = [
        migrations.CreateModel(
            name="Game",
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
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="created at"),
                ),
                (
                    "modified_at",
                    models.DateTimeField(auto_now=True, verbose_name="modified at"),
                ),
                (
                    "key",
                    models.SlugField(max_length=60, unique=True, verbose_name="key"),
                ),
                ("name", models.CharField(max_length=128, verbose_name="name")),
                (
                    "system",
                    models.CharField(
                        blank=True,
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[a-z0-9][a-z0-9-]{1,31}$"
                            )
                        ],
                        verbose_name="system",
                    ),
                ),
                (
                    "settings",
                    models.JSONField(blank=True, default=dict, verbose_name="settings"),
                ),
                (
                    "public_view",
                    models.BooleanField(default=False, verbose_name="public view"),
                ),
            ],
            options={
                "verbose_name": "game",
                "verbose_name_plural": "games",
                "ordering": ("name", "key"),
            },
        ),
        migrations.AddField(
            model_name="table",
            name="game",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="tables",
                to="table.game",
                verbose_name="game",
            ),
        ),
        migrations.AddField(
            model_name="tableobject",
            name="source",
            field=models.JSONField(blank=True, null=True, verbose_name="source"),
        ),
        migrations.AddField(
            model_name="tableprop",
            name="names",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text='One name per language, like {"en": "Candle", "de": "Kerze"}.',
                verbose_name="names",
            ),
        ),
    ]
