import json
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import get_messages
from django.db import connection
from django.forms import modelform_factory
from django.template import Context
from django.test import (
    RequestFactory,
    SimpleTestCase,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.test.utils import CaptureQueriesContext
from django.urls import Resolver404, resolve, reverse
from django.utils.translation import gettext, ngettext

from apps.campaigns.models import Campaign, Roll
from apps.campaigns.views import CreateCampaignDataView
from apps.characters.models import Character
from apps.table_phasesix.tests.utils import make_table, make_token
from apps.worlds.models import World


class CampaignCreationTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @staticmethod
    def world(identifier="tirakan"):
        fixed_extensions = Mock()
        fixed_extensions.exists.return_value = True
        extension = SimpleNamespace(
            id=10,
            identifier=identifier,
            fixed_epoch=SimpleNamespace(id=20),
            fixed_extensions=fixed_extensions,
        )
        return SimpleNamespace(
            extension=extension,
            brand_name="Tirakan",
            dns_domain_name="tr.localhost",
            description_1="",
            brand_logo=SimpleNamespace(url="/static/logo.png"),
            scss_file_static="/static/theme/tirakan.scss",
        )

    def test_removed_routes_are_unavailable(self):
        for url in (
            "/essential/new/",
            "/api/characters/essential/old-hash",
            "/new/ruleset/",
            "/campaigns/new/ruleset/",
            "/campaigns/remove_essential_character/1/2",
            "/campaigns/switch_essential_npc/1/2",
        ):
            with self.subTest(url=url), self.assertRaises(Resolver404):
                resolve(url)

    def test_campaign_data_form_does_not_expose_ruleset(self):
        self.assertNotIn("ruleset", CreateCampaignDataView.fields)

    def test_campaign_data_form_hides_seed_money(self):
        self.assertNotIn("seed_money", CreateCampaignDataView.fields)

    def test_campaign_visibility_fields_are_removed(self):
        campaign_fields = {field.name for field in Campaign._meta.get_fields()}

        self.assertNotIn("character_visibility", campaign_fields)
        self.assertNotIn("game_log_visibility", campaign_fields)
        self.assertNotIn("plot_visibility", campaign_fields)
        self.assertNotIn("npc_visibility", campaign_fields)
        self.assertNotIn("foe_visibility", campaign_fields)

    def test_tirakan_campaign_form_keeps_career_points(self):
        request = self.factory.get("/", {"ruleset": "tirakan_essential"})
        request.world = self.world()
        view = CreateCampaignDataView()
        view.request = request
        view.kwargs = {"world_pk": 10, "epoch_pk": 20}
        view.object = None
        form_class = modelform_factory(Campaign, fields=CreateCampaignDataView.fields)

        # A core world: no own world to choose, and no database here.
        with (
            patch.object(CreateCampaignDataView, "gets_own_world", False),
            patch.object(CreateCampaignDataView, "currency_map", None),
        ):
            form = view.get_form(form_class)

        self.assertNotIn("currency_map", form.fields)
        self.assertIn("starting_template_points", form.fields)


@override_settings(COMPRESS_ENABLED=False)
class CampaignCreationTileTests(TestCase):
    """The creation pages show the character creation cards, also without images."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.plots.models import Plot
        from apps.rules.models import Extension

        cls.user = User.objects.create_user("tile-gm")
        extension_fields = {"is_active": True, "is_mandatory": False}
        cls.world = Extension.objects.create(
            name_en="Vellmoor", identifier="tile-world", type="w", **extension_fields
        )
        # Only core worlds (and own worlds) are offered at campaign creation.
        World.objects.create(
            is_core=True,
            name_de="Vellmoor",
            brand_name_de="Vellmoor",
            slug="vellmoor",
            extension=cls.world,
        )
        cls.epoch = Extension.objects.create(
            name_en="Gaslight", identifier="tile-epoch", type="e", **extension_fields
        )
        cls.extension = Extension.objects.create(
            name_en="Ghosts",
            identifier="tile-ghosts",
            type="x",
            fa_icon_class="fas fa-ghost",
            **extension_fields,
        )
        cls.plot = Plot.objects.create(
            name="Imageless plot",
            player_abstract="Fog over the moor.",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.user,
        )

    def setUp(self):
        self.client.force_login(self.user)

    def get(self, name, **kwargs):
        return self.client.get(
            reverse(f"campaigns:{name}", kwargs=kwargs),
            headers={"accept-language": "en"},
        )

    def test_plot_without_image_gets_a_sigil_tile(self):
        response = self.get("create")

        self.assertContains(
            response, 'class="creation-choice-card plot-choice-card"', 1
        )
        self.assertContains(response, "gi-delapouite-scroll-quill")
        self.assertContains(response, "Imageless plot")
        self.assertContains(response, "Vellmoor · Gaslight")
        self.assertContains(response, "Fog over the moor.")
        self.assertContains(response, "plot-choice-card-own")
        self.assertNotContains(response, "bg-light")

    def test_world_and_epoch_pages_use_the_creation_cards(self):
        for response in (
            self.get("create_world"),
            self.get("create_epoch", world_pk=self.world.pk),
        ):
            with self.subTest(response=response):
                self.assertContains(response, "character-creation-grid")
                self.assertContains(response, 'class="creation-choice-card"')
                self.assertNotContains(response, "create-epoch-card")

    def test_extensions_url_has_no_stray_parenthesis(self):
        url = reverse(
            "campaigns:create_extensions",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )

        self.assertEqual(url, f"/campaigns/new/{self.world.pk}/{self.epoch.pk}/")
        self.assertEqual(self.client.get(url).status_code, 200)
        with self.assertRaises(Resolver404):
            resolve(f"/campaigns/new/{self.world.pk}/{self.epoch.pk})/")


class CampaignDramaturgyFragmentTests(TestCase):
    """The dramaturgy tab: plot spine and register, filtered per viewer."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun
        from apps.plots.models import Handout, Location, Plot, PlotElement
        from apps.rules.models import Extension, Foe, FoeAction, FoeType, Lineage

        cls.game_master = User.objects.create_user("dramaturgy-gm")
        cls.player = User.objects.create_user("dramaturgy-player")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        campaign_kwargs = {
            "created_by": cls.game_master,
            "world_extension": world,
            "epoch_extension": epoch,
            "currency_map": currency,
        }
        cls.campaign = Campaign.objects.create(name="Dramaturgy", **campaign_kwargs)
        cls.empty_campaign = Campaign.objects.create(name="No plot", **campaign_kwargs)
        for campaign, slug in ((cls.campaign, "pc"), (cls.empty_campaign, "pc-2")):
            Character.objects.create(
                name="Brannoc the Bold",
                slug=f"dramaturgy-{slug}",
                pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
                lineage=Lineage.objects.create(name_de="Human"),
                currency_map=currency,
                created_by=cls.player,
                campaign=campaign,
            )
        plot = Plot.objects.create(
            name="The Drowned Bell",
            player_abstract="A bell rings under the lake.",
            gm_description="The abbot rang it.",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        cls.foe = Foe.objects.create(
            name_en="Lake wraith",
            name_de="Lake wraith",
            type=FoeType.objects.create(name_en="Undead"),
        )
        for name, skill, effect in (
            ("Drown", 7, 'Pulls <b onclick="steal()">under</b>.'),
            ("Wail", 5, "Frightens everyone."),
        ):
            FoeAction.objects.create(
                foe=cls.foe,
                name_de=name,
                name_en=name,
                skill=skill,
                effect_de=effect,
                effect_en=effect,
            )
        cls.location = Location.objects.create(
            plot=plot, name="Sunken abbey", description="-"
        )
        cls.secret_location = Location.objects.create(
            plot=plot, name="Abbot's crypt", description="-"
        )
        cls.handout = Handout.objects.create(
            plot=plot, name="Fisher's letter", description="-"
        )

        chapter = PlotElement.objects.create(
            plot=plot,
            name="The bell tolls",
            player_summary="Fishers hear a bell at night.",
            is_visible=True,
            gm_notes="The abbot is still alive.",
        )
        shown = {"is_visible": True}
        chapter.foes.add(cls.foe, through_defaults=shown)
        chapter.locations.add(cls.location, through_defaults=shown)
        chapter.handouts.add(cls.handout, through_defaults=shown)
        secret = PlotElement.objects.create(
            plot=plot, parent=chapter, name="Into the crypt"
        )
        secret.locations.add(cls.secret_location)

    def fragment(self, user=None, campaign=None):
        if user:
            self.client.force_login(user)
        return self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={
                    "pk": (campaign or self.campaign).pk,
                    "fragment_template": "dramaturgy",
                },
            )
        )

    def test_game_master_sees_veiled_gm_content(self):
        response = self.fragment(self.game_master)

        self.assertContains(response, "Abbot&#x27;s crypt")
        self.assertContains(response, "Into the crypt")
        self.assertContains(response, "The abbot is still alive.")
        self.assertContains(response, "The abbot rang it.")
        self.assertContains(response, "is-veiled")
        self.assertContains(response, "spine-node-controls")
        self.assertNotContains(response, "data-plot-mode-toggle")
        self.assertContains(response, ">I</span>")

    def test_item_sidebar_shows_the_campaigns_items_to_the_game_master(self):
        from django.contrib.auth.models import User

        from apps.armory.models import Item, ItemType

        fields = {"type": ItemType.objects.create(name_de="Relic"), "weight": 1}
        item = Item.objects.create(
            name_de="Bell clapper",
            rules_de="Rings at the [[abbey|Abbey]].",
            price=3,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
            **fields,
        )
        foreign = Item.objects.create(
            name_de="Other clapper",
            price=3,
            is_homebrew=True,
            homebrew_campaign=self.empty_campaign,
            **fields,
        )
        canon = Item.objects.create(name_de="Rope", price=1, **fields)

        def sidebar(pk, **params):
            url = reverse(
                "campaigns:xhr_item_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": pk},
            )
            return self.client.get(url, params)

        self.client.force_login(self.game_master)
        response = sidebar(item.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["object"], item)
        self.assertContains(response, "Rings at the Abbey.")
        for other in (foreign, canon):
            self.assertEqual(sidebar(other.pk).status_code, 404)
        # The items are the game master's: the player preview has none, and
        # players and strangers are refused.
        self.assertEqual(sidebar(item.pk, as_player="1").status_code, 404)
        for user in (self.player, User.objects.create_user("dramaturgy-stranger")):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(sidebar(item.pk).status_code, 403)

    def foe_sidebar(self, user, **params):
        self.client.force_login(user)
        url = reverse(
            "campaigns:xhr_plot_foe_sidebar",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.foe.pk},
        )
        return self.client.get(url, params)

    def test_game_master_rolls_foe_actions_as_campaign_rolls(self):
        from apps.table_phasesix.tests.foe_blocks import FoeBlocks, equip_foe

        equip_foe(self.foe)
        response = self.foe_sidebar(self.game_master)

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        campaign = f'data-dice-campaign="{self.campaign.pk}"'
        # The three attributes, initiative and one button per action; the
        # features roll nothing.
        self.assertEqual(content.count(campaign), 6)
        blocks = FoeBlocks(content)
        # The game master reads the foe's motives and tactics.
        self.assertEqual(blocks.motives, 1)
        self.assertContains(response, "Guards the crypt.")
        self.assertEqual(blocks.features, ["passive", "action", "reaction"])
        self.assertEqual(blocks.rolls_in_features, 0)
        self.assertEqual(len(blocks.protection), 2)
        self.assertContains(response, 'data-dice-roll="7d6"')
        self.assertContains(response, 'data-dice-header="Lake wraith: Drown"')
        self.assertContains(
            response,
            'data-dice-description="Pulls &lt;b onclick=&quot;steal()&quot;&gt;'
            'under&lt;/b&gt;."',
        )
        self.assertContains(response, 'data-dice-roll="5d6"')
        self.assertContains(response, 'data-dice-header="Lake wraith: Wail"')
        # The foe's page in a new tab (SB1), once it has one: in an extension
        # of the site.
        new_tab = f'href="{self.foe.get_absolute_url()}" target="_blank"'
        self.assertNotIn(new_tab, content)
        self.foe.extensions.add(self.campaign.world_extension)
        self.assertContains(self.foe_sidebar(self.game_master), new_tab, count=1)

    def test_players_and_the_player_preview_get_no_roll_buttons(self):
        from apps.plots.models import Plot
        from apps.rules.models import Foe
        from apps.table_phasesix.tests.foe_blocks import FoeBlocks, equip_foe

        equip_foe(self.foe)
        for user, params in (
            (self.player, {}),
            (self.game_master, {"as_player": "1"}),
        ):
            with self.subTest(user=user.username, params=params):
                response = self.foe_sidebar(user, **params)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Drown")
                self.assertNotContains(response, "dice-roll")
                self.assertNotContains(response, "data-dice-campaign")
                # The foe's rules are shown as they are, only without rolls
                # and without its motives and tactics, the game master's.
                blocks = FoeBlocks(response.content.decode())
                self.assertEqual(len(blocks.features), 3)
                self.assertEqual(len(blocks.protection), 2)
                self.assertEqual(blocks.motives, 0)
                self.assertNotContains(response, "Guards the crypt.")
        # A foe of the game master's pool, in no scene, stays hidden from the
        # player with all of its rules.
        pooled = Foe.objects.create(
            name_de="Bell ghost", type=self.foe.type, role="solo", tier=4
        )
        equip_foe(pooled)
        Plot.objects.get(campaign=self.campaign).foes.add(pooled)
        url = reverse(
            "campaigns:xhr_plot_foe_sidebar",
            kwargs={"campaign_pk": self.campaign.pk, "pk": pooled.pk},
        )
        self.client.force_login(self.game_master)
        self.assertEqual(
            len(FoeBlocks(self.client.get(url).content.decode()).features), 3
        )
        self.client.force_login(self.player)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(FoeBlocks(response.content.decode()).features, [])

    def test_campaign_without_plot_tells_players_to_wait(self):
        response = self.fragment(self.player, self.empty_campaign)

        self.assertContains(
            response, gettext("The game master has not chosen a plot yet.")
        )
        self.assertNotContains(response, gettext("Choose a plot"))


@override_settings(
    COMPRESS_ENABLED=False, ALLOWED_HOSTS=["testserver", "tr.test", "nx.test"]
)
class CampaignCharacterIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.plots.models import Plot, PlotElement
        from apps.portal.models import Profile
        from apps.rules.models import Extension, Lineage
        from apps.worlds.models import World

        cls.owner = User.objects.create_user(username="campaign-owner")
        Profile.objects.get_or_create(user=cls.owner)
        cls.player = User.objects.create_user(username="campaign-player")
        cls.visitor = User.objects.create_user(username="campaign-visitor")
        currency = CurrencyMap.objects.create(name="Test coins")
        epoch = Extension.objects.create(
            name_de="Test epoch",
            name_en="Test epoch",
            identifier="test-epoch",
            type="e",
        )
        cls.world_extension = Extension.objects.create(
            name_de="Tirakan",
            name_en="Tirakan",
            identifier="tirakan",
            type="w",
            fixed_epoch=epoch,
            currency_map=currency,
        )
        cls.world_extension.fixed_extensions.add(epoch)
        cls.world = World.objects.create(
            name_de="Tirakan",
            name_en="Tirakan",
            slug="test-tirakan",
            brand_name_de="Tirakan",
            brand_name_en="Tirakan",
            extension=cls.world_extension,
            dns_domain_name="tr.test",
            brand_logo="brand_logos/tirakan.png",
            scss_file="theme/tirakan.scss",
        )
        nexus_extension = Extension.objects.create(
            name_de="Nexus",
            name_en="Nexus",
            identifier="nexus",
            type="w",
            fixed_epoch=epoch,
            currency_map=currency,
        )
        World.objects.create(
            name_de="Nexus",
            name_en="Nexus",
            slug="test-nexus",
            brand_name_de="Nexus",
            brand_name_en="Nexus",
            extension=nexus_extension,
            dns_domain_name="nx.test",
            brand_logo="brand_logos/nexus.png",
            scss_file="theme/nexus.scss",
        )
        lineage = Lineage.objects.create(name_de="Test lineage", name_en="Test lineage")
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        cls.campaign = Campaign.objects.create(
            name="Test campaign",
            created_by=cls.owner,
            world_extension=cls.world_extension,
            epoch_extension=epoch,
            currency_map=currency,
        )
        cls.plot = Plot.objects.create(
            name="Test plot",
            player_abstract="Public story",
            gm_description="Secret story",
            created_by=cls.owner,
            campaign=cls.campaign,
            world_extension=cls.world_extension,
            epoch_extension=epoch,
        )
        cls.element = PlotElement.objects.create(
            plot=cls.plot, name="Opening", player_summary="A road"
        )
        cls.character = Character.objects.create(
            name="Player character",
            created_by=cls.player,
            campaign=cls.campaign,
            lineage=lineage,
            pronoun=pronoun,
            currency_map=currency,
        )
        cls.npc = Character.objects.create(
            name="Guide",
            created_by=cls.owner,
            plot=cls.plot,
            lineage=lineage,
            pronoun=pronoun,
            currency_map=currency,
        )
        cls.npc.extensions.add(cls.world_extension, epoch)
        cls.element.npc.add(cls.npc, through_defaults={"is_visible": True})

    @patch(
        "apps.campaigns.models.get_thumbnail",
        return_value=SimpleNamespace(url="/static/campaign.png"),
    )
    def test_pages_render_across_all_brands_without_ruleset_selection(self, thumbnail):
        self.client.force_login(self.owner)
        for host in ("testserver", "tr.test", "nx.test"):
            for url in (
                reverse("characters:create_character"),
                reverse("campaigns:create"),
                self.owner.profile.get_absolute_url(),
                self.campaign.get_absolute_url(),
            ):
                with self.subTest(host=host, url=url):
                    response = self.client.get(url, headers={"host": host})
                    self.assertEqual(response.status_code, 200)
                    self.assertNotContains(response, "Tirakan Essential")
                    self.assertNotContains(response, "/new/ruleset/")
            # Neither test world has magic: only the generic brand's footer and
            # search palette link to the spells.
            spells = f'href="{reverse("magic:spell_origin_list")}"'
            for url in (reverse("campaigns:create"), reverse("search:palette")):
                with self.subTest(host=host, url=url, link="spells"):
                    response = self.client.get(url, headers={"host": host})
                    if host == "testserver":
                        self.assertContains(response, spells)
                    else:
                        self.assertNotContains(response, spells)

    def test_the_tirakan_site_falls_back_to_its_own_currency(self):
        # The field is hidden there; a world and epoch without a map (a crafted
        # URL) still give the campaign Tirakan's currency.
        from apps.rules.models import Extension

        bare_world, bare_epoch = (
            Extension.objects.create(name_de=name, identifier=name, type=kind)
            for name, kind in (("bare-world", "w"), ("bare-epoch", "e"))
        )
        World.objects.create(
            name_de="Bare",
            slug="bare",
            brand_name_de="Bare",
            extension=bare_world,
            is_core=True,
        )
        self.client.force_login(self.owner)
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": bare_world.pk, "epoch_pk": bare_epoch.pk},
        )
        response = self.client.post(
            url,
            {"name": "Fallback", "starting_template_points": 0},
            headers={"host": "tr.test"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Campaign.objects.get(name="Fallback").currency_map,
            self.world_extension.currency_map,
        )

    def test_npc_sidebar_follows_the_link_visibility(self):
        from apps.campaigns.views import XhrSidebarView

        def characters(user):
            request = RequestFactory().get("/")
            request.user = user
            view = XhrSidebarView()
            view.setup(request, sidebar_template="npc")
            view.object = self.campaign
            return list(view.get_context_data()["characters"])

        users = (self.owner, self.player, self.visitor, AnonymousUser())
        for user in users:
            with self.subTest(user=str(user)):
                self.assertEqual(characters(user), [self.npc])
        self.element.plotelementnpc_set.update(is_visible=False)
        for user in users:
            with self.subTest(user=str(user), hidden=True):
                self.assertEqual(
                    characters(user), [self.npc] if user == self.owner else []
                )
        self.assertTrue(self.campaign.is_player(self.player))
        self.assertFalse(self.campaign.is_player(self.visitor))

    def test_plot_npc_assignment_preserves_ownership_and_plot_scoping(self):
        from django.core.exceptions import PermissionDenied

        from apps.plots.models import PlotElement
        from apps.plots.views import AssignPlotNpcView, DeletePlotNpcView

        target = PlotElement.objects.create(plot=self.plot, name="Next scene")
        request = RequestFactory().post("/")
        request.user = self.visitor
        with self.assertRaises(PermissionDenied):
            AssignPlotNpcView.as_view()(request, pk=target.pk, character_pk=self.npc.pk)
        request.user = self.owner
        other_target = PlotElement.objects.create(
            plot=self.plot.clone(), name="Other plot"
        )
        with self.assertRaises(PermissionDenied):
            AssignPlotNpcView.as_view()(
                request, pk=other_target.pk, character_pk=self.npc.pk
            )
        response = AssignPlotNpcView.as_view()(
            request, pk=target.pk, character_pk=self.npc.pk
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(target.npc.get(), self.npc)
        response = DeletePlotNpcView.as_view()(
            request, plot_element_pk=target.pk, pk=self.npc.pk
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(target.npc.exists())
        self.assertTrue(self.element.npc.filter(pk=self.npc.pk).exists())


class CampaignPermissionTests(TestCase):
    """Campaign owners may only manage their own campaigns and characters."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("game-master")
        cls.player = User.objects.create_user("player")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Stranger campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
            discord_webhook_url="https://discord.example/secret",
        )
        cls.other_campaign = Campaign.objects.create(
            name="Player campaign",
            created_by=cls.player,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        cls.player_character = Character.objects.create(
            name="Player character",
            slug="player-character",
            pronoun=pronoun,
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.other_campaign,
        )

    def test_owner_can_open_campaign_settings(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_settings",
                kwargs={"pk": self.campaign.pk, "mode": "integration"},
            )
        )

        self.assertContains(response, "discord.example/secret")

    def test_stranger_cannot_change_campaign_settings(self):
        url = reverse(
            "campaigns:xhr_campaign_settings",
            kwargs={"pk": self.campaign.pk, "mode": "integration"},
        )
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.player)

        response = self.client.post(
            url, {"discord_webhook_url": "https://evil.example/hook"}
        )

        self.assertEqual(response.status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(
            self.campaign.discord_webhook_url, "https://discord.example/secret"
        )

    def test_game_master_removes_a_character_from_the_campaign(self):
        """The character sidebar's action trigger POSTs; the view takes no GET.
        The game master takes a PC or an NPC out: the character, its tokens
        and its player's other campaigns stay, the player's lines and veils
        there go with their last character. Everyone else is refused."""
        from django.contrib.auth.models import User

        from apps.characters.models import Character
        from apps.content_warnings.limits import VEIL, add_topic_limit
        from apps.content_warnings.models import Limit
        from apps.table_phasesix.tests.utils import TableObject

        pc = self.player_character

        def url(character):
            return reverse(
                "campaigns:xhr_remove_character",
                kwargs={"pk": self.campaign.pk, "character_pk": character.pk},
            )

        # A character of another campaign stays where it is.
        self.client.force_login(self.game_master)
        self.assertEqual(self.client.post(url(pc)).status_code, 404)
        pc.refresh_from_db()
        self.assertEqual(pc.campaign, self.other_campaign)

        pc.campaign = self.campaign
        pc.save()
        add_topic_limit(self.campaign, self.player, "Wasps", VEIL)
        token = make_token(make_table(self.campaign, "Harbour"), pc.name, character=pc)
        token.controlled_by.add(self.player, self.game_master)
        stranger = User.objects.create_user("remove-stranger")
        for user in (None, pc.created_by, stranger):
            with self.subTest(user=user):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                self.assertEqual(self.client.post(url(pc)).status_code, 403)
                pc.refresh_from_db()
                self.assertEqual(pc.campaign, self.campaign)

        self.client.force_login(self.game_master)
        self.assertEqual(self.client.get(url(pc)).status_code, 405)
        response = self.client.post(url(pc))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        pc.refresh_from_db()
        self.assertIsNone(pc.campaign)
        self.assertFalse(
            Limit.objects.filter(campaign=self.campaign, user=self.player).exists()
        )
        self.assertTrue(TableObject.objects.filter(pk=token.pk).exists())
        # The former player no longer controls it; the game master still does.
        self.assertEqual(list(token.controlled_by.all()), [self.game_master])

        # An NPC leaves the campaign plot and stays the game master's.
        npc = Character.objects.create(
            name="Harbour master",
            pronoun=pc.pronoun,
            lineage=pc.lineage,
            currency_map=pc.currency_map,
            created_by=self.game_master,
            plot=self.campaign.get_or_create_plot(),
        )
        response = self.client.post(url(npc))

        self.assertEqual(response.status_code, 200)
        npc.refresh_from_db()
        self.assertIsNone(npc.plot)
        self.assertEqual(npc.created_by, self.game_master)

    def test_game_master_cannot_switch_character_of_another_campaign(self):
        # Nobody but the game master switches; an unknown campaign is a 404.
        url = reverse(
            "campaigns:xhr_switch_npc",
            kwargs={
                "pk": self.other_campaign.pk,
                "character_pk": self.player_character.pk,
            },
        )
        self.client.force_login(self.game_master)
        self.assertEqual(self.client.post(url).status_code, 403)
        unknown = reverse(
            "campaigns:xhr_switch_npc",
            kwargs={"pk": 0, "character_pk": self.player_character.pk},
        )
        self.assertEqual(self.client.post(unknown).status_code, 404)

        response = self.client.post(
            reverse(
                "campaigns:xhr_switch_npc",
                kwargs={
                    "pk": self.campaign.pk,
                    "character_pk": self.player_character.pk,
                },
            )
        )

        self.assertEqual(response.status_code, 404)
        self.player_character.refresh_from_db()
        self.assertEqual(self.player_character.campaign, self.other_campaign)
        self.assertIsNone(self.player_character.npc_campaign)


class CampaignHomebrewVisibilityTests(TestCase):
    """A campaign's homebrew as each viewer sees it (``apps.homebrew.visibility``):
    the Homebrew tab, the sheet pickers, the register, the game master's
    switch and where new homebrew starts hidden."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import Item, ItemType
        from apps.knowledge.tests.utils import (
            create_campaign,
            create_plot,
            create_user,
        )
        from apps.plots.models import PlotElement, PlotElementFoe
        from apps.rules.models import Foe, FoeType

        cls.gm = create_user("hb-gm")
        cls.player = create_user("hb-player")
        cls.stranger = create_user("hb-stranger")
        cls.campaign = create_campaign("Moor", cls.gm, players=[cls.player])
        cls.campaign.visibility = Campaign.Visibility.PUBLIC
        cls.campaign.save()
        cls.pc = cls.campaign.character_set.get()
        cls.other_campaign = create_campaign("Fen", cls.stranger)
        cls.plot = create_plot("Moor plot", cls.gm, campaign=cls.campaign)
        cls.npc = Character.objects.create(
            name="Guide",
            plot=cls.plot,
            created_by=cls.gm,
            lineage=cls.pc.lineage,
            pronoun=cls.pc.pronoun,
            currency_map=cls.pc.currency_map,
        )
        gear = ItemType.objects.create(name_de="Gear")
        beasts = FoeType.objects.create(name_de="Beasts")

        def item(name, campaign=None, **fields):
            return Item.objects.create(
                name_de=name,
                type=gear,
                weight=1,
                price=1,
                is_homebrew=True,
                homebrew_campaign=campaign or cls.campaign,
                created_by=cls.gm,
                **fields,
            )

        def foe(name, **fields):
            return Foe.objects.create(
                name_de=name,
                type=beasts,
                is_homebrew=True,
                homebrew_campaign=cls.campaign,
                created_by=cls.gm,
                **fields,
            )

        cls.items = {
            "shown": item("Rope"),
            "hidden": item("Key", visible_to_players=False),
            "held": item("Lamp", visible_to_players=False),
            "brewed": item(
                "Charm", homebrew_character=cls.pc, visible_to_players=False
            ),
        }
        cls.foreign_item = item("Foreign", campaign=cls.other_campaign)
        cls.pc.characteritem_set.create(item=cls.items["held"])
        cls.foes = {
            "shown": foe("Wolf"),
            "hidden": foe("Wraith", visible_to_players=False),
            "scene": foe("Spider", visible_to_players=False),
            "held": foe("Hound", visible_to_players=False),
        }
        cls.pc.characterfoe_set.create(foe=cls.foes["held"], health=5, max_health=5)
        element = PlotElement.objects.create(plot=cls.plot, name="Ambush")
        cls.scene_link = PlotElementFoe.objects.create(
            plotelement=element, foe=cls.foes["scene"], is_visible=True
        )
        cls.hidden_link = PlotElementFoe.objects.create(
            plotelement=element, foe=cls.foes["hidden"], is_visible=False
        )
        cls.shown_item_names = {"Rope", "Lamp", "Charm"}
        cls.shown_foe_names = {"Wolf", "Spider", "Hound"}

    def ids(self, objects):
        return {obj.pk for obj in objects}

    def names(self, objects):
        return {obj.name_de for obj in objects}

    def tab(self, user, query=""):
        if user is not None:
            self.client.force_login(user)
        else:
            self.client.logout()
        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "homebrew"},
            )
            + query
        )
        self.assertEqual(response.status_code, 200)
        self.tab_context = response.context
        self.tab_response = response
        return {s["key"]: s for s in response.context["homebrew_sections"]}

    def test_homebrew_tab_shows_each_viewer_what_they_may_see(self):
        from apps.rules.models import Foe

        # A foe's motives and tactics are the game master's alone.
        motives = "Waits for the lone traveller."
        Foe.objects.filter(pk=self.foes["shown"].pk).update(
            motives_and_tactics_de=motives, motives_and_tactics_en=motives
        )
        readers = {
            "player": (self.player, ""),
            "visitor of the public campaign": (None, ""),
            "game master's player preview": (self.gm, "?as_player=1"),
        }
        for name, (user, query) in readers.items():
            with self.subTest(viewer=name):
                sections = self.tab(user, query)
                self.assertEqual(
                    self.names(sections["item"]["objects"]), self.shown_item_names
                )
                self.assertEqual(
                    self.names(sections["foe"]["objects"]), self.shown_foe_names
                )
                self.assertNotIn("visibility_url", sections["item"])
                self.assertNotContains(self.tab_response, motives)

        # The game master sees everything, and whether and why players do.
        sections = self.tab(self.gm)
        self.assertContains(self.tab_response, motives)
        reasons = {
            obj.name_de: (obj.shown_because, obj.visibility_url is not None)
            for key in ("item", "foe")
            for obj in sections[key]["objects"]
        }
        self.assertEqual(
            reasons,
            {
                "Rope": ("flag", True),
                "Key": (None, True),
                "Lamp": ("held", True),
                "Charm": ("player_brewed", False),
                "Wolf": ("flag", True),
                "Wraith": (None, True),
                "Spider": ("scene", True),
                "Hound": ("held", True),
            },
        )
        self.assertEqual(sections["item"]["hidden_count"], 1)
        # The summary line: how many of the eight players see.
        self.assertEqual(
            (
                self.tab_context["homebrew_shown_count"],
                self.tab_context["homebrew_hidden_count"],
            ),
            (6, 2),
        )
        self.assertTrue(sections["foe"]["visibility_url"])
        # A foe's actions come with it, never filtered.
        wraith = self.foes["hidden"]
        wraith.foeaction_set.create(name_de="Claw", skill=3, visible_to_players=False)
        player = self.tab(self.player)
        self.assertNotIn(wraith.pk, self.ids(player["foe"]["objects"]))
        self.foes["shown"].foeaction_set.create(
            name_de="Bite", skill=3, visible_to_players=False
        )
        wolf = next(
            foe
            for foe in self.tab(self.player)["foe"]["objects"]
            if foe.pk == self.foes["shown"].pk
        )
        self.assertEqual(
            [action.name_de for action in wolf.foeaction_set.all()], ["Bite"]
        )

    def picker(self, user, character, object_type):
        self.client.force_login(user)
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": character.pk, "object_type": object_type},
        )
        # The homebrew tab (?pane=homebrew) as its modal loads it.
        listing = self.client.get(
            url, {"omit_category_list": "true", "pane": "homebrew"}
        ).context["page"]
        return url, self.names(listing.objects)

    def test_pickers_offer_and_add_only_what_the_user_sees(self):
        for object_type, objects, shown in (
            ("item", self.items, self.shown_item_names),
            ("foe", self.foes, self.shown_foe_names),
        ):
            with self.subTest(object_type=object_type):
                url, offered = self.picker(self.player, self.pc, object_type)
                self.assertEqual(offered, shown)
                # A hidden object cannot be added by id either: holding it
                # would show it to the whole group.
                response = self.client.post(
                    url, {"action": "add", "object_id": objects["hidden"].pk}
                )
                self.assertEqual(response.status_code, 404)
                for name in ("shown", "held"):
                    response = self.client.post(
                        url, {"action": "add", "object_id": objects[name].pk}
                    )
                    self.assertEqual(response.status_code, 302)
                # The game master sees and adds everything, on a PC as on an NPC.
                for character in (self.pc, self.npc):
                    url, offered = self.picker(self.gm, character, object_type)
                    self.assertEqual(offered, self.names(objects.values()) | shown)
                response = self.client.post(
                    url, {"action": "add", "object_id": objects["hidden"].pk}
                )
                self.assertEqual(response.status_code, 302)
        response = self.client.post(
            self.picker(self.player, self.pc, "foe")[0],
            {"action": "add", "object_id": self.foes["scene"].pk},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.pc.characterfoe_set.filter(foe=self.foes["scene"]).count(), 1
        )
        self.assertFalse(
            self.pc.characteritem_set.filter(item=self.items["hidden"]).exists()
        )

        # A foe's motives and tactics are the game master's: the player's
        # picker shows the foe's card without them, the game master's with.
        from apps.rules.models import Foe

        motives = "Circles the camp at night."
        Foe.objects.filter(pk=self.foes["shown"].pk).update(
            motives_and_tactics_de=motives, motives_and_tactics_en=motives
        )
        for user, shown in ((self.player, False), (self.gm, True)):
            with self.subTest(user=user.username):
                url, _offered = self.picker(user, self.pc, "foe")
                response = self.client.get(url + "?omit_category_list=true")
                self.assertContains(response, "Wolf")
                self.assertEqual(motives in response.content.decode(), shown)

    def visibility(self, user, object_type, obj=None, query=""):
        self.client.force_login(user)
        if obj is None:
            url = reverse(
                "campaigns:xhr_homebrew_section_visibility",
                kwargs={"pk": self.campaign.pk, "object_type": object_type},
            )
        else:
            url = reverse(
                "campaigns:xhr_homebrew_visibility",
                kwargs={
                    "pk": self.campaign.pk,
                    "object_type": object_type,
                    "homebrew_pk": obj.pk,
                },
            )
        return self.client.post(url + query)

    def test_game_master_shows_and_hides_homebrew(self):
        from apps.plots.models import PlotElementFoe

        key = self.items["hidden"]
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                response = self.visibility(user, "item", key, "?visible=1")
                self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.visibility(
                self.gm, "item", self.foreign_item, "?visible=1"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.visibility(self.gm, "lineage", key, "?visible=1").status_code, 404
        )
        self.assertEqual(
            self.visibility(self.gm, "item", key, "?visible=maybe").status_code, 400
        )
        key.refresh_from_db()
        self.assertFalse(key.visible_to_players)

        # Show one object; without "visible" the switch flips it.
        data = self.visibility(self.gm, "item", key, "?visible=1").json()
        self.assertEqual(
            (
                data["visible_to_players"],
                data["shown_to_players"],
                data["shown_because"],
            ),
            (True, True, "flag"),
        )
        data = self.visibility(self.gm, "item", key).json()
        self.assertEqual(
            (data["visible_to_players"], data["is_visible"]), (False, False)
        )

        # Showing a foe leaves its scene links alone; hiding it hides them,
        # or the scene would keep showing it.
        data = self.visibility(self.gm, "foe", self.foes["hidden"], "?visible=1").json()
        self.assertTrue(data["shown_to_players"])
        self.hidden_link.refresh_from_db()
        self.assertFalse(self.hidden_link.is_visible)
        data = self.visibility(self.gm, "foe", self.foes["scene"], "?visible=0").json()
        self.assertEqual((data["shown_to_players"], data["message"]), (False, None))
        self.scene_link.refresh_from_db()
        self.assertFalse(self.scene_link.is_visible)

        # What a player character holds stays shown, and the answer says why.
        data = self.visibility(self.gm, "item", self.items["held"], "?visible=0").json()
        self.assertEqual(
            (data["visible_to_players"], data["shown_because"]), (False, "held")
        )
        self.assertTrue(data["message"])

        # A whole section shows only what players do not see yet: what a
        # player brewed and what a player character holds keep their flag.
        data = self.visibility(self.gm, "item", query="?visible=1").json()
        self.assertEqual(
            {state["id"] for state in data["objects"]}, {self.items["hidden"].pk}
        )
        self.assertTrue(all(state["shown_to_players"] for state in data["objects"]))
        for name in ("brewed", "held"):
            self.items[name].refresh_from_db()
            self.assertFalse(self.items[name].visible_to_players)
        self.assertEqual(self.visibility(self.gm, "item").status_code, 400)
        self.visibility(self.gm, "foe", query="?visible=0")
        self.assertFalse(
            PlotElementFoe.objects.filter(
                plotelement__plot=self.plot, is_visible=True
            ).exists()
        )
        self.assertEqual(self.names(self.tab(self.player)["foe"]["objects"]), {"Hound"})

    def test_register_eyes_follow_what_players_see(self):
        from apps.plots.models import PlotElementFoe
        from apps.plots.visibility import PlotContent

        def register():
            return {
                item.name_de: item
                for item in PlotContent(self.plot, self.campaign, self.gm).items
            }

        items = register()
        self.assertEqual(
            {
                name: (item.is_visible, bool(item.visibility_url))
                for name, item in items.items()
            },
            {
                "Rope": (True, True),
                "Key": (False, True),
                "Lamp": (True, True),
                "Charm": (True, True),
            },
        )
        # The eye switches what players see, not the flag: the open eye of an
        # item a player character holds hides it. It stays shown while held,
        # the answer says why, and it is hidden once nobody holds it.
        self.client.force_login(self.gm)
        lamp = self.items["held"]
        data = self.client.post(items["Lamp"].visibility_url).json()
        self.assertEqual(
            (data["is_visible"], data["visible_to_players"], data["shown_because"]),
            (True, False, "held"),
        )
        self.assertTrue(data["message"])
        self.pc.characteritem_set.filter(item=lamp).delete()
        self.assertFalse(register()["Lamp"].is_visible)
        # A closed eye shows the item.
        data = self.client.post(items["Key"].visibility_url).json()
        self.assertEqual((data["is_visible"], data["visible_to_players"]), (True, True))

        # A foe a scene shows: the register's eye hides its scene links, and
        # with them the foe on the players' Homebrew tab.
        response = self.client.post(
            reverse(
                "plots:plot_object_visibility",
                kwargs={
                    "plot_pk": self.plot.pk,
                    "kind": "foe",
                    "object_pk": self.foes["scene"].pk,
                },
            )
        )
        self.assertFalse(response.json()["is_visible"])
        self.scene_link.refresh_from_db()
        self.assertFalse(self.scene_link.is_visible)

        # A foe's eye stays its scene switch; a foe players see on the
        # Homebrew tab all the same carries why (the register's locked eye),
        # also with only a hidden scene link or in no scene at all.
        PlotElementFoe.objects.create(
            plotelement=self.scene_link.plotelement,
            foe=self.foes["shown"],
            is_visible=False,
        )
        self.plot.foes.add(self.foes["held"])
        content = PlotContent(self.plot, self.campaign, self.gm)
        self.assertEqual(
            {
                foe.name_de: (foe.is_visible, foe.shown_anyway)
                for foe in content.foes + content.unassigned_foes
            },
            {
                "Wolf": (False, "flag"),
                "Spider": (False, None),
                "Wraith": (False, None),
                "Hound": (False, "held"),
            },
        )
        self.assertNotIn("Spider", self.names(self.tab(self.player)["foe"]["objects"]))

    def test_creation_info_describes_only_what_the_form_offers(self):
        from django.test import RequestFactory

        from apps.characters.views import CreateCharacterInfoView
        from apps.pantheon.models import Entity, EntityCategory
        from apps.rules.models import Lineage

        category = EntityCategory.objects.create(name_de="Gods")
        lineage = Lineage.objects.get(pk=self.pc.lineage_id)
        objects = {
            "entity": {
                name: Entity.objects.create(
                    name_de=name,
                    category=category,
                    is_homebrew=True,
                    homebrew_campaign=self.campaign,
                    visible_to_players=visible,
                )
                for name, visible in (("Shown god", True), ("Hidden god", False))
            },
            "lineage": {
                name: Lineage.objects.create(
                    name_de=name,
                    is_homebrew=True,
                    homebrew_campaign=self.campaign,
                    visible_to_players=visible,
                )
                for name, visible in (("Shown kin", True), ("Hidden kin", False))
            },
        }
        invite = {"campaign_pk": self.campaign.pk, "hash": self.campaign.campaign_hash}

        def described(user, query, field, obj):
            request = RequestFactory().get("/", query)
            request.user = user
            view = CreateCharacterInfoView()
            view.setup(request, world_pk=1, epoch_pk=1)
            return bool(getattr(view, f"{field}_info")(str(obj.pk)))

        for field, pair in objects.items():
            shown, hidden = pair.values()
            with self.subTest(field=field):
                # No campaign: canon only; through an invite what players see.
                self.assertFalse(described(AnonymousUser(), {}, field, shown))
                self.assertTrue(described(AnonymousUser(), invite, field, shown))
                for user in (AnonymousUser(), self.player):
                    self.assertFalse(described(user, invite, field, hidden))
                self.assertTrue(described(self.gm, invite, field, hidden))
        self.assertTrue(described(self.player, {}, "lineage", lineage))

    def test_character_creation_and_contacts_offer_only_what_the_user_sees(self):
        from apps.rules.models import Template, TemplateCategory

        # The category contacts take their occupations from, offered at creation.
        category = TemplateCategory.objects.create(
            name_de="Beruf", name_en="Occupation", allow_at_character_creation=True
        )
        world = self.campaign.world_extension
        self.pc.extensions.add(world, self.campaign.epoch_extension)
        for name, fields in (
            ("Sailor", {}),
            ("Smuggler", {"is_homebrew": True, "homebrew_campaign": self.campaign}),
            (
                "Spy",
                {
                    "is_homebrew": True,
                    "homebrew_campaign": self.campaign,
                    "visible_to_players": False,
                },
            ),
            (
                "Stranger",
                {"is_homebrew": True, "homebrew_campaign": self.other_campaign},
            ),
        ):
            template = Template.objects.create(
                name_de=name, category=category, cost=0, **fields
            )
            template.extensions.add(world)
        spy = Template.objects.get(name_de="Spy")

        def offered(user):
            self.client.force_login(user)
            page = self.client.get(
                reverse(
                    "characters:create_character_constructed", kwargs={"pk": self.pc.pk}
                )
            )
            # The template step's card list (CG1): the category's tab.
            origins = page.context["character_object"].pane_queryset(str(category.pk))
            contact = self.client.get(
                reverse("characters:xhr_contact", kwargs={"pk": self.pc.pk})
            )
            occupations = contact.context["form"].fields["occupation"].queryset
            return self.names(origins), self.names(occupations)

        self.assertEqual(offered(self.player), ({"Sailor", "Smuggler"},) * 2)
        self.assertEqual(offered(self.gm), ({"Sailor", "Smuggler", "Spy"},) * 2)
        add = reverse(
            "characters:xhr_constructed_add_template", kwargs={"pk": self.pc.pk}
        )
        self.client.force_login(self.player)
        self.assertEqual(
            self.client.post(add, {"template_id": spy.pk}).status_code, 404
        )
        self.assertFalse(self.pc.charactertemplate_set.filter(template=spy).exists())

    def test_new_homebrew_is_hidden_when_made_for_the_plot(self):
        from apps.armory.models import Item, ItemType

        base = reverse(
            "characters:xhr_character_objects", kwargs={"object_type": "item"}
        )
        tab = f"{base}?campaign_pk={self.campaign.pk}&omit_category_list=true"

        def field(user, url):
            self.client.force_login(user)
            form = self.client.get(url).context["character_object"].homebrew_form
            visible = form.fields.get("visible_to_players")
            return None if visible is None else visible.initial

        npc_sheet = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.npc.pk, "object_type": "item"},
        )
        pc_sheet = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.pc.pk, "object_type": "item"},
        )
        self.assertEqual(
            {
                "Homebrew tab": field(self.gm, tab),
                "plot register": field(self.gm, tab + "&place=plot"),
                "NPC sheet": field(self.gm, npc_sheet),
                "player's own sheet": field(self.player, pc_sheet),
                "game master on a PC's sheet": field(self.gm, pc_sheet),
            },
            {
                "Homebrew tab": True,
                "plot register": False,
                "NPC sheet": False,
                "player's own sheet": None,
                "game master on a PC's sheet": None,
            },
        )

        gear = ItemType.objects.get(name_de="Gear")

        def create(user, url, name, **extra):
            self.client.force_login(user)
            fields = {
                "action": "create_homebrew",
                "name_de": name,
                "rarity": "c",
                "type": gear.pk,
                "weight": 1,
                "price": 1,
                "concealment": 0,
                **extra,
            }
            self.client.post(url, fields)
            return Item.objects.get(name_de=name).visible_to_players

        self.assertEqual(
            {
                "tab, ticked": create(self.gm, tab, "Flute", visible_to_players="on"),
                "register, unticked": create(self.gm, tab + "&place=plot", "Drum"),
                "NPC, unticked": create(self.gm, npc_sheet, "Bell"),
                "player for their character": create(self.player, pc_sheet, "Horn"),
            },
            {
                "tab, ticked": True,
                "register, unticked": False,
                "NPC, unticked": False,
                "player for their character": True,
            },
        )

    def test_a_new_homebrew_spell_takes_its_owners_extensions(self):
        from apps.magic.models import BaseSpell, SpellType, SpellVariant
        from apps.rules.models import Attribute, Extension

        magic = Extension.objects.create(name_de="Magie", identifier="brew-magic")
        self.campaign.extensions.add(magic)
        self.pc.extensions.add(self.campaign.world_extension, magic)
        spell_type = SpellType.objects.create(
            name_de="Hexerei",
            reference_attribute=Attribute.objects.create(
                name_de="Geist", identifier="brew-mind", kind="per"
            ),
        )
        variant = SpellVariant.objects.create(name_de="Angriff")
        base = reverse(
            "characters:xhr_character_objects", kwargs={"object_type": "spell"}
        )
        pc_sheet = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.pc.pk, "object_type": "spell"},
        )
        for user, url, name, extensions in (
            # The sheet's form: the character's extensions.
            (
                self.player,
                pc_sheet,
                "Funke",
                {self.campaign.world_extension, magic},
            ),
            # The campaign's homebrew tab: the campaign's extensions.
            (self.gm, f"{base}?campaign_pk={self.campaign.pk}", "Nebel", {magic}),
        ):
            with self.subTest(spell=name):
                self.client.force_login(user)
                self.client.post(
                    url,
                    {
                        "action": "create_homebrew",
                        "name_de": name,
                        "rules_de": "Wirkt.",
                        "spell_point_cost": 1,
                        "arcana_cost": 1,
                        "range": 0,
                        "actions": 1,
                        "type": spell_type.pk,
                        "variant": variant.pk,
                    },
                )
                spell = BaseSpell.objects.get(name_de=name)
                self.assertEqual(
                    (spell.is_homebrew, set(spell.extensions.all())),
                    (True, extensions),
                )


class CampaignArchiveTests(TestCase):
    """Each participant archives a campaign for themselves (``CampaignArchive``):
    it leaves their lists only, and the campaign keeps working."""

    @classmethod
    def setUpTestData(cls):
        from apps.knowledge.tests.utils import create_campaign, create_user

        cls.gm = create_user("archive-gm")
        cls.player = create_user("archive-player")
        cls.stranger = create_user("archive-stranger")
        cls.campaign = create_campaign("Archive saga", gm=cls.gm, players=[cls.player])
        cls.url = reverse("campaigns:xhr_archive", kwargs={"pk": cls.campaign.pk})

    def archive(self, user, archive, **kwargs):
        self.client.force_login(user)
        return self.client.post(
            self.url, {"archive": archive, "view": "settings"}, **kwargs
        )

    def archived(self, user):
        return list(Campaign.objects.archived_by(user))

    def test_each_participant_archives_for_themselves_only(self):
        from apps.campaigns.templatetags.campaign_extras import menu_campaigns

        response = self.archive(self.gm, "1", HTTP_HX_REQUEST="true")
        # The settings' button flips in place, and a toast tells.
        self.assertTemplateUsed(response, "campaigns/fragments/_archive_settings.html")
        self.assertTrue(response.context["archived"])
        self.assertIn("archive-done", json.loads(response.headers["HX-Trigger"]))
        self.assertEqual(self.archived(self.gm), [self.campaign])
        self.assertEqual(list(menu_campaigns(self.gm)), [])
        # Nothing changes for the player.
        self.assertEqual(self.archived(self.player), [])
        self.assertIn(self.campaign, Campaign.objects.not_archived_by(self.player))
        # Archiving again keeps one archive.
        self.archive(self.gm, "1")
        self.assertEqual(self.campaign.archives.count(), 1)

        response = self.archive(self.player, "1")
        self.assertRedirects(
            response, self.campaign.get_absolute_url(), fetch_redirect_response=False
        )
        # The archived campaign keeps working, and its settings offer to
        # unarchive it.
        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "settings"},
            )
        )
        self.assertTrue(response.context["archived"])

        self.archive(self.gm, "0")
        self.assertEqual(self.archived(self.gm), [])
        self.assertEqual(list(menu_campaigns(self.gm)), [self.campaign])
        self.assertEqual(self.archived(self.player), [self.campaign])

    def test_only_participants_archive(self):
        self.assertEqual(self.archive(self.stranger, "1").status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"archive": "1"}).status_code, 403)
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertFalse(self.campaign.archives.exists())
        self.assertEqual(
            list(Campaign.objects.not_archived_by(AnonymousUser())), [self.campaign]
        )
        self.assertEqual(list(Campaign.objects.archived_by(AnonymousUser())), [])


class SessionZeroChecklistTests(TestCase):
    """The game master's session zero ticks, stored per campaign."""

    @classmethod
    def setUpTestData(cls):
        from apps.knowledge.tests.utils import create_campaign, create_user

        cls.campaign = create_campaign("Session zero", gm=create_user("zero-gm"))

    def test_points_are_ticked_and_unticked_in_checklist_order(self):
        from apps.campaigns.session_zero import KEYS, LINES_AND_VEILS

        self.assertEqual(len(KEYS), 13)
        self.assertTrue(self.campaign.set_session_zero_point(LINES_AND_VEILS, True))
        self.assertTrue(self.campaign.toggle_session_zero_point("pitch"))
        self.assertTrue(self.campaign.set_session_zero_point("pitch", True))
        self.assertFalse(self.campaign.toggle_session_zero_point(LINES_AND_VEILS))
        self.assertTrue(self.campaign.toggle_session_zero_point("feedback"))
        with self.assertRaises(ValueError):
            self.campaign.set_session_zero_point("unknown", True)

        campaign = Campaign.objects.get(pk=self.campaign.pk)
        self.assertEqual(campaign.session_zero_done, ["pitch", "feedback"])
        checklist = campaign.session_zero_checklist()
        self.assertEqual([point.key for point, done in checklist], list(KEYS))
        self.assertEqual(
            [point.key for point, done in checklist if done], ["pitch", "feedback"]
        )


class PregenJoinTests(TestCase):
    """Joining players pick a free predefined character; the game master
    hands characters to other players or back to the plot."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("pregen-gm")
        cls.player = User.objects.create_user("pregen-player")
        cls.newcomer = User.objects.create_user("pregen-newcomer")
        cls.late = User.objects.create_user("pregen-late")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Pregen campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="pregen-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="pregen-epoch", type="e"
            ),
            currency_map=currency,
        )
        cls.plot = cls.campaign.get_or_create_plot()
        fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Human"),
            "currency_map": currency,
        }
        cls.hero = Character.objects.create(
            name="Hero", created_by=cls.player, campaign=cls.campaign, **fields
        )
        cls.wanderer, cls.thief = (
            Character.objects.create(
                name=name,
                created_by=cls.game_master,
                plot=cls.plot,
                is_pregen=True,
                **fields,
            )
            for name in ("Wanderer", "Thief")
        )

    def join(self):
        return self.client.get(
            reverse(
                "campaigns:xhr_sidebar",
                kwargs={"pk": self.campaign.pk, "sidebar_template": "join"},
            )
        )

    def claim_url(self, pregen, invite=None):
        return reverse(
            "campaigns:claim_pregen",
            kwargs={
                "pk": self.campaign.pk,
                "character_pk": pregen.pk,
                "hash": invite or self.campaign.campaign_hash,
            },
        )

    def change_url(self, character):
        return reverse(
            "campaigns:xhr_change_player",
            kwargs={"pk": self.campaign.pk, "character_pk": character.pk},
        )

    def test_the_join_dialog_offers_free_pregens_and_creation_per_setting(self):
        self.client.force_login(self.newcomer)
        context = self.join().context
        self.assertEqual(context["free_pregens"], [self.thief, self.wanderer])
        self.assertEqual(
            context["free_pregens"][0].claim_url, self.claim_url(self.thief)
        )
        self.assertTrue(context["may_create_character"])

        Campaign.objects.filter(pk=self.campaign.pk).update(
            custom_characters_allowed=False
        )
        self.assertFalse(self.join().context["may_create_character"])
        # All taken: nothing to choose and nothing to create (the dialog says
        # to ask the game master).
        self.thief.claim(self.player)
        self.wanderer.claim(self.player)
        context = self.join().context
        self.assertEqual(context["free_pregens"], [])
        self.assertFalse(context["may_create_character"])
        # Without any predefined character the setting does not count.
        Character.objects.filter(is_pregen=True).update(is_pregen=False)
        self.assertTrue(self.join().context["may_create_character"])

    def test_claiming_checks_the_invite_and_refuses_taken_pregens(self):
        url = self.claim_url(self.wanderer)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(str(settings.LOGIN_URL), response["Location"])
        self.client.force_login(self.newcomer)
        self.assertEqual(
            self.client.post(self.claim_url(self.wanderer, "renewed")).status_code,
            403,
        )
        self.assertEqual(self.client.get(url).status_code, 405)

        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(url)

        # The row is locked while it is taken, so two players cannot both get it.
        self.assertTrue(
            any(
                "FOR UPDATE" in query["sql"] and "characters_character" in query["sql"]
                for query in queries
            )
        )
        self.wanderer.refresh_from_db()
        self.assertRedirects(
            response, self.wanderer.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertEqual(
            (self.wanderer.campaign, self.wanderer.plot, self.wanderer.created_by),
            (self.campaign, None, self.newcomer),
        )
        self.assertTrue(self.campaign.is_player(self.newcomer))
        self.assertNotIn(self.wanderer, self.campaign.free_pregens())
        self.assertEqual(
            [str(m) for m in get_messages(response.wsgi_request)][-1:],
            [
                gettext("You now play %(character)s in %(campaign)s.")
                % {"character": "Wanderer", "campaign": "Pregen campaign"}
            ],
        )

        # Who plays a character here gets no second one, not even a free one:
        # the newcomer who just took the wanderer, and the hero's player.
        for user, played in ((self.newcomer, "Wanderer"), (self.player, "Hero")):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.post(self.claim_url(self.thief))
                # The user's characters are read with FOR UPDATE, which
                # cachalot never answers from its cache (it is off in tests).
                self.assertTrue(
                    any(
                        "FOR UPDATE" in query["sql"]
                        and "characters_character" in query["sql"]
                        for query in queries
                    )
                )
                self.assertRedirects(
                    response,
                    self.campaign.get_absolute_url(),
                    fetch_redirect_response=False,
                )
                self.assertEqual(
                    [str(m) for m in get_messages(response.wsgi_request)][-1:],
                    [
                        gettext("You already play %(characters)s in %(campaign)s.")
                        % {"characters": played, "campaign": "Pregen campaign"}
                    ],
                )
                self.assertIn(self.thief, self.campaign.free_pregens())

        # An archived character (dead or retired) doesn't count.
        self.hero.set_archived(True)
        self.client.force_login(self.player)
        self.client.post(self.claim_url(self.thief))
        self.thief.refresh_from_db()
        self.assertEqual(self.thief.created_by, self.player)

        # Too late: someone else has it.
        self.client.force_login(self.late)
        response = self.client.post(url)
        self.assertRedirects(
            response,
            reverse(
                "campaigns:detail",
                kwargs={
                    "slug": self.campaign.slug,
                    "hash": self.campaign.campaign_hash,
                },
            ),
            fetch_redirect_response=False,
        )
        self.wanderer.refresh_from_db()
        self.assertEqual(self.wanderer.created_by, self.newcomer)

    def test_the_invite_link_opens_the_join_dialog_for_newcomers_only(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # The page header needs a backdrop.
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.gif",
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
            b"\x00\x02\x02D\x01\x00;",
            content_type="image/gif",
        )
        self.campaign.save()
        invite = reverse(
            "campaigns:detail",
            kwargs={"slug": self.campaign.slug, "hash": self.campaign.campaign_hash},
        )
        plain = self.campaign.get_absolute_url()
        # (user, url): may_join (the dialog opens by itself), plays_already
        # (their characters instead), needs_invite (how to join).
        for user, url, expected in (
            (self.newcomer, invite, (True, False, False)),
            (None, invite, (True, False, False)),
            (self.game_master, invite, (True, False, False)),
            (self.player, invite, (False, True, False)),
            (None, plain, (False, False, True)),
            (self.newcomer, plain, (False, False, True)),
            (self.player, plain, (False, False, False)),
            (self.game_master, plain, (False, False, False)),
        ):
            with self.subTest(user=str(user), url=url):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                context = self.client.get(url).context
                self.assertEqual(
                    (
                        context["may_join"],
                        context["plays_already"],
                        context["needs_invite"],
                    ),
                    expected,
                )
                self.assertEqual(
                    context["own_characters"],
                    [self.hero] if user == self.player else [],
                )

        # The join dialog itself offers the hero's player no predefined one.
        self.client.force_login(self.player)
        self.assertEqual(self.join().context["own_characters"], [self.hero])

    def test_table_tokens_change_hands_with_the_character(self):
        from apps.rules.models import Foe, FoeType
        from apps.table_phasesix.tests.utils import TableObject

        table = make_table(self.campaign, "Harbour")
        pet = self.wanderer.characterfoe_set.create(
            foe=Foe.objects.create(
                name_de="Hound", type=FoeType.objects.create(name_de="Beasts")
            )
        )
        tokens = [
            make_token(table, "Wanderer", character=self.wanderer),
            make_token(table, "Hound", character_foe=pet),
        ]
        # Only members of the table may control a token: "late" plays a PC there.
        Character.objects.create(
            name="Late",
            created_by=self.late,
            campaign=self.campaign,
            pronoun=self.hero.pronoun,
            lineage=self.hero.lineage,
            currency_map=self.hero.currency_map,
        )
        for token in tokens:
            # Seeded for the GM who owned it; "late" was added by hand.
            token.controlled_by.add(self.game_master, self.late)

        def controllers():
            return [
                TableObject.objects.get(pk=token.pk).controller_ids()
                for token in tokens
            ]

        def controls(user):
            return [
                TableObject.objects.get(pk=token.pk).is_controlled_by(user)
                for token in tokens
            ]

        self.client.force_login(self.newcomer)
        self.client.post(self.claim_url(self.wanderer))
        self.assertEqual(controllers(), [sorted([self.newcomer.pk, self.late.pk])] * 2)
        self.wanderer.refresh_from_db()
        self.wanderer.change_player(self.player)
        self.assertEqual(controllers(), [sorted([self.player.pk, self.late.pk])] * 2)
        self.assertEqual(controls(self.newcomer), [False, False])
        self.assertEqual(controls(self.player), [True, True])
        self.wanderer.change_player(None)
        self.assertEqual(controllers(), [[self.late.pk]] * 2)
        self.assertEqual(controls(self.player), [False, False])

    def test_only_the_game_master_changes_the_player(self):
        self.wanderer.claim(self.newcomer)
        url = self.change_url(self.wanderer)
        for user in (self.player, self.newcomer):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(
                    self.client.post(url, {"player": user.pk}).status_code, 403
                )
        self.client.force_login(self.game_master)
        choices = dict(self.client.get(url).context["form"].fields["player"].choices)
        self.assertEqual(
            set(choices),
            {
                str(self.player.pk),
                str(self.newcomer.pk),
                str(self.game_master.pk),
                "nobody",
            },
        )

        # A PC goes to another player, as it is.
        response = self.client.post(url, {"player": self.player.pk})
        self.assertEqual(response.status_code, 302)
        self.wanderer.refresh_from_db()
        self.assertEqual(self.wanderer.created_by, self.player)
        # A predefined character goes back to the plot, owned by the GM.
        self.client.post(url, {"player": "nobody"})
        self.wanderer.refresh_from_db()
        self.assertEqual(
            (self.wanderer.campaign, self.wanderer.plot, self.wanderer.created_by),
            (None, self.plot, self.game_master),
        )
        self.assertIn(self.wanderer, self.campaign.free_pregens())
        # Another PC cannot go there.
        response = self.client.post(self.change_url(self.hero), {"player": "nobody"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("player"))
        # A free one goes straight to a player (register row action).
        self.client.post(self.change_url(self.thief), {"player": self.player.pk})
        self.thief.refresh_from_db()
        self.assertEqual(
            (self.thief.campaign, self.thief.created_by), (self.campaign, self.player)
        )
        # A free predefined character is no NPC to switch.
        switch = reverse(
            "campaigns:xhr_switch_npc",
            kwargs={"pk": self.campaign.pk, "character_pk": self.wanderer.pk},
        )
        self.assertEqual(self.client.post(switch).status_code, 404)
        # Characters of other campaigns are not the GM's to hand on.
        other = Campaign.objects.create(
            name="Other",
            created_by=self.player,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        Character.objects.filter(pk=self.hero.pk).update(campaign=other)
        self.assertEqual(self.client.get(self.change_url(self.hero)).status_code, 404)


class WebsocketRoomTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        owner = User.objects.create_user("room-owner")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Room campaign",
            created_by=owner,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        cls.character = Character.objects.create(
            name="Loner",
            slug="loner",
            pronoun=Pronoun.objects.create(
                nominative_de="they",
                dative_de="them",
                possessive_de="their",
                copula_verb_de="are",
            ),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=owner,
        )

    def consumer(self, room_name):
        from apps.campaigns.consumers import DiceConsumer

        consumer = DiceConsumer()
        consumer.scope = {"url_route": {"kwargs": {"room_name": room_name}}}
        consumer.channel_layer = Mock()
        consumer.channel_name = "test-channel"
        consumer.accept = Mock()
        consumer.close = Mock()
        consumer.room_name = room_name
        return consumer

    def test_only_room_names_with_a_valid_token_are_valid(self):
        from apps.campaigns.ws_rooms import is_valid_room_name

        for room in (self.campaign.ws_room_name, self.character.ws_room_name):
            with self.subTest(room=room):
                self.assertTrue(is_valid_room_name(room))
        tampered = self.campaign.ws_room_name[:-1] + "x"
        for room in (
            f"campaign-{self.campaign.id}",
            tampered,
            "campaign-x-y",
            "x",
            str(uuid4()),
        ):
            with self.subTest(room=room):
                self.assertFalse(is_valid_room_name(room))

    @patch("apps.campaigns.consumers.async_to_sync")
    def test_connect_accepts_only_valid_rooms(self, async_to_sync):
        consumer = self.consumer(f"campaign-{self.campaign.id}")

        consumer.connect()

        consumer.close.assert_called_once_with()
        consumer.accept.assert_not_called()

        consumer = self.consumer(self.campaign.ws_room_name)

        consumer.connect()

        consumer.accept.assert_called_once_with()
        consumer.close.assert_not_called()


@patch("apps.campaigns.consumers.roll_and_send")
class DiceConsumerAuthorisationTests(TestCase):
    """Rolls and reveals over the campaign socket follow the edit rights."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("game-master")
        cls.player = User.objects.create_user("player")
        cls.other_player = User.objects.create_user("other-player")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="epoch", type="e"
            ),
            currency_map=currency,
        )
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        lineage = Lineage.objects.create(name_de="Human")

        def character(name, user, **kwargs):
            return Character.objects.create(
                name=name,
                pronoun=pronoun,
                lineage=lineage,
                currency_map=currency,
                created_by=user,
                **kwargs,
            )

        cls.player_character = character("Zora", cls.player, campaign=cls.campaign)
        cls.npc = character(
            "Innkeeper", cls.game_master, plot=cls.campaign.get_or_create_plot()
        )
        cls.unowned = character("Wanderer", None)
        # The consumer only passes the foe token on; rolls.foe_token checks it.
        cls.foe_token = str(uuid4())

    def consumer(self, user, room_name=None):
        from apps.campaigns.consumers import DiceConsumer

        consumer = DiceConsumer()
        consumer.scope = {"user": user if user is not None else AnonymousUser()}
        consumer.room_name = room_name or self.campaign.ws_room_name
        consumer.channel_layer = Mock()
        consumer.channel_name = "test-channel"
        consumer.send = Mock()
        return consumer

    def roll(self, consumer, **target):
        consumer.receive(
            text_data=json.dumps(
                {"type": "dice_roll", "roll": "2d6", "header": "Hit", **target}
            )
        )

    def refusals(self, consumer):
        return [
            json.loads(call.kwargs["text_data"])
            for call in consumer.send.call_args_list
            if json.loads(call.kwargs["text_data"])["type"] == "refused"
        ]

    def test_character_rolls_follow_character_edit_rights(self, roll_and_send):
        for user, character, allowed in (
            (self.player, self.player_character, True),
            (self.game_master, self.player_character, True),
            (self.game_master, self.npc, True),
            (self.other_player, self.player_character, False),
            (self.player, self.npc, False),
            (None, self.player_character, False),
        ):
            with self.subTest(user=user, character=character):
                roll_and_send.reset_mock()
                consumer = self.consumer(user)

                # A character roll never carries a foe token along.
                self.roll(consumer, character=character.pk, foe_token=self.foe_token)

                self.assertEqual(roll_and_send.called, allowed)
                self.assertEqual(len(self.refusals(consumer)), 0 if allowed else 1)
                if allowed:
                    self.assertEqual(roll_and_send.call_args.kwargs["user"], user)
                    self.assertIsNone(roll_and_send.call_args.kwargs["foe_token_id"])

    def test_only_an_explicit_false_turns_crits_off(self, roll_and_send):
        """An attack mode without crits (burst fire) sends ``can_crit: false``."""
        for sent, can_crit in (
            ({}, True),
            ({"can_crit": False}, False),
            ({"can_crit": "x"}, True),
        ):
            with self.subTest(sent=sent):
                consumer = self.consumer(self.player)
                self.roll(consumer, character=self.player_character.pk, **sent)
                self.assertEqual(roll_and_send.call_args.kwargs["can_crit"], can_crit)

    def test_anyone_may_roll_for_a_character_nobody_owns(self, roll_and_send):
        # Like the sheet: a character without owner may be edited by anyone.
        for user in (None, self.other_player):
            with self.subTest(user=user):
                roll_and_send.reset_mock()
                consumer = self.consumer(user, self.unowned.ws_room_name)

                self.roll(consumer, character=self.unowned.pk)

                roll_and_send.assert_called_once()
                self.assertEqual(self.refusals(consumer), [])

    def test_campaign_rolls_need_the_game_master(self, roll_and_send):
        for user, allowed in (
            (self.game_master, True),
            (self.player, False),
            (self.other_player, False),
            (None, False),
        ):
            with self.subTest(user=user):
                roll_and_send.reset_mock()
                consumer = self.consumer(user)

                self.roll(consumer, campaign=self.campaign.pk, foe_token=self.foe_token)

                self.assertEqual(roll_and_send.called, allowed)
                refusals = self.refusals(consumer)
                self.assertEqual(len(refusals), 0 if allowed else 1)
                if allowed:
                    self.assertEqual(
                        roll_and_send.call_args.kwargs["foe_token_id"], self.foe_token
                    )
                else:
                    self.assertTrue(refusals[0]["message"])

    def test_rolls_for_other_rooms_are_ignored_without_a_refusal(self, roll_and_send):
        consumer = self.consumer(self.game_master, self.unowned.ws_room_name)

        for target in (
            {"campaign": self.campaign.pk},
            {"character": self.npc.pk},
            {"campaign": "x"},
            {"character": [1]},
        ):
            with self.subTest(target=target):
                self.roll(consumer, **target)

        roll_and_send.assert_not_called()
        self.assertEqual(self.refusals(consumer), [])

    def test_reveals_need_the_game_master(self, roll_and_send):
        for command in ("show_npc", "show_handout", "show_location", "show_foe"):
            for user, allowed in (
                (self.game_master, True),
                (self.player, False),
                (None, False),
            ):
                with self.subTest(command=command, user=user):
                    consumer = self.consumer(user)
                    model = consumer.reveal_models[command]
                    with patch.object(model.objects, "filter") as item_filter:
                        item_filter.return_value.first.return_value = None
                        consumer.receive(
                            text_data=json.dumps(
                                {
                                    "type": command,
                                    "campaign": self.campaign.pk,
                                    "item": 1,
                                }
                            )
                        )

                    self.assertEqual(item_filter.called, allowed)
                    self.assertEqual(len(self.refusals(consumer)), 0 if allowed else 1)
                    consumer.channel_layer.group_send.assert_not_called()

    def test_a_pet_roll_names_a_pet_of_the_rolling_character(self, roll_and_send):
        """A roll from a pet's sidebar sends ``pet``: the roll takes that pet's
        minimum. A pet of another character, or one sent with a campaign roll,
        rolls nothing; a roll without a pet leaves the minimum to the character."""
        from apps.characters.models import CharacterFoe
        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast")
        )
        pet = CharacterFoe.objects.create(character=self.player_character, foe=foe)
        npc_pet = CharacterFoe.objects.create(character=self.npc, foe=foe)
        for user, target, sent, minimum in (
            (self.player, {"character": self.player_character.pk}, pet.pk, 5),
            (self.player, {"character": self.player_character.pk}, None, None),
            (self.game_master, {"character": self.npc.pk}, npc_pet.pk, 5),
            (self.player, {"character": self.player_character.pk}, npc_pet.pk, False),
            (self.player, {"character": self.player_character.pk}, "x", False),
            (self.player, {"character": self.player_character.pk}, [1], False),
            (self.game_master, {"campaign": self.campaign.pk}, pet.pk, False),
        ):
            with self.subTest(target=target, pet=sent):
                roll_and_send.reset_mock()
                consumer = self.consumer(user)

                self.roll(consumer, pet=sent, **target)

                if minimum is False:
                    roll_and_send.assert_not_called()
                else:
                    self.assertEqual(
                        roll_and_send.call_args.kwargs["minimum_roll"], minimum
                    )

    def test_non_object_messages_are_ignored(self, roll_and_send):
        consumer = self.consumer(self.game_master)

        consumer.receive(text_data=json.dumps(["dice_roll"]))

        roll_and_send.assert_not_called()
        consumer.send.assert_not_called()


@patch("apps.campaigns.consumers._send_to_discord")
@patch("apps.campaigns.consumers.broadcast_roll")
@patch("apps.campaigns.consumers.get_channel_layer")
class RollAnnouncementTests(TestCase):
    """The roll message in the room carries what the sheets show live."""

    @classmethod
    def setUpTestData(cls):
        DiceConsumerAuthorisationTests.setUpTestData.__func__(cls)

    def test_an_initiative_roll_carries_the_new_latest_initiative(self, layer, *_):
        from unittest.mock import AsyncMock

        from apps.campaigns.consumers import send_roll

        layer.return_value.group_send = AsyncMock()
        character = self.player_character
        for save_to in ("initiative", None):
            with self.subTest(save_to=save_to):
                roll = send_roll(character.pk, "3d6", "Initiative", "", save_to=save_to)

                room, event = layer.return_value.group_send.call_args.args
                self.assertEqual(room, character.ws_room_name)
                character.refresh_from_db()
                if save_to:
                    self.assertEqual(
                        (
                            event["message"]["character_id"],
                            event["message"]["latest_initiative"],
                        ),
                        (character.pk, roll.get_sum()),
                    )
                    self.assertEqual(character.latest_initiative, roll.get_sum())
                else:
                    self.assertNotIn("latest_initiative", event["message"])
                    self.assertNotIn("character_id", event["message"])


@patch("apps.campaigns.consumers._send_to_discord")
@patch("apps.campaigns.consumers.broadcast_roll")
@patch("apps.campaigns.consumers.get_channel_layer")
class PetSocketRollTests(TestCase):
    """A pet's roll from its sidebar on the sheet rolls with the pet's own minimum
    (5+, a pet has none of its own yet); the roll stays its owner's."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.models import CharacterFoe
        from apps.rules.models import Foe, FoeType, Lineage

        DiceConsumerAuthorisationTests.setUpTestData.__func__(cls)
        Lineage.objects.filter(pk=cls.player_character.lineage_id).update(
            base_minimum_roll=4
        )
        cls.pet = CharacterFoe.objects.create(
            character=cls.player_character,
            foe=Foe.objects.create(
                name_en="Wolf", type=FoeType.objects.create(name_en="Beast")
            ),
        )

    def test_the_pet_rolls_with_5_and_its_owner_with_their_own(self, layer, *_):
        from unittest.mock import AsyncMock

        layer.return_value.group_send = AsyncMock()
        consumer = DiceConsumerAuthorisationTests.consumer(self, self.player)
        for sent, minimum in ((self.pet.pk, 5), (None, 4)):
            with self.subTest(pet=sent):
                DiceConsumerAuthorisationTests.roll(
                    self, consumer, character=self.player_character.pk, pet=sent
                )

                roll = Roll.objects.latest("pk")
                self.assertEqual(
                    (roll.character, roll.character_foe, roll.minimum_roll),
                    (self.player_character, None, minimum),
                )


class RollButtonVisibilityTests(TestCase):
    """Users without edit rights get no roll buttons that would be refused."""

    @classmethod
    def setUpTestData(cls):
        DiceConsumerAuthorisationTests.setUpTestData.__func__(cls)

    def sidebar(self, user, url):
        if user is not None:
            self.client.force_login(user)
        else:
            self.client.logout()
        return self.client.get(url).content.decode()

    def test_campaign_roll_sidebar(self):
        url = reverse(
            "campaigns:xhr_sidebar",
            kwargs={"pk": self.campaign.pk, "sidebar_template": "roll"},
        )
        self.assertIn("dice-roll", self.sidebar(self.game_master, url))
        self.assertNotIn("dice-roll", self.sidebar(self.player, url))

    def test_character_dice_sidebar(self):
        url = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.player_character.pk, "sidebar_template": "dice"},
        )
        self.assertIn("dice-roll", self.sidebar(self.player, url))
        self.assertIn("dice-roll", self.sidebar(self.game_master, url))
        self.assertNotIn("dice-roll", self.sidebar(self.other_player, url))
        self.assertNotIn("dice-roll", self.sidebar(None, url))


WORLD_HOSTS = ["phasesix.org", "tirakans-reiche.de", "localhost", "testserver"]


def allow_socket_origins(test, hosts):
    """Let the campaign socket's origin check accept ``hosts`` for this test.

    ``AllowedHostsOriginValidator`` copies ALLOWED_HOSTS at import, which
    override_settings can't reach.
    """
    from apps.campaigns.routing import websocket_urlpatterns

    for route in websocket_urlpatterns:
        patcher = patch.object(route.callback, "allowed_origins", hosts)
        patcher.start()
        test.addCleanup(patcher.stop)


@override_settings(ALLOWED_HOSTS=WORLD_HOSTS)
class RoomUrlTests(TestCase):
    """The dice socket lives on the host of the page, so the session cookie goes along."""

    def test_tag_follows_the_host_and_scheme_of_the_request(self):
        from django.template import Template

        template = Template("{% load campaign_extras %}{% ws_room_url name %}")
        for headers, expected in (
            (
                {"HTTP_HOST": "phasesix.org", "secure": True},
                "wss://phasesix.org/ws/campaign/campaign-1-x/",
            ),
            (
                {"HTTP_HOST": "tirakans-reiche.de", "secure": True},
                "wss://tirakans-reiche.de/ws/campaign/campaign-1-x/",
            ),
            (
                {"HTTP_HOST": "localhost:8104", "secure": False},
                "ws://localhost:8104/ws/campaign/campaign-1-x/",
            ),
            # Behind the proxy, its headers decide host and scheme.
            (
                {
                    "HTTP_HOST": "web:4444",
                    "HTTP_X_FORWARDED_HOST": "tirakans-reiche.de",
                    "HTTP_X_FORWARDED_PROTO": "https",
                },
                "wss://tirakans-reiche.de/ws/campaign/campaign-1-x/",
            ),
        ):
            with self.subTest(headers=headers):
                request = RequestFactory().get("/", **headers)
                self.assertEqual(
                    template.render(
                        Context({"request": request, "name": "campaign-1-x"})
                    ),
                    expected,
                )


@override_settings(
    ALLOWED_HOSTS=WORLD_HOSTS,
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
)
class WorldDomainRollTests(TransactionTestCase):
    """End to end through the ASGI stack: the session cookie of the world domain
    authenticates the socket, so the owner's roll is accepted."""

    def setUp(self):
        DiceConsumerAuthorisationTests.setUpTestData.__func__(self)
        allow_socket_origins(self, WORLD_HOSTS)

    def session_cookie(self, user):
        from django.contrib.auth import (
            BACKEND_SESSION_KEY,
            HASH_SESSION_KEY,
            SESSION_KEY,
        )
        from django.contrib.sessions.backends.db import SessionStore

        store = SessionStore()
        store[SESSION_KEY] = str(user.pk)
        store[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
        store[HASH_SESSION_KEY] = user.get_session_auth_hash()
        store.create()
        return store.session_key

    async def roll(self, cookie):
        from channels.testing import WebsocketCommunicator

        from phasesix.asgi import application

        headers = [
            (b"host", b"tirakans-reiche.de"),
            (b"origin", b"https://tirakans-reiche.de"),
        ]
        if cookie:
            headers.append((b"cookie", f"sessionid={cookie}".encode()))
        socket = WebsocketCommunicator(
            application,
            f"/ws/campaign/{self.player_character.ws_room_name}/",
            headers=headers,
        )
        try:
            connected, _code = await socket.connect()
            self.assertTrue(connected)
            await socket.send_json_to(
                {
                    "type": "dice_roll",
                    "roll": "2d6",
                    "header": "Agility",
                    "character": self.player_character.pk,
                }
            )
            return await socket.receive_json_from(timeout=5)
        finally:
            await socket.disconnect()

    @patch("apps.campaigns.consumers._send_to_discord")
    def test_owner_roll_on_a_world_domain_is_accepted(self, _discord):
        from asgiref.sync import async_to_sync

        from apps.campaigns.models import Roll

        # Without the session cookie the socket's user is anonymous.
        self.assertEqual(async_to_sync(self.roll)(None)["type"], "refused")
        cookie = self.session_cookie(self.player)

        message = async_to_sync(self.roll)(cookie)

        self.assertEqual(message["type"], "dice_roll")
        self.assertEqual(message["message"]["header"], "Agility")
        self.assertEqual(
            Roll.objects.filter(character=self.player_character).count(), 1
        )


@override_settings(
    ALLOWED_HOSTS=["phasesix.org", "tirakans-reiche.de", "division-v.de"],
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
)
class DiceSocketOriginTests(TransactionTestCase):
    """Only pages of our own hosts may open the campaign socket."""

    def setUp(self):
        DiceConsumerAuthorisationTests.setUpTestData.__func__(self)
        allow_socket_origins(
            self, ["phasesix.org", "tirakans-reiche.de", "division-v.de"]
        )

    async def connect(self, origin):
        from channels.routing import URLRouter
        from channels.testing import WebsocketCommunicator

        from apps.campaigns.routing import websocket_urlpatterns

        headers = [(b"origin", origin)] if origin else []
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/campaign/{self.campaign.ws_room_name}/",
            headers=headers,
        )
        socket.scope["user"] = AnonymousUser()
        try:
            connected, _code = await socket.connect()
        finally:
            await socket.disconnect()
        return connected

    def test_only_pages_of_the_brand_hosts_may_connect(self):
        from asgiref.sync import async_to_sync

        for origin, allowed in (
            (b"https://phasesix.org", True),
            (b"https://tirakans-reiche.de", True),
            (b"https://division-v.de", True),
            (b"https://evil.example", False),
            (b"https://public.phasesix.org", False),
            (b"null", False),
            (None, False),
        ):
            with self.subTest(origin=origin):
                self.assertEqual(async_to_sync(self.connect)(origin), allowed)


class CampaignPlotTemplateTests(TestCase):
    """Private plot masters stay with their owner; adopting never deletes NPCs."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.plots.models import Handout, Plot, PlotElement
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("template-gm")
        cls.author = User.objects.create_user("template-author")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="template-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="template-world", type="w"
        )
        # The generic world, which create_data offers everyone.
        World.objects.create(
            name_de="Generic",
            brand_name_de="Generic",
            slug="template-generic",
            extension=cls.world,
            is_default=True,
            is_active=False,
        )
        cls.campaign = Campaign.objects.create(
            name="Adopting campaign",
            created_by=cls.game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )
        cls.author_campaign = Campaign.objects.create(
            name="Author campaign",
            created_by=cls.author,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )
        cls.campaign_plot = Plot.objects.create(
            name="Current plot",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        element = PlotElement.objects.create(plot=cls.campaign_plot, name="Start")
        cls.handout = Handout.objects.create(
            plot=element.plot, name="Map", description=""
        )
        element.handouts.add(cls.handout)
        cls.npc = Character.objects.create(
            name="Old guide",
            created_by=cls.game_master,
            plot=cls.campaign_plot,
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=cls.currency,
        )
        element.npc.add(cls.npc)

        author_plot = Plot.objects.create(
            name="Author plot",
            player_abstract="",
            gm_description="Private notes",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.author,
            campaign=cls.author_campaign,
        )
        PlotElement.objects.create(plot=author_plot, name="Private start")
        # Masters start published; staff can make one private again.
        cls.private_master = author_plot.make_master(cls.author, name="Private")
        cls.private_master.is_homebrew = True
        cls.private_master.save()
        cls.published_master = author_plot.make_master(cls.author, name="Published")

    def post(self, name, **kwargs):
        self.client.force_login(self.game_master)
        return self.client.post(reverse(f"campaigns:{name}", kwargs=kwargs))

    def test_dramaturgy_plot_cards_show_wiki_labels_instead_of_tags(self):
        self.campaign_plot.delete_with_content()
        self.published_master.player_abstract = (
            "Ride to [[asgoran|Asgoran]] and [[brann]].{{gate|right}}"
        )
        self.published_master.save()
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "dramaturgy"},
            )
        )

        # Another user's private master is not offered.
        self.assertEqual(
            list(response.context["available_plots"]), [self.published_master]
        )
        self.assertContains(response, "Ride to Asgoran and brann.")
        self.assertNotContains(response, "[[")
        self.assertNotContains(response, "{{")

    def test_masters_are_adopted_only_by_who_may_see_them(self):
        from apps.plots.models import Handout

        self.client.force_login(self.game_master)
        preview = self.client.get(
            reverse(
                "campaigns:xhr_plot_preview",
                kwargs={"pk": self.campaign.pk, "plot_pk": self.private_master.pk},
            )
        )
        adopt = self.post(
            "xhr_assign_plot", pk=self.campaign.pk, plot_pk=self.private_master.pk
        )
        start = self.client.get(
            reverse(
                "campaigns:create_data",
                kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
            ),
            {"plot_pk": self.private_master.pk},
        )

        self.assertEqual(preview.status_code, 403)
        self.assertEqual(adopt.status_code, 403)
        self.assertEqual(start.status_code, 404)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.plot, self.campaign_plot)

        # Nor is a published master of a world the GM may not view: it is
        # neither offered on the start page nor adopted by id.
        world = World.objects.create(
            name_de="Private world",
            brand_name_de="Private",
            slug="adopt-private-world",
            extension=self.world,
            created_by=self.author,
        )
        self.assertNotIn(
            self.published_master,
            self.client.get(reverse("campaigns:create")).context["plots"],
        )
        adopt = self.post(
            "xhr_assign_plot", pk=self.campaign.pk, plot_pk=self.published_master.pk
        )
        self.assertEqual(adopt.status_code, 403)
        world.visibility = World.Visibility.PUBLIC
        world.save()

        # A published master replaces the plot, with its NPCs and material.
        response = self.post(
            "xhr_assign_plot", pk=self.campaign.pk, plot_pk=self.published_master.pk
        )

        self.assertEqual(response.status_code, 200)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.plot.cloned_from, self.published_master)
        self.assertEqual(self.campaign.plot.created_by, self.game_master)
        self.assertFalse(Character.objects.filter(pk=self.npc.pk).exists())
        self.assertFalse(Handout.objects.filter(pk=self.handout.pk).exists())

        # The owner may adopt their private master.
        self.client.force_login(self.author)
        response = self.client.post(
            reverse(
                "campaigns:xhr_assign_plot",
                kwargs={
                    "pk": self.author_campaign.pk,
                    "plot_pk": self.private_master.pk,
                },
            )
        )

        self.assertEqual(response.status_code, 200)
        self.author_campaign.refresh_from_db()
        self.assertEqual(self.author_campaign.plot.cloned_from, self.private_master)

    def test_adopting_a_master_copies_its_pregens_and_setting(self):
        from apps.characters.models import Character

        master = self.published_master
        master.custom_characters_allowed = False
        master.save()
        pregen = Character.objects.create(
            name="Wanderer",
            created_by=self.author,
            plot=master,
            is_pregen=True,
            pronoun=self.npc.pronoun,
            lineage=self.npc.lineage,
            currency_map=self.currency,
        )
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )

        # Assigned to an existing campaign, a master leaves its career points
        # alone: they feed the reputation of the characters already there.
        master.starting_template_points = 9
        master.save()
        Campaign.objects.filter(pk=self.campaign.pk).update(starting_template_points=4)
        adopted = self.post("xhr_assign_plot", pk=self.campaign.pk, plot_pk=master.pk)
        self.assertEqual(
            Campaign.objects.get(pk=self.campaign.pk).starting_template_points, 4
        )
        created = self.client.post(
            f"{url}?plot_pk={master.pk}",
            {
                "name": "From master",
                "currency_map": self.currency.pk,
                "starting_template_points": 0,
            },
        )

        self.assertEqual(adopted.status_code, 200)
        self.assertEqual(created.status_code, 302)
        for campaign in (
            Campaign.objects.get(pk=self.campaign.pk),
            Campaign.objects.get(name="From master"),
        ):
            with self.subTest(campaign=campaign.name):
                copy = campaign.plot.pregens().get()
                self.assertEqual(
                    (copy.name, copy.cloned_from, copy.created_by),
                    ("Wanderer", pregen, self.game_master),
                )
                self.assertFalse(campaign.custom_characters_allowed)
                self.assertTrue(campaign.has_pregens)
                self.assertFalse(Character.objects.npcs_of(campaign).exists())

        # A copy of the campaign keeps both; a master made from its plot takes
        # the campaign's setting, which the GM may have changed.
        campaign = Campaign.objects.get(pk=self.campaign.pk)
        campaign.custom_characters_allowed = True
        campaign.save()
        clone = campaign.clone()
        self.assertTrue(clone.custom_characters_allowed)
        self.assertEqual(clone.plot.pregens().get().name, "Wanderer")
        Campaign.objects.filter(pk=clone.pk).update(custom_characters_allowed=False)
        new_master = Campaign.objects.get(pk=clone.pk).plot.make_master(
            self.author, name="Again"
        )
        self.assertFalse(new_master.custom_characters_allowed)
        self.assertEqual(new_master.pregens().get().name, "Wanderer")

    def test_removing_the_plot_deletes_its_npcs(self):
        from apps.characters.models import Character
        from apps.plots.models import Handout, Plot

        response = self.post("xhr_remove_plot", pk=self.campaign.pk)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Plot.objects.filter(pk=self.campaign_plot.pk).exists())
        self.assertFalse(Character.objects.filter(pk=self.npc.pk).exists())
        self.assertFalse(Handout.objects.filter(pk=self.handout.pk).exists())

    def test_remove_plot_modal_warns_that_npcs_are_deleted(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse("campaigns:xhr_remove_plot_modal", kwargs={"pk": self.campaign.pk})
        )

        self.assertContains(response, "alert-danger")
        self.assertContains(response, gettext("Delete plot and its NPCs"))
        self.assertContains(response, self.campaign_plot.name)


class CampaignDeletionTests(TestCase):
    """The game master deletes a campaign with what is only the campaign's."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap, ItemType, ProtectionType
        from apps.characters.models import Pronoun
        from apps.plots.models import Handout, Location, Plot, PlotElement
        from apps.rules.models import (
            Extension,
            Foe,
            FoeAction,
            FoeType,
            Lineage,
            Template,
            TemplateCategory,
        )

        cls.game_master = User.objects.create_user("delete-gm")
        cls.player = User.objects.create_user("delete-player")
        cls.stranger = User.objects.create_user("delete-stranger")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="delete-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="delete-world", type="w"
        )
        cls.campaign = cls.create_campaign("Doomed campaign")
        cls.other_campaign = cls.create_campaign("Other campaign")
        cls.item_type = ItemType.objects.create(name_de="Tools")
        cls.foe_type = FoeType.objects.create(name_de="Beasts")
        campaign_brew = {"is_homebrew": True, "homebrew_campaign": cls.campaign}

        # The campaign's homebrew: a lineage and an item its player character
        # uses, a reviewed template and a foe with its action nobody uses.
        cls.lineage = Lineage.objects.create(name_de="Brewed folk", **campaign_brew)
        cls.used_item = cls.item("Used tool", **campaign_brew)
        cls.unused_item = cls.item("Unused tool", **campaign_brew)
        cls.template = Template.objects.create(
            name_de="Reviewed craft",
            category=TemplateCategory.objects.create(name_de="Crafts"),
            keep_as_homebrew=True,
            **campaign_brew,
        )
        cls.foe = Foe.objects.create(
            name_de="Brewed wolf", type=cls.foe_type, **campaign_brew
        )
        cls.foe_action = FoeAction.objects.create(
            foe=cls.foe, name_de="Bite", effect_de="Hurts.", **campaign_brew
        )
        cls.foe_feature = cls.foe.foefeature_set.create(
            name_de="Pack hunter", description_de="Never alone.", **campaign_brew
        )
        cls.foe_protection = cls.foe.foeprotection_set.create(
            protection_type=ProtectionType.objects.create(name_de="Fur"),
            value=1,
            **campaign_brew,
        )
        cls.canon_item = cls.item(
            "Promoted tool", is_homebrew=False, homebrew_campaign=cls.campaign
        )
        cls.other_brew = cls.item(
            "Other tool", is_homebrew=True, homebrew_campaign=cls.other_campaign
        )

        pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        cls.pc = Character.objects.create(
            name="Survivor",
            created_by=cls.player,
            campaign=cls.campaign,
            pronoun=pronoun,
            lineage=cls.lineage,
            currency_map=cls.currency,
        )
        cls.pc.characteritem_set.create(item=cls.used_item, quantity=1)
        cls.pc_brew = cls.item(
            "Survivor's tool",
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            homebrew_character=cls.pc,
        )

        # The plot copy with a scene, an NPC, a handout and a location.
        cls.plot = Plot.objects.create(
            name="Doomed plot",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        chapter = PlotElement.objects.create(plot=cls.plot, name="Chapter")
        cls.scene = PlotElement.objects.create(
            plot=cls.plot, parent=chapter, name="Scene"
        )
        cls.handout = Handout.objects.create(
            plot=cls.scene.plot, name="Letter", description=""
        )
        cls.location = Location.objects.create(
            plot=cls.scene.plot, name="Tower", description=""
        )
        cls.scene.handouts.add(cls.handout)
        cls.scene.locations.add(cls.location)
        cls.npc = Character.objects.create(
            name="Plot NPC",
            created_by=cls.game_master,
            plot=cls.plot,
            pronoun=pronoun,
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=cls.currency,
        )
        cls.scene.npc.add(cls.npc)
        cls.npc.characteritem_set.create(item=cls.unused_item, quantity=1)
        cls.pregen = Character.objects.create(
            name="Plot pregen",
            created_by=cls.game_master,
            plot=cls.plot,
            is_pregen=True,
            pronoun=pronoun,
            lineage=cls.npc.lineage,
            currency_map=cls.currency,
        )

        # Masters published from the campaign record it in homebrew_campaign.
        cls.master = cls.create_master("Published master", is_homebrew=False)
        cls.private_master = cls.create_master("Private master", is_homebrew=True)
        cls.lore = Foe.objects.create(
            name_de="Lore wolf",
            type=cls.foe_type,
            is_homebrew=True,
            homebrew_plot=cls.master,
            copied_from=cls.foe,
        )
        master_element = PlotElement.objects.create(plot=cls.master, name="Den")
        master_element.foes.add(cls.lore)
        # A foe of the campaign a master still links is kept for the master.
        cls.linked_foe = Foe.objects.create(
            name_de="Linked wolf", type=cls.foe_type, **campaign_brew
        )
        master_element.foes.add(cls.linked_foe)

        cls.table = make_table(cls.campaign, "Ruins")
        Roll.objects.create(campaign=cls.campaign, character=cls.pc, results_csv="6")
        cls.url = reverse(
            "campaigns:xhr_delete_campaign", kwargs={"pk": cls.campaign.pk}
        )

    @classmethod
    def create_campaign(cls, name):
        return Campaign.objects.create(
            name=name,
            created_by=cls.game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    @classmethod
    def create_master(cls, name, is_homebrew):
        from apps.plots.models import Plot

        return Plot.objects.create(
            name=name,
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            is_homebrew=is_homebrew,
            homebrew_campaign=cls.campaign,
        )

    @classmethod
    def item(cls, name, **fields):
        from apps.armory.models import Item

        return Item.objects.create(
            name_de=name, type=cls.item_type, weight=1, price=1, **fields
        )

    def test_only_the_game_master_may_delete_the_campaign(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 403)
                response = self.client.post(self.url, {"name": self.campaign.name})
                self.assertEqual(response.status_code, 403)
        self.client.logout()
        response = self.client.post(self.url, {"name": self.campaign.name})
        self.assertEqual(response.status_code, 302)  # to the login page

        # The game master has to type the campaign's name.
        self.client.force_login(self.game_master)
        response = self.client.post(self.url, {"name": "Doomed"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertTrue(Campaign.objects.filter(pk=self.campaign.pk).exists())

    def test_deleting_removes_what_only_the_campaign_has(self):
        from apps.armory.models import Item
        from apps.plots.models import Handout, Location, Plot, PlotElement
        from apps.rules.models import Foe, FoeAction, Lineage, Template
        from apps.table_phasesix.tests.utils import Table

        self.client.force_login(self.game_master)
        modal = self.client.get(self.url)
        self.assertEqual(
            (
                modal.context["plot"],
                modal.context["element_count"],
                modal.context["npc_count"],
                modal.context["pregen_count"],
                modal.context["homebrew_count"],
                modal.context["table_count"],
                modal.context["roll_count"],
                modal.context["player_characters"],
            ),
            # Unused item, template and foe (its action, feature and
            # protection go with it); the PC's lineage and item stay.
            (self.plot, 2, 1, 1, 3, 1, 1, [self.pc]),
        )
        # The modal counts in a rolled-back run of the deletion.
        self.assertTrue(Item.objects.filter(pk=self.unused_item.pk).exists())
        self.assertTrue(Character.objects.filter(pk=self.npc.pk).exists())

        response = self.client.post(
            self.url,
            {"name": f" {self.campaign.name} "},
            headers={"hx-request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["HX-Redirect"], self.game_master.profile.get_absolute_url()
        )
        self.assertFalse(Campaign.objects.filter(pk=self.campaign.pk).exists())
        self.assertFalse(Plot.objects.filter(pk=self.plot.pk).exists())
        self.assertFalse(PlotElement.objects.filter(pk=self.scene.pk).exists())
        self.assertFalse(
            Character.objects.filter(pk__in=[self.npc.pk, self.pregen.pk]).exists()
        )
        self.assertFalse(Handout.objects.filter(pk=self.handout.pk).exists())
        self.assertFalse(Location.objects.filter(pk=self.location.pk).exists())
        self.assertFalse(Table.objects.filter(pk=self.table.pk).exists())
        self.assertFalse(Roll.objects.exists())
        self.assertFalse(Item.objects.filter(pk=self.unused_item.pk).exists())
        self.assertFalse(Template.objects.filter(pk=self.template.pk).exists())
        self.assertFalse(Foe.objects.filter(pk=self.foe.pk).exists())
        self.assertFalse(FoeAction.objects.filter(pk=self.foe_action.pk).exists())
        self.assertFalse(type(self.foe_feature).objects.exists())
        self.assertFalse(type(self.foe_protection).objects.exists())

        # The player character only leaves the campaign and keeps its sheet:
        # homebrew it uses becomes its own, homebrew it made stays its own.
        self.pc.refresh_from_db()
        self.assertIsNone(self.pc.campaign)
        self.assertEqual(self.pc.lineage, self.lineage)
        self.assertEqual(
            list(self.pc.characteritem_set.values_list("item", flat=True)),
            [self.used_item.pk],
        )
        for obj in (
            Lineage.objects.get(pk=self.lineage.pk),
            self.used_item,
            self.pc_brew,
        ):
            with self.subTest(homebrew=str(obj)):
                obj.refresh_from_db()
                self.assertEqual(
                    (obj.is_homebrew, obj.homebrew_campaign, obj.homebrew_character),
                    (True, None, self.pc),
                )
        # Canon that came from the campaign and other campaigns' homebrew stay.
        self.assertTrue(Item.objects.filter(pk=self.canon_item.pk).exists())
        self.other_brew.refresh_from_db()
        self.assertEqual(self.other_brew.homebrew_campaign, self.other_campaign)

    def test_master_plots_from_the_campaign_survive_with_their_lore(self):
        from apps.plots.models import Plot
        from apps.rules.models import Foe

        self.client.force_login(self.game_master)
        self.client.post(self.url, {"name": self.campaign.name})

        self.assertFalse(Campaign.objects.filter(pk=self.campaign.pk).exists())
        for master in (self.master, self.private_master):
            with self.subTest(master=master.name):
                master.refresh_from_db()
                self.assertIsNone(master.homebrew_campaign)
                self.assertTrue(master.is_master)
        self.lore.refresh_from_db()
        self.assertEqual(self.lore.homebrew_plot, self.master)
        self.assertIsNone(self.lore.copied_from)
        # The campaign's foe the master links stays linked, without an owner.
        self.linked_foe.refresh_from_db()
        self.assertIsNone(self.linked_foe.homebrew_campaign)
        self.assertEqual(
            set(Plot.objects.get(pk=self.master.pk).plotelement_set.get().foes.all()),
            {self.lore, self.linked_foe},
        )
        self.assertEqual(Foe.objects.filter(homebrew_plot=self.master).count(), 1)


class CampaignDataPageTests(TestCase):
    """The last creation step: floating fields, a summary, plot_pk passthrough."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        cls.user = User.objects.create_user("data-gm")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="data-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="data-world", type="w"
        )
        # The generic world, which create_data offers everyone.
        World.objects.create(
            name_de="Generic",
            brand_name_de="Generic",
            slug="data-generic",
            extension=cls.world,
            is_default=True,
            is_active=False,
        )
        cls.extension = Extension.objects.create(
            name_de="Magic", identifier="data-magic", type="x"
        )
        cls.master = Plot.objects.create(
            name="The haunted mill",
            player_abstract="Something walks at night.",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.user,
        )
        # A campaign started from the master takes over its extensions.
        cls.master.extensions.add(cls.extension)
        cls.url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": cls.world.pk, "epoch_pk": cls.epoch.pk},
        )

    def setUp(self):
        self.client.force_login(self.user)

    def test_page_uses_floating_fields_and_sums_up_the_choices(self):
        response = self.client.get(
            self.url, {"extensions": self.extension.pk, "plot_pk": self.master.pk}
        )

        # name, in game date, abstract, currency map, career points
        self.assertContains(response, 'form-floating"', count=5)
        # The world extension has no core world: the campaign gets its own.
        self.assertEqual(
            response.context["creation_summary"],
            {
                "world": gettext("Your own world"),
                "epoch": self.epoch,
                "extensions": ANY,
                "plot": self.master,
            },
        )
        self.assertEqual(
            list(response.context["creation_summary"]["extensions"]), [self.extension]
        )
        self.assertContains(response, "The haunted mill")
        self.assertContains(
            response,
            f'action="?extensions={self.extension.pk}&amp;plot_pk={self.master.pk}"',
        )

    def test_plot_of_another_world_is_reported_as_a_form_error(self):
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        other = Plot.objects.create(
            name="Elsewhere",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=Extension.objects.create(
                name_de="Other", identifier="data-other", type="w"
            ),
            created_by=self.user,
        )

        response = self.client.post(
            f"{self.url}?plot_pk={other.pk}",
            {
                "name": "Mismatch",
                "currency_map": self.currency.pk,
                "starting_template_points": 0,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["form"].non_field_errors()), 1)
        self.assertFalse(Campaign.objects.filter(name="Mismatch").exists())
        self.assertContains(response, 'class="list-unstyled text-danger"')

    def test_campaign_from_a_master_takes_its_extensions_and_backdrop(self):
        from pathlib import Path

        from django.core.files.base import ContentFile

        from apps.rules.models import Extension
        from apps.table_phasesix.tests.utils import image_bytes

        other = Extension.objects.create(
            name_de="Steam", identifier="data-steam", type="x"
        )
        self.master.backdrop_image.save(
            "mill.png", ContentFile(image_bytes((32, 9))), save=False
        )
        self.master.image.save("wheel.png", ContentFile(image_bytes()), save=False)
        self.master.backdrop_image_focal_x = 30
        self.master.save()

        response = self.client.post(
            f"{self.url}?extensions={other.pk}&plot_pk={self.master.pk}",
            {
                "name": "Master scope",
                "currency_map": self.currency.pk,
                "starting_template_points": 10,
            },
        )

        campaign = Campaign.objects.get(name="Master scope")
        self.assertRedirects(
            response, campaign.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertEqual(campaign.plot.cloned_from, self.master)
        self.assertEqual(campaign.epoch_extension, self.epoch)
        self.assertEqual(list(campaign.extensions.all()), [self.extension])
        # Campaign and campaign plot get their own copies of the images, whose
        # names tell nothing of the master's.
        for copy in (campaign, campaign.plot):
            with self.subTest(copy=copy):
                for field in ("image", "backdrop_image"):
                    original = Path(getattr(self.master, field).name).stem
                    self.assertTrue(getattr(copy, field))
                    self.assertNotIn(original, getattr(copy, field).name)
                self.assertEqual(copy.backdrop_image_focal_x, 30)


class CampaignPlotContentEntryPointTests(TestCase):
    """Foes and characters added from outside the plot editor land in the plot."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.rules.models import Extension, Foe, FoeType

        cls.game_master = User.objects.create_user("entry-gm")
        cls.stranger = User.objects.create_user("entry-stranger")
        cls.extra = Extension.objects.create(
            name_de="Extra", identifier="entry-extra", type="x"
        )
        cls.campaign = Campaign.objects.create(
            name="Entry campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="entry-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="entry-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.campaign.extensions.add(cls.extra)
        cls.beasts = FoeType.objects.create(name_de="Beasts")
        # A foe of the campaign's world, as on its wiki page.
        cls.wolf = Foe.objects.create(name_de="Wolf", type=cls.beasts)
        cls.wolf.extensions.add(cls.campaign.world_extension)

    def add_foe(self, user, foe=None):
        self.client.force_login(user)
        return self.client.post(
            reverse(
                "campaigns:xhr_add_foe",
                kwargs={"pk": self.campaign.pk, "foe_pk": (foe or self.wolf).pk},
            )
        )

    def other_campaign(self):
        return Campaign.objects.create(
            name="Other campaign",
            created_by=self.stranger,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )

    def test_only_the_game_master_may_add_a_foe(self):
        from apps.plots.models import Plot
        from apps.rules.models import Foe

        foreign = Foe.objects.create(
            name_de="Fen witch",
            type=self.beasts,
            is_homebrew=True,
            homebrew_campaign=self.other_campaign(),
        )
        foreign.extensions.add(self.campaign.world_extension)

        self.assertEqual(self.add_foe(self.stranger).status_code, 403)
        # Another campaign's homebrew is refused by id.
        self.assertEqual(self.add_foe(self.game_master, foreign).status_code, 404)

        self.assertFalse(Plot.objects.filter(campaign=self.campaign).exists())

    def test_game_master_adds_foes_to_the_plots_pool(self):
        from apps.plots.models import STUB_PLOT_MARKER, PlotElement
        from apps.rules.models import Extension, Foe

        # The campaign gets its stub plot once.
        plot = self.campaign.get_or_create_plot()
        self.assertEqual(
            (plot.campaign, plot.name, plot.created_by, plot.gm_description),
            (self.campaign, self.campaign.name, self.game_master, STUB_PLOT_MARKER),
        )
        self.assertEqual(list(plot.extensions.all()), [self.extra])
        self.assertEqual(self.campaign.get_or_create_plot(), plot)
        alien = Foe.objects.create(name_de="Sand worm", type=self.beasts)
        alien.extensions.add(
            Extension.objects.create(
                name_de="Elsewhere", identifier="entry-elsewhere", type="w"
            )
        )
        own = Foe.objects.create(
            name_de="Moor hag",
            type=self.beasts,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        # Another campaign's homebrew the plot already links, e.g. from the
        # master plot it was copied from.
        linked = Foe.objects.create(
            name_de="Bog troll",
            type=self.beasts,
            is_homebrew=True,
            homebrew_campaign=self.other_campaign(),
        )
        PlotElement.objects.create(plot=plot, name="Mill", ordering=4).foes.add(linked)

        for foe in (self.wolf, alien, own, linked):
            with self.subTest(foe=foe.name):
                self.assertEqual(self.add_foe(self.game_master, foe).status_code, 200)

        # On the plot, in no scene; the linked one stays where it is.
        self.assertEqual(set(plot.foes.all()), {self.wolf, alien, own, linked})
        self.assertEqual(set(plot.unassigned_foes()), {self.wolf, alien, own})
        self.assertEqual(plot.plotelement_set.count(), 1)
        # The campaign's own homebrew is never out of scope.
        self.assertEqual(
            set(self.campaign.out_of_scope_content()["foes"]), {alien, linked}
        )

    def test_wiki_page_foe_picker_offers_own_campaigns_of_the_world(self):
        from apps.campaigns.foe_campaigns import foe_campaigns
        from apps.campaigns.models import CampaignArchive
        from apps.rules.models import Extension, Foe
        from apps.worlds.models import WikiPage

        world = World.objects.create(
            is_core=True,
            name_de="Moorland",
            slug="entry-moorland",
            extension=self.campaign.world_extension,
        )
        page = WikiPage.objects.create(name_de="Wolf", slug="entry-wolf", world=world)
        self.wolf.wiki_page = page
        self.wolf.save()

        def campaign(name, user=None, **fields):
            fields.setdefault("world_extension", self.campaign.world_extension)
            return Campaign.objects.create(
                name=name,
                created_by=user or self.game_master,
                epoch_extension=self.campaign.epoch_extension,
                currency_map=self.campaign.currency_map,
                **fields,
            )

        recent = campaign("Recent")
        Roll.objects.create(campaign=recent, results_csv="6")
        recent.get_or_create_plot().foes.add(self.wolf)
        archived = campaign("Archived")
        CampaignArchive.objects.create(campaign=archived, user=self.game_master)
        own_world = World.objects.create_own("Own", self.game_master)
        # Set in another world, or someone else's: never offered.
        campaign("Own world", world=own_world)
        campaign(
            "Elsewhere",
            world_extension=Extension.objects.create(
                name_de="Elsewhere", identifier="entry-pick-else", type="w"
            ),
        )
        campaign("Stranger's", user=self.stranger)

        url = reverse("campaigns:xhr_foe_campaign_picker", args=[page.pk])
        self.client.force_login(self.game_master)
        choices = self.client.get(url).context["choices"]
        # Recently active first, the archived one tucked away.
        self.assertEqual(choices.active, [recent, self.campaign])
        self.assertEqual(
            [c.has_foe for c in choices.active + choices.archived], [True, False, False]
        )
        self.assertEqual(choices.archived, [archived])
        self.assertTrue(
            foe_campaigns(self.game_master, own_world, self.wolf).filter(
                name="Own world"
            )
        )
        self.client.force_login(self.stranger)
        self.assertEqual(
            [c.name for c in self.client.get(url).context["choices"].active],
            ["Stranger's"],
        )

        with self.subTest("another campaign's homebrew only where it is linked"):
            self.wolf.is_homebrew = True
            self.wolf.homebrew_campaign = self.other_campaign()
            self.wolf.save()
            self.assertEqual(
                list(foe_campaigns(self.game_master, world, self.wolf)), [recent]
            )

        with self.subTest("a page without a foe"):
            Foe.objects.filter(pk=self.wolf.pk).update(wiki_page=None)
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_picker_add_answers_with_the_added_row(self):
        self.client.force_login(self.game_master)
        response = self.client.post(
            reverse(
                "campaigns:xhr_add_foe",
                kwargs={"pk": self.campaign.pk, "foe_pk": self.wolf.pk},
            ),
            headers={"hx-request": "true"},
        )

        self.assertTemplateUsed(response, "campaigns/modals/_foe_campaign_row.html")
        self.assertTrue(response.context["campaign"].has_foe)
        self.assertEqual(list(self.campaign.plot.foes.all()), [self.wolf])

    def test_campaign_homebrew_foe_goes_into_the_plots_pool(self):
        from types import SimpleNamespace

        from apps.homebrew.forms import CreateFoeForm
        from phasesix.test_utils import formset_data

        form = CreateFoeForm(
            data={
                "name_de": "Ghoul",
                "type": self.wolf.type_id,
                "health": 8,
                "movement": 4,
                "strength": 3,
                "dexterity": 2,
                "mind": 1,
                "actions": 1,
                "stress_test_succeeded_stress": 0,
                "stress_test_failed_stress": 1,
                **formset_data("foeaction_set"),
                **formset_data("foefeature_set"),
                **formset_data("foeprotection_set"),
            },
            character=None,
            campaign=self.campaign,
            request=SimpleNamespace(user=self.game_master, POST={}),
        )
        self.assertTrue(form.is_valid(), form.errors)

        foe = form.save()

        self.assertEqual(list(self.campaign.plot.unassigned_foes()), [foe])

    def test_campaign_link_no_longer_creates_npcs(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "characters:create_character_data",
                kwargs={
                    "epoch_pk": self.campaign.epoch_extension_id,
                    "world_pk": self.campaign.world_extension_id,
                    "campaign_pk": self.campaign.pk,
                    "hash": self.campaign.campaign_hash,
                    "type": "npc",
                },
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_legacy_npc_and_foe_urls_are_gone(self):
        from django.urls import NoReverseMatch

        for name in (
            "campaigns:xhr_select_npc",
            "campaigns:clone_npc",
            "campaigns:assign_npc",
            "campaigns:xhr_search_foe",
            "campaigns:xhr_foe_sidebar",
            "campaigns:xhr_remove_foe",
            "characters:create_random_npc",
        ):
            with self.subTest(name=name), self.assertRaises(NoReverseMatch):
                reverse(name, args=[1, 1])


class CampaignSettingsTests(TestCase):
    """Editing epoch, extensions and currency, and handing them on to the PCs."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap, CurrencyMapUnit
        from apps.characters.models import Pronoun
        from apps.rules.models import (
            Extension,
            Foe,
            FoeType,
            Lineage,
            Template,
            TemplateCategory,
        )

        cls.game_master = User.objects.create_user("settings-gm")
        cls.player = User.objects.create_user("settings-player")
        cls.coins = CurrencyMap.objects.create(name="Coins")
        cls.gold = CurrencyMapUnit.objects.create(
            currency_map=cls.coins, name_de="Gold", value=10
        )
        cls.copper = CurrencyMapUnit.objects.create(
            currency_map=cls.coins, name_de="Copper", value=1, is_common=True
        )
        cls.credits = CurrencyMap.objects.create(name="Credits")
        cls.credit = CurrencyMapUnit.objects.create(
            currency_map=cls.credits, name_de="Credit", value=1, is_common=True
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="settings-world", type="w"
        )
        cls.epoch = Extension.objects.create(
            name_de="Old days", identifier="settings-old", type="e"
        )
        cls.new_epoch = Extension.objects.create(
            name_de="New days", identifier="settings-new", type="e"
        )
        cls.magic = Extension.objects.create(
            name_de="Magic", identifier="settings-magic", type="x"
        )
        cls.inactive = Extension.objects.create(
            name_de="Hidden", identifier="settings-hidden", type="x", is_active=False
        )
        cls.campaign = Campaign.objects.create(
            name="Settings campaign",
            created_by=cls.game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.coins,
        )
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        lineage = Lineage.objects.create(name_de="Human")
        cls.pc = Character.objects.create(
            name="PC",
            pronoun=pronoun,
            lineage=lineage,
            currency_map=cls.coins,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.pc.extensions.set([cls.world, cls.epoch])
        cls.pc.charactercurrency_set.create(currency_map_unit=cls.gold, quantity=2)
        cls.pc.charactercurrency_set.create(currency_map_unit=cls.copper, quantity=5)
        cls.npc = Character.objects.create(
            name="NPC",
            pronoun=pronoun,
            lineage=lineage,
            currency_map=cls.coins,
            created_by=cls.game_master,
            plot=cls.campaign.get_or_create_plot(),
        )
        cls.npc.extensions.set([cls.world, cls.epoch])

        cls.old_foe = Foe.objects.create(
            name_de="Old wolf", type=FoeType.objects.create(name_de="Beasts")
        )
        cls.old_foe.extensions.add(cls.epoch)
        cls.campaign.get_or_create_plot().foes.add(cls.old_foe)
        cls.old_template = Template.objects.create(
            name_de="Old craft",
            category=TemplateCategory.objects.create(name_de="Crafts"),
        )
        cls.old_template.extensions.add(cls.epoch)
        cls.campaign.forbidden_templates.add(cls.old_template)

    def settings_url(self, mode="game"):
        return reverse(
            "campaigns:xhr_campaign_settings",
            kwargs={"pk": self.campaign.pk, "mode": mode},
        )

    def apply_url(self):
        return reverse(
            "campaigns:xhr_apply_campaign_settings", kwargs={"pk": self.campaign.pk}
        )

    def game_data(self, **overrides):
        data = {
            "name": self.campaign.name,
            "abstract": "",
            "epoch_extension": self.epoch.pk,
            "extensions": [],
            "currency_map": self.coins.pk,
            "seed_money": 2000,
            "starting_template_points": 0,
            "visibility": Campaign.Visibility.PUBLIC,
        }
        data.update(overrides)
        return data

    def test_game_form_keeps_a_worlds_fixed_epoch_and_extensions(self):
        from apps.campaigns.forms import CampaignSettingsGameForm

        # Without them it offers the choices of the campaign creation.
        form = CampaignSettingsGameForm(instance=self.campaign)
        epochs = form.fields["epoch_extension"].queryset
        extensions = form.fields["extensions"].queryset
        self.assertIn(self.new_epoch, epochs)
        self.assertNotIn(self.magic, epochs)
        self.assertIn(self.magic, extensions)
        self.assertNotIn(self.inactive, extensions)
        self.assertNotIn(self.new_epoch, extensions)

        self.world.fixed_epoch = self.epoch
        self.world.save()
        self.world.fixed_extensions.add(self.magic)

        form = CampaignSettingsGameForm(instance=self.campaign)

        self.assertNotIn("epoch_extension", form.fields)
        self.assertNotIn("extensions", form.fields)

    def further_epochs_setup(self):
        from apps.rules.models import Extension, Foe, FoeType

        far = Extension.objects.create(
            name_de="Far future", identifier="settings-far", type="e"
        )
        retired = Extension.objects.create(
            name_de="Lost age", identifier="settings-lost", type="e", is_active=False
        )
        far_foe = Foe.objects.create(
            name_de="Far drone", type=FoeType.objects.create(name_de="Machines")
        )
        far_foe.extensions.add(far)
        return far, retired, far_foe

    def further_epochs(self):
        plot = self.campaign.get_or_create_plot()
        return set(plot.epoch_extensions.all())

    def test_game_master_sets_and_clears_the_plots_further_epochs(self):
        far, retired, far_foe = self.further_epochs_setup()
        plot = self.campaign.get_or_create_plot()
        picker = reverse("plots:select_unassigned_foe", kwargs={"plot_pk": plot.pk})
        fragment = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": self.campaign.pk, "fragment_template": "settings"},
        )
        self.client.force_login(self.game_master)

        form = self.client.get(self.settings_url()).context["form"]
        # Selectable epochs without the campaign's own; also with a fixed epoch.
        self.assertEqual(
            set(form.fields["further_epochs"].queryset), {self.new_epoch, far}
        )
        self.assertNotIn(
            far_foe, self.client.get(picker).context["picker"].group("foes").all
        )

        response = self.client.post(
            self.settings_url(), self.game_data(further_epochs=[far.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.further_epochs(), {far})
        self.assertIn(
            far_foe, self.client.get(picker).context["picker"].group("foes").all
        )
        self.assertEqual(self.client.get(fragment).context["further_epochs"], [far])
        self.assertEqual(
            self.client.get(self.settings_url())
            .context["form"]["further_epochs"]
            .initial,
            [far],
        )

        # A player sees neither the field's value nor may post it.
        self.client.force_login(self.player)
        self.assertNotIn("further_epochs", self.client.get(fragment).context)
        response = self.client.post(self.settings_url(), self.game_data())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.further_epochs(), {far})

        self.client.force_login(self.game_master)
        self.client.post(self.settings_url(), self.game_data())
        self.assertEqual(self.further_epochs(), set())

        # A world with a fixed epoch still offers further ones.
        self.world.fixed_epoch = self.epoch
        self.world.save()
        form = self.client.get(self.settings_url()).context["form"]
        self.assertNotIn("epoch_extension", form.fields)
        self.assertIn(far, form.fields["further_epochs"].queryset)

    def test_further_epochs_refuse_what_is_no_selectable_epoch(self):
        far, retired, _ = self.further_epochs_setup()
        self.client.force_login(self.game_master)

        for refused in (self.magic, retired, self.epoch):
            with self.subTest(refused=refused):
                response = self.client.post(
                    self.settings_url(),
                    self.game_data(name="Renamed", further_epochs=[far.pk, refused.pk]),
                )

                self.assertEqual(response.status_code, 200)
                self.assertIn("further_epochs", response.context["form"].errors)
                self.campaign.refresh_from_db()
                self.assertEqual(self.campaign.name, "Settings campaign")
                self.assertEqual(self.further_epochs(), set())

    def test_further_epochs_lose_the_new_epoch_and_keep_a_retired_one(self):
        far, retired, _ = self.further_epochs_setup()
        plot = self.campaign.get_or_create_plot()
        plot.epoch_extensions.set([self.new_epoch, retired])
        self.client.force_login(self.game_master)

        # The retired epoch is still offered, so saving the form keeps it.
        form = self.client.get(self.settings_url()).context["form"]
        self.assertIn(retired, form.fields["further_epochs"].queryset)
        response = self.client.post(
            self.settings_url(),
            self.game_data(
                name="Renamed", further_epochs=[self.new_epoch.pk, retired.pk]
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.further_epochs(), {self.new_epoch, retired})

        # The campaign moves to one of its further epochs: it is no further one.
        self.client.post(
            self.settings_url(),
            self.game_data(
                epoch_extension=self.new_epoch.pk,
                further_epochs=[self.new_epoch.pk, retired.pk, far.pk],
            ),
        )

        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.new_epoch)
        self.assertEqual(self.further_epochs(), {retired, far})

    def test_a_campaign_without_plot_has_no_further_epochs(self):
        from apps.campaigns.forms import CampaignSettingsGameForm

        campaign = Campaign.objects.create(
            name="Plotless",
            created_by=self.game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.coins,
        )
        self.client.force_login(self.game_master)
        fragment = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": campaign.pk, "fragment_template": "settings"},
        )

        form = CampaignSettingsGameForm(instance=campaign)

        self.assertNotIn("further_epochs", form.fields)
        self.assertNotIn("show_further_epochs", self.client.get(fragment).context)

    def test_game_form_asks_for_own_characters_only_with_pregens(self):
        from apps.campaigns.forms import CampaignSettingsGameForm

        form = CampaignSettingsGameForm(instance=self.campaign)
        self.assertNotIn("custom_characters_allowed", form.fields)
        Character.objects.filter(pk=self.npc.pk).update(is_pregen=True)
        self.client.force_login(self.game_master)

        response = self.client.post(self.settings_url(), self.game_data())

        self.assertEqual(response.status_code, 302)
        campaign = Campaign.objects.get(pk=self.campaign.pk)
        # An unticked checkbox: players may only take a predefined character.
        self.assertFalse(campaign.custom_characters_allowed)
        self.client.post(
            self.settings_url(), self.game_data(custom_characters_allowed="on")
        )
        campaign.refresh_from_db()
        self.assertTrue(campaign.custom_characters_allowed)

    def test_game_form_sets_the_visibility(self):
        self.client.force_login(self.game_master)
        self.assertContains(
            self.client.get(self.settings_url()), 'value="participants"'
        )

        response = self.client.post(
            self.settings_url(),
            self.game_data(name="Renamed", visibility=Campaign.Visibility.PARTICIPANTS),
        )

        # Unchanged rules save without the confirm step.
        self.assertEqual(response.status_code, 302)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.name, "Renamed")
        self.assertEqual(self.campaign.visibility, Campaign.Visibility.PARTICIPANTS)

    def test_changed_epoch_asks_to_apply_to_player_characters(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.settings_url(),
            self.game_data(
                epoch_extension=self.new_epoch.pk, extensions=[self.magic.pk]
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "campaigns/modals/apply_settings.html")
        self.assertContains(
            response,
            ngettext(
                "Also apply to the player character?",
                "Also apply to all %(counter)s player characters?",
                1,
            ),
        )
        self.assertContains(response, 'name="apply_to_characters"')
        self.assertContains(response, "checked")
        self.assertContains(response, "Old wolf")
        self.assertContains(response, "Old craft")
        self.assertEqual(response.context["form"].initial["changed"], ["rules"])
        self.assertFalse(response.context["currency_changed"])
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.new_epoch)
        self.assertEqual(list(self.campaign.extensions.all()), [self.magic])
        plot = self.campaign.get_or_create_plot()
        self.assertEqual(plot.epoch_extension, self.new_epoch)
        self.assertEqual(list(plot.extensions.all()), [self.magic])
        # Saving alone does not touch the characters.
        self.assertIn(self.epoch, self.pc.extensions.all())

        self.client.post(
            self.apply_url(), {"apply_to_characters": "on", "changed": ["rules"]}
        )

        # The rules reach the player characters, not the NPCs; money stays.
        self.pc.refresh_from_db()
        self.assertEqual(
            set(self.pc.extensions.all()), {self.world, self.new_epoch, self.magic}
        )
        self.assertEqual(self.pc.currency_map, self.coins)
        self.assertEqual(set(self.npc.extensions.all()), {self.world, self.epoch})

    def test_changed_currency_alone_is_named_and_applied_alone(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.settings_url(), self.game_data(currency_map=self.credits.pk)
        )

        self.assertContains(response, 'name="changed" value="currency"')
        self.assertNotContains(response, 'value="rules"')
        self.assertContains(
            response, gettext("Money is converted into the new currency.")
        )
        self.assertContains(
            response,
            gettext("Sets their %(fields)s to the campaign's.")
            % {"fields": gettext("currency")},
        )
        # The PC carries an extra extension the campaign doesn't: it survives.
        self.pc.extensions.add(self.magic)

        self.client.post(
            self.apply_url(), {"apply_to_characters": "on", "changed": ["currency"]}
        )

        self.pc.refresh_from_db()
        self.assertEqual(self.pc.currency_map, self.credits)
        # 2 gold and 5 copper are worth 25 credits.
        self.assertEqual(
            list(
                self.pc.charactercurrency_set.values_list(
                    "currency_map_unit", "quantity"
                )
            ),
            [(self.credit.pk, 25)],
        )
        self.assertEqual(
            set(self.pc.extensions.all()), {self.world, self.epoch, self.magic}
        )
        self.npc.refresh_from_db()
        self.assertEqual(self.npc.currency_map, self.coins)

    def test_a_campaign_without_any_picture_has_no_backdrop(self):
        """Neither the campaign, its world nor its epoch has a picture: the campaign page
        shows no backdrop instead of failing in sorl."""
        self.assertFalse(self.campaign.backdrop_image)
        self.assertFalse(self.campaign.world_extension.image)
        self.assertFalse(self.campaign.epoch_extension.image)
        self.assertIsNone(self.campaign.get_backdrop_image_source())
        self.assertIsNone(self.campaign.get_backdrop_image_url())
        self.client.force_login(self.game_master)
        page = self.client.get(self.campaign.get_absolute_url())
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "has-backdrop")

    def test_settings_are_shown_only_to_game_master_and_players(self):
        from django.contrib.auth.models import User
        from django.core.files.uploadedfile import SimpleUploadedFile

        # The page header needs a backdrop; the test extensions have no image.
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.gif",
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
            b"\x00\x02\x02D\x01\x00;",
            content_type="image/gif",
        )
        self.campaign.save()
        fragment = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": self.campaign.pk, "fragment_template": "settings"},
        )
        stranger = User.objects.create_user("settings-stranger")
        invite_link = "http://testserver" + reverse(
            "campaigns:detail",
            kwargs={"slug": self.campaign.slug, "hash": self.campaign.campaign_hash},
        )

        for user, allowed in (
            (self.game_master, True),
            (self.player, True),
            (stranger, False),
            (None, False),
        ):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)

                page = self.client.get(self.campaign.get_absolute_url())
                response = self.client.get(fragment)

                self.assertEqual(page.context["invite_link"], invite_link)
                self.assertEqual('id="tab-settings"' in page.text, allowed)
                self.assertEqual(fragment in page.text, allowed)
                self.assertEqual(response.status_code, 200 if allowed else 403)

    def test_stranger_cannot_apply_settings(self):
        self.campaign.epoch_extension = self.new_epoch
        self.campaign.save()
        self.client.force_login(self.player)

        response = self.client.post(self.apply_url(), {"apply_to_characters": "on"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(set(self.pc.extensions.all()), {self.world, self.epoch})

        # The game master may opt out: the player characters stay as they are.
        self.client.force_login(self.game_master)

        response = self.client.post(self.apply_url(), {"changed": ["rules"]})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(self.pc.extensions.all()), {self.world, self.epoch})

    def test_settings_fragment_lists_extensions_and_clone_for_owner(self):
        self.campaign.extensions.set([self.magic])
        url = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": self.campaign.pk, "fragment_template": "settings"},
        )
        self.client.force_login(self.game_master)

        response = self.client.get(url)

        self.assertContains(response, "<li>Magic</li>", html=True)
        self.assertContains(
            response, reverse("campaigns:xhr_clone_modal", args=[self.campaign.slug])
        )
        self.assertNotContains(response, "modal-md")

        self.client.force_login(self.player)
        response = self.client.get(url)
        self.assertNotContains(
            response, reverse("campaigns:xhr_clone_modal", args=[self.campaign.slug])
        )

    def test_owner_sees_clone_modal(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse("campaigns:xhr_clone_modal", args=[self.campaign.slug])
        )

        self.assertContains(
            response, reverse("campaigns:clone", args=[self.campaign.slug])
        )

    def test_stranger_cannot_open_clone_modal(self):
        self.client.force_login(self.player)

        response = self.client.get(
            reverse("campaigns:xhr_clone_modal", args=[self.campaign.slug])
        )

        self.assertEqual(response.status_code, 403)

    def test_clone_post_creates_copy_and_redirects_to_it(self):
        plot = self.campaign.get_or_create_plot()
        # An NPC linked into the plot, and one the plot only keeps.
        plot.plotelement_set.create(name="Chapter").npc.add(self.npc)
        loose_npc = self.npc.clone(plot=plot)
        self.client.force_login(self.game_master)

        response = self.client.post(
            reverse("campaigns:clone", args=[self.campaign.slug])
        )

        clone = Campaign.objects.get(cloned_from=self.campaign)
        self.assertRedirects(
            response, clone.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertNotEqual(clone.slug, self.campaign.slug)
        self.assertEqual(clone.name, f"Settings campaign {gettext('(copy)')}")
        self.assertEqual(clone.player_characters().count(), 0)
        clones = {npc.cloned_from_id: npc for npc in Character.objects.npcs_of(clone)}
        self.assertEqual(set(clones), {self.npc.id, loose_npc.id})
        for npc in clones.values():
            with self.subTest(npc=npc.cloned_from_id):
                self.assertEqual((npc.plot, npc.npc_campaign), (clone.plot, clone))
        self.assertEqual(
            clone.plot.plotelement_set.get().npc.get(), clones[self.npc.id]
        )

    def test_stranger_cannot_clone(self):
        self.client.force_login(self.player)

        response = self.client.post(
            reverse("campaigns:clone", args=[self.campaign.slug])
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Campaign.objects.filter(cloned_from=self.campaign).exists())


class CampaignActionBarTests(TestCase):
    """The dice log is open to members, and to everyone for a public campaign."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("actions-gm")
        cls.player = User.objects.create_user("actions-player")
        cls.stranger = User.objects.create_user("actions-stranger")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Action campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="actions-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="actions-epoch", type="e"
            ),
            currency_map=currency,
        )
        Character.objects.create(
            name="Player character",
            pronoun=Pronoun.objects.create(
                nominative_de="they",
                dative_de="them",
                possessive_de="their",
                copula_verb_de="are",
            ),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.dice_log_url = reverse(
            "campaigns:xhr_dice_log", kwargs={"pk": cls.campaign.pk}
        )

    def test_members_may_read_dice_log(self):
        from apps.campaigns.models import Roll

        Roll.objects.create(
            campaign=self.campaign, header="Perception", results_csv="4,9"
        )
        for user in (self.game_master, self.player):
            with self.subTest(user=user.username):
                self.client.force_login(user)

                response = self.client.get(self.dice_log_url)

                self.assertContains(response, "Perception")
                self.assertContains(response, 'class="dice-log-entry"')

    def test_outsiders_may_not_read_dice_log_of_private_campaign(self):
        self.assertEqual(self.client.get(self.dice_log_url).status_code, 403)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.dice_log_url).status_code, 403)

    def test_anyone_may_read_dice_log_of_public_campaign(self):
        self.campaign.may_appear_on_start_page = True
        self.campaign.save()

        response = self.client.get(self.dice_log_url)

        self.assertContains(response, 'class="dice-log-empty"')


class CampaignStatisticsTests(TestCase):
    """Dice statistics: records, per-character numbers, luck, rolls per day, access."""

    @classmethod
    def setUpTestData(cls):
        from datetime import datetime, timedelta

        from django.contrib.auth.models import User
        from django.utils import timezone

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Roll
        from apps.characters.models import Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("stats-gm")
        cls.player = User.objects.create_user("stats-player")
        cls.stranger = User.objects.create_user("stats-stranger")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Stats campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="stats-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="stats-epoch", type="e"
            ),
            currency_map=currency,
        )
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        lineage = Lineage.objects.create(name_de="Human")

        def character(name, **kwargs):
            return Character.objects.create(
                name=name,
                pronoun=pronoun,
                lineage=lineage,
                currency_map=currency,
                created_by=cls.player,
                **kwargs,
            )

        cls.lucky = character("Lucky", campaign=cls.campaign)
        cls.unlucky = character("Unlucky", campaign=cls.campaign)
        cls.newcomer = character("Newcomer", campaign=cls.campaign)
        cls.npc = character("Innkeeper", plot=cls.campaign.get_or_create_plot())

        day_one = timezone.make_aware(datetime(2026, 10, 1, 20))
        day_two = day_one + timedelta(days=7)

        def roll(who, dice, when, header="Roll"):
            obj = Roll.objects.create(
                campaign=cls.campaign, character=who, header=header, results_csv=dice
            )
            Roll.objects.filter(pk=obj.pk).update(created_at=when)
            return obj

        # Lucky: 6 of 6 dice succeed; one crit (12), and two exploding dice.
        for dice in ("8,9", "7,12", "5,6"):
            roll(cls.lucky, dice, day_one)
        # Unlucky: 1 of 6 dice succeeds.
        roll(cls.unlucky, "1,2", day_one, header="Climb")
        roll(cls.unlucky, "3,5", day_two)
        roll(cls.unlucky, "1,1", day_two, header="Fumble")
        # Too few rolls to count for luck, and NPC and GM rolls never count.
        roll(cls.newcomer, "10,10", day_two)
        for _ in range(3):
            roll(cls.npc, "12,12", day_two)
        roll(None, "4", day_two)
        cls.day_one, cls.day_two = day_one.date(), day_two.date()
        cls.url = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": cls.campaign.pk, "fragment_template": "statistics"},
        )

    def test_fragment_shows_luck_chart_and_records_to_members(self):
        from datetime import date

        from apps.campaigns.models import Roll
        from apps.campaigns.statistics import (
            RECORD_STATS,
            day_label_format,
            luck,
            roll_records,
        )

        for user in (self.game_master, self.player):
            with self.subTest(user=user.username):
                self.client.force_login(user)

                response = self.client.get(self.url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["luckiest"].character, self.lucky)
                self.assertContains(response, 'class="campaign-stats-bars"')
                self.assertContains(response, "--bar-height: 100%")
                self.assertContains(response, "Fumble")

        context = response.context
        # Per roller: dice, successes, crits and exploding dice.
        stats = {s.character: s for s in context["character_stats"]}
        lucky = stats[self.lucky]
        self.assertEqual((lucky.rolls, lucky.dice, lucky.successes), (3, 6, 6))
        self.assertEqual(lucky.success_percent, 100)
        self.assertEqual(lucky.crits, 1)
        self.assertEqual(lucky.exploded, 5)
        self.assertEqual(stats[self.unlucky].success_percent, 17)
        self.assertTrue(stats[self.lucky].is_player)
        self.assertFalse(stats[self.npc].is_player)
        self.assertEqual(stats[None].rolls, 1)
        # Luck counts player characters with enough rolls; one alone is no
        # unluckiest.
        self.assertEqual(context["unluckiest"].character, self.unlucky)
        others = [s for s in context["character_stats"] if s.character != self.unlucky]
        self.assertEqual(luck(others), (others[0], None))
        # Play days, oldest first, and their labels.
        self.assertEqual(
            [(d["day"], d["count"], d["height"]) for d in context["rolls_per_day"]],
            [(self.day_one, 4, 57), (self.day_two, 7, 100)],
        )
        self.assertEqual(context["day_label_format"], "j M")
        two_years = [{"day": date(2025, 12, 22)}, {"day": date(2026, 4, 8)}]
        self.assertEqual(day_label_format(two_years), "j M Y")
        # Records: the best and the worst.
        records = {
            field: record
            for (field, _label, _lower), record in zip(
                RECORD_STATS, context["records"], strict=True
            )
        }
        self.assertEqual(records["total_sum"]["best"][0].total_sum, 24)
        self.assertEqual(records["total_sum"]["worst"][0].header, "Fumble")
        self.assertEqual(records["fails_count"]["best"][0].fails_count, 0)
        self.assertEqual(records["fails_count"]["worst"][0].fails_count, 2)
        # Rolls without dice are no records, and no roll is listed twice.
        for _ in range(3):
            Roll.objects.create(
                campaign=self.campaign,
                character=self.lucky,
                header="Empty",
                results_csv="",
            )
        sums = roll_records(self.campaign.roll_set.all(), "total_sum", count=6)
        listed = sums["best"] + sums["worst"]
        self.assertNotIn("Empty", [roll.header for roll in listed])
        self.assertEqual(len({roll.pk for roll in listed}), len(listed))

    def test_fragment_is_open_to_outsiders_only_for_a_public_campaign(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)

        self.campaign.may_appear_on_start_page = True
        self.campaign.save()
        self.client.logout()

        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_fragment_without_rolls_says_so(self):
        self.campaign.roll_set.all().delete()
        self.client.force_login(self.game_master)

        response = self.client.get(self.url)

        self.assertContains(response, 'class="campaign-stats-empty"')
        self.assertNotContains(response, "campaign-stats-bars")

    def socket(self, user, room_name):
        from apps.campaigns.consumers import DiceConsumer

        consumer = DiceConsumer()
        consumer.scope = {"user": user if user is not None else AnonymousUser()}
        consumer.room_name = room_name
        consumer.send = Mock()
        return consumer

    def test_live_rolls_reach_only_who_may_see_them(self):
        from apps.campaigns.ws_rooms import room_name

        event = {"type": "dice_roll", "message": {"header": "Hit"}}
        for user, room, delivered in (
            (self.game_master, self.campaign.ws_room_name, True),
            (self.player, self.campaign.ws_room_name, True),
            (self.stranger, self.campaign.ws_room_name, False),
            (None, self.campaign.ws_room_name, False),
            # A character without a campaign has its own room, open to its viewers.
            (None, room_name("character", 1), True),
        ):
            with self.subTest(user=user, room=room):
                consumer = self.socket(user, room)

                consumer.dice_roll(event)

                self.assertEqual(consumer.send.called, delivered)

        # A public campaign's rolls reach everyone.
        self.campaign.may_appear_on_start_page = True
        self.campaign.save()
        consumer = self.socket(None, self.campaign.ws_room_name)

        consumer.dice_roll(event)

        self.assertTrue(consumer.send.called)


class CampaignHomebrewTabTests(TestCase):
    """The homebrew tab groups the campaign's homebrew by type and names its creator."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import (
            CurrencyMap,
            ItemType,
            RiotGearType,
            WeaponType,
        )
        from apps.characters.models import Pronoun
        from apps.horror.models import QuirkCategory
        from apps.magic.models import SpellOrigin, SpellType, SpellVariant
        from apps.rules.models import (
            Attribute,
            Extension,
            FoeType,
            Lineage,
            TemplateCategory,
        )
        from apps.worlds.models import LanguageGroup

        cls.game_master = User.objects.create_user("brew-gm")
        cls.player = User.objects.create_user("brew-player")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Brew campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="brew-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="brew-epoch", type="e"
            ),
            currency_map=currency,
        )
        cls.character = Character.objects.create(
            name="Alchemist",
            pronoun=Pronoun.objects.create(
                nominative_de="they",
                dative_de="them",
                possessive_de="their",
                copula_verb_de="are",
            ),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.types = {
            "item": ItemType.objects.create(name_de="Tools"),
            "weapon": WeaponType.objects.create(name_de="Blades"),
            "riot_gear": RiotGearType.objects.create(name_de="Armor"),
            "quirk": QuirkCategory.objects.create(name_de="Mind"),
            "template": TemplateCategory.objects.create(name_de="Crafts"),
            "language": LanguageGroup.objects.create(name_de="Old tongues"),
            "foe": FoeType.objects.create(name_de="Beasts"),
            "spell": {
                "type": SpellType.objects.create(
                    name_de="Hex",
                    reference_attribute=Attribute.objects.create(
                        name_de="Mind", identifier="brew-mind", kind="per"
                    ),
                ),
                "variant": SpellVariant.objects.create(name_de="Attack"),
                "origin": SpellOrigin.objects.create(name_de="Arcane"),
                "spell_point_cost": 1,
            },
        }
        from apps.armory.models import ProtectionType

        cls.protection_type = ProtectionType.objects.create(name_de="Normaler Schutz")
        cls.poison = ProtectionType.objects.create(name_de="Giftschutz")
        cls.url = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": cls.campaign.pk, "fragment_template": "homebrew"},
        )

    def brew(self, count, character=None, created_by=None):
        """``count`` homebrew objects of every type for the campaign."""
        from apps.armory.models import Item, RiotGear, Weapon
        from apps.horror.models import Quirk
        from apps.magic.models import BaseSpell
        from apps.rules.models import Foe, Template
        from apps.worlds.models import Language

        common = {
            "is_homebrew": True,
            "homebrew_campaign": self.campaign,
            "homebrew_character": character,
        }
        owner = {"created_by": created_by or self.game_master}
        for n in range(count):
            name = f"Brew {n} {character or 'gm'}"
            Item.objects.create(
                name_de=name,
                type=self.types["item"],
                weight=1,
                price=1,
                **common,
                **owner,
            )
            Weapon.objects.create(
                name_de=name,
                type=self.types["weapon"],
                weight=1,
                price=1,
                **common,
                **owner,
            )
            RiotGear.objects.create(
                name_de=name,
                type=self.types["riot_gear"],
                weight=1,
                price=1,
                **common,
                **owner,
            )
            BaseSpell.objects.create(
                name_de=name, rules_de="Rules", **self.types["spell"], **common, **owner
            )
            Template.objects.create(
                name_de=name, category=self.types["template"], **common, **owner
            )
            Quirk.objects.create(name_de=name, category=self.types["quirk"], **common)
            Language.objects.create(
                name_de=name,
                country_name_de="Land",
                amount_of_people_speaking=1,
                group=self.types["language"],
                **common,
            )
            foe = Foe.objects.create(
                name_de=name, type=self.types["foe"], **common, **owner
            )
            foe.foefeature_set.create(name_de="Rudel", description_de="Zu viert.")
            foe.foeprotection_set.create(protection_type=self.protection_type)

    def fragment_queries(self):
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self._last = [q["sql"] for q in queries.captured_queries]
        return len(queries)

    def test_game_master_sees_sections_creators_and_quiet_create_controls(self):
        self.brew(1)
        self.brew(1, character=self.character, created_by=self.player)
        self.client.force_login(self.game_master)

        response = self.client.get(self.url)

        for key in (
            "item",
            "weapon",
            "riot_gear",
            "spell",
            "template",
            "quirk",
            "language",
            "foe",
        ):
            self.assertContains(response, f'id="homebrew-{key}"')
            self.assertContains(
                response,
                reverse("characters:xhr_character_objects", kwargs={"object_type": key})
                + f"?campaign_pk={self.campaign.pk}",
            )
        self.assertContains(response, 'class="campaign-tab-count">2<', count=8)
        self.assertContains(response, "Alchemist")
        self.assertContains(response, "fa-crown", count=8)
        self.assertContains(
            response, 'class="btn btn-link btn-sm campaign-homebrew-add"', count=8
        )
        # Edit and delete for every object, the player characters' brews too.
        self.assertContains(response, "data-homebrew-actions", count=16)
        self.assertNotContains(response, "campaign-homebrew-empty")

        # The queries do not grow per card.
        sixteen = self.fragment_queries()
        self.brew(2)
        thirty_two = self.fragment_queries()
        # 16 more cards; only the shared modifier and protection widgets of
        # armor, templates and quirks still query per card.
        self.assertLessEqual(thirty_two - sixteen, 10)

    def test_empty_state_offers_creating_only_to_the_game_master(self):
        self.client.force_login(self.game_master)
        response = self.client.get(self.url)
        self.assertContains(response, 'class="campaign-homebrew-empty"')
        self.assertContains(response, "campaign_pk=")

        self.client.force_login(self.player)
        response = self.client.get(self.url)
        self.assertContains(response, 'class="campaign-homebrew-empty"')
        self.assertNotContains(response, "campaign_pk=")

    HOMEBREW_TYPES = (
        "item",
        "weapon",
        "riot_gear",
        "spell",
        "template",
        "quirk",
        "language",
        "foe",
    )

    def homebrew_url(self, name, obj, object_type, campaign=None):
        return reverse(
            f"campaigns:{name}",
            kwargs={
                "pk": (campaign or self.campaign).pk,
                "object_type": object_type,
                "homebrew_pk": obj.pk,
            },
        )

    @staticmethod
    def form_data(form):
        """What submitting ``form`` unchanged sends, without its file fields."""
        from django import forms

        data = {}
        for name, field in form.fields.items():
            value = form[name].value()
            if isinstance(field, forms.FileField) or value is None:
                continue
            if isinstance(field, forms.BooleanField):
                if value:
                    data[name] = "on"
            elif isinstance(value, (list, tuple)):
                data[name] = [getattr(v, "pk", v) for v in value]
            else:
                data[name] = value
        return data

    def test_game_master_edits_every_type_in_german_and_english(self):
        from apps.armory.models import ProtectionType
        from apps.campaigns.homebrew import campaign_homebrew
        from apps.curators_desk.lore import lore_form
        from apps.rules.models import FoeAction
        from phasesix.test_utils import formset_data

        self.brew(1, character=self.character, created_by=self.player)
        fire = ProtectionType.objects.create(name_de="Feuerschutz")
        self.client.force_login(self.game_master)
        for object_type in self.HOMEBREW_TYPES:
            with self.subTest(object_type=object_type):
                obj = campaign_homebrew(self.campaign, object_type).get()
                url = self.homebrew_url("xhr_update_homebrew", obj, object_type)
                self.assertEqual(self.client.get(url).status_code, 200)

                data = self.form_data(lore_form(type(obj), instance=obj))
                data.update(name_de="Neuer Name", name_en="New name")
                if object_type == "foe":
                    action = FoeAction.objects.create(
                        foe=obj, name_de="Biss", effect_de="Schaden"
                    )
                    # The brewed foe's feature and protection are removed,
                    # two of each are added.
                    feature = obj.foefeature_set.get()
                    protection = obj.foeprotection_set.get()
                    data.update(
                        role="horde",
                        tier=3,
                        group_size=2,
                        motives_and_tactics_de="Hütet das Nest.",
                        motives_and_tactics_en="Guards the nest.",
                        **formset_data(
                            "actions",
                            [
                                {
                                    "id": action.pk,
                                    "foe": obj.pk,
                                    "skill": action.skill,
                                    "name_de": "Biss",
                                    "name_en": "Bite",
                                    "effect_de": "Schaden",
                                    "effect_en": "Damage",
                                }
                            ],
                            initial=1,
                        ),
                        **formset_data(
                            "features",
                            [
                                {
                                    "id": feature.pk,
                                    "foe": obj.pk,
                                    "name_de": feature.name_de,
                                    "description_de": feature.description_de,
                                    "kind": feature.kind,
                                    "ordering": 0,
                                    "DELETE": "on",
                                },
                                {
                                    "name_de": "Gegenangriff",
                                    "name_en": "Counterattack",
                                    "description_de": "Schlägt zurück.",
                                    "kind": "reaction",
                                    "ordering": 2,
                                },
                                {
                                    "name_de": "Ruft Verstärkung",
                                    "description_de": "Zwei Wölfe kommen.",
                                    "kind": "action",
                                    "ordering": 1,
                                },
                            ],
                            initial=1,
                        ),
                        **formset_data(
                            "protections",
                            [
                                {
                                    "id": protection.pk,
                                    "foe": obj.pk,
                                    "protection_type": protection.protection_type_id,
                                    "value": protection.value,
                                    "DELETE": "on",
                                },
                                {"protection_type": fire.pk, "value": 2},
                                {"protection_type": self.poison.pk, "value": 20},
                            ],
                            initial=1,
                        ),
                    )
                response = self.client.post(url, data)

                self.assertEqual(response.status_code, 302, response.content)
                obj.refresh_from_db()
                self.assertEqual((obj.name_de, obj.name_en), ("Neuer Name", "New name"))
                # Still the campaign's homebrew, brewed by the same character.
                self.assertTrue(obj.is_homebrew)
                self.assertEqual(obj.homebrew_campaign, self.campaign)
                self.assertEqual(obj.homebrew_character, self.character)
                if object_type == "foe":
                    action.refresh_from_db()
                    self.assertEqual(
                        (action.name_en, action.effect_en), ("Bite", "Damage")
                    )
                    self.assertEqual(
                        (obj.role, obj.tier, obj.group_size),
                        ("horde", 3, 2),
                    )
                    self.assertEqual(
                        (obj.motives_and_tactics_de, obj.motives_and_tactics_en),
                        ("Hütet das Nest.", "Guards the nest."),
                    )
                    self.assertEqual(
                        [
                            (f.name_de, f.name_en, f.kind)
                            for f in obj.foefeature_set.all()
                        ],
                        [
                            ("Ruft Verstärkung", None, "action"),
                            ("Gegenangriff", "Counterattack", "reaction"),
                        ],
                    )
                    self.assertEqual(
                        {
                            (p.protection_type_id, p.value)
                            for p in obj.foeprotection_set.all()
                        },
                        {(fire.pk, 2), (self.poison.pk, 20)},
                    )

    def test_only_the_campaigns_game_master_reaches_its_homebrew(self):
        from django.contrib.auth.models import User
        from django.db.models import Max

        from apps.armory.models import Item, Weapon

        self.brew(1)
        item = Item.objects.get(homebrew_campaign=self.campaign)
        # The item's id through the weapon type: an id no weapon has, since
        # items and weapons count their ids apart and may share one (in
        # parallel runs the item's own id was sometimes a weapon's).
        weapon_ids = Weapon.objects.aggregate(top=Max("pk"))["top"] or 0
        no_weapon = SimpleNamespace(pk=max(item.pk, weapon_ids) + 1)
        other_gm = User.objects.create_user("brew-other-gm")
        other_campaign = Campaign.objects.create(
            name="Other brew campaign",
            created_by=other_gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        canon = Item.objects.create(
            name_de="Canon now",
            type=self.types["item"],
            weight=1,
            price=1,
            homebrew_campaign=self.campaign,
        )
        cases = (
            ("player", self.player, item, self.campaign, "item", 403),
            ("other game master", other_gm, item, self.campaign, "item", 403),
            ("through own campaign", other_gm, item, other_campaign, "item", 404),
            ("canon content", self.game_master, canon, self.campaign, "item", 404),
            ("wrong type", self.game_master, no_weapon, self.campaign, "weapon", 404),
            ("unknown type", self.game_master, item, self.campaign, "vehicle", 404),
        )
        for label, user, obj, campaign, object_type, status in cases:
            self.client.force_login(user)
            for name in ("xhr_update_homebrew", "xhr_delete_homebrew"):
                url = self.homebrew_url(name, obj, object_type, campaign=campaign)
                with self.subTest(label, view=name):
                    self.assertEqual(self.client.get(url).status_code, status)
                    self.assertEqual(
                        self.client.post(url, {"name_de": "Taken"}).status_code,
                        status,
                    )
        item.refresh_from_db()
        self.assertEqual(item.name_de, "Brew 0 gm")
        self.assertTrue(Item.objects.filter(pk=canon.pk).exists())

    def test_delete_is_refused_while_a_character_holds_the_object(self):
        from apps.armory.models import Item, Weapon

        self.brew(1)
        item = Item.objects.get(homebrew_campaign=self.campaign)
        other = Item.objects.create(
            name_de="Other campaign's brew",
            type=self.types["item"],
            weight=1,
            price=1,
            is_homebrew=True,
        )
        held = self.character.characteritem_set.create(item=item)
        url = self.homebrew_url("xhr_delete_homebrew", item, "item")
        self.client.force_login(self.game_master)

        response = self.client.get(url)
        self.assertEqual(response.context["characters"], [self.character])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.context["characters"], [self.character])
        self.assertTrue(Item.objects.filter(pk=item.pk).exists())

        held.delete()
        self.assertEqual(self.client.get(url).context["characters"], [])
        response = self.client.post(url)
        self.assertRedirects(
            response,
            self.campaign.get_absolute_url() + "#homebrew",
            fetch_redirect_response=False,
        )
        self.assertFalse(Item.objects.filter(pk=item.pk).exists())
        # Other homebrew, the campaign's and elsewhere, stays.
        self.assertTrue(Item.objects.filter(pk=other.pk).exists())
        self.assertTrue(Weapon.objects.filter(homebrew_campaign=self.campaign).exists())

    def test_delete_names_what_else_it_changes(self):
        from apps.armory.models import Item
        from apps.rules.models import Lineage, Template

        self.brew(1)
        template = Template.objects.get(homebrew_campaign=self.campaign)
        template.variant_of = Lineage.objects.create(name_de="Brewed folk")
        template.save()
        item = Item.objects.get(homebrew_campaign=self.campaign)
        self.client.force_login(self.game_master)

        response = self.client.get(
            self.homebrew_url("xhr_delete_homebrew", template, "template"),
            headers={"accept-language": "en"},
        )
        self.assertEqual(
            response.context["effects"],
            ["The lineage Brewed folk loses it as a variant."],
        )
        response = self.client.get(
            self.homebrew_url("xhr_delete_homebrew", item, "item")
        )
        self.assertEqual(response.context["effects"], [])

        from apps.rules.models import Foe

        foe = Foe.objects.get(homebrew_campaign=self.campaign)
        table = make_table(self.campaign, "Ruins")
        make_token(table, "Brewed foe", foe=foe)
        make_token(table, "Brewed foe 2", foe=foe)
        response = self.client.get(
            self.homebrew_url("xhr_delete_homebrew", foe, "foe"),
            headers={"accept-language": "en"},
        )
        self.assertIn(
            "2 table tokens are no longer linked to it.", response.context["effects"]
        )


class CampaignVisibilityTests(TestCase):
    """A world viewable campaign's page is open to everyone, a participants-only
    one to its game master and players, and to the invite link."""

    @classmethod
    def setUpTestData(cls):
        DiceConsumerAuthorisationTests.setUpTestData.__func__(cls)
        from django.contrib.auth.models import User

        cls.stranger = User.objects.create_user("visibility-stranger")

    def setUp(self):
        # The page header needs a backdrop; the test extensions have no images.
        patcher = patch.object(Campaign, "get_backdrop_image_url", return_value="")
        patcher.start()
        self.addCleanup(patcher.stop)

    def status_by_user(self, url):
        statuses = {}
        for name, user in (
            ("anonymous", None),
            ("stranger", self.stranger),
            ("player", self.player),
            ("gm", self.game_master),
        ):
            self.client.logout()
            if user:
                self.client.force_login(user)
            statuses[name] = self.client.get(url).status_code
        return statuses

    def test_visibility_decides_who_may_view_the_campaign(self):
        self.assertEqual(self.campaign.visibility, Campaign.Visibility.PUBLIC)
        for visibility, expected in (
            (Campaign.Visibility.PUBLIC, (True, True, True, True)),
            (Campaign.Visibility.PARTICIPANTS, (False, False, True, True)),
        ):
            self.campaign.visibility = visibility
            with self.subTest(visibility=visibility):
                self.assertEqual(
                    tuple(
                        self.campaign.may_view(user)
                        for user in (
                            AnonymousUser(),
                            self.stranger,
                            self.player,
                            self.game_master,
                        )
                    ),
                    expected,
                )

        # The invite link opens a participants-only campaign.
        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        url = reverse(
            "campaigns:detail",
            kwargs={"slug": self.campaign.slug, "hash": self.campaign.campaign_hash},
        )
        wrong = reverse(
            "campaigns:detail", kwargs={"slug": self.campaign.slug, "hash": "nope"}
        )

        self.assertEqual(
            self.status_by_user(url),
            {"anonymous": 200, "stranger": 200, "player": 200, "gm": 200},
        )
        self.assertEqual(self.status_by_user(wrong)["stranger"], 403)

    def request_for(self, user, invites=None):
        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory

        from apps.campaigns.access import INVITES_SESSION_KEY

        request = RequestFactory().get("/")
        request.user = user or AnonymousUser()
        SessionMiddleware(lambda request: None).process_request(request)
        if invites is not None:
            request.session[INVITES_SESSION_KEY] = invites
        return request

    def test_the_campaign_rule_lets_in_the_invite_link_too(self):
        from django.contrib.auth.models import User

        from apps.campaigns.access import campaign_visible_to, remember_invite

        staff = User.objects.create_user("visibility-staff", is_staff=True)
        key = str(self.campaign.pk)
        valid = {key: self.campaign.campaign_hash}
        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        for user, invites, visible in (
            (None, None, False),
            (self.stranger, None, False),
            # Staff are no participants: the campaign page refuses them too.
            (staff, None, False),
            (self.player, None, True),
            (self.game_master, None, True),
            # Opened through the invite link in this session.
            (None, valid, True),
            (self.stranger, valid, True),
            # A renewed link, or another campaign's, lets nobody in.
            (self.stranger, {key: "old-hash"}, False),
            (self.stranger, {str(self.campaign.pk + 1): "x"}, False),
        ):
            with self.subTest(user=str(user), invites=invites):
                request = self.request_for(user, invites)
                self.assertEqual(campaign_visible_to(request, self.campaign), visible)

        # A world viewable campaign is open to everyone.
        self.campaign.visibility = Campaign.Visibility.PUBLIC
        self.assertTrue(campaign_visible_to(self.request_for(None), self.campaign))

        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        request = self.request_for(self.stranger)
        remember_invite(request, self.campaign)
        self.assertTrue(campaign_visible_to(request, self.campaign))

    def test_every_campaign_endpoint_follows_the_campaign_page(self):
        from apps.plots.models import Handout, PlotElement

        plot = self.campaign.get_or_create_plot()
        element = PlotElement.objects.create(plot=plot, name="Act", is_visible=True)
        handout = Handout.objects.create(
            plot=element.plot, name="Letter", description="Dear."
        )
        element.handouts.add(handout, through_defaults={"is_visible": True})
        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        urls = {
            "fragment": reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "dramaturgy"},
            ),
            "campaign sidebar": reverse(
                "campaigns:xhr_sidebar",
                kwargs={"pk": self.campaign.pk, "sidebar_template": "npc"},
            ),
            "character sidebar": reverse(
                "campaigns:xhr_character_sidebar",
                kwargs={
                    "pk": self.player_character.pk,
                    "sidebar_template": "character",
                },
            ),
            "plot item sidebar": reverse(
                "campaigns:xhr_handout_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": handout.pk},
            ),
            "plot view": reverse(
                "plots:xhr_campaign_plot_view",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": plot.pk},
            ),
            "plot element": reverse(
                "plots:xhr_campaign_plot_element",
                kwargs={"campaign_pk": self.campaign.pk, "pk": element.pk},
            ),
            "plot register": reverse(
                "plots:xhr_campaign_plot_register",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": plot.pk},
            ),
        }
        invite = reverse(
            "campaigns:detail",
            kwargs={"slug": self.campaign.slug, "hash": self.campaign.campaign_hash},
        )
        for name, url in urls.items():
            with self.subTest(endpoint=name):
                statuses = self.status_by_user(url)
                self.assertEqual(statuses["anonymous"], 403)
                self.assertEqual(statuses["stranger"], 403)
                self.assertEqual(statuses["player"], 200)
                self.assertEqual(statuses["gm"], 200)
                # Who opened the invite link keeps the page's sidebars and fragments.
                self.client.logout()
                self.client.force_login(self.stranger)
                self.assertEqual(self.client.get(invite).status_code, 200)
                self.assertEqual(self.client.get(url).status_code, 200)

        # The dice log's next pages follow the dice log: players and the GM.
        url = reverse(
            "campaigns:xhr_game_log", kwargs={"campaign_pk": self.campaign.pk}
        )
        statuses = self.status_by_user(url)
        self.assertEqual((statuses["stranger"], statuses["player"]), (403, 200))


class PlotRegisterGettingStartedTests(TestCase):
    """The plot page's right column: never empty for the game master, a
    getting-started checklist that ticks itself off, nothing of it for players."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun
        from apps.plots.models import Plot
        from apps.rules.models import Extension, Lineage

        cls.gm = User.objects.create_user("start-gm")
        cls.player = User.objects.create_user("start-player")
        cls.stranger = User.objects.create_user("start-stranger")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.world = Extension.objects.create(
            name_de="World", identifier="start-world", type="w"
        )
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="start-epoch", type="e"
        )
        cls.campaign = Campaign.objects.create(
            name="Fresh campaign",
            created_by=cls.gm,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )
        cls.plot = Plot.objects.create(
            name="Own plot",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.gm,
            campaign=cls.campaign,
        )
        cls.lineage = Lineage.objects.create(name_de="Human")
        cls.pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")

    def character(self, name, user, **fields):
        from apps.characters.models import Character

        return Character.objects.create(
            name=name,
            created_by=user,
            lineage=self.lineage,
            pronoun=self.pronoun,
            currency_map=self.currency,
            **fields,
        )

    def dramaturgy(self, user, campaign=None):
        self.client.force_login(user)
        return self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={
                    "pk": (campaign or self.campaign).pk,
                    "fragment_template": "dramaturgy",
                },
            ),
            headers={"accept-language": "en"},
        )

    def invite_url(self):
        return "http://testserver" + reverse(
            "campaigns:detail",
            kwargs={"slug": self.campaign.slug, "hash": self.campaign.campaign_hash},
        )

    def getting_started(self):
        self.client.force_login(self.gm)
        return self.client.get(
            reverse("campaigns:xhr_getting_started", kwargs={"pk": self.campaign.pk}),
            headers={"accept-language": "en"},
        )

    def test_after_the_first_chapter_the_checklist_ticks_off_its_steps(self):
        from apps.campaigns.getting_started import GettingStarted
        from apps.plots.models import Handout, PlotElement

        def done():
            return {
                step.key for step in GettingStarted(self.campaign).steps if step.done
            }

        self.assertEqual(done(), set())
        chapter = PlotElement.objects.create(plot=self.plot, name="Arrival")

        checklist = self.getting_started()
        page = self.dramaturgy(self.gm)

        self.assertFalse(GettingStarted(self.campaign).needs_kickoff)
        self.assertContains(checklist, 'class="getting-started"')
        self.assertNotContains(checklist, "is-quiet")
        self.assertNotContains(checklist, "plot-kickoff")
        self.assertContains(
            checklist, reverse("plots:select_plot_npc", kwargs={"pk": chapter.pk})
        )
        self.assertNotContains(page, 'id="plot-kickoff-')

        # The steps tick off, and with the table the checklist disappears.
        self.assertEqual(done(), {"chapter"})
        self.character("Hero", self.player, campaign=self.campaign)
        # An NPC of the plot counts in no scene too.
        self.character("Innkeeper", self.gm, plot=self.plot)
        self.assertEqual(done(), {"invite", "chapter", "npc"})
        chapter.handouts.add(
            Handout.objects.create(plot=chapter.plot, name="Letter", description="")
        )
        self.assertEqual(done(), {"invite", "chapter", "npc", "material"})
        self.assertTrue(GettingStarted(self.campaign).is_shown)

        make_table(self.campaign, "Table")

        self.assertFalse(GettingStarted(self.campaign).is_shown)
        response = self.dramaturgy(self.gm)
        self.assertContains(response, "getting-started-wrap")
        self.assertNotContains(response, "getting-started-steps")

    def test_players_see_no_checklist_no_actions_and_no_empty_groups(self):
        self.character("Hero", self.player, campaign=self.campaign)

        response = self.dramaturgy(self.player)

        self.assertContains(response, 'id="register-pc"')
        self.assertContains(response, "Hero")
        self.assertNotContains(response, "getting-started")
        self.assertNotContains(response, "dramaturgy-register-action")
        self.assertNotContains(response, 'id="register-npc"')
        self.assertNotContains(response, self.invite_url())

    def test_hiding_persists_and_is_for_the_gm_only(self):
        url = reverse("campaigns:hide_getting_started", kwargs={"pk": self.campaign.pk})
        self.character("Hero", self.player, campaign=self.campaign)
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.post(url).status_code, 403)
                self.assertEqual(
                    self.client.get(
                        reverse(
                            "campaigns:xhr_getting_started",
                            kwargs={"pk": self.campaign.pk},
                        )
                    ).status_code,
                    403,
                )
        self.campaign.refresh_from_db()
        self.assertFalse(self.campaign.getting_started_hidden)

        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 204)

        self.campaign.refresh_from_db()
        self.assertTrue(self.campaign.getting_started_hidden)
        self.assertNotContains(self.dramaturgy(self.gm), "getting-started-steps")

    def test_session_zero_is_ticked_by_the_gm_only(self):
        url = reverse("campaigns:xhr_session_zero", kwargs={"pk": self.campaign.pk})
        self.character("Hero", self.player, campaign=self.campaign)
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)
                response = self.client.post(url, {"key": "pitch", "done": "1"})
                self.assertEqual(response.status_code, 403)

        self.client.force_login(self.gm)
        htmx = {"HX-Request": "true"}
        response = self.client.post(url, {"key": "pitch", "done": "1"}, headers=htmx)
        self.assertTrue(response.context["session_zero_open"])
        self.client.post(url, {"key": "lines_and_veils", "done": "1"}, headers=htmx)
        # An unticked checkbox sends no "done".
        self.client.post(url, {"key": "pitch"}, headers=htmx)
        self.assertEqual(self.client.post(url, {"key": "nope"}).status_code, 400)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.session_zero_done, ["lines_and_veils"])
        self.assertFalse(self.client.get(url).context["session_zero_open"])
        # The checklist sits beside the plot for the game master only.
        self.assertContains(self.dramaturgy(self.gm), 'data-session-zero="')
        self.assertNotContains(self.dramaturgy(self.player), "data-session-zero")


class PlotMasterScopeTests(TestCase):
    """Adopting a master switches the campaign and its PCs to the master's rules."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun
        from apps.plots.models import Plot
        from apps.rules.models import Extension, Lineage

        cls.gm = User.objects.create_user("scope-gm")
        cls.player = User.objects.create_user("scope-player")
        cls.currency = CurrencyMap.objects.create(name="Scope coins")
        cls.world = Extension.objects.create(
            name_en="Vellmoor", identifier="scope-world", type="w"
        )
        cls.other_world = Extension.objects.create(
            name_en="Elsewhere", identifier="scope-elsewhere", type="w"
        )
        cls.modern = Extension.objects.create(
            name_en="Modern", identifier="scope-modern", type="e"
        )
        cls.antiquity = Extension.objects.create(
            name_en="Antiquity", identifier="scope-antiquity", type="e"
        )
        cls.magic = Extension.objects.create(
            name_en="Magic", identifier="scope-magic", type="x"
        )
        cls.ghosts = Extension.objects.create(
            name_en="Ghosts", identifier="scope-ghosts", type="x"
        )
        cls.core = Extension.objects.create(
            name_en="Core", identifier="scope-core", type="x", is_mandatory=True
        )
        cls.campaign = Campaign.objects.create(
            name="Scope campaign",
            created_by=cls.gm,
            world_extension=cls.world,
            epoch_extension=cls.modern,
            currency_map=cls.currency,
        )
        cls.campaign.extensions.set([cls.magic, cls.core])
        character_fields = {
            "pronoun": Pronoun.objects.create(nominative_en="they", dative_en="them"),
            "lineage": Lineage.objects.create(name_en="Human"),
            "currency_map": cls.currency,
        }
        cls.pc = Character.objects.create(
            name="Hero",
            created_by=cls.player,
            campaign=cls.campaign,
            **character_fields,
        )
        cls.pc.extensions.set([cls.world, cls.modern, cls.magic])
        cls.campaign_plot = Plot.objects.create(
            name="Current plot",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.modern,
            world_extension=cls.world,
            created_by=cls.gm,
            campaign=cls.campaign,
        )
        cls.npc = Character.objects.create(
            name="Guide", created_by=cls.gm, plot=cls.campaign_plot, **character_fields
        )
        cls.npc.extensions.set([cls.world, cls.modern])

        def master(name, epoch, extensions, world=None):
            plot = Plot.objects.create(
                name=name,
                player_abstract="",
                gm_description="",
                epoch_extension=epoch,
                world_extension=world or cls.world,
                created_by=cls.gm,
            )
            plot.extensions.set(extensions)
            return plot

        cls.antique_master = master("Roman ghosts", cls.antiquity, [cls.ghosts])
        cls.same_master = master("Modern magic", cls.modern, [cls.magic])
        cls.foreign_master = master("Far away", cls.modern, [], world=cls.other_world)

    def setUp(self):
        self.client.force_login(self.gm)

    def assign(self, plot, query=""):
        url = reverse(
            "campaigns:xhr_assign_plot",
            kwargs={"pk": self.campaign.pk, "plot_pk": plot.pk},
        )
        return self.client.post(url + query)

    def question(self, plot):
        return self.client.get(
            reverse(
                "campaigns:xhr_assign_plot_table",
                kwargs={"pk": self.campaign.pk, "plot_pk": plot.pk},
            ),
            headers={"accept-language": "en"},
        )

    def test_plot_scope_ignores_the_core_and_keeps_the_worlds_fixed_rules(self):
        # The campaign's mandatory core extension does not count as a difference.
        self.assertIsNone(self.campaign.plot_scope_change(self.same_master))
        self.world.fixed_epoch = self.modern
        self.world.save()
        self.world.fixed_extensions.set([self.magic])

        self.assertEqual(self.campaign.plot_scope(self.antique_master)[0], self.modern)
        self.assertEqual(
            list(self.campaign.plot_scope(self.antique_master)[1]), [self.magic]
        )

    def test_chooser_lists_masters_of_every_epoch_with_a_badge(self):
        self.campaign_plot.delete_with_content()

        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "dramaturgy"},
            ),
            headers={"accept-language": "en"},
        )

        self.assertCountEqual(
            response.context["available_plots"],
            [self.antique_master, self.same_master],
        )
        self.assertContains(response, "dramaturgy-choice-scope", count=1)
        self.assertContains(response, "fa-exchange-alt me-1")
        self.assertContains(
            response,
            reverse(
                "campaigns:xhr_assign_plot_table",
                kwargs={"pk": self.campaign.pk, "plot_pk": self.antique_master.pk},
            ),
        )
        self.assertNotContains(
            response,
            reverse(
                "campaigns:xhr_assign_plot_table",
                kwargs={"pk": self.campaign.pk, "plot_pk": self.same_master.pk},
            ),
        )

    def test_question_names_the_changes_and_the_player_characters(self):
        response = self.question(self.antique_master)

        self.assertContains(response, "Modern")
        self.assertContains(response, "<strong>Antiquity</strong>", html=False)
        self.assertContains(response, "Ghosts")
        self.assertContains(response, "Magic")
        self.assertContains(
            response, "The player character of this campaign is switched"
        )
        self.assertContains(response, "?scope=switch")
        self.assertNotContains(response, "?table=")

    def test_question_combines_scope_and_table(self):

        make_table(self.antique_master, "Master table")
        make_table(self.campaign, "Own table")

        response = self.question(self.antique_master)

        self.assertContains(response, "?table=overwrite&amp;scope=switch")
        self.assertContains(response, "?table=keep&amp;scope=switch")
        self.assertContains(response, "comes with a table")
        self.assertEqual(
            self.assign(self.antique_master, "?scope=switch").json(),
            {"status": "table_exists"},
        )
        self.assertEqual(
            self.assign(self.antique_master, "?table=keep").json(),
            {"status": "scope_differs"},
        )
        self.assertEqual(
            self.assign(self.antique_master, "?table=keep&scope=switch").status_code,
            200,
        )
        # The campaign, its plot and the player characters take the master's rules.
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.antiquity)
        self.assertEqual(list(self.campaign.extensions.all()), [self.ghosts])
        plot = self.campaign.plot
        self.assertEqual(plot.cloned_from, self.antique_master)
        self.assertEqual(plot.epoch_extension, self.antiquity)
        self.assertEqual(list(plot.extensions.all()), [self.ghosts])
        self.assertCountEqual(
            self.pc.extensions.all(), [self.world, self.antiquity, self.ghosts]
        )

    def test_only_the_game_master_adopts_and_only_masters_of_the_world(self):
        self.assertEqual(
            self.assign(self.foreign_master, "?scope=switch").status_code, 403
        )
        self.client.force_login(self.player)
        self.assertEqual(
            self.assign(self.antique_master, "?scope=switch").status_code, 403
        )
        self.assertEqual(self.question(self.antique_master).status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.modern)


class CampaignOwnWorldTests(TestCase):
    """A campaign without a core world plays in a world of its own."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.rules.models import Extension
        from apps.worlds.models import World

        cls.gm = User.objects.create_user("own-world-gm")
        cls.other_gm = User.objects.create_user("own-world-other")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Moderne", identifier="ow-modern", type="e"
        )
        cls.generic, cls.core_extension, cls.rules = (
            Extension.objects.create(name_de=name, identifier=identifier, type="w")
            for name, identifier in (
                ("Phase Six", "ow-phasesix"),
                ("Kernland", "ow-core"),
                ("Froe", "ow-rules"),
            )
        )
        World.objects.create(
            name_de="Phase Six",
            brand_name_de="Phase Six",
            slug="ow-phase-six",
            extension=cls.generic,
            is_default=True,
            is_active=False,
        )
        cls.core = World.objects.create(
            name_de="Kernland",
            brand_name_de="Kernland",
            slug="ow-kernland",
            extension=cls.core_extension,
            is_core=True,
        )
        cls.rules_world = World.objects.create(
            name_de="Froewelt",
            brand_name_de="Froe",
            slug="ow-froewelt",
            extension=cls.rules,
            created_by=cls.gm,
        )

    def setUp(self):
        self.client.force_login(self.gm)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def create(self, world_extension, query="", **data):
        url = (
            reverse(
                "campaigns:create_data",
                kwargs={"world_pk": world_extension.pk, "epoch_pk": self.epoch.pk},
            )
            + query
        )
        payload = {
            "name": "Moorlicht",
            "currency_map": self.currency.pk,
            "starting_template_points": 10,
            **data,
        }
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302, response.content)
        return Campaign.objects.get(name=payload["name"])

    def test_the_world_step_offers_your_own_world(self):
        response = self.client.get(reverse("campaigns:create_world"))

        self.assertContains(response, "Kernland")
        self.assertContains(response, "Your own world")
        self.assertContains(response, "Your world")
        self.assertContains(response, "Froe")
        self.client.force_login(self.other_gm)
        response = self.client.get(reverse("campaigns:create_world"))
        self.assertNotContains(response, "Froe")

    def test_the_world_step_offers_the_worlds_made_on_their_own(self):
        own = World.objects.create_own("Nebelreich", self.gm)
        shared = World.objects.create_own("Gemeinsam", self.other_gm)
        shared.members.add(self.gm)
        World.objects.create_own("Kampagnenwelt", self.gm, for_campaign=True)
        foreign = World.objects.create_own("Fremd", self.other_gm)

        response = self.client.get(reverse("campaigns:create_world"))
        self.assertEqual(set(response.context["standalone_worlds"]), {own, shared})
        # The tile's world goes through the epoch and extension steps.
        epoch_url = reverse(
            "campaigns:create_epoch", kwargs={"world_pk": self.generic.pk}
        )
        response = self.client.get(epoch_url, {"own_world": own.pk})
        self.assertEqual(response.context["own_world_pk"], own.pk)

        campaign = self.create(self.generic, query=f"?own_world={own.pk}")
        self.assertEqual(campaign.world, own)
        # Someone else's world is never used: the campaign gets a new one.
        campaign = self.create(
            self.generic, query=f"?own_world={foreign.pk}", name="Zweite"
        )
        self.assertNotIn(campaign.world, (own, foreign))
        self.assertTrue(campaign.world.created_for_campaign)

        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_user("own-world-nobody"))
        response = self.client.get(reverse("campaigns:create_world"))
        self.assertEqual(list(response.context["standalone_worlds"]), [])

    def test_the_game_master_may_set_it_in_one_of_their_worlds(self):
        from apps.campaigns.own_worlds import create_own_world

        mine = create_own_world("Nebelreich", self.gm)
        create_own_world("Fremdreich", self.other_gm)
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.generic.pk, "epoch_pk": self.epoch.pk},
        )
        form = self.client.get(url).context["form"]
        self.assertEqual(list(form.fields["own_world"].queryset), [mine])

        campaign = self.create(self.generic, own_world=mine.pk)

        self.assertEqual(campaign.world, mine)
        self.assertFalse(World.objects.filter(name_de="Moorlicht").exists())

    def test_the_master_or_the_world_preselects_currency_and_career_points(self):
        from apps.armory.models import CurrencyMap
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        world_coins, epoch_coins = (
            CurrencyMap.objects.create(name=name) for name in ("Crowns", "Shards")
        )
        Extension.objects.filter(pk=self.epoch.pk).update(currency_map=epoch_coins)
        master = Plot.objects.create(
            name="Kernfahrt",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.core_extension,
            created_by=self.other_gm,
            starting_template_points=12,
        )
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.core_extension.pk, "epoch_pk": self.epoch.pk},
        )
        for case, world_map, query, currency_map, points in (
            (
                "master, its world's map",
                world_coins,
                f"?plot_pk={master.pk}",
                world_coins,
                12,
            ),
            (
                "master, only an epoch map",
                None,
                f"?plot_pk={master.pk}",
                epoch_coins,
                12,
            ),
            ("no master, the world's map", world_coins, "", world_coins, None),
        ):
            with self.subTest(case):
                Extension.objects.filter(pk=self.core_extension.pk).update(
                    currency_map=world_map
                )
                form = self.client.get(url + query).context["form"]
                self.assertEqual(form.initial["currency_map"], currency_map)
                self.assertEqual(form.initial.get("starting_template_points"), points)
                # Still the game master's choice, under the settings' name.
                self.assertFalse(form.fields["currency_map"].disabled)
                self.assertEqual(form.fields["currency_map"].label, "Currency")

    def test_a_core_world_campaign_has_no_world_of_its_own(self):
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.core_extension.pk, "epoch_pk": self.epoch.pk},
        )
        self.assertNotContains(self.client.get(url), "plays in a world of its own")

        self.assertIsNone(self.create(self.core_extension).world)
        # A world with its own rules is used as it is, by its creator only.
        self.assertEqual(
            self.create(self.rules, name="Froefahrt").world, self.rules_world
        )
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.rules.pk, "epoch_pk": self.epoch.pk},
        )
        self.client.force_login(self.other_gm)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        self.assertRedirects(
            self.client.get(url), f"{reverse('login')}?next={url}", 302, 200
        )

    def test_a_master_world_is_shared_with_who_may_use_it(self):
        from django.contrib.auth.models import AnonymousUser, User

        from apps.campaigns import own_worlds
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        member = User.objects.create_user("own-world-member")
        extension = Extension.objects.create(
            name_de="Valken", identifier="ow-valken", type="w"
        )
        master_world = World.objects.create(
            name_de="Valken",
            brand_name_de="Valken",
            slug="ow-valken",
            extension=extension,
            created_by=self.other_gm,
            is_master_world=True,
            visibility=World.Visibility.PUBLIC,
        )
        master_world.members.add(member)
        master = Plot.objects.create(
            name="Valkenfahrt",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=extension,
            created_by=self.other_gm,
        )
        start_url = reverse("campaigns:create")
        world_step_url = reverse("campaigns:create_world")

        # A public one is offered to everyone, and every campaign there is set
        # in it, from the wizard or from one of its masters.
        anonymous = AnonymousUser()
        self.assertTrue(own_worlds.may_start_campaign_in(extension, anonymous))
        self.assertIn(extension, self.client.get(world_step_url).context["extensions"])
        self.assertIn(master, self.client.get(start_url).context["plots"])
        response = self.client.get(master.get_adopt_url())
        self.assertNotIn("own_world", response.context["form"].fields)
        self.assertTrue(response.context["fixed_world_is_shared"])
        campaign = self.create(extension, query=f"?plot_pk={master.pk}")
        self.assertEqual(campaign.world, master_world)
        self.assertEqual(campaign.plot.cloned_from, master)

        # A private or inactive one only to its creator (and, while active, its
        # members); others neither see it nor its masters, nor start there.
        for fields, users in (
            ({"visibility": World.Visibility.PRIVATE}, {self.other_gm, member}),
            ({"is_active": False}, {self.other_gm}),
        ):
            World.objects.filter(pk=master_world.pk).update(**fields)
            self.assertFalse(own_worlds.may_start_campaign_in(extension, anonymous))
            for user in (self.gm, self.other_gm, member):
                with self.subTest(**fields, user=user.username):
                    self.client.force_login(user)
                    may_use = user in users
                    self.assertEqual(
                        own_worlds.may_start_campaign_in(extension, user), may_use
                    )
                    self.assertEqual(
                        own_worlds.fixed_own_world(extension, user),
                        master_world if may_use else None,
                    )
                    offered = self.client.get(world_step_url).context["extensions"]
                    self.assertEqual(extension in offered, may_use)
                    plots = self.client.get(start_url).context["plots"]
                    self.assertEqual(master in plots, may_use)
                    response = self.client.get(master.get_adopt_url())
                    self.assertEqual(response.status_code, 200 if may_use else 403)
            World.objects.filter(pk=master_world.pk).update(
                visibility=World.Visibility.PUBLIC, is_active=True
            )
        self.client.force_login(member)
        World.objects.filter(pk=master_world.pk).update(
            visibility=World.Visibility.PRIVATE
        )
        campaign = self.create(extension, name="Mitgliederfahrt")
        self.assertEqual(campaign.world, master_world)

    def test_the_campaign_page_links_the_world_and_the_gm_may_edit_it(self):
        campaign = self.create(self.generic)

        # The fixtures have no images for the page's backdrop.
        with patch.object(Campaign, "get_backdrop_image_url", return_value=""):
            page = self.client.get(campaign.get_absolute_url())
        self.assertContains(page, campaign.world.get_absolute_url())
        fragment = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": campaign.pk, "fragment_template": "settings"},
            )
        )
        self.assertContains(fragment, "own world, Phase Six rules")
        self.assertContains(
            fragment,
            reverse("worlds:xhr_world_settings", kwargs={"slug": campaign.world.slug}),
        )

    def test_the_checklist_asks_for_the_first_page_of_the_world(self):
        from apps.campaigns.getting_started import GettingStarted
        from apps.worlds.models import WikiPage

        campaign = self.create(self.generic)

        # The own plot starts without chapters, for the kickoff wizard.
        self.assertIsNone(campaign.plot.cloned_from)
        self.assertFalse(campaign.plot.plotelement_set.exists())
        steps = {step.key: step.done for step in GettingStarted(campaign).steps}
        self.assertIs(steps["world"], False)
        WikiPage.objects.create(name_de="Hafen", world=campaign.world)
        steps = {step.key: step.done for step in GettingStarted(campaign).steps}
        self.assertIs(steps["world"], True)
        core = self.create(self.core_extension, name="Burgfest")
        self.assertNotIn("world", [s.key for s in GettingStarted(core).steps])

    def test_the_game_master_renames_and_describes_their_world(self):
        from django.contrib.auth.models import User

        campaign = self.create(self.generic)
        # A campaign without a core world gets a new one, and its clone stays there.
        world = campaign.world
        self.assertEqual(
            (world.name, world.created_by, world.extension, world.is_core),
            ("Moorlicht", self.gm, None, False),
        )
        self.assertEqual(campaign.world_extension, self.generic)
        self.assertEqual(campaign.clone().world, world)
        url = reverse("worlds:xhr_world_settings", kwargs={"slug": campaign.world.slug})

        response = self.client.post(
            url, {"name": "Nebelmoor", "description": "Nebel über allem."}
        )

        self.assertEqual(response.status_code, 302)
        world = World.objects.get(pk=campaign.world_id)
        self.assertEqual((world.name_de, world.name_en), ("Nebelmoor", "Nebelmoor"))
        self.assertEqual(world.description_1_de, "Nebel über allem.")
        # The campaign is world viewable: others see the world, not its settings.
        self.client.force_login(self.other_gm)
        self.assertEqual(self.client.get(url).status_code, 403)
        # Core worlds have no settings sidebar, not even for superusers.
        self.client.force_login(User.objects.create_superuser("own-world-admin"))
        core_url = reverse("worlds:xhr_world_settings", kwargs={"slug": self.core.slug})
        self.assertEqual(self.client.get(core_url).status_code, 403)


class PlotSpineTagTests(SimpleTestCase):
    """The spine's stand-ins for ``{% url %}`` and the avatar tags give the same output."""

    def test_stand_ins_give_the_same_output(self):
        from django.template import Template

        from apps.campaigns.templatetags.plot_spine import spine_url

        cases = [
            (
                "plots:plot_element_link_visibility",
                {"pk": 5, "kind": "npc", "object_pk": 12},
            ),
            (
                "plots:plot_element_link_visibility",
                {"pk": 70, "kind": "foe", "object_pk": 3},
            ),
            (
                "plots:xhr_master_plot_sidebar",
                {"plot_pk": 36, "kind": "npc", "pk": 2766},
            ),
            ("plots:plot_element_visibility", {"pk": 511, "action": "toggle"}),
            (
                "campaigns:xhr_character_sidebar",
                {"pk": 9, "sidebar_template": "character"},
            ),
            ("plots:quick_create_plot_child", {"plot_pk": 1, "parent_pk": 1}),
        ]
        for name, kwargs in cases:
            with self.subTest(name=name, kwargs=kwargs):
                self.assertEqual(
                    spine_url(name, **kwargs), reverse(name, kwargs=kwargs)
                )

        # Avatars are looked up once per item and render escaped.
        item = SimpleNamespace(pk=1)
        template = Template(
            '{% load plot_spine %}{% spine_avatar_url item "96x96" %}|'
            '{% spine_avatar_url item "96x96" %}|{% spine_avatar_url other "96x96" %}'
        )
        with patch(
            "apps.campaigns.templatetags.plot_spine.image_url",
            side_effect=lambda obj, *args, **kwargs: f"/img/{obj.pk}?a&b",
        ) as image_url:
            html = template.render(
                Context({"item": item, "other": SimpleNamespace(pk=2)})
            )

        self.assertEqual(html, "/img/1?a&amp;b|/img/1?a&amp;b|/img/2?a&amp;b")
        self.assertEqual(image_url.call_count, 2)
