from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.armory.models import CurrencyMap, Item, ItemType, Weapon
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.curators_desk.ai import translate_to_english
from apps.homebrew.canon import TRANSLATION_TIMEOUT, promote
from apps.homebrew.forms import CreateRecipeForm
from apps.homebrew.models import (
    exclude_foreign_homebrew,
    exclude_homebrew,
    has_lore,
    lore_plot_of,
    make_lore,
    own_homebrew_q,
)
from apps.horror.models import Quirk, QuirkCategory
from apps.plots.models import Plot
from apps.potions.models import RecipeCategory, RecipeDifficulty
from apps.rules.models import Extension, Foe, FoeAction, FoeType, Lineage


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


class PlotLoreTests(TestCase):
    """Homebrew owned by a master plot: plot lore."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("lore-curator", is_staff=True)
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="lore-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="lore-world", type="w"
        )
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = cls.create_campaign("Source campaign")
        cls.other_campaign = cls.create_campaign("Other campaign")
        cls.master = cls.create_plot("Master")
        cls.other_master = cls.create_plot("Other master")
        cls.campaign_plot = cls.create_plot("Campaign plot", campaign=cls.campaign)
        cls.adopted_plot = cls.create_plot(
            "Adopted plot", campaign=cls.other_campaign, cloned_from=cls.master
        )
        character_fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Mensch"),
            "currency_map": cls.currency,
            "created_by": cls.user,
        }
        cls.npc = Character.objects.create(
            name="Hermit", plot=cls.master, **character_fields
        )
        cls.campaign_npc = Character.objects.create(
            name="Ferryman", plot=cls.campaign_plot, **character_fields
        )
        cls.hero = Character.objects.create(
            name="Hero", campaign=cls.other_campaign, **character_fields
        )
        cls.foe_type = FoeType.objects.create(name_de="Geister")
        cls.lore_foe = make_lore(cls.create_foe("Moorgeist"), cls.master)
        cls.other_lore_foe = make_lore(cls.create_foe("Irrlicht"), cls.other_master)
        cls.campaign_foe = cls.create_foe(
            "Golem", is_homebrew=True, homebrew_campaign=cls.other_campaign
        )
        cls.hero_foe = cls.create_foe(
            "Hund", is_homebrew=True, homebrew_character=cls.hero
        )
        cls.npc_foe = cls.create_foe(
            "Rabe", is_homebrew=True, homebrew_character=cls.npc
        )
        cls.canon_foe = cls.create_foe("Wolf")
        cls.lore_item = make_lore(
            Item.objects.create(
                name_de="Moorlaterne",
                type=ItemType.objects.create(name_de="Werkzeug"),
                weight=1,
                price=1,
                created_by=cls.user,
            ),
            cls.master,
        )

    @classmethod
    def create_campaign(cls, name):
        return Campaign.objects.create(
            name=name,
            created_by=cls.user,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    @classmethod
    def create_plot(cls, name, **fields):
        return Plot.objects.create(
            name=name,
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.user,
            **fields,
        )

    @classmethod
    def create_foe(cls, name, **fields):
        return Foe.objects.create(
            name_de=name, type=cls.foe_type, created_by=cls.user, **fields
        )

    def test_make_lore_gives_the_master_sole_ownership(self):
        foe = self.create_foe(
            "Sumpfhexe", is_homebrew=False, homebrew_campaign=self.campaign
        )

        make_lore(foe, self.master)

        foe.refresh_from_db()
        self.assertTrue(foe.is_homebrew)
        self.assertTrue(foe.is_lore)
        self.assertEqual(foe.homebrew_plot, self.master)
        self.assertIsNone(foe.homebrew_campaign)
        self.assertIsNone(foe.homebrew_character)

    def test_only_masters_own_lore(self):
        for plot in (self.campaign_plot, self.adopted_plot):
            with self.subTest(plot=plot.name):
                foe = self.create_foe("Sumpfhexe", is_homebrew=True)
                with self.assertRaises(ValidationError):
                    make_lore(foe, plot)
                foe.refresh_from_db()
                self.assertIsNone(foe.homebrew_plot)

    def test_validation_rejects_lore_of_a_campaign_plot(self):
        foe = self.create_foe("Sumpfhexe", is_homebrew=True)
        foe.homebrew_plot = self.campaign_plot

        with self.assertRaises(ValidationError) as raised:
            foe.full_clean()
        self.assertIn("homebrew_plot", raised.exception.message_dict)

        foe.homebrew_plot = self.master
        foe.full_clean()

    def test_campaign_and_character_homebrew_never_include_lore(self):
        # Even lore that also names a campaign or character stays the master's.
        Foe.objects.filter(pk=self.lore_foe.pk).update(
            homebrew_campaign=self.other_campaign, homebrew_character=self.hero
        )

        self.assertEqual(
            list(Foe.objects.homebrew(campaign=self.other_campaign)),
            [self.campaign_foe],
        )
        self.assertEqual(
            list(Foe.objects.homebrew(character=self.hero)), [self.hero_foe]
        )
        self.assertNotIn(
            self.lore_foe,
            Foe.objects.filter(own_homebrew_q(self.hero, self.other_campaign)),
        )

    def test_the_master_and_its_npcs_own_its_lore(self):
        self.assertEqual(list(Foe.objects.homebrew(plot=self.master)), [self.lore_foe])
        self.assertEqual(list(Foe.objects.lore(self.master)), [self.lore_foe])
        self.assertCountEqual(
            Foe.objects.homebrew(character=self.npc, plot=lore_plot_of(self.npc)),
            [self.npc_foe, self.lore_foe],
        )
        self.assertCountEqual(Foe.objects.lore(), [self.lore_foe, self.other_lore_foe])
        self.assertFalse(Foe.objects.homebrew(plot=self.campaign_plot).exists())

    def test_lore_is_foreign_to_everyone_but_its_master(self):
        foes = Foe.objects.all()

        self.assertCountEqual(
            exclude_foreign_homebrew(foes, self.hero, self.other_campaign),
            [self.canon_foe, self.campaign_foe, self.hero_foe],
        )
        self.assertCountEqual(
            exclude_foreign_homebrew(foes, self.npc, plot=self.master),
            [self.canon_foe, self.npc_foe, self.lore_foe],
        )
        self.assertNotIn(self.lore_foe, foes.without_homebrew())
        self.assertNotIn(self.lore_foe, exclude_homebrew(foes))

    def test_models_without_lore_pass_through(self):
        self.assertIn(
            self.master,
            exclude_foreign_homebrew(Plot.objects.all(), plot=self.master),
        )
        self.assertFalse(has_lore(Plot))
        self.assertTrue(has_lore(Foe))

    def test_only_npcs_of_a_master_use_its_lore(self):
        self.assertEqual(lore_plot_of(self.npc), self.master)
        self.assertIsNone(lore_plot_of(self.campaign_npc))
        self.assertIsNone(lore_plot_of(self.hero))
        self.assertIsNone(lore_plot_of(None))

    def test_plot_lore_lists_every_lore_model_in_homebrew_tab_order(self):
        lore = self.master.lore()

        self.assertEqual(list(lore)[:2], [Item, Weapon])
        self.assertLess(list(lore).index(Foe), list(lore).index(FoeAction))
        self.assertNotIn(Plot, lore)
        self.assertEqual(list(lore[Item]), [self.lore_item])
        self.assertEqual(list(lore[Foe]), [self.lore_foe])
        self.assertFalse(lore[Quirk].exists())
        self.assertFalse(
            any(queryset.exists() for queryset in self.campaign_plot.lore().values())
        )

    def test_deleting_the_master_deletes_its_lore(self):
        self.master.delete_with_content()

        self.assertFalse(Foe.objects.filter(pk=self.lore_foe.pk).exists())
        self.assertFalse(Item.objects.filter(pk=self.lore_item.pk).exists())
        self.assertTrue(Foe.objects.filter(pk=self.other_lore_foe.pk).exists())
        self.assertTrue(Foe.objects.filter(pk=self.campaign_foe.pk).exists())

    def test_promoting_lore_makes_it_canon(self):
        with patch("apps.homebrew.canon.translate_to_english", return_value={}):
            promote([self.lore_foe], extensions=[self.world], user=self.user)

        self.lore_foe.refresh_from_db()
        self.assertFalse(self.lore_foe.is_homebrew)
        self.assertIsNone(self.lore_foe.homebrew_plot)
        self.assertIn(self.world, self.lore_foe.extensions.all())
