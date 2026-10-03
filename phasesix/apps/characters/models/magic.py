"""Spells a character knows."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character
from apps.characters.models.traits import CharacterAttribute, CharacterSkill


class CharacterSpell(models.Model):
    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    spell = models.ForeignKey("magic.BaseSpell", on_delete=models.CASCADE)
    custom_name = models.CharField(
        _("custom name"), max_length=30, null=True, blank=True
    )

    class Meta:
        ordering = ("spell__id",)

    def __str__(self):
        return self.spell.name

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def dice_value(self):
        attribute = self.spell_type.reference_attribute
        try:
            da = self.character.characterattribute_set.get(attribute=attribute).value
        except CharacterAttribute.DoesNotExist:
            da = 0

        try:
            sc = self.character.characterskill_set.spell_casting_skill().legacy_value
        except CharacterSkill.DoesNotExist:
            sc = 0

        return da + sc

    def modifier_attribute_modification(self, attribute_name):
        mod = 0
        for t in self.characterspelltemplate_set.all():
            for m in t.spell_template.spelltemplatemodifier_set.filter(
                attribute=attribute_name
            ):
                mod += m.attribute_modifier
        return mod

    @property
    def name(self):
        return self.custom_name if self.custom_name else self.spell.name

    @property
    def spell_type(self):
        for t in self.characterspelltemplate_set.all():
            for m in t.spell_template.spelltemplatemodifier_set.filter(
                type_change__isnull=False
            ):
                return m.type_change
        return self.spell.type

    @property
    def variant(self):
        for t in self.characterspelltemplate_set.all():
            for m in t.spell_template.spelltemplatemodifier_set.filter(
                variant_change__isnull=False
            ):
                return m.variant_change
        return self.spell.variant

    @property
    def power(self):
        return 1 + self.modifier_attribute_modification("power")

    @property
    def needs_concentration(self):
        return self.spell.needs_concentration

    @property
    def duration(self):
        return self.spell.duration

    @property
    def duration_unit(self):
        return self.spell.duration_unit

    @property
    def get_duration_unit_display(self):
        return self.spell.get_duration_unit_display()

    @property
    def range(self):
        return self.spell.range + self.modifier_attribute_modification("range")

    @property
    def shape(self):
        for t in self.characterspelltemplate_set.all():
            for m in t.spell_template.spelltemplatemodifier_set.filter(
                shape_change__isnull=False
            ):
                return m.shape_change
        return self.spell.shape

    @property
    def actions(self):
        return self.spell.actions + self.modifier_attribute_modification("actions")

    @property
    def is_ritual(self):
        return self.spell.is_ritual

    @property
    def arcana_cost(self):
        return self.spell.arcana_cost + self.modifier_attribute_modification(
            "arcana_cost"
        )

    @property
    def spell_point_cost(self):
        from django.db.models import Sum, Value
        from django.db.models.functions import Coalesce

        # Prefetch template costs in a single query
        template_value = self.characterspelltemplate_set.aggregate(
            total=Coalesce(Sum("spell_template__spell_point_cost"), Value(0))
        )["total"]

        return template_value + self.spell.spell_point_cost


class CharacterSpellTemplate(models.Model):
    character_spell = models.ForeignKey(CharacterSpell, on_delete=models.CASCADE)
    spell_template = models.ForeignKey("magic.SpellTemplate", on_delete=models.CASCADE)

    def __str__(self):
        return self.spell_template.name
