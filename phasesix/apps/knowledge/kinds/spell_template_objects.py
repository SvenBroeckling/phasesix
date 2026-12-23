"""Spell templates as documents (``/spell-templates/<id>.md``) with their canon
lists per extension, on the shared ``rules_objects`` spec: the modifications a
character adds to its spells ("Zaubermodifikationen"), with their rules, cost,
category and modifiers. There is no homebrew of them, so only superusers write
them, and who may not see any of a template's worlds does not see the template.
"""

from django.core.exceptions import ValidationError

from apps.knowledge.kinds.rules_objects import (
    MODIFIER_RANGE,
    ObjectDoc,
    ObjectSpec,
    RowList,
    canon_list_patterns,
    everything,
    object_patterns,
    object_searcher,
)
from apps.magic.models import (
    SPELL_ATTRIBUTE_CHOICES,
    SpellShape,
    SpellTemplate,
    SpellTemplateCategory,
    SpellTemplateModifier,
    SpellType,
    SpellVariant,
)

CHANGES = ("variant_change", "type_change", "shape_change")


def _check_modifier(name, row):
    """A modifier row names a value and its amount together, or a change."""
    has_attribute = bool(row.get("attribute"))
    if has_attribute != (row.get("attribute_modifier") is not None):
        raise ValidationError(f"{name}: attribute and attribute_modifier go together")
    if not has_attribute and not any(row.get(change) for change in CHANGES):
        raise ValidationError(
            f"{name}: name an attribute with its modifier, or a variant_change, "
            "type_change or shape_change"
        )


SPELL_TEMPLATE = ObjectSpec(
    key="spell-template",
    segment="spell-templates",
    model=SpellTemplate,
    singular="spell template",
    fields={
        "name": "The spell template's name.",
        "rules": "What it does to a spell, as Markdown.",
        "category": "The spell template category, by name or id.",
        "spell_point_cost": "Spell points to add it to a spell, 0 to 1000.",
        "quote": "A quote shown with it.",
        "quote_author": "Who said the quote.",
        "modifiers": "",
    },
    translated=("name", "rules"),
    choices={"category": everything(SpellTemplateCategory)},
    ranges={"spell_point_cost": (0, 1000)},
    rows=(
        RowList(
            name="modifiers",
            model=SpellTemplateModifier,
            owner="spell_template",
            hint=(
                "What it changes on the spell. The amounts of all templates of a "
                "spell add up; actions and arcana cost stay at 1 or more. A "
                "template that sets the variant, type or shape replaces the "
                "spell's template that set it before."
            ),
            fields={
                "attribute": "A value of the spell, by code or name.",
                "attribute_modifier": "The amount added to it, -1000 to 1000.",
                "variant_change": (
                    "The spell variant (affinity) the spell gets, by name or id."
                ),
                "type_change": (
                    "The spell type (school) the spell gets, by name or id."
                ),
                "shape_change": "The shape the spell gets, by name or id.",
            },
            choices={
                "variant_change": everything(SpellVariant),
                "type_change": everything(SpellType),
                "shape_change": everything(SpellShape),
            },
            codes={"attribute": SPELL_ATTRIBUTE_CHOICES},
            ranges={"attribute_modifier": MODIFIER_RANGE},
            check=_check_modifier,
        ),
    ),
    required=("name", "category"),
    category="category",
    category_key="spell_template_category",
    text="rules",
    values=lambda template: {
        "spell points": template.spell_point_cost,
        "quote": template.quote or None,
        "quote author": template.quote_author or None,
    },
    related=("category",),
    note=(
        'Add it to a spell of a character by writing {"id": <spell template id>, '
        "\"spell\": <id of the character's spell row>} to the character's "
        "spell-templates list."
    ),
)


class SpellTemplateDoc(ObjectDoc):
    spec = SPELL_TEMPLATE


search_spell_templates = object_searcher(SPELL_TEMPLATE)

patterns = [
    *object_patterns(SPELL_TEMPLATE, SpellTemplateDoc),
    *canon_list_patterns(SPELL_TEMPLATE),
]
