from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import translation
from django.utils.html import strip_tags

from apps.armory.models import (
    CurrencyMap,
    Item,
    ItemType,
    ProtectionType,
    Weapon,
    WeaponType,
)
from apps.campaigns.models import Campaign, CampaignRecipe
from apps.characters.models import Character, Pronoun
from apps.homebrew.canon import Translations, promote
from apps.homebrew.models import HomebrewModel, make_lore
from apps.horror.models import Quirk, QuirkCategory
from apps.magic.models import BaseSpell, SpellOrigin, SpellType, SpellVariant
from apps.plots.canon import NPC_RELATIONS, flatten, foreign_homebrew, plot_homebrew
from apps.plots.forms import MasterPlotForm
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
from apps.table_phasesix import bridge
from apps.table_phasesix.tests.utils import (
    TableObject,
    linked_record,
    make_table,
    make_token,
)
from apps.table_phasesix.tokens import campaign_foes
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

        # Foes: on an element, in the plot's pool in no scene, canon, and unused.
        cls.foe = cls.brew_foe("Moorgeist")
        FoeAction.objects.create(
            foe=cls.foe, name_de="Heulen", effect_de="Erschreckt alle."
        )
        cls.element.foes.add(cls.foe)
        cls.held_foe = cls.brew_foe("Irrlicht")
        cls.plot.foes.add(cls.held_foe)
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
        cls.table = make_table(cls.campaign, "Table")
        cls.token_foe = cls.brew_foe("Golem")
        make_token(cls.table, "Token", foe=cls.token_foe)
        make_token(cls.table, "Token", character_foe=hero_pet)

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
        # Canon, unused and player pet foes are left out.
        for foe in (self.canon_foe, self.unused_foe, self.hero_pet_foe):
            self.assertNotIn(foe, found[Foe])
        # The campaign table counts only when it is mastered too.
        self.assertNotIn(self.token_foe, plot_homebrew(self.plot)[Foe])

        # Unassigned NPCs count.
        drifter = Character.objects.create(
            name="Drifter",
            plot=self.plot,
            created_by=self.game_master,
            **self.character_fields,
        )
        drifter.characterfoe_set.create(foe=self.unused_foe)
        self.assertIn(self.unused_foe, plot_homebrew(self.plot)[Foe])

        def create_master(name, **fields):
            return Plot.objects.create(
                name=name,
                player_abstract="",
                gm_description="",
                epoch_extension=self.epoch,
                world_extension=self.world,
                created_by=self.game_master,
                **fields,
            )

        # A master's own table counts.
        tabled = create_master("Tabled master", homebrew_campaign=self.campaign)
        make_token(make_table(tabled, "Master table"), "Token", foe=self.token_foe)
        self.assertEqual(plot_homebrew(tabled), {Foe: [self.token_foe]})

        # A master's lore is its own, other masters' lore foreign.
        master = create_master("Master", homebrew_campaign=self.campaign)
        other_master = create_master("Other master")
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
    def test_mastering_makes_the_homebrew_canon_in_place(self):
        self.foe.extensions.add(self.epoch)
        self.foe.keep_as_homebrew = True
        self.foe.name_en = "Moor ghost"
        self.foe.save()
        slug = self.foe.slug
        action = self.foe.foeaction_set.get()
        depth = len(connection.atomic_blocks)
        calls = []

        def translate(payload, timeout=None):
            calls.append((payload, len(connection.atomic_blocks)))
            return {
                **echo_english(payload),
                f"rules.foe:{self.foe.pk}:name": "AI",
                f"rules.foe:{self.held_foe.pk}:name": "x" * 500,
            }

        with patch(TRANSLATOR, side_effect=translate):
            master = self.master_as_canon(table=self.table, with_table=True)

        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertFalse(self.foe.keep_as_homebrew)
        self.assertEqual(self.foe.slug, slug)
        self.assertEqual(self.foe.homebrew_campaign, self.campaign)
        self.assertEqual(self.foe.created_by, self.game_master)
        self.assertCountEqual(self.foe.extensions.all(), [self.epoch, self.world])
        # A spell joins the master's world, as the other homebrew does: the
        # pickers and pages of that world offer it from now on.
        self.assertCountEqual(self.spell.extensions.all(), [self.world])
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

        # One AI call, inside the transaction, fills only the empty English texts.
        [(payload, translated_at)] = calls
        self.assertEqual(translated_at, depth, "translated inside the transaction")
        self.assertNotIn(f"rules.foe:{self.foe.pk}:name", payload)
        self.assertNotIn(f"rules.foe:{self.foe.pk}:short_description", payload)
        self.assertEqual(
            payload[f"rules.foeaction:{action.pk}:effect"], "Erschreckt alle."
        )
        self.assertEqual(payload[f"armory.item:{self.item.pk}:name"], "Moorlaterne")
        action.refresh_from_db()
        self.item.refresh_from_db()
        self.held_foe.refresh_from_db()
        self.assertEqual(self.foe.name_en, "Moor ghost")
        self.assertEqual(action.name_en, "EN Heulen")
        self.assertEqual(action.effect_en, "EN Erschreckt alle.")
        self.assertEqual(self.item.name_en, "EN Moorlaterne")
        self.assertEqual(self.held_foe.name_en, "x" * 120, "cut to the field")
        self.assertEqual(master.canon.translated, len(payload))
        self.assertEqual(master.canon.untranslated, [])

        # Campaigns playing the master keep the foe, after its campaign is
        # deleted and after unlinking it from the plot.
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


class CanonVariantTests(CanonTestCase):
    """A variant only becomes canon with its lineage, or after it."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.lineage = Lineage.objects.create(
            name_de="Moorvolk", is_homebrew=True, homebrew_campaign=cls.campaign
        )
        cls.template.variant_of = cls.lineage
        cls.template.save()
        cls.template.extensions.add(cls.world)

    def promote(self, *objects):
        return promote(
            objects,
            extensions=[self.world],
            user=self.game_master,
            translations=Translations(),
        )

    def test_a_variant_is_refused_while_its_lineage_stays_homebrew(self):
        with self.assertRaisesMessage(ValidationError, "Moorvolk"):
            self.promote(self.item, self.template)
        with patch(TRANSLATOR) as translator:
            with self.assertRaisesMessage(ValidationError, "Moorvolk"):
                self.plot.make_master(self.game_master, canon=[self.template])
        translator.assert_not_called()
        self.assertFalse(Plot.objects.templates().exists())
        form = MasterPlotForm(
            {"name": "M", MasterPlotForm.choice_name(self.template): "canon"},
            homebrew=[self.template],
        )
        self.assertIn("Moorvolk", str(form.non_field_errors()))
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_homebrew)

        self.promote(self.template, self.lineage)
        for obj in (self.template, self.lineage):
            obj.refresh_from_db()
            self.assertFalse(obj.is_homebrew)

    def test_staff_get_the_reason(self):
        curator = User.objects.create_superuser("variant-curator")
        curator.profile.may_use_ai = True
        curator.profile.save()
        self.client.force_login(curator)
        data = {"model_name": "Template", "object_id": self.template.pk}
        url = reverse("curators_desk:accept_homebrew")
        self.assertContains(self.client.post(url, data), "Moorvolk", status_code=409)

        url = reverse("curators_desk:update_homebrew")
        form = self.client.get(url, data).context["object"].review_form
        values = {
            field.html_name: field.value()
            for field in form
            if field.value() is not None
        }
        english = {"accept-language": "en"}
        response = self.client.post(
            url, data | values | {"post_save_action": "accept"}, headers=english
        )
        self.assertContains(response, "“Moorvolk”")
        self.template.refresh_from_db()
        self.assertTrue(self.template.is_homebrew)

        # A master's NPC holds the variant, but is of another lineage.
        response = self.client.post(
            reverse("admin:plots_plot_changelist"),
            {
                "action": "make_homebrew_canon",
                "_selected_action": [self.create_old_master().pk],
            },
            follow=True,
            headers=english,
        )
        self.assertContains(response, "“Moorvolk”")

        # The lineage first, then the variant.
        url = reverse("curators_desk:accept_homebrew")
        for obj in (self.lineage, self.template):
            data = {"model_name": type(obj).__name__, "object_id": obj.pk}
            self.assertEqual(self.client.post(url, data).status_code, 204)
            obj.refresh_from_db()
            self.assertFalse(obj.is_homebrew)

    def create_old_master(self):
        """A master made before mastering copied homebrew: it links the original."""
        master = Plot.objects.create(
            name="Old master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            homebrew_campaign=self.campaign,
            created_by=self.game_master,
        )
        npc = Character.objects.create(name="Old", plot=master, **self.character_fields)
        npc.charactertemplate_set.create(template=self.template)
        return master


class MasteringDialogTests(CanonTestCase):
    def master_url(self):
        return reverse("plots:master_plot", kwargs={"pk": self.plot.pk})

    def test_the_dialog_says_when_english_stays_empty(self):
        self.game_master.profile.may_use_ai = False
        self.game_master.profile.save()
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url(), HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "AI translation is not enabled for your account.")
        # Without AI nothing is sent, and the report says so.
        with patch(TRANSLATOR) as translator:
            master = self.master_as_canon()
        translator.assert_not_called()
        self.foe.refresh_from_db()
        self.assertFalse(self.foe.is_homebrew)
        self.assertFalse(self.foe.name_en)
        self.assertIn(self.foe, master.canon.untranslated)
        with translation.override("en"):
            self.assertIn("not enabled", str(master.canon.reason))

    def test_mastering_reports_what_became_canon(self):
        self.client.force_login(self.game_master)
        # A choice must be plot lore or world canon.
        response = self.client.post(
            self.master_url(),
            {"name": "Moor master", f"homebrew-rules-foe-{self.foe.pk}": "steal"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Plot.objects.templates().exists())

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
        master = Plot.objects.templates().get()
        self.assertEqual(len([o for q in master.lore().values() for o in q]), 8)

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

    def test_foreign_homebrew_stays_theirs_and_the_dialog_warns_about_it(self):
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

        # Mastering leaves foreign homebrew as it is; orphans become canon.
        with patch(TRANSLATOR, side_effect=echo_english):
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
        self.foe.foefeature_set.create(
            name_de="Rudeltaktik",
            description_de="Kämpft nie allein.",
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        shell = ProtectionType.objects.create(name_de="Panzer")
        self.foe.foeprotection_set.create(protection_type=shell, value=2)
        self.foe.hidden_in_worlds.add(self.world)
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
        # A copy starts visible in every world, should it become canon.
        self.assertFalse(ghost.hidden_in_worlds.exists())
        self.assertEqual(ghost.foeaction_set.get().name_de, "Heulen")
        feature = ghost.foefeature_set.get()
        self.assertEqual(feature.name_de, "Rudeltaktik")
        self.assertEqual((feature.is_lore, feature.homebrew_campaign), (True, None))
        self.assertEqual(
            list(ghost.foeprotection_set.values_list("protection_type", "value")),
            [(shell.pk, 2)],
        )
        # The campaign keeps its originals and links them.
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        self.assertEqual(self.foe.homebrew_campaign, self.campaign)
        self.assertIn(self.foe, self.element.foes.all())
        # The master links only its copies, and its pool holds them, the
        # one in no scene too.
        self.assertCountEqual(
            Foe.objects.filter(plotelement__plot=master),
            [ghost, self.canon_foe],
        )
        self.assertCountEqual(
            master.foes.all(),
            [ghost, lore[Foe].get(name_de="Irrlicht"), self.canon_foe],
        )
        self.assertEqual(
            list(master.unassigned_foes()), [lore[Foe].get(name_de="Irrlicht")]
        )
        hermit = master.plot_npc_set.get(name="Hermit")
        self.assertEqual(hermit.characteritem_set.get().item, lore[Item].get())
        self.assertEqual(
            hermit.contact_set.get().occupation.copied_from, self.occupation
        )
        self.assertEqual(
            hermit.characterfoe_set.get().foe, lore[Foe].get(name_de="Rabe")
        )
        token = TableObject.objects.get(
            table__game__phasesix_scope__plot=master, source__kind="foe"
        )
        golem = lore[Foe].get(name_de="Golem")
        self.assertEqual(linked_record(token), golem)
        self.assertEqual(token.source, bridge.source_ref("foe", golem.pk).as_dict())

        # Chosen objects become canon, the rest plot lore.
        with patch(TRANSLATOR, side_effect=echo_english):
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
        cls.adopter_table = make_table(cls.adopter, "Moor")
        make_token(cls.adopter_table, "Token", foe=cls.foe)
        # Someone else took the lantern from canon.
        cls.stranger = cls.create_campaign("Stranger", cls.player)
        Character.objects.create(
            name="Stranger",
            campaign=cls.stranger,
            created_by=cls.player,
            **cls.character_fields,
        ).characteritem_set.create(item=cls.item)

    def test_a_foe_token_on_another_campaigns_table_keeps_the_foe_canon(self):
        make_token(make_table(self.stranger, "Elsewhere"), "Token", foe=self.foe)
        plan = canon_to_lore_plan(self.master, [self.foe])
        self.assertTrue(plan["objects"][0]["stays_canon"])

    def test_turning_canon_into_lore(self):
        # The master lists canon from its source campaign.
        found = canon_from_plot(self.master)
        self.assertIn(self.foe, found[Foe])
        self.assertIn(self.item, found[Item])
        self.assertNotIn(self.canon_foe, found[Foe])
        # The plan says what stays canon.
        plan = canon_to_lore_plan(self.master, [self.foe, self.item])
        self.assertEqual(plan["adopters"], [self.adopted])
        stays = {entry["object"]: entry["stays_canon"] for entry in plan["objects"]}
        self.assertEqual(stays, {self.foe: False, self.item: True})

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
            linked_record(self.adopter_table.tableobject_set.get(source__kind="foe")),
            adopter_foe,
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
        # Another campaign's recipe keeps the original canon.
        shared = Recipe.objects.create(
            name_de="Sumpftrank",
            category=recipe.category,
            difficulty=recipe.difficulty,
            expected_amount=1,
            homebrew_campaign=self.campaign,
        )
        hermit.characterrecipe_set.create(recipe=shared)
        CampaignRecipe.objects.create(campaign=self.stranger, recipe=shared)
        plan = canon_to_lore_plan(self.master, [recipe, self.template])
        self.assertFalse(any(entry["stays_canon"] for entry in plan["objects"]))

        turn_canon_into_lore(self.master, [recipe, self.template, shared])

        recipe_copy = Recipe.objects.get(
            homebrew_campaign=self.adopter, name_de="Moortrank"
        )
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
        shared.refresh_from_db()
        self.assertFalse(shared.is_homebrew)
        self.assertEqual(
            CampaignRecipe.objects.get(campaign=self.stranger).recipe, shared
        )


class AdoptionCopiesTests(CanonTestCase):
    def test_adopting_a_master_again_reuses_the_campaigns_copies(self):
        master = self.plot.make_master(self.game_master)
        adopter_gm = User.objects.create_user("copy-gm")
        adopter = self.create_campaign("Adopter", adopter_gm)
        first = master.clone(campaign=adopter, owner=adopter_gm)
        copy = Foe.objects.get(homebrew_campaign=adopter, name_de="Moorgeist")
        # Adopted copies are reviewed and written by the adopting game master.
        self.assertTrue(copy.keep_as_homebrew)
        self.assertEqual(copy.created_by, adopter_gm)
        self.assertEqual(copy.copied_from, master.lore()[Foe].get(name_de="Moorgeist"))
        # Adopted copies start hidden; this one the game master showed.
        self.assertFalse(copy.visible_to_players)
        copy.name_de = "Edited ghost"
        copy.visible_to_players = True
        copy.save()
        hidden = Foe.objects.filter(homebrew_campaign=adopter).exclude(pk=copy.pk)
        hidden_pks = set(hidden.values_list("pk", flat=True))
        count = Foe.objects.filter(homebrew_campaign=adopter).count()

        first.delete_with_content()
        second = master.clone(campaign=adopter, owner=adopter_gm)

        self.assertEqual(Foe.objects.filter(homebrew_campaign=adopter).count(), count)
        self.assertIn(copy, Foe.objects.filter(plotelement__plot=second))
        copy.refresh_from_db()
        self.assertEqual(copy.name_de, "Edited ghost")
        # Reused copies keep their visibility.
        self.assertTrue(copy.visible_to_players)
        self.assertFalse(
            Foe.objects.filter(pk__in=hidden_pks, visible_to_players=True).exists()
        )
