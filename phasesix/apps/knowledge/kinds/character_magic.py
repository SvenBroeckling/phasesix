"""A character's spells, their spell templates and recipes, as on the sheet.

Spells and recipes come from the sheet's object modal (``SpellObject``,
``RecipeObject``): spells from the unlocked spell origins and within the
spell points. A spell template is added to one of the character's spells,
like the spell sidebar's "Add Modification"; the sheet cannot remove one.
"""

from functools import cached_property

from django.core.exceptions import ValidationError
from django.utils.translation import get_language

from apps.characters.character_objects import RecipeObject, SpellObject
from apps.characters.models import (
    CharacterRecipe,
    CharacterSpell,
    CharacterSpellTemplate,
)
from apps.knowledge.kinds.character_relations import (
    Relation,
    SheetObjectRelation,
    catalog_object,
    relation_patterns,
)
from apps.knowledge.kinds.rules_objects import visible_objects
from apps.magic.models import SpellTemplate


def spell_points(character):
    return f"Spell points available: {character.spell_points_available}."


class SpellsRelation(SheetObjectRelation):
    name = "spells"
    title = "Spells"
    singular = "spell"
    model = CharacterSpell
    catalog_field = "spell"
    character_object = SpellObject
    add_refused = (
        "Not enough spell points: {obj} costs {obj.spell_point_cost}; see the "
        "spell points available in available.md."
    )

    def rows(self, character):
        return super().rows(character).select_related("spell__type")

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .select_related("origin", "type")
            .order_by("origin", f"name_{get_language()}")
        )

    def row_title(self, row):
        return row.name

    def section(self, obj):
        return str(obj.origin or "Other")

    def describe_catalog(self, obj):
        return (
            f"{obj.type}, spell points {obj.spell_point_cost}, arcana {obj.arcana_cost}"
        )

    def describe_row(self, row):
        return f"{row.spell.type}, arcana {row.arcana_cost}"

    def row_values(self, row):
        return {
            "arcana_cost": row.arcana_cost,
            "spell_point_cost": row.spell_point_cost,
            "spell_templates": [
                str(t.spell_template)
                for t in row.characterspelltemplate_set.select_related("spell_template")
            ],
        }

    def row_body(self, row):
        return row.spell.rules or ""

    def budget(self, character):
        return spell_points(character)


class SpellTemplatesRelation(Relation):
    name = "spell-templates"
    title = "Spell templates"
    singular = "spell-template"
    model = CharacterSpellTemplate
    catalog_field = "spell_template"

    @cached_property
    def readable_ids(self):
        """The ids of the templates whose documents ``user`` may read."""
        templates = visible_objects(SpellTemplate, self.user)
        return set(templates.values_list("pk", flat=True))

    def catalog_link(self, obj):
        """None for a template of a world the reader may not see: a character's
        sheet names it, but its document is closed to them."""
        return super().catalog_link(obj) if obj.pk in self.readable_ids else None

    def spells_link(self, character):
        return SpellsRelation().index_link(character)

    def create_hints(self, character):
        return {
            "spell": "The id of the spell row to modify, from "
            f"{self.spells_link(character)} (required). A template that sets the "
            "affinity, school or shape replaces the spell's template that set it before."
        }

    def rows(self, character):
        return CharacterSpellTemplate.objects.filter(
            character_spell__character=character
        ).select_related(
            "spell_template", "character_spell__spell", "character_spell__character"
        )

    def row_link(self, row):
        return self.link(row.character_spell.character, "-row", id=row.pk)

    def catalog(self, character):
        # As the spell sidebar's modal: the templates of the character's extensions.
        return (
            SpellTemplate.objects.offered_to(character)
            .select_related("category")
            .order_by("category", f"name_{get_language()}")
        )

    def add(self, character, obj, fields):
        if "spell" not in fields:
            raise ValidationError(
                f"spell: required, use a row id from {self.spells_link(character)}"
            )
        character_spell = catalog_object(
            character.characterspell_set.all(),
            fields["spell"],
            "spell",
            self.spells_link(character),
        )
        # A template that sets the affinity, school or shape replaces the one setting it
        # before (CharacterSpell.add_template), which gives its spell points back.
        freed = sum(
            row.spell_template.spell_point_cost
            for row in character_spell.rows_replaced_by(obj)
        )
        if obj.spell_point_cost - freed > character.spell_points_available:
            raise ValidationError(
                f"Not enough spell points: {obj} costs {obj.spell_point_cost}. "
                + spell_points(character)
            )
        return character_spell.add_template(obj)

    def remove(self, character, row):
        raise ValidationError(
            "The sheet cannot remove a spell template; remove the spell instead."
        )

    def section(self, obj):
        return str(obj.category)

    def describe_catalog(self, obj):
        return f"spell points {obj.spell_point_cost}"

    def describe_row(self, row):
        path = self.catalog_link(row.spell_template)
        return f"on {row.character_spell.name}" + (
            f"; document: {path}" if path else ""
        )

    def row_values(self, row):
        return {
            "spell": SpellsRelation().row_link(row.character_spell),
            "spell_point_cost": row.spell_template.spell_point_cost,
        }

    def row_body(self, row):
        return row.spell_template.rules or ""

    def budget(self, character):
        return spell_points(character)


class RecipesRelation(SheetObjectRelation):
    name = "recipes"
    title = "Recipes"
    singular = "recipe"
    model = CharacterRecipe
    catalog_field = "recipe"
    character_object = RecipeObject

    def rows(self, character):
        return super().rows(character).select_related("recipe__category")

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .select_related("category", "difficulty")
            .order_by("category__ordering", f"name_{get_language()}")
        )

    def section(self, obj):
        return str(obj.category)

    def describe_catalog(self, obj):
        return f"difficulty {obj.difficulty}"

    def describe_row(self, row):
        return f"{row.recipe.category}, prepared {row.prepared_amount}"

    def row_values(self, row):
        return {"prepared_amount": row.prepared_amount}

    def row_body(self, row):
        return row.recipe.description or ""


patterns = relation_patterns(SpellsRelation, SpellTemplatesRelation, RecipesRelation)
