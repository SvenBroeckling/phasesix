"""The links of pass 1 (SPEC §14.3 P1-a): ``GameLink`` and ``ObjectLink``.

Depends on table 0035 (``table.Game``) and on the latest migrations of the apps it
links. Pass 1's backfill (table 0036) depends on this one. After the switch the
``table`` dependency points at Taflor's ``0001_taflor_initial`` (SW2).
"""

import django.db.models.deletion
from django.db import migrations, models


def one_of(*fields):
    """Exactly one of ``fields`` is set (``models.exactly_one``, frozen here)."""
    return models.Q(
        *(
            models.Q(**{f"{field}__isnull": field != chosen for field in fields})
            for chosen in fields
        ),
        _connector="OR",
    )


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("campaigns", "0047_roll_can_crit"),
        ("characters", "0055_weapon_condition_verbose_name"),
        ("plots", "0042_plot_epoch_extensions"),
        ("rules", "0044_alter_templatemodifier_aspect"),
        # Was apps.table's 0035_pass1_expand; Taflor's 0001 holds that schema now.
        ("table", "0001_taflor_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="GameLink",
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
                    "game",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="phasesix_scope",
                        to="table.game",
                        verbose_name="game",
                    ),
                ),
                (
                    "campaign",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_game_link",
                        to="campaigns.campaign",
                        verbose_name="campaign",
                    ),
                ),
                (
                    "plot",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_game_link",
                        to="plots.plot",
                        verbose_name="plot",
                    ),
                ),
            ],
            options={
                "verbose_name": "game link",
                "verbose_name_plural": "game links",
                "constraints": [
                    models.CheckConstraint(
                        condition=one_of("campaign", "plot"),
                        name="table_links_gamelink_one_scope",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="ObjectLink",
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
                    "table_object",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="phasesix_link",
                        to="table.tableobject",
                        verbose_name="table object",
                    ),
                ),
                (
                    "character",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_object_links",
                        to="characters.character",
                        verbose_name="character",
                    ),
                ),
                (
                    "foe",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_object_links",
                        to="rules.foe",
                        verbose_name="foe",
                    ),
                ),
                (
                    "character_foe",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_object_links",
                        to="characters.characterfoe",
                        verbose_name="pet",
                    ),
                ),
                (
                    "character_vehicle",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_object_links",
                        to="characters.charactervehicle",
                        verbose_name="vehicle",
                    ),
                ),
                (
                    "handout",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_object_links",
                        to="plots.handout",
                        verbose_name="handout",
                    ),
                ),
                (
                    "location",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="table_object_links",
                        to="plots.location",
                        verbose_name="location",
                    ),
                ),
            ],
            options={
                "verbose_name": "object link",
                "verbose_name_plural": "object links",
                "constraints": [
                    models.CheckConstraint(
                        condition=one_of(
                            "character",
                            "foe",
                            "character_foe",
                            "character_vehicle",
                            "handout",
                            "location",
                        ),
                        name="table_links_objectlink_one_target",
                    )
                ],
            },
        ),
    ]
