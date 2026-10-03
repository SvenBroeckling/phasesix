"""Attributes, skills, languages, quirks, status effects and templates of a character."""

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

    def granted(self, character):
        """Skills granted by a skill modifier of one of the character's templates."""
        return self.filter(
            skill__in=TemplateModifier.objects.for_character(character)
            .filter(skill__isnull=False)
            .values("skill")
        )

    def mind_skills(self):
        return self.filter(skill__kind="m").order_by(f"skill__name_{get_language()}")

    def practical_skills(self):
        return self.filter(skill__kind="p").order_by(f"skill__name_{get_language()}")

    def ranged_combat_skill(self):
        return self.get(skill__identifier="shooting")

    def hand_to_hand_combat_skill(self):
        return self.get(skill__identifier="hand_to_hand_combat")

    def throwing_combat_skill(self):
        return self.get(skill__identifier="throwing")

    def evasion_skill(self):
        return self.get(skill__identifier="acrobatics")

    def spell_casting_skill(self):
        return self.get(skill__identifier="spell_casting")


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
        s = TemplateModifier.objects.for_character(self.character).skill_modifier_sum(
            self.skill
        )
        r = RiotGearModifier.objects.for_character(self.character).skill_modifier_sum(
            self.skill
        )
        q = QuirkModifier.objects.for_character(self.character).skill_modifier_sum(
            self.skill
        )
        b = BodyModificationModifier.objects.for_character(
            self.character
        ).skill_modifier_sum(self.skill)
        return s + r + q + b

    @property
    def modifier(self):
        return self.character.characterattribute_set.get(
            attribute=self.skill.reference_attribute_1
        ).value

    @property
    def value(self):
        return self.base_value

    @property
    def legacy_value(self):
        # Stopgap: attack and spell dice still add the reference attribute until
        # the derived calculations get their own rule.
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
