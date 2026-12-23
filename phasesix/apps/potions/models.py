from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from transmeta import TransMeta

from apps.armory.mixins import SearchableCardListMixin
from apps.homebrew.models import (
    HomebrewModel,
    HomebrewQuerySet,
    exclude_homebrew,
)
from apps.rules.models import ExtensionSelectQuerySet
from phasesix.models import PhaseSixModel

#: The knowledge a recipe is brewed with when it names none (``Recipe.brewing_knowledge``),
#: by English name, the first one that exists.
DEFAULT_BREWING_KNOWLEDGE = ("Alchemy", "Chemistry")

#: ``Recipe.as_dict``'s default: look the default knowledge up itself.
_LOOK_UP = object()


def default_brewing_knowledge():
    """The first of ``DEFAULT_BREWING_KNOWLEDGE`` that exists (with its
    skill), or None; one query."""
    from apps.rules.models import Knowledge

    found = {
        knowledge.name_en: knowledge
        for knowledge in Knowledge.objects.select_related("skill").filter(
            name_en__in=DEFAULT_BREWING_KNOWLEDGE
        )
    }
    return next(
        (found[name] for name in DEFAULT_BREWING_KNOWLEDGE if name in found), None
    )


class RecipeDifficulty(models.Model, metaclass=TransMeta):
    """How hard a recipe is to brew: the brewing roll's minimum roll rises by
    ``minimum_roll_modifier`` and needs ``successes_needed`` successes (RB5:
    Einfach +0/1, Mittel +1/2, Schwer +2/3)."""

    name = models.CharField(_("name"), max_length=256)
    minimum_roll_modifier = models.IntegerField(
        _("minimum roll modifier"),
        default=0,
        db_default=0,
        help_text=_("Added to the character's minimum roll for the brewing roll."),
    )
    successes_needed = models.PositiveIntegerField(
        _("successes needed"),
        default=1,
        db_default=1,
        help_text=_("How many successes the brewing roll needs."),
    )

    class Meta:
        translate = ("name",)
        verbose_name = _("recipe difficulty")
        verbose_name_plural = _("recipe difficulties")

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "name": self.name,
            "minimum_roll_modifier": self.minimum_roll_modifier,
            "successes_needed": self.successes_needed,
        }


class RecipeQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class RecipeCategory(SearchableCardListMixin, PhaseSixModel, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True, null=True)
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        ordering = ("-ordering",)
        translate = ("name", "description")
        verbose_name = _("recipe category")
        verbose_name_plural = _("recipe categories")

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        recipes = self.recipe_set.select_related(
            "category", "difficulty", "knowledge__skill", "result_item"
        ).prefetch_related(
            "extensions",
            "recipeingredient_set__ingredient__type",
            "recipeingredient_set__unit",
        )
        if extension_qs is not None:
            return recipes.for_extensions(extension_qs).distinct()
        return recipes.distinct()

    def as_dict(self, extension_qs=None):
        # The default brewing knowledge, looked up once for the category.
        default_knowledge = default_brewing_knowledge()
        return {
            "name": self.name,
            "description": self.description,
            "objects": [
                obj.as_dict(default_knowledge=default_knowledge)
                for obj in exclude_homebrew(
                    self.child_item_qs(extension_qs=extension_qs)
                )
            ],
        }


class Recipe(HomebrewModel, PhaseSixModel, metaclass=TransMeta):
    objects = RecipeQuerySet.as_manager()

    category = models.ForeignKey(RecipeCategory, on_delete=models.CASCADE)
    extensions = models.ManyToManyField("rules.Extension")

    difficulty = models.ForeignKey(
        RecipeDifficulty, verbose_name=_("difficulty"), on_delete=models.CASCADE
    )
    knowledge = models.ForeignKey(
        "rules.Knowledge",
        verbose_name=_("knowledge"),
        help_text=_(
            "The knowledge the brewing roll uses (with its skill). Empty: "
            "Alchemy, or Chemistry where there is no Alchemy."
        ),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    name = models.CharField(_("name"), max_length=256)
    description = models.TextField(_("description"), blank=True, null=True)
    expected_amount = models.PositiveIntegerField(
        _("expected amount"), blank=True, null=True
    )
    result_item = models.ForeignKey(
        "armory.Item",
        verbose_name=_("result item"),
        help_text=_("The item one brew yields, as many as the expected amount."),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="result_of_recipes",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("recipe")
        verbose_name_plural = _("recipes")

    def __str__(self):
        return self.name

    @property
    def brewing_knowledge(self):
        """The knowledge the brewing roll uses: the recipe's, or the default
        (``default_brewing_knowledge``); None where neither exists."""
        if self.knowledge_id:
            return self.knowledge
        return default_brewing_knowledge()

    def as_dict(self, default_knowledge=_LOOK_UP):
        """``default_knowledge``: the default brewing knowledge, when the
        caller looked it up once for many recipes."""
        if self.knowledge_id:
            knowledge = self.knowledge
        elif default_knowledge is _LOOK_UP:
            knowledge = default_brewing_knowledge()
        else:
            knowledge = default_knowledge
        return {
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "name": self.name,
            "description": self.description,
            "category": self.category.name,
            "difficulty": self.difficulty.name,
            # The brewing roll (RB5): knowledge plus its skill, the difficulty's
            # minimum roll modifier (on top of the character's) and successes.
            "knowledge": knowledge.name if knowledge else None,
            "knowledge_skill": knowledge.skill.name
            if knowledge and knowledge.skill_id
            else None,
            "minimum_roll_modifier": self.difficulty.minimum_roll_modifier,
            "successes_needed": self.difficulty.successes_needed,
            "expected_amount": self.expected_amount,
            "result_item": self.result_item.name if self.result_item_id else None,
            "ingredients": [
                ingredient.as_dict() for ingredient in self.recipeingredient_set.all()
            ],
        }


class RecipeIngredientUnit(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=256)

    class Meta:
        translate = ("name",)
        verbose_name = _("recipe ingredient unit")
        verbose_name_plural = _("recipe ingredient units")

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "name": self.name,
        }


class RecipeIngredient(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE)
    ingredient = models.ForeignKey("armory.Item", on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(_("quantity"))
    unit = models.ForeignKey(
        RecipeIngredientUnit,
        verbose_name=_("unit"),
        on_delete=models.CASCADE,
        blank=True,
        null=True,
    )

    def as_dict(self):
        return {
            "ingredient": self.ingredient.name,
            "ingredient_type": self.ingredient.type.name,
            "ingredient_description": self.ingredient.description,
            "ingredient_rules": self.ingredient.rules,
            "quantity": self.quantity,
            "unit": self.unit.name if self.unit else None,
        }
