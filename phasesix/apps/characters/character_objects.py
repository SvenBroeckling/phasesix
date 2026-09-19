from decimal import Decimal

from django.http import Http404
from django.utils.translation import get_language

from apps.armory.models import (
    Item,
    ItemType,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponType,
)
from apps.body_modifications.models import (
    BodyModification,
    BodyModificationSocketLocation,
    BodyModificationType,
    SocketLocation,
)
from apps.homebrew.forms import (
    CreateBaseSpellForm,
    CreateBodyModificationForm,
    CreateBodyModificationLocationFormSet,
    CreateFoeActionFormSet,
    CreateFoeForm,
    CreateItemForm,
    CreateLanguageForm,
    CreateQuirkForm,
    CreateQuirkModifierFormSet,
    CreateRecipeForm,
    CreateRiotGearForm,
    CreateRiotGearProtectionFormSet,
    CreateTemplateForm,
    CreateTemplateModifierFormSet,
    CreateWeaponForm,
    CreateWeaponKeywordFormSet,
)
from apps.horror.models import Quirk, QuirkCategory
from apps.magic.models import BaseSpell, SpellOrigin
from apps.potions.models import Recipe, RecipeCategory
from apps.rules.models import (
    Extension,
    Foe,
    FoeType,
    Template,
    TemplateCategory,
    filter_for_extensions,
)
from apps.worlds.models import Language, LanguageGroup


def get_character_object_class(object_type):
    for cls in CharacterObject.__subclasses__():
        if cls.object_type == object_type:
            return cls
    raise Http404(f"Unknown object type: {object_type}")


class CharacterObject:
    model = None
    child_model = None
    object_type = None
    homebrew_form_class = None
    homebrew_formset_class = None

    def get_price(self, pk):
        """Default price for non-priced objects is 0."""
        return 0

    def __init__(self, request, character, campaign=None, omit_category_qs=False):
        self.character = character
        self.campaign = campaign
        self.request = request
        self.omit_category_qs = omit_category_qs

    @property
    def character_or_campaign(self):
        return self.character or self.campaign

    @property
    def category_qs(self):
        if self.omit_category_qs:
            return self.model.objects.none()
        return self.get_category_qs()

    def get_category_qs(self):
        try:
            qs = self.model.objects.for_extensions(
                self.character_or_campaign.extensions
            )
        except AttributeError:  # model without extensions
            qs = self.model.objects.all()

        return qs.filter(
            id__in=[
                category.id
                for category in qs
                if filter_for_extensions(
                    category.child_item_qs(), self.get_extension_qs()
                ).exists()
            ]
        ).distinct()

    def get_homebrew_qs(self):
        return self.child_model.objects.homebrew(
            character=self.character, campaign=self.campaign
        )

    def get_extension_qs(self):
        if self.character_or_campaign is None:
            return Extension.objects.for_world(self.request.world)
        if not self.character_or_campaign.extensions.exists():
            return Extension.objects.for_world(self.request.world)
        return self.character_or_campaign.extensions.all()

    def remove(self, pk):
        raise NotImplementedError("Remove method not implemented")

    def add(self, pk):
        raise NotImplementedError("Add method not implemented")

    @property
    def homebrew_form(self):
        if not self.homebrew_form_class:
            return None
        if self.character is None and self.campaign is None:
            return None
        return self.homebrew_form_class(
            character=self.character,
            campaign=self.campaign,
            request=self.request,
        )

    @property
    def homebrew_formset(self):
        if not self.homebrew_formset_class:
            return None
        return self.homebrew_formset_class()


class WeaponObject(CharacterObject):
    object_type = "weapon"
    model = WeaponType
    child_model = Weapon
    homebrew_form_class = CreateWeaponForm
    homebrew_formset_class = CreateWeaponKeywordFormSet

    def get_price(self, pk):
        return Weapon.objects.get(id=pk).price

    def remove(self, pk):
        self.character.characterweapon_set.filter(id=pk).delete()

    def add(self, pk):
        obj = Weapon.objects.get(id=pk)
        self.character.characterweapon_set.create(weapon=obj)


class ItemObject(CharacterObject):
    object_type = "item"
    model = ItemType
    child_model = Item
    homebrew_form_class = CreateItemForm
    homebrew_formset_class = None

    def get_price(self, pk):
        return Item.objects.get(id=pk).price

    def remove(self, pk):
        item = Item.objects.get(id=pk)
        if self.character.characteritem_set.filter(item=item).exists():
            ci = self.character.characteritem_set.filter(item=item).latest("id")
            if ci.quantity > 1:
                ci.quantity -= 1
                ci.save()
            else:
                ci.delete()

    def add(self, pk):
        item = Item.objects.get(id=pk)
        if (
            self.character.characteritem_set.filter(item=item).exists()
            and not item.is_container
        ):
            ci = self.character.characteritem_set.filter(item=item).latest("id")
            ci.quantity += 1
            ci.save()
        else:
            self.character.characteritem_set.create(item=item)


class RiotGearObject(CharacterObject):
    object_type = "riot_gear"
    model = RiotGearType
    child_model = RiotGear
    homebrew_form_class = CreateRiotGearForm
    homebrew_formset_class = CreateRiotGearProtectionFormSet

    def get_price(self, pk):
        return RiotGear.objects.get(id=pk).price

    def remove(self, pk):
        self.character.characterriotgear_set.filter(id=pk).delete()

    def add(self, pk):
        obj = RiotGear.objects.get(id=pk)
        self.character.characterriotgear_set.create(riot_gear=obj)


class SpellObject(CharacterObject):
    object_type = "spell"
    model = SpellOrigin
    child_model = BaseSpell
    homebrew_form_class = CreateBaseSpellForm
    homebrew_formset_class = None

    def get_category_qs(self):
        if self.character:
            return self.character.unlocked_spell_origins
        return SpellOrigin.objects.all()

    def remove(self, pk):
        self.character.characterspell_set.filter(id=pk).delete()

    def add(self, pk):
        obj = BaseSpell.objects.get(id=pk)
        self.character.characterspell_set.create(spell=obj)


class TemplateObject(CharacterObject):
    object_type = "template"
    model = TemplateCategory
    child_model = Template
    homebrew_form_class = CreateTemplateForm
    homebrew_formset_class = CreateTemplateModifierFormSet

    def get_category_qs(self):
        return super().get_category_qs().filter(allow_for_reputation=True)

    def remove(self, pk):
        self.character.charactertemplate_set.filter(id=pk).delete()

    def add(self, pk):
        template = Template.objects.get(id=pk)
        if template.cost <= self.character.reputation_available:
            self.character.add_template(template)
        else:
            raise ValueError()


class QuirkObject(CharacterObject):
    object_type = "quirk"
    model = QuirkCategory
    child_model = Quirk
    homebrew_form_class = CreateQuirkForm
    homebrew_formset_class = CreateQuirkModifierFormSet

    def remove(self, pk):
        # pk refers to CharacterQuirk.id
        self.character.characterquirk_set.filter(id=pk).delete()

    def add(self, pk):
        obj = Quirk.objects.get(id=pk)
        self.character.add_quirk(obj)


class LanguageObject(CharacterObject):
    object_type = "language"
    model = LanguageGroup
    child_model = Language
    homebrew_form_class = CreateLanguageForm
    homebrew_formset_class = None

    def get_category_qs(self):
        """The world extension overides the epoch extensions, if present."""
        qs = super().get_category_qs()
        world_extension = self.character_or_campaign.extensions.filter(type="w").first()
        if world_extension and world_extension.exclusive_languages:
            qs = qs.filter(language__extensions__type="w")
        return qs.order_by(f"name_{get_language()}")

    def remove(self, pk):
        self.character.characterlanguage_set.filter(id=pk).delete()

    def add(self, pk):
        language = Language.objects.get(id=pk)
        self.character.characterlanguage_set.get_or_create(language=language)


class BodyModificationObject(CharacterObject):
    object_type = "body_modification"
    model = BodyModificationType
    child_model = BodyModification
    homebrew_form_class = CreateBodyModificationForm
    homebrew_formset_class = CreateBodyModificationLocationFormSet

    def remove(self, pk):
        self.character.characterbodymodification_set.filter(id=pk).delete()

    def add(self, pk):
        obj = BodyModification.objects.get(id=pk)
        socket_location = SocketLocation.objects.get(
            id=self.request.POST.get("socket_location_pk")
        )
        bm_socket_location = BodyModificationSocketLocation.objects.get(
            body_modification=obj, socket_location=socket_location
        )

        self.character.characterbodymodification_set.create(
            body_modification=obj,
            socket_location=socket_location,
            socket_amount=bm_socket_location.socket_amount,
        )


class FoeObject(CharacterObject):
    object_type = "foe"
    model = FoeType
    child_model = Foe
    homebrew_form_class = CreateFoeForm
    homebrew_formset_class = CreateFoeActionFormSet

    def remove(self, pk):
        self.character.characterfoe_set.filter(id=pk).delete()

    def add(self, pk):
        foe = Foe.objects.get(id=pk)
        self.character.characterfoe_set.create(
            foe=foe, health=foe.health, max_health=foe.health
        )


class RecipeObject(CharacterObject):
    object_type = "recipe"
    model = RecipeCategory
    child_model = Recipe
    homebrew_form_class = CreateRecipeForm

    def get_price(self, pk):
        return Decimal(0)

    def remove(self, pk):
        self.character.characterrecipe_set.filter(id=pk).delete()

    def add(self, pk):
        obj = Recipe.objects.get(id=pk)
        self.character.characterrecipe_set.get_or_create(recipe=obj)
