import math
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property, reduce
from operator import or_
from urllib.parse import urlencode

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Count, F, Prefetch, Q, Value
from django.db.models.functions import Coalesce, Collate, NullIf
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from transmeta import fallback_language, get_all_translatable_fields, get_languages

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
    SocketLocation,
)
from apps.characters.energy import starts_switched_on
from apps.characters.wire_pilot import jack_out_if_unplugged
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
from apps.homebrew.models import (
    exclude_homebrew,
    homebrew_for_character,
    lore_plot_of,
)
from apps.homebrew.visibility import sees_campaign_secrets
from apps.horror.models import Quirk, QuirkCategory, QuirkModifier
from apps.magic.models import BaseSpell, SpellOrigin
from apps.potions.models import Recipe, RecipeCategory, RecipeIngredient
from apps.rules.models import (
    CHARACTER_ASPECT_CHOICES,
    MODIFIER_RELATIONS,
    Extension,
    Foe,
    FoeType,
    Template,
    TemplateCategory,
    TemplateModifier,
    filter_for_extensions,
)
from apps.vehicles.models import (
    MOUNT_KIND_CHOICES,
    MOUNT_SIZE_CHOICES,
    Vehicle,
    VehicleMachinery,
    VehicleProtection,
    VehicleType,
)
from apps.worlds.models import Language, LanguageGroup
from apps.worlds.shown import inherited_text_matches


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
    """A filter of the card list, applied by the server (``filter_q``).

    ``choices`` are ``(value, label)`` of the values the listed objects have,
    in their natural order; ``read_search`` accepts only these. The value ""
    stands for "any". An object can have several of a filter's values (a foe
    in several worlds); it matches as soon as one of them is the chosen one.
    """

    param: str
    label: str
    choices: list
    #: The chosen value, when the list opens with it (``?<param>=``): the body tab's
    #: per-socket add opens the body modification list for that socket.
    value: str = ""


#: Cards per page of a pane (``CharacterObject.pane_page``); "Show more"
#: loads the next one.
PAGE_SIZE = 30
#: The longest search the card lists take, as in the plot pickers.
SEARCH_MAX_LENGTH = 100
#: The key of the homebrew pane; a category's pane is keyed by its id.
HOMEBREW_PANE = "homebrew"
#: The "Create Homebrew" tab: not a pane, only ever the open tab.
CREATE_TAB = "create"


#: The collation of the lists' name order: ICU's root collation sorts
#: letters as both languages expect (case-insensitive, "Ä" with "A"), which
#: the database's C collation does not.
NAME_COLLATION = "und-x-icu"


def current_language():
    """The language of transmeta's columns the reader sees: the active one,
    or the fallback (German) for a language without columns."""
    fallback = fallback_language()
    language = (get_language() or fallback)[:2]
    if language not in {code for code, _name in get_languages()}:
        return fallback
    return language


def name_order(model, field="name"):
    """``order_by`` arguments for ``model`` by its ``field`` as shown: the
    translated name in the current language, German where that is empty,
    alphabetical (``NAME_COLLATION``), then by id so pages stay stable."""
    if field in get_all_translatable_fields(model):
        fallback = fallback_language()
        shown = F(f"{field}_{fallback}")
        language = current_language()
        if language != fallback:
            shown = Coalesce(NullIf(F(f"{field}_{language}"), Value("")), shown)
    else:
        shown = F(field)
    return Collate(shown, NAME_COLLATION).asc(), "pk"


def translated_icontains(field, q, prefix=""):
    """``Q`` for ``q`` in the translated ``<prefix><field>`` as a card shows
    it: in the current language, or in German where that is empty (the
    fallback of transmeta's getter). German alone for German readers."""
    fallback = fallback_language()
    language = current_language()
    in_fallback = Q(**{f"{prefix}{field}_{fallback}__icontains": q})
    if language == fallback:
        return in_fallback
    current = f"{prefix}{field}_{language}"
    empty = Q(**{current: ""}) | Q(**{f"{current}__isnull": True})
    return Q(**{f"{current}__icontains": q}) | (empty & in_fallback)


def field_q(model, path, q):
    """``Q`` for ``q`` (case-insensitive, anywhere) in the field ``path`` of
    ``model``: ``"name"``, ``"type__name"``, ``"foeaction__name"``.

    Translated fields match through ``translated_icontains``. A field behind a
    to-many relation matches through a subquery of ids, so an object that
    matches twice is still listed once.
    """
    *relations, name = path.split("__")
    target, to_many = model, False
    for relation in relations:
        field = target._meta.get_field(relation)
        to_many = to_many or field.many_to_many or field.one_to_many
        target = field.related_model
    prefix = "".join(f"{relation}__" for relation in relations)
    if name in get_all_translatable_fields(target):
        match = translated_icontains(name, q, prefix)
    else:
        match = Q(**{f"{prefix}{name}__icontains": q})
    if to_many:
        return Q(pk__in=model._default_manager.filter(match).values("pk"))
    return match


def _shown_amount(field):
    """``Q`` for modifier rows whose ``field`` amount the card lists (not
    empty, not 0: ``modifiers_for_qs`` drops a zero total)."""
    return Q(**{f"{field}__gt": 0}) | Q(**{f"{field}__lt": 0})


def modifier_q(modifier_model, owner_field, q):
    """``Q`` for the objects with ``q`` in a name their card's modifier list
    shows (``rules/_modifier_widget.html``): an aspect's label, an
    attribute's, skill's or knowledge's name, or an unlocked spell origin's.

    One subquery of owner ids over the modifier rows, so an object with
    several matching rows is listed once. Names are translated like the
    other search fields; the aspects' labels in the reader's language.
    """
    match = field_q(modifier_model, "unlocks_spell_origin__name", q)
    for target in ("attribute", "skill", "knowledge"):
        match |= field_q(modifier_model, f"{target}__name", q) & _shown_amount(
            f"{target}_modifier"
        )
    needle = q.casefold()
    aspects = [
        code
        for code, label in CHARACTER_ASPECT_CHOICES
        if needle in str(label).casefold()
    ]
    if aspects:
        match |= Q(aspect__in=aspects) & _shown_amount("aspect_modifier")
    owners = modifier_model._default_manager.filter(match).values(owner_field)
    return Q(pk__in=owners)


@dataclass
class CardPane:
    """A tab of the card list: the homebrew (``category`` None) or a category.

    ``key`` names it in the GET parameters (``pane``, ``open``) and the
    markup; ``total`` is how many objects it has, the search aside.
    """

    key: str
    category: object
    label: str
    total: int


@dataclass
class CardPage:
    """Up to ``PAGE_SIZE`` objects of a pane from ``offset`` on."""

    objects: list
    offset: int
    has_more: bool
    next_offset: int


def choose_open_pane(counts, current=None):
    """The tab to show for the matching ``counts`` (``{key: count}`` in nav
    order) while ``current`` is open, as the browser list always chose it:

    the "Create Homebrew" tab stays open (the search does not narrow it), so
    does a pane that still has a match (the homebrew pane too); otherwise the
    first category with a match. The homebrew pane is never chosen by itself.
    None when nothing matches.
    """
    if current == CREATE_TAB:
        return CREATE_TAB
    if current is not None and counts.get(current, 0) > 0:
        return current
    return next(
        (key for key, count in counts.items() if key != HOMEBREW_PANE and count > 0),
        None,
    )


def get_character_object_class(object_type):
    for cls in CharacterObject.__subclasses__():
        if cls.on_sheet and cls.object_type == object_type:
            return cls
    raise Http404(f"Unknown object type: {object_type}")


class CharacterObject:
    model = None
    child_model = None
    #: The foreign key of ``child_model`` to its category (``model``).
    category_field = "type"
    #: The fields a search looks in (``search_q``), as paths from
    #: ``child_model``; translated ones in the reader's language.
    search_fields = ("name",)
    #: The modifier rows the cards list (a ``ModifierBase`` subclass) and
    #: their foreign key to ``child_model``: a search also matches the names
    #: in that list (``modifier_q``).
    modifier_model = None
    modifier_owner = None
    #: The GET parameters of ``card_filters``, in the order of ``query_string``.
    filter_params = ()
    object_type = None
    homebrew_form_class = None
    #: List categories without objects too (``category_panes``).
    lists_empty_categories = False
    #: The card of one object in the list (``card_list.card_context``).
    card_template = "portal/_searchable_object_card.html"
    #: The identifier of an extension without which these objects are not
    #: offered at all (``enabled``), on top of their own extensions.
    required_extension = None
    #: Whether characters take these objects (the sheet's pickers,
    #: ``characters:xhr_character_objects``); False for a list only the
    #: Material pages show (the vehicle machinery).
    on_sheet = True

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
        """The order of the picker's category tabs: by name as shown, then
        by id.

        The tie-break keeps one order across requests: the page's tabs and a
        later search's "first category with a match" must agree.
        """
        return qs.order_by(*name_order(self.model))

    @cached_property
    def enabled(self):
        """Whether the owner may take these objects at all: ``required_extension``
        is among the character's (campaign's) extensions, or the brand's when
        the owner has none (the rules list pages). Without it the picker, the
        catalog and every add are empty or refused; held objects stay."""
        if self.required_extension is None:
            return True
        return (
            self.get_extension_qs().filter(identifier=self.required_extension).exists()
        )

    def get_category_qs(self):
        if not self.enabled:
            return self.model.objects.none()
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
        foes. Models without extensions pass through. Objects hidden in the
        owner's or brand's one world are left out (``without_hidden``).
        """
        try:
            self.child_model._meta.get_field("extensions")
        except FieldDoesNotExist:
            return qs
        in_scope = filter_for_extensions(
            self.child_model.objects.all(), self.get_extension_qs()
        )
        return qs.filter(pk__in=in_scope.values("pk"))

    def canon_scope(self, categories):
        """The canon objects of ``categories`` the picker lists, plain (for
        counts and filter choices)."""
        qs = self.child_model.objects.filter(
            **{f"{self.category_field}__in": categories}
        )
        return self.choosable(exclude_homebrew(self.in_extensions(qs)))

    def in_list_order(self, qs):
        """``qs`` with its cards' relations, ordered by name as shown, then
        by id, so a pane keeps one order on every render and page."""
        return self.prefetch_cards(qs).order_by(*name_order(self.child_model))

    def objects_of_categories(self, categories):
        """The canon objects of ``categories`` the picker lists, with their
        cards' relations, as one queryset in list order."""
        # The cards show their category, which a category's own related
        # manager used to hand them.
        return self.in_list_order(self.canon_scope(categories)).select_related(
            self.category_field
        )

    @cached_property
    def categories(self):
        """The categories the list may show, in tab order (empty ones too)."""
        if self.omit_category_qs:
            return []
        return list(self.order_categories(self.get_category_candidates().distinct()))

    # The lazy card list: panes loaded one page at a time, searched and
    # filtered by the server (``?pane=…``, ``?search=1``).

    @cached_property
    def category_panes(self):
        """A ``CardPane`` per category with objects (every category with
        ``lists_empty_categories``), in tab order: one grouped query."""
        categories = self.categories
        if not categories:
            return []
        totals = dict(
            self.canon_scope(categories)
            .order_by()
            .values_list(self.category_field)
            .annotate(total=Count("pk"))
        )
        return [
            CardPane(
                str(category.pk), category, str(category), totals.get(category.pk, 0)
            )
            for category in categories
            if totals.get(category.pk) or self.lists_empty_categories
        ]

    @cached_property
    def homebrew_pane(self):
        """The homebrew tab, for a logged-in user while there is homebrew."""
        if self.user is None or not self.user.is_authenticated:
            return None
        total = self.get_homebrew_qs().count()
        if not total:
            return None
        return CardPane(HOMEBREW_PANE, None, str(_("Homebrew")), total)

    @cached_property
    def panes(self):
        """The tabs in nav order: the homebrew first, then the categories."""
        homebrew = [self.homebrew_pane] if self.homebrew_pane else []
        return homebrew + self.category_panes

    def pane(self, key):
        """The pane ``key``; ``Http404`` for any other."""
        for pane in self.panes:
            if pane.key == key:
                return pane
        raise Http404("No such pane.")

    @property
    def initial_pane(self):
        """The tab open at first: "Create Homebrew" (``opens_on_create``,
        when the list offers it), else the first category, else none."""
        if self.homebrew_form is not None and self.opens_on_create:
            return CREATE_TAB
        if self.category_panes:
            return self.category_panes[0].key
        return None

    def read_search(self, params):
        """``(q, chosen)`` from GET ``params``: the search, trimmed and cut to
        ``SEARCH_MAX_LENGTH``, and ``{param: value}`` of the filters set to
        one of their choices; any other value is ignored."""
        q = params.get("q", "").strip()[:SEARCH_MAX_LENGTH]
        chosen = {}
        if any(params.get(param) for param in self.filter_params):
            for card_filter in self.card_filters:
                value = params.get(card_filter.param, "")
                if value in {str(choice) for choice, _label in card_filter.choices}:
                    chosen[card_filter.param] = value
        return q, chosen

    def is_narrowed(self, q, chosen):
        return bool(q) or bool(chosen)

    def query_string(self, q, chosen):
        """The search and the chosen filters as the list's GET parameters."""
        params = [("q", q)] if q else []
        params += [
            (param, chosen[param]) for param in self.filter_params if param in chosen
        ]
        return urlencode(params)

    def search_q(self, q):
        """``Q`` for the objects with ``q`` in one of their ``search_fields``."""
        if not q:
            return Q()
        match = reduce(
            or_, (field_q(self.child_model, path, q) for path in self.search_fields)
        )
        if self.modifier_model is not None:
            match |= modifier_q(self.modifier_model, self.modifier_owner, q)
        return match

    def filter_q(self, chosen):
        """``Q`` for the objects matching the ``chosen`` filters (``read_search``)."""
        return Q()

    def narrow(self, qs, q="", chosen=None):
        return qs.filter(self.search_q(q), self.filter_q(chosen or {}))

    def pane_queryset(self, key, q="", chosen=None):
        """The objects of pane ``key`` matching ``q`` and ``chosen``, with
        their cards' relations, in list order."""
        pane = self.pane(key)
        if pane.category is None:
            qs = self.in_list_order(self.get_homebrew_qs())
        else:
            qs = self.objects_of_categories([pane.category])
        return self.narrow(qs, q, chosen)

    def pane_page(self, key, q="", chosen=None, offset=0):
        """The ``CardPage`` of pane ``key`` from ``offset`` on."""
        offset = max(offset, 0)
        # One object more than shown tells whether there is a next page.
        objects = list(
            self.pane_queryset(key, q, chosen)[offset : offset + PAGE_SIZE + 1]
        )
        return CardPage(
            objects[:PAGE_SIZE], offset, len(objects) > PAGE_SIZE, offset + PAGE_SIZE
        )

    def counts(self, q="", chosen=None):
        """``{key: matching objects}`` of every pane, in nav order: one
        grouped query for the categories and one for the homebrew."""
        chosen = chosen or {}
        if not self.is_narrowed(q, chosen):
            return {pane.key: pane.total for pane in self.panes}
        counts = {}
        if self.homebrew_pane:
            counts[HOMEBREW_PANE] = self.narrow(
                self.get_homebrew_qs(), q, chosen
            ).count()
        if self.category_panes:
            matching = dict(
                self.narrow(
                    self.canon_scope([pane.category for pane in self.category_panes]),
                    q,
                    chosen,
                )
                .order_by()
                .values_list(self.category_field)
                .annotate(matching=Count("pk"))
            )
            for pane in self.category_panes:
                counts[pane.key] = matching.get(pane.category.pk, 0)
        return counts

    def search_response(self, q, chosen, current=None):
        """The ``?search=1`` answer but its ``html``: the counts per pane, the
        pane to open (``choose_open_pane``), whether the list is narrowed and
        the normalised query."""
        counts = self.counts(q, chosen)
        return {
            "counts": counts,
            "open": choose_open_pane(counts, current),
            "narrowed": self.is_narrowed(q, chosen),
            "query": self.query_string(q, chosen),
        }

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
        if not self.enabled:
            return self.child_model.objects.none()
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
        return not self.category_panes or (form is not None and form.is_bound)

    @cached_property
    def card_filters(self):
        """The filters the card list offers, as ``CardFilter``; none by default."""
        return []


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
    search_fields = (
        "name",
        "description",
        "rules",
        "type__name",
        "weaponkeyword__keyword__name",
        "attack_modes__name",
    )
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
    search_fields = ("name", "description", "rules", "type__name")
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
    search_fields = ("name", "description", "rules", "type__name")
    modifier_model = RiotGearModifier
    modifier_owner = "riot_gear"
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


class VehicleObject(CurrencyBudgetMixin, CharacterObject):
    """Vehicles and drones (extension ``vehicles``), bought or added like gear. The sheet's
    picker comes later (VH3); the MCP adds through ``add`` (VH2)."""

    object_type = "vehicle"
    model = VehicleType
    child_model = Vehicle
    search_fields = ("name", "description", "type__name")
    required_extension = "vehicles"

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("type")
            .prefetch_related(
                Prefetch(
                    "vehicleprotection_set",
                    queryset=VehicleProtection.objects.select_related(
                        "protection_type"
                    ).order_by("protection_type__ordering"),
                ),
                "vehiclemount_set__default_machinery",
                "extensions",
            )
        )

    def get_price(self, pk):
        return self.get_object(pk).price

    def remove(self, pk):
        self.character.charactervehicle_set.filter(id=pk).delete()

    def add(self, pk):
        obj = self.get_object(pk)
        # A catalog vehicle comes with its mounts' default machinery.
        self.character.charactervehicle_set.create(
            vehicle=obj
        ).install_default_machinery()

    filter_params = ("extension", "kind", "size", "rarity")

    @cached_property
    def card_filters(self):
        """The world or epoch, the kind, the size and the rarity, each with the
        values the listed vehicles have (the Material page's filters, VM1)."""
        return vehicle_card_filters(
            self,
            [
                (
                    "kind",
                    VehicleType._meta.get_field("kind").verbose_name,
                    "type__kind",
                    VehicleType.KIND_CHOICES,
                ),
                (
                    "size",
                    Vehicle._meta.get_field("size").verbose_name,
                    "size",
                    [(size, str(size)) for size in range(1, 6)],
                ),
                (
                    "rarity",
                    Vehicle._meta.get_field("rarity").verbose_name,
                    "rarity",
                    Vehicle._meta.get_field("rarity").choices,
                ),
            ],
        )

    def filter_q(self, chosen):
        return vehicle_filter_q(
            self.child_model,
            chosen,
            {"kind": "type__kind", "size": "size", "rarity": "rarity"},
        )


def vehicle_card_filters(character_object, fields):
    """``CardFilter``s of a vehicle or machinery list: its world and epoch
    extensions when its objects are in two or more, then per ``(param, label,
    path, choices)`` of ``fields`` the choices its objects have. A few small
    queries over the list's scope (canon and the homebrew it shows)."""
    model = character_object.child_model
    scope = model.objects.filter(
        Q(pk__in=character_object.canon_scope(character_object.categories).values("pk"))
        | Q(pk__in=character_object.get_homebrew_qs().values("pk"))
    )
    filters = []
    settings = Extension.objects.filter(
        type__in=("w", "e"),
        is_active=True,
        pk__in=model.extensions.through.objects.filter(
            **{f"{model._meta.model_name}__in": scope}
        ).values("extension_id"),
    ).order_by("type", "ordering", "pk")
    settings = [(extension.identifier, extension.name) for extension in settings]
    if len(settings) >= 2:
        filters.append(CardFilter("extension", _("World or epoch"), settings))
    for param, label, path, choices in fields:
        present = {
            str(value) for value in scope.order_by().values_list(path, flat=True)
        }
        filters.append(
            CardFilter(
                param,
                label,
                [
                    (str(value), str(text))
                    for value, text in choices
                    if str(value) in present
                ],
            )
        )
    return filters


def vehicle_filter_q(model, chosen, paths):
    """``Q`` for the vehicles or machinery matching ``chosen``: the world or
    epoch extension, and each of ``paths`` (``{param: field path}``)."""
    match = Q()
    for param, path in paths.items():
        if param in chosen:
            match &= Q(**{path: chosen[param]})
    if "extension" in chosen:
        in_setting = model.objects.filter(
            extensions__identifier=chosen["extension"], extensions__is_active=True
        )
        match &= Q(pk__in=in_setting.values("pk"))
    return match


@dataclass(frozen=True)
class MountKind:
    """A mount kind as a tab of the machinery list (``VehicleMachineryObject``):
    machinery has no category model, its kind is its category."""

    pk: str
    label: str

    def __str__(self):
        return str(self.label)


class VehicleMachineryObject(CharacterObject):
    """The vehicle machinery of the Material page (VM1): one tab per mount kind
    (weapon, equipment, armour), searched and filtered like the vehicles. Not
    offered to characters: they install machinery on a vehicle's mounts."""

    object_type = "vehicle_machinery"
    on_sheet = False
    model = VehicleMachinery
    child_model = VehicleMachinery
    category_field = "kind"
    search_fields = ("name", "description", "weapon__name", "item__name")
    required_extension = "vehicles"
    filter_params = ("extension", "size", "rarity")

    def get_category_candidates(self):
        return [MountKind(kind, label) for kind, label in MOUNT_KIND_CHOICES]

    def order_categories(self, categories):
        return categories

    @cached_property
    def categories(self):
        if not self.enabled:
            return []
        return self.get_category_candidates()

    def get_category_qs(self):
        return self.categories

    def objects_of_categories(self, categories):
        return self.in_list_order(self.canon_scope(categories))

    def canon_scope(self, categories):
        kinds = [category.pk for category in categories]
        return exclude_homebrew(
            self.in_extensions(self.child_model.objects.filter(kind__in=kinds))
        )

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("weapon", "item")
            .prefetch_related(
                "extensions",
                "vehiclemachineryprotection_set__protection_type",
            )
        )

    def catalog(self):
        return self.child_model.objects.none()

    @cached_property
    def card_filters(self):
        return vehicle_card_filters(
            self,
            [
                (
                    "size",
                    VehicleMachinery._meta.get_field("size").verbose_name,
                    "size",
                    MOUNT_SIZE_CHOICES,
                ),
                (
                    "rarity",
                    VehicleMachinery._meta.get_field("rarity").verbose_name,
                    "rarity",
                    VehicleMachinery._meta.get_field("rarity").choices,
                ),
            ],
        )

    def filter_q(self, chosen):
        return vehicle_filter_q(
            self.child_model, chosen, {"size": "size", "rarity": "rarity"}
        )

    def add(self, pk):
        raise Http404("Machinery is installed on a vehicle's mounts.")

    def remove(self, pk):
        raise Http404("Machinery is installed on a vehicle's mounts.")


class SpellObject(CharacterObject):
    object_type = "spell"
    model = SpellOrigin
    child_model = BaseSpell
    search_fields = ("name", "rules", "origin__name")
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

    @property
    def lists_empty_categories(self):
        """A character's unlocked origins are listed even without spells in its
        extensions; the rules page lists only the origins with spells in its brand."""
        return self.character is not None

    def prefetch_cards(self, qs):
        qs = (
            super()
            .prefetch_cards(qs)
            .select_related("type__reference_attribute", "variant", "shape", "origin")
        )
        if self.character_or_campaign is None:
            # The rules page's cards list their extensions.
            qs = qs.prefetch_related("extensions")
        return qs

    def get_category_qs(self):
        if self.lists_empty_categories:
            return self.get_category_candidates()
        return super().get_category_qs()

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
    search_fields = ("name", "rules", "quote", "category__name")
    modifier_model = TemplateModifier
    modifier_owner = "template"
    category_field = "category"
    homebrew_form_class = CreateTemplateForm

    def get_category_candidates(self):
        return super().get_category_candidates().filter(allow_for_reputation=True)

    def prefetch_cards(self, qs):
        return qs.for_cards()

    def choosable(self, qs):
        # The public list shows NPC-only templates too, marked as such.
        if self.character is None:
            return qs.without_variants()
        return qs.choosable_for(self.character)

    def get_homebrew_qs(self):
        return super().get_homebrew_qs().without_variants()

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
        self.character.remove_template_row(pk)

    def add(self, pk):
        template = self.get_object(pk)
        if template.npc_only and not self.character.is_plot_npc:
            raise ValueError()
        if template.cost <= self.character.reputation_available:
            self.character.add_template(template)
        else:
            raise ValueError()


class CreationTemplateObject(TemplateObject):
    """The templates of a new character's template step (``/new/constructed/<pk>``,
    CG1) as a lazy, server-searched card list.

    It offers what the step always offered: the categories allowed at
    character creation, and in them the templates the user may give the
    character (``creation.offered_templates``: canon within its extensions or
    the core, playable unless it is a plot NPC, and the homebrew it may use,
    the campaign's hidden homebrew only for the game master), in their
    categories, with no homebrew tab of their own. The step shows its own
    character points instead of a budget and toggles a card on click
    (``character_creation.js``), so the cards are its own
    (``card_template``); there is no "Create Homebrew" tab.
    """

    homebrew_form_class = None
    card_template = "characters/_constructed_template_card.html"

    def get_category_candidates(self):
        return TemplateCategory.objects.filter(allow_at_character_creation=True)

    def canon_scope(self, categories):
        qs = Template.objects.filter(category__in=categories)
        return homebrew_for_character(
            self.in_extensions(qs).choosable_for(self.character),
            self.character,
            self.user,
        )

    @cached_property
    def homebrew_pane(self):
        return None

    def get_budget(self):
        return None


class QuirkObject(CharacterObject):
    object_type = "quirk"
    model = QuirkCategory
    child_model = Quirk
    search_fields = (
        "name",
        "description",
        "positive_effects",
        "negative_effects",
        "category__name",
    )
    modifier_model = QuirkModifier
    modifier_owner = "quirk"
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
    search_fields = ("name", "country_name", "group__name")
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

    def remove(self, pk):
        self.character.characterlanguage_set.filter(id=pk).delete()

    def add(self, pk):
        language = self.get_object(pk)
        self.character.characterlanguage_set.get_or_create(language=language)


class BodyModificationObject(CurrencyBudgetMixin, CharacterObject):
    object_type = "body_modification"
    model = BodyModificationType
    child_model = BodyModification
    search_fields = ("name", "description", "rules", "type__name")
    modifier_model = BodyModificationModifier
    modifier_owner = "body_modification"
    homebrew_form_class = CreateBodyModificationForm
    required_extension = "bodymod"
    #: The body tab's per-socket add opens the list with ``?socket=<identifier>``.
    filter_params = ("socket",)

    @cached_property
    def card_filters(self):
        """The socket locations the listed modifications fit."""
        scope = self.child_model.objects.filter(
            Q(pk__in=self.canon_scope(self.categories).values("pk"))
            | Q(pk__in=self.get_homebrew_qs().values("pk"))
        )
        locations = SocketLocation.objects.filter(
            pk__in=BodyModificationSocketLocation.objects.filter(
                body_modification__in=scope
            ).values("socket_location_id")
        )
        return [
            CardFilter(
                "socket",
                _("socket location"),
                [(location.identifier, location.name) for location in locations],
            )
        ]

    def filter_q(self, chosen):
        if "socket" not in chosen:
            return Q()
        return Q(
            pk__in=BodyModificationSocketLocation.objects.filter(
                socket_location__identifier=chosen["socket"]
            ).values("body_modification_id")
        )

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
        jack_out_if_unplugged(self.character)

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
            is_active=starts_switched_on(obj),
        )
        self.character.clear_aspect_modifiers_cache()
        # A new consumer can take the data jack offline (an energy deficit).
        jack_out_if_unplugged(self.character)


class FoeObject(CharacterObject):
    object_type = "foe"
    model = FoeType
    child_model = Foe
    # Motives and tactics are not searchable: most viewers do not see them
    # (``card_hides_motives``), and a hit would tell they are there.
    search_fields = (
        "name",
        "short_description",
        "type__name",
        "foeaction__name",
        "foefeature__name",
    )
    filter_params = ("role", "tier", "world")
    homebrew_form_class = CreateFoeForm

    def search_q(self, q):
        """Also the foes that show the opening of their wiki page with ``q`` in it."""
        match = super().search_q(q)
        if not q:
            return match
        # A search counts every tab before it lists one.
        if q not in self._inherited_matches:
            self._inherited_matches[q] = inherited_text_matches(
                Foe, q, self.user or AnonymousUser()
            )
        return match | Q(pk__in=self._inherited_matches[q])

    @cached_property
    def _inherited_matches(self):
        return {}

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
            # master, the character a foe was brewed for (whether its creator
            # may still edit it) and the campaign of a character's own foe
            # (the campaign it plays in, or its plot's), a lore foe's master
            # plot.
            .select_related(
                "type",
                "wiki_page__world",
                "homebrew_campaign__created_by",
                "homebrew_character__created_by",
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
        # The worlds of the world filter, and those the cards' wiki links
        # resolve in (``rules_extras.wiki_text``), once for all of them.
        return qs.prefetch_related("extensions")

    @cached_property
    def card_filters(self):
        """Role and tier, with the roles and tiers the listed foes have.

        On the card list that shows every world together, the world comes
        first, with the worlds those foes are in (``lists_worlds``), when
        there are two or more. Two small queries over the list's scope.
        """
        scope = self.child_model.objects.filter(
            Q(pk__in=self.canon_scope(self.categories).values("pk"))
            | Q(pk__in=self.get_homebrew_qs().values("pk"))
        )
        filters = []
        if self.lists_worlds:
            worlds = Extension.objects.filter(
                type="w",
                is_active=True,
                pk__in=Foe.extensions.through.objects.filter(foe__in=scope).values(
                    "extension_id"
                ),
            )
            worlds = {extension.identifier: extension.name for extension in worlds}
            if len(worlds) >= 2:
                filters.append(
                    CardFilter(
                        "world",
                        _("world"),
                        sorted(worlds.items(), key=lambda world: world[1]),
                    )
                )
        pairs = set(scope.order_by().values_list("role", "tier").distinct())
        roles = {role for role, _tier in pairs if role}
        tiers = {tier for _role, tier in pairs if tier is not None}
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

    def filter_q(self, chosen):
        match = Q()
        if "role" in chosen:
            match &= Q(role=chosen["role"])
        if "tier" in chosen:
            match &= Q(tier=int(chosen["tier"]))
        if "world" in chosen:
            in_world = Foe.objects.filter(
                extensions__identifier=chosen["world"],
                extensions__type="w",
                extensions__is_active=True,
            )
            match &= Q(pk__in=in_world.values("pk"))
        return match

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
    search_fields = (
        "name",
        "description",
        "category__name",
        "recipeingredient__ingredient__name",
    )
    category_field = "category"
    homebrew_form_class = CreateRecipeForm

    def prefetch_cards(self, qs):
        return (
            super()
            .prefetch_cards(qs)
            .select_related("difficulty", "result_item")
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
