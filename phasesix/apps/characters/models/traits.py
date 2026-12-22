"""Attributes, skills, languages, quirks, status effects and templates of a character."""

from django.db import models
from django.utils.translation import get_language, gettext
from django.utils.translation import gettext_lazy as _

from apps.characters.breakdown import (
    BASE,
    MANUAL,
    Breakdown,
    BreakdownEntry,
    attribute_term,
)
from apps.characters.models.character import Character
from apps.rules.models import extension_q


class CharacterSkillQuerySet(models.QuerySet):
    def for_extensions(self, extension_rm):
        return self.filter(extension_q(extension_rm, "skill__"))

    def mind_skills(self):
        return (
            self.with_skill()
            .filter(skill__kind="m")
            .order_by(f"skill__name_{get_language()}")
        )

    def practical_skills(self):
        return (
            self.with_skill()
            .filter(skill__kind="p")
            .order_by(f"skill__name_{get_language()}")
        )

    def with_skill(self):
        """The skill and its reference attribute with the row: the sheet tab
        shows both for every skill."""
        return self.select_related("skill__reference_attribute_1")

    def ranged_combat_skill(self):
        return self.get(skill__name_en="Shooting")

    def hand_to_hand_combat_skill(self):
        return self.get(skill__name_en="Hand to Hand Combat")

    def throwing_combat_skill(self):
        return self.get(skill__name_en="Throwing")

    def evasion_skill(self):
        return self.get(skill__name_en="Acrobatics")

    def spell_casting_skill(self):
        return self.get(skill__name_en="Spell Casting")


class CharacterLanguage(models.Model):
    character = models.ForeignKey(Character, models.CASCADE)
    language = models.ForeignKey("worlds.Language", on_delete=models.CASCADE)
    modifier = models.IntegerField(_("Modifier"), default=0)


class CharacterQuirk(models.Model):
    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    quirk = models.ForeignKey("horror.Quirk", on_delete=models.CASCADE)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("quirk__id",)
        unique_together = ("character", "quirk")

    def __str__(self):
        return f"{self.character} - {self.quirk}"

    def may_edit(self, user):
        return self.character.may_edit(user)


class CharacterAttributeQuerySet(models.QuerySet):
    def physis_attributes(self):
        return (
            self.filter(attribute__kind="phy")
            .order_by(f"attribute__name_{get_language()}")
            .prefetch_related("attribute")
        )

    def persona_attributes(self):
        return (
            self.filter(attribute__kind="per")
            .order_by(f"attribute__name_{get_language()}")
            .prefetch_related("attribute")
        )


class CharacterAttribute(models.Model):
    objects = CharacterAttributeQuerySet.as_manager()
    character = models.ForeignKey(Character, models.CASCADE)
    attribute = models.ForeignKey("rules.Attribute", on_delete=models.CASCADE)
    modifier = models.IntegerField(_("Modifier"), default=0)

    class Meta:
        ordering = ("attribute__name_de",)

    def __str__(self):
        return f"{self.attribute.name} {self.value}"

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def base_value(self):
        """1 plus the attribute's modifiers (see ``Character.modifier_ledger``)."""
        return 1 + self.character.modifier_ledger().attribute_total(self.attribute_id)

    @property
    def strain_penalty(self):
        """Endurance drops by the biostrain tier (``Character.bio_strain_tier``)."""
        if self.attribute.identifier != "endurance":
            return 0
        return -self.character.bio_strain_tier

    @property
    def value(self):
        return self.base_value + self.modifier + self.strain_penalty

    def breakdown(self):
        """The base 1, the modifiers, the manual adjustment on the sheet and, for
        Endurance, the biostrain."""
        entries = [
            BreakdownEntry(BASE, gettext("Base value"), 1),
            *self.character.modifier_ledger().attribute_entries(self.attribute_id),
            BreakdownEntry(MANUAL, gettext("Manual adjustment"), self.modifier),
        ]
        if self.attribute.identifier == "endurance":
            entries.append(self.character.bio_strain_endurance_entry())
        return Breakdown.from_entries(entries)


class CharacterSkill(models.Model):
    objects = CharacterSkillQuerySet.as_manager()

    character = models.ForeignKey(Character, models.CASCADE)
    skill = models.ForeignKey("rules.Skill", models.CASCADE)

    class Meta:
        ordering = ("skill__name_de",)

    def __str__(self):
        return f"{self.skill.name} {self.value}"

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def base_value(self):
        """The skill's modifiers (see ``Character.modifier_ledger``)."""
        return self.base_values(self.character)[self.skill_id]

    @staticmethod
    def base_values(character):
        """``base_value`` of every skill of ``character`` by skill id; a skill
        without modifiers gives 0."""
        return character.modifier_ledger().skill_totals()

    def reference_attribute(self):
        """The character's row of the skill's (first) reference attribute."""
        return self.character.attribute_row(
            attribute_id=self.skill.reference_attribute_1_id
        )

    @property
    def modifier(self):
        return self.reference_attribute().value

    @property
    def value(self):
        return self.base_value + self.modifier

    def breakdown(self):
        """The skill's modifiers plus its reference attribute's value."""
        return Breakdown.from_entries(
            [
                *self.character.modifier_ledger().skill_entries(self.skill_id),
                attribute_term(self.reference_attribute()),
            ]
        )


class CharacterStatusEffect(models.Model):
    character = models.ForeignKey(Character, models.CASCADE)
    status_effect = models.ForeignKey("rules.StatusEffect", models.CASCADE)
    base_value = models.IntegerField(_("base value"), default=0)

    class Meta:
        ordering = ("status_effect__ordering",)

    def __str__(self):
        return self.status_effect.name

    @property
    def value(self):
        return self.base_value


class CharacterTemplate(models.Model):
    character = models.ForeignKey(Character, models.CASCADE)
    template = models.ForeignKey("rules.Template", models.CASCADE)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("template__category__sort_order",)

    def __str__(self):
        return self.template.name

    @property
    def is_variant(self):
        """Whether this is the character's variant, which it can't lose
        (``Character.check_template_removable``)."""
        return self.template.variant_of_id == self.character.lineage_id

    def may_edit(self, user):
        return self.character.may_edit(user)
