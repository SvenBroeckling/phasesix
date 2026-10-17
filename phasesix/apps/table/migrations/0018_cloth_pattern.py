from django.db import migrations

# A tiled cloth image becomes the pattern "image": the uploaded image repeated
# at its own size and full opacity, so the table looks the same.
TILE_PATTERN = {
    "enabled": True,
    "key": "image",
    "color": None,
    "opacity": 1.0,
    "scale": 1.0,
}


def tile_to_pattern(apps, schema_editor):
    Table = apps.get_model("table", "Table")
    for table in Table.objects.filter(cloth_mode="tile"):
        table.settings = {**(table.settings or {}), "pattern": dict(TILE_PATTERN)}
        table.save(update_fields=["settings"])


def pattern_to_tile(apps, schema_editor):
    Table = apps.get_model("table", "Table")
    for table in Table.objects.all():
        pattern = (table.settings or {}).get("pattern")
        if (
            isinstance(pattern, dict)
            and pattern.get("enabled")
            and pattern.get("key") == "image"
        ):
            table.cloth_mode = "tile"
            table.save(update_fields=["cloth_mode"])


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0017_table_plot"),
    ]

    operations = [
        migrations.RunPython(tile_to_pattern, pattern_to_tile),
    ]
