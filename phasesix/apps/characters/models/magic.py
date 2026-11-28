"""Spells a character knows."""

from dataclasses import dataclass

from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character
from apps.characters.models.traits import CharacterAttribute

# The spell template modifiers that set one of the spell's kinds (affinity, school, shape).
# A spell has one of each: a new template that sets a kind replaces the ones setting it before.
REPLACING_KINDS = ("variant_change", "type_change", "shape_change")


@dataclass(frozen=True)
class SpellValues:
    power: int
    range: int
    actions: int
    arcana_cost: int
    variant: object
    spell_type: object
    shape: object


def spell_values(spell, templates):
    """The values of ``spell`` (a ``BaseSpell``) with the spell ``templates`` applied, oldest
    first. The rules (rulebook, magic chapter): the modifiers add up; actions and arcana cost
    stay at 1 or more ("jedoch mindestens 1"); the latest template that sets the affinity,
    school or shape counts. The sheet (CharacterSpell's properties) and the "Add Modification"
    modal (spell_modifications.py) both read the values through this."""
    modifiers = [
        modifier
        for template in templates
        for modifier in template.spelltemplatemodifier_set.all()
    ]

    def total(attribute):
        return sum(
            modifier.attribute_modifier or 0
            for modifier in modifiers
            if modifier.attribute == attribute
        )

    def latest(change_field, own):
        for modifier in reversed(modifiers):
            if getattr(modifier, f"{change_field}_id"):
                return getattr(modifier, change_field)
        return own

    return SpellValues(
        power=1 + total("power"),
        range=spell.range + total("range"),
        actions=max(1, spell.actions + total("actions")),
        arcana_cost=max(1, spell.arcana_cost + total("arcana_cost")),
        variant=latest("variant_change", spell.variant),
        spell_type=latest("type_change", spell.type),
        shape=latest("shape_change", spell.shape),
    )


def replacing_kinds(template):
    """The kinds (``REPLACING_KINDS``) ``template`` sets."""
    return {
        kind
        for modifier in template.spelltemplatemodifier_set.all()
        for kind in REPLACING_KINDS
        if getattr(modifier, f"{kind}_id")
    }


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
        # The character's rows, loaded once for all its spells (attribute_rows,
        # spell_casting_skill_row).
        try:
            da = self.character.attribute_row(
                attribute_id=self.spell_type.reference_attribute_id
            ).value
        except CharacterAttribute.DoesNotExist:
            da = 0
        skill = self.character.spell_casting_skill_row()
        sc = skill.value if skill is not None else 0
        return da + sc

    def applied_rows(self):
        """The applied template rows with their templates and modifiers, oldest first.
        Uses a prefetch of ``characterspelltemplate_set`` when the caller made one."""
        rows = self.characterspelltemplate_set.all()
        if "characterspelltemplate_set" not in getattr(
            self, "_prefetched_objects_cache", {}
        ):
            rows = rows.select_related("spell_template").prefetch_related(
                "spell_template__spelltemplatemodifier_set"
            )
        return sorted(rows, key=lambda row: row.pk)

    def current_values(self):
        """The spell's values with its templates (``spell_values``)."""
        return spell_values(
            self.spell, [row.spell_template for row in self.applied_rows()]
        )

    def rows_replaced_by(self, template):
        """The applied rows ``template`` would replace: those whose template sets an
        affinity, school or shape that ``template`` sets too (the whole row goes, with
        any other modifier of its template)."""
        kinds = replacing_kinds(template)
        if not kinds:
            return []
        return [
            row
            for row in self.applied_rows()
            if kinds & replacing_kinds(row.spell_template)
        ]

    def add_template(self, template):
        """Apply ``template``; it replaces the templates that set the same affinity,
        school or shape (``rows_replaced_by``). Returns the new row."""
        with transaction.atomic():
            for row in self.rows_replaced_by(template):
                row.delete()
            return self.characterspelltemplate_set.create(spell_template=template)

    @property
    def name(self):
        return self.custom_name if self.custom_name else self.spell.name

    @property
    def spell_type(self):
        return self.current_values().spell_type

    @property
    def variant(self):
        return self.current_values().variant

    @property
    def power(self):
        return self.current_values().power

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
        return self.current_values().range

    @property
    def shape(self):
        return self.current_values().shape

    @property
    def actions(self):
        return self.current_values().actions

    @property
    def is_ritual(self):
        return self.spell.is_ritual

    @property
    def arcana_cost(self):
        return self.current_values().arcana_cost

    @property
    def spell_point_cost(self):
        from django.db.models import Sum, Value
        from django.db.models.functions import Coalesce

        if "characterspelltemplate_set" in getattr(
            self, "_prefetched_objects_cache", {}
        ):
            # The modifications the sheet's fragments prefetched (applied_rows).
            template_value = sum(
                row.spell_template.spell_point_cost for row in self.applied_rows()
            )
        else:
            template_value = self.characterspelltemplate_set.aggregate(
                total=Coalesce(Sum("spell_template__spell_point_cost"), Value(0))
            )["total"]

        return template_value + self.spell.spell_point_cost


class CharacterSpellTemplate(models.Model):
    character_spell = models.ForeignKey(CharacterSpell, on_delete=models.CASCADE)
    spell_template = models.ForeignKey("magic.SpellTemplate", on_delete=models.CASCADE)

    def __str__(self):
        return self.spell_template.name
