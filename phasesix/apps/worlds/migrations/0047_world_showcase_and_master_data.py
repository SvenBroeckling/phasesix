from django.db import migrations


def set_flags(apps, schema_editor):
    """The core worlds are the showcase worlds; core worlds and the default
    world are master worlds."""
    World = apps.get_model("worlds", "World")
    World.objects.filter(is_core=True).update(is_showcase=True)
    World.objects.filter(is_core=True).update(is_master_world=True)
    World.objects.filter(is_default=True).update(is_master_world=True)


def clear_flags(apps, schema_editor):
    """``show_in_worlds_overview`` was unused (all False); no master worlds."""
    World = apps.get_model("worlds", "World")
    World.objects.update(is_showcase=False, is_master_world=False)


class Migration(migrations.Migration):
    dependencies = [
        ("worlds", "0046_world_showcase_and_master_flags"),
    ]

    operations = [
        migrations.RunPython(set_flags, clear_flags),
    ]
