from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rules", "0030_skill_identifier_backfill"),
    ]

    operations = [
        migrations.AlterField(
            model_name="skill",
            name="identifier",
            field=models.SlugField(
                max_length=120, unique=True, verbose_name="identifier"
            ),
        ),
    ]
