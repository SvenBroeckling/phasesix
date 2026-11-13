from django.db import migrations

# World extension identifier -> currency map names, the first one found wins.
# Tirakan's map is called "Gulden (Tirakan)" on the live data.
WORLD_CURRENCY_MAPS = {
    "tirakan": ("Gulden", "Gulden (Tirakan)"),
    "nexus": ("Euro",),
}


def set_world_currency_maps(apps, schema_editor):
    """Give the Tirakan and Nexus world extensions their currency map, so new
    campaigns there (and from their master plots) start with it. An extension
    that already has one keeps it; a missing extension or map is skipped."""
    Extension = apps.get_model("rules", "Extension")
    CurrencyMap = apps.get_model("armory", "CurrencyMap")
    for identifier, names in WORLD_CURRENCY_MAPS.items():
        currency_map = next(
            (
                found
                for name in names
                if (found := CurrencyMap.objects.filter(name=name).order_by("pk").first())
            ),
            None,
        )
        if currency_map is None:
            continue
        Extension.objects.filter(
            identifier=identifier, type="w", currency_map__isnull=True
        ).update(currency_map=currency_map)


class Migration(migrations.Migration):
    dependencies = [
        ("rules", "0032_copied_from"),
        ("armory", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(set_world_currency_maps, migrations.RunPython.noop),
    ]
