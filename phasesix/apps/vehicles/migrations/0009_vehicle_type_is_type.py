"""``Vehicle.vehicle_type`` is ``type``, as on weapons and armour and in the
rulebook's vehicle sheet (VH2); the tables were empty."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0008_rebuilt_models"),
    ]

    operations = [
        migrations.RenameField(model_name="vehicle", old_name="vehicle_type", new_name="type"),
    ]
