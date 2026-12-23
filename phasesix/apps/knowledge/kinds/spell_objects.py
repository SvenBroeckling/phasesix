"""Spells as documents (``/spells/<id>.md``) with their homebrew lists
(``/campaigns/<slug>/spells/``, ``/characters/<slug>/homebrew-spells/``,
``/plots/<id>/spells/``), on the shared ``rules_objects`` spec: their rules,
costs, origin, type, variant and shape.
"""

from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    canon_list_patterns,
    everything,
    homebrew_list_patterns,
    object_patterns,
    object_searcher,
)
from apps.magic.models import (
    BaseSpell,
    SpellOrigin,
    SpellShape,
    SpellType,
    SpellVariant,
)

SPELL = ObjectSpec(
    key="spell",
    segment="spells",
    model=BaseSpell,
    singular="spell",
    fields={
        "name": "The spell's name.",
        "rules": "What the spell does, as Markdown.",
        "origin": "The spell origin (its magic tradition), by name or id, or null.",
        "type": "The spell type, by name or id.",
        "variant": "The spell variant, by name or id.",
        "shape": "The spell's shape, by name or id, or null.",
        "spell_point_cost": "Spell points to learn it, 0 to 1000.",
        "arcana_cost": "Arcana to cast it, 0 to 10000.",
        "range": "Range in meters, 0 to 100000.",
        "actions": "Actions to cast it, 0 to 10000.",
        "duration": (
            "How long it lasts, as text (e.g. a number); with exactly 1 the unit "
            "is shown in the singular."
        ),
        "duration_unit": "The unit of the duration, by code or name, or null.",
        "needs_concentration": "true if it needs concentration.",
        "is_ritual": "true for a ritual.",
        "quote": "A quote shown with it.",
        "quote_author": "Who said the quote.",
    },
    translated=("name", "rules", "duration"),
    choices={
        "origin": everything(SpellOrigin),
        "type": everything(SpellType),
        "variant": everything(SpellVariant),
        "shape": everything(SpellShape),
    },
    codes={"duration_unit": BaseSpell._meta.get_field("duration_unit").choices},
    code_synonyms={"duration_unit": BaseSpell.DURATION_UNITS_SINGULAR},
    ranges={
        "spell_point_cost": (0, 1000),
        "arcana_cost": (0, 10000),
        "range": (0, 100000),
        "actions": (0, 10000),
    },
    required=("name", "rules", "type", "variant", "spell_point_cost"),
    category="origin",
    category_key="spell_origin",
    relation="spells",
    text="rules",
    values=lambda spell: {
        "type": str(spell.type),
        "variant": str(spell.variant),
        "shape": str(spell.shape) if spell.shape else None,
        "spell points": spell.spell_point_cost,
        "arcana": spell.arcana_cost,
        "range": spell.range,
        "actions": spell.actions,
        "duration": " ".join(
            str(part) for part in (spell.duration, spell.duration_unit_name) if part
        )
        or None,
        "concentration": "yes" if spell.needs_concentration else None,
        "ritual": "yes" if spell.is_ritual else None,
        "quote": spell.quote or None,
        "quote author": spell.quote_author or None,
    },
    related=("origin", "type", "variant", "shape"),
)


class SpellDoc(ObjectDoc):
    spec = SPELL


search_spells = object_searcher(SPELL)

patterns = [
    *object_patterns(SPELL, SpellDoc),
    *homebrew_list_patterns(SPELL),
    *canon_list_patterns(SPELL),
]
