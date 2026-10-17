from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0018_cloth_pattern"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="table",
            name="cloth_mode",
        ),
    ]
