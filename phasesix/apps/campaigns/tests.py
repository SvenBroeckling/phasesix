import json
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.forms import modelform_factory
from django.template import Context
from django.template.loader import get_template
from django.test import (
    RequestFactory,
    SimpleTestCase,
    TestCase,
    TransactionTestCase,
    override_settings,
    tag,
)
from django.urls import Resolver404, resolve, reverse
from django.utils.translation import gettext, ngettext

from apps.campaigns.models import Campaign
from apps.campaigns.templatetags.campaign_extras import create_campaign_url
from apps.campaigns.views import (
    CampaignDetailView,
    CreateCampaignDataView,
    CreateCampaignView,
)
from apps.characters.models import Character
from apps.worlds.models import World
from phasesix.migration_testing import MigratedBackTestCase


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

    def test_shared_creation_link_uses_campaign_start_for_all_brands(self):
        for world in (None, self.world(), self.world(identifier="nexus")):
            with self.subTest(world=world):
                request = self.factory.get("/")
                request.world = world
                self.assertEqual(
                    create_campaign_url(Context({"request": request})),
                    reverse("campaigns:create"),
                )

    def test_campaign_start_ignores_obsolete_ruleset_query(self):
        request = self.factory.get(
            reverse("campaigns:create"), {"ruleset": "tirakan_essential"}
        )
        request.world = self.world()
        request.user = AnonymousUser()
        with patch("apps.campaigns.views.Plot.objects") as plots:
            response = CreateCampaignView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("ruleset", response.context_data)
        plots.available_to.assert_called_once_with(request.user)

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
        with patch.object(CreateCampaignDataView, "gets_own_world", False):
            form = view.get_form(form_class)

        self.assertNotIn("currency_map", form.fields)
        self.assertIn("starting_template_points", form.fields)

    @override_settings(ALLOWED_HOSTS=["tr.localhost"])
    def test_campaign_invite_link_uses_the_request_host(self):
        request = self.factory.get("/", secure=True, HTTP_HOST="tr.localhost:8000")
        request.user = AnonymousUser()
        campaign = SimpleNamespace(
            slug="la-dame-blanche-2",
            campaign_hash="invite-hash",
            may_edit=Mock(return_value=False),
            is_player=Mock(return_value=False),
            may_view_rolls=Mock(return_value=False),
            may_view_settings=Mock(return_value=False),
        )
        view = CampaignDetailView()
        view.request = request
        view.kwargs = {}
        view.object = campaign

        context = view.get_context_data()

        self.assertEqual(
            context["invite_link"],
            "https://tr.localhost:8000/campaigns/la-dame-blanche-2/invite/invite-hash",
        )

    def test_empty_homebrew_notice_is_shown_to_anonymous_visitors(self):
        request = self.factory.get("/")
        request.user = AnonymousUser()
        content = get_template("campaigns/fragments/homebrew.html").render(
            {
                "request": request,
                "object": SimpleNamespace(id=1),
                "may_edit": False,
                "homebrew_sections": [],
                "homebrew_has_objects": False,
            }
        )

        self.assertIn(gettext("No homebrew yet"), content)
        self.assertNotIn("campaign_pk=", content)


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
            reverse(f"campaigns:{name}", kwargs=kwargs), HTTP_ACCEPT_LANGUAGE="en"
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

    def test_plot_card_shows_wiki_labels_instead_of_tags(self):
        self.plot.player_abstract = "Fog over [[moor|the *moor*]].{{moor-map|left}}"
        self.plot.save()

        response = self.get("create")

        self.assertContains(response, "Fog over the *moor*.")
        self.assertNotContains(response, "[[")
        self.assertNotContains(response, "{{")

    def test_own_plot_card_comes_before_the_plots(self):
        content = self.get("create").content.decode()

        self.assertLess(
            content.index("plot-choice-card-own"),
            content.index('class="creation-choice-card plot-choice-card"'),
        )

    def test_world_and_epoch_pages_use_the_creation_cards(self):
        for response in (
            self.get("create_world"),
            self.get("create_epoch", world_pk=self.world.pk),
        ):
            with self.subTest(response=response):
                self.assertContains(response, "character-creation-grid")
                self.assertContains(response, 'class="creation-choice-card"')
                self.assertNotContains(response, "create-epoch-card")

    def test_extension_without_image_is_a_selectable_tile(self):
        response = self.get(
            "create_extensions", world_pk=self.world.pk, epoch_pk=self.epoch.pk
        )

        self.assertContains(response, f'data-extension-id="{self.extension.pk}"')
        self.assertContains(response, 'aria-pressed="false"')
        self.assertContains(response, "fas fa-ghost creation-choice-card-sigil")
        self.assertContains(response, 'name="extensions"')
        self.assertContains(
            response,
            reverse(
                "campaigns:create_data",
                kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
            ),
        )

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
        cls.location = Location.objects.create(name="Sunken abbey", description="-")
        cls.secret_location = Location.objects.create(
            name="Abbot's crypt", description="-"
        )
        cls.handout = Handout.objects.create(name="Fisher's letter", description="-")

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

    def test_anonymous_visitors_see_visible_foes_locations_and_handouts(self):
        response = self.fragment()

        self.assertContains(response, "The Drowned Bell")
        self.assertContains(response, "Fishers hear a bell at night.")
        self.assertContains(response, "Brannoc the Bold")
        self.assertContains(response, "Sunken abbey")
        self.assertContains(response, "Fisher&#x27;s letter")
        self.assertContains(
            response,
            reverse(
                "campaigns:xhr_location_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": self.location.pk},
            ),
        )
        self.assertContains(
            response,
            reverse(
                "campaigns:xhr_handout_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": self.handout.pk},
            ),
        )
        self.assertContains(response, "Lake wraith")
        self.assertNotContains(response, "Abbot&#x27;s crypt")
        self.assertNotContains(response, "Into the crypt")
        self.assertNotContains(response, "The abbot is still alive.")
        self.assertNotContains(response, "The abbot rang it.")
        self.assertNotContains(response, "is-veiled")

    def test_players_see_visible_foes_but_not_hidden_ones(self):
        from apps.plots.models import PlotElementFoe

        response = self.fragment(self.player)

        self.assertContains(response, "Lake wraith")
        self.assertContains(
            response,
            reverse(
                "campaigns:xhr_plot_foe_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": self.foe.pk},
            ),
        )
        self.assertNotContains(response, "Abbot&#x27;s crypt")

        PlotElementFoe.objects.filter(foe=self.foe).update(is_visible=False)
        self.assertNotContains(self.fragment(self.player), "Lake wraith")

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
        self.assertContains(
            response,
            f'data-plot-register-elements="{self.secret_location.plotelement_set.get().pk}"',
        )

    def foe_sidebar(self, user, **params):
        self.client.force_login(user)
        url = reverse(
            "campaigns:xhr_plot_foe_sidebar",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.foe.pk},
        )
        return self.client.get(url, params)

    def test_game_master_rolls_foe_actions_as_campaign_rolls(self):
        response = self.foe_sidebar(self.game_master)

        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        campaign = f'data-dice-campaign="{self.campaign.pk}"'
        # Initiative and one button per action.
        self.assertEqual(content.count(campaign), 3)
        self.assertContains(response, 'data-dice-roll="7d6"')
        self.assertContains(response, 'data-dice-header="Lake wraith: Drown"')
        self.assertContains(
            response,
            'data-dice-description="Pulls &lt;b onclick=&quot;steal()&quot;&gt;'
            'under&lt;/b&gt;."',
        )
        self.assertContains(response, 'data-dice-roll="5d6"')
        self.assertContains(response, 'data-dice-header="Lake wraith: Wail"')

    def test_players_and_the_player_preview_get_no_roll_buttons(self):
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

    def test_campaign_without_plot_offers_plots_to_the_game_master(self):
        response = self.fragment(self.game_master, self.empty_campaign)

        self.assertContains(response, gettext("Choose a plot"))
        self.assertContains(response, "Brannoc the Bold")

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

    def test_campaign_clone_keeps_ordinary_npcs_and_plot_content(self):
        clone = self.campaign.clone()
        self.assertNotEqual(clone.pk, self.campaign.pk)
        self.assertEqual(clone.plot.gm_description, "Secret story")
        npc = Character.objects.npcs_of(clone).get()
        self.assertNotEqual(npc.pk, self.npc.pk)
        self.assertEqual(clone.plot.plotelement_set.get().npc.get(), npc)

    def test_campaign_clone_gives_plot_npcs_the_cloned_plot(self):
        loose_plot_npc = self.npc.clone(plot=self.plot)

        clone = self.campaign.clone()

        element_npc = clone.plot.plotelement_set.get().npc.get()
        self.assertEqual(element_npc.plot, clone.plot)
        self.assertEqual(element_npc.cloned_from, self.npc)
        clone_npcs = Character.objects.npcs_of(clone)
        clones = {npc.cloned_from_id: npc for npc in clone_npcs}
        self.assertEqual(set(clones), {self.npc.id, loose_plot_npc.id})
        self.assertEqual(clones[loose_plot_npc.id].plot, clone.plot)
        self.assertEqual(clones[loose_plot_npc.id].npc_campaign, clone)
        self.assertFalse(
            clone_npcs.filter(id__in=[self.npc.id, loose_plot_npc.id]).exists()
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


@tag("slow")
class EssentialRemovalMigrationTests(TransactionTestCase):
    """Exercise the deployed schema and data, not just the current models."""

    previous = {
        "campaigns": "0033_campaign_foundry_token",
        "characters": "0040_backfill_plot_npc_campaign",
        "plots": "0023_plot_export_version",
        "essential_characters": "0005_alter_essentialcharacterskill_options_and_more",
        "armory": "0040_remove_item_brewing_effect",
        "magic": "0015_spellorigin_image_focal_x_spellorigin_image_focal_y_and_more",
        "rules": "0027_lineage_created_by_lineage_homebrew_campaign_and_more",
        # table/0017 needs the newer plots and campaigns migrations.
        "table": "0016_tableobject_path_kind",
    }

    def test_removal_preserves_campaigns_plots_and_shared_content(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [
            (app, self.previous.get(app, migration)) for app, migration in latest
        ]
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(previous)
        old = executor.loader.project_state(previous).apps

        def create(app, model_name, **fields):
            return old.get_model(app, model_name).objects.create(**fields)

        owner = create("auth", "User", username="removal-owner")
        currency = create("armory", "CurrencyMap", name="Coins")
        epoch = create(
            "rules",
            "Extension",
            name_de="Medieval",
            identifier="removal-epoch",
            type="e",
        )
        world = create(
            "rules", "Extension", name_de="Tirakan", identifier="tirakan", type="w"
        )
        lineage = create(
            "rules",
            "Lineage",
            name_de="Human",
            essential_enabled=True,
            essential_benefit_de="Old benefit",
        )
        category = create("rules", "TemplateCategory", name_de="Careers")
        path = create(
            "rules",
            "Template",
            name_de="Scout",
            category=category,
            essential_enabled=True,
            essential_facet_de="Old facet",
        )
        lineage.extensions.add(world)
        path.extensions.add(world)
        pronoun = create(
            "characters",
            "Pronoun",
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        campaign = create(
            "campaigns",
            "Campaign",
            name="Keep this campaign",
            slug="keep-this-campaign",
            created_by=owner,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
            ruleset="tirakan_essential",
        )
        regular_campaign = create(
            "campaigns",
            "Campaign",
            name="Regular campaign",
            slug="regular-campaign",
            created_by=owner,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        plot = create(
            "plots",
            "Plot",
            name="Keep this plot",
            player_abstract="Public story",
            gm_description="Secret story",
            created_by=owner,
            campaign=campaign,
            world_extension=world,
            epoch_extension=epoch,
            ruleset="tirakan_essential",
        )
        standalone = create(
            "plots",
            "Plot",
            name="Standalone plot",
            player_abstract="Standalone story",
            gm_description="",
            created_by=owner,
            world_extension=world,
            epoch_extension=epoch,
            ruleset="tirakan_essential",
        )
        element = create("plots", "PlotElement", plot=plot, name="Opening scene")
        handout = create("plots", "Handout", name="Keep handout")
        element.handouts.add(handout)
        character = create(
            "characters",
            "Character",
            name="Regular character",
            slug="regular-character",
            created_by=owner,
            campaign=campaign,
            lineage=lineage,
            pronoun=pronoun,
            currency_map=currency,
        )
        element.npc.add(character)
        bond = create(
            "essential_characters",
            "EssentialBond",
            name_de="Retired bond",
            created_by=owner,
            homebrew_campaign=campaign,
        )
        essential = create(
            "essential_characters",
            "EssentialCharacter",
            slug="retired-character",
            name="Retired character",
            created_by=owner,
            campaign=campaign,
            ancestry=lineage,
            path=path,
            bond=bond,
        )
        npc = create(
            "essential_characters",
            "EssentialCharacter",
            slug="retired-npc",
            name="Retired NPC",
            created_by=owner,
            npc_campaign=campaign,
            plot=plot,
        )
        create(
            "essential_characters",
            "EssentialCharacterSkill",
            character=essential,
            name_de="Retired skill",
            rank=2,
        )
        element.essential_npc.add(npc)
        item_type = create("armory", "ItemType", name_de="Gear")
        item = create(
            "armory",
            "Item",
            name_de="Rope",
            type=item_type,
            weight=1,
            price=2,
            essential_enabled=True,
        )
        weapon_type = create("armory", "WeaponType", name_de="Swords")
        weapon = create(
            "armory",
            "Weapon",
            name_de="Sword",
            type=weapon_type,
            weight=1,
            price=5,
            essential_enabled=True,
            essential_damage="2",
        )
        armor_type = create("armory", "RiotGearType", name_de="Armor")
        armor = create(
            "armory",
            "RiotGear",
            name_de="Mail",
            type=armor_type,
            weight=2,
            price=10,
            essential_enabled=True,
            essential_protection="2",
        )
        origin = create(
            "magic",
            "SpellOrigin",
            name_de="Arcane",
            essential_enabled=True,
            essential_description="Old magic",
        )
        attribute = create(
            "rules", "Attribute", name_de="Mind", identifier="mind", kind="p"
        )
        spell_type = create(
            "magic", "SpellType", name_de="Spell", reference_attribute=attribute
        )
        variant = create("magic", "SpellVariant", name_de="Basic")
        spell = create(
            "magic",
            "BaseSpell",
            name_de="Light",
            rules_de="Glows",
            type=spell_type,
            variant=variant,
            origin=origin,
            spell_point_cost=1,
            essential_enabled=True,
        )
        essential.items.add(item)
        essential.weapons.add(weapon)
        essential.armor.add(armor)
        essential.magic_aspects.add(origin)
        essential.spells.add(spell)
        content_type = create(
            "contenttypes",
            "ContentType",
            app_label="essential_characters",
            model="essentialcharacter",
        )
        permission = create(
            "auth",
            "Permission",
            content_type=content_type,
            codename="view_essentialcharacter",
            name="View retired character",
        )
        owner.user_permissions.add(permission)
        regular_type = old.get_model("contenttypes", "ContentType").objects.get(
            app_label="characters", model="character"
        )
        regular_permission = old.get_model("auth", "Permission").objects.get(
            content_type=regular_type, codename="view_character"
        )
        owner.user_permissions.add(regular_permission)

        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        current = executor.loader.project_state(latest).apps
        preserved = (
            campaign,
            regular_campaign,
            plot,
            standalone,
            element,
            handout,
            character,
            lineage,
            path,
            item,
            weapon,
            armor,
            origin,
            spell,
        )
        for record in preserved:
            with self.subTest(model=record._meta.label):
                model = current.get_model(
                    record._meta.app_label, record._meta.model_name
                )
                saved = model.objects.get(pk=record.pk)
                name_field = "name_de" if hasattr(record, "name_de") else "name"
                self.assertEqual(
                    getattr(saved, name_field), getattr(record, name_field)
                )
                with connection.cursor() as cursor:
                    columns = connection.introspection.get_table_description(
                        cursor, model._meta.db_table
                    )
                self.assertFalse(
                    any(
                        column.name.startswith("essential_") or column.name == "ruleset"
                        for column in columns
                    )
                )
        self.assertFalse(
            any(
                "essential" in table for table in connection.introspection.table_names()
            )
        )
        saved_plot = current.get_model("plots", "Plot").objects.get(pk=plot.pk)
        self.assertEqual(saved_plot.campaign_id, campaign.pk)
        self.assertEqual(saved_plot.player_abstract, "Public story")
        self.assertEqual(saved_plot.gm_description, "Secret story")
        saved_element = current.get_model("plots", "PlotElement").objects.get(
            pk=element.pk
        )
        self.assertEqual(
            list(saved_element.npc.values_list("pk", flat=True)), [character.pk]
        )
        self.assertEqual(
            list(saved_element.handouts.values_list("pk", flat=True)), [handout.pk]
        )
        self.assertFalse(
            current.get_model("contenttypes", "ContentType")
            .objects.filter(app_label="essential_characters")
            .exists()
        )
        self.assertFalse(
            current.get_model("auth", "Permission")
            .objects.filter(pk=permission.pk)
            .exists()
        )
        saved_owner = current.get_model("auth", "User").objects.get(pk=owner.pk)
        self.assertEqual(
            list(saved_owner.user_permissions.values_list("pk", flat=True)),
            [regular_permission.pk],
        )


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

    def test_detail_panes_load_when_their_tab_is_shown(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # The page header needs a backdrop; the test world extension has no image.
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.gif",
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
            b"\x00\x02\x02D\x01\x00;",
            content_type="image/gif",
        )
        self.campaign.save()
        self.client.force_login(self.game_master)

        response = self.client.get(self.campaign.get_absolute_url())

        self.assertNotContains(response, "intersect")
        self.assertContains(response, "data-pane-loader", count=4)
        self.assertContains(response, 'hx-trigger="pane-shown, refresh-fragments')

    def test_anonymous_cannot_read_campaign_settings(self):
        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_settings",
                kwargs={"pk": self.campaign.pk, "mode": "integration"},
            )
        )

        self.assertEqual(response.status_code, 403)

    def test_game_master_cannot_remove_character_from_another_campaign(self):
        self.client.force_login(self.game_master)

        self.client.post(
            reverse(
                "campaigns:xhr_remove_character",
                kwargs={
                    "pk": self.campaign.pk,
                    "character_pk": self.player_character.pk,
                },
            )
        )

        self.player_character.refresh_from_db()
        self.assertEqual(self.player_character.campaign, self.other_campaign)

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
        self.client.force_login(self.player)

        response = self.client.post(
            reverse(
                "campaigns:xhr_campaign_settings",
                kwargs={"pk": self.campaign.pk, "mode": "integration"},
            ),
            {"discord_webhook_url": "https://evil.example/hook"},
        )

        self.assertEqual(response.status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(
            self.campaign.discord_webhook_url, "https://discord.example/secret"
        )

    def test_owner_can_remove_own_campaign_character(self):
        self.player_character.campaign = self.campaign
        self.player_character.save()
        self.client.force_login(self.game_master)

        self.client.post(
            reverse(
                "campaigns:xhr_remove_character",
                kwargs={
                    "pk": self.campaign.pk,
                    "character_pk": self.player_character.pk,
                },
            )
        )

        self.player_character.refresh_from_db()
        self.assertIsNone(self.player_character.campaign)

    def test_game_master_cannot_switch_character_of_another_campaign(self):
        self.client.force_login(self.game_master)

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
        cls.campaign, cls.other_campaign = (
            Campaign.objects.create(
                name=name,
                created_by=owner,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=currency,
            )
            for name in ("Room campaign", "Other campaign")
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

    def test_room_names_carry_a_valid_token(self):
        from apps.campaigns.ws_rooms import is_valid_room_name

        for room in (self.campaign.ws_room_name, self.character.ws_room_name):
            with self.subTest(room=room):
                self.assertTrue(is_valid_room_name(room))

    def test_guessable_or_tampered_room_names_are_invalid(self):
        from apps.campaigns.ws_rooms import is_valid_room_name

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

    def test_connect_rejects_invalid_room(self):
        consumer = self.consumer(f"campaign-{self.campaign.id}")

        consumer.connect()

        consumer.close.assert_called_once_with()
        consumer.accept.assert_not_called()

    @patch("apps.campaigns.consumers.async_to_sync")
    def test_connect_accepts_valid_room(self, async_to_sync):
        consumer = self.consumer(self.campaign.ws_room_name)

        consumer.connect()

        consumer.accept.assert_called_once_with()
        consumer.close.assert_not_called()

    @patch("apps.campaigns.consumers.roll_and_send")
    def test_roll_for_campaign_of_this_room_is_sent(self, roll_and_send):
        consumer = self.consumer(self.campaign.ws_room_name)
        consumer.scope["user"] = self.campaign.created_by

        consumer.receive(
            text_data=json.dumps(
                {
                    "type": "dice_roll",
                    "roll": "2d6",
                    "header": "Hit",
                    "campaign": self.campaign.id,
                }
            )
        )

        roll_and_send.assert_called_once()

    @patch("apps.campaigns.consumers.roll_and_send")
    def test_roll_for_another_room_is_ignored(self, roll_and_send):
        consumer = self.consumer(self.campaign.ws_room_name)

        for target in (
            {"campaign": self.other_campaign.id},
            {"character": self.character.id},
            {"character": "not-a-number"},
        ):
            with self.subTest(target=target):
                consumer.receive(
                    text_data=json.dumps(
                        {"type": "dice_roll", "roll": "2d6", "header": "Hit", **target}
                    )
                )

        roll_and_send.assert_not_called()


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
        # The consumer only passes the foe token on; dice.foe_token_of checks it.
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

                self.roll(consumer, character=character.pk)

                self.assertEqual(roll_and_send.called, allowed)
                self.assertEqual(len(self.refusals(consumer)), 0 if allowed else 1)
                if allowed:
                    self.assertEqual(
                        roll_and_send.call_args.kwargs["user"],
                        user,
                    )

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

    def test_character_roll_cannot_carry_a_foe(self, roll_and_send):
        consumer = self.consumer(self.player)

        self.roll(
            consumer, character=self.player_character.pk, foe_token=self.foe_token
        )

        self.assertIsNone(roll_and_send.call_args.kwargs["foe_token_id"])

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

    def test_non_object_messages_are_ignored(self, roll_and_send):
        consumer = self.consumer(self.game_master)

        consumer.receive(text_data=json.dumps(["dice_roll"]))

        roll_and_send.assert_not_called()
        consumer.send.assert_not_called()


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

    @classmethod
    def setUpTestData(cls):
        DiceConsumerAuthorisationTests.setUpTestData.__func__(cls)

    def render_tag(self, host, secure):
        from django.template import Template

        request = RequestFactory().get("/", HTTP_HOST=host, secure=secure)
        template = Template("{% load campaign_extras %}{% ws_room_url name %}")
        return template.render(Context({"request": request, "name": "campaign-1-x"}))

    def test_tag_follows_the_host_and_scheme_of_the_request(self):
        for host, secure, expected in (
            ("phasesix.org", True, "wss://phasesix.org/ws/campaign/campaign-1-x/"),
            (
                "tirakans-reiche.de",
                True,
                "wss://tirakans-reiche.de/ws/campaign/campaign-1-x/",
            ),
            ("localhost:8104", False, "ws://localhost:8104/ws/campaign/campaign-1-x/"),
        ):
            with self.subTest(host=host):
                self.assertEqual(self.render_tag(host, secure), expected)

    def test_proxy_headers_decide_host_and_scheme(self):
        request = RequestFactory().get(
            "/",
            HTTP_HOST="web:4444",
            HTTP_X_FORWARDED_HOST="tirakans-reiche.de",
            HTTP_X_FORWARDED_PROTO="https",
        )
        from apps.campaigns.ws_rooms import room_url

        self.assertEqual(
            room_url(request, "campaign-1-x"),
            "wss://tirakans-reiche.de/ws/campaign/campaign-1-x/",
        )

    def test_sheet_and_campaign_page_use_the_world_host(self):
        from apps.characters.models import Character

        # The page headers need backdrops; the test extensions have no images.
        for model in (Character, Campaign):
            patcher = patch.object(model, "get_backdrop_image_url", return_value="")
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(self.game_master)
        for url, room in (
            (
                reverse("characters:detail", kwargs={"slug": self.npc.slug}),
                self.npc.ws_room_name,
            ),
            (
                reverse("campaigns:detail", kwargs={"slug": self.campaign.slug}),
                self.campaign.ws_room_name,
            ),
        ):
            with self.subTest(url=url):
                response = self.client.get(
                    url, HTTP_HOST="tirakans-reiche.de", secure=True
                )
                self.assertContains(
                    response,
                    f'id="room-url">wss://tirakans-reiche.de/ws/campaign/{room}/<',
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

        cookie = self.session_cookie(self.player)

        message = async_to_sync(self.roll)(cookie)

        self.assertEqual(message["type"], "dice_roll")
        self.assertEqual(message["message"]["header"], "Agility")
        self.assertEqual(
            Roll.objects.filter(character=self.player_character).count(), 1
        )

    def test_without_the_session_cookie_the_roll_is_refused(self):
        from asgiref.sync import async_to_sync

        message = async_to_sync(self.roll)(None)

        self.assertEqual(message["type"], "refused")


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

    def test_pages_of_the_brand_hosts_may_connect(self):
        from asgiref.sync import async_to_sync

        for origin in (
            b"https://phasesix.org",
            b"https://tirakans-reiche.de",
            b"https://division-v.de",
        ):
            with self.subTest(origin=origin):
                self.assertTrue(async_to_sync(self.connect)(origin))

    def test_foreign_or_missing_origin_is_refused(self):
        from asgiref.sync import async_to_sync

        for origin in (
            b"https://evil.example",
            b"https://public.phasesix.org",
            b"null",
            None,
        ):
            with self.subTest(origin=origin):
                self.assertFalse(async_to_sync(self.connect)(origin))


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
        cls.handout = Handout.objects.create(name="Map", description="")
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

    def test_dramaturgy_offers_only_templates_available_to_the_user(self):
        self.campaign_plot.delete_with_content()
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={"pk": self.campaign.pk, "fragment_template": "dramaturgy"},
            )
        )

        self.assertEqual(
            list(response.context["available_plots"]), [self.published_master]
        )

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

        self.assertContains(response, "Ride to Asgoran and brann.")
        self.assertNotContains(response, "[[")
        self.assertNotContains(response, "{{")

    def test_private_master_of_another_user_cannot_be_previewed_or_adopted(self):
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

        self.assertEqual(preview.status_code, 403)
        self.assertEqual(adopt.status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.plot, self.campaign_plot)

    def test_private_master_cannot_start_a_campaign_of_another_user(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:create_data",
                kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
            ),
            {"plot_pk": self.private_master.pk},
        )

        self.assertEqual(response.status_code, 404)

    def test_owner_may_adopt_their_private_master(self):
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

    def test_adopting_replaces_the_plot_and_deletes_its_npcs(self):
        from apps.characters.models import Character
        from apps.plots.models import Handout

        response = self.post(
            "xhr_assign_plot", pk=self.campaign.pk, plot_pk=self.published_master.pk
        )

        self.assertEqual(response.status_code, 200)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.plot.cloned_from, self.published_master)
        self.assertEqual(self.campaign.plot.created_by, self.game_master)
        self.assertFalse(Character.objects.filter(pk=self.npc.pk).exists())
        self.assertFalse(Handout.objects.filter(pk=self.handout.pk).exists())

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

    def test_invalid_data_shows_errors_and_keeps_the_query(self):
        response = self.client.post(
            f"{self.url}?plot_pk={self.master.pk}",
            {"name": "", "currency_map": self.currency.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Campaign.objects.filter(created_by=self.user).exists())
        self.assertRegex(
            response.content.decode(),
            r'form-floating">\s*<input[^>]*name="name"[^>]*is-invalid',
        )
        self.assertContains(response, f'action="?plot_pk={self.master.pk}"')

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

    def test_valid_data_creates_the_campaign_from_the_plot(self):
        response = self.client.post(
            f"{self.url}?extensions={self.extension.pk}&plot_pk={self.master.pk}",
            {
                "name": "Mill campaign",
                "currency_map": self.currency.pk,
                "starting_template_points": 10,
            },
        )

        campaign = Campaign.objects.get(name="Mill campaign")
        self.assertRedirects(
            response, campaign.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertEqual(list(campaign.extensions.all()), [self.extension])
        self.assertEqual(campaign.plot.cloned_from, self.master)

    def test_campaign_from_a_master_takes_its_extensions_not_the_query(self):
        from apps.rules.models import Extension

        other = Extension.objects.create(
            name_de="Steam", identifier="data-steam", type="x"
        )

        self.client.post(
            f"{self.url}?extensions={other.pk}&plot_pk={self.master.pk}",
            {
                "name": "Master scope",
                "currency_map": self.currency.pk,
                "starting_template_points": 10,
            },
        )

        campaign = Campaign.objects.get(name="Master scope")
        self.assertEqual(campaign.epoch_extension, self.epoch)
        self.assertEqual(list(campaign.extensions.all()), [self.extension])

    def test_own_plot_starts_without_chapters_for_the_kickoff_wizard(self):
        self.client.post(
            self.url,
            {
                "name": "Own campaign",
                "currency_map": self.currency.pk,
                "starting_template_points": 10,
            },
        )

        plot = Campaign.objects.get(name="Own campaign").plot
        self.assertIsNone(plot.cloned_from)
        self.assertFalse(plot.plotelement_set.exists())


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

    def test_get_or_create_plot_makes_a_stub_plot_once(self):
        from apps.plots.models import STUB_PLOT_MARKER

        plot = self.campaign.get_or_create_plot()

        self.assertEqual(plot.campaign, self.campaign)
        self.assertEqual(plot.name, self.campaign.name)
        self.assertEqual(plot.created_by, self.game_master)
        self.assertEqual(plot.gm_description, STUB_PLOT_MARKER)
        self.assertEqual(list(plot.extensions.all()), [self.extra])
        self.assertEqual(self.campaign.get_or_create_plot(), plot)

    def test_holding_element_is_a_gm_only_root_after_the_others(self):
        from apps.plots.models import HOLDING_ELEMENT_NAME, PlotElement

        plot = self.campaign.get_or_create_plot()
        PlotElement.objects.create(plot=plot, name="Act one", ordering=4)

        element = plot.get_or_create_holding_element()

        self.assertEqual(element.name, HOLDING_ELEMENT_NAME)
        self.assertIsNone(element.parent)
        self.assertEqual(element.ordering, 5)
        self.assertFalse(element.is_visible)
        self.assertEqual(plot.get_or_create_holding_element(), element)

    def test_adding_a_wiki_foe_puts_it_into_the_holding_element(self):
        response = self.add_foe(self.game_master)

        self.assertEqual(response.status_code, 200)
        element = self.campaign.plot.get_or_create_holding_element()
        self.assertEqual(list(element.foes.all()), [self.wolf])

    def test_only_the_game_master_may_add_a_foe(self):
        from apps.plots.models import Plot

        self.assertEqual(self.add_foe(self.stranger).status_code, 403)

        self.assertFalse(Plot.objects.filter(campaign=self.campaign).exists())

    def test_foreign_homebrew_is_refused_by_id(self):
        from apps.plots.models import Plot
        from apps.rules.models import Foe

        foreign = Foe.objects.create(
            name_de="Fen witch",
            type=self.beasts,
            is_homebrew=True,
            homebrew_campaign=self.other_campaign(),
        )
        foreign.extensions.add(self.campaign.world_extension)

        self.assertEqual(self.add_foe(self.game_master, foreign).status_code, 404)

        self.assertFalse(Plot.objects.filter(campaign=self.campaign).exists())

    def test_another_worlds_foe_is_added_and_flagged_out_of_scope(self):
        from apps.rules.models import Extension, Foe

        alien = Foe.objects.create(name_de="Sand worm", type=self.beasts)
        alien.extensions.add(
            Extension.objects.create(
                name_de="Elsewhere", identifier="entry-elsewhere", type="w"
            )
        )

        self.assertEqual(self.add_foe(self.game_master, alien).status_code, 200)

        element = self.campaign.plot.get_or_create_holding_element()
        self.assertEqual(list(element.foes.all()), [alien])
        self.assertEqual(list(self.campaign.out_of_scope_content()["foes"]), [alien])

    def test_own_homebrew_and_foes_the_plot_links_may_be_added(self):
        from apps.plots.models import PlotElement
        from apps.rules.models import Foe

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
        PlotElement.objects.create(
            plot=self.campaign.get_or_create_plot(), name="Mill"
        ).foes.add(linked)

        for foe in (own, linked):
            with self.subTest(foe=foe.name):
                self.assertEqual(self.add_foe(self.game_master, foe).status_code, 200)

        element = self.campaign.plot.get_or_create_holding_element()
        self.assertEqual(set(element.foes.all()), {own, linked})

    def test_campaign_homebrew_foe_goes_into_the_holding_element(self):
        from types import SimpleNamespace

        from apps.homebrew.forms import CreateFoeForm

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
            },
            character=None,
            campaign=self.campaign,
            request=SimpleNamespace(user=self.game_master, POST={}),
        )
        self.assertTrue(form.is_valid(), form.errors)

        foe = form.save()

        element = self.campaign.plot.get_or_create_holding_element()
        self.assertEqual(list(element.foes.all()), [foe])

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
        cls.campaign.get_or_create_plot().get_or_create_holding_element().foes.add(
            cls.old_foe
        )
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

    def test_game_form_offers_the_creation_choices(self):
        from apps.campaigns.forms import CampaignSettingsGameForm

        form = CampaignSettingsGameForm(instance=self.campaign)

        epochs = form.fields["epoch_extension"].queryset
        extensions = form.fields["extensions"].queryset
        self.assertIn(self.new_epoch, epochs)
        self.assertNotIn(self.magic, epochs)
        self.assertIn(self.magic, extensions)
        self.assertNotIn(self.inactive, extensions)
        self.assertNotIn(self.new_epoch, extensions)

    def test_game_form_keeps_a_worlds_fixed_epoch_and_extensions(self):
        from apps.campaigns.forms import CampaignSettingsGameForm

        self.world.fixed_epoch = self.epoch
        self.world.save()
        self.world.fixed_extensions.add(self.magic)

        form = CampaignSettingsGameForm(instance=self.campaign)

        self.assertNotIn("epoch_extension", form.fields)
        self.assertNotIn("extensions", form.fields)

    def test_game_form_sets_the_visibility(self):
        self.client.force_login(self.game_master)
        self.assertContains(
            self.client.get(self.settings_url()), 'value="participants"'
        )

        response = self.client.post(
            self.settings_url(),
            self.game_data(visibility=Campaign.Visibility.PARTICIPANTS),
        )

        self.assertEqual(response.status_code, 302)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.visibility, Campaign.Visibility.PARTICIPANTS)

    def test_unchanged_rules_save_without_confirm_step(self):
        self.client.force_login(self.game_master)

        response = self.client.post(self.settings_url(), self.game_data(name="Renamed"))

        self.assertEqual(response.status_code, 302)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.name, "Renamed")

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
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.new_epoch)
        self.assertEqual(list(self.campaign.extensions.all()), [self.magic])
        plot = self.campaign.get_or_create_plot()
        self.assertEqual(plot.epoch_extension, self.new_epoch)
        self.assertEqual(list(plot.extensions.all()), [self.magic])
        # Saving alone does not touch the characters.
        self.assertIn(self.epoch, self.pc.extensions.all())

    def test_own_homebrew_foes_are_never_out_of_scope(self):
        from apps.rules.models import Foe

        holding = self.campaign.get_or_create_plot().get_or_create_holding_element()
        beasts = self.old_foe.type
        own = Foe.objects.create(
            name_de="Moor hag",
            type=beasts,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        foreign = Foe.objects.create(
            name_de="Fen witch",
            type=beasts,
            is_homebrew=True,
            homebrew_campaign=Campaign.objects.create(
                name="Other campaign",
                created_by=self.player,
                world_extension=self.world,
                epoch_extension=self.epoch,
                currency_map=self.coins,
            ),
        )
        canon = Foe.objects.create(name_de="Stray dog", type=beasts)
        holding.foes.add(own, foreign, canon)
        self.campaign.epoch_extension = self.new_epoch
        self.campaign.save()

        self.assertEqual(
            set(self.campaign.out_of_scope_content()["foes"]),
            {self.old_foe, foreign, canon},
        )

    def test_confirm_step_applies_to_player_characters_by_default(self):
        from apps.campaigns.forms import ApplyCampaignSettingsForm

        self.assertTrue(
            ApplyCampaignSettingsForm().fields["apply_to_characters"].initial
        )
        self.campaign.epoch_extension = self.new_epoch
        self.campaign.currency_map = self.credits
        self.campaign.save()
        self.campaign.extensions.set([self.magic])
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.apply_url(),
            {"apply_to_characters": "on", "changed": ["rules", "currency"]},
        )

        self.assertEqual(response.status_code, 302)
        self.pc.refresh_from_db()
        self.assertEqual(
            set(self.pc.extensions.all()), {self.world, self.new_epoch, self.magic}
        )
        self.assertEqual(self.pc.currency_map, self.credits)
        self.assertEqual(
            list(
                self.pc.charactercurrency_set.values_list(
                    "currency_map_unit", "quantity"
                )
            ),
            [(self.credit.pk, 25)],
        )
        self.npc.refresh_from_db()
        self.assertEqual(set(self.npc.extensions.all()), {self.world, self.epoch})
        self.assertEqual(self.npc.currency_map, self.coins)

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
        self.assertEqual(
            set(self.pc.extensions.all()), {self.world, self.epoch, self.magic}
        )

    def test_changed_epoch_alone_leaves_the_currency(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.settings_url(), self.game_data(epoch_extension=self.new_epoch.pk)
        )

        self.assertContains(response, 'name="changed" value="rules"')
        self.assertNotContains(
            response, gettext("Money is converted into the new currency.")
        )
        self.client.post(
            self.apply_url(), {"apply_to_characters": "on", "changed": ["rules"]}
        )

        self.pc.refresh_from_db()
        self.assertIn(self.new_epoch, self.pc.extensions.all())
        self.assertEqual(self.pc.currency_map, self.coins)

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

                self.assertEqual('id="tab-settings"' in page.text, allowed)
                self.assertEqual(fragment in page.text, allowed)
                self.assertEqual(response.status_code, 200 if allowed else 403)

    def test_confirm_step_opt_out_leaves_player_characters_alone(self):
        self.campaign.epoch_extension = self.new_epoch
        self.campaign.save()
        self.client.force_login(self.game_master)

        response = self.client.post(self.apply_url(), {})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(self.pc.extensions.all()), {self.world, self.epoch})

    def test_stranger_cannot_apply_settings(self):
        self.campaign.epoch_extension = self.new_epoch
        self.campaign.save()
        self.client.force_login(self.player)

        response = self.client.post(self.apply_url(), {"apply_to_characters": "on"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(set(self.pc.extensions.all()), {self.world, self.epoch})

    def test_stranger_cannot_change_game_settings(self):
        self.client.force_login(self.player)

        response = self.client.post(
            self.settings_url(), self.game_data(epoch_extension=self.new_epoch.pk)
        )

        self.assertEqual(response.status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.epoch)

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
        self.assertEqual(Character.objects.npcs_of(clone).get().name, self.npc.name)

    def test_stranger_cannot_clone(self):
        self.client.force_login(self.player)

        response = self.client.post(
            reverse("campaigns:clone", args=[self.campaign.slug])
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Campaign.objects.filter(cloned_from=self.campaign).exists())


class CampaignActionBarTests(TestCase):
    """Roll dice, dice log and invite are direct toolbar buttons per role."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User
        from django.core.files.uploadedfile import SimpleUploadedFile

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
            # The page header needs a backdrop; the test extensions have no image.
            backdrop_image=SimpleUploadedFile(
                "backdrop.gif",
                b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
                b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
                b"\x00\x02\x02D\x01\x00;",
                content_type="image/gif",
            ),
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
        cls.roll_url = reverse(
            "campaigns:xhr_sidebar",
            kwargs={"pk": cls.campaign.pk, "sidebar_template": "roll"},
        )
        cls.invite_path = reverse(
            "campaigns:detail",
            kwargs={"slug": cls.campaign.slug, "hash": cls.campaign.campaign_hash},
        )
        cls.dice_log_url = reverse(
            "campaigns:xhr_dice_log", kwargs={"pk": cls.campaign.pk}
        )

    def detail(self, user=None):
        if user:
            self.client.force_login(user)
        return self.client.get(self.campaign.get_absolute_url())

    def test_game_master_sees_roll_dice_log_and_invite_buttons(self):
        response = self.detail(self.game_master)

        self.assertContains(response, f'data-sidebar-right-url="{self.roll_url}"')
        self.assertContains(response, f'hx-get="{self.dice_log_url}"')
        self.assertContains(response, self.invite_path)
        self.assertContains(response, 'id="dice-log"')
        self.assertNotContains(response, "dropdown-item campaign-link")

    def test_player_sees_only_dice_log_button(self):
        response = self.detail(self.player)

        self.assertNotContains(response, self.roll_url)
        self.assertContains(response, f'hx-get="{self.dice_log_url}"')
        self.assertNotContains(response, self.invite_path)

    def test_anonymous_sees_no_campaign_actions(self):
        response = self.detail()

        self.assertNotContains(response, self.roll_url)
        self.assertNotContains(response, self.dice_log_url)
        self.assertNotContains(response, 'id="dice-log"')
        self.assertNotContains(response, self.invite_path)

    def test_anonymous_sees_dice_log_of_public_campaign(self):
        self.campaign.may_appear_on_start_page = True
        self.campaign.save()

        response = self.detail()

        self.assertContains(response, f'hx-get="{self.dice_log_url}"')
        self.assertNotContains(response, self.roll_url)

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

    def test_dice_log_of_unknown_campaign_is_not_found(self):
        response = self.client.get(
            reverse("campaigns:xhr_dice_log", kwargs={"pk": 999999})
        )

        self.assertEqual(response.status_code, 404)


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

    def test_character_stats_count_dice_crits_and_exploding_dice(self):
        from apps.campaigns.statistics import character_stats

        stats = {s.character: s for s in character_stats(self.campaign)}

        lucky = stats[self.lucky]
        self.assertEqual((lucky.rolls, lucky.dice, lucky.successes), (3, 6, 6))
        self.assertEqual(lucky.success_percent, 100)
        self.assertEqual(lucky.crits, 1)
        self.assertEqual(lucky.exploded, 5)
        self.assertEqual(stats[self.unlucky].success_percent, 17)
        self.assertTrue(stats[self.lucky].is_player)
        self.assertFalse(stats[self.npc].is_player)
        self.assertEqual(stats[None].rolls, 1)

    def test_luck_needs_player_characters_with_enough_rolls(self):
        from apps.campaigns.statistics import character_stats, luck

        luckiest, unluckiest = luck(character_stats(self.campaign))

        self.assertEqual(luckiest.character, self.lucky)
        self.assertEqual(unluckiest.character, self.unlucky)

    def test_luck_names_no_unluckiest_with_a_single_candidate(self):
        from apps.campaigns.statistics import character_stats, luck

        stats = [
            s for s in character_stats(self.campaign) if s.character != self.unlucky
        ]

        self.assertEqual(luck(stats), (stats[0], None))

    def test_rolls_per_day_counts_play_days_oldest_first(self):
        from apps.campaigns.statistics import rolls_per_day

        days = rolls_per_day(self.campaign)

        self.assertEqual(
            [(d["day"], d["count"], d["height"]) for d in days],
            [(self.day_one, 4, 57), (self.day_two, 7, 100)],
        )

    def test_records_list_best_and_worst(self):
        from apps.campaigns.statistics import roll_records

        sums = roll_records(self.campaign.roll_set.all(), "total_sum")
        fails = roll_records(
            self.campaign.roll_set.all(), "fails_count", lower_is_better=True
        )

        self.assertEqual(sums["best"][0].total_sum, 24)
        self.assertEqual(sums["worst"][0].header, "Fumble")
        self.assertEqual(fails["best"][0].fails_count, 0)
        self.assertEqual(fails["worst"][0].fails_count, 2)

    def test_records_skip_rolls_without_dice_and_never_repeat_a_roll(self):
        from apps.campaigns.models import Roll
        from apps.campaigns.statistics import roll_records

        for _ in range(3):
            Roll.objects.create(
                campaign=self.campaign,
                character=self.lucky,
                header="Empty",
                results_csv="",
            )

        sums = roll_records(self.campaign.roll_set.all(), "total_sum", count=6)
        records = sums["best"] + sums["worst"]

        self.assertNotIn("Empty", [roll.header for roll in records])
        self.assertEqual(len({roll.pk for roll in records}), len(records))

    def test_day_labels_carry_the_year_across_years(self):
        from datetime import date

        from apps.campaigns.statistics import day_label_format

        same_year = [{"day": date(2026, 1, 3)}, {"day": date(2026, 4, 8)}]
        two_years = [{"day": date(2025, 12, 22)}, {"day": date(2026, 4, 8)}]

        self.assertEqual(day_label_format(same_year), "j M")
        self.assertEqual(day_label_format(two_years), "j M Y")

    def test_fragment_shows_luck_chart_and_records_to_members(self):
        for user in (self.game_master, self.player):
            with self.subTest(user=user.username):
                self.client.force_login(user)

                response = self.client.get(self.url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["luckiest"].character, self.lucky)
                self.assertContains(response, 'class="campaign-stats-bars"')
                self.assertContains(response, "--bar-height: 100%")
                self.assertContains(response, "Fumble")

    def test_fragment_is_refused_to_outsiders_of_a_private_campaign(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_fragment_is_open_for_a_public_campaign(self):
        self.campaign.may_appear_on_start_page = True
        self.campaign.save()

        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_fragment_without_rolls_says_so(self):
        self.campaign.roll_set.all().delete()
        self.client.force_login(self.game_master)

        response = self.client.get(self.url)

        self.assertContains(response, 'class="campaign-stats-empty"')
        self.assertNotContains(response, "campaign-stats-bars")

    def test_statistics_tab_is_hidden_from_outsiders(self):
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

        response = self.client.get(self.campaign.get_absolute_url())
        self.assertNotContains(response, 'id="tab-statistics"')
        self.assertNotContains(response, self.url)

        self.client.force_login(self.player)
        response = self.client.get(self.campaign.get_absolute_url())
        self.assertContains(response, 'id="tab-statistics"')
        self.assertContains(response, self.url)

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

    def test_live_rolls_of_a_public_campaign_reach_everyone(self):
        self.campaign.may_appear_on_start_page = True
        self.campaign.save()
        consumer = self.socket(None, self.campaign.ws_room_name)

        consumer.dice_roll({"type": "dice_roll", "message": {}})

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
            Foe.objects.create(name_de=name, type=self.types["foe"], **common, **owner)

    def fragment_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self._last = [q["sql"] for q in queries.captured_queries]
        return len(queries)

    def test_queries_do_not_grow_per_card(self):
        self.client.force_login(self.game_master)
        self.brew(1)
        one = self.fragment_queries()
        self.brew(2)
        three = self.fragment_queries()

        # 16 more cards; only the shared modifier and protection widgets of
        # armor, templates and quirks still query per card.
        self.assertLessEqual(three - one, 10)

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
        self.assertNotContains(response, "campaign-homebrew-empty")

    def test_only_filled_sections_are_shown(self):
        from apps.armory.models import Weapon

        Weapon.objects.create(
            name_de="Brew blade",
            type=self.types["weapon"],
            weight=1,
            price=1,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        self.client.force_login(self.player)

        response = self.client.get(self.url)

        self.assertContains(response, 'id="homebrew-weapon"')
        self.assertNotContains(response, 'id="homebrew-item"')
        self.assertContains(response, "Brew blade")

    def test_player_sees_homebrew_without_create_controls(self):
        self.brew(1)
        self.client.force_login(self.player)

        response = self.client.get(self.url)

        self.assertContains(response, 'id="homebrew-foe"')
        self.assertNotContains(response, "campaign-homebrew-add")
        self.assertNotContains(response, "xhr_character_objects")
        self.assertNotContains(response, "campaign_pk=")

    def test_empty_state_offers_creating_only_to_the_game_master(self):
        self.client.force_login(self.game_master)
        response = self.client.get(self.url)
        self.assertContains(response, 'class="campaign-homebrew-empty"')
        self.assertContains(response, "campaign_pk=")

        self.client.force_login(self.player)
        response = self.client.get(self.url)
        self.assertContains(response, 'class="campaign-homebrew-empty"')
        self.assertNotContains(response, "campaign_pk=")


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

    def test_new_campaigns_are_world_viewable(self):
        self.assertEqual(self.campaign.visibility, Campaign.Visibility.PUBLIC)

    def test_world_viewable_campaign_page_is_open_to_everyone(self):
        self.assertEqual(
            self.status_by_user(self.campaign.get_absolute_url()),
            {"anonymous": 200, "stranger": 200, "player": 200, "gm": 200},
        )

    def test_participants_only_campaign_page_is_closed_to_others(self):
        self.campaign.visibility = Campaign.Visibility.PARTICIPANTS
        self.campaign.save()

        self.assertEqual(
            self.status_by_user(self.campaign.get_absolute_url()),
            {"anonymous": 403, "stranger": 403, "player": 200, "gm": 200},
        )

    def test_invite_link_opens_a_participants_only_campaign(self):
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

    def test_may_view(self):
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
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def invite_url(self, campaign=None):
        campaign = campaign or self.campaign
        return "http://testserver" + reverse(
            "campaigns:detail",
            kwargs={"slug": campaign.slug, "hash": campaign.campaign_hash},
        )

    def test_new_campaign_shows_headings_invite_and_checklist_to_the_gm(self):
        response = self.dramaturgy(self.gm)

        self.assertContains(response, "getting-started-steps")
        self.assertContains(response, "0 of 5 done")
        for kind in ("pc", "npc", "location", "handout"):
            self.assertContains(response, f'id="register-{kind}"')
        self.assertNotContains(response, 'id="register-foe"')
        self.assertContains(response, "No player has joined yet.")
        # Register and checklist both copy the invite link.
        self.assertContains(response, f'href="{self.invite_url()}"', count=2)

    def getting_started(self):
        self.client.force_login(self.gm)
        return self.client.get(
            reverse("campaigns:xhr_getting_started", kwargs={"pk": self.campaign.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_while_the_kickoff_wizard_shows_the_checklist_points_to_it(self):
        from apps.campaigns.getting_started import GettingStarted

        # The holding element alone still leaves the plot to the wizard.
        holding = self.plot.get_or_create_holding_element()
        wizard = f'href="#plot-kickoff-{self.plot.pk}"'

        checklist = self.getting_started()
        page = self.dramaturgy(self.gm)

        self.assertTrue(GettingStarted(self.campaign).needs_kickoff)
        self.assertTrue(page.context["content"].needs_kickoff)
        # Folded beside the wizard, and no quick chapter that would skip it.
        self.assertContains(checklist, 'class="getting-started is-quiet"')
        self.assertContains(checklist, "Set up your plot")
        self.assertContains(checklist, wizard)
        self.assertNotContains(
            checklist,
            reverse(
                "plots:quick_create_plot_element", kwargs={"plot_pk": self.plot.pk}
            ),
        )
        self.assertContains(page, f'id="plot-kickoff-{self.plot.pk}"')
        # With the holding element as target, the register keeps its add buttons.
        self.assertContains(
            page, reverse("plots:select_plot_npc", kwargs={"pk": holding.pk})
        )
        self.assertNotContains(page, "Add a chapter first, then link it there.")

    def test_without_any_element_the_hints_point_to_the_wizard(self):
        page = self.dramaturgy(self.gm)

        # Three register hints and the checklist's NPC and material steps.
        self.assertContains(page, f'<a href="#plot-kickoff-{self.plot.pk}">', count=3)
        self.assertContains(
            page,
            f'class="getting-started-hint" href="#plot-kickoff-{self.plot.pk}"',
            count=2,
        )
        self.assertNotContains(page, "Add a chapter first, then link it there.")

    def test_after_the_first_chapter_the_checklist_works_as_before(self):
        from apps.campaigns.getting_started import GettingStarted
        from apps.plots.models import PlotElement

        chapter = PlotElement.objects.create(plot=self.plot, name="Arrival")

        checklist = self.getting_started()
        page = self.dramaturgy(self.gm)

        self.assertFalse(GettingStarted(self.campaign).needs_kickoff)
        self.assertFalse(page.context["content"].needs_kickoff)
        self.assertContains(checklist, 'class="getting-started"')
        self.assertNotContains(checklist, "is-quiet")
        self.assertNotContains(checklist, "plot-kickoff")
        self.assertContains(
            checklist, reverse("plots:select_plot_npc", kwargs={"pk": chapter.pk})
        )
        self.assertNotContains(page, 'id="plot-kickoff-')

    def test_master_register_without_elements_asks_for_a_chapter(self):
        from django.contrib.auth.models import User

        master = self.plot.make_master(self.gm)
        self.client.force_login(User.objects.create_user("hint-staff", is_staff=True))

        response = self.client.get(
            reverse("plots:xhr_master_plot_register", kwargs={"plot_pk": master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "Add a chapter first, then link it there.")
        self.assertNotContains(response, "plot-kickoff")

    def test_register_adds_link_to_the_holding_element_before_the_first_chapter(self):
        from apps.plots.models import PlotElement

        chapter = PlotElement.objects.create(plot=self.plot, name="Arrival")
        response = self.dramaturgy(self.gm)
        self.assertEqual(response.context["content"].add_target, chapter)
        self.assertContains(
            response,
            reverse("plots:create_location", kwargs={"plot_element_pk": chapter.pk}),
        )

        holding = self.plot.get_or_create_holding_element()
        response = self.dramaturgy(self.gm)
        for name, kwarg in (
            ("plots:select_plot_npc", "pk"),
            ("plots:create_location", "plot_element_pk"),
            ("plots:create_handout", "plot_element_pk"),
        ):
            self.assertContains(response, reverse(name, kwargs={kwarg: holding.pk}))
        self.assertEqual(response.context["content"].add_target, holding)

    def test_players_see_no_checklist_no_actions_and_no_empty_groups(self):
        self.character("Hero", self.player, campaign=self.campaign)

        response = self.dramaturgy(self.player)

        self.assertContains(response, 'id="register-pc"')
        self.assertContains(response, "Hero")
        self.assertNotContains(response, "getting-started")
        self.assertNotContains(response, "dramaturgy-register-action")
        self.assertNotContains(response, 'id="register-npc"')
        self.assertNotContains(response, self.invite_url())

    def test_player_preview_hides_checklist_and_actions(self):
        self.client.force_login(self.gm)

        response = self.client.get(
            reverse(
                "plots:xhr_campaign_plot_view",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
            ),
            {"as_player": 1},
        )

        self.assertNotContains(response, "getting-started")
        self.assertNotContains(response, "dramaturgy-register-action")

    def test_steps_tick_off_and_the_checklist_disappears(self):
        from apps.campaigns.getting_started import GettingStarted
        from apps.plots.models import Handout, PlotElement

        def done():
            return {
                step.key for step in GettingStarted(self.campaign).steps if step.done
            }

        # The holding element alone is no chapter.
        holding = self.plot.get_or_create_holding_element()
        self.assertEqual(done(), set())
        self.character("Hero", self.player, campaign=self.campaign)
        chapter = PlotElement.objects.create(plot=self.plot, name="Arrival")
        holding.npc.add(self.character("Innkeeper", self.gm, plot=self.plot))
        self.assertEqual(done(), {"invite", "chapter", "npc"})
        chapter.handouts.add(Handout.objects.create(name="Letter", description=""))
        self.assertEqual(done(), {"invite", "chapter", "npc", "material"})
        self.assertTrue(GettingStarted(self.campaign).is_shown)

        self.campaign.table_set.create(name="Table")

        self.assertFalse(GettingStarted(self.campaign).is_shown)
        response = self.dramaturgy(self.gm)
        self.assertContains(response, "getting-started-wrap")
        self.assertNotContains(response, "getting-started-steps")

    def test_checklist_refreshes_with_the_register(self):
        self.client.force_login(self.gm)
        url = reverse("campaigns:xhr_getting_started", kwargs={"pk": self.campaign.pk})

        response = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "refresh-plot-register from:document")
        self.assertContains(response, "0 of 5 done")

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

    def test_campaign_without_plot_shows_checklist_and_players_only(self):
        campaign = Campaign.objects.create(
            name="No plot yet",
            created_by=self.gm,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )

        response = self.dramaturgy(self.gm, campaign)

        self.assertContains(response, 'class="getting-started"')
        self.assertContains(response, 'href="#dramaturgy-chooser-title"')
        self.assertContains(response, f'href="{self.invite_url(campaign)}"', count=2)
        self.assertContains(response, 'id="register-pc"')
        self.assertNotContains(response, 'id="register-npc"')
        self.assertContains(response, 'id="dramaturgy-chooser-title"')

    def test_master_plot_register_has_add_buttons_but_no_players(self):
        from django.contrib.auth.models import User

        from apps.plots.models import PlotElement

        PlotElement.objects.create(plot=self.plot, name="Arrival")
        master = self.plot.make_master(self.gm)
        staff = User.objects.create_user("start-staff", is_staff=True)
        self.client.force_login(staff)

        response = self.client.get(
            reverse("plots:xhr_master_plot_register", kwargs={"plot_pk": master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, 'id="register-npc"')
        self.assertContains(response, "dramaturgy-register-action")
        self.assertNotContains(response, 'id="register-pc"')
        self.assertNotContains(response, "getting-started")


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
        cls.Plot = Plot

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
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_other_scope_needs_a_confirmation(self):
        response = self.assign(self.antique_master)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"status": "scope_differs"})
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.epoch_extension, self.modern)
        self.assertEqual(self.campaign.plot, self.campaign_plot)

    def test_confirmed_adoption_switches_campaign_plot_and_player_characters(self):
        response = self.assign(self.antique_master, "?scope=switch")

        self.assertEqual(response.status_code, 200)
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

    def test_npcs_keep_their_rules(self):
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.world,
            epoch_extension=self.modern,
            currency_map=self.currency,
        )
        npc = Character.objects.create(
            name="Hermit",
            created_by=self.gm,
            campaign=None,
            plot=self.Plot.objects.create(
                name="Other plot",
                player_abstract="",
                gm_description="",
                epoch_extension=self.modern,
                world_extension=self.world,
                created_by=self.gm,
                campaign=other,
            ),
            pronoun=self.pc.pronoun,
            lineage=self.pc.lineage,
            currency_map=self.currency,
        )
        npc.extensions.set([self.world, self.modern])

        other.adopt_plot_scope(self.antique_master)

        self.assertCountEqual(npc.extensions.all(), [self.world, self.modern])

    def test_same_scope_is_adopted_without_question(self):
        # The campaign's mandatory core extension does not count as a difference.
        self.assertIsNone(self.campaign.plot_scope_change(self.same_master))

        response = self.assign(self.same_master)

        self.assertEqual(response.status_code, 200)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.plot.cloned_from, self.same_master)
        self.assertCountEqual(self.campaign.extensions.all(), [self.magic, self.core])
        self.assertCountEqual(
            self.pc.extensions.all(), [self.world, self.modern, self.magic]
        )

    def test_world_fixed_epoch_and_extensions_stay(self):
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
            HTTP_ACCEPT_LANGUAGE="en",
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
        from apps.table.models import Table

        Table.objects.create(plot=self.antique_master, name="Master table")
        Table.objects.create(campaign=self.campaign, name="Own table")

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


class OwnWorldsMigrationTests(MigratedBackTestCase):
    """campaigns/0042: core worlds are marked, every other campaign gets its world."""

    migrate_to = [
        ("campaigns", "0041_campaign_world"),
        ("worlds", "0041_world_is_core"),
    ]

    def test_campaigns_without_a_core_world_get_their_own(self):
        import importlib

        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.rules.models import Extension
        from apps.worlds.models import World

        migration = importlib.import_module(
            "apps.campaigns.migrations.0042_campaign_own_worlds"
        )
        gm = User.objects.create_user("own-worlds-gm")
        elinnar = User.objects.create_user("own-worlds-elinnar")
        epoch = Extension.objects.create(name_de="E", identifier="ow-epoch", type="e")
        tirakan, generic, froe = (
            Extension.objects.create(name_de=name, identifier=identifier, type="w")
            for name, identifier in (
                ("Tirakan", "tirakan"),
                ("Phase Six", "ow-generic"),
                ("Froe", "ow-froe"),
            )
        )
        core = World.objects.create(
            name_de="Tirakan", brand_name_de="T", slug="ow-tirakan", extension=tirakan
        )
        World.objects.create(
            name_de="Phase Six",
            brand_name_de="P",
            slug="ow-phase-six",
            extension=generic,
            is_default=True,
            is_active=False,
        )
        froe_world = World.objects.create(
            name_de="Froe", brand_name_de="F", slug="ow-froe", extension=froe
        )
        World.objects.create(name_de="Taken", brand_name_de="T", slug="bernstedt")
        currency_map = CurrencyMap.objects.create(name="Coins")

        def campaign(name, world_extension, created_by=gm):
            return Campaign.objects.create(
                name=name,
                created_by=created_by,
                world_extension=world_extension,
                epoch_extension=epoch,
                currency_map=currency_map,
            )

        on_core = campaign("Burg", tirakan)
        on_froe = campaign("Froe game", froe, elinnar)
        own = campaign("Bernstedt", generic)

        migration.own_worlds(self.old_apps, None)

        core.refresh_from_db()
        self.assertTrue(core.is_core)
        worlds = dict(Campaign.objects.values_list("pk", "world"))
        self.assertIsNone(worlds[on_core.pk])
        self.assertEqual(worlds[on_froe.pk], froe_world.pk)
        created = World.objects.get(pk=worlds[own.pk])
        self.assertEqual(
            (created.name, created.slug, created.created_by, created.extension),
            ("Bernstedt", "bernstedt-2", gm, None),
        )
        self.assertFalse(created.is_core)

        migration.no_own_worlds(self.old_apps, None)

        self.assertFalse(Campaign.objects.filter(world__isnull=False).exists())
        self.assertFalse(World.objects.filter(pk=created.pk).exists())
        self.assertTrue(World.objects.filter(pk=froe_world.pk).exists())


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

    def create(self, world_extension, **data):
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": world_extension.pk, "epoch_pk": self.epoch.pk},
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

    def test_a_campaign_without_a_core_world_gets_a_new_one(self):
        campaign = self.create(self.generic)

        world = campaign.world
        self.assertEqual(
            (world.name, world.created_by, world.extension, world.is_core),
            ("Moorlicht", self.gm, None, False),
        )
        self.assertEqual(campaign.world_extension, self.generic)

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

    def test_a_core_world_campaign_has_no_world_of_its_own(self):
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.core_extension.pk, "epoch_pk": self.epoch.pk},
        )
        self.assertNotContains(self.client.get(url), "plays in a world of its own")

        self.assertIsNone(self.create(self.core_extension).world)

    def test_a_world_with_its_own_rules_is_used_as_it_is(self):
        self.assertEqual(self.create(self.rules).world, self.rules_world)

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

        steps = {step.key: step.done for step in GettingStarted(campaign).steps}
        self.assertIs(steps["world"], False)
        WikiPage.objects.create(name_de="Hafen", world=campaign.world)
        steps = {step.key: step.done for step in GettingStarted(campaign).steps}
        self.assertIs(steps["world"], True)
        core = self.create(self.core_extension, name="Burgfest")
        self.assertNotIn("world", [s.key for s in GettingStarted(core).steps])

    def test_a_clone_stays_in_the_world(self):
        campaign = self.create(self.generic)

        self.assertEqual(campaign.clone().world, campaign.world)

    def test_the_game_master_renames_and_describes_their_world(self):
        campaign = self.create(self.generic)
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

    def test_core_worlds_have_no_settings_sidebar(self):
        from django.contrib.auth.models import User

        admin = User.objects.create_superuser("own-world-admin")
        self.client.force_login(admin)
        url = reverse("worlds:xhr_world_settings", kwargs={"slug": self.core.slug})

        self.assertEqual(self.client.get(url).status_code, 403)


class PlotSpineTagTests(SimpleTestCase):
    """The spine's stand-ins for ``{% url %}`` and the avatar tags give the same output."""

    def test_spine_url_matches_reverse(self):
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

    def test_avatars_are_looked_up_once_per_item_and_render(self):
        from django.template import Template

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
