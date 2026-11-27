import math
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property

from django.core.exceptions import FieldDoesNotExist
from django.db.models import Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.armory.models import (
    CurrencyMapUnit,
    Item,
    ItemType,
    RiotGear,
    RiotGearModifier,
    RiotGearProtection,
    RiotGearType,
    Weapon,
    WeaponType,
)
from apps.body_modifications.models import (
    BodyModification,
    BodyModificationModifier,
    BodyModificationSocketLocation,
    BodyModificationType,
)
from apps.homebrew.forms import (
    CreateBaseSpellForm,
    CreateBodyModificationForm,
    CreateFoeForm,
    CreateItemForm,
    CreateLanguageForm,
    CreateQuirkForm,
    CreateRecipeForm,
    CreateRiotGearForm,
    CreateTemplateForm,
    CreateWeaponForm,
)
from apps.homebrew.models import exclude_homebrew, lore_plot_of
from apps.homebrew.visibility import sees_campaign_secrets
from apps.horror.models import Quirk, QuirkCategory, QuirkModifier
from apps.magic.models import BaseSpell, SpellOrigin
from apps.potions.models import Recipe, RecipeCategory, RecipeIngredient
from apps.rules.models import (
    MODIFIER_RELATIONS,
    Extension,
    Foe,
    FoeType,
    Template,
    TemplateCategory,
    extension_q,
    filter_for_extensions,
)
from apps.worlds.models import Language, LanguageGroup


def prefetch_modifiers(related_name, model):
    """Prefetch ``related_name`` modifiers with what ``modifier_widget`` shows."""
    return Prefetch(
        related_name, queryset=model.objects.select_related(*MODIFIER_RELATIONS)
    )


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


@dataclass
class CardFilter:
    """A filter of the card list, applied in the browser.

    Each card carries its value as ``data-filter-<param>``
    (``card_filter_attrs``); ``choices`` are ``(value, label)`` of the values
    the listed objects have, in their natural order. The value "" stands for
    objects without one. An object can be in several of a filter's values,
    space-separated on its card; that card matches as soon as one of them is
    the chosen one (``searchable_object_card_list.js``).
    """

    param: str
    label: str
    choices: list


def get_character_object_class(object_type):
    for cls in CharacterObject.__subclasses__():
        if cls.object_type == object_type:
            return cls
    raise Http404(f"Unknown object type: {object_type}")


class CharacterObject:
    model = None
    child_model = None
    #: The foreign key of ``child_model`` to its category (``model``).
    category_field = "type"
    object_type = None
    homebrew_form_class = None
    #: List categories without objects too (``category_listing``).
    lists_empty_categories = False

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

    def __init__(
        self, request, character, campaign=None, omit_category_qs=False, user=None
    ):
        self.character = character
        self.campaign = campaign
        self.request = request
        # Who acts: decides whether the campaign's hidden homebrew is offered.
        self.user = user if user is not None else getattr(request, "user", None)
        self.omit_category_qs = omit_category_qs
        self._objects = {}  # get_object's catalog objects by pk
        self._extension_qs = None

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

    def order_categories(self, qs):
        """The order of the picker's category tabs; the model's by default."""
        return qs

    def get_category_qs(self):
        qs = self.get_category_candidates()
        return (
            self.order_categories(qs)
            .filter(
                id__in=[
                    category.id
                    for category in qs
                    if self.choosable(
                        filter_for_extensions(
                            category.child_item_qs(), self.get_extension_qs()
                        )
                    ).exists()
                ]
            )
            .distinct()
        )

    def choosable(self, qs):
        """The objects of ``qs`` the character may add; all of them by default."""
        return qs

    def prefetch_cards(self, qs):
        """``qs`` with what the picker cards of these objects show.

        The homebrew author ("Made by") by default; subclasses add the
        relations their widget lists.
        """
        try:
            self.child_model._meta.get_field("created_by")
        except FieldDoesNotExist:
            return qs
        return qs.select_related("created_by__profile")

    def in_extensions(self, qs):
        """``qs`` narrowed to the objects in ``get_extension_qs`` (or the core).

        Through a subquery of ids: joining the extensions would repeat an
        object once per matching extension, and the DISTINCT that drops the
        repeats compares every selected column; with the cards' wide
        select_related that cost Postgres more than a second to plan for the
        foes. Models without extensions pass through.
        """
        try:
            self.child_model._meta.get_field("extensions")
        except FieldDoesNotExist:
            return qs
        in_scope = self.child_model.objects.filter(extension_q(self.get_extension_qs()))
        return qs.filter(pk__in=in_scope.values("pk"))

    def objects_of_categories(self, categories):
        """The canon objects of ``categories`` the picker lists, with their
        cards' relations, as one queryset.

        Ordered by the model's ordering, then by id, so each category's cards
        keep one order on every render (``category_listing`` groups them).
        """
        qs = self.child_model.objects.filter(
            **{f"{self.category_field}__in": categories}
        )
        qs = self.choosable(exclude_homebrew(self.in_extensions(qs)))
        # The cards show their category, which a category's own related
        # manager used to hand them.
        return (
            self.prefetch_cards(qs)
            .select_related(self.category_field)
            .order_by(*self.child_model._meta.ordering, "pk")
        )

    def category_objects(self, category):
        """The canon objects of ``category`` the picker lists, as a queryset."""
        return self.objects_of_categories([category])

    @cached_property
    def category_listing(self):
        """``[(category, objects)]`` for the picker's category tabs and panels.

        The objects of all categories are fetched together, with their cards'
        relations, so the queries grow neither with the cards nor with the
        categories; categories without objects are left out unless
        ``lists_empty_categories``.
        """
        if self.omit_category_qs:
            return []
        categories = list(
            self.order_categories(self.get_category_candidates().distinct())
        )
        if not categories:
            return []
        by_category = {category.pk: [] for category in categories}
        for obj in self.objects_of_categories(categories):
            by_category[getattr(obj, f"{self.category_field}_id")].append(obj)
        return [
            (category, by_category[category.pk])
            for category in categories
            if by_category[category.pk] or self.lists_empty_categories
        ]

    @cached_property
    def homebrew_listing(self):
        """The picker's homebrew tab: ``get_homebrew_qs`` with the cards' relations."""
        return list(self.prefetch_cards(self.get_homebrew_qs()))

    @cached_property
    def sees_secrets(self):
        """Whether the acting user is offered the campaign's hidden homebrew:
        its game master (``sees_campaign_secrets``). Without a campaign (a
        character of its own, an NPC of a master plot) nothing is hidden."""
        if self.campaign is None:
            return True
        return sees_campaign_secrets(self.campaign, self.user)

    def get_homebrew_qs(self):
        """The campaign's homebrew as the acting user sees it (everything for
        its game master, what players see for anyone else), else the
        character's own homebrew, and for an NPC of a master plot that
        master's plot lore (``lore_plot_of``).

        It is the picker's homebrew tab and, through ``catalog``, what
        ``get_object`` accepts by id: a player can neither see nor add a
        hidden object (holding it would show it to the whole group). The
        sheet's rows of what a character already holds are not filtered.
        """
        return self.child_model.objects.homebrew(
            character=self.character,
            campaign=self.campaign,
            plot=lore_plot_of(self.character),
            secrets=self.sees_secrets,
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
        """The extensions the objects must be in; a lazy queryset, decided once."""
        if self._extension_qs is None:
            owner = self.character_or_campaign
            if owner is None or not owner.extensions.exists():
                self._extension_qs = Extension.objects.for_world(self.request.world)
            else:
                self._extension_qs = owner.extensions.all()
        return self._extension_qs

    def remove(self, pk):
        raise NotImplementedError("Remove method not implemented")

    def add(self, pk):
        raise NotImplementedError("Add method not implemented")

    @cached_property
    def homebrew_form(self):
        """The "Create Homebrew" form with its child rows (``formsets``).

        Empty; a view sets the submitted form here when it has errors, so the
        list shows it again with them (``opens_on_create``).
        """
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
    def opens_on_create(self):
        """Whether the list opens on its "Create Homebrew" tab: without
        categories, or with a submitted form shown again with its errors."""
        form = self.homebrew_form
        return not self.category_listing or (form is not None and form.is_bound)

    @cached_property
    def card_filters(self):
        """The filters the card list offers, as ``CardFilter``; none by default."""
        return []

    def card_filter_values(self, obj):
        """``{param: value}`` of ``obj`` for each of ``card_filters``."""
        return {}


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

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .prefetch_related(
                "weaponkeyword_set__keyword", "attack_modes", "extensions"
            )
        )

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

    def prefetch_cards(self, qs):
        # The rules page's cards list their extensions.
        return super().prefetch_cards(qs).prefetch_related("extensions")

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

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("type")
            .prefetch_related(
                prefetch_modifiers("riotgearmodifier_set", RiotGearModifier),
                Prefetch(
                    "riotgearprotection_set",
                    queryset=RiotGearProtection.objects.select_related(
                        "protection_type"
                    ).order_by("protection_type__ordering"),
                ),
                "extensions",
            )
        )

    def get_price(self, pk):
        return self.get_object(pk).price

    def remove(self, pk):
        self.character.characterriotgear_set.filter(id=pk).delete()
        self.character.clear_aspect_modifiers_cache()

    def add(self, pk):
        obj = self.get_object(pk)
        self.character.characterriotgear_set.create(riot_gear=obj)
        self.character.clear_aspect_modifiers_cache()


class SpellObject(CharacterObject):
    object_type = "spell"
    model = SpellOrigin
    child_model = BaseSpell
    category_field = "origin"
    homebrew_form_class = CreateBaseSpellForm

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

    # Unlocked origins are listed even without spells.
    lists_empty_categories = True

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("type__reference_attribute", "variant", "shape", "origin")
        )

    def get_category_qs(self):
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
    category_field = "category"
    homebrew_form_class = CreateTemplateForm

    def get_category_candidates(self):
        return super().get_category_candidates().filter(allow_for_reputation=True)

    def prefetch_cards(self, qs):
        return qs.for_cards()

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
        self.character.clear_aspect_modifiers_cache()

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
    category_field = "category"
    homebrew_form_class = CreateQuirkForm

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .prefetch_related(prefetch_modifiers("quirkmodifier_set", QuirkModifier))
        )

    def get_owned_ids(self):
        return set(self.character.characterquirk_set.values_list("quirk_id", flat=True))

    def remove(self, pk):
        # pk refers to CharacterQuirk.id
        self.character.characterquirk_set.filter(id=pk).delete()
        self.character.clear_aspect_modifiers_cache()

    def add(self, pk):
        obj = self.get_object(pk)
        self.character.add_quirk(obj)


class LanguageObject(CharacterObject):
    object_type = "language"
    model = LanguageGroup
    child_model = Language
    category_field = "group"
    homebrew_form_class = CreateLanguageForm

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

    def order_categories(self, qs):
        return qs.order_by(f"name_{get_language()}")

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

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("type")
            .prefetch_related(
                Prefetch(
                    "bodymodificationsocketlocation_set",
                    queryset=BodyModificationSocketLocation.objects.select_related(
                        "socket_location"
                    ),
                ),
                prefetch_modifiers(
                    "bodymodificationmodifier_set", BodyModificationModifier
                ),
            )
        )

    def get_price(self, pk):
        return self.get_object(pk).price

    def remove(self, pk):
        self.character.characterbodymodification_set.filter(id=pk).delete()
        self.character.clear_aspect_modifiers_cache()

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
        self.character.clear_aspect_modifiers_cache()


class FoeObject(CharacterObject):
    object_type = "foe"
    model = FoeType
    child_model = Foe
    homebrew_form_class = CreateFoeForm

    @property
    def lists_worlds(self):
        """Whether this list can hold foes of several worlds at once: the foe
        card list of the generic brand, which is not one world's (``request.world``).
        A character's or campaign's foes are their own extensions' already, and
        a world brand's pages show one world, so neither filters by world."""
        return self.character_or_campaign is None and self.request.world is None

    def prefetch_cards(self, qs):
        qs = (
            super()
            .prefetch_cards(qs)
            # The owners the motives rule asks per card
            # (``homebrew.visibility.shows_motives``): the campaign's game
            # master, that of the campaign of a character's own foe (the
            # campaign it plays in, or its plot's), a lore foe's master plot.
            .select_related(
                "type",
                "wiki_page__world",
                "homebrew_campaign__created_by",
                "homebrew_character__campaign__created_by",
                "homebrew_character__plot__campaign__created_by",
                "homebrew_plot",
            )
            .prefetch_related(
                "foeaction_set",
                "foefeature_set",
                "foeprotection_set__protection_type",
                "resistances",
                "weaknesses",
            )
        )
        if self.lists_worlds:
            # The worlds of the world filter and of the cards, once for all of them.
            qs = qs.prefetch_related("extensions")
        return qs

    def world_extensions(self, foe):
        """``foe``'s active world extensions, ordered by their shown names."""
        return sorted(
            (
                extension
                for extension in foe.extensions.all()
                if extension.is_world and extension.is_active
            ),
            key=lambda extension: extension.name,
        )

    def world_choices(self, foes):
        """The worlds of ``foes`` as the world filter's choices; empty when the
        list does not filter by world or has less than two worlds to choose from."""
        if not self.lists_worlds:
            return []
        worlds = {
            extension.identifier: extension.name
            for foe in foes
            for extension in self.world_extensions(foe)
        }
        if len(worlds) < 2:
            return []
        return sorted(worlds.items(), key=lambda world: world[1])

    @cached_property
    def card_filters(self):
        """Role and tier, with the roles and tiers the listed foes have.

        On the card list that shows every world together, the world comes
        first, with the worlds those foes are in (``lists_worlds``).
        """
        foes = [
            *(foe for _category, objects in self.category_listing for foe in objects),
            *self.homebrew_listing,
        ]
        filters = []
        worlds = self.world_choices(foes)
        if worlds:
            filters.append(CardFilter("world", _("world"), worlds))
        roles = {foe.role for foe in foes if foe.role}
        tiers = {foe.tier for foe in foes if foe.tier is not None}
        filters += [
            CardFilter(
                "role",
                Foe._meta.get_field("role").verbose_name,
                [(value, label) for value, label in Foe.Role.choices if value in roles],
            ),
            CardFilter(
                "tier",
                Foe._meta.get_field("tier").verbose_name,
                [(str(tier), str(tier)) for tier in sorted(tiers)],
            ),
        ]
        return filters

    def card_filter_values(self, obj):
        """Role, tier and, where the list filters by world, the worlds ``obj`` is
        in with their identifiers space-separated (``CardFilter``)."""
        values = {"role": obj.role, "tier": "" if obj.tier is None else str(obj.tier)}
        if any(card_filter.param == "world" for card_filter in self.card_filters):
            values = {
                "world": " ".join(
                    extension.identifier for extension in self.world_extensions(obj)
                ),
                **values,
            }
        return values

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
    category_field = "category"
    homebrew_form_class = CreateRecipeForm

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("difficulty")
            .prefetch_related(
                Prefetch(
                    "recipeingredient_set",
                    queryset=RecipeIngredient.objects.select_related(
                        "ingredient", "unit"
                    ),
                )
            )
        )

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
