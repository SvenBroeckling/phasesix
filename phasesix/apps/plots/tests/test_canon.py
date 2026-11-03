from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import translation
from django.utils.html import strip_tags

from apps.armory.models import CurrencyMap, Item, ItemType, Weapon, WeaponType
from apps.campaigns.models import Campaign, CampaignRecipe
from apps.characters.models import Character, Pronoun
from apps.homebrew.models import HomebrewModel, make_lore
from apps.horror.models import Quirk, QuirkCategory
from apps.magic.models import BaseSpell, SpellOrigin, SpellType, SpellVariant
from apps.plots.canon import NPC_RELATIONS, flatten, foreign_homebrew, plot_homebrew
from apps.plots.lore import canon_from_plot, canon_to_lore_plan, turn_canon_into_lore
from apps.plots.models import Plot, PlotElement, PlotElementFoe
from apps.potions.models import Recipe, RecipeCategory, RecipeDifficulty
from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeAction,
    FoeType,
    Lineage,
    Template,
    TemplateCategory,
)
from apps.table.models import Table, TableObject
from apps.table.sources import campaign_foes
from apps.worlds.models import Language, LanguageGroup

TRANSLATOR = "apps.homebrew.canon.translate_to_english"


def echo_english(payload, timeout=None):
    """A stand-in for the AI: every German text, marked as English."""
    return {key: f"EN {german}" for key, german in payload.items()}


def page_text(response):
    """The response's text without tags, its whitespace collapsed as a browser shows it."""
    return " ".join(strip_tags(response.content.decode()).split())


class CanonTestCase(TestCase):
    """A campaign plot whose elements, table and NPCs use homebrew."""

    @classmethod
    def setUpTestData(cls):
        cls.game_master = User.objects.create_user("canon-gm", is_staff=True)
        cls.game_master.profile.may_use_ai = True
        cls.game_master.profile.save()
        cls.player = User.objects.create_user("canon-player")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="canon-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="Moorland", identifier="canon-world", type="w"
        )
        cls.plot_extension = Extension.objects.create(
            name_de="Plot extension", identifier="canon-plot-x", type="x"
        )
        cls.campaign = cls.create_campaign("Source campaign", cls.game_master)
        cls.plot = Plot.objects.create(
            name="Source plot",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        cls.plot.extensions.add(cls.plot_extension)
        cls.element = PlotElement.objects.create(plot=cls.plot, name="Act one")
        cls.foe_type = FoeType.objects.create(name_de="Geister")

        # Foes: on an element, in the holding element, canon, and unused.
        cls.foe = cls.brew_foe("Moorgeist")
        FoeAction.objects.create(
            foe=cls.foe, name_de="Heulen", effect_de="Erschreckt alle."
        )
        cls.element.foes.add(cls.foe)
        cls.held_foe = cls.brew_foe("Irrlicht")
        cls.plot.get_or_create_holding_element().foes.add(cls.held_foe)
        cls.canon_foe = Foe.objects.create(name_de="Wolf", type=cls.foe_type)
        cls.element.foes.add(cls.canon_foe)
        cls.unused_foe = cls.brew_foe("Ungenutzt")

        # An NPC carrying homebrew of every kind, and a pet.
        pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        cls.character_fields = {
            "pronoun": pronoun,
            "lineage": Lineage.objects.create(name_de="Mensch"),
            "currency_map": cls.currency,
        }
        cls.npc = Character.objects.create(
            name="Hermit",
            plot=cls.plot,
            created_by=cls.game_master,
            **cls.character_fields,
        )
        cls.element.npc.add(cls.npc)
        brewed = {
            "is_homebrew": True,
            "homebrew_campaign": cls.campaign,
        }
        cls.item = Item.objects.create(
            name_de="Moorlaterne",
            type=ItemType.objects.create(name_de="Werkzeug"),
            weight=1,
            price=1,
            created_by=cls.game_master,
            **brewed,
        )
        cls.npc.characteritem_set.create(item=cls.item)
        cls.weapon = Weapon.objects.create(
            name_de="Torfspaten",
            type=WeaponType.objects.create(name_de="Klingen"),
            weight=1,
            price=1,
            created_by=cls.game_master,
            **brewed,
        )
        cls.npc.characterweapon_set.create(weapon=cls.weapon)
        cls.spell = BaseSpell.objects.create(
            name_de="Nebelruf",
            rules_de="Nebel zieht auf.",
            type=SpellType.objects.create(
                name_de="Fluch",
                reference_attribute=Attribute.objects.create(
                    name_de="Geist", identifier="canon-mind", kind="per"
                ),
            ),
            variant=SpellVariant.objects.create(name_de="Angriff"),
            origin=SpellOrigin.objects.create(name_de="Arkan"),
            spell_point_cost=1,
            created_by=cls.game_master,
            **brewed,
        )
        cls.npc.characterspell_set.create(spell=cls.spell)
        category = TemplateCategory.objects.create(name_de="Handwerk")
        cls.template = Template.objects.create(
            name_de="Torfstecher",
            category=category,
            created_by=cls.game_master,
            **brewed,
        )
        cls.npc.charactertemplate_set.create(template=cls.template)
        cls.occupation = Template.objects.create(
            name_de="Fährmann",
            category=category,
            created_by=cls.game_master,
            **brewed,
        )
        cls.npc.contact_set.create(name="Ferryman", occupation=cls.occupation)
        cls.quirk = Quirk.objects.create(
            name_de="Wasserscheu",
            category=QuirkCategory.objects.create(name_de="Geist"),
            **brewed,
        )
        cls.npc.characterquirk_set.create(quirk=cls.quirk)
        cls.language = Language.objects.create(
            name_de="Moorisch",
            country_name_de="Moor",
            amount_of_people_speaking=1,
            group=LanguageGroup.objects.create(name_de="Alte Sprachen"),
            **brewed,
        )
        cls.npc.characterlanguage_set.create(language=cls.language)
        cls.pet_foe = cls.brew_foe("Rabe")
        cls.npc.characterfoe_set.create(foe=cls.pet_foe)

        # A player character's pet, on the campaign table with a foe token.
        cls.hero = Character.objects.create(
            name="Hero",
            campaign=cls.campaign,
            created_by=cls.player,
            **cls.character_fields,
        )
        cls.hero_pet_foe = cls.brew_foe("Hund")
        hero_pet = cls.hero.characterfoe_set.create(foe=cls.hero_pet_foe)
        cls.table = Table.objects.create(campaign=cls.campaign, name="Table")
        cls.token_foe = cls.brew_foe("Golem")
        TableObject.objects.create(
            table=cls.table, kind=TableObject.KIND_TOKEN, foe=cls.token_foe
        )
        TableObject.objects.create(
            table=cls.table, kind=TableObject.KIND_TOKEN, character_foe=hero_pet
        )

    @classmethod
    def create_campaign(cls, name, game_master):
        return Campaign.objects.create(
            name=name,
            created_by=game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    def master_as_canon(self, table=None, **kwargs):
        """Master the plot, picking all of its homebrew as world canon."""
        homebrew = flatten(plot_homebrew(self.plot, table))
        return self.plot.make_master(self.game_master, canon=homebrew, **kwargs)

    @classmethod
    def brew_foe(cls, name):
        return Foe.objects.create(
            name_de=name,
            type=cls.foe_type,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.game_master,
        )


class PlotHomebrewTests(CanonTestCase):
    def test_finds_all_homebrew_the_plot_uses_by_type(self):
        found = plot_homebrew(self.plot, self.table)

        self.assertEqual(
            list(found),
            [Item, Weapon, BaseSpell, Template, Quirk, Language, Foe],
        )
        self.assertEqual(found[Item], [self.item])
        self.assertEqual(found[Weapon], [self.weapon])
        self.assertEqual(found[BaseSpell], [self.spell])
        self.assertEqual(found[Template], [self.template, self.occupation])
        self.assertEqual(found[Quirk], [self.quirk])
        self.assertEqual(found[Language], [self.language])
        self.assertEqual(
            found[Foe], [self.foe, self.held_foe, self.pet_foe, self.token_foe]
        )

    def test_leaves_out_canon_unused_and_player_pet_foes(self):
        foes = plot_homebrew(self.plot, self.table)[Foe]

        self.assertNotIn(self.canon_foe, foes)
        self.assertNotIn(self.unused_foe, foes)
        self.assertNotIn(self.hero_pet_foe, foes)

    def test_the_campaign_table_counts_only_when_it_is_mastered_too(self):
        self.assertNotIn(self.token_foe, plot_homebrew(self.plot)[Foe])

    def test_a_masters_own_table_counts(self):
        master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.game_master,
            homebrew_campaign=self.campaign,
        )
        TableObject.objects.create(
            table=Table.objects.create(plot=master, name="Master table"),
            kind=TableObject.KIND_TOKEN,
            foe=self.token_foe,
        )

        self.assertEqual(plot_homebrew(master), {Foe: [self.token_foe]})

    def test_unassigned_npcs_count(self):
        drifter = Character.objects.create(
            name="Drifter",
            plot=self.plot,
            created_by=self.game_master,
            **self.character_fields,
        )
        drifter.characterfoe_set.create(foe=self.unused_foe)

        self.assertIn(self.unused_foe, plot_homebrew(self.plot)[Foe])

    def test_a_masters_lore_is_its_own_and_other_masters_lore_foreign(self):
        master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.game_master,
            homebrew_campaign=self.campaign,
        )
        other_master = Plot.objects.create(
            name="Other master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.game_master,
        )
        lore = make_lore(self.brew_foe("Seelenfresser"), master)
        # Lore that still names the source campaign is no orphan or campaign homebrew.
        foreign = make_lore(self.brew_foe("Fremdgeist"), other_master)
        Foe.objects.filter(pk=foreign.pk).update(homebrew_campaign=self.campaign)
        element = PlotElement.objects.create(plot=master, name="Act one")
        element.foes.add(lore, foreign)
        self.element.foes.add(lore, foreign)

        self.assertEqual(plot_homebrew(master), {Foe: [lore]})
        self.assertEqual(foreign_homebrew(master), {Foe: [foreign]})
        self.assertNotIn(lore, plot_homebrew(self.plot)[Foe])
        self.assertNotIn(foreign, plot_homebrew(self.plot)[Foe])
        self.assertIn(lore, foreign_homebrew(self.plot)[Foe])

    def test_npc_relations_cover_what_character_clone_copies(self):
        """Every relation of a character to homebrew is followed, or not copied."""
        not_copied = {
            "plot",
            "clones__entity",
            "clones__lineage",
            "clones__plot",
            "tableobject__foe",
            "vehicle_effects_applied__vehicle",
        }

        def homebrew(field):
            model = field.related_model
            return isinstance(model, type) and issubclass(model, HomebrewModel)

        paths = set()
        for field in Character._meta.get_fields():
            if field.many_to_one and homebrew(field):
                paths.add(field.name)
            elif field.one_to_many and not homebrew(field):
                paths.update(
                    f"{field.name}__{target.name}"
                    for target in field.related_model._meta.get_fields()
                    if (target.many_to_one or target.many_to_many) and homebrew(target)
                )

        self.assertEqual(paths - not_copied, set(NPC_RELATIONS))


class MasteringCanonTests(CanonTestCase):
    @patch(TRANSLATOR, side_effect=echo_english)
    def test_mastering_makes_the_homebrew_canon_in_place(self, translator):
        self.foe.extensions.add(self.epoch)
        self.foe.keep_as_homebrew = True
        self.foe.save()
        slug = self.foe.slug

        master = self.master_as_canon(table=self.table, with_table=True)

        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertFalse(self.foe.keep_as_homebrew)
        self.assertEqual(self.foe.slug, slug)
        self.assertEqual(self.foe.homebrew_campaign, self.campaign)
        self.assertEqual(self.foe.created_by, self.game_master)
        self.assertCountEqual(self.foe.extensions.all(), [self.epoch, self.world])
        self.assertFalse(self.plot_extension.foe_set.exists())
        self.assertEqual(master.plotelement_set.get(name="Act one").foes.count(), 2)
        self.assertCountEqual(
            master.canon.promoted,
            [
                self.item,
                self.weapon,
                self.spell,
                self.template,
                self.occupation,
                self.quirk,
                self.language,
                self.foe,
                self.held_foe,
                self.pet_foe,
                self.token_foe,
            ],
        )
        for model in (Item, Weapon, BaseSpell, Template, Quirk, Language, Foe):
            with self.subTest(model=model.__name__):
                self.assertFalse(
                    model.objects.filter(
                        pk__in=[
                            obj.pk
                            for obj in master.canon.promoted
                            if isinstance(obj, model)
                        ],
                        is_homebrew=True,
                    ).exists()
                )
        self.unused_foe.refresh_from_db()
        self.hero_pet_foe.refresh_from_db()
        self.assertTrue(self.unused_foe.is_homebrew)
        self.assertTrue(self.hero_pet_foe.is_homebrew)

    def test_one_ai_call_fills_only_the_empty_english_texts(self):
        self.foe.name_en = "Moor ghost"
        self.foe.save()
        action = self.foe.foeaction_set.get()
        depth = len(connection.atomic_blocks)
        calls = []

        def translate(payload, timeout=None):
            calls.append((payload, len(connection.atomic_blocks)))
            return {**echo_english(payload), f"rules.foe:{self.foe.pk}:name": "AI"}

        with patch(TRANSLATOR, side_effect=translate):
            master = self.master_as_canon()

        [(payload, translated_at)] = calls
        self.assertEqual(translated_at, depth, "translated inside the transaction")
        self.assertNotIn(f"rules.foe:{self.foe.pk}:name", payload)
        self.assertNotIn(f"rules.foe:{self.foe.pk}:short_description", payload)
        self.assertEqual(
            payload[f"rules.foeaction:{action.pk}:effect"], "Erschreckt alle."
        )
        self.assertEqual(payload[f"armory.item:{self.item.pk}:name"], "Moorlaterne")
        self.foe.refresh_from_db()
        action.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.foe.name_en, "Moor ghost")
        self.assertEqual(action.name_en, "EN Heulen")
        self.assertEqual(action.effect_en, "EN Erschreckt alle.")
        self.assertEqual(self.item.name_en, "EN Moorlaterne")
        self.assertEqual(master.canon.translated, len(payload))
        self.assertEqual(master.canon.untranslated, [])

    def test_too_long_english_is_cut_to_the_field(self):
        with patch(
            TRANSLATOR, return_value={f"rules.foe:{self.foe.pk}:name": "x" * 500}
        ):
            self.master_as_canon()

        self.foe.refresh_from_db()
        self.assertEqual(self.foe.name_en, "x" * 120)

    def test_without_ai_nothing_is_sent_and_the_report_says_so(self):
        self.game_master.profile.may_use_ai = False
        self.game_master.profile.save()

        with patch(TRANSLATOR) as translator:
            master = self.master_as_canon()

        translator.assert_not_called()
        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertFalse(self.foe.name_en)
        self.assertIn(self.foe, master.canon.untranslated)
        with translation.override("en"):
            self.assertIn("not enabled", str(master.canon.reason))

    def test_an_ai_failure_does_not_fail_mastering(self):
        with patch(TRANSLATOR, side_effect=RuntimeError("API down")):
            with self.assertLogs("apps.homebrew.canon", "ERROR"):
                master = self.master_as_canon()

        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertFalse(self.foe.name_en)
        self.assertIn(self.foe, master.canon.untranslated)
        with translation.override("en"):
            self.assertEqual(str(master.canon.reason), "The AI translation failed.")

    @patch(TRANSLATOR, side_effect=echo_english)
    def test_campaigns_playing_the_master_keep_the_foe(self, translator):
        """After its campaign is deleted, and after unlinking it from the plot."""
        master = self.master_as_canon()
        other_gm = User.objects.create_user("canon-other-gm")
        other = self.create_campaign("Other campaign", other_gm)
        master.clone(campaign=other, owner=other_gm)

        self.campaign.delete()

        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertIsNone(self.foe.homebrew_campaign)
        self.assertIn(self.foe, campaign_foes(other))
        PlotElementFoe.objects.filter(plotelement__plot__campaign=other).delete()
        self.assertIn(self.foe, campaign_foes(other))
        self.assertIn(self.pet_foe, campaign_foes(other))


class MasteringDialogTests(CanonTestCase):
    def master_url(self):
        return reverse("plots:master_plot", kwargs={"pk": self.plot.pk})

    def test_the_dialog_lists_the_homebrew_by_type(self):
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url(), HTTP_ACCEPT_LANGUAGE="en")

        text = page_text(response)
        self.assertContains(response, "data-master-canon")
        self.assertIn("World canon becomes canon content of Moorland", text)
        self.assertIn(
            "Foes Moorgeist Plot lore World canon Irrlicht Plot lore World canon "
            "Rabe Plot lore World canon",
            text,
        )
        self.assertIn("Templates Torfstecher Plot lore World canon Fährmann", text)
        self.assertIn("Only if the table is mastered too: Foes Golem", text)
        # One plot lore / world canon choice per object, plot lore checked.
        self.assertContains(response, 'value="canon"', count=11)
        self.assertContains(response, 'value="lore"', count=11)
        self.assertContains(
            response,
            f'name="homebrew-rules-foe-{self.foe.pk}" value="lore"',
        )
        self.assertNotContains(response, "Ungenutzt")
        self.assertNotContains(response, "data-master-canon-foreign")
        self.assertNotContains(response, "data-canon-reviewed")
        self.assertContains(
            response,
            "Missing English texts of what becomes world canon are translated by AI.",
        )

    def test_the_dialog_flags_what_a_curator_reviewed(self):
        self.foe.keep_as_homebrew = True
        self.foe.save()
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url(), HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "data-canon-reviewed", count=1)
        self.assertIn("Moorgeist (reviewed, stays homebrew)", page_text(response))

    def test_the_dialog_says_when_english_stays_empty(self):
        self.game_master.profile.may_use_ai = False
        self.game_master.profile.save()
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url(), HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "AI translation is not enabled for your account.")

    def test_mastering_makes_plot_lore_by_default(self):
        self.client.force_login(self.game_master)

        with patch(TRANSLATOR) as translator:
            response = self.client.post(
                self.master_url(),
                {"name": "Moor master", "reset_visibility": "on"},
                follow=True,
                HTTP_ACCEPT_LANGUAGE="en",
            )

        translator.assert_not_called()
        self.assertContains(response, "Master created and published")
        self.assertContains(
            response, "10 homebrew objects became plot lore of the master."
        )
        self.assertNotContains(response, "became canon content")
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        self.assertEqual(self.foe.homebrew_campaign, self.campaign)
        master = Plot.objects.templates().get()
        self.assertEqual(len([o for q in master.lore().values() for o in q]), 10)

    def test_mastering_reports_what_became_canon(self):
        self.client.force_login(self.game_master)

        with patch(TRANSLATOR, return_value={}):
            response = self.client.post(
                self.master_url(),
                {
                    "name": "Moor master",
                    "reset_visibility": "on",
                    f"homebrew-rules-foe-{self.foe.pk}": "canon",
                    f"homebrew-armory-item-{self.item.pk}": "canon",
                },
                follow=True,
                HTTP_ACCEPT_LANGUAGE="en",
            )

        self.assertContains(response, "2 homebrew objects became canon content.")
        self.assertContains(
            response, "8 homebrew objects became plot lore of the master."
        )
        self.assertContains(response, "Still without English: Moorlaterne,")
        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.held_foe.refresh_from_db()
        self.assertTrue(self.held_foe.is_homebrew)

    def test_a_choice_must_be_lore_or_canon(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.master_url(),
            {"name": "Moor master", f"homebrew-rules-foe-{self.foe.pk}": "steal"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Plot.objects.templates().exists())

    def test_only_the_staff_game_master_may_master(self):
        staff = User.objects.create_user("canon-staff", is_staff=True)
        for user in (staff, self.player):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.post(self.master_url(), {"name": "Stolen"})
                self.assertEqual(response.status_code, 403)
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        self.assertFalse(Plot.objects.templates().exists())

    @patch(TRANSLATOR, side_effect=echo_english)
    def test_the_homebrew_tab_marks_canon_objects(self, translator):
        master = self.master_as_canon()
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "homebrew"},
            ),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(
            response, "data-canon-badge", count=len(master.canon.promoted)
        )
        self.assertContains(response, "Ungenutzt")


class ForeignHomebrewTests(CanonTestCase):
    """Homebrew of other campaigns and characters stays theirs; orphans don't."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        other = cls.create_campaign("Other campaign", cls.game_master)
        # The game master's character in another campaign, with its homebrew,
        # copied into the plot as an NPC: the copy links the same objects.
        hero = Character.objects.create(
            name="Wanderer",
            campaign=other,
            created_by=cls.game_master,
            **cls.character_fields,
        )
        cls.other_item = Item.objects.create(
            name_de="Fremde Laterne",
            type=cls.item.type,
            weight=1,
            price=1,
            is_homebrew=True,
            homebrew_campaign=other,
            homebrew_character=hero,
            created_by=cls.game_master,
        )
        hero.characteritem_set.create(item=cls.other_item)
        cls.private_quirk = Quirk.objects.create(
            name_de="Heimweh",
            category=cls.quirk.category,
            is_homebrew=True,
            homebrew_character=hero,
        )
        hero.characterquirk_set.create(quirk=cls.private_quirk)
        cls.element.npc.add(hero.clone(plot=cls.plot, created_by=cls.game_master))
        cls.other_foe = Foe.objects.create(
            name_de="Fremder Geist",
            type=cls.foe_type,
            is_homebrew=True,
            homebrew_campaign=other,
            created_by=cls.game_master,
        )
        cls.orphan_foe = Foe.objects.create(
            name_de="Verwaist", type=cls.foe_type, is_homebrew=True
        )
        cls.element.foes.add(cls.other_foe, cls.orphan_foe)

    def test_only_the_plots_own_and_orphaned_homebrew_becomes_canon(self):
        found = plot_homebrew(self.plot)

        self.assertNotIn(self.other_item, found[Item])
        self.assertNotIn(self.private_quirk, found[Quirk])
        self.assertNotIn(self.other_foe, found[Foe])
        self.assertIn(self.orphan_foe, found[Foe])
        self.assertEqual(
            foreign_homebrew(self.plot),
            {
                Item: [self.other_item],
                Quirk: [self.private_quirk],
                Foe: [self.other_foe],
            },
        )

    @patch(TRANSLATOR, side_effect=echo_english)
    def test_mastering_leaves_foreign_homebrew_as_it_is(self, translator):
        master = self.master_as_canon()

        for obj in (self.other_item, self.private_quirk, self.other_foe):
            with self.subTest(obj=str(obj)):
                obj.refresh_from_db()
                self.assertTrue(obj.is_homebrew)
                self.assertNotIn(obj, master.canon.promoted)
        self.assertFalse(self.other_item.extensions.exists())
        self.assertEqual(self.other_foe.homebrew_campaign.name, "Other campaign")
        self.assertIn(
            self.other_foe, master.plotelement_set.get(name="Act one").foes.all()
        )
        self.orphan_foe.refresh_from_db()
        self.assertFalse(self.orphan_foe.is_homebrew)
        self.assertEqual(list(self.orphan_foe.extensions.all()), [self.world])

    def test_the_dialog_warns_about_foreign_homebrew(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse("plots:master_plot", kwargs={"pk": self.plot.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertIn(
            "3 objects stay homebrew of another campaign or character: "
            "Fremde Laterne, Heimweh, Fremder Geist",
            page_text(response),
        )
        self.assertIn(
            "World canon becomes canon content of Moorland", page_text(response)
        )


class MakeHomebrewCanonAdminTests(CanonTestCase):
    def test_the_admin_action_makes_an_existing_masters_homebrew_canon(self):
        """A master made before mastering promoted anything."""
        admin = User.objects.create_superuser("canon-admin")
        master = Plot.objects.create(
            name="Old master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=admin,
            homebrew_campaign=self.campaign,
        )
        PlotElement.objects.create(plot=master, name="Start").foes.add(self.foe)
        hermit = Character.objects.create(
            name="Old hermit", plot=master, created_by=admin, **self.character_fields
        )
        hermit.characteritem_set.create(item=self.item)
        # Brewed for the master's own NPC: it has no campaign.
        hermit_quirk = Quirk.objects.create(
            name_de="Eigenbrötler",
            category=self.quirk.category,
            is_homebrew=True,
            homebrew_character=hermit,
        )
        hermit.characterquirk_set.create(quirk=hermit_quirk)
        self.client.force_login(admin)

        with patch(TRANSLATOR) as translator:
            response = self.client.post(
                reverse("admin:plots_plot_changelist"),
                {
                    "action": "make_homebrew_canon",
                    "_selected_action": [master.pk, self.plot.pk],
                },
                follow=True,
                HTTP_ACCEPT_LANGUAGE="en",
            )

        translator.assert_not_called()  # the admin may not use AI
        self.assertContains(response, "3 homebrew objects became canon content.")
        self.foe.refresh_from_db()
        self.item.refresh_from_db()
        self.held_foe.refresh_from_db()
        hermit_quirk.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertFalse(self.item.is_homebrew)
        self.assertFalse(hermit_quirk.is_homebrew)
        self.assertIn(self.world, self.foe.extensions.all())
        self.assertIn(self.world, self.item.extensions.all())
        self.assertTrue(self.held_foe.is_homebrew, "the campaign plot is no master")


class MasteringLoreTests(CanonTestCase):
    def test_mastering_copies_the_homebrew_into_plot_lore(self):
        with patch(TRANSLATOR) as translator:
            master = self.plot.make_master(self.game_master, with_table=True)

        translator.assert_not_called()
        self.assertEqual(master.canon.promoted, [])
        lore = master.lore()
        lore_foes = list(lore[Foe])
        self.assertEqual(len(lore_foes), 4)
        for copy in lore_foes:
            self.assertTrue(copy.is_lore)
            self.assertIsNone(copy.homebrew_campaign)
        ghost = lore[Foe].get(name_de="Moorgeist")
        self.assertEqual(ghost.copied_from, self.foe)
        self.assertEqual(ghost.foeaction_set.get().name_de, "Heulen")
        # The campaign keeps its originals and links them.
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        self.assertEqual(self.foe.homebrew_campaign, self.campaign)
        self.assertIn(self.foe, self.element.foes.all())
        # The master links only its copies.
        self.assertCountEqual(
            Foe.objects.filter(plotelement__plot=master),
            [ghost, lore[Foe].get(name_de="Irrlicht"), self.canon_foe],
        )
        hermit = master.plot_npc_set.get(name="Hermit")
        self.assertEqual(hermit.characteritem_set.get().item, lore[Item].get())
        self.assertEqual(
            hermit.contact_set.get().occupation.copied_from, self.occupation
        )
        self.assertEqual(
            hermit.characterfoe_set.get().foe, lore[Foe].get(name_de="Rabe")
        )
        token = TableObject.objects.get(table__plot=master, foe__isnull=False)
        self.assertEqual(token.foe, lore[Foe].get(name_de="Golem"))

    @patch(TRANSLATOR, side_effect=echo_english)
    def test_chosen_objects_become_canon_and_the_rest_lore(self, translator):
        master = self.plot.make_master(self.game_master, canon=[self.foe])

        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertEqual(master.canon.promoted, [self.foe])
        self.assertIn(self.foe, Foe.objects.filter(plotelement__plot=master))
        self.assertFalse(master.lore()[Foe].filter(copied_from=self.foe).exists())
        self.assertTrue(master.lore()[Foe].filter(copied_from=self.held_foe).exists())

    def test_the_admin_action_masters_as_plot_lore(self):
        admin = User.objects.create_superuser("lore-admin")
        self.client.force_login(admin)

        response = self.client.post(
            reverse("admin:plots_plot_changelist"),
            {"action": "make_masters", "_selected_action": [self.plot.pk]},
            follow=True,
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "became plot lore of the master.")
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        master = Plot.objects.templates().get()
        self.assertTrue(master.lore()[Foe].exists())


class CanonToLoreTests(CanonTestCase):
    """A master made canon of the campaign's homebrew, then canon turned back into lore."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with patch(TRANSLATOR, side_effect=echo_english):
            homebrew = flatten(plot_homebrew(cls.plot))
            cls.master = cls.plot.make_master(cls.game_master, canon=homebrew)
        cls.adopter_gm = User.objects.create_user("lore-adopter")
        cls.adopter = cls.create_campaign("Adopter", cls.adopter_gm)
        cls.adopted = cls.master.clone(campaign=cls.adopter, owner=cls.adopter_gm)
        cls.adopter_table = Table.objects.create(campaign=cls.adopter, name="Moor")
        TableObject.objects.create(
            table=cls.adopter_table, kind=TableObject.KIND_TOKEN, foe=cls.foe
        )
        # Someone else took the lantern from canon.
        cls.stranger = cls.create_campaign("Stranger", cls.player)
        Character.objects.create(
            name="Stranger",
            campaign=cls.stranger,
            created_by=cls.player,
            **cls.character_fields,
        ).characteritem_set.create(item=cls.item)

    def test_the_master_lists_canon_from_its_source_campaign(self):
        found = canon_from_plot(self.master)

        self.assertIn(self.foe, found[Foe])
        self.assertIn(self.item, found[Item])
        self.assertNotIn(self.canon_foe, found[Foe])

    def test_the_plan_says_what_stays_canon(self):
        plan = canon_to_lore_plan(self.master, [self.foe, self.item])

        self.assertEqual(plan["adopters"], [self.adopted])
        stays = {entry["object"]: entry["stays_canon"] for entry in plan["objects"]}
        self.assertEqual(stays, {self.foe: False, self.item: True})

    def test_turning_canon_into_lore(self):
        turn_canon_into_lore(self.master, [self.foe, self.item])

        lore_foe = self.master.lore()[Foe].get(copied_from=self.foe)
        lore_item = self.master.lore()[Item].get(copied_from=self.item)
        self.assertIn(lore_foe, Foe.objects.filter(plotelement__plot=self.master))
        hermit = self.master.plot_npc_set.get(name="Hermit")
        self.assertEqual(hermit.characteritem_set.get().item, lore_item)
        # The adopter links its own copies of the new lore.
        adopter_foe = Foe.objects.get(
            homebrew_campaign=self.adopter, copied_from=lore_foe
        )
        self.assertTrue(adopter_foe.keep_as_homebrew)
        self.assertEqual(adopter_foe.created_by, self.adopter_gm)
        self.assertIn(adopter_foe, Foe.objects.filter(plotelement__plot=self.adopted))
        self.assertEqual(
            self.adopter_table.tableobject_set.get(foe__isnull=False).foe, adopter_foe
        )
        adopted_hermit = self.adopted.plot_npc_set.get(name="Hermit")
        self.assertEqual(
            adopted_hermit.characteritem_set.get().item.copied_from, lore_item
        )
        # The foe returns to its campaign; the lantern stays canon for the stranger.
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        self.assertTrue(self.foe.keep_as_homebrew)
        self.assertEqual(self.foe.homebrew_campaign, self.campaign)
        self.assertIn(self.foe, self.element.foes.all())
        self.item.refresh_from_db()
        self.assertFalse(self.item.is_homebrew)
        self.assertEqual(
            Character.objects.get(name="Stranger").characteritem_set.get().item,
            self.item,
        )
        self.assertNotIn(self.foe, canon_from_plot(self.master).get(Foe, []))

    def test_adopters_recipes_and_forbidden_templates_follow_the_copies(self):
        recipe = Recipe.objects.create(
            name_de="Moortrank",
            category=RecipeCategory.objects.create(name_de="Tränke"),
            difficulty=RecipeDifficulty.objects.create(name_de="Leicht"),
            expected_amount=1,
            homebrew_campaign=self.campaign,
        )
        hermit = self.master.plot_npc_set.get(name="Hermit")
        hermit.characterrecipe_set.create(recipe=recipe)
        CampaignRecipe.objects.create(campaign=self.adopter, recipe=recipe)
        self.adopter.forbidden_templates.add(self.template)
        plan = canon_to_lore_plan(self.master, [recipe, self.template])
        self.assertFalse(any(entry["stays_canon"] for entry in plan["objects"]))

        turn_canon_into_lore(self.master, [recipe, self.template])

        recipe_copy = Recipe.objects.get(homebrew_campaign=self.adopter)
        template_copy = Template.objects.get(homebrew_campaign=self.adopter)
        self.assertEqual(
            CampaignRecipe.objects.get(campaign=self.adopter).recipe, recipe_copy
        )
        self.assertEqual(list(self.adopter.forbidden_templates.all()), [template_copy])
        recipe.refresh_from_db()
        self.template.refresh_from_db()
        self.assertTrue(recipe.is_homebrew)
        self.assertTrue(self.template.is_homebrew)
        # Nothing of the adopter links the source campaign's homebrew.
        self.assertFalse(
            CampaignRecipe.objects.filter(campaign=self.adopter, recipe=recipe).exists()
        )
        self.assertNotIn(self.template, self.adopter.forbidden_templates.all())

    def test_other_campaigns_recipes_keep_the_original_canon(self):
        recipe = Recipe.objects.create(
            name_de="Moortrank",
            category=RecipeCategory.objects.create(name_de="Tränke"),
            difficulty=RecipeDifficulty.objects.create(name_de="Leicht"),
            expected_amount=1,
            homebrew_campaign=self.campaign,
        )
        self.master.plot_npc_set.get(name="Hermit").characterrecipe_set.create(
            recipe=recipe
        )
        CampaignRecipe.objects.create(campaign=self.stranger, recipe=recipe)

        turn_canon_into_lore(self.master, [recipe])

        recipe.refresh_from_db()
        self.assertFalse(recipe.is_homebrew)
        self.assertEqual(
            CampaignRecipe.objects.get(campaign=self.stranger).recipe, recipe
        )


class AdoptionCopiesTests(CanonTestCase):
    def test_adopted_copies_are_reviewed_and_written_by_the_adopting_gm(self):
        master = self.plot.make_master(self.game_master)
        adopter_gm = User.objects.create_user("copy-gm")
        adopter = self.create_campaign("Adopter", adopter_gm)

        master.clone(campaign=adopter, owner=adopter_gm)

        copy = Foe.objects.get(homebrew_campaign=adopter, name_de="Moorgeist")
        self.assertTrue(copy.keep_as_homebrew)
        self.assertEqual(copy.created_by, adopter_gm)
        self.assertEqual(copy.copied_from, master.lore()[Foe].get(name_de="Moorgeist"))

    def test_adopting_a_master_again_reuses_the_campaigns_copies(self):
        master = self.plot.make_master(self.game_master)
        adopter = self.create_campaign("Adopter", self.game_master)
        first = master.clone(campaign=adopter)
        copy = Foe.objects.get(homebrew_campaign=adopter, name_de="Moorgeist")
        copy.name_de = "Edited ghost"
        copy.save()
        count = Foe.objects.filter(homebrew_campaign=adopter).count()

        first.delete_with_content()
        second = master.clone(campaign=adopter)

        self.assertEqual(Foe.objects.filter(homebrew_campaign=adopter).count(), count)
        self.assertIn(copy, Foe.objects.filter(plotelement__plot=second))
        copy.refresh_from_db()
        self.assertEqual(copy.name_de, "Edited ghost")
