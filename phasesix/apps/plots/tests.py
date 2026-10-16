from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import Resolver404, resolve, reverse

from apps.plots.models import Plot, PlotElement
from apps.plots.openai import PlotOpenAIService


class PlotElementVisibilityTests(SimpleTestCase):
    def setUp(self):
        self.element = PlotElement(name="Ambush")
        self.campaign = SimpleNamespace(
            may_edit=lambda user: user == "gm",
            is_player=lambda user: user == "player",
        )

    def test_visibility_fields_default_to_gm_only(self):
        for field_name in (
            "player_summary_visibility",
            "gm_notes_visibility",
            "npc_visibility",
            "handouts_visibility",
            "foes_visibility",
            "locations_visibility",
        ):
            self.assertEqual(PlotElement._meta.get_field(field_name).default, "G")

    def test_visibility_allows_the_configured_audience(self):
        self.element.npc_visibility = "P"

        self.assertTrue(self.element.may_view("gm", self.campaign, "npc_visibility"))
        self.assertTrue(
            self.element.may_view("player", self.campaign, "npc_visibility")
        )
        self.assertFalse(
            self.element.may_view("visitor", self.campaign, "npc_visibility")
        )

    def test_visibility_control_url_resolves(self):
        self.assertEqual(
            reverse(
                "plots:plot_element_visibility",
                kwargs={
                    "pk": 1,
                    "visibility_field": "npc_visibility",
                    "action": "cycle",
                },
            ),
            "/plots/plot_element/1/visibility/npc_visibility/cycle",
        )

    def test_plot_export_version_defaults_to_one(self):
        self.assertEqual(Plot._meta.get_field("export_version").default, 1)

    def test_dedicated_plot_editor_routes_are_unavailable(self):
        with self.assertRaises(Resolver404):
            resolve("/plots/")
        with self.assertRaises(Resolver404):
            resolve("/plots/1/editor")


# Create your tests here.


class CampaignPlotViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("plot-gm")
        cls.player = User.objects.create_user("plot-player")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Plot campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        Character.objects.create(
            name="Player character",
            slug="plot-player-character",
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        root = PlotElement.objects.create(plot=cls.plot, name="Act one")
        child = PlotElement.objects.create(plot=cls.plot, parent=root, name="Scene")
        PlotElement.objects.create(
            plot=cls.plot,
            parent=child,
            name="Hidden clue",
            player_summary="Only players know",
            player_summary_visibility="P",
        )
        PlotElement.objects.create(
            plot=cls.plot, parent=child, name="GM secret", gm_notes="Secret"
        )

    def plot_view(self, user):
        self.client.force_login(user)
        return self.client.get(
            reverse(
                "plots:xhr_campaign_plot_view",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
            )
        )

    def test_player_sees_nested_elements_visible_to_players(self):
        response = self.plot_view(self.player)

        self.assertContains(response, "Hidden clue")
        self.assertContains(response, "Only players know")
        self.assertNotContains(response, "GM secret")

    def test_game_master_sees_every_nested_element(self):
        response = self.plot_view(self.game_master)

        self.assertContains(response, "Hidden clue")
        self.assertContains(response, "GM secret")

    def test_plot_preview_shows_nested_elements(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:xhr_plot_preview",
                kwargs={"pk": self.campaign.pk, "plot_pk": self.plot.pk},
            )
        )

        self.assertContains(response, "GM secret")


class PlotNpcCampaignTests(TestCase):
    """NPCs of a campaign plot belong to the campaign and its game master manages them."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("npc-gm", is_staff=True)
        cls.other_staff = User.objects.create_user("npc-staff", is_staff=True)
        cls.author = User.objects.create_user("npc-author", is_staff=True)
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="NPC campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        plot_fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": epoch,
            "world_extension": world,
        }
        cls.plot = Plot.objects.create(
            name="Campaign plot",
            created_by=cls.author,
            campaign=cls.campaign,
            **plot_fields,
        )
        cls.template = Plot.objects.create(
            name="Template", created_by=cls.author, **plot_fields
        )
        cls.element = PlotElement.objects.create(plot=cls.plot, name="Scene")
        cls.template_element = PlotElement.objects.create(
            plot=cls.template, name="Template scene"
        )
        cls.character_fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Human"),
            "currency_map": currency,
        }
        cls.Character = Character

    def character(self, name, created_by, **fields):
        return self.Character.objects.create(
            name=name, created_by=created_by, **self.character_fields, **fields
        )

    def post(self, user, url_name, **kwargs):
        self.client.force_login(user)
        return self.client.post(reverse(url_name, kwargs=kwargs))

    def test_cloned_npc_belongs_to_the_campaign(self):
        own = self.character("Own hero", self.game_master)

        response = self.post(
            self.game_master,
            "plots:add_plot_npc",
            pk=self.element.pk,
            character_pk=own.pk,
        )

        self.assertEqual(response.status_code, 200)
        clone = self.element.npc.get()
        self.assertNotEqual(clone.pk, own.pk)
        self.assertEqual(clone.npc_campaign, self.campaign)
        self.assertIn(clone, self.campaign.npc_set.all())

    def test_cloning_into_a_foreign_campaign_plot_is_denied(self):
        own = self.character("Own hero", self.other_staff)

        response = self.post(
            self.other_staff,
            "plots:add_plot_npc",
            pk=self.element.pk,
            character_pk=own.pk,
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.element.npc.exists())

    def test_cloning_into_a_template_keeps_the_npc_campaign_free(self):
        own = self.character("Own hero", self.author)

        self.post(
            self.author,
            "plots:add_plot_npc",
            pk=self.template_element.pk,
            character_pk=own.pk,
        )

        self.assertIsNone(self.template_element.npc.get().npc_campaign)

    def test_game_master_assigns_a_plot_npc_of_another_author(self):
        npc = self.character("Template npc", self.author, plot=self.plot)
        other = PlotElement.objects.create(plot=self.plot, name="Other scene")

        response = self.post(
            self.game_master, "plots:assign_plot_npc", pk=other.pk, character_pk=npc.pk
        )

        self.assertEqual(response.status_code, 200)
        npc.refresh_from_db()
        self.assertIn(npc, other.npc.all())
        self.assertEqual(npc.npc_campaign, self.campaign)

    def test_assigning_in_a_foreign_campaign_plot_is_denied(self):
        npc = self.character("Template npc", self.other_staff, plot=self.plot)

        response = self.post(
            self.other_staff,
            "plots:assign_plot_npc",
            pk=self.element.pk,
            character_pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.element.npc.exists())

    def test_game_master_removes_a_plot_npc_of_another_author(self):
        npc = self.character(
            "Template npc", self.author, plot=self.plot, npc_campaign=self.campaign
        )
        self.element.npc.add(npc)

        response = self.post(
            self.game_master,
            "plots:delete_plot_npc",
            plot_element_pk=self.element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.element.npc.exists())

    def test_removing_from_a_foreign_campaign_plot_is_denied(self):
        npc = self.character(
            "Template npc", self.other_staff, plot=self.plot, npc_campaign=self.campaign
        )
        self.element.npc.add(npc)

        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.element.npc.filter(pk=npc.pk).exists())

    def test_removing_from_a_template_still_needs_the_npc_author(self):
        npc = self.character("Template npc", self.author, plot=self.template)
        self.template_element.npc.add(npc)

        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.template_element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)

    def test_only_the_game_master_opens_the_npc_editor(self):
        npc = self.character(
            "Template npc", self.author, plot=self.plot, npc_campaign=self.campaign
        )
        self.element.npc.add(npc)
        url = reverse(
            "plots:update_plot_npc",
            kwargs={"plot_element_pk": self.element.pk, "pk": npc.pk},
        )

        self.client.force_login(self.other_staff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.game_master)
        self.assertEqual(self.client.get(url).status_code, 200)


@override_settings(OPENAI_API_KEY="test-key")
class PlotOpenAIServiceTests(SimpleTestCase):
    def test_json_requests_use_the_responses_api_text_format(self):
        service = PlotOpenAIService(plot=None)

        with patch("phasesix.ai.OpenAI") as openai:
            openai.return_value.responses.create.return_value = SimpleNamespace(
                output_text='{"elements": []}'
            )
            data = service._openai_json("Return JSON")

        create = openai.return_value.responses.create
        self.assertEqual(create.call_count, 1)
        self.assertEqual(
            create.call_args.kwargs["text"], {"format": {"type": "json_object"}}
        )
        self.assertEqual(create.call_args.kwargs["model"], settings.OPENAI_PLOT_MODEL)
        self.assertEqual(data, {"elements": []})
