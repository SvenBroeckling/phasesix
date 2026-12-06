"""Pass 1 of the Taflor switch, preferences (SPEC §14.3 P1-i, OD-9).

Taflor's ``table_userprefs``, both constraints verbatim from its frozen
``0001_taflor_initial``. One instance-wide row (``game`` NULL) per user with an old
dice or table preferences row, keyed per plugin; a blank colour (the automatic one)
is left out. Then the two old tables go. The way back is the backup restore of the
runbook, so the backfill has no reverse.
"""

import django.db.models.deletion
import django.db.models.lookups
from django.conf import settings
from django.db import migrations, models

BACKFILL = """
INSERT INTO table_userprefs (created_at, modified_at, "values", game_id, user_id)
SELECT LEAST(t.created_at, d.created_at), GREATEST(t.modified_at, d.modified_at),
       jsonb_strip_nulls(jsonb_build_object(
         'token-frames.frame', t.token_frame,
         'pings.style', t.ping_style,
         'core.color', NULLIF(t.color, ''),
         'cursors.style', t.cursor_style,
         'trails.style', t.trail_style,
         'dice-skins.skin', d.skin,
         'dice-effects.effects', d.effects,
         'dice-effects.tint', d.effect_tint)),
       NULL, COALESCE(t.user_id, d.user_id)
FROM table_tablepreferences t FULL JOIN table_dicepreferences d USING (user_id)
"""


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0037_pass1_contract"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="UserPrefs",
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
                    "values",
                    models.JSONField(blank=True, default=dict, verbose_name="values"),
                ),
                (
                    "game",
                    models.ForeignKey(
                        blank=True,
                        help_text="Empty: the preferences for the whole instance.",
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="user_prefs",
                        to="table.game",
                        verbose_name="game",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="taflor_prefs",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="user",
                    ),
                ),
            ],
            options={
                "verbose_name": "user preferences",
                "verbose_name_plural": "user preferences",
            },
        ),
        migrations.AddConstraint(
            model_name="userprefs",
            constraint=models.UniqueConstraint(
                fields=("user", "game"),
                name="table_userprefs_one_per_scope",
                nulls_distinct=False,
            ),
        ),
        migrations.AddConstraint(
            model_name="userprefs",
            constraint=models.CheckConstraint(
                condition=django.db.models.lookups.Exact(
                    models.Func(
                        models.F("values"),
                        function="jsonb_typeof",
                        output_field=models.CharField(),
                    ),
                    "object",
                ),
                name="table_userprefs_values_object",
            ),
        ),
        migrations.RunSQL(BACKFILL, migrations.RunSQL.noop, elidable=False),
        migrations.DeleteModel(name="DicePreferences"),
        migrations.DeleteModel(name="TablePreferences"),
    ]
