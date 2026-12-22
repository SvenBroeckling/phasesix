"""A character's templates, as on the sheet's template modal (``TemplateObject``)."""

from django.utils.translation import get_language

from apps.characters.character_objects import TemplateObject
from apps.characters.models import CharacterTemplate
from apps.knowledge.docs import lineage_rules
from apps.knowledge.kinds.character_relations import (
    SheetObjectRelation,
    relation_patterns,
)


class TemplatesRelation(SheetObjectRelation):
    name = "templates"
    title = "Templates"
    singular = "template"
    model = CharacterTemplate
    catalog_field = "template"
    character_object = TemplateObject
    add_refused = (
        "Not enough reputation: {obj} costs {obj.cost}; see the reputation "
        "available in available.md."
    )

    def rows(self, character):
        return super().rows(character).select_related("template__category")

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .select_related("category")
            .order_by("category__sort_order", f"name_{get_language()}")
        )

    def remove(self, character, row):
        character.remove_template(row.template)

    def kept(self, row):
        if not row.is_variant:
            return None
        return (
            f"{row.template} is the character's variant of the lineage "
            f"{row.character.lineage}. It belongs to the character for good and "
            f"can't be removed; only the site's admin can change it."
        )

    def summary(self, character):
        if (variant := character.variant) is None:
            return None
        return f"{variant} is its variant and can't be removed."

    def section(self, obj):
        return str(obj.category)

    def describe_catalog(self, obj):
        text = f"{obj.category}, cost {obj.cost}"
        return text + (", mastery" if obj.is_mastery else "")

    def row_values(self, row):
        return {"category": str(row.template.category), "cost": row.template.cost}

    def row_body(self, row):
        """Its rules; a variant's are followed by those of the lineage."""
        rules = row.template.rules or ""
        lineage = lineage_rules(row.character.lineage) if row.is_variant else None
        return "\n\n".join(filter(None, (rules, lineage)))

    def budget(self, character):
        return (
            f"Reputation available: {character.reputation_available}; adding a "
            f"template spends its cost, removing it gives the cost back."
        )


patterns = relation_patterns(TemplatesRelation)
