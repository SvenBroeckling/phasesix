from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rules", "0044_alter_templatemodifier_aspect"),
    ]

    operations = [
        migrations.AddField(
            model_name="foe",
            name="hidden_in_worlds",
            field=models.ManyToManyField(
                blank=True,
                help_text="The foe lists, pickers and the rulebook of these worlds leave the foe out, even if their epoch or extensions include it. Plots and characters that already have it keep it.",
                limit_choices_to={"type": "w"},
                related_name="hidden_foe_set",
                to="rules.extension",
                verbose_name="hidden in worlds",
            ),
        ),
    ]
