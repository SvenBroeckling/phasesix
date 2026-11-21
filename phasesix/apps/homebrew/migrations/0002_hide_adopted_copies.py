"""Hide the plot lore copies existing campaigns got by adopting a master.

Campaign homebrew that no player brewed and whose ``copied_from`` is plot
lore (a row with ``homebrew_plot``) becomes hidden from players
(``visible_to_players=False``), as adoption does from now on
(``apps.plots.lore._give_to``). Hand-made homebrew stays visible, and so do
copies whose lore original was deleted: they cannot be recognised.
``uv run manage.py homebrew_visibility_report`` counts the rows.

Backwards, the same rows are shown again: copies hidden by a later adoption
or by the game master too, since nothing records who hid a copy.
"""

from django.db import migrations

#: Every homebrew model but ``Plot``, which has no flag.
MODELS = (
    ("armory", "Item"),
    ("armory", "Weapon"),
    ("armory", "RiotGear"),
    ("body_modifications", "BodyModification"),
    ("horror", "Quirk"),
    ("magic", "BaseSpell"),
    ("pantheon", "Entity"),
    ("pantheon", "PriestAction"),
    ("potions", "Recipe"),
    ("rulebook", "Book"),
    ("rulebook", "Chapter"),
    ("rules", "Lineage"),
    ("rules", "Template"),
    ("rules", "Foe"),
    ("rules", "FoeAction"),
    ("vehicles", "VehicleType"),
    ("vehicles", "MountPoint"),
    ("vehicles", "VehicleMachinery"),
    ("vehicles", "Vehicle"),
    ("worlds", "Language"),
)


def adopted_copies(model):
    return model._base_manager.filter(
        is_homebrew=True,
        homebrew_campaign__isnull=False,
        homebrew_character__isnull=True,
        homebrew_plot__isnull=True,
        copied_from__homebrew_plot__isnull=False,
    )


def set_visibility(apps, visible):
    for app_label, model_name in MODELS:
        model = apps.get_model(app_label, model_name)
        adopted_copies(model).filter(visible_to_players=not visible).update(
            visible_to_players=visible
        )


def hide(apps, schema_editor):
    set_visibility(apps, False)


def show(apps, schema_editor):
    set_visibility(apps, True)


class Migration(migrations.Migration):
    dependencies = [
        ("homebrew", "0001_initial"),
        ("armory", "0048_visible_to_players"),
        ("body_modifications", "0019_visible_to_players"),
        ("horror", "0012_visible_to_players"),
        ("magic", "0019_visible_to_players"),
        ("pantheon", "0010_visible_to_players"),
        ("potions", "0010_visible_to_players"),
        ("rulebook", "0025_visible_to_players"),
        ("rules", "0034_visible_to_players"),
        ("vehicles", "0006_visible_to_players"),
        ("worlds", "0050_visible_to_players"),
    ]

    operations = [migrations.RunPython(hide, show)]
