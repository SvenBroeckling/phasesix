"""SL1: the Sternlos world's slug changes from ``projekt-2070`` to ``sternlos``.

Old URLs answer 301 through ``settings.WORLD_SLUG_REDIRECTS``. A database
without that world (fresh or test databases) is left alone.
"""

from django.db import migrations

OLD_SLUG = "projekt-2070"
NEW_SLUG = "sternlos"


def rename(apps, old, new):
    World = apps.get_model("worlds", "World")
    world = World.objects.filter(slug=old).first()
    if world is None:
        return
    if World.objects.filter(slug=new).exists():
        raise RuntimeError(
            f"Cannot rename world {old!r} to {new!r}: another world has the slug {new!r}."
        )
    World.objects.filter(pk=world.pk).update(slug=new)


def forward(apps, schema_editor):
    rename(apps, OLD_SLUG, NEW_SLUG)


def backward(apps, schema_editor):
    rename(apps, NEW_SLUG, OLD_SLUG)


class Migration(migrations.Migration):
    dependencies = [
        ("worlds", "0052_world_scss_file_sternlos"),
    ]

    operations = [migrations.RunPython(forward, backward)]
