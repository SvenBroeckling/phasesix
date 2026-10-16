from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0013_copy_campaign_foes"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="tableobject",
            name="campaign_foe",
        ),
    ]
