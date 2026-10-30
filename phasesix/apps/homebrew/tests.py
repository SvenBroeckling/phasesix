from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.curators_desk.ai import translate_to_english
from apps.homebrew.canon import TRANSLATION_TIMEOUT, promote
from apps.homebrew.forms import CreateRecipeForm
from apps.horror.models import Quirk, QuirkCategory
from apps.potions.models import RecipeCategory, RecipeDifficulty
from apps.rules.models import Extension, Foe, FoeAction, FoeType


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


class PromoteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("canon-curator")
        cls.user.profile.may_use_ai = True
        cls.user.profile.save()
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="promote-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="promote-world", type="w"
        )
        cls.campaign = Campaign.objects.create(
            name="Promote campaign",
            created_by=cls.user,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.foe = Foe.objects.create(
            name_de="Sumpfhexe",
            name_en="Bog witch",
            short_description_de="Lauert im Schilf.",
            type=FoeType.objects.create(name_de="Hexen"),
            is_homebrew=True,
            keep_as_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.user,
        )
        cls.foe.extensions.add(cls.epoch)
        cls.action = FoeAction.objects.create(
            foe=cls.foe, name_de="Fluch", effect_de="Lähmt ein Ziel."
        )
        cls.quirk = Quirk.objects.create(
            name_de="Abergläubisch",
            category=QuirkCategory.objects.create(name_de="Geist"),
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
        )

    def promote(self):
        return promote([self.foe, self.quirk], extensions=[self.world], user=self.user)

    def test_promoting_keeps_the_object_and_adds_the_extensions(self):
        pk, slug = self.foe.pk, self.foe.slug

        with patch("apps.homebrew.canon.translate_to_english", return_value={}):
            report = self.promote()

        foe = Foe.objects.get(pk=pk)
        self.assertFalse(foe.is_homebrew)
        self.assertFalse(foe.keep_as_homebrew)
        self.assertEqual(foe.slug, slug)
        self.assertEqual(foe.homebrew_campaign, self.campaign)
        self.assertEqual(foe.created_by, self.user)
        self.assertCountEqual(foe.extensions.all(), [self.epoch, self.world])
        self.quirk.refresh_from_db()
        self.assertFalse(self.quirk.is_homebrew)
        self.assertEqual(report.promoted, [self.foe, self.quirk])

    def test_one_call_translates_the_empty_english_texts_with_child_rows(self):
        def translate(payload, timeout=None):
            return {key: f"EN {german}" for key, german in payload.items()}

        with patch(
            "apps.homebrew.canon.translate_to_english", side_effect=translate
        ) as translator:
            report = self.promote()

        translator.assert_called_once()
        self.assertEqual(
            set(translator.call_args.args[0]),
            {
                f"rules.foe:{self.foe.pk}:short_description",
                f"rules.foeaction:{self.action.pk}:name",
                f"rules.foeaction:{self.action.pk}:effect",
                f"horror.quirk:{self.quirk.pk}:name",
            },
        )
        self.foe.refresh_from_db()
        self.action.refresh_from_db()
        self.assertEqual(self.foe.name_en, "Bog witch")
        self.assertEqual(self.foe.short_description_en, "EN Lauert im Schilf.")
        self.assertEqual(self.action.effect_en, "EN Lähmt ein Ziel.")
        self.assertEqual(report.translated, 4)
        self.assertEqual(report.untranslated, [])

    def test_a_missing_answer_leaves_its_object_untranslated(self):
        answer = {f"horror.quirk:{self.quirk.pk}:name": "Superstitious"}
        with patch("apps.homebrew.canon.translate_to_english", return_value=answer):
            report = self.promote()

        self.assertEqual(report.translated, 1)
        self.assertEqual(report.untranslated, [self.foe])
        self.assertEqual(report.reason, "")

    def test_the_batched_call_has_its_own_timeout(self):
        with patch("apps.curators_desk.ai.get_client") as get_client:
            client = get_client.return_value.with_options.return_value
            client.responses.create.return_value.output_text = "{}"
            self.promote()

        get_client.return_value.with_options.assert_called_once_with(
            timeout=TRANSLATION_TIMEOUT
        )
        client.responses.create.assert_called_once()

    def test_the_curators_desk_keeps_the_client_default(self):
        with patch("apps.curators_desk.ai.get_client") as get_client:
            get_client.return_value.responses.create.return_value.output_text = "{}"
            translate_to_english({"name_de": "Fluch"})

        get_client.return_value.with_options.assert_not_called()
        get_client.return_value.responses.create.assert_called_once()
