import itertools

from django.conf import settings
from django.contrib import admin
from django.core.exceptions import FieldDoesNotExist, FieldError, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Count, Min, Prefetch, Q, QuerySet, Sum
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from sorl.thumbnail import get_thumbnail
from transmeta import TransMeta

from apps.armory.choices import COLOR_CLASS_CHOICES
from apps.armory.mixins import SearchableCardListMixin
from apps.homebrew.models import (
    HomebrewModel,
    HomebrewQuerySet,
    exclude_foreign_homebrew,
    exclude_homebrew,
    own_homebrew_q,
)
from apps.worlds.models import World
from apps.worlds.shown import NO_VIEWER, ShowsWikiPage
from apps.worlds.unique_slugify import unique_slugify
from phasesix.models import (
    MaterialDetailMixin,
    ModelWithImage,
    PhaseSixModel,
    image_upload_path,
)
from phasesix.utils import name_sort_key, static_thumbnail, translated_value

CHARACTER_ASPECT_CHOICES = (
    ("base_languages", _("Languages")),
    ("base_contacts", _("Contacts")),
    ("base_max_health", _("Max health")),
    ("base_max_arcana", _("Max arcana")),
    ("base_spell_points", _("Spell points")),
    ("base_actions", _("Actions")),
    ("base_minimum_roll", _("Minimum roll")),
    ("base_rest_minimum_roll", _("Rest minimum roll")),
    ("base_protection", _("Protection")),
    ("base_evasion", _("Evasion")),
    ("base_bonus_dice", _("Bonus dice")),
    ("base_destiny_dice", _("Destiny dice")),
    ("base_rerolls", _("Rerolls")),
    ("base_base_stress", _("Base stress")),
    ("base_max_stress", _("Max stress")),
    ("base_civic_score", _("Civic Score (Sternlos)")),
)


class ModifierBaseQuerySet(models.QuerySet):
    def for_character(self, character):
        """The modifiers that reach ``character``, once per row that brings
        them: every template, equipped riot gear, every quirk and powered body
        modification (two rows of one object count twice). The value
        breakdowns (``apps.characters.breakdown.ModifierLedger``) count the same.
        """
        if hasattr(self.model, "template"):
            return self.filter(
                template__charactertemplate__in=character.charactertemplate_set.all(),
            )
        if hasattr(self.model, "riot_gear"):
            return self.filter(
                riot_gear__characterriotgear__in=character.characterriotgear_set.filter(
                    is_equipped=True
                )
            )
        if hasattr(self.model, "quirk"):
            return self.filter(quirk__in=character.quirks.all())
        if hasattr(self.model, "body_modification"):
            return self.filter(
                body_modification__characterbodymodification__in=(
                    character.characterbodymodification_set.switched_on().exclude(
                        pk__in=character.body_modification_power().offline_ids
                    )
                )
            )
        return self.none()

    def skill_modifier_sum(self, skill):
        return (
            self.filter(skill=skill).aggregate(Sum("skill_modifier"))[
                "skill_modifier__sum"
            ]
            or 0
        )

    def aspect_modifier_sum(self, aspect):
        return (
            self.filter(aspect=aspect).aggregate(Sum("aspect_modifier"))[
                "aspect_modifier__sum"
            ]
            or 0
        )

    def attribute_modifier_sum(self, attribute_identifier):
        return (
            self.filter(attribute__identifier=attribute_identifier).aggregate(
                Sum("attribute_modifier")
            )["attribute_modifier__sum"]
            or 0
        )

    def allows_priest_actions(self):
        return self.filter(allows_priest_actions=True).exists()

    def unlocked_spell_origins(self):
        return (
            self.filter(unlocks_spell_origin__isnull=False)
            .distinct()
            .values_list("unlocks_spell_origin__id", flat=True)
        )


MODIFIER_RELATIONS = (
    "attribute",
    "skill",
    "knowledge__skill",
    "unlocks_spell_origin",
)


def modifiers_for_qs(qs):
    """
    Returns a dictionary with the modifiers for an object with modifiers (Template,
    BodyModification, RiotGear, Quirk, etc.). Aggregates the modifiers for each
    aspect, attribute, skill, knowledge, and spell origin.
    """
    mods = {}

    aspect_totals = {}
    attribute_totals = {}
    skill_totals = {}
    knowledge_totals = {}
    knowledge_skill_names = {}
    spell_origin_names = set()

    aspect_label_map = dict(CHARACTER_ASPECT_CHOICES)
    iter_qs = qs
    if not isinstance(qs, QuerySet) or qs._result_cache is None:
        # Rows already fetched (a prefetched ``..._set.all()``) are used as
        # they are; a fresh queryset joins what the totals read.
        iter_qs = qs.select_related(*MODIFIER_RELATIONS)

    for row in iter_qs:
        if row.aspect is not None and row.aspect_modifier is not None:
            aspect_totals[row.aspect] = (
                aspect_totals.get(row.aspect, 0) + row.aspect_modifier
            )
        if row.attribute_id is not None and row.attribute_modifier is not None:
            name = row.attribute.name  # translatable field via TransMeta
            attribute_totals[name] = (
                attribute_totals.get(name, 0) + row.attribute_modifier
            )
        if row.skill_id is not None and row.skill_modifier is not None:
            name = row.skill.name
            skill_totals[name] = skill_totals.get(name, 0) + row.skill_modifier
        if row.knowledge_id is not None and row.knowledge_modifier is not None:
            name = row.knowledge.name
            knowledge_totals[name] = (
                knowledge_totals.get(name, 0) + row.knowledge_modifier
            )
            if row.knowledge.skill_id is not None:
                knowledge_skill_names[str(name)] = row.knowledge.skill.name
        if row.unlocks_spell_origin_id is not None:
            spell_origin_names.add(row.unlocks_spell_origin.name)

    if aspect_totals:
        aspects = {}
        for code, total in aspect_totals.items():
            if total:
                label = str(aspect_label_map.get(code, code))
                aspects[label] = f"+{total}" if total > 0 else f"{total}"
        if aspects:
            mods["aspects"] = aspects
    if attribute_totals:
        attributes = {
            str(name): f"+{total}" if total > 0 else f"{total}"
            for name, total in attribute_totals.items()
            if total
        }
        if attributes:
            mods["attributes"] = attributes
    if skill_totals:
        skills = {
            str(name): f"+{total}" if total > 0 else f"{total}"
            for name, total in skill_totals.items()
            if total
        }
        if skills:
            mods["skills"] = skills
    if knowledge_totals:
        knowledge = {
            str(name): f"+{total}" if total > 0 else f"{total}"
            for name, total in knowledge_totals.items()
            if total
        }
        if knowledge:
            mods["knowledge"] = knowledge
            # The skill a knowledge is rolled with ("Hacken (Mechanik) +1").
            knowledge_skills = {
                name: str(knowledge_skill_names[name])
                for name in knowledge
                if name in knowledge_skill_names
            }
            if knowledge_skills:
                mods["knowledge_skills"] = knowledge_skills
    if spell_origin_names:
        mods["spell_origins"] = {str(name): True for name in sorted(spell_origin_names)}

    return mods


class ModifierBase(models.Model, metaclass=TransMeta):
    objects = ModifierBaseQuerySet.as_manager()

    aspect = models.CharField(
        verbose_name=_("aspect"),
        max_length=40,
        choices=CHARACTER_ASPECT_CHOICES,
        null=True,
        blank=True,
    )
    aspect_modifier = models.IntegerField(
        verbose_name=_("aspect modifier"), blank=True, null=True
    )
    attribute = models.ForeignKey(
        "rules.Attribute",
        on_delete=models.CASCADE,
        verbose_name=_("attribute"),
        null=True,
        blank=True,
    )
    attribute_modifier = models.IntegerField(
        verbose_name=_("attribute modifier"), blank=True, null=True
    )
    skill = models.ForeignKey(
        "rules.Skill",
        on_delete=models.CASCADE,
        verbose_name=_("skill"),
        null=True,
        blank=True,
    )
    skill_modifier = models.IntegerField(
        verbose_name=_("skill modifier"), blank=True, null=True
    )
    knowledge = models.ForeignKey(
        "rules.Knowledge",
        on_delete=models.CASCADE,
        verbose_name=_("knowledge"),
        null=True,
        blank=True,
    )
    knowledge_modifier = models.IntegerField(
        verbose_name=_("knowledge modifier"), blank=True, null=True
    )
    unlocks_spell_origin = models.ForeignKey(
        "magic.SpellOrigin",
        verbose_name=_("unlocks spell origin"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    allows_priest_actions = models.BooleanField(
        _("allows priest actions"), default=False
    )

    class Meta:
        abstract = True


def extension_q(extensions, prefix=""):
    """Match objects in ``extensions`` or in any mandatory (core) extension.

    ``prefix`` reaches the extensions through a relation, e.g. ``"item__"``.
    """
    lookup = f"{prefix}extensions__id__in"
    return Q(**{lookup: extensions.all()}) | Q(
        **{lookup: Extension.objects.filter(is_mandatory=True)}
    )


def without_hidden(queryset, extensions):
    """``queryset`` without the objects hidden in the world ``extensions`` stand for.

    A model opts in with a many-to-many field ``hidden_in_worlds`` to
    ``Extension`` (``Foe`` and ``Template`` have one); any other model passes through. Objects are
    hidden only while ``extensions`` hold exactly one world extension: several
    worlds together, such as the generic brand's lists and the generic rulebook,
    show everything, and so do extensions without a world. The limit of that
    rule: on a site with a single active world, or a single world with a
    rulebook, the generic lists or the generic rulebook hold one world too, and
    hide its hidden objects.

    Lazy, as subqueries: no query of its own and no repeated rows.
    """
    try:
        queryset.model._meta.get_field("hidden_in_worlds")
    except FieldDoesNotExist:
        return queryset
    # One group of all the world extensions: its only member, or no row.
    only_world = (
        Extension.objects.filter(
            pk__in=extensions.all().values("pk"), type=Extension.TYPE_WORLD
        )
        .order_by()
        .values("type")
        .annotate(total=Count("pk"), only_id=Min("pk"))
        .filter(total=1)
        .values("only_id")
    )
    hidden = queryset.model.objects.filter(hidden_in_worlds__in=only_world)
    return queryset.exclude(pk__in=hidden.values("pk"))


def filter_for_extensions(queryset, extensions):
    """The objects of any queryset in ``extensions`` (``extension_q``), without
    those hidden in their world (``without_hidden``); models without extensions
    pass through."""
    try:
        queryset = queryset.filter(extension_q(extensions))
    except FieldError:
        return queryset
    return without_hidden(queryset, extensions)


class ExtensionSelectQuerySet(models.QuerySet):
    def for_extensions(self, extension_rm):
        if isinstance(extension_rm, Extension):
            extension_rm = Extension.objects.filter(pk=extension_rm.pk)
        return without_hidden(self.filter(extension_q(extension_rm)), extension_rm)

    def for_world(self, world):
        core = Extension.objects.filter(is_mandatory=True)
        in_world = self.filter(
            extensions__in=itertools.chain(
                [world.extension, world.extension.fixed_epoch],
                core,
                world.extension.fixed_extensions.all(),
            )
        )
        return without_hidden(in_world, Extension.objects.filter(pk=world.extension.pk))


class ExtensionQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)

    def for_world_identifier(self, world_identifier):
        world = World.objects.get(extension__identifier=world_identifier)
        return self.for_world(world)

    def for_world(self, world):
        if world is None:
            return self.active()

        q = Q(is_mandatory=True)
        if world and world.extension:
            q |= Q(pk=world.extension.pk)
            q |= Q(pk__in=world.extension.fixed_extensions.all())
        if world and world.extension.fixed_epoch:
            q |= Q(pk=world.extension.fixed_epoch.pk)
        return self.active().filter(q)

    def selectable(self, extension_type):
        """Active, optional extensions of one type, as offered by the creation wizards."""
        return self.active().filter(is_mandatory=False, type=extension_type)

    def first_class_extensions(self):
        return self.filter(Q(type="e") | Q(is_mandatory=True)).filter(is_active=True)


class Extension(ModelWithImage, PhaseSixModel, metaclass=TransMeta):
    """
    A PhaseSix source book extension
    """

    TYPE_EXTENSION = "x"
    TYPE_EPOCH = "e"
    TYPE_WORLD = "w"
    EXTENSION_TYPE_CHOICES = (
        (TYPE_EXTENSION, _("Extension")),
        (TYPE_EPOCH, _("Epoch")),
        (TYPE_WORLD, _("World")),
    )
    objects = ExtensionQuerySet.as_manager()
    image_upload_to = "extension_images"

    is_mandatory = models.BooleanField(_("is mandatory"), default=False)
    is_active = models.BooleanField(_("is active"), default=True)
    type = models.CharField(
        _("type"), max_length=1, choices=EXTENSION_TYPE_CHOICES, default="x"
    )

    name = models.CharField(_("name"), max_length=120)
    identifier = models.CharField(_("identifier"), max_length=20, unique=True)
    description = models.TextField(_("description"), blank=True, null=True)

    year_range = models.CharField(_("year range"), blank=True, null=True, max_length=50)
    fa_icon_class = models.CharField(
        _("FA Icon Class"), max_length=30, default="fas fa-book"
    )
    fa_icon_latex = models.CharField(_("FA Icon LaTeX"), max_length=30, default="")
    vehicle_icon = models.CharField(
        _("vehicle icon"),
        max_length=60,
        blank=True,
        default="",
        db_default="",
        validators=[
            RegexValidator(
                r"^((fas|far|fab) fa-[a-z0-9-]+|gi gi-[a-z0-9-]+)$",
                _(
                    "A Font Awesome class such as 'fas fa-ship' or a Game Icon such as 'gi gi-delapouite-sailboat'."
                ),
            )
        ],
        help_text=_(
            "The icon of the character sheet's vehicle tab for characters of this "
            "world or epoch; empty: no opinion (the world's, else the epoch's, else a car)."
        ),
    )

    ordering = models.IntegerField(_("ordering"), default=100)

    # only world related
    currency_map = models.ForeignKey(
        "armory.CurrencyMap", blank=True, null=True, on_delete=models.SET_NULL
    )
    fixed_extensions = models.ManyToManyField(
        "self",
        blank=True,
        limit_choices_to={"type": "x"},
        help_text=_(
            "Mandatory extensions for a world. Only applies if this object is a world"
        ),
    )
    fixed_epoch = models.ForeignKey(
        "self",
        limit_choices_to={"type": "e"},
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    exclusive_languages = models.BooleanField(
        default=False, help_text=_("Don't allow epoch languages if this is set.")
    )

    class Meta:
        ordering = ("ordering",)
        translate = ("name", "description", "year_range")
        verbose_name = _("extension")
        verbose_name_plural = _("extensions")

    @property
    def is_epoch(self):
        return self.type == "e"

    @property
    def is_world(self):
        return self.type == "w"

    def __str__(self):
        return self.name


class NpcOnlyQuerySet(models.QuerySet):
    """Lineages and templates flagged ``npc_only`` are for NPCs, not for players."""

    def playable(self):
        """What players may choose for their characters."""
        return self.filter(npc_only=False)

    def choosable_for(self, character):
        """Everything for a plot NPC, only the playable ones for a player character."""
        if character.is_plot_npc:
            return self
        return self.playable()


class LineageQuerySet(NpcOnlyQuerySet, HomebrewQuerySet, ExtensionSelectQuerySet):
    pass


class Lineage(HomebrewModel, PhaseSixModel, metaclass=TransMeta):
    objects = LineageQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=80)
    npc_only = models.BooleanField(
        _("NPC only"),
        default=False,
        help_text=_(
            "Players cannot choose this lineage for their characters; only NPCs "
            "can have it."
        ),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        models.CASCADE,
        verbose_name=_("created by"),
        null=True,
        blank=True,
    )
    description = models.TextField(_("description"), blank=True, null=True)
    rules = models.TextField(
        _("rules"),
        blank=True,
        null=True,
        help_text=_(
            "What holds for every variant of the lineage, in every world. It is "
            "shown in addition to the variant's own rules."
        ),
    )

    extensions = models.ManyToManyField("rules.Extension")

    base_languages = models.IntegerField(_("languages"), default=0)
    base_contacts = models.IntegerField(_("contacts"), default=0)

    base_max_health = models.IntegerField(_("max health"), default=6)

    base_max_arcana = models.IntegerField(_("max arcana"), default=0)
    base_spell_points = models.IntegerField(_("spell points"), default=0)

    base_actions = models.IntegerField(_("base actions"), default=2)
    base_minimum_roll = models.IntegerField(_("base minimum roll"), default=5)

    base_bonus_dice = models.IntegerField(_("base bonus dice"), default=0)
    base_destiny_dice = models.IntegerField(_("base destiny dice"), default=0)
    base_rerolls = models.IntegerField(_("base rerolls"), default=0)

    # Base Values
    base_evasion = models.IntegerField(_("base evasion"), default=0)
    base_protection = models.IntegerField(_("base protection"), default=0)

    # horror
    base_base_stress = models.IntegerField(  # Yes, base_base
        _("base stress"),
        default=0,
        help_text=_(
            "Stress every character of this lineage starts with; "
            "it adds to the stress gained in play."
        ),
    )
    base_max_stress = models.IntegerField(
        _("max stress"),
        default=10,
        help_text=_(
            "Most stress a character of this lineage can take; "
            "the base stress counts towards it."
        ),
    )
    template_points = models.IntegerField(_("template points"), default=20)

    # Body Modifications
    base_bio_strain = models.IntegerField(_("bio strain"), default=0)
    base_energy = models.IntegerField(_("energy"), default=0)
    base_sockets_head = models.IntegerField(_("sockets head"), default=1)
    base_sockets_torso = models.IntegerField(_("sockets torso"), default=4)
    base_sockets_left_arm = models.IntegerField(_("sockets left arm"), default=2)
    base_sockets_right_arm = models.IntegerField(_("sockets right arm"), default=2)
    base_sockets_left_leg = models.IntegerField(_("sockets left leg"), default=2)
    base_sockets_right_leg = models.IntegerField(_("sockets right leg"), default=2)

    class Meta:
        translate = (
            "name",
            "description",
            "rules",
        )
        verbose_name = _("lineage")
        verbose_name_plural = _("lineages")

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.is_homebrew and self.pk and self.variants.without_homebrew().exists():
            raise ValidationError(
                _("This lineage has canon variants, so it cannot be homebrew.")
            )

    def variants_on_offer(
        self,
        extensions,
        *,
        for_npc=False,
        character=None,
        campaign=None,
        plot=None,
        secrets=False,
    ):
        """The variants a character of this lineage may have, by id.

        Those of ``extensions`` (a queryset: the character's) or the core. If
        none of them fits, all of the lineage's variants, so that a character
        gets its lineage's template in every world. Never on offer: foreign
        homebrew (``character``, ``campaign``, ``plot`` and ``secrets`` say
        whose it may have, as in ``exclude_foreign_homebrew``), variants
        hidden in the world (``without_hidden``) and, unless ``for_npc``,
        ``npc_only`` ones.
        """
        variants = exclude_foreign_homebrew(
            without_hidden(self.variants.all(), extensions),
            character=character,
            campaign=campaign,
            plot=plot,
            secrets=secrets,
        )
        if not for_npc:
            variants = variants.playable()
        fitting = variants.for_extensions(extensions)
        if fitting.exists():
            variants = fitting
        return variants.order_by("pk").distinct()

    def as_dict(self):
        """The lineage's rules and base values, as the rulebook prints them with
        its variants (``Template.as_dict``)."""
        return {
            "name": self.name,
            "rules": self.rules,
            "npc_only": self.npc_only,
            "max_health": self.base_max_health,
            "max_stress": self.base_max_stress,
            "base_stress": self.base_base_stress,
            "max_arcana": self.base_max_arcana,
            "spell_points": self.base_spell_points,
            "actions": self.base_actions,
            "minimum_roll": self.base_minimum_roll,
            "bonus_dice": self.base_bonus_dice,
            "destiny_dice": self.base_destiny_dice,
            "rerolls": self.base_rerolls,
            "evasion": self.base_evasion,
            "protection": self.base_protection,
            "languages": self.base_languages,
            "contacts": self.base_contacts,
            "template_points": self.template_points,
            "bio_strain": self.base_bio_strain,
            "energy": self.base_energy,
            "sockets": {
                "head": self.base_sockets_head,
                "torso": self.base_sockets_torso,
                "left_arm": self.base_sockets_left_arm,
                "right_arm": self.base_sockets_right_arm,
                "left_leg": self.base_sockets_left_leg,
                "right_leg": self.base_sockets_right_leg,
            },
        }


class Attribute(models.Model, metaclass=TransMeta):
    KIND_CHOICES = (
        ("per", _("persona")),
        ("phy", _("physis")),
    )
    name = models.CharField(_("name"), max_length=120)
    identifier = models.CharField(_("identifier"), max_length=120)
    description = models.TextField(_("description"), blank=True, null=True)
    kind = models.CharField(_("kind"), max_length=3, choices=KIND_CHOICES)

    class Meta:
        translate = ("name", "description")
        verbose_name = _("attribute")
        verbose_name_plural = _("attributes")

    def __str__(self):
        return self.name


class Skill(models.Model, metaclass=TransMeta):
    objects = ExtensionSelectQuerySet.as_manager()
    KIND_CHOICES = (
        ("p", _("practical")),
        ("m", _("mind")),
    )
    name = models.CharField(_("name"), max_length=120)
    description = models.TextField(_("description"), blank=True, null=True)
    kind = models.CharField(_("kind"), max_length=1, choices=KIND_CHOICES)
    extensions = models.ManyToManyField("rules.Extension")
    is_magical = models.BooleanField(_("is magical"), default=False)

    reference_attribute_1 = models.ForeignKey(
        "rules.Attribute",
        verbose_name=_("reference attribute 1"),
        related_name="reference_attribute_1_set",
        on_delete=models.CASCADE,
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("skill")
        verbose_name_plural = _("skills")

    def __str__(self):
        return self.name


class Knowledge(PhaseSixModel, metaclass=TransMeta):
    objects = ExtensionSelectQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=120)
    extensions = models.ManyToManyField("rules.Extension")
    description = models.TextField(_("description"), blank=True, null=True)
    skill = models.ForeignKey(
        Skill, verbose_name=_("Skill"), blank=True, null=True, on_delete=models.SET_NULL
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("knowledge")
        verbose_name_plural = _("knowledge")

    def __str__(self):
        return self.name


class TemplateCategory(SearchableCardListMixin, models.Model, metaclass=TransMeta):
    COLOR_CLASS_CHOICES = (
        ("", _("None")),
        ("primary", "primary"),
        ("secondary", "secondary"),
        ("success", "success"),
        ("danger", "danger"),
        ("warning", "warning"),
        ("info", "info"),
        ("light", "light"),
        ("dark", "dark"),
        ("muted", "muted"),
        ("white", "white"),
    )
    name = models.CharField(_("name"), max_length=120)
    fg_color_class = models.CharField(
        _("bootstrap color class"),
        max_length=10,
        blank=True,
        choices=COLOR_CLASS_CHOICES,
        default="",
    )
    bg_color_class = models.CharField(
        _("bootstrap color class"),
        max_length=10,
        blank=True,
        choices=COLOR_CLASS_CHOICES,
        default="",
    )
    description = models.TextField(_("description"), blank=True, null=True)
    sort_order = models.IntegerField(_("sort order"), default=1000)
    allow_for_reputation = models.BooleanField(_("Allow for reputation"), default=True)
    allow_at_character_creation = models.BooleanField(
        _("Allow at character creation"), default=True
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("template category")
        verbose_name_plural = _("template categories")
        ordering = ("sort_order",)

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        templates = self.template_set.for_cards()
        if extension_qs is not None:
            return templates.for_extensions(extension_qs).distinct()
        return templates.distinct()

    def as_dict(self, extension_qs=None, world_id=None):
        return {
            "name": self.name,
            "description": self.description,
            "objects": [
                obj.as_dict(world_id=world_id)
                for obj in exclude_homebrew(
                    self.child_item_qs(extension_qs=extension_qs)
                ).select_related("variant_of")
            ],
        }

    def get_bg_color_class(self):
        if self.bg_color_class:
            return f"bg-{self.bg_color_class}"
        return ""

    def get_fg_color_class(self):
        if self.fg_color_class:
            return f"text-{self.fg_color_class}"
        return ""


MAGIC_ASPECTS = ("base_max_arcana", "base_spell_points")


class TemplateQuerySet(NpcOnlyQuerySet, HomebrewQuerySet, ExtensionSelectQuerySet):
    def without_variants(self):
        """Without the variants of lineages: a character gets one only through
        its lineage (``Lineage.variants_on_offer``), never from a catalog."""
        return self.filter(variant_of=None)

    def choosable_for(self, character):
        """What ``character`` may choose from a catalog: no variants, whatever
        their category allows, and NPC-only templates only for a plot NPC."""
        return super().choosable_for(character).without_variants()

    def for_cards(self):
        """Fetch what a template card shows along with the templates.

        Its category, creator, modifiers (with what they modify),
        extensions and images per world, so a list of cards costs the same few
        queries however many templates it shows.
        """
        return self.select_related("category", "created_by__profile").prefetch_related(
            Prefetch(
                "templatemodifier_set",
                queryset=TemplateModifier.objects.select_related(*MODIFIER_RELATIONS),
            ),
            "extensions",
            "world_images",
        )


class FigureMixin:
    """An image that is a whole figure on a transparent background."""

    def get_image_url(self, geometry="180", crop=None):
        """The whole figure within ``geometry``, transparent; never cropped."""
        if not self.image:
            return None
        return get_thumbnail(
            self.image, geometry, format="WEBP", quality=90, upscale=False
        ).url


class Template(
    FigureMixin,
    MaterialDetailMixin,
    HomebrewModel,
    ModelWithImage,
    PhaseSixModel,
    metaclass=TransMeta,
):
    """
    A character creation template

    Its image is a whole figure on a transparent background, above all for the
    variants of a lineage. Every page shows it uncropped, in thumbnails of a
    format with alpha (``get_image_url``). A world may have an image of its own
    (``TemplateWorldImage``); ``image_for`` picks the one to show.
    """

    objects = TemplateQuerySet.as_manager()
    detail_url_name = "rules:template_detail"
    image_upload_to = "template_images"

    name = models.CharField(_("name"), max_length=120)

    extensions = models.ManyToManyField("rules.Extension")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        models.CASCADE,
        verbose_name=_("created by"),
        null=True,
        blank=True,
    )
    category = models.ForeignKey(
        TemplateCategory, models.CASCADE, verbose_name=_("category")
    )
    variant_of = models.ForeignKey(
        Lineage,
        models.SET_NULL,
        related_name="variants",
        verbose_name=_("variant of"),
        null=True,
        blank=True,
        help_text=_(
            "Makes this template a variant of the lineage: a character of the "
            "lineage gets one of its variants, and no template list offers it."
        ),
    )
    # Read by ``without_hidden``, by this name on any model that has it.
    hidden_in_worlds = models.ManyToManyField(
        "rules.Extension",
        blank=True,
        limit_choices_to={"type": "w"},
        related_name="hidden_template_set",
        verbose_name=_("hidden in worlds"),
        help_text=_(
            "The template lists, pickers and the rulebook of these worlds leave "
            "the template out, even if their epoch or extensions include it, and "
            "new characters there do not get it as a variant. Characters that "
            "already have it keep it."
        ),
    )

    rules = models.TextField(_("rules"), blank=True, null=True)
    show_rules_in_combat = models.BooleanField(
        _("Show rules in combat"),
        default=False,
        help_text=_("Show the rule as combat action on the combat tab."),
    )
    show_in_attack_dice_rolls = models.BooleanField(
        _("Show in attack dice rolls"),
        default=False,
        help_text=_("Show the name in attack dice rolls."),
    )
    quote = models.TextField(_("quote"), blank=True, null=True)
    quote_author = models.CharField(
        _("quote author"), max_length=50, null=True, blank=True
    )

    cost = models.IntegerField(verbose_name=_("cost"), default=1)
    is_mastery = models.BooleanField(_("is mastery"), default=False)
    npc_only = models.BooleanField(
        _("NPC only"),
        default=False,
        help_text=_(
            "Players cannot add this template to their characters; only NPCs can "
            "have it."
        ),
    )

    class Meta:
        translate = (
            "name",
            "rules",
        )
        verbose_name = _("character template")
        verbose_name_plural = _("character templates")
        ordering = ("category__sort_order",)

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        lineage = self.variant_of
        if lineage is not None and lineage.is_homebrew and not self.is_homebrew:
            raise ValidationError(
                _("A canon template can only be a variant of a canon lineage.")
            )

    @property
    def lineage_with_rules(self):
        """The lineage it is a variant of if that has rules, which hold for the
        variant too; None otherwise. Like ``as_dict``, canon names no homebrew
        lineage."""
        lineage = self.variant_of
        if lineage is None or not lineage.rules:
            return None
        if lineage.is_homebrew and not self.is_homebrew:
            return None
        return lineage

    @admin.display(boolean=True)
    def has_quote(self):
        if self.quote:
            return True
        return False

    @admin.display(boolean=True)
    def has_rules(self):
        if self.rules:
            return True
        return False

    def image_for(self, world_id):
        """What holds the image to show in a world: its ``TemplateWorldImage``,
        else the template itself, None without an image.

        Image, copyright and link all come from the returned object.
        ``world_id`` is the id of the world's extension, None for no world.
        Reads ``world_images`` as a whole, so a prefetch (``for_cards``) saves
        the query.
        """
        if world_id:
            for world_image in self.world_images.all():
                if world_image.world_id == world_id:
                    return world_image
        return self if self.image else None

    def possible_worlds(self):
        """The active world extensions the template can appear in: they include
        one of its extensions, and it is not hidden there. Characters of a world
        without a fixed epoch choose their epoch and extensions, so any fits."""
        worlds = (
            Extension.objects.active()
            .filter(type=Extension.TYPE_WORLD)
            .exclude(pk__in=self.hidden_in_worlds.values("pk"))
        )
        extensions = list(self.extensions.all())
        if any(extension.is_mandatory for extension in extensions):
            return worlds
        ids = [extension.pk for extension in extensions]
        fits = Q(pk__in=ids) | Q(fixed_epoch__in=ids) | Q(fixed_extensions__in=ids)
        if not all(extension.is_world for extension in extensions):
            fits |= Q(fixed_epoch=None)
        return worlds.filter(fits).distinct()

    def _prefetched_modifiers(self):
        """The modifiers ``for_cards`` fetched, or None without a prefetch."""
        cache = getattr(self, "_prefetched_objects_cache", {})
        if "templatemodifier_set" in cache:
            return list(cache["templatemodifier_set"])
        return None

    @property
    def has_allows_priest_action(self):
        modifiers = self._prefetched_modifiers()
        if modifiers is not None:
            return any(modifier.allows_priest_actions for modifier in modifiers)
        return self.templatemodifier_set.filter(allows_priest_actions=True).exists()

    @property
    def is_magic_template(self):
        modifiers = self._prefetched_modifiers()
        if modifiers is not None:
            return any(
                (modifier.skill_id is not None and modifier.skill.is_magical)
                or modifier.unlocks_spell_origin_id is not None
                or modifier.aspect in MAGIC_ASPECTS
                for modifier in modifiers
            )
        return self.templatemodifier_set.filter(
            Q(skill__is_magical=True)
            | Q(unlocks_spell_origin__isnull=False)
            | Q(aspect__in=MAGIC_ASPECTS)
        ).exists()

    def as_dict(self, world_id=None):
        """``world_id``: the world extension whose image it gets (``image_for``)."""
        figure = self.image_for(world_id)
        lineage = self.variant_of
        if lineage is not None and lineage.is_homebrew:
            lineage = None
        return {
            "name": self.name,
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "rules": self.rules,
            "quote": self.quote,
            "quote_author": self.quote_author,
            "cost": self.cost,
            "is_mastery": self.is_mastery,
            "npc_only": self.npc_only,
            "image": figure.image.url if figure else None,
            "image_copyright": (figure and figure.image_copyright) or None,
            "image_copyright_url": (figure and figure.image_copyright_url) or None,
            "modifiers": modifiers_for_qs(self.templatemodifier_set.all()),
            # The base values of the canon lineage this template is a variant
            # of, and which lineage that is; None for every other template.
            "lineage": lineage.as_dict() if lineage else None,
            "variant_of": {"id": lineage.pk, "name": lineage.name} if lineage else None,
        }


class TemplateWorldImage(FigureMixin, ModelWithImage, PhaseSixModel):
    """The image of a template in one world, shown there instead of the
    template's own (``Template.image_for``)."""

    image_upload_to = "template_images"

    template = models.ForeignKey(
        Template,
        models.CASCADE,
        related_name="world_images",
        verbose_name=_("template"),
    )
    world = models.ForeignKey(
        Extension,
        models.CASCADE,
        limit_choices_to={"type": Extension.TYPE_WORLD},
        related_name="template_images",
        verbose_name=_("world"),
    )
    # Required, unlike in ModelWithImage: a row without an image has no use.
    image = models.ImageField(_("image"), upload_to=image_upload_path, max_length=256)

    class Meta:
        ordering = ("world__ordering", "world")
        verbose_name = _("image for a world")
        verbose_name_plural = _("images for worlds")
        constraints = [
            models.UniqueConstraint(
                fields=("template", "world"), name="unique_template_world_image"
            )
        ]

    def __str__(self):
        return f"{self.template} ({self.world})"


class TemplateModifier(ModifierBase):
    template = models.ForeignKey(
        Template, verbose_name=_("template"), on_delete=models.CASCADE
    )

    def __str__(self):
        return self.template.name


class StatusEffect(PhaseSixModel, metaclass=TransMeta):
    objects = ExtensionSelectQuerySet.as_manager()

    extensions = models.ManyToManyField("rules.Extension")
    is_active = models.BooleanField(_("is active"), default=True)
    fa_icon_class = models.CharField(
        _("FA Icon Class"), max_length=30, default="fas fa-book"
    )
    color_class = models.CharField(
        _("color class"),
        max_length=20,
        choices=COLOR_CLASS_CHOICES,
        default="text-white",
    )
    name = models.CharField(_("name"), max_length=120)
    rules = models.TextField(_("rules"), blank=True, null=True)
    ordering = models.IntegerField(_("ordering"), default=100)

    class Meta:
        ordering = ("ordering",)
        translate = ("name", "rules")
        verbose_name = _("status effect")
        verbose_name_plural = _("status effects")

    def __str__(self):
        return self.name


class FoeType(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)

    class Meta:
        translate = ("name",)
        verbose_name = _("foe type")
        verbose_name_plural = _("foe types")

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        if extension_qs is not None:
            return self.foe_set.for_extensions(extension_qs).distinct()
        return self.foe_set.all().distinct()

    def as_dict(self, extension_qs=None):
        """The type with its canon foes, for the dump: by name in the active
        language, then by pk, so every call gives the same order."""
        foes = exclude_homebrew(
            self.child_item_qs(extension_qs=extension_qs)
        ).prefetch_related(*Foe.AS_DICT_PREFETCH)
        foes = sorted(foes, key=lambda foe: (name_sort_key(foe.name), foe.pk))
        return {"name": self.name, "objects": [obj.as_dict() for obj in foes]}


class FoeResistanceOrWeakness(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)

    class Meta:
        translate = ("name",)
        verbose_name = _("foe resistance or weakness")
        verbose_name_plural = _("foe resistances or weaknesses")

    def __str__(self):
        return self.name


class FoeQuerySet(HomebrewQuerySet, ExtensionSelectQuerySet):
    """Foes for a plot, or the campaign of a plot: canon foes, the campaign's
    own homebrew, whatever extensions it carries, and the foes the plot
    already links (a copy of a master plot links the homebrew of the campaign
    it was made from). A master plot offers its own plot lore instead of
    campaign homebrew. Other homebrew and other masters' lore stay out.

    ``for_plot`` and ``for_campaign`` leave out the foes hidden in the world.
    ``with_hidden`` keeps them, to look up a foe that is in use already (a
    token on a table).
    """

    def for_plot(self, plot, with_hidden=False):
        """The foes ``plot`` offers: canon foes of its world, epoch,
        extensions and further epochs (and the core) only
        (``Plot.foe_extensions``)."""
        return self._of_plot(plot, in_scope=True, with_hidden=with_hidden)

    def linkable_by_plot(self, plot):
        """The foes ``plot`` may link by id: canon foes of any world or
        extension, as they are public. ``Campaign.out_of_scope_content``
        warns about those outside a campaign's extensions."""
        return self._of_plot(plot, in_scope=False)

    def for_campaign(self, campaign, with_hidden=False):
        """``for_plot`` of the campaign's plot, which need not exist yet."""
        return self._of_campaign(campaign, in_scope=True, with_hidden=with_hidden)

    def linkable_by_campaign(self, campaign):
        """``linkable_by_plot`` of the campaign's plot, which need not exist yet."""
        return self._of_campaign(campaign, in_scope=False)

    def _of_plot(self, plot, in_scope, with_hidden=False):
        return self._scoped(
            plot.foe_extensions() if in_scope else None,
            plot.campaign,
            self.filter(plots=plot),
            master=plot if plot.is_master else None,
            with_hidden=with_hidden,
        )

    def _of_campaign(self, campaign, in_scope, with_hidden=False):
        return self._scoped(
            campaign.foe_extensions() if in_scope else None,
            campaign,
            self.filter(plots__campaign=campaign),
            with_hidden=with_hidden,
        )

    def _scoped(self, extensions, campaign, linked, master=None, with_hidden=False):
        """Canon foes of ``extensions`` (any canon foe for None), the homebrew
        of ``campaign``, the plot lore of ``master`` and the ``linked`` foes
        (those of the plot's pool)."""
        canon = Q(is_homebrew=False)
        if extensions is not None:
            in_scope = (
                self.filter(extension_q(extensions))
                if with_hidden
                else self.for_extensions(extensions)
            )
            canon = Q(pk__in=in_scope.without_homebrew().values("pk"))
        return self.filter(
            canon
            | own_homebrew_q(campaign=campaign, plot=master)
            | Q(pk__in=linked.values("pk"))
        )


def _sorted_names(objects):
    """The names of ``objects`` in the active language, sorted (``name_sort_key``)."""
    return [
        obj.name
        for obj in sorted(objects, key=lambda obj: (name_sort_key(obj.name), obj.pk))
    ]


#: The span of ``Foe.tier`` (also ``Foe.TIER_MIN`` and ``Foe.TIER_MAX``), for its
#: validators and its check constraint, which ``Foe.Meta`` cannot read off the class.
FOE_TIER_MIN = 1
FOE_TIER_MAX = 4


class Foe(
    ShowsWikiPage, HomebrewModel, ModelWithImage, PhaseSixModel, metaclass=TransMeta
):
    objects = FoeQuerySet.as_manager()
    image_upload_to = "foe_images"
    shown_text_field = "short_description"

    class Role(models.TextChoices):
        """What a foe does in an encounter; the rulebook explains each role."""

        MINION = "minion", _("Minion")
        HORDE = "horde", _("Horde")
        STANDARD = "standard", _("Standard")
        BRUISER = "bruiser", _("Bruiser")
        RANGED = "ranged", _("Ranged")
        SKULK = "skulk", _("Skulk")
        SUPPORT = "support", _("Support")
        LEADER = "leader", _("Leader")
        SOLO = "solo", _("Solo")
        SOCIAL = "social", _("Social")

    TIER_MIN = FOE_TIER_MIN
    TIER_MAX = FOE_TIER_MAX
    #: The roles ``group_size`` belongs to, where one entry stands for several
    #: creatures; any other role, and no role, has no group size. The site's
    #: forms, the admin and the MCP keep to this and to ``GROUP_SIZE_MAX``.
    GROUP_SIZE_ROLES = (Role.MINION, Role.HORDE)
    GROUP_SIZE_MAX = 1000

    #: What ``as_dict`` reads besides the foe, for lists of dicts (the dump).
    AS_DICT_PREFETCH = (
        "type",
        "resistances",
        "weaknesses",
        "foeaction_set",
        "extensions",
        "foefeature_set",
        "foeprotection_set__protection_type",
        "wiki_page__world",
    )

    extensions = models.ManyToManyField("rules.Extension")
    # Read by ``without_hidden``, by this name on any model that has it.
    hidden_in_worlds = models.ManyToManyField(
        "rules.Extension",
        blank=True,
        limit_choices_to={"type": "w"},
        related_name="hidden_foe_set",
        verbose_name=_("hidden in worlds"),
        help_text=_(
            "The foe lists, pickers and the rulebook of these worlds leave the foe "
            "out, even if their epoch or extensions include it. Plots and "
            "characters that already have it keep it."
        ),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        models.CASCADE,
        verbose_name=_("created by"),
        null=True,
        blank=True,
    )

    name = models.CharField(_("name"), max_length=120)
    short_description = models.TextField(_("short description"), blank=True, null=True)
    slug = models.SlugField(_("slug"), max_length=120, unique=True)

    type = models.ForeignKey(FoeType, verbose_name=_("type"), on_delete=models.CASCADE)
    wiki_page = models.OneToOneField(
        "worlds.WikiPage", blank=True, null=True, on_delete=models.SET_NULL
    )

    # Always present values
    health = models.IntegerField(_("health"), default=6)
    movement = models.IntegerField(_("movement"), default=4)

    strength = models.IntegerField(_("strength"), default=2)
    dexterity = models.IntegerField(_("dexterity"), default=2)
    # Its own context: "mind" is also a skill kind ("geistig" in German).
    mind = models.IntegerField(pgettext_lazy("foe", "mind"), default=2)

    # Values only displayed if other than default

    actions = models.IntegerField(_("actions"), default=2)

    stress_test_succeeded_stress = models.IntegerField(
        _("stress test succeeded stress"), default=0
    )
    stress_test_failed_stress = models.IntegerField(
        _("stress test failed stress"), default=0
    )

    resistances = models.ManyToManyField(
        FoeResistanceOrWeakness,
        blank=True,
        related_name="foe_resistance_set",
        verbose_name=_("resistances"),
    )
    weaknesses = models.ManyToManyField(
        FoeResistanceOrWeakness,
        blank=True,
        related_name="foe_weakness_set",
        verbose_name=_("weaknesses"),
    )

    # Optional for every foe, companions included; existing foes have none.
    role = models.CharField(
        _("role"),
        max_length=16,
        choices=Role.choices,
        blank=True,
        default="",
        # Containers still running the code without the field insert rows
        # during a deploy; the database fills it in for them.
        db_default="",
        help_text=_("How the foe fights and what it does in an encounter."),
    )
    tier = models.PositiveSmallIntegerField(
        _("tier"),
        blank=True,
        null=True,
        validators=[MinValueValidator(TIER_MIN), MaxValueValidator(TIER_MAX)],
        help_text=_(
            "How dangerous the foe is, from 1 to 4, to match encounters to the group."
        ),
    )
    motives_and_tactics = models.TextField(
        _("motives and tactics"),
        blank=True,
        null=True,
        help_text=_(
            "One sentence on what the foe wants and how it fights, such as "
            '"guards the nest, flees from fire".'
        ),
    )
    group_size = models.PositiveSmallIntegerField(
        _("group size"),
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
        help_text=_("For minions and hordes: how many creatures one entry stands for."),
    )

    class Meta:
        translate = ("name", "short_description", "motives_and_tactics")
        verbose_name = _("foe")
        verbose_name_plural = _("foes")
        constraints = [
            models.CheckConstraint(
                condition=Q(tier__isnull=True)
                | Q(tier__gte=FOE_TIER_MIN, tier__lte=FOE_TIER_MAX),
                name="rules_foe_tier_range",
            ),
            models.CheckConstraint(
                condition=Q(group_size__isnull=True) | Q(group_size__gte=1),
                name="rules_foe_group_size_min",
            ),
        ]

    def __str__(self):
        return self.name

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.name_de))
        super().save(**kwargs)

    def may_edit(self, user):
        return user.is_superuser or user == self.created_by

    def get_absolute_url(self):
        return reverse("rules:foe_detail", kwargs={"slug": self.slug})

    def get_image_url(self, geometry="180", crop="center", viewer=NO_VIEWER):
        """The foe's image, else its wiki page's as far as ``viewer`` may see
        it (``shown_image_owner``), else a silhouette."""
        owner = self.shown_image_owner(viewer)
        if owner is not None:
            return get_thumbnail(
                owner.image, geometry, crop=owner.get_image_crop(crop), quality=99
            ).url

        return static_thumbnail(
            "img/silhouette.png",
            geometry_string=geometry,
            crop=crop,
        )

    def as_dict(self):
        return {
            "name": self.name,
            # No viewer: a page of a private world stays out of the dump.
            "short_description": self.shown_text(NO_VIEWER).linked
            or self.short_description,
            "type": self.type.name,
            "health": self.health,
            "movement": self.movement,
            "strength": self.strength,
            "dexterity": self.dexterity,
            "mind": self.mind,
            "stress_test_succeeded_stress": self.stress_test_succeeded_stress,
            "stress_test_failed_stress": self.stress_test_failed_stress,
            # Lists in a fixed order; sorted here, so a prefetch keeps working.
            "resistances": _sorted_names(self.resistances.all()),
            "weaknesses": _sorted_names(self.weaknesses.all()),
            "actions": [
                action.as_dict()
                for action in sorted(self.foeaction_set.all(), key=lambda a: a.pk)
            ],
            "extensions": sorted(e.identifier for e in self.extensions.all()),
            # Read by the LaTeX rulebook too: keys are only ever added.
            "role": self.role or None,
            "role_display": self.get_role_display() if self.role else None,
            "tier": self.tier,
            "motives_and_tactics": self.motives_and_tactics or None,
            "group_size": self.group_size,
            "features": [feature.as_dict() for feature in self.foefeature_set.all()],
            "protections": [p.as_dict() for p in self.foeprotection_set.all()],
            # "actions" is the list above; this is the actions per round.
            "action_count": self.actions,
        }


class FoeAction(HomebrewModel, metaclass=TransMeta):
    foe = models.ForeignKey(Foe, verbose_name=_("foe"), on_delete=models.CASCADE)
    name = models.CharField(_("name"), max_length=256)
    skill = models.IntegerField(_("skill"), default=6)
    # Optional: some actions are only their roll (e.g. a plain attack).
    effect = models.TextField(_("effect"), blank=True)

    class Meta:
        translate = ("name", "effect")
        verbose_name = _("foe action")
        verbose_name_plural = _("foe actions")

    def as_dict(self):
        return {
            "name": self.name,
            "skill": self.skill,
            "effect": self.effect,
        }


class FoeFeature(HomebrewModel, metaclass=TransMeta):
    """A trait of a foe that needs no roll: its text says what happens.

    Attacks with a skill roll stay ``FoeAction``. ``kind`` is a label only.
    """

    class Kind(models.TextChoices):
        PASSIVE = "passive", _("Passive")
        ACTION = "action", _("Action")
        REACTION = "reaction", _("Reaction")

    foe = models.ForeignKey(Foe, verbose_name=_("foe"), on_delete=models.CASCADE)
    name = models.CharField(_("name"), max_length=120)
    description = models.TextField(_("description"))
    kind = models.CharField(
        _("kind"),
        max_length=8,
        choices=Kind.choices,
        default=Kind.PASSIVE,
        help_text=_(
            "Passive: always in effect. Action: the foe uses it on its turn. "
            "Reaction: the foe uses it in answer to something."
        ),
    )
    ordering = models.PositiveIntegerField(_("ordering"), default=0)

    class Meta:
        ordering = ("ordering", "pk")
        translate = ("name", "description")
        verbose_name = _("foe feature")
        verbose_name_plural = _("foe features")

    def __str__(self):
        # Safe without an active language: the admin's change messages.
        return translated_value(self, "name")

    def as_dict(self):
        return {
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
        }


#: The most points of one kind of protection a foe may have
#: (``FoeProtection.MAX_VALUE``), for its validator and its check constraint.
FOE_PROTECTION_MAX_VALUE = 20


class FoeProtection(HomebrewModel):
    """Points of one kind of protection a foe has, as riot gear gives a character.

    Each companion or table token of the foe spends and restores its own
    points (``apps.rules.protection``); this row is the full amount.
    """

    MAX_VALUE = FOE_PROTECTION_MAX_VALUE

    foe = models.ForeignKey(Foe, verbose_name=_("foe"), on_delete=models.CASCADE)
    protection_type = models.ForeignKey(
        "armory.ProtectionType",
        verbose_name=_("protection type"),
        on_delete=models.CASCADE,
    )
    value = models.PositiveSmallIntegerField(
        _("value"),
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_VALUE)],
        help_text=_(
            "Protection is the exception: a leader, a dragon or a solo in heavy "
            "armour. Minions, hordes and most standard foes have none."
        ),
    )

    class Meta:
        # The order of the character sheet's protection rows.
        ordering = ("protection_type__ordering", "protection_type__pk")
        verbose_name = _("foe protection")
        verbose_name_plural = _("foe protections")
        constraints = [
            models.UniqueConstraint(
                fields=("foe", "protection_type"),
                name="rules_foeprotection_unique_type",
            ),
            models.CheckConstraint(
                condition=Q(value__gte=1, value__lte=FOE_PROTECTION_MAX_VALUE),
                name="rules_foeprotection_value_range",
            ),
        ]

    def __str__(self):
        # Safe without an active language: the admin's change messages.
        return f"{translated_value(self.protection_type, 'name')} {self.value}"

    def as_dict(self):
        return {
            "type": self.protection_type.name,
            "letter": self.protection_type.letter,
            "value": self.value,
        }
