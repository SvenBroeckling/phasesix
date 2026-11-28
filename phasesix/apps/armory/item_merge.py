"""The merge rules of items (``phasesix.merge``, ``manage.py merge_objects armory.Item <old> <new>``).

What points at an item, and what happens to it when the old item is merged into the new one:

* ``characters.CharacterItem.item``: repointed, every row. A character holding both keeps two rows: each has its
  own quantity, condition, charges and container contents, which a sum would lose.
* ``potions.RecipeIngredient.ingredient``: repointed; a recipe that already needs the new item in the same unit
  keeps one row with both quantities added up (a clash, though the database allows both rows). In another unit
  both rows stay.
* ``potions.Recipe.result_item``, ``vehicles.VehicleMachinery.item``, ``armory.Item.copied_from`` (copies, plot and
  campaign lore made from it): repointed.
* Its own extensions and brewing effects go with it; the new item keeps its own.
* Texts linking its page (``/armory/items/<id>/``) or MCP document (``/items/<id>.md``) link the new item.
"""

from django.apps import apps
from django.db.models import F


def _add_quantity(kept_pk, dropped):
    RecipeIngredient = apps.get_model("potions", "RecipeIngredient")
    RecipeIngredient.objects.filter(pk=kept_pk).update(
        quantity=F("quantity") + dropped.quantity
    )


def merge_options():
    """The keyword arguments of ``phasesix.merge.merge_objects`` for items."""
    RecipeIngredient = apps.get_model("potions", "RecipeIngredient")
    return {
        "unique": {RecipeIngredient: [("recipe", "ingredient", "unit")]},
        "clash": {RecipeIngredient: _add_quantity},
        "label": lambda item: f"{item.name} ({item.pk})",
    }
