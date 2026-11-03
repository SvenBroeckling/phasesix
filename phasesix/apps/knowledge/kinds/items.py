"""Items: their values, their image and homebrew items of campaigns,
characters and master plots.

Whoever may change an item (:func:`may_write`: the creator of a homebrew
item or a superuser, for plot lore also the master's editors) writes its
values, its German and English text and its image. Homebrew items are
created like in the homebrew dialogs of the site: the game master creates
them for the campaign in ``/campaigns/<slug>/items/``, whoever may edit a
character creates them for the character in
``/characters/<slug>/homebrew-items/``. A character's homebrew item also
belongs to its campaign, as on the sheet, so its sheet offers it to add. The
editors of a master plot create its plot lore items in
``/plots/<id>/items/``.
"""

import math
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import translation

from apps.armory.models import RARITY_CHOICES, Item, ItemType
from apps.campaigns.models import Campaign
from apps.homebrew.models import make_lore
from apps.knowledge.docs import (
    LANGUAGES,
    Doc,
    Entry,
    assign,
    check_ranges,
    document,
    image_url,
    index,
    link,
    participated_campaigns,
    save_image,
    searcher,
)
from apps.knowledge.kinds.data import (
    _campaign_ref,
    _short,
    _world_ref,
    editable_plots,
    listed_characters,
    readable_character,
)
from apps.knowledge.kinds.foes import _choice, _choice_hint, _fill_fallback, _names
from apps.knowledge.kinds.plots import LoreList, lore_extensions
from apps.knowledge.kinds.world import matching, untranslated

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
items list. Only the creator changes a homebrew item."""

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
# Decimal(max_digits=6, decimal_places=2) in the database.
MAX_AMOUNT = Decimal("9999.99")
AMOUNTS = ("weight", "price")

IMAGE_SLOTS = ["main"]


def may_write(item, user):
    """Whether ``user`` may change ``item`` and its image.

    A curator who accepts a homebrew item keeps its ``created_by``; only a
    superuser changes core items, so they stay as reviewed. Plot lore belongs
    to its master plot, so whoever may edit the master changes it too.
    """
    if user.is_superuser:
        return True
    if item.is_lore and item.homebrew_plot.may_edit(user):
        return True
    return item.is_homebrew and item.created_by_id == user.pk


def visible_items(user):
    """Core items, homebrew of participated campaigns and listed characters,
    the plot lore of the master plots ``user`` may edit, own."""
    lore = Item.objects.lore().filter(homebrew_plot__in=editable_plots(user))
    return (
        Item.objects.filter(
            Q(is_homebrew=False)
            | Q(is_homebrew=True, homebrew_campaign__in=participated_campaigns(user))
            | Q(is_homebrew=True, homebrew_character__in=listed_characters(user))
            | Q(pk__in=lore.values("pk"))
            | Q(created_by=user)
        )
        .select_related("type")
        .distinct()
    )


def readable_item(user, pk):
    item = get_object_or_404(Item.objects.select_related("type"), pk=pk)
    if not visible_items(user).filter(pk=item.pk).exists():
        raise Http404("No such item.")
    return item


def editable_item(user, pk, message="You may not edit this item."):
    item = readable_item(user, pk)
    if not may_write(item, user):
        raise PermissionDenied(message)
    return item


def item_entry(item):
    return Entry(
        link("item", id=item.pk),
        item.name,
        f"{item.type}"
        + (f": {_short(item.description, 120)}" if item.description else ""),
    )


def rarity_choices():
    return ", ".join(f"{code} ({label})" for code, label in RARITY_CHOICES)


def item_fields():
    """``ITEM_FIELDS`` with the current type and rarity choices."""
    return ITEM_FIELDS | {
        "type": _choice_hint(ITEM_FIELDS["type"], ItemType.objects.all()),
        "rarity": f"{ITEM_FIELDS['rarity']} Choices: {rarity_choices()}.",
    }


def _rarity(value):
    """The rarity code of ``value``, a code or a name in any language."""
    if isinstance(value, str):
        text = value.strip().lower()
        for code, label in RARITY_CHOICES:
            names = {code}
            for lang in LANGUAGES:
                with translation.override(lang):
                    names.add(str(label).lower())
            if text in names:
                return code
    raise ValidationError(
        f"rarity: no choice '{value}'; use a code or name of: {rarity_choices()}"
    )


def _amount(name, value):
    """``value`` of ``weight`` or ``price`` as a ``Decimal`` with two places."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{name}: expected a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValidationError(f"{name}: expected a number")
    # str() keeps 0.1 from turning into the float's long binary expansion.
    amount = Decimal(str(value))
    if not 0 <= amount <= MAX_AMOUNT or amount != round(amount, 2):
        raise ValidationError(
            f"{name}: must be from 0 to {MAX_AMOUNT}, with at most two decimals"
        )
    return amount.quantize(Decimal("0.01"))


def _assign_item(item, fields):
    """Write ``fields`` (see ``ITEM_FIELDS``) to ``item``; the caller saves."""
    unknown = sorted(set(fields) - set(ITEM_FIELDS))
    if unknown:
        raise ValidationError(
            f"unknown field '{unknown[0]}'; writable: {', '.join(ITEM_FIELDS)}"
        )
    fields = dict(fields)
    special = {
        name: fields.pop(name)
        for name in ("type", "rarity", *AMOUNTS)
        if name in fields
    }
    if "type" in special:
        item.type = _choice(ItemType.objects.all(), special["type"], "type")
    if "rarity" in special:
        item.rarity = _rarity(special["rarity"])
    for name in AMOUNTS:
        if name in special:
            setattr(item, name, _amount(name, special[name]))
    assign(item, fields, tuple(ITEM_FIELDS), ITEM_TRANSLATED)
    check_ranges(item, fields, ITEM_RANGES)


def _create_item(user, fields, extensions, campaign=None, character=None, plot=None):
    """A new homebrew item of ``campaign`` and/or ``character``, or lore of the
    master ``plot``; returns its path."""
    if "type" not in fields:
        raise ValidationError(
            f"type: required; use a name or id of: {_names(ItemType.objects.all())}"
        )
    item = Item(
        created_by=user,
        is_homebrew=True,
        homebrew_campaign=campaign,
        homebrew_character=character,
        weight=1,
        price=10,
    )
    if plot is not None:
        make_lore(item, plot, save=False)
    _assign_item(item, fields)
    _fill_fallback(item, ("name",))
    item.save()
    item.extensions.set(extensions)
    return link("item", id=item.pk)


def _homebrew_owner(item, user):
    """The frontmatter ``campaign`` and ``character``, or ``plot``, of a homebrew item."""
    if item.is_lore:
        return {"plot": link("plot", plot=item.homebrew_plot_id)}
    character = item.homebrew_character
    if character is not None and not character.may_view_sheet(user):
        character = None
    return {
        "campaign": _campaign_ref(item.homebrew_campaign, user),
        "character": link("character", slug=character.slug) if character else None,
    }


def _resource(item):
    """The site page of ``item``: the material page, or its owner's for homebrew."""
    if not item.is_homebrew:
        return item.get_absolute_url()
    if item.is_lore:
        return item.homebrew_plot.get_editor_url()
    owner = item.homebrew_campaign or item.homebrew_character
    return owner.get_absolute_url() if owner else None


class ItemDoc(Doc):
    def read(self):
        item = readable_item(self.user, self.id)
        editable = may_write(item, self.user)
        values = {
            "rarity": f"{item.get_rarity_display()} ({item.rarity})",
            "weight": item.weight,
            "price": item.price,
            "concealment": item.concealment,
            "charges": item.charges,
            "is container": "yes" if item.is_container else "no",
        }
        lines = [
            f"* {name}: {value}" for name, value in values.items() if value is not None
        ]
        body = "\n\n".join(
            [
                item.description or "",
                "## Values\n\n"
                + ("" if editable else "Read-only.\n\n")
                + "\n".join(lines),
            ]
        )
        return document(
            "item",
            item.name,
            body,
            description=_short(item.description),
            resource=_resource(item),
            editable=editable,
            fields=item_fields() if editable else {},
            image=image_url(item.image),
            image_slots=IMAGE_SLOTS if editable else None,
            lang=self.ctx.lang,
            untranslated=untranslated(item, ITEM_TRANSLATED) if editable else None,
            item_type=item.type.name,
            world=_world_ref(item.extensions.all(), self.user),
            is_homebrew=item.is_homebrew,
            **(_homebrew_owner(item, self.user) if item.is_homebrew else {}),
        )

    def write(self, fields):
        item = editable_item(self.user, self.id)
        _assign_item(item, fields)
        item.save()
        return link("item", id=item.pk)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        item = editable_item(self.user, self.id)
        if slot not in IMAGE_SLOTS:
            raise ValidationError(
                f"Unknown image slot '{slot}'; image_slots: {', '.join(IMAGE_SLOTS)}."
            )
        save_image(item, image, copyright=copyright, copyright_url=copyright_url)
        return image_url(item.image)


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
        items = visible_items(self.user).filter(
            pk__in=Item.objects.homebrew(campaign=campaign)
        )
        entries = sorted(map(item_entry, items), key=lambda e: e.title.lower())
        intro = (
            f"Homebrew items of [{campaign.name}]"
            f"({link('campaign', slug=campaign.slug)})."
        )
        if campaign.may_edit(self.user):
            intro += _create_hint("for the campaign")
        return index(
            f"{campaign.name}: homebrew items", {"Items": entries}, intro=intro
        )

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may create items here.")
        return _create_item(
            self.user, fields, campaign.extensions.all(), campaign=campaign
        )


class CharacterItemsIndex(Doc):
    """The character's homebrew items; whoever may edit it creates one here."""

    def read(self):
        character = readable_character(self.user, self.character)
        items = visible_items(self.user).filter(
            pk__in=Item.objects.homebrew(character=character)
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
        return _create_item(
            self.user,
            fields,
            character.extensions.all(),
            campaign=character.pc_or_npc_campaign,
            character=character,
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


@searcher
def search_items(ctx, query):
    """Items ``ctx.user`` may read: name matches first, then description matches."""
    items = visible_items(ctx.user)
    by_name = matching("name", query)
    lang = translation.get_language()
    yield from map(item_entry, items.filter(by_name).order_by(f"name_{lang}")[:30])
    by_text = items.filter(matching("description", query)).exclude(by_name)
    yield from map(item_entry, by_text.order_by(f"name_{lang}")[:30])


patterns = [
    path("items/<int:id>.md", ItemDoc, name="item"),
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
