from django.db import migrations

# The first props of the library, each for one world. A database without the
# world's extension (tests, a fresh install) simply gets none.
PROPS = (
    {
        "identifier": "candle",
        "extension": "tirakan",
        "name_de": "Kerze",
        "name_en": "Candle",
        "procedural": "candle",
        "size": 0.12,
        "light_color": "#ffb35c",
        "light_radius": 3.0,
        "light_intensity": 1.0,
        "light_flicker": True,
        "ordering": 10,
    },
    {
        "identifier": "electric-lamp",
        "extension": "phasesix",
        "name_de": "Elektrische Lampe",
        "name_en": "Electric lamp",
        "procedural": "lamp",
        "size": 0.35,
        "light_color": "#e9f1ff",
        "light_radius": 6.0,
        "light_intensity": 1.2,
        "light_flicker": False,
        "ordering": 20,
    },
)


def seed(apps, schema_editor):
    Extension = apps.get_model("rules", "Extension")
    TableProp = apps.get_model("table", "TableProp")
    for values in PROPS:
        values = dict(values)
        extension = Extension.objects.filter(identifier=values.pop("extension")).first()
        if extension is None:
            continue
        prop, _created = TableProp.objects.get_or_create(
            identifier=values.pop("identifier"), defaults=values
        )
        prop.extensions.add(extension)


def unseed(apps, schema_editor):
    TableProp = apps.get_model("table", "TableProp")
    TableProp.objects.filter(
        identifier__in=[values["identifier"] for values in PROPS]
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("table", "0009_table_props")]

    operations = [migrations.RunPython(seed, unseed)]
