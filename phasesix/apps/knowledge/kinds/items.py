"""Items: their values, their image and homebrew items of campaigns,
characters and master plots.

Whoever may change an item (``rules_objects.may_write``: a superuser for
core items; for homebrew the campaign's game master, staff and its creator
while they may still edit its character; for plot lore the master's editors)
writes its values, its German and English text and its image. The item's
document and writing are the shared ones of ``rules_objects`` (``ITEM``).
Homebrew items are created like in the homebrew dialogs of the site: the
game master creates
them for the campaign in ``/campaigns/<slug>/items/``, whoever may edit a
character creates them for the character in
``/characters/<slug>/homebrew-items/``. A character's homebrew item also
belongs to its campaign, as on the sheet, so its sheet offers it to add. The
editors of a master plot create its plot lore items in
``/plots/<id>/items/``.
"""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.urls import path

from apps.armory.models import RARITY_CHOICES, Item, ItemType
from apps.campaigns.models import Campaign
from apps.knowledge.docs import Doc, index, link
from apps.knowledge.kinds.data import (
    HIDDEN_HOMEBREW_NOTE,
    readable_character,
)
from apps.knowledge.kinds.foes import _names
from apps.knowledge.kinds.plots import LoreList, lore_extensions
from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    code_names,
    create_object,
    editable_object,
    everything,
    object_entry,
    object_patterns,
    object_searcher,
    readable_object,
    visible_objects,
)

PROMPT_NOTES = """\
Items: an item document (/items/<id>.md) has a name and a description in \
German and English, game values and an image in slot `main`. Create a \
homebrew item as game master for your campaign by writing to \
/campaigns/<slug>/items/, or for a character you may edit by writing to \
/characters/<slug>/homebrew-items/ (it also belongs to the character's \
campaign). A master plot's own items are its plot lore: create them by \
writing to /plots/<id>/items/. Search for an existing item before you create \
one. Write the \
name and description with lang="de", then write the item's path again \
with lang="en", and upload its image. A new item is not given to anyone: \
add it to a character by writing {"id": <item id>} to the character's \
items list. A homebrew item is changed by the campaign's game master, and by its creator while they may still edit the character it was made for."""

ITEM_FIELDS = {
    "name": "The item's name.",
    "description": "What the item is and does, as Markdown.",
    "type": "The item type, by name or id.",
    "rarity": "The rarity, by code or name.",
    "weight": "Weight in kg, 0 to 9999.99.",
    "price": "The price, 0 to 9999.99, as in the rules' item lists.",
    "concealment": "How well it can be hidden, 0 to 100.",
    "charges": "Charges of a chargeable item, 0 to 1000, or null.",
    "is_container": "true if the item can hold other items.",
}
ITEM_TRANSLATED = ("name", "description")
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
    choices={"type": everything(ItemType)},
    codes={"rarity": RARITY_CHOICES},
    ranges=ITEM_RANGES,
    required=("name", "type"),
    defaults={"weight": 1, "price": 10},
    category_key="item_type",
    values=item_values,
    related=("type",),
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


def _create_item(
    user, fields, extensions, campaign=None, character=None, plot=None, visible=True
):
    """A new homebrew item of ``campaign`` and/or ``character``, or lore of the
    master ``plot``; returns its path (``rules_objects.create_object``).

    ``visible`` is its ``visible_to_players`` unless the game master of
    ``campaign`` writes the field ``visible_to_players``: hidden for the
    campaign's list and for an NPC, shown for a player character (brewed for
    it, so shown to the group anyway)."""
    return create_object(
        ITEM,
        user,
        fields,
        extensions=extensions,
        campaign=campaign,
        character=character,
        plot=plot,
        visible=visible,
    )


class ItemDoc(ObjectDoc):
    spec = ITEM


def _create_hint(where):
    return (
        f" Write here to create a homebrew item {where} with the fields of an "
        "item document (name and type required; types: "
        f"{_names(ItemType.objects.all())}; rarities: {rarity_choices()}). "
        "The result is "
        "its path: write it again with the other language and upload its "
        'image there. Add it to a character by writing {"id": <item id>} to '
        "the character's items list."
    )


class CampaignItemsIndex(Doc):
    """The campaign's homebrew items; the game master creates one by writing here."""

    def get_campaign(self):
        campaign = get_object_or_404(Campaign, slug=self.campaign)
        if not campaign.may_view(self.user):
            raise PermissionDenied("You may not view this campaign.")
        return campaign

    def read(self):
        campaign = self.get_campaign()
        # All of it for the game master, marked where players do not see it;
        # the rest only what players see.
        items = (
            Item.objects.homebrew_seen_by(campaign, self.user)
            .filter(pk__in=visible_items(self.user).values("pk"))
            .select_related("type")
        )
        if campaign.may_edit(self.user):
            items = items.with_player_visibility(campaign)
        entries = sorted(map(item_entry, items), key=lambda e: e.title.lower())
        intro = (
            f"Homebrew items of [{campaign.name}]"
            f"({link('campaign', slug=campaign.slug)})."
        )
        if campaign.may_edit(self.user):
            intro += _create_hint("for the campaign") + (
                " A new item is hidden from the players until you show it: "
                "write visible_to_players: true with it, or to its document "
                "later. " + HIDDEN_HOMEBREW_NOTE
            )
        return index(
            f"{campaign.name}: homebrew items", {"Items": entries}, intro=intro
        )

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may create items here.")
        # Made through the MCP, mostly for the plot (treasure, keys): hidden
        # from players until the game master shows it, like the foe list's.
        return _create_item(
            self.user,
            fields,
            campaign.extensions.all(),
            campaign=campaign,
            visible=False,
        )


class CharacterItemsIndex(Doc):
    """The character's homebrew items; whoever may edit it creates one here."""

    def read(self):
        character = readable_character(self.user, self.character)
        # A character's homebrew alone has no players to hide it from; what
        # its campaign's players may not see visible_items leaves out.
        items = visible_items(self.user).filter(
            pk__in=Item.objects.homebrew(character=character, secrets=True)
        )
        entries = sorted(map(item_entry, items), key=lambda e: e.title.lower())
        intro = (
            f"Homebrew items made for [{character.name}]"
            f"({link('character', slug=character.slug)})."
        )
        if character.may_edit(self.user):
            intro += _create_hint("for the character")
        return index(
            f"{character.name}: homebrew items", {"Items": entries}, intro=intro
        )

    def write(self, fields):
        character = readable_character(self.user, self.character)
        if not character.may_edit(self.user):
            raise PermissionDenied("You may not create items for this character.")
        # An NPC's homebrew is plot-side material: hidden from players at
        # first, like what the game master makes for the plot.
        return _create_item(
            self.user,
            fields,
            character.extensions.all(),
            campaign=character.pc_or_npc_campaign,
            character=character,
            visible=not character.is_plot_character,
        )


class PlotItemsIndex(LoreList):
    """``/plots/<id>/items/index.md``: the master's lore items; writing creates one."""

    campaign_list = "campaign-items"

    def read(self):
        plot = self.master()
        items = Item.objects.lore(plot).select_related("type")
        entries = sorted(map(item_entry, items), key=lambda e: e.title.lower())
        intro = (
            f"Plot lore items of [{plot.name}]({link('plot', plot=plot.pk)}): "
            "the master plot's own items. Campaigns that adopt the plot get "
            "their own copies. Elements cannot link items; name them in the "
            "element's text."
        ) + _create_hint("as plot lore")
        return index(f"{plot.name}: plot items", {"Items": entries}, intro=intro)

    def write(self, fields):
        plot = self.master()
        return _create_item(self.user, fields, lore_extensions(plot), plot=plot)


search_items = object_searcher(ITEM)


patterns = [
    *object_patterns(ITEM, ItemDoc),
    path(
        "campaigns/<slug:campaign>/items/index.md",
        CampaignItemsIndex,
        name="campaign-items",
    ),
    path(
        "characters/<slug:character>/homebrew-items/index.md",
        CharacterItemsIndex,
        name="character-homebrew-items",
    ),
    path("plots/<int:plot>/items/index.md", PlotItemsIndex, name="plot-items"),
]
