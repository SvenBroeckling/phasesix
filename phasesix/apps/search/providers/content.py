"""Providers of wiki pages, worlds, rules material, spells and pantheon entities.

Each ``visible`` is the queryset of the kind's detail view, so the search finds
exactly what the user could open. Material without its own detail page
(quirks, potions, lineages, ...) is left out.
"""

from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from apps.armory.models import Item, RiotGear, Weapon
from apps.body_modifications.models import BodyModification
from apps.magic.models import BaseSpell
from apps.pantheon.models import Entity
from apps.rules.models import Extension, Foe, FoeAction, FoeFeature, Template
from apps.search.registry import Provider, get, register
from apps.vehicles.models import Vehicle, VehicleMachinery
from apps.worlds.models import WikiPage, World
from apps.worlds.shown import NO_VIEWER
from phasesix.utils import plain_text


def first_paragraph(text):
    """The first non-blank line of Markdown ``text`` as plain text."""
    first = next((line for line in (text or "").splitlines() if line.strip()), "")
    return plain_text(first)


def joined(*parts):
    return " ".join(part for part in parts if part)


def visible_pages(user):
    """Active pages of the worlds ``user`` may view; inactive pages are never found,
    not even by their editors."""
    return WikiPage.objects.visible_to(user).filter(is_active=True)


@register
class WikiPageProvider(Provider):
    kind = "wiki"
    model = WikiPage
    label = _("Wiki page")
    label_plural = _("Wiki")
    icon = "gi-lorc-scroll-unfurled"
    boost = 0.3

    def index_queryset(self):
        # Without the inactive pages nobody finds: so switching a page off or on
        # changes the index, and its subpages follow (``service.index_object``).
        return (
            WikiPage.objects.filter(is_active=True)
            .exclude(world__slug=None)
            .exclude(world__slug="")
            .select_related("world", "parent")
        )

    def document(self, page):
        image = page.get_image()
        context = page.world.name
        if parent := page.active_parent:
            context = f"{context} › {parent.name}"
        return {
            "title": page.name,
            "keywords": page.short_name or "",
            "lead": page.lead_text,
            "body": plain_text(page.text),
            "context": context,
            "url": page.get_absolute_url(),
            "image": image["image"] if image else "",
            "world": page.world_id,
        }

    def visible(self, user, world):
        return visible_pages(user)

    def dependents(self, page):
        # Children show the parent's name and may show its image. Those of an
        # inactive page show the next active one above it (``active_parent``), so
        # go down through the inactive ones; parents may name each other. The foes
        # and entities of the page follow each save (``shows_pages``).
        found, parents = {page.pk}, [page.pk]
        while parents:
            children = dict(
                WikiPage.objects.filter(parent__in=parents)
                .exclude(pk__in=found)
                .values_list("pk", "is_active")
            )
            found.update(children)
            parents = [pk for pk, is_active in children.items() if not is_active]
        return [(self, self.index_queryset().filter(pk__in=found - {page.pk}))]


@register
class WorldProvider(Provider):
    kind = "world"
    model = World
    label = _("World")
    label_plural = _("Worlds")
    icon = "gi-lorc-globe"
    boost = 0.3

    def index_queryset(self):
        return World.objects.exclude(slug=None).exclude(slug="")

    def document(self, world):
        return {
            "title": world.name,
            "keywords": joined(world.brand_name, world.brand_claim),
            "lead": plain_text(world.description_1),
            "body": plain_text(joined(world.description_2, world.description_3)),
            "url": world.get_absolute_url(),
            "image": world.image,
            "world": world.pk,
        }

    def visible(self, user, world):
        return World.objects.visible_to(user)

    def dependents(self, world):
        # Its pages name the world and may fall back to its image.
        pages = get("wiki")
        return [(pages, pages.index_queryset().filter(world=world))]


def brand_extensions(world):
    """The extensions a brand's material detail pages show (``MaterialDetailView``)."""
    if world is not None and world.extension_id is None:
        world = None
    return Extension.objects.for_world(world)


class MaterialProvider(Provider):
    """Rules material with a ``MaterialDetailView``: no homebrew, only the
    brand's extensions and the core."""

    text_fields = ("description",)
    context_field = "type"

    def index_queryset(self):
        return self.model.objects.without_homebrew().select_related(self.context_field)

    def text(self, obj):
        return joined(*(getattr(obj, field) for field in self.text_fields))

    def document(self, obj):
        text = self.text(obj)
        return {
            "title": obj.name,
            "lead": first_paragraph(text),
            "body": plain_text(text),
            "context": str(getattr(obj, self.context_field) or ""),
            "url": obj.get_absolute_url(),
            "image": getattr(obj, "image", "") or "",
        }

    def visible(self, user, world):
        return self.model.objects.without_homebrew().for_extensions(
            brand_extensions(world)
        )


@register
class ItemProvider(MaterialProvider):
    kind = "item"
    model = Item
    label = _("Item")
    label_plural = _("Items")
    icon = "gi-delapouite-holy-hand-grenade"
    text_fields = ("description", "rules")


@register
class WeaponProvider(MaterialProvider):
    kind = "weapon"
    model = Weapon
    label = _("Weapon")
    label_plural = _("Weapons")
    icon = "gi-delapouite-axe-sword"
    text_fields = ("description", "rules")


@register
class ArmorProvider(MaterialProvider):
    kind = "armor"
    model = RiotGear
    label = _("Armor")
    label_plural = _("Armor")
    icon = "gi-lorc-checked-shield"
    text_fields = ("description", "rules")


@register
class BodyModificationProvider(MaterialProvider):
    kind = "body_modification"
    model = BodyModification
    label = _("Body modification")
    label_plural = _("Body modifications")
    icon = "gi-lorc-mechanical-arm"
    text_fields = ("description", "rules", "quote")

    def visible(self, user, world):
        # Only brands with the extension bodymod list body modifications.
        if world is not None and not world.has_extension("bodymod"):
            return self.model.objects.none()
        return super().visible(user, world)


class VehicleMaterialProvider(MaterialProvider):
    """Vehicles and their machinery (VM1): only brands with the extension
    vehicles list them, like their Material pages."""

    def visible(self, user, world):
        if world is not None and not world.has_extension("vehicles"):
            return self.model.objects.none()
        return super().visible(user, world)


@register
class VehicleProvider(VehicleMaterialProvider):
    kind = "vehicle"
    model = Vehicle
    label = _("Vehicle")
    label_plural = _("Vehicles")
    icon = "gi-delapouite-city-car"


@register
class VehicleMachineryProvider(VehicleMaterialProvider):
    kind = "vehicle_machinery"
    model = VehicleMachinery
    label = pgettext_lazy("search kind", "Vehicle machinery")
    label_plural = _("Vehicle machinery")
    icon = "gi-delapouite-toolbox"
    context_field = "kind"

    def index_queryset(self):
        # Its kind (weapon, equipment, armour) is a choice, not a relation.
        return self.model.objects.without_homebrew()

    def document(self, obj):
        data = super().document(obj)
        data["context"] = str(obj.get_kind_display())
        return data


@register
class TemplateProvider(MaterialProvider):
    kind = "template"
    model = Template
    label = _("Character template")
    label_plural = _("Character templates")
    icon = "gi-lorc-flat-star"
    text_fields = ("rules", "quote")
    context_field = "category"

    def index_queryset(self):
        return (
            super()
            .index_queryset()
            .filter(category__allow_for_reputation=True)
            .without_variants()
        )

    def visible(self, user, world):
        # Like the template list: categories that are not for reputation
        # (lineage templates and the like) and variants are not listed.
        return (
            super()
            .visible(user, world)
            .filter(category__allow_for_reputation=True, variant_of=None)
        )


def shows_pages(model):
    """``related`` of a kind that shows its wiki page's text and image while it
    has none of its own (``apps.worlds.shown``): the page decides what it
    shows, and the page's world whether everyone may read it. The index has no
    viewer, so nothing of a private world gets into it."""
    ids = model.objects.values_list("pk", flat=True)
    return {
        WikiPage: lambda page: list(ids.filter(wiki_page=page)),
        World: lambda world: list(ids.filter(wiki_page__world=world)),
    }


@register
class FoeProvider(MaterialProvider):
    kind = "foe"
    model = Foe
    label = _("Foe")
    label_plural = _("Foes")
    icon = "gi-lorc-monster-grasp"
    text_fields = ("motives_and_tactics",)
    # A changed action or feature changes the foe's text.
    related = {
        FoeAction: lambda action: [action.foe_id],
        FoeFeature: lambda feature: [feature.foe_id],
        **shows_pages(Foe),
    }

    def index_queryset(self):
        return (
            super()
            .index_queryset()
            .select_related("wiki_page__world")
            .prefetch_related("foeaction_set", "foefeature_set")
        )

    def text(self, foe):
        rows = (
            *(
                joined(action.name, action.effect)
                for action in foe.foeaction_set.all()
                if not action.is_homebrew
            ),
            *(
                joined(feature.name, feature.description)
                for feature in foe.foefeature_set.all()
                if not feature.is_homebrew
            ),
        )
        return joined(foe.shown_text(NO_VIEWER).plain, super().text(foe), *rows)

    def document(self, foe):
        data = super().document(foe)
        data["lead"] = plain_text(foe.shown_text(NO_VIEWER).plain)
        pictured = foe.shown_image_owner(NO_VIEWER)
        data["image"] = pictured.image if pictured else ""
        data["twin_page"] = foe.wiki_page_id
        return data


@register
class SpellProvider(MaterialProvider):
    kind = "spell"
    model = BaseSpell
    label = _("Spell")
    label_plural = _("Spells")
    icon = "gi-lorc-magic-swirl"
    text_fields = ("rules", "quote")
    context_field = "origin"


@register
class EntityProvider(Provider):
    """Gods and patrons: they have no page of their own and are found as the
    wiki page that describes them."""

    kind = "entity"
    model = Entity
    label = _("Pantheon")
    label_plural = _("Pantheon")
    icon = "gi-lorc-holy-symbol"
    related = shows_pages(Entity)

    def index_queryset(self):
        return Entity.objects.filter(
            is_homebrew=False, wiki_page__isnull=False
        ).select_related("wiki_page__world")

    def document(self, entity):
        page = entity.wiki_page
        text = entity.shown_text(NO_VIEWER).plain
        pictured = entity.shown_image_owner(NO_VIEWER)
        return {
            "title": entity.name,
            "keywords": entity.short_name or "",
            "lead": first_paragraph(text),
            "body": plain_text(text),
            "context": page.world.name,
            "url": page.get_absolute_url(),
            "image": pictured.image if pictured else "",
            "world": page.world_id,
            "twin_page": page.pk,
        }

    def visible(self, user, world):
        return Entity.objects.filter(
            is_homebrew=False, wiki_page__in=visible_pages(user)
        )
