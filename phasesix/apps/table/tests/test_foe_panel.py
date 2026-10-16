import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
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
        cls.token = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            name="Gruftghul",
            foe=cls.foe,
            data={"health": {"value": 9, "max": 14}},
        )


class FoePanelTest(FoePanelFixtures):
    """The GM's panel of a foe token in the table's fly-in."""

    def get_panel(self, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.get(
            reverse("table:foe_panel", kwargs={"pk": pk or self.token.pk})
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

    def test_unknown_and_non_foe_tokens_are_not_found(self):
        character_token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, layer="tokens"
        )
        for pk in (uuid.uuid4(), character_token.pk):
            with self.subTest(pk=pk):
                self.assertEqual(self.get_panel(self.gm, pk=pk).status_code, 404)

    def test_gm_of_another_campaign_is_refused(self):
        other = Campaign.objects.create(
            name="Other",
            created_by=self.outsider,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        self.assertTrue(other.may_edit(self.outsider))
        self.assertEqual(self.get_panel(self.outsider).status_code, 403)

    def test_embed_script_is_cache_busted(self):
        url = importmap.asset_url("table/js/panel_embed.js")
        self.assertIn("?v=", url)
        self.assertContains(self.get_panel(self.gm), f'src="{url}"')

    def test_rolls_are_anchored_to_the_token(self):
        html = self.get_panel(self.gm).content.decode()
        # Initiative (3d6 from dexterity) and the Claw action (7d6).
        self.assertIn('data-dice-roll="3d6"', html)
        self.assertIn('data-dice-roll="7d6"', html)
        self.assertEqual(html.count(f'data-dice-campaign-foe="{self.token.pk}"'), 2)
        self.assertEqual(html.count(f'data-dice-campaign="{self.campaign.pk}"'), 2)

    def test_page_is_embedded_on_the_campaign_socket(self):
        html = self.get_panel(self.gm).content.decode()
        self.assertIn('data-embedded="table"', html)
        self.assertNotIn('class="navbar', html)
        self.assertIn(
            f"ws://testserver/ws/campaign/{self.campaign.ws_room_name}/", html
        )
        self.assertIn(
            reverse("table:foe_health", kwargs={"pk": self.token.pk, "mode": "wound"}),
            html,
        )
        self.assertIn('data-foe-health="9"', html)
        self.assertIn("9 / 14", html)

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
            config["foe_panel_url"].replace("{id}", str(self.token.pk)),
            reverse("table:foe_panel", kwargs={"pk": self.token.pk}),
        )


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class TokenHealthTest(FoePanelFixtures):
    """``table:foe_health``: GM only, clamped, on the token's own health."""

    def post(self, mode, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(
            reverse(
                "table:foe_health", kwargs={"pk": pk or self.token.pk, "mode": mode}
            )
        )

    def health(self):
        self.token.refresh_from_db()
        return self.token.data["health"]

    def set_health(self, value, maximum=14):
        self.token.data = {
            **self.token.data,
            "health": {"value": value, "max": maximum},
        }
        self.token.save()

    def test_gm_wounds_and_heals(self):
        response = self.post("wound", self.gm)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "health": 8, "max": 14})
        self.assertEqual(self.health(), {"value": 8, "max": 14})
        self.post("heal", self.gm)
        self.post("heal", self.gm)
        self.assertEqual(self.health(), {"value": 10, "max": 14})

    def test_health_stays_between_zero_and_the_tokens_maximum(self):
        self.set_health(0)
        self.assertEqual(self.post("wound", self.gm).json()["health"], 0)
        self.set_health(14)
        self.assertEqual(self.post("heal", self.gm).json()["health"], 14)

    def test_a_token_without_health_starts_from_the_foes_health(self):
        self.token.data = {"shape": "round"}
        self.token.save()
        self.assertEqual(self.post("wound", self.gm).json()["health"], 13)
        self.token.refresh_from_db()
        self.assertEqual(
            self.token.data, {"shape": "round", "health": {"value": 13, "max": 14}}
        )

    def test_two_tokens_of_one_foe_keep_their_own_health(self):
        other = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            foe=self.foe,
            data={"health": {"value": 14, "max": 14}},
        )
        self.post("wound", self.gm)
        other.refresh_from_db()
        self.assertEqual(other.data["health"], {"value": 14, "max": 14})
        self.assertEqual(self.health(), {"value": 8, "max": 14})

    def test_player_outsider_and_anonymous_are_refused(self):
        self.assertEqual(self.post("wound").status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.post("wound", user).status_code, 403)
        self.assertEqual(self.health(), {"value": 9, "max": 14})

    def test_get_and_unknown_modes_or_tokens_are_rejected(self):
        self.client.force_login(self.gm)
        url = reverse("table:foe_health", kwargs={"pk": self.token.pk, "mode": "wound"})
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.post("kill", self.gm).status_code, 404)
        self.assertEqual(self.post("wound", self.gm, pk=uuid.uuid4()).status_code, 404)
        self.assertEqual(self.health(), {"value": 9, "max": 14})

    @skipUnless(
        connection.features.has_select_for_update_of, "needs SELECT … FOR UPDATE OF"
    )
    def test_only_the_token_row_is_locked(self):
        # Not the table, the campaign or the rules foe, which other requests share.
        self.client.force_login(self.gm)
        with CaptureQueriesContext(connection) as queries:
            self.post("wound")
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertEqual(len(locks), 1)
        self.assertTrue(
            locks[0].endswith('FOR UPDATE OF "table_tableobject"'), locks[0]
        )

    def test_the_change_is_broadcast_to_the_table(self):
        from apps.table import protocol

        with patch.object(protocol, "group_send") as group_send:
            with self.captureOnCommitCallbacks(execute=True):
                self.post("wound", self.gm)
        groups = [call.args[0] for call in group_send.call_args_list]
        self.assertEqual(groups, [self.table.gm_group, self.table.players_group])
        message = group_send.call_args_list[0].args[1]
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["health"], {"value": 8, "max": 14})

    def test_an_unchanged_health_is_not_saved_or_broadcast(self):
        from apps.table import protocol

        self.set_health(0)
        with patch.object(protocol, "group_send") as group_send:
            with self.captureOnCommitCallbacks(execute=True):
                self.post("wound", self.gm)
        group_send.assert_not_called()


class CampaignFoeHealthTest(FoePanelFixtures):
    """``campaigns:xhr_foe_health`` (the campaign page): GM only and clamped."""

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

    def test_foe_tokens_on_the_table_keep_their_own_health(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.post("wound", self.gm)
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 9, "max": 14})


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
