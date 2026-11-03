import math
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.armory.models import (
    CurrencyMapUnit,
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
from apps.homebrew.models import exclude_homebrew, lore_plot_of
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


@dataclass
class Budget:
    """What a character can spend in the object modal, e.g. reputation or money.

    ``spend_action`` is the POST ``action`` that costs something ("add" for
    templates, "buy" for gear, where "add" stays free). ``blocks_card`` dims the
    whole card when it is unaffordable, which only makes sense when the card has
    no free way to add the object.
    """

    available: int
    label: str
    unit: str
    icon: str
    unaffordable_label: str
    # "{missing}" is replaced in the browser by the missing amount and unit.
    missing_template: str
    spend_action: str = "add"
    blocks_card: bool = True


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

    def get_budget(self):
        """The resource the character spends on these objects, or None."""
        return None

    def get_cost(self, obj):
        """What ``obj`` costs in units of the budget."""
        return 0

    @cached_property
    def budget(self):
        if self.character is None:
            return None
        return self.get_budget()

    def get_owned_ids(self):
        """Ids of the objects the character already has, for types that can be
        added only once (templates, quirks, ...). None means "add as often as you like".
        """
        return None

    @cached_property
    def owned_ids(self):
        if self.character is None:
            return None
        return self.get_owned_ids()

    def is_owned(self, pk):
        if self.owned_ids is None:
            return False
        try:
            return int(pk) in self.owned_ids
        except (TypeError, ValueError):
            return False

    def __init__(self, request, character, campaign=None, omit_category_qs=False):
        self.character = character
        self.campaign = campaign
        self.request = request
        self.omit_category_qs = omit_category_qs
        self._objects = {}  # get_object's catalog objects by pk

    @property
    def character_or_campaign(self):
        return self.character or self.campaign

    @property
    def category_qs(self):
        if self.omit_category_qs:
            return self.model.objects.none()
        return self.get_category_qs()

    def get_category_candidates(self):
        """The categories the character may draw from, empty ones included.

        Subclasses narrow them here; ``get_category_qs`` drops the empty
        ones for the picker, ``catalog`` needs no such check.
        """
        try:
            return self.model.objects.for_extensions(
                self.character_or_campaign.extensions
            )
        except AttributeError:  # model without extensions
            return self.model.objects.all()

    def get_category_qs(self):
        qs = self.get_category_candidates()
        return qs.filter(
            id__in=[
                category.id
                for category in qs
                if self.choosable(
                    filter_for_extensions(
                        category.child_item_qs(), self.get_extension_qs()
                    )
                ).exists()
            ]
        ).distinct()

    def choosable(self, qs):
        """The objects of ``qs`` the character may add; all of them by default."""
        return qs

    def get_homebrew_qs(self):
        """The character's or campaign's homebrew, and for an NPC of a master
        plot that master's plot lore (``lore_plot_of``)."""
        return self.child_model.objects.homebrew(
            character=self.character,
            campaign=self.campaign,
            plot=lore_plot_of(self.character),
        )

    def catalog(self):
        """Every object the character may add: what the picker shows.

        The canon objects of its categories (``get_category_candidates``,
        even when the modal omits the category list) within its extensions
        that it may choose, plus ``get_homebrew_qs``. Other characters' and
        campaigns' homebrew and other masters' plot lore are never in it.
        Owned objects stay in; ``is_owned`` refuses them.

        A lazy queryset: listing the categories is its only query until it
        is evaluated, with one subquery per category.
        """
        extensions = self.get_extension_qs()
        scope = Q(pk__in=self.get_homebrew_qs().values("pk"))
        for category in self.get_category_candidates().distinct():
            items = filter_for_extensions(category.child_item_qs(), extensions)
            items = self.choosable(exclude_homebrew(items))
            scope |= Q(pk__in=items.values("pk"))
        return self.child_model.objects.filter(scope)

    def get_object(self, pk):
        """The catalog object ``pk``; ``Http404`` for any id outside it.

        Looked up once per instance, so a buy (``get_price``, then ``add``)
        resolves it a single time.
        """
        try:
            pk = int(pk)
        except (TypeError, ValueError):
            raise Http404("No such object.") from None
        if pk not in self._objects:
            self._objects[pk] = get_object_or_404(self.catalog(), pk=pk)
        return self._objects[pk]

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


class CurrencyBudgetMixin:
    """Gear that can be bought with the character's money or added for free."""

    @cached_property
    def common_currency_unit(self):
        try:
            return self.character.common_currency_unit
        except CurrencyMapUnit.DoesNotExist:
            return None

    def get_budget(self):
        unit = self.common_currency_unit
        if unit is None:
            return None
        total = sum(
            (
                Decimal(cc.quantity) * cc.currency_map_unit.value
                for cc in self.character.charactercurrency_set.select_related(
                    "currency_map_unit"
                )
            ),
            Decimal(0),
        )
        return Budget(
            available=math.floor(total / unit.value),
            label=_("Money"),
            unit=unit.name,
            icon=f"{unit.fa_icon_class} {unit.color_class}",
            unaffordable_label=_("Too expensive"),
            missing_template=_("Not enough money: {missing} missing"),
            spend_action="buy",
            blocks_card=False,
        )

    def get_cost(self, obj):
        unit = self.common_currency_unit
        if unit is None or not obj.price:
            return 0
        # Character.subtract_currency charges whole common units.
        return math.ceil(obj.price / unit.value)


class WeaponObject(CurrencyBudgetMixin, CharacterObject):
    object_type = "weapon"
    model = WeaponType
    child_model = Weapon
    homebrew_form_class = CreateWeaponForm
    homebrew_formset_class = CreateWeaponKeywordFormSet

    def get_price(self, pk):
        return self.get_object(pk).price

    def remove(self, pk):
        self.character.characterweapon_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        self.character.characterweapon_set.create(weapon=obj)


class ItemObject(CurrencyBudgetMixin, CharacterObject):
    object_type = "item"
    model = ItemType
    child_model = Item
    homebrew_form_class = CreateItemForm
    homebrew_formset_class = None

    def get_price(self, pk):
        return self.get_object(pk).price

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
        item = self.get_object(pk)
        if (
            self.character.characteritem_set.filter(item=item).exists()
            and not item.is_container
        ):
            ci = self.character.characteritem_set.filter(item=item).latest("id")
            ci.quantity += 1
            ci.save()
        else:
            self.character.characteritem_set.create(item=item)


class RiotGearObject(CurrencyBudgetMixin, CharacterObject):
    object_type = "riot_gear"
    model = RiotGearType
    child_model = RiotGear
    homebrew_form_class = CreateRiotGearForm
    homebrew_formset_class = CreateRiotGearProtectionFormSet

    def get_price(self, pk):
        return self.get_object(pk).price

    def remove(self, pk):
        self.character.characterriotgear_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        self.character.characterriotgear_set.create(riot_gear=obj)


class SpellObject(CharacterObject):
    object_type = "spell"
    model = SpellOrigin
    child_model = BaseSpell
    homebrew_form_class = CreateBaseSpellForm
    homebrew_formset_class = None

    def get_budget(self):
        return Budget(
            available=self.character.spell_points_available,
            label=_("Spell points"),
            unit="",
            icon="gi gi-delapouite-book-cover",
            unaffordable_label=_("Not enough spell points"),
            missing_template=_("Not enough spell points: {missing} missing"),
        )

    def get_cost(self, obj):
        return obj.spell_point_cost

    def get_category_candidates(self):
        if self.character:
            return self.character.unlocked_spell_origins
        return SpellOrigin.objects.all()

    def get_category_qs(self):
        # Unlocked origins are listed even without spells.
        return self.get_category_candidates()

    def remove(self, pk):
        self.character.characterspell_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        if obj.spell_point_cost > self.character.spell_points_available:
            raise ValueError()
        self.character.characterspell_set.create(spell=obj)


class TemplateObject(CharacterObject):
    object_type = "template"
    model = TemplateCategory
    child_model = Template
    homebrew_form_class = CreateTemplateForm
    homebrew_formset_class = CreateTemplateModifierFormSet

    def get_category_candidates(self):
        return super().get_category_candidates().filter(allow_for_reputation=True)

    def choosable(self, qs):
        # The public list shows NPC-only templates too, marked as such.
        if self.character is None:
            return qs
        return qs.choosable_for(self.character)

    def get_budget(self):
        return Budget(
            available=self.character.reputation_available,
            label=_("Reputation"),
            unit="",
            icon="gi gi-lorc-laurel-crown",
            unaffordable_label=_("Not enough reputation"),
            missing_template=_("Not enough reputation: {missing} missing"),
        )

    def get_cost(self, obj):
        return obj.cost

    def get_owned_ids(self):
        return set(
            self.character.charactertemplate_set.values_list("template_id", flat=True)
        )

    def remove(self, pk):
        self.character.charactertemplate_set.filter(id=pk).delete()

    def add(self, pk):
        template = self.get_object(pk)
        if template.npc_only and not self.character.is_plot_npc:
            raise ValueError()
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

    def get_owned_ids(self):
        return set(self.character.characterquirk_set.values_list("quirk_id", flat=True))

    def remove(self, pk):
        # pk refers to CharacterQuirk.id
        self.character.characterquirk_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        self.character.add_quirk(obj)


class LanguageObject(CharacterObject):
    object_type = "language"
    model = LanguageGroup
    child_model = Language
    homebrew_form_class = CreateLanguageForm
    homebrew_formset_class = None

    def get_owned_ids(self):
        return set(
            self.character.characterlanguage_set.values_list("language_id", flat=True)
        )

    def get_category_candidates(self):
        """The world extension overides the epoch extensions, if present."""
        qs = super().get_category_candidates()
        world_extension = self.character_or_campaign.extensions.filter(type="w").first()
        if world_extension and world_extension.exclusive_languages:
            qs = qs.filter(language__extensions__type="w")
        return qs

    def get_category_qs(self):
        return super().get_category_qs().order_by(f"name_{get_language()}")

    def remove(self, pk):
        self.character.characterlanguage_set.filter(id=pk).delete()

    def add(self, pk):
        language = self.get_object(pk)
        self.character.characterlanguage_set.get_or_create(language=language)


class BodyModificationObject(CurrencyBudgetMixin, CharacterObject):
    object_type = "body_modification"
    model = BodyModificationType
    child_model = BodyModification
    homebrew_form_class = CreateBodyModificationForm
    homebrew_formset_class = CreateBodyModificationLocationFormSet

    def get_price(self, pk):
        return self.get_object(pk).price

    def remove(self, pk):
        self.character.characterbodymodification_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        bm_socket_location = get_object_or_404(
            BodyModificationSocketLocation.objects.select_related("socket_location"),
            body_modification=obj,
            socket_location_id=self.request.POST.get("socket_location_pk") or None,
        )
        socket_location = bm_socket_location.socket_location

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
        foe = self.get_object(pk)
        self.character.characterfoe_set.create(
            foe=foe, health=foe.health, max_health=foe.health
        )


class RecipeObject(CharacterObject):
    object_type = "recipe"
    model = RecipeCategory
    child_model = Recipe
    homebrew_form_class = CreateRecipeForm

    def get_owned_ids(self):
        return set(
            self.character.characterrecipe_set.values_list("recipe_id", flat=True)
        )

    def get_price(self, pk):
        return Decimal(0)

    def remove(self, pk):
        self.character.characterrecipe_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        self.character.characterrecipe_set.get_or_create(recipe=obj)
