"""Give characters, campaigns and plots the fixed extensions of their world
(BM3, ``apps.characters.world_extensions``). Not the world's fixed epoch."""

from collections import defaultdict

from django.db import migrations


def complete(apps, schema_editor):
    Extension = apps.get_model("rules", "Extension")
    fixed = defaultdict(set)
    for world_id, extension_id in Extension.fixed_extensions.through.objects.filter(
        from_extension__type="w", to_extension__type="x"
    ).values_list("from_extension_id", "to_extension_id"):
        fixed[world_id].add(extension_id)
    if not fixed:
        return

    Character = apps.get_model("characters", "Character")
    character_worlds = Character.extensions.through.objects.filter(
        extension_id__in=fixed
    ).values_list("character_id", "extension_id")
    owners = [(Character, "character_id", character_worlds)]
    for label in ("campaigns.Campaign", "plots.Plot"):
        model = apps.get_model(label)
        owners.append(
            (
                model,
                f"{model._meta.model_name}_id",
                model.objects.filter(world_extension_id__in=fixed).values_list(
                    "pk", "world_extension_id"
                ),
            )
        )

    for model, owner_field, worlds in owners:
        through = model.extensions.through
        have = defaultdict(set)
        for owner, extension_id in through.objects.values_list(
            owner_field, "extension_id"
        ):
            have[owner].add(extension_id)
        rows = []
        for owner, world_id in worlds:
            for extension_id in sorted(fixed[world_id] - have[owner]):
                have[owner].add(extension_id)
                rows.append(through(**{owner_field: owner, "extension_id": extension_id}))
        through.objects.bulk_create(rows, ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [
        ("characters", "0045_characterbodymodification_power_priority"),
        ("campaigns", "0046_campaign_session_zero_done"),
        ("plots", "0042_plot_epoch_extensions"),
        ("rules", "0039_remove_extension_image_prompt_prefix"),
    ]

    operations = [migrations.RunPython(complete, migrations.RunPython.noop)]
