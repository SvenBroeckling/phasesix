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
