from django.utils.translation import gettext_lazy as _

from apps.armory.models import Item, RiotGear, Weapon, WeaponModification
from apps.body_modifications.models import BodyModification
from apps.homebrew.models import exclude_homebrew
from apps.horror.models import Quirk
from apps.magic.models import BaseSpell, SpellTemplate
from apps.rulebook.models import Chapter
from apps.rules.models import Foe
from apps.rules.models import Template as CharacterTemplate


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
        return self.canon(
            CharacterTemplate.objects.for_world(self.world_book.world).order_by(
                "category"
            )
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
        return self.canon(BaseSpell.objects.order_by("origin"))


class SpellTemplatesAppendix(Appendix):
    name = "spell_templates"
    title = _("Spell Templates")
    chapter_id = "chapter-magic"

    def get_queryset(self):
        return self.canon(SpellTemplate.objects.order_by("category"))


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

    def get_queryset(self):
        return self.canon(
            Foe.objects.for_extensions(self.world_book.world.extension).order_by("type")
        )
