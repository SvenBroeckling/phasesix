"""Recipes a character knows and brews."""

from dataclasses import dataclass

from django.db import models
from django.db.models import F, Sum, Value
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


#: Destiny dice succeed from 4, whatever the roll's minimum roll.
DESTINY_MINIMUM_ROLL = 4


class BrewNeedsDice(Exception):
    """A brewing pool of 0 or less without bonus or destiny dice: it can't be
    rolled (the rulebook: no floor of one die)."""

    def __init__(self, pool):
        super().__init__(pool)
        self.pool = pool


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

    def brewing_pool(self, knowledge=None):
        """The pool of the brewing roll with ``knowledge`` (default: the
        recipe's): the knowledge with its skill (``Character.knowledge_breakdown``),
        the skill alone where the character has no such knowledge. It may be 0
        or less: then only bonus and destiny dice can be rolled (BR2)."""
        knowledge = knowledge or self.brewing_knowledge
        if knowledge is None:
            return 0
        return self.character.knowledge_breakdown(knowledge).total

    @property
    def brewing_dice(self):
        """The dice the recipe's knowledge alone rolls: its pool, nothing when
        the pool is 0 or less (no floor of one die)."""
        return max(self.brewing_pool(), 0)

    @cached_property
    def brewing_options(self):
        """``[(knowledge, pool)]`` the brewer may roll: the recipe's knowledge
        first, then the character's other knowledge by name (a related one,
        if the game master allows it, with no penalty)."""
        default = self.brewing_knowledge
        others = sorted(
            (k for k in self.character.knowledge_dict() if k != default),
            key=lambda k: str(k).casefold(),
        )
        return [
            (knowledge, self.brewing_pool(knowledge))
            for knowledge in ([default] if default else []) + others
        ]

    @property
    def brewing_minimum_roll(self):
        """The character's minimum roll plus the difficulty's modifier."""
        return (
            self.character.minimum_roll + self.recipe.difficulty.minimum_roll_modifier
        )

    @property
    def successes_needed(self):
        return self.recipe.difficulty.successes_needed

    def brew(self, user=None, knowledge=None, bonus_dice=0, destiny_dice=0):
        """Brew once (RB5, BR2): use up the ingredients and roll the brewing
        roll with ``knowledge`` (default: the recipe's) against
        ``brewing_minimum_roll``, a die of 11 or more counting extra successes
        as everywhere. ``bonus_dice`` and ``destiny_dice`` (at most what the
        character has left, spent here) add dice: bonus dice roll with the
        pool, destiny dice on their own and succeed from 4. A pool of 0 or
        less rolls nothing; without bonus or destiny dice it can't be brewed
        (:class:`BrewNeedsDice`, nothing used up).

        With ``successes_needed`` it yields the expected amount; otherwise
        nothing, the ingredients are gone. In a campaign that rolls with real
        dice the site can't judge the roll: the brew counts as made, and the
        group takes it back on a failure ("Use"). Returns a
        :class:`BrewResult`, or None when ingredients are missing."""
        from apps.campaigns.consumers import roll_and_send
        from apps.characters.utils import crit_successes

        if not self.can_brew:
            return None
        knowledge = knowledge or self.brewing_knowledge
        pool = self.brewing_pool(knowledge)
        character = self.character
        bonus_dice = min(
            max(int(bonus_dice or 0), 0), max(character.bonus_dice_free, 0)
        )
        destiny_dice = min(
            max(int(destiny_dice or 0), 0), max(character.destiny_dice_free, 0)
        )
        if pool <= 0 and not bonus_dice and not destiny_dice:
            raise BrewNeedsDice(pool)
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
        if bonus_dice or destiny_dice:
            # On the database's values (the caller locks the row, CharacterRecipeActionView.brew): a
            # second brew or the sheet's counter can't make it overspend.
            type(character).objects.filter(pk=character.pk).update(
                bonus_dice_used=F("bonus_dice_used") + bonus_dice,
                destiny_dice_used=F("destiny_dice_used") + destiny_dice,
            )
            character.refresh_from_db(fields=["bonus_dice_used", "destiny_dice_used"])

        header = str(_("Brew: %(recipe)s") % {"recipe": self.recipe.name})
        description = str(
            _("%(knowledge)s, %(successes)s successes needed")
            % {"knowledge": knowledge.name if knowledge else "-", "successes": needed}
        )
        rolls = []
        dice = max(pool, 0) + bonus_dice
        if dice:
            rolls.append(
                (
                    roll_and_send(
                        self.character_id,
                        f"{dice}d6",
                        header=header,
                        description=description,
                        minimum_roll=minimum,
                        user=user,
                    ),
                    minimum,
                )
            )
        if destiny_dice:
            rolls.append(
                (
                    roll_and_send(
                        self.character_id,
                        f"{destiny_dice}d6",
                        header=str(_("%(header)s: destiny dice") % {"header": header}),
                        description=description,
                        minimum_roll=DESTINY_MINIMUM_ROLL,
                        user=user,
                    ),
                    DESTINY_MINIMUM_ROLL,
                )
            )
        if any(rolled is None for rolled, _minimum in rolls):
            rolled, successes, brewed = None, None, True
        else:
            rolled = [d for dice_list, _minimum in rolls for d in dice_list]
            successes = sum(
                1 + crit_successes(d)
                for dice_list, least in rolls
                for d in dice_list
                if d >= least
            )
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
