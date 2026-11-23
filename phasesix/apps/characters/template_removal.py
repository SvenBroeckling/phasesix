"""What removing one of a character's templates on the sheet takes with it.

The sheet removes one ``CharacterTemplate`` row (``TemplateObject.remove``):
its modifiers stop counting and the reputation its template cost becomes
available again (a template with a negative cost takes reputation back).
Nothing else is deleted: spells, grace and the reputation chronicle stay.
``TemplateRemoval`` names the consequences the confirmation modal states.
"""

from dataclasses import dataclass, field

from apps.characters.character_objects import TemplateObject
from apps.rules.models import Template


@dataclass
class LostSpellOrigin:
    origin: object
    spell_names: list = field(default_factory=list)


@dataclass
class TemplateRemoval:
    character_template: object
    reputation_before: int
    reputation_after: int
    is_lineage_template: bool
    can_add_again: bool
    copies: int
    stops_being_priest: bool
    lost_spell_origins: list
    spell_points_spent: int
    spell_points_after: int | None
    required_by: list

    @property
    def template(self):
        return self.character_template.template

    @property
    def cost(self):
        return self.template.cost

    @property
    def refund(self):
        """The reputation a negative cost gave, as a positive number."""
        return -self.cost

    @property
    def spell_points_short(self):
        """Whether the spells then cost more spell points than the character has."""
        return (
            self.spell_points_after is not None
            and self.spell_points_spent > self.spell_points_after
        )

    @property
    def reputation_crosses_zero(self):
        """Whether the removal takes the available reputation below zero."""
        return self.reputation_before >= 0 > self.reputation_after

    @property
    def reputation_sinks_further(self):
        """Whether the available reputation is below zero already and the
        removal (of a template with a negative cost) lowers it further."""
        return self.reputation_after < self.reputation_before < 0

    @property
    def has_warnings(self):
        return bool(
            self.is_lineage_template
            or not self.can_add_again
            or self.copies > 1
            or self.stops_being_priest
            or self.lost_spell_origins
            or self.spell_points_short
            or self.required_by
            or self.reputation_crosses_zero
            or self.reputation_sinks_further
        )

    @classmethod
    def of(cls, request, character_template):
        """The consequences of removing ``character_template`` (a row of its
        character) as ``request.user`` would on the sheet."""
        character = character_template.character
        template = character_template.template
        ledger = character.modifier_ledger()
        row = character_template

        others = ledger.priest_action_sources - {row}
        stops_being_priest = row in ledger.priest_action_sources and not others

        lost_origin_ids = [
            origin_id
            for origin_id, sources in ledger.spell_origin_sources.items()
            if sources == {row}
        ]
        lost_spell_origins = []
        if lost_origin_ids:
            origins = {
                origin.id: LostSpellOrigin(origin)
                for origin in character.unlocked_spell_origins.filter(
                    id__in=lost_origin_ids
                )
            }
            for character_spell in character.characterspell_set.filter(
                spell__origin_id__in=lost_origin_ids
            ).select_related("spell"):
                origins[character_spell.spell.origin_id].spell_names.append(
                    str(character_spell)
                )
            lost_spell_origins = list(origins.values())

        spell_points_after = None
        spell_points = character.spell_points_breakdown()
        given = sum(e.amount for e in spell_points.entries if e.source == row)
        spell_points_spent = 0
        if given > 0:
            spell_points_spent = character.spell_points_spent
            spell_points_after = spell_points.total - given

        required_by = list(
            Template.objects.filter(
                templaterequirement__required_template=template,
                charactertemplate__character=character,
            )
            .exclude(pk=template.pk)
            .distinct()
        )

        reputation_before = character.reputation_available
        return cls(
            character_template=row,
            reputation_before=reputation_before,
            reputation_after=reputation_before + template.cost,
            is_lineage_template=template.pk == character.lineage.template_id,
            can_add_again=TemplateObject(request, character)
            .catalog()
            .filter(pk=template.pk)
            .exists(),
            copies=character.charactertemplate_set.filter(template=template).count(),
            stops_being_priest=stops_being_priest,
            lost_spell_origins=lost_spell_origins,
            spell_points_spent=spell_points_spent,
            spell_points_after=spell_points_after,
            required_by=required_by,
        )
