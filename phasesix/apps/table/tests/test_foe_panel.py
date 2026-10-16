from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.rules.models import Extension, Foe, FoeAction, FoeType, Lineage
from apps.table import importmap
from apps.table.models import Table, TableObject


class FoePanelFixtures(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("gm")
        cls.player = User.objects.create_user("player")
        cls.outsider = User.objects.create_user("outsider")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Sunken Crypt",
            created_by=cls.gm,
            world_extension=Extension.objects.create(
                name_de="World", identifier="world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="epoch", type="e"
            ),
            currency_map=currency,
        )
        Character.objects.create(
            name="Wren",
            created_by=cls.player,
            campaign=cls.campaign,
            lineage=Lineage.objects.create(name_de="Mensch"),
            pronoun=Pronoun.objects.create(
                nominative_de="sie",
                dative_de="ihr",
                possessive_de="ihr",
                copula_verb_de="ist",
            ),
            currency_map=currency,
        )
        cls.foe = Foe.objects.create(
            name_en="Crypt Ghoul",
            name_de="Gruftghul",
            type=FoeType.objects.create(name_en="Undead"),
            health=14,
            dexterity=3,
        )
        FoeAction.objects.create(
            foe=cls.foe, name_en="Claw", name_de="Klaue", skill=7, effect_en="Rends"
        )
        cls.campaign_foe = cls.campaign.campaignfoe_set.create(foe=cls.foe, health=9)
        cls.table = Table.objects.create(campaign=cls.campaign, name="Crypt")


class FoePanelTest(FoePanelFixtures):
    """The GM's foe panel in the table's fly-in."""

    def get_panel(self, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.get(
            reverse("table:foe_panel", kwargs={"pk": pk or self.campaign_foe.pk})
        )

    def test_gm_opens_the_panel(self):
        response = self.get_panel(self.gm)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")

    def test_player_outsider_and_anonymous_are_refused(self):
        self.assertEqual(self.get_panel().status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.get_panel(user).status_code, 403)

    def test_unknown_foe_is_not_found(self):
        self.assertEqual(self.get_panel(self.gm, pk=999999).status_code, 404)

    def test_embed_script_is_cache_busted(self):
        url = importmap.asset_url("table/js/panel_embed.js")
        self.assertIn("?v=", url)
        self.assertContains(self.get_panel(self.gm), f'src="{url}"')

    def test_rolls_are_anchored_to_the_campaign_foe(self):
        html = self.get_panel(self.gm).content.decode()
        # Initiative (3d6 from dexterity) and the Claw action (7d6).
        self.assertIn('data-dice-roll="3d6"', html)
        self.assertIn('data-dice-roll="7d6"', html)
        self.assertEqual(
            html.count(f'data-dice-campaign-foe="{self.campaign_foe.pk}"'), 2
        )
        self.assertEqual(html.count(f'data-dice-campaign="{self.campaign.pk}"'), 2)

    def test_page_is_embedded_on_the_campaign_socket(self):
        html = self.get_panel(self.gm).content.decode()
        self.assertIn('data-embedded="table"', html)
        self.assertNotIn('class="navbar', html)
        self.assertIn(
            f"ws://testserver/ws/campaign/{self.campaign.ws_room_name}/", html
        )
        self.assertIn(
            reverse(
                "campaigns:xhr_foe_health",
                kwargs={"pk": self.campaign_foe.pk, "mode": "wound"},
            ),
            html,
        )
        self.assertIn('data-foe-health="9"', html)

    def test_sections_start_collapsed(self):
        html = self.get_panel(self.gm).content.decode()

        self.assertEqual(html.count("<details"), 3)
        self.assertNotIn("<details open", html)
        self.assertEqual(html.count("<summary"), 3)

    def test_table_config_has_the_panel_url_template(self):
        self.client.force_login(self.gm)
        config = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        ).context["config"]
        self.assertEqual(
            config["foe_panel_url"].replace("{id}", str(self.campaign_foe.pk)),
            reverse("table:foe_panel", kwargs={"pk": self.campaign_foe.pk}),
        )


class FoeHealthTest(FoePanelFixtures):
    """``campaigns:xhr_foe_health``: GM only, clamped, and the tokens follow."""

    def post(self, mode, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(
            reverse(
                "campaigns:xhr_foe_health",
                kwargs={"pk": pk or self.campaign_foe.pk, "mode": mode},
            )
        )

    def health(self):
        self.campaign_foe.refresh_from_db()
        return self.campaign_foe.health

    def test_gm_wounds_and_heals(self):
        response = self.post("wound", self.gm)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "health": 8, "max": 14})
        self.assertEqual(self.health(), 8)
        self.post("heal", self.gm)
        self.post("heal", self.gm)
        self.assertEqual(self.health(), 10)

    def test_health_stays_between_zero_and_the_foes_health(self):
        self.campaign_foe.health = 0
        self.campaign_foe.save()
        self.assertEqual(self.post("wound", self.gm).json()["health"], 0)
        self.campaign_foe.health = 14
        self.campaign_foe.save()
        self.assertEqual(self.post("heal", self.gm).json()["health"], 14)

    def test_player_outsider_and_anonymous_are_refused(self):
        self.assertEqual(self.post("wound").status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.post("wound", user).status_code, 403)
        self.assertEqual(self.health(), 9)

    def test_get_and_unknown_modes_or_foes_are_rejected(self):
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:xhr_foe_health",
            kwargs={"pk": self.campaign_foe.pk, "mode": "wound"},
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.post("kill", self.gm).status_code, 404)
        self.assertEqual(self.post("wound", self.gm, pk=999999).status_code, 404)
        self.assertEqual(self.health(), 9)

    @skipUnless(
        connection.features.has_select_for_update_of, "needs SELECT … FOR UPDATE OF"
    )
    def test_only_the_campaign_foe_row_is_locked(self):
        # Not the campaign or the rules foe, which other requests share.
        self.client.force_login(self.gm)
        with CaptureQueriesContext(connection) as queries:
            self.post("wound")
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertEqual(len(locks), 1)
        self.assertTrue(
            locks[0].endswith('FOR UPDATE OF "campaigns_campaignfoe"'), locks[0]
        )

    def test_the_foes_token_follows(self):
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            campaign_foe=self.campaign_foe,
            data={"health": {"value": 9, "max": 14}},
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.post("wound", self.gm)
        token.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 8, "max": 14})


class AddFoeToCampaignTest(FoePanelFixtures):
    def test_a_new_campaign_foe_starts_at_the_foes_health(self):
        self.client.force_login(self.gm)
        self.client.post(
            reverse(
                "campaigns:xhr_add_foe",
                kwargs={"pk": self.campaign.pk, "foe_pk": self.foe.pk},
            )
        )
        self.assertEqual(
            self.campaign.campaignfoe_set.order_by("-pk").first().health, 14
        )
