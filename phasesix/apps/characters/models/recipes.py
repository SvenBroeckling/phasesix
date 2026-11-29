"""Recipes a character knows and brews."""

from dataclasses import dataclass

from django.db import models
from django.db.models import Sum, Value
from django.db.models.functions import Coalesce
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character


class CharacterRecipeQuerySet(models.QuerySet):
    def with_recipe_details(self):
        return self.select_related(
            "recipe", "recipe__difficulty", "recipe__result_item"
        ).prefetch_related(
            "recipe__recipeingredient_set",
            "recipe__recipeingredient_set__ingredient",
            "recipe__recipeingredient_set__unit",
        )

    def prepared_recipe_amount(self):
        return self.aggregate(total=Coalesce(Sum("prepared_amount"), Value(0)))["total"]

    def brewable_recipe_count(self):
        return sum(
            1
            for character_recipe in self.with_recipe_details()
            if character_recipe.can_brew
        )


@dataclass(frozen=True)
class BrewResult:
    """What a brew came to: the dice (None when the campaign rolls with real
    dice), the successes they gave and needed, and whether it was brewed."""

    dice: list | None
    successes: int | None
    needed: int
    brewed: bool


class CharacterRecipe(models.Model):
    objects = CharacterRecipeQuerySet.as_manager()

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    recipe = models.ForeignKey("potions.Recipe", on_delete=models.CASCADE)
    prepared_amount = models.PositiveIntegerField(_("prepared amount"), default=0)

    class Meta:
        ordering = ("recipe__name_de",)
        verbose_name = _("Recipe")
        verbose_name_plural = _("Recipes")

    def __str__(self):
        return self.recipe.name

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def expected_amount(self):
        return self.recipe.expected_amount or 1

    def ingredient_quantity_available(self, ingredient):
        return (
            self.character.characteritem_set.filter(
                item=ingredient.ingredient
            ).aggregate(total=Coalesce(Sum("quantity"), Value(0)))["total"]
            or 0
        )

    @property
    def ingredient_status(self):
        return [
            {
                "ingredient": ingredient,
                "available": self.ingredient_quantity_available(ingredient),
                "missing": max(
                    ingredient.quantity
                    - self.ingredient_quantity_available(ingredient),
                    0,
                ),
            }
            for ingredient in self.recipe.recipeingredient_set.select_related(
                "ingredient", "unit"
            )
        ]

    @property
    def missing_ingredients(self):
        return [row for row in self.ingredient_status if row["missing"] > 0]

    @property
    def can_brew(self):
        return not self.missing_ingredients

    def add_ingredient(self, ingredient):
        """Put one of ``ingredient``'s item on the sheet.

        The item is added whatever the campaign's players may see of it
        (``apps.homebrew.visibility``): a hidden homebrew item becomes "held"
        and so shown to the group. Only the admin sets a recipe's
        ingredients (no form does), so that is no player's way around the
        rule.
        """
        obj = self.character.characteritem_set.filter(
            item=ingredient.ingredient,
            in_container=None,
        ).last()
        if obj is None:
            obj = self.character.characteritem_set.create(
                item=ingredient.ingredient,
                in_container=None,
                quantity=0,
            )
        obj.quantity += 1
        obj.save()

    def remove_ingredient(self, ingredient):
        return self.remove_ingredient_quantity(ingredient, 1)

    def remove_ingredient_quantity(self, ingredient, quantity):
        qs = self.character.characteritem_set.filter(item=ingredient.ingredient)
        remaining = quantity
        for obj in qs.order_by("-id"):
            if remaining <= 0:
                break
            used = min(obj.quantity, remaining)
            obj.quantity -= used
            remaining -= used
            if obj.quantity <= 0:
                obj.delete()
            else:
                obj.save()
        return remaining < quantity

    def fill_ingredient(self, ingredient):
        missing = max(
            ingredient.quantity - self.ingredient_quantity_available(ingredient), 0
        )
        for _step in range(missing):
            self.add_ingredient(ingredient)
        return missing

    def empty_ingredient(self, ingredient):
        available = self.ingredient_quantity_available(ingredient)
        quantity = min(available, ingredient.quantity)
        self.remove_ingredient_quantity(ingredient, quantity)
        return quantity

    @cached_property
    def brewing_knowledge(self):
        """The recipe's brewing knowledge, looked up once per row (the sidebar
        reads it for the dice, the facts and the roll)."""
        return self.recipe.brewing_knowledge

    @property
    def brewing_dice(self):
        """The brewing roll's dice: the knowledge with its skill
        (``Character.knowledge_breakdown``); 0 without a brewing knowledge."""
        knowledge = self.brewing_knowledge
        if knowledge is None:
            return 0
        return max(self.character.knowledge_breakdown(knowledge).total, 0)

    @property
    def brewing_minimum_roll(self):
        """The character's minimum roll plus the difficulty's modifier."""
        return (
            self.character.minimum_roll + self.recipe.difficulty.minimum_roll_modifier
        )

    @property
    def successes_needed(self):
        return self.recipe.difficulty.successes_needed

    def brew(self, user=None):
        """Brew once (RB5): use up the ingredients and roll the brewing roll
        (``brewing_dice`` against ``brewing_minimum_roll``, a die of 11 or more
        counting extra successes as everywhere). With ``successes_needed`` it
        yields the expected amount; otherwise nothing, the ingredients are
        gone. In a campaign that rolls with real dice the site can't judge the
        roll: the brew counts as made, and the group takes it back on a
        failure ("Use"). Returns a :class:`BrewResult`, or None when
        ingredients are missing."""
        from apps.campaigns.consumers import roll_and_send
        from apps.characters.utils import crit_successes

        if not self.can_brew:
            return None
        knowledge = self.brewing_knowledge
        dice = self.brewing_dice
        minimum = self.brewing_minimum_roll
        needed = self.successes_needed

        for ingredient in self.recipe.recipeingredient_set.select_related("ingredient"):
            remaining = ingredient.quantity
            for obj in self.character.characteritem_set.filter(
                item=ingredient.ingredient
            ).order_by("-id"):
                if remaining <= 0:
                    break
                used = min(obj.quantity, remaining)
                obj.quantity -= used
                remaining -= used
                if obj.quantity <= 0:
                    obj.delete()
                else:
                    obj.save()

        rolled = roll_and_send(
            self.character_id,
            f"{dice}d6",
            header=str(_("Brew: %(recipe)s") % {"recipe": self.recipe.name}),
            description=str(
                _("%(knowledge)s, %(successes)s successes needed")
                % {
                    "knowledge": knowledge.name if knowledge else "-",
                    "successes": needed,
                }
            ),
            minimum_roll=minimum,
            user=user,
        )
        if rolled is None:
            successes, brewed = None, True
        else:
            successes = sum(1 + crit_successes(d) for d in rolled if d >= minimum)
            brewed = successes >= needed
        if brewed:
            self.prepared_amount += self.expected_amount
            self.save(update_fields=["prepared_amount"])
        return BrewResult(rolled, successes, needed, brewed)

    def use_prepared(self):
        if self.prepared_amount <= 0:
            return False
        self.prepared_amount -= 1
        self.save(update_fields=["prepared_amount"])
        return True
