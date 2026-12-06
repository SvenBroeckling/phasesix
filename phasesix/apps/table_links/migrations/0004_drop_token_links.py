"""Tokens link their character, foe, pet or vehicle by ``TableObject.source`` alone
(SW3, design-SW3-bridge.md): the core creates tokens without telling the host, so
``ObjectLink`` rows for them could never be complete. The rows pass 1 wrote for them go;
``ObjectLink`` keeps the kept handouts and locations. Runs in the switch image, after
``taflor_adopt_tables``. Pass 1 wrote ``source`` for every one of these rows, so nothing is
lost; the reverse writes nothing back. It comes after ``plots`` 0032, which found a master's
foe tokens through these rows when it was written. 0005 drops their columns."""

from django.db import migrations
from django.db.models import Q

TOKEN_FIELDS = ("character", "foe", "character_foe", "character_vehicle")


def drop_token_links(apps, schema_editor):
    ObjectLink = apps.get_model("table_links", "ObjectLink")
    tokens = Q()
    for field in TOKEN_FIELDS:
        tokens |= Q(**{f"{field}__isnull": False})
    ObjectLink.objects.filter(tokens).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("plots", "0032_backfill_master_foe_lore"),
        ("table_links", "0003_propextension_table"),
    ]

    operations = [
        migrations.RunPython(drop_token_links, migrations.RunPython.noop),
    ]
