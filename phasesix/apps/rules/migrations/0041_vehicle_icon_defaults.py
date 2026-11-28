"""Defaults for the vehicle tab's icon per epoch and a few worlds (VI1); an
icon already set stays."""

from django.db import migrations

DEFAULTS = {
    # Epochs. Game Icons, like the other tabs of the sheet and the panel (their
    # styles are for ``.gi``); Font Awesome 5 has no sailboat and no drone.
    "ca": "gi gi-lorc-galleon",
    "middleages": "gi gi-delapouite-old-wagon",
    "victorian": "gi gi-delapouite-sailboat",
    "imp": "gi gi-delapouite-steam-locomotive",
    "cw": "gi gi-delapouite-city-car",
    "modern": "gi gi-delapouite-city-car",
    "nearfuture": "gi gi-delapouite-delivery-drone",
    "scifi": "gi gi-delapouite-spaceship",
    # Worlds, if they have an extension of their own: Sternlos differs from
    # its epoch; Salz & Souveränität (prod: "salz", victorian) sails.
    "sternlos": "gi gi-delapouite-delivery-drone",
    "salz": "gi gi-delapouite-sailboat",
}


def set_defaults(apps, schema_editor):
    Extension = apps.get_model("rules", "Extension")
    for identifier, icon in DEFAULTS.items():
        Extension.objects.filter(identifier=identifier, vehicle_icon="").update(
            vehicle_icon=icon
        )


class Migration(migrations.Migration):
    dependencies = [("rules", "0040_extension_vehicle_icon")]

    operations = [migrations.RunPython(set_defaults, migrations.RunPython.noop)]
