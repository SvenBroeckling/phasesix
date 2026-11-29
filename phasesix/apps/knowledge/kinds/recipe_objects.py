"""Potion recipes as documents (``/recipes/<id>.md``) with their ingredients,
their canon lists per extension, their homebrew lists
(``/campaigns/<slug>/recipes/``, ``/characters/<slug>/homebrew-recipes/``,
``/plots/<id>/recipes/``) and the recipes of a world
(``/worlds/<slug>/recipes/index.md``), on the shared ``rules_objects`` spec.

A recipe names its category, difficulty, expected amount and its ingredients
(items with a quantity and an optional unit), written as one list. Whether a
world can brew it is the extension rule of the pickers
(``ExtensionSelectQuerySet.for_world``): the recipe is in the world if one of
its extensions is the world's, its epoch's, one of its fixed extensions or the
core, and an ingredient is reachable there by the same rule for its item. The
recipe document lists, per world the reader may see that has the recipe,
whether every ingredient is reachable or which are missing; the world's list
does the same for all its canon recipes.
"""

from django.db.models import Prefetch
from django.urls import path
from django.utils.translation import get_language

from apps.armory.models import Item
from apps.knowledge.docs import Entry, index, link
from apps.knowledge.kinds.data import _short
from apps.knowledge.kinds.rules_objects import (
    Choice,
    ObjectDoc,
    ObjectSpec,
    RowList,
    canon_list_patterns,
    everything,
    homebrew_list_patterns,
    object_link,
    object_patterns,
    object_searcher,
    visible_objects,
)
from apps.knowledge.kinds.world import WorldDoc, readable_worlds
from apps.potions.models import (
    Recipe,
    RecipeCategory,
    RecipeDifficulty,
    RecipeIngredient,
    RecipeIngredientUnit,
)
from apps.rules.models import Extension, Knowledge


def ingredient_items(user, recipe):
    """The items ``user`` may put into ``recipe`` (its ingredients and the item
    it yields): those they read, and for a canon recipe canon items only, since
    everyone reads a canon recipe and would read a homebrew item's name (staff
    read every homebrew)."""
    items = visible_objects(Item, user)
    if recipe is None or not recipe.is_homebrew:
        items = items.filter(is_homebrew=False)
    return items


INGREDIENTS = RowList(
    name="ingredients",
    model=RecipeIngredient,
    owner="recipe",
    hint=(
        "What the recipe needs, one row per item: add, change or remove a row "
        "by writing the whole list."
    ),
    fields={
        "ingredient": "The item, by id or exact name (search finds items).",
        "quantity": "How many, 1 to 10000.",
        "unit": "The unit, by name or id, or null.",
    },
    choices={
        "ingredient": Choice(lambda user, obj: ingredient_items(user, obj), False),
        "unit": everything(RecipeIngredientUnit),
    },
    ranges={"quantity": (1, 10000)},
    required=("ingredient", "quantity"),
    unique="ingredient",
)


def ingredient_rows(recipe):
    return recipe.recipeingredient_set.select_related("ingredient", "unit").order_by(
        "pk"
    )


def item_link(item):
    """``item`` as a Markdown link to its document (its name alone without one)."""
    target = object_link(item)
    return f"[{item.name}]({target})" if target else item.name


def brewing_roll_text(recipe):
    """``Alchemy (Nature), minimum roll +1, 2 successes`` (``(default)`` when
    the recipe names no knowledge)."""
    knowledge = recipe.brewing_knowledge
    if knowledge is None:
        name = "no brewing knowledge"
    else:
        name = knowledge.name + (f" ({knowledge.skill})" if knowledge.skill_id else "")
        if not recipe.knowledge_id:
            name += " (default)"
    difficulty = recipe.difficulty
    return (
        f"{name}, minimum roll +{difficulty.minimum_roll_modifier}, "
        f"{difficulty.successes_needed} successes"
    )


def ingredient_line(row):
    unit = f" {row.unit}" if row.unit else ""
    return f"{row.quantity}{unit} {item_link(row.ingredient)}"


RECIPE = ObjectSpec(
    key="recipe",
    segment="recipes",
    model=Recipe,
    singular="recipe",
    fields={
        "name": "The recipe's name.",
        "description": "What it makes and how, as Markdown.",
        "category": "The recipe category, by name or id.",
        "difficulty": (
            "How hard it is to brew, by name or id: it raises the brewing roll's "
            "minimum roll and sets the successes it needs."
        ),
        "knowledge": (
            "The knowledge the brewing roll uses (with its skill), by name or id, "
            "or null for the default (Alchemy, else Chemistry)."
        ),
        "expected_amount": "How many portions one brew yields, 1 to 1000, or null.",
        "result_item": (
            "The item one brew yields, by id or exact name (search finds items), or null."
        ),
        "ingredients": "",
    },
    translated=("name", "description"),
    choices={
        "category": everything(RecipeCategory),
        "difficulty": everything(RecipeDifficulty),
        "knowledge": everything(Knowledge),
        "result_item": Choice(lambda user, obj: ingredient_items(user, obj), False),
    },
    ranges={"expected_amount": (1, 1000)},
    rows=(INGREDIENTS,),
    required=("name", "category", "difficulty"),
    category="category",
    category_key="recipe_category",
    relation="recipes",
    values=lambda recipe: {
        "difficulty": str(recipe.difficulty),
        "brewing roll": brewing_roll_text(recipe),
        "expected amount": recipe.expected_amount,
        "result item": item_link(recipe.result_item) if recipe.result_item_id else None,
        "ingredients": ", ".join(
            ingredient_line(row) for row in ingredient_rows(recipe)
        )
        or None,
    },
    related=("category", "difficulty", "result_item", "knowledge"),
)


# Which worlds can brew it


def world_extension_ids(world, core_ids):
    """The ids of the extensions whose content ``world`` offers, as
    ``ExtensionSelectQuerySet.for_world`` filters: its own, its epoch, its
    fixed extensions and the core (``core_ids``)."""
    extension = world.extension
    ids = set(core_ids) | {extension.pk}
    if extension.fixed_epoch_id:
        ids.add(extension.fixed_epoch_id)
    ids |= {fixed.pk for fixed in extension.fixed_extensions.all()}
    return ids


def brewing_worlds(user):
    """The worlds ``user`` may see that have an extension, with the ids of the
    extensions each offers."""
    core_ids = set(
        Extension.objects.filter(is_mandatory=True).values_list("pk", flat=True)
    )
    worlds = (
        readable_worlds(user)
        .filter(extension__isnull=False)
        .select_related("extension")
        .prefetch_related("extension__fixed_extensions")
    )
    return [(world, world_extension_ids(world, core_ids)) for world in worlds]


def brewing(recipe, rows, worlds):
    """``[(world, missing ingredient rows)]`` for the ``worlds`` (from
    :func:`brewing_worlds`) that have ``recipe``: every ingredient whose item
    is in none of the world's extensions is missing."""
    recipe_ids = {extension.pk for extension in recipe.extensions.all()}
    result = []
    for world, ids in worlds:
        if not recipe_ids & ids:
            continue
        missing = [
            row
            for row in rows
            if not {extension.pk for extension in row.ingredient.extensions.all()} & ids
        ]
        result.append((world, missing))
    return result


def _ingredients_with_extensions():
    return (
        RecipeIngredient.objects.select_related("ingredient", "unit")
        .prefetch_related("ingredient__extensions")
        .order_by("pk")
    )


INGREDIENTS_WITH_EXTENSIONS = Prefetch(
    "recipeingredient_set", queryset=_ingredients_with_extensions()
)


def brewing_rows(recipe):
    return list(_ingredients_with_extensions().filter(recipe=recipe))


def missing_text(missing):
    return ", ".join(ingredient_line(row) for row in missing)


class RecipeDoc(ObjectDoc):
    spec = RECIPE

    def extra(self, obj):
        found = brewing(obj, brewing_rows(obj), brewing_worlds(self.user))
        lines = []
        brewable = [world.name for world, missing in found if not missing]
        if found:
            lines.append(
                "* brewable in: " + (", ".join(brewable) if brewable else "no world")
            )
        for world, missing in found:
            if missing:
                lines.append(f"* missing in {world.name}: {missing_text(missing)}")
        worlds = [
            {
                "world": link("world", world=world.slug),
                "brewable": not missing,
                "missing": [
                    object_link(row.ingredient) or row.ingredient.name
                    for row in missing
                ],
            }
            for world, missing in found
        ]
        return lines, {"worlds": worlds or None}


class WorldRecipes(WorldDoc):
    """``/worlds/<slug>/recipes/index.md``: the world's canon recipes, those
    it can brew and those with ingredients outside its extensions."""

    def read(self):
        world = self.world_object
        sections = {"Brewable": [], "Missing ingredients": []}
        if world.extension:
            worlds = [
                (w, ids) for w, ids in brewing_worlds(self.user) if w.pk == world.pk
            ]
            recipes = (
                Recipe.objects.for_world(world)
                .without_homebrew()
                .distinct()
                .select_related("category")
                .prefetch_related("extensions", INGREDIENTS_WITH_EXTENSIONS)
                .order_by(f"name_{get_language()}")
            )
            for recipe in recipes:
                rows = list(recipe.recipeingredient_set.all())
                missing = brewing(recipe, rows, worlds)[0][1] if worlds else []
                entry = Entry(
                    link("recipe", id=recipe.pk),
                    recipe.name,
                    f"missing: {missing_text(missing)}"
                    if missing
                    else f"{recipe.category}: {_short(recipe.description or '', 100)}",
                )
                sections["Missing ingredients" if missing else "Brewable"].append(entry)
        intro = (
            "Canon recipes of the world, its epoch, its extensions and the core. "
            "A recipe is brewable when every ingredient's item is in one of "
            "those extensions too; the others name what is missing. Every "
            f"recipe of one extension: {link('extensions')}."
        )
        return index(
            f"{world.name}: recipes",
            {name: entries for name, entries in sections.items() if entries},
            intro=intro,
        )


search_recipes = object_searcher(RECIPE)

patterns = [
    *object_patterns(RECIPE, RecipeDoc),
    *homebrew_list_patterns(RECIPE),
    *canon_list_patterns(RECIPE),
    path("worlds/<slug:world>/recipes/index.md", WorldRecipes, name="world-recipes"),
]
