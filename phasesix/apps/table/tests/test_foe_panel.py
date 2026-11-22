import uuid
from html.parser import HTMLParser
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeResistanceOrWeakness,
    FoeType,
    Lineage,
)
from apps.table.models import Table, TableObject
from apps.table.views import health_gauge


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
            strength=5,
            dexterity=3,
            mind=1,
        )
        # The same name in both languages, whichever the request renders.
        cls.foe.resistances.add(
            FoeResistanceOrWeakness.objects.create(name_en="Cold", name_de="Cold")
        )
        cls.foe.weaknesses.add(
            FoeResistanceOrWeakness.objects.create(name_en="Fire", name_de="Fire")
        )
        FoeAction.objects.create(
            foe=cls.foe,
            name_en="Claw",
            name_de="Klaue",
            skill=7,
            effect_en="Rends",
            effect_de="Reißt",
        )
        cls.table = Table.objects.create(campaign=cls.campaign, name="Crypt")
        cls.token = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            name="Gruftghul",
            foe=cls.foe,
            data={"health": {"value": 9, "max": 14}},
        )


class DiceRolls(HTMLParser):
    """The ``data-dice-*`` attributes and the classes of every ``.dice-roll``
    element of a page."""

    def __init__(self, html):
        super().__init__()
        self.rolls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "dice-roll" in (attrs.get("class") or "").split():
            self.rolls.append(
                {
                    k: v
                    for k, v in attrs.items()
                    if k.startswith("data-dice-") or k == "class"
                }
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
        # The table config has the panel's URL template.
        config = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        ).context["config"]
        self.assertEqual(
            config["foe_panel_url"].replace("{id}", str(self.token.pk)),
            reverse("table:foe_panel", kwargs={"pk": self.token.pk}),
        )

    def test_panel_shows_the_tokens_health_and_rolls_on_the_token(self):
        response = self.get_panel(self.gm)
        context = response.context
        self.assertEqual((context["health"], context["max_health"]), (9, 14))
        self.assertEqual(context["gauge"]["level"], "high")
        self.assertEqual(context["gauge"]["notches"], [True] * 9 + [False] * 5)
        self.assertEqual([str(r) for r in context["resistances"]], ["Cold"])
        self.assertEqual([str(w) for w in context["weaknesses"]], ["Fire"])
        self.assertContains(response, "Cold")
        self.assertContains(response, "Fire")

        # Strength, dexterity, mind, initiative and the action all roll for the
        # campaign, with the dice landing on the token.
        rolls = DiceRolls(response.content.decode()).rolls
        self.assertEqual(
            [roll["data-dice-roll"] for roll in rolls],
            ["5d6", "3d6", "1d6", "3d6", "7d6"],
        )
        for roll in rolls:
            with self.subTest(roll=roll["data-dice-header"]):
                self.assertEqual(roll["data-dice-campaign"], str(self.campaign.pk))
                self.assertEqual(roll["data-dice-foe-token"], str(self.token.pk))
                self.assertNotIn("data-dice-character", roll)
                self.assertTrue(roll["data-dice-header"])
                self.assertTrue(roll["data-dice-description"])

    def test_health_gauge_follows_the_token_bar(self):
        cases = [
            # value, maximum, level, filled notches, notches
            (1, 1, "high", 1, 1),
            (0, 12, "out", 0, 12),
            (9, 14, "high", 9, 14),
            (5, 14, "mid", 5, 14),
            (3, 16, "low", 3, 16),
            (40, 40, "high", 25, 25),
            (21, 40, "high", 14, 25),
            (1, 40, "low", 1, 25),
        ]
        for value, maximum, level, filled, count in cases:
            with self.subTest(value=value, maximum=maximum):
                gauge = health_gauge(value, maximum)
                self.assertEqual(gauge["level"], level)
                self.assertEqual(len(gauge["notches"]), count)
                self.assertEqual(sum(gauge["notches"]), filled)
                self.assertEqual(gauge["notches"][:filled], [True] * filled)

    def test_player_outsider_and_anonymous_are_refused(self):
        self.assertEqual(self.get_panel().status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.get_panel(user).status_code, 403)
        # Even as the GM of another campaign.
        other = Campaign.objects.create(
            name="Other",
            created_by=self.outsider,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        self.assertTrue(other.may_edit(self.outsider))
        self.assertEqual(self.get_panel(self.outsider).status_code, 403)

        # Unknown and non-foe tokens are not found.
        character_token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, layer="tokens"
        )
        for pk in (uuid.uuid4(), character_token.pk):
            with self.subTest(pk=pk):
                self.assertEqual(self.get_panel(self.gm, pk=pk).status_code, 404)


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

    def test_a_token_without_health_starts_from_the_foes_health(self):
        self.token.data = {"shape": "round"}
        self.token.save()
        self.assertEqual(self.post("wound", self.gm).json()["health"], 13)
        self.token.refresh_from_db()
        self.assertEqual(
            self.token.data, {"shape": "round", "health": {"value": 13, "max": 14}}
        )

    def test_get_and_unknown_modes_or_tokens_are_rejected(self):
        # Players, outsiders and anonymous users are refused.
        self.assertEqual(self.post("wound").status_code, 403)
        for user in (self.player, self.outsider):
            with self.subTest(user=user.username):
                self.assertEqual(self.post("wound", user).status_code, 403)
        self.assertEqual(self.health(), {"value": 9, "max": 14})

        self.client.force_login(self.gm)
        url = reverse("table:foe_health", kwargs={"pk": self.token.pk, "mode": "wound"})
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.post("kill", self.gm).status_code, 404)
        self.assertEqual(self.post("wound", self.gm, pk=uuid.uuid4()).status_code, 404)
        self.assertEqual(self.health(), {"value": 9, "max": 14})

    def test_gm_wounds_and_heals_only_the_token_and_broadcasts_it(self):
        from apps.table import protocol

        other = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            foe=self.foe,
            data={"health": {"value": 14, "max": 14}},
        )
        self.client.force_login(self.gm)
        with (
            patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
            CaptureQueriesContext(connection) as queries,
        ):
            response = self.post("wound")
        self.assertEqual(response.json(), {"status": "ok", "health": 8, "max": 14})
        groups = [call.args[0] for call in group_send.call_args_list]
        self.assertEqual(groups, [self.table.gm_group, self.table.players_group])
        message = group_send.call_args_list[0].args[1]
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["health"], {"value": 8, "max": 14})
        # Only the token row is locked: not the table, the campaign or the rules foe,
        # which other requests share.
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertEqual(len(locks), 1)
        self.assertTrue(
            locks[0].endswith('FOR UPDATE OF "table_tableobject"'), locks[0]
        )
        # Two tokens of one foe keep their own health.
        other.refresh_from_db()
        self.assertEqual(other.data["health"], {"value": 14, "max": 14})
        self.assertEqual(self.health(), {"value": 8, "max": 14})

        self.post("heal")
        self.post("heal")
        self.assertEqual(self.health(), {"value": 10, "max": 14})

        # Health stays between zero and the token's maximum; unchanged, it is not
        # broadcast.
        self.set_health(14)
        self.assertEqual(self.post("heal").json()["health"], 14)
        self.set_health(0)
        with (
            patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(self.post("wound").json()["health"], 0)
        group_send.assert_not_called()
