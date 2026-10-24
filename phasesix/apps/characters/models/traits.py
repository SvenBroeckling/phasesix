"""Attributes, skills, languages, quirks, status effects and templates of a character."""

from collections import Counter

from django.db import models
from django.db.models import Sum
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.armory.models import RiotGearModifier
from apps.body_modifications.models import BodyModificationModifier
from apps.characters.models.character import Character
from apps.horror.models import QuirkModifier
from apps.rules.models import TemplateModifier, extension_q


class CharacterSkillQuerySet(models.QuerySet):
    def for_extensions(self, extension_rm):
        return self.filter(extension_q(extension_rm, "skill__"))

    def mind_skills(self):
        return self.filter(skill__kind="m").order_by(f"skill__name_{get_language()}")

    def practical_skills(self):
        return self.filter(skill__kind="p").order_by(f"skill__name_{get_language()}")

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
        if not hasattr(self.character, "_attribute_modifiers_cache"):
            self._load_attribute_modifiers()

        attribute_id = self.attribute.identifier
        return 1 + self.character._attribute_modifiers_cache.get(attribute_id, 0)

    def _load_attribute_modifiers(self):
        """Load all attribute modifiers at once to prevent N+1 queries"""
        character = self.character
        if not hasattr(character, "_attribute_modifiers_cache"):
            template_modifiers = (
                TemplateModifier.objects.for_character(character)
                .values("attribute__identifier")
                .annotate(total=Sum("attribute_modifier"))
            )
            riotgear_modifiers = (
                RiotGearModifier.objects.for_character(character)
                .values("attribute__identifier")
                .annotate(total=Sum("attribute_modifier"))
            )
            quirk_modifiers = (
                QuirkModifier.objects.for_character(character)
                .values("attribute__identifier")
                .annotate(total=Sum("attribute_modifier"))
            )
            body_modifiers = (
                BodyModificationModifier.objects.for_character(character)
                .values("attribute__identifier")
                .annotate(total=Sum("attribute_modifier"))
            )

            character._attribute_modifiers_cache = {}

            for modifier_list in [
                template_modifiers,
                riotgear_modifiers,
                quirk_modifiers,
                body_modifiers,
            ]:
                for item in modifier_list:
                    attribute_id = item["attribute__identifier"]
                    if attribute_id is not None:  # Skip None values
                        value = item["total"] or 0
                        if attribute_id not in character._attribute_modifiers_cache:
                            character._attribute_modifiers_cache[attribute_id] = 0
                        character._attribute_modifiers_cache[attribute_id] += value

    @property
    def value(self):
        return self.base_value + self.modifier


# What modifies a skill's base value: templates, riot gear, quirks and body mods.
SKILL_MODIFIER_MODELS = (
    TemplateModifier,
    RiotGearModifier,
    QuirkModifier,
    BodyModificationModifier,
)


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
        return sum(
            model.objects.for_character(self.character).skill_modifier_sum(self.skill)
            for model in SKILL_MODIFIER_MODELS
        )

    @staticmethod
    def base_values(character):
        """``base_value`` of every skill of ``character`` by skill id, with one
        query per modifier model instead of one per skill and model."""
        totals = Counter()
        for model in SKILL_MODIFIER_MODELS:
            rows = (
                model.objects.for_character(character)
                .filter(skill__isnull=False)
                .values("skill")
                .annotate(total=Sum("skill_modifier"))
                .order_by()
            )
            for row in rows:
                totals[row["skill"]] += row["total"] or 0
        return totals

    @property
    def modifier(self):
        return self.character.characterattribute_set.get(
            attribute=self.skill.reference_attribute_1
        ).value

    @property
    def value(self):
        return self.base_value + self.modifier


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

    def may_edit(self, user):
        return self.character.may_edit(user)
