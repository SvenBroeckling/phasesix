import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Every handout and location belongs to a plot (0037 gave each one its plot)."""

    dependencies = [
        ("plots", "0037_fill_unassigned_pool"),
    ]

    operations = [
        migrations.AlterField(
            model_name="handout",
            name="plot",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="handouts",
                to="plots.plot",
                verbose_name="plot",
            ),
        ),
        migrations.AlterField(
            model_name="location",
            name="plot",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="locations",
                to="plots.plot",
                verbose_name="plot",
            ),
        ),
    ]
