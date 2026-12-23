"""Equipment a character carries: body modifications, weapons, riot gear, items and money."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character


class CharacterBodyModificationQuerySet(models.QuerySet):
    def head(self):
        return self.filter(socket_location__identifier="head")

    def torso(self):
        return self.filter(socket_location__identifier="torso")

    def right_arm(self):
        return self.filter(socket_location__identifier="right_arm")

    def left_arm(self):
        return self.filter(socket_location__identifier="left_arm")

    def right_leg(self):
        return self.filter(socket_location__identifier="right_leg")

    def left_leg(self):
        return self.filter(socket_location__identifier="left_leg")

    def usable_in_combat(self):
        return self.filter(body_modification__usable_in_combat=True)

    def switched_on(self):
        """Passive rows are always on, activatable ones when switched on
        (``apps.characters.energy.is_switched_on``)."""
        return self.filter(
            models.Q(is_active=True) | models.Q(body_modification__activation="p")
        )


class CharacterBodyModification(models.Model):
    """A body modification built into a character.

    ``is_active`` is the switch of an activatable modification; a passive one
    is always on, whatever it says. Whether a switched-on one has power is
    ``Character.body_modification_power`` (``apps.characters.energy``).
    """

    POWER_PRIORITIES = (
        (1, _("last to go offline")),
        (0, _("normal")),
        (-1, _("first to go offline")),
    )
    # The sidebar's modes (XhrModifyBodyModificationView) per priority.
    POWER_PRIORITY_MODES = {
        "priority_high": 1,
        "priority_normal": 0,
        "priority_low": -1,
    }
    objects = CharacterBodyModificationQuerySet.as_manager()
    character = models.ForeignKey(Character, models.CASCADE)
    body_modification = models.ForeignKey(
        "body_modifications.BodyModification", models.CASCADE
    )
    socket_location = models.ForeignKey(
        "body_modifications.SocketLocation", models.CASCADE
    )
    is_active = models.BooleanField(_("is active"), default=True)
    socket_amount = models.IntegerField(_("socket amount"), default=1)
    charges_used = models.IntegerField(_("charges used"), default=0)
    power_priority = models.SmallIntegerField(
        _("power priority"),
        choices=POWER_PRIORITIES,
        default=0,
        db_default=0,
        help_text=_(
            "Who keeps power in an energy deficit; within one priority the "
            "most recently installed goes offline first."
        ),
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("body_modification__rarity",)

    def __str__(self):
        return self.body_modification.name

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def is_switchable(self):
        """Only activatable modifications are switched on and off."""
        return self.body_modification.activation == "a"

    @property
    def power_priority_options(self):
        """``(mode, label, chosen)`` per priority, for the sidebar's buttons."""
        labels = dict(self.POWER_PRIORITIES)
        return [
            (mode, labels[value], value == self.power_priority)
            for mode, value in self.POWER_PRIORITY_MODES.items()
        ]

    @property
    def power_state(self):
        """``on``, ``off`` or ``offline`` (``apps.characters.energy``)."""
        return self.character.body_modification_power().state(self)

    @property
    def charges_left(self):
        try:
            return self.body_modification.charges - self.charges_used
        except TypeError:
            return None


class CharacterWeaponQuerySet(models.QuerySet):
    def with_weapon(self):
        """Load everything the weapon cards show in a fixed number of queries:
        the weapon with its type and creator, its attack modes, and the
        keywords of the weapon and of its modifications (``modified_keywords``)."""
        return self.select_related(
            "weapon", "weapon__type", "weapon__created_by__profile"
        ).prefetch_related(
            "weapon__attack_modes",
            # The worlds whose wikis the rules link to (``wiki_markup``).
            "weapon__extensions",
            "weapon__weaponkeyword_set__keyword",
            "modifications__weaponmodificationkeyword_set__keyword",
        )


class CharacterWeapon(models.Model):
    objects = CharacterWeaponQuerySet.as_manager()

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    weapon = models.ForeignKey("armory.Weapon", on_delete=models.CASCADE)
    modifications = models.ManyToManyField("armory.WeaponModification")
    condition = models.IntegerField(_("condition"), default=100)
    capacity_used = models.IntegerField(_("capacity used"), default=0)

    class Meta:
        ordering = ("weapon__id",)

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def is_broken(self):
        """At 0 % condition the weapon is broken: it can neither attack nor parry
        until it is repaired (rulebook, "Zustand von Waffen und Rüstung"). Above 0 %
        the condition changes no value."""
        return self.condition <= 0

    def value_for_attack_mode(self, attack_mode):
        # Throwing before hand to hand before shooting; one query for the row.
        skills = self.character.characterskill_set.with_skill()
        if self.weapon.is_throwing_weapon:
            skill = skills.throwing_combat_skill()
        elif self.weapon.is_hand_to_hand_weapon:
            skill = skills.hand_to_hand_combat_skill()
        else:
            skill = skills.ranged_combat_skill()
        return skill.value + attack_mode.dice_bonus + self.damage_potential

    @property
    def roll_info_display(self):
        traits = [
            "{}: {}".format(k["name"], k["value"])
            for k in self.modified_keywords.values()
            if k["show_in_dice_rolls"]
        ]

        for template in self.character.charactertemplate_set.filter(
            template__show_in_attack_dice_rolls=True
        ):
            traits.append(template.template.name)
        if traits:
            return f"({', '.join(traits)})"
        return ""

    @property
    def has_modifications_with_rules(self):
        # From the modifications with_weapon prefetched (no query per weapon).
        return any(
            modification.rules_de is not None or modification.rules_en is not None
            for modification in self.modifications.all()
        )

    @property
    def modified_keywords(self):
        """
        Returns a dict with all keywords, their description and their values for this weapon
        - All keywords from the weapon
        - All keywords from the modifications WeaponModificationKeyword.value
        - If a keyword is modified by a modification, the value is the sum of the base value and the modification value
        - If a keyword is present in the modification, but not in the weapon, it is added to the dict
        """
        weapon_keywords = {
            k.keyword.identifier: {
                "name": k.keyword.name,
                "description": k.keyword.description,
                "value": k.value,
                "is_rare": k.keyword.is_rare,
                "show_in_dice_rolls": k.keyword.show_in_dice_rolls,
                "show_in_summary": k.keyword.show_in_summary,
            }
            for k in self._weapon_keywords()
        }
        for mod in self.modifications.all():
            for k in mod.weaponmodificationkeyword_set.all():
                if k.keyword.identifier in weapon_keywords:
                    weapon_keywords[k.keyword.identifier]["value"] += k.value
                else:
                    weapon_keywords[k.keyword.identifier] = {
                        "name": k.keyword.name,
                        "description": k.keyword.description,
                        "value": k.value,
                        "is_rare": k.keyword.is_rare,
                        "show_in_dice_rolls": k.keyword.show_in_dice_rolls,
                        "show_in_summary": k.keyword.show_in_summary,
                    }
        return weapon_keywords

    def _weapon_keywords(self):
        """The weapon's keywords by descending keyword ordering: from the rows
        ``with_weapon`` prefetched, else in one query."""
        prefetched = getattr(self.weapon, "_prefetched_objects_cache", {})
        if "weaponkeyword_set" in prefetched:
            return sorted(
                prefetched["weaponkeyword_set"],
                key=lambda row: -row.keyword.ordering,
            )
        return self.weapon.weaponkeyword_set.select_related("keyword").order_by(
            "-keyword__ordering"
        )

    @property
    def damage_potential(self):
        return (
            self.modified_keywords["damage_potential"]["value"]
            if "damage_potential" in self.modified_keywords
            else 0
        )

    @property
    def capacity(self):
        return (
            self.modified_keywords["capacity"]["value"]
            if "capacity" in self.modified_keywords
            else 0
        )

    @property
    def capacity_available(self):
        return self.capacity - self.capacity_used


class CharacterRiotGearQuerySet(models.QuerySet):
    def with_gear(self):
        """Load the riot gear, its type and its creator with the row; the
        sheet shows all three."""
        return self.select_related(
            "riot_gear", "riot_gear__type", "riot_gear__created_by__profile"
        ).prefetch_related("riot_gear__extensions")

    def shields(self):
        return self.filter(riot_gear__type__is_shield=True)


class CharacterRiotGear(models.Model):
    objects = CharacterRiotGearQuerySet.as_manager()
    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    riot_gear = models.ForeignKey("armory.RiotGear", on_delete=models.CASCADE)
    condition = models.IntegerField(_("condition"), default=100)
    is_equipped = models.BooleanField(_("is equipped"), default=True)

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def is_broken(self):
        """At 0 % condition the armour or shield is broken: it gives no protection
        and a shield no cover, but it still encumbers and keeps its modifiers
        (rulebook, "Zustand von Waffen und Rüstung"). Above 0 % the condition
        changes no value."""
        return self.condition <= 0

    @property
    def shield_cover(self):
        """The cover the shield gives now: its riot gear's, None when broken."""
        return None if self.is_broken else self.riot_gear.shield_cover

    class Meta:
        ordering = ("riot_gear__id",)


class CharacterRiotGearProtectionUsed(models.Model):
    character_riot_gear = models.ForeignKey(CharacterRiotGear, on_delete=models.CASCADE)
    protection_type = models.ForeignKey(
        "armory.ProtectionType", on_delete=models.CASCADE
    )
    value = models.IntegerField(_("value"), default=0)

    class Meta:
        ordering = ("character_riot_gear__id",)


class CharacterItemQuerySet(models.QuerySet):
    def with_item(self):
        """Load the item, its type and its creator with the row; the sheet
        shows all three."""
        return self.select_related("item", "item__type", "item__created_by__profile")

    def usable_in_combat(self):
        return self.with_item().filter(item__usable_in_combat=True)

    def without_containers(self):
        return self.with_item().filter(item__is_container=False)

    def containers(self):
        return self.with_item().filter(item__is_container=True)

    def not_in_container(self):
        return self.filter(in_container__isnull=True)


class CharacterItem(models.Model):
    objects = CharacterItemQuerySet.as_manager()

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    quantity = models.IntegerField(_("Quantity"), default=1)
    charges_used = models.IntegerField(_("Charges used"), default=0)
    item = models.ForeignKey("armory.Item", on_delete=models.CASCADE)
    in_container = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True
    )
    ordering = models.IntegerField(_("Ordering"), default=1)

    class Meta:
        ordering = ("ordering",)

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def charges_available(self):
        if self.item.charges is not None:
            return self.item.charges - self.charges_used
        return None

    @property
    def other_containers(self):
        return self.character.characteritem_set.containers().exclude(
            id=self.in_container_id
        )


class CharacterCurrency(models.Model):
    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    currency_map_unit = models.ForeignKey(
        "armory.CurrencyMapUnit", on_delete=models.CASCADE
    )
    quantity = models.IntegerField(_("quantity"), default=0)
