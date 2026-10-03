from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rules", "0028_remove_lineage_essential_benefit_de_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="skill",
            name="identifier",
            field=models.SlugField(
                blank=True, max_length=120, null=True, verbose_name="identifier"
            ),
        ),
    ]
