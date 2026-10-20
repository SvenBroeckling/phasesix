from django.db import migrations

# Token frames replaced the border's line style (solid, double, dashed, glow)
# and its glow; the colour and the width stay. The client ignores both keys,
# so dropping them changes no token's look. Not reversible: the old styles are
# gone for good.
LEGACY_BORDER_KEYS = ("style", "glow")
BATCH = 500


def strip_border_style(apps, schema_editor):
    TableObject = apps.get_model("table", "TableObject")
    tokens = TableObject.objects.filter(kind="token", data__has_key="border").only(
        "pk", "data"
    )
    changed = []
    for token in tokens.iterator(chunk_size=BATCH):
        border = token.data.get("border") if isinstance(token.data, dict) else None
        if not isinstance(border, dict) or not any(
            key in border for key in LEGACY_BORDER_KEYS
        ):
            continue
        token.data = {
            **token.data,
            "border": {
                key: value
                for key, value in border.items()
                if key not in LEGACY_BORDER_KEYS
            },
        }
        changed.append(token)
        if len(changed) >= BATCH:
            TableObject.objects.bulk_update(changed, ["data"])
            changed = []
    if changed:
        TableObject.objects.bulk_update(changed, ["data"])


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0020_table_preferences"),
    ]

    operations = [
        migrations.RunPython(strip_border_style, migrations.RunPython.noop),
    ]
