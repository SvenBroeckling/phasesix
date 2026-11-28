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


class RecipeDifficulty(models.Model, metaclass=TransMeta):
    name = models.CharField(_("name"), max_length=256)

    class Meta:
        translate = ("name",)
        verbose_name = _("recipe difficulty")
        verbose_name_plural = _("recipe difficulties")

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "name": self.name,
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
        if extension_qs is not None:
            return self.recipe_set.for_extensions(extension_qs).distinct()
        return self.recipe_set.distinct()

    def as_dict(self, extension_qs=None):
        return {
            "name": self.name,
            "description": self.description,
            "objects": [
                obj.as_dict()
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

    def as_dict(self):
        return {
            "extensions": [
                {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
                for e in self.extensions.all()
            ],
            "name": self.name,
            "description": self.description,
            "category": self.category.name,
            "difficulty": self.difficulty.name,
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
            "quantity": self.quantity,
            "unit": self.unit.name if self.unit else None,
        }
