"""Drop the first vehicle models (VH1): every table was empty on production and the dev
database (2026-11-28), so the rebuilt models (0008) start from scratch instead of being
altered field by field. Status effects and fuel types are gone for good."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0006_visible_to_players"),
        # homebrew 0002 reads the old models; it must run before they go.
        ("homebrew", "0002_hide_adopted_copies"),
    ]

    operations = [
        migrations.DeleteModel(name="ActiveVehicleStatusEffect"),
        migrations.DeleteModel(name="VehicleStatusEffect"),
        migrations.DeleteModel(name="VehicleMountPoint"),
        migrations.DeleteModel(name="Vehicle"),
        migrations.DeleteModel(name="FuelType"),
        migrations.DeleteModel(name="VehicleMachinery"),
        migrations.DeleteModel(name="MountPoint"),
        migrations.DeleteModel(name="VehicleType"),
    ]
