from django.utils.translation import gettext_lazy as _

from apps.armory.models import Item, RiotGear, Weapon, WeaponModification
from apps.body_modifications.models import BodyModification
from apps.homebrew.models import exclude_homebrew
from apps.horror.models import Quirk
from apps.magic.models import BaseSpell, SpellTemplate
from apps.rulebook.models import Chapter
from apps.rules.models import Foe
from apps.rules.models import Template as CharacterTemplate
from phasesix.utils import name_sort_key


def get_appendix_class(name):
    for sc in Appendix.__subclasses__():
        if sc.name == name:
            return sc
    return None


class Appendix:
    name = ""
    title = ""
    chapter_id = ""

    def __init__(self, world_book):
        self.world_book = world_book

    @property
    def included_in_world_book(self):
        return self.get_linked_chapter() in self.world_book.chapters

    def get_linked_chapter(self):
        return Chapter.objects.get(identifier=self.chapter_id)

    def get_queryset(self):
        """The appendix's objects: canon content only (``canon``)."""

    @staticmethod
    def canon(queryset):
        """``queryset`` without homebrew: a campaign's, a character's and plot
        lore may carry the world's extensions, but no rulebook lists them."""
        return exclude_homebrew(queryset)


class TemplatesAppendix(Appendix):
    name = "templates"
    title = _("Character Templates")
    chapter_id = "chapter-create"

    def get_queryset(self):
        """Variants of a lineage stand together: its rules are printed once,
        above the first of them."""
        return self.canon(
            CharacterTemplate.objects.for_world(self.world_book.world)
            .select_related("category", "variant_of")
            .order_by("category", "variant_of_id", "pk")
        )


class WeaponsAppendix(Appendix):
    name = "weapons"
    title = _("Weapons")
    chapter_id = "chapter-gear"

    def get_queryset(self):
        return self.canon(
            Weapon.objects.for_world(self.world_book.world).order_by("type")
        )


class WeaponModificationsAppendix(Appendix):
    name = "weapon_modifications"
    title = _("Weapon Modifications")
    chapter_id = "chapter-gear"

    def get_queryset(self):
        return self.canon(
            WeaponModification.objects.for_world(self.world_book.world).order_by("type")
        )


class RiotGearAppendix(Appendix):
    name = "riot_gear"
    title = _("Armor")
    chapter_id = "chapter-gear"

    def get_queryset(self):
        return self.canon(
            RiotGear.objects.for_world(self.world_book.world).order_by("type")
        )


class ItemsAppendix(Appendix):
    name = "items"
    title = _("Items")
    chapter_id = "chapter-gear"

    def get_queryset(self):
        return self.canon(
            Item.objects.for_world(self.world_book.world).order_by("type")
        )


class SpellsAppendix(Appendix):
    name = "spells"
    title = _("Spells")
    chapter_id = "chapter-magic"

    def get_queryset(self):
        # Distinct: a spell in two of the world's extensions joins twice.
        return self.canon(
            BaseSpell.objects.for_world(self.world_book.world)
            .distinct()
            .order_by("origin")
        )


class SpellTemplatesAppendix(Appendix):
    name = "spell_templates"
    title = _("Spell Templates")
    chapter_id = "chapter-magic"

    def get_queryset(self):
        return self.canon(
            SpellTemplate.objects.for_world(self.world_book.world)
            .distinct()
            .order_by("category")
        )


class QuirksAppendix(Appendix):
    name = "quirks"
    title = _("Quirks")
    chapter_id = "chapter-horror"

    def get_queryset(self):
        return self.canon(Quirk.objects.all())


class BodyModificationsAppendix(Appendix):
    name = "body_modifications"
    title = _("Body Modifications")
    chapter_id = "chapter-body_modifications"

    def get_queryset(self):
        return self.canon(BodyModification.objects.all())


class FoesAppendix(Appendix):
    name = "foes"
    title = _("Foes")
    chapter_id = "chapter-combat"

    #: A role's place in the order: as ``Foe.Role`` lists them, no role last.
    ROLE_ORDER = {value: index for index, value in enumerate(Foe.Role.values)}

    def get_queryset(self):
        """The world's canon foes as a list, with what each block shows
        (``Foe.AS_DICT_PREFETCH``: type, resistances, weaknesses, actions,
        extensions, features, protection).

        Sorted by type, then tier (foes without one last), then role in the
        order of ``Foe.Role`` (no role last), then name; type and name by
        ``name_sort_key`` in the active language, as the dump sorts them.
        """
        foes = self.canon(
            Foe.objects.for_extensions(self.world_book.world.extension)
        ).distinct()
        return sorted(
            foes.select_related("type").prefetch_related(*Foe.AS_DICT_PREFETCH),
            key=self.sort_key,
        )

    @classmethod
    def sort_key(cls, foe):
        return (
            name_sort_key(foe.type.name),
            foe.type_id,
            foe.tier is None,
            foe.tier or 0,
            cls.ROLE_ORDER.get(foe.role, len(cls.ROLE_ORDER)),
            name_sort_key(foe.name),
            foe.pk,
        )
