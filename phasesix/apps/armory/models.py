from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from transmeta import TransMeta

from apps.armory.choices import (
    COLOR_CLASS_CHOICES,
    CURRENCY_FA_ICON_CLASS_CHOICES,
    PROTECTION_FA_ICON_CLASS_CHOICES,
)
from apps.armory.mixins import SearchableCardListMixin
from apps.homebrew.models import (
    HomebrewModel,
    HomebrewQuerySet,
    exclude_homebrew,
)
from apps.rules.models import (
    ExtensionSelectQuerySet,
    ModifierBase,
    extension_q,
    modifiers_for_qs,
)
from phasesix.models import MaterialDetailMixin, ModelWithImage, PhaseSixModel
from phasesix.utils import strip_newlines

RARITY_CHOICES = (
    ("c", _("Common")),
    ("u", _("Uncommon")),
    ("r", _("Rare")),
    ("1", _("Unique")),
    ("l", _("Legendary")),
)

#: Help of the field ``rules`` of weapons, riot gear and items.
RULES_HELP_TEXT = _(
    "What it does in the rules, apart from its values. Leave blank if there is nothing."
)


class ItemTypeQuerySet(models.QuerySet):
    def for_extensions(self, extension_rm):
        return self.filter(extension_q(extension_rm, "item__")).distinct()


class ItemType(SearchableCardListMixin, PhaseSixModel, metaclass=TransMeta):
    objects = ItemTypeQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True, null=True)
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        ordering = ("-ordering",)
        translate = ("name", "description")
        verbose_name = _("item type")
        verbose_name_plural = _("item types")

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        if extension_qs is not None:
            return self.item_set.for_extensions(extension_qs).distinct()
        return self.item_set.distinct()

    def as_dict(self, extension_qs=None):
        return {
            "name": self.name,
            "description": self.description,
            "objects": [
                obj.as_dict()
                for obj in exclude_homebrew(
                    self.child_item_qs(extension_qs=extension_qs)
                )
                .select_related("type", "attribute", "skill", "knowledge__skill")
                .prefetch_related("extensions", "brewing_effects")
            ],
        }


class ItemQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class ItemBrewingEffect(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=256)

    class Meta:
        translate = ("name",)
        verbose_name = _("item brewing effect")
        verbose_name_plural = _("item brewing effects")

    def __str__(self):
        return self.name


class Item(
    MaterialDetailMixin,
    HomebrewModel,
    ModelWithImage,
    PhaseSixModel,
    metaclass=TransMeta,
):
    objects = ItemQuerySet.as_manager()
    image_upload_to = "item_images/"
    detail_url_name = "armory:item_detail"

    name = models.CharField(_("name"), max_length=256)
    description = models.TextField(_("description"), blank=True, null=True)
    rules = models.TextField(
        _("rules"), help_text=RULES_HELP_TEXT, blank=True, null=True
    )

    type = models.ForeignKey(ItemType, verbose_name=_("type"), on_delete=models.CASCADE)
    is_container = models.BooleanField(_("is container"), default=False)

    weight = models.DecimalField(_("weight"), decimal_places=2, max_digits=6)
    price = models.DecimalField(_("price"), decimal_places=2, max_digits=6)
    rarity = models.CharField(
        _("rarity"), max_length=1, default="c", choices=RARITY_CHOICES
    )
    concealment = models.IntegerField(_("concealment"), default=0)
    extensions = models.ManyToManyField("rules.Extension")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    brewing_effects = models.ManyToManyField(
        ItemBrewingEffect, verbose_name=_("brewing effects"), blank=True
    )

    charges = models.IntegerField(_("charges"), null=True, blank=True)

    usable_in_combat = models.BooleanField(_("usable in combat"), default=False)
    attribute = models.ForeignKey(
        "rules.Attribute",
        verbose_name=_("attribute for usage"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    skill = models.ForeignKey(
        "rules.Skill",
        verbose_name=_("skill for usage"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    knowledge = models.ForeignKey(
        "rules.Knowledge",
        verbose_name=_("knowledge for usage"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    dice_roll_string = models.CharField(
        _("dice role string"),
        blank=True,
        null=True,
        max_length=10,
        help_text=_("Shows a roll button at the item if not empty."),
    )

    class Meta:
        translate = ("name", "description", "rules")
        verbose_name = _("item")
        verbose_name_plural = _("items")

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "name": self.name,
            "description": self.description,
            "rules": self.rules,
            "type": self.type.name,
            "is_container": self.is_container,
            "weight": self.weight,
            "price": int(self.price),
            "rarity": self.get_rarity_display(),
            "concealment": self.concealment,
            "charges": self.charges,
            "usable_in_combat": self.usable_in_combat,
            "attribute": self.attribute.name if self.attribute else None,
            "skill": self.skill.name if self.skill else None,
            "knowledge": self.knowledge.name if self.knowledge else None,
            "dice_roll_string": self.dice_roll_string,
            # Keys the rulebook prints since RB7; the ones above stay as they are.
            "rarity_code": self.rarity,
            # The skill the item's knowledge is rolled with ("Hacken (Mechanik)").
            "knowledge_skill": (
                self.knowledge.skill.name
                if self.knowledge and self.knowledge.skill
                else None
            ),
            # What an ingredient brings to a brew, by name.
            "brewing_effects": sorted(
                str(effect.name) for effect in self.brewing_effects.all()
            ),
        }


class WeaponTypeQuerySet(models.QuerySet):
    def for_extensions(self, extension_rm):
        return self.filter(extension_q(extension_rm, "weapon__")).distinct()


class WeaponType(SearchableCardListMixin, PhaseSixModel, metaclass=TransMeta):
    objects = WeaponTypeQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True, null=True)
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        ordering = ("-ordering",)
        translate = ("name", "description")
        verbose_name = _("weapon type")
        verbose_name_plural = _("weapon types")

    def __str__(self):
        return self.name

    def get_first_image(self):
        return self.weapon_set.earliest("id").image

    def child_item_qs(self, extension_qs=None):
        if extension_qs is not None:
            return self.weapon_set.for_extensions(extension_qs).distinct()
        return self.weapon_set.distinct()

    def as_dict(self, extension_qs=None):
        return {
            "name": self.name,
            "description": self.description,
            "objects": [
                obj.as_dict()
                for obj in exclude_homebrew(
                    self.child_item_qs(extension_qs=extension_qs)
                )
            ],
        }


RANGE_CHOICES = (
    ("-", _("hand to hand 1m")),
    ("+", _("hand to hand 2m")),
    ("s", _("short")),
    ("m", _("mid")),
    ("l", _("long")),
    ("e", _("extreme")),
)


class AttackMode(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)
    dice_bonus = models.IntegerField(_("dice bonus"), default=1)
    capacity_consumed = models.IntegerField(_("capacity consumed"), default=1)
    can_crit = models.BooleanField(
        _("can crit"),
        default=True,
        db_default=True,
        help_text=_(
            "Attacks in this mode can score critical hits. Off for burst fire "
            "(Feuerstoß): its rolls count no crits."
        ),
    )

    class Meta:
        translate = ("name",)
        verbose_name = _("attack mode")
        verbose_name_plural = _("attack modes")

    def __str__(self):
        return self.name


class WeaponQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class Weapon(
    MaterialDetailMixin,
    HomebrewModel,
    ModelWithImage,
    PhaseSixModel,
    metaclass=TransMeta,
):
    objects = WeaponQuerySet.as_manager()
    image_upload_to = "weapon_images/"
    detail_url_name = "armory:weapon_detail"

    extensions = models.ManyToManyField("rules.Extension")
    is_hand_to_hand_weapon = models.BooleanField(
        _("is hand to hand weapon"), default=False
    )
    is_throwing_weapon = models.BooleanField(_("is throwing weapon"), default=False)

    name = models.CharField(_("name"), max_length=256)
    description = models.TextField(_("description"), blank=True, null=True)
    rules = models.TextField(
        _("rules"), help_text=RULES_HELP_TEXT, blank=True, null=True
    )

    attack_modes = models.ManyToManyField(AttackMode, verbose_name=_("attack modes"))

    type = models.ForeignKey(
        WeaponType, verbose_name=_("type"), on_delete=models.CASCADE
    )

    weight = models.DecimalField(_("weight"), decimal_places=2, max_digits=6)
    price = models.DecimalField(_("price"), decimal_places=2, max_digits=8)
    rarity = models.CharField(
        _("rarity"), max_length=1, default="c", choices=RARITY_CHOICES
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        translate = ("name", "description", "rules")
        verbose_name = _("weapon")
        verbose_name_plural = _("weapons")

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "is_hand_to_hand_weapon": self.is_hand_to_hand_weapon,
            "is_throwing_weapon": self.is_throwing_weapon,
            "name": self.name,
            "description": self.description,
            "rules": self.rules,
            "attack_modes": [a.name for a in self.attack_modes.all()],
            # The modes with their rules (RB4): name, extra dice, capacity, crits.
            "attack_mode_details": [
                {
                    "name": a.name,
                    "dice_bonus": a.dice_bonus,
                    "capacity_consumed": a.capacity_consumed,
                    "can_crit": a.can_crit,
                }
                for a in self.attack_modes.all()
            ],
            "type": self.type.name if self.type else None,
            "weight": self.weight,
            "price": int(self.price),
            "keywords": [kw.as_dict() for kw in self.weaponkeyword_set.all()],
            # As Item's: the label; the code beside it.
            "rarity": self.get_rarity_display(),
            "rarity_code": self.rarity,
        }


class Keyword(models.Model, metaclass=TransMeta):
    identifier = models.CharField(_("identifier"), max_length=40, unique=True)
    name = models.CharField(_("name"), max_length=256)
    description = models.TextField(_("description"), blank=True, null=True)
    is_rare = models.BooleanField(_("is rare"), default=False)
    is_evergreen = models.BooleanField(
        _("is evergreen"),
        default=False,
        help_text=_("Evergreen keywords are the base of the combat mechanics."),
    )
    show_in_dice_rolls = models.BooleanField(_("show in dice rolls"), default=False)
    show_in_summary = models.BooleanField(_("show in summary"), default=False)
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        translate = ("name", "description")
        verbose_name = _("keyword")
        verbose_name_plural = _("keywords")
        ordering = ("-ordering",)

    def __str__(self):
        return self.name


class WeaponKeyword(models.Model):
    weapon = models.ForeignKey("armory.Weapon", on_delete=models.CASCADE)
    keyword = models.ForeignKey("armory.Keyword", on_delete=models.CASCADE)
    value = models.IntegerField(_("value"), default=1)

    class Meta:
        ordering = ("-keyword__ordering", "pk")
        verbose_name = _("weapon keyword")
        verbose_name_plural = _("weapon keywords")

    def __str__(self):
        return self.keyword.name

    def as_dict(self):
        return {
            "name": self.keyword.name,
            "description": strip_newlines(self.keyword.description),
            "value": self.value,
        }


class WeaponModificationTypeQuerySet(models.QuerySet):
    def for_extensions(self, extension_rm):
        return self.filter(extension_q(extension_rm, "weaponmodification__")).distinct()


class WeaponModificationType(models.Model, metaclass=TransMeta):
    objects = WeaponModificationTypeQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=20)
    description = models.TextField(_("description"), blank=True, null=True)
    unique_equip = models.BooleanField(
        _("unique equip"),
        default=False,
        help_text=_(
            "A weapon may only have one modification of this type (i.E. sights)"
        ),
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("weapon modification type")
        verbose_name_plural = _("weapon modification types")

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        if extension_qs is not None:
            return self.weaponmodification_set.for_extensions(extension_qs).distinct()
        return self.weaponmodification_set.distinct()

    def as_dict(self, extension_qs=None):
        return {
            "name": self.name,
            "description": self.description,
            "unique_equip": self.unique_equip,
            "objects": [
                obj.as_dict()
                for obj in exclude_homebrew(
                    self.child_item_qs(extension_qs=extension_qs)
                )
            ],
        }


class WeaponModification(PhaseSixModel, metaclass=TransMeta):
    objects = ExtensionSelectQuerySet.as_manager()
    #: There are no homebrew weapon modifications, all of them are canon.
    is_homebrew = False

    extensions = models.ManyToManyField("rules.Extension")
    available_for_weapon_types = models.ManyToManyField(WeaponType)
    name = models.CharField(_("name"), max_length=40)
    description = models.TextField(_("description"), blank=True, null=True)
    rules = models.TextField(
        _("rules"),
        help_text=_(
            "Rules for this weapon modification. May be blank if only attribute changes apply."
        ),
        blank=True,
        null=True,
    )
    type = models.ForeignKey(WeaponModificationType, on_delete=models.CASCADE)
    price = models.DecimalField(_("price"), decimal_places=2, max_digits=6)

    class Meta:
        translate = ("name", "description", "rules")
        verbose_name = _("weapon modification")
        verbose_name_plural = _("weapon modifications")

    def __str__(self):
        return self.name

    def extension_string(self):
        return ", ".join([e.identifier for e in self.extensions.all()])

    def as_dict(self, extension_qs=None):
        return {
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "available_for_weapon_types": [
                wt.name for wt in self.available_for_weapon_types.all()
            ],
            "name": self.name,
            "description": self.description,
            "rules": self.rules,
            "type": self.type.name,
            "price": int(self.price),
            "keywords": [
                kw.as_dict() for kw in self.weaponmodificationkeyword_set.all()
            ],
        }


class WeaponModificationKeyword(models.Model):
    weapon_modification = models.ForeignKey(
        WeaponModification, on_delete=models.CASCADE
    )
    keyword = models.ForeignKey("armory.Keyword", on_delete=models.CASCADE)
    value = models.IntegerField(_("value"), default=0)

    def as_dict(self):
        return {
            "name": self.keyword.name,
            "value": (
                f"+{self.value}" if self.value and self.value > 0 else f"{self.value}"
            ),
        }


class ProtectionType(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=256)
    description = models.TextField(_("description"), blank=True, null=True)
    ordering = models.IntegerField(_("ordering"), default=10)
    color_class = models.CharField(
        max_length=30, default="text-primary", choices=COLOR_CLASS_CHOICES
    )
    letter = models.CharField(_("letter"), max_length=1, blank=True, null=True)
    icon_class = models.CharField(
        _("FA Icon Class"),
        choices=PROTECTION_FA_ICON_CLASS_CHOICES,
        max_length=50,
        default="fas fa-shield-alt",
    )

    class Meta:
        translate = ("name", "description", "letter")
        verbose_name = _("protection type")
        verbose_name_plural = _("protection types")
        ordering = ("-ordering",)

    def __str__(self):
        return self.name


class RiotGearTypeQuerySet(HomebrewQuerySet):
    def for_extensions(self, extension_qs):
        return self.filter(extension_q(extension_qs, "riotgear__")).distinct()


class RiotGearType(SearchableCardListMixin, models.Model, metaclass=TransMeta):
    objects = RiotGearTypeQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=256)
    is_shield = models.BooleanField(_("is shield"), default=False)
    description = models.TextField(_("description"), blank=True, null=True)
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        ordering = ("-ordering",)
        translate = "name", "description"

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        if extension_qs is not None:
            return self.riotgear_set.for_extensions(extension_qs).distinct()
        return self.riotgear_set.distinct()

    def as_dict(self, extension_qs=None):
        return {
            "name": self.name,
            "description": self.description,
            "protection_footnote": ", ".join(
                [f"{p.letter} - {p.name}" for p in ProtectionType.objects.all()]
            ),
            "objects": [
                obj.as_dict()
                for obj in exclude_homebrew(
                    self.child_item_qs(extension_qs=extension_qs)
                )
            ],
        }


class RiotGearQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class RiotGear(
    MaterialDetailMixin,
    HomebrewModel,
    ModelWithImage,
    PhaseSixModel,
    metaclass=TransMeta,
):
    objects = RiotGearQuerySet.as_manager()
    image_upload_to = "riot_gear_images/"
    detail_url_name = "armory:riot_gear_detail"

    extensions = models.ManyToManyField("rules.Extension")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    name = models.CharField(_("name"), max_length=256)
    description = models.TextField(_("description"), blank=True, null=True)
    rules = models.TextField(
        _("rules"), help_text=RULES_HELP_TEXT, blank=True, null=True
    )

    type = models.ForeignKey(
        RiotGearType, verbose_name=_("type"), on_delete=models.CASCADE
    )

    shield_cover = models.IntegerField(_("shield cover"), default=0)
    encumbrance = models.IntegerField(_("encumbrance"), default=1)

    concealment = models.IntegerField(_("concealment"), default=0)
    weight = models.DecimalField(_("weight"), decimal_places=2, max_digits=6)
    price = models.DecimalField(_("price"), decimal_places=2, max_digits=8)

    class Meta:
        translate = ("name", "description", "rules")
        verbose_name = _("riot gear")
        verbose_name_plural = _("riot gear")

    def __str__(self):
        return self.name

    def get_protection(self):
        """The protections by protection type order (then id).

        A prefetched ``riotgearprotection_set`` is sorted here, whatever order
        it was fetched in; prefetch its ``protection_type`` along with it.
        """
        if "riotgearprotection_set" in getattr(self, "_prefetched_objects_cache", {}):
            return sorted(
                self.riotgearprotection_set.all(),
                key=lambda protection: (
                    protection.protection_type.ordering,
                    protection.pk,
                ),
            )
        return self.riotgearprotection_set.order_by("protection_type__ordering", "pk")

    def as_dict(self):
        return {
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "name": self.name,
            "description": self.description,
            "rules": self.rules,
            "type": self.type.name,
            "shield_cover": self.shield_cover,
            "encumbrance": self.encumbrance,
            "concealment": self.concealment,
            "weight": self.weight,
            "price": int(self.price),
            "protections": [
                {
                    "type": p.protection_type.name,
                    "letter": p.protection_type.letter,
                    "value": p.value,
                }
                for p in self.riotgearprotection_set.all()
            ],
            "modifiers": modifiers_for_qs(self.riotgearmodifier_set.all()),
        }


class RiotGearModifier(ModifierBase):
    riot_gear = models.ForeignKey(
        RiotGear, verbose_name=_("riot_gear"), on_delete=models.CASCADE
    )


class RiotGearProtection(models.Model):
    riot_gear = models.ForeignKey(RiotGear, on_delete=models.CASCADE)
    protection_type = models.ForeignKey(ProtectionType, on_delete=models.CASCADE)
    value = models.IntegerField(_("value"), default=1)

    class Meta:
        verbose_name = _("riot gear protection")
        verbose_name_plural = _("riot gear protections")

    def __str__(self):
        return self.protection_type.name


class CurrencyMap(models.Model):
    name = models.CharField(_("name"), max_length=20)

    def __str__(self):
        return self.name


class CurrencyMapUnit(models.Model, metaclass=TransMeta):
    currency_map = models.ForeignKey(CurrencyMap, on_delete=models.CASCADE)
    name = models.CharField(_("name"), max_length=20)

    value = models.DecimalField(
        _("value"),
        max_digits=6,
        decimal_places=2,
        default=1,
        help_text=_("Value in relation to the common unit."),
    )

    color_class = models.CharField(
        max_length=30, default="text-warning", choices=COLOR_CLASS_CHOICES
    )
    fa_icon_class = models.CharField(
        _("FA Icon Class"),
        choices=CURRENCY_FA_ICON_CLASS_CHOICES,
        max_length=30,
        default="fas fa-coins",
    )
    is_common = models.BooleanField(
        _("is common"),
        help_text=_("Is this the common unit people pay with?"),
        default=False,
    )
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        translate = ("name",)
        get_latest_by = ("id",)
        ordering = ("-ordering",)

    def __str__(self):
        return self.name
