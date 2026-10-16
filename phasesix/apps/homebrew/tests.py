from types import SimpleNamespace

from django.contrib.auth.models import User
from django.test import TestCase

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.homebrew.forms import CreateRecipeForm
from apps.potions.models import RecipeCategory, RecipeDifficulty
from apps.rules.models import Extension


class CreateRecipeFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("recipe-gm")
        cls.campaign = Campaign.objects.create(
            name="Recipe campaign",
            created_by=cls.user,
            world_extension=Extension.objects.create(
                name_de="World", identifier="recipe-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="recipe-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.category = RecipeCategory.objects.create(name_de="Potions")
        cls.difficulty = RecipeDifficulty.objects.create(name_de="Easy")

    def test_saving_for_a_campaign_adds_the_recipe_to_the_campaign(self):
        form = CreateRecipeForm(
            data={
                "name_de": "Healing draught",
                "category": self.category.pk,
                "difficulty": self.difficulty.pk,
                "expected_amount": 1,
            },
            character=None,
            campaign=self.campaign,
            request=SimpleNamespace(user=self.user, POST={}),
        )
        self.assertTrue(form.is_valid(), form.errors)

        recipe = form.save()

        self.assertTrue(recipe.is_homebrew)
        self.assertEqual(recipe.homebrew_campaign, self.campaign)
        self.assertEqual(
            list(self.campaign.campaignrecipe_set.values_list("recipe", flat=True)),
            [recipe.pk],
        )
        self.assertFalse(self.campaign.campaignfoe_set.exists())
