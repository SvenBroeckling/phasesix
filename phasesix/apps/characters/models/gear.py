"""Equipment a character carries: body modifications, weapons, riot gear, items and money."""

from django.db import models
from django.db.models import Q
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


class CharacterBodyModification(models.Model):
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
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("body_modification__rarity",)

    def __str__(self):
        return self.body_modification.name

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def charges_left(self):
        try:
            return self.body_modification.charges - self.charges_used
        except TypeError:
            return None


class CharacterWeaponQuerySet(models.QuerySet):
    def with_weapon(self):
        """Load everything the weapon cards show in a fixed number of queries."""
        return self.select_related("weapon", "weapon__type").prefetch_related(
            "modifications", "weapon__attack_modes"
        )


class CharacterWeapon(models.Model):
    objects = CharacterWeaponQuerySet.as_manager()

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    weapon = models.ForeignKey("armory.Weapon", on_delete=models.CASCADE)
    modifications = models.ManyToManyField("armory.WeaponModification")
    condition = models.IntegerField(default=100)
    capacity_used = models.IntegerField(_("capacity used"), default=0)

    class Meta:
        ordering = ("weapon__id",)

    def may_edit(self, user):
        return self.character.may_edit(user)

    def value_for_attack_mode(self, attack_mode):
        skill = self.character.characterskill_set.ranged_combat_skill()
        if self.weapon.is_hand_to_hand_weapon:
            skill = self.character.characterskill_set.hand_to_hand_combat_skill()
        if self.weapon.is_throwing_weapon:
            skill = self.character.characterskill_set.throwing_combat_skill()
        return skill.legacy_value + attack_mode.dice_bonus + self.damage_potential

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
        return self.modifications.filter(
            Q(rules_de__isnull=False) | Q(rules_en__isnull=False)
        ).exists()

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
            for k in self.weapon.weaponkeyword_set.order_by("-keyword__ordering")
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
        """Load the riot gear and its type with the row; the sheet shows both."""
        return self.select_related("riot_gear", "riot_gear__type")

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
        """Load the item and its type with the row; the sheet shows both."""
        return self.select_related("item", "item__type")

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
