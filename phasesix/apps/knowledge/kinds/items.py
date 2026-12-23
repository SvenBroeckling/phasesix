"""Items: their values, their image and homebrew items of campaigns,
characters and master plots.

Whoever may change an item (``rules_objects.may_write``: a superuser for
core items; for homebrew the campaign's game master, staff and its creator
while they may still edit its character; for plot lore the master's editors)
writes its values, its German and English text and its image. The item's
document, writing and homebrew lists are the shared ones of
``rules_objects`` (``ITEM``). Homebrew items are created like in the homebrew
dialogs of the site: the game master creates them for the campaign in
``/campaigns/<slug>/items/``, whoever may edit a character creates them for
the character in ``/characters/<slug>/homebrew-items/``. A character's
homebrew item also belongs to its campaign, as on the sheet, so its sheet
offers it to add. The editors of a master plot create its plot lore items in
``/plots/<id>/items/``.
"""

from apps.armory.models import RARITY_CHOICES, Item, ItemType
from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    canon_list_patterns,
    code_names,
    editable_object,
    everything,
    homebrew_list_patterns,
    object_entry,
    object_patterns,
    object_searcher,
    readable_object,
    visible_objects,
)

PROMPT_NOTES = """\
Items: an item document (/items/<id>.md) has a name, a description and \
rules in German and English, game values and an image in slot `main`. Create a \
homebrew item as game master for your campaign by writing to \
/campaigns/<slug>/items/, or for a character you may edit by writing to \
/characters/<slug>/homebrew-items/ (it also belongs to the character's \
campaign). A master plot's own items are its plot lore: create them by \
writing to /plots/<id>/items/. Search for an existing item before you create \
one. Write the \
name, description and rules with lang="de", then write the item's path again \
with lang="en", and upload its image. A new item is not given to anyone: \
add it to a character by writing {"id": <item id>} to the character's \
items list. A homebrew item is changed by the campaign's game master, and by its creator while they may still edit the character it was made for."""

ITEM_FIELDS = {
    "name": "The item's name.",
    "description": "What the item is, as Markdown.",
    "rules": "What the item does in the rules, beyond its values, as Markdown.",
    "type": "The item type, by name or id.",
    "rarity": "The rarity, by code or name.",
    "weight": "Weight in kg, 0 to 9999.99.",
    "price": "The price, 0 to 9999.99, as in the rules' item lists.",
    "concealment": "How well it can be hidden, 0 to 100.",
    "charges": "Charges of a chargeable item, 0 to 1000, or null.",
    "is_container": "true if the item can hold other items.",
}
ITEM_TRANSLATED = ("name", "description", "rules")
ITEM_RANGES = {"concealment": (0, 100), "charges": (0, 1000)}


def item_values(item):
    return {
        "rarity": f"{item.get_rarity_display()} ({item.rarity})",
        "weight": item.weight,
        "price": item.price,
        "concealment": item.concealment,
        "charges": item.charges,
        "is container": "yes" if item.is_container else "no",
    }


ITEM = ObjectSpec(
    key="item",
    segment="items",
    model=Item,
    singular="item",
    fields=ITEM_FIELDS,
    translated=ITEM_TRANSLATED,
    sections=("rules",),
    choices={"type": everything(ItemType)},
    codes={"rarity": RARITY_CHOICES},
    ranges=ITEM_RANGES,
    required=("name", "type"),
    defaults={"weight": 1, "price": 10},
    category_key="item_type",
    values=item_values,
    related=("type",),
    plural="items",
    relation="items",
)


def visible_items(user):
    """The items ``user`` reads (``rules_objects.visible_objects``)."""
    return visible_objects(Item, user).select_related("type")


def readable_item(user, pk):
    return readable_object(ITEM, user, pk)


def editable_item(user, pk):
    return editable_object(ITEM, user, pk)


def item_entry(item):
    return object_entry(ITEM, item)


def rarity_choices():
    return code_names(RARITY_CHOICES)


class ItemDoc(ObjectDoc):
    spec = ITEM


search_items = object_searcher(ITEM)


patterns = [
    *object_patterns(ITEM, ItemDoc),
    # /campaigns/<slug>/items/, /characters/<slug>/homebrew-items/ and
    # /plots/<id>/items/ (rules_objects.homebrew_list_patterns).
    *homebrew_list_patterns(ITEM),
    *canon_list_patterns(ITEM),
]
