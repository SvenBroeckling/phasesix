import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("campaigns", "0033_campaign_foundry_token"),
        ("rules", "0027_lineage_created_by_lineage_homebrew_campaign_and_more"),
        ("table", "0011_prop_credits"),
    ]

    operations = [
        migrations.AddField(
            model_name="tableobject",
            name="foe",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="rules.foe",
                verbose_name="foe",
            ),
        ),
    ]
