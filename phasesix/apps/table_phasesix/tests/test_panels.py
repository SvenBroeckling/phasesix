"""The sheets the table frames (``views.panels``): who opens the character, foe, pet and
vehicle panels, what they show, and what their buttons change and roll."""

import uuid
from unittest import mock

from django.apps import apps
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation
from taflor_server import api
from taflor_server import dice as taflor_dice

from apps.armory.models import ProtectionType
from apps.campaigns.consumers import send_roll
from apps.campaigns.models import Roll
from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeAction, FoeResistanceOrWeakness, Lineage
from apps.table_phasesix.tests.foe_blocks import DiceRolls, FoeBlocks, equip_foe
from apps.table_phasesix.tests.test_host import page_config
from apps.table_phasesix.tests.test_table_rolls import sent_messages
from apps.table_phasesix.tests.token_fixtures import character, create_sources, place
from apps.table_phasesix.tests.utils import TableObject, make_table, make_token
from apps.table_phasesix.views.panels import health_gauge
from apps.vehicles.models import Vehicle

#: Where Taflor sends a table's messages; patched to see what each group got.
GROUP_SEND = "taflor_server.protocol.group_send"
#: Read in tests only: the host itself never reads Taflor's models.
Combatant = apps.get_model("table", "Combatant")


def panel_world(test):
    """``create_sources`` plus a second player in the campaign, a foe token of the Sea
    serpent (9 of 12 health, three attributes and a Claw) and a token of the pet Rex."""
    create_sources(test)
    test.other_player = test.stranger.__class__.objects.create_user("other-player")
    test.other_character = character(
        test, "Other character", test.other_player, campaign=test.campaign
    )
    Foe.objects.filter(pk=test.serpent.pk).update(strength=5, dexterity=3, mind=1)
    Foe.objects.filter(pk=test.ghoul.pk).update(strength=5, dexterity=3, mind=1)
    test.serpent.refresh_from_db()
    test.ghoul.refresh_from_db()
    # The same name in both languages, whichever the request renders.
    test.serpent.resistances.add(
        FoeResistanceOrWeakness.objects.create(name_en="Cold", name_de="Cold")
    )
    test.serpent.weaknesses.add(
        FoeResistanceOrWeakness.objects.create(name_en="Fire", name_de="Fire")
    )
    test.claw = FoeAction.objects.create(
        foe=test.serpent,
        name_en="Claw",
        name_de="Klaue",
        skill=7,
        effect_en="Rends",
        effect_de="Reißt",
    )
    test.bite = FoeAction.objects.create(
        foe=test.ghoul,
        name_en="Bite",
        name_de="Biss",
        skill=4,
        effect_en="Gnaws",
        effect_de="Nagt",
    )
    test.foe_token = place(test.table, test.serpent, test.gm)
    api.update_object(
        test.table,
        test.foe_token.pk,
        {"data": {"health": {"value": 9, "max": 12}}},
    )
    test.pet_token = place(test.table, test.pet, test.gm)


def set_data(token, **values):
    """Write ``values`` into the token's ``data`` as stored, without the core's checks:
    what an old or broken row may hold."""
    token = TableObject.objects.get(pk=token.pk)
    TableObject.objects.filter(pk=token.pk).update(data={**token.data, **values})


def data_of(token):
    return TableObject.objects.get(pk=token.pk).data


class CharacterPanelTests(TestCase):
    """The compact sheet the table frames for a character: its editors and the GM of its
    campaign or master plot only."""

    @classmethod
    def setUpTestData(cls):
        create_sources(cls)
        plot = cls.campaign.get_or_create_plot()
        # An NPC of the campaign's plot that a player wrote, a master NPC the GM wrote.
        cls.ferryman = character(cls, "Ferryman", cls.stranger, plot=plot)
        cls.valet = character(cls, "Valet", cls.gm, plot=cls.master)
        cls.loner = character(cls, "Loner", cls.player)

    def get(self, character, user=None, query=""):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        url = reverse("table:character_panel", kwargs={"pk": character.pk})
        return self.client.get(url + query)

    def test_only_editors_and_the_campaigns_or_plots_gm_open_the_panel(self):
        cases = [
            (self.gm, self.character, 200),
            (self.gm, self.ferryman, 200),
            (self.player, self.character, 200),
            (self.player, self.loner, 200),
            (self.staff, self.valet, 200),
            (self.gm, self.loner, 403),
            (self.player, self.ferryman, 403),
            (self.stranger, self.character, 403),
            (self.staff, self.character, 403),
            (None, self.character, 403),
        ]
        for user, record, status in cases:
            with self.subTest(user=user and user.username, character=record.name):
                response = self.get(record, user)
                self.assertEqual(response.status_code, status)
                if status == 200:
                    self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
                    self.assertTrue(response.context["may_edit"])
                    self.assertFalse(response.context["show_roll_toasts"])
        # The curators desk embeds it with the rolls shown on the page itself.
        response = self.get(self.valet, self.staff, "?toasts=1")
        self.assertTrue(response.context["show_roll_toasts"])
        self.client.force_login(self.gm)
        missing = reverse("table:character_panel", kwargs={"pk": 999999})
        self.assertEqual(self.client.get(missing).status_code, 404)

    def test_a_character_without_owner_is_no_ones_at_the_table(self):
        # On the normal sheet everyone may edit it; at the table only its GM.
        orphan = Character.objects.create(
            name="Orphan",
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
            campaign=self.campaign,
        )
        self.assertEqual(self.get(orphan).status_code, 403)

    def test_every_sheet_of_the_page_config_opens_from_its_token(self):
        car = place(self.table, self.car, self.gm)
        foe = place(self.table, self.serpent, self.gm)
        pet = place(self.table, self.pet, self.gm)
        self.client.force_login(self.gm)
        sheets = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )["host"]["sheets"]
        self.assertEqual(sheets["origins"], [])
        for kind, key in (
            ("character", self.character.pk),
            ("foe", foe.pk),
            ("pet", pet.pk),
            ("vehicle", car.pk),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(sheets[kind].replace("{id}", str(key)))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")


class FoePanelTests(TestCase):
    """The GM's panel of a foe token."""

    @classmethod
    def setUpTestData(cls):
        panel_world(cls)

    def get(self, user=None, pk=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(
            reverse("table:foe_panel", kwargs={"pk": pk or self.foe_token.pk})
        )

    def test_panel_shows_the_tokens_health_and_rolls_on_the_token(self):
        response = self.get(self.gm)
        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertEqual((context["health"], context["max_health"]), (9, 12))
        self.assertEqual(context["gauge"]["level"], "high")
        self.assertEqual(context["gauge"]["notches"], [True] * 9 + [False] * 3)
        self.assertEqual([str(r) for r in context["resistances"]], ["Cold"])
        self.assertEqual([str(w) for w in context["weaknesses"]], ["Fire"])
        # Strength, dexterity, mind, initiative and the action roll for the campaign, the
        # dice landing on the token (the campaign socket's foe_token, rolls.foe_token).
        rolls = DiceRolls(response.content.decode()).rolls
        self.assertEqual(
            [roll["data-dice-roll"] for roll in rolls],
            ["5d6", "3d6", "1d6", "3d6", "7d6"],
        )
        for roll in rolls:
            with self.subTest(roll=roll["data-dice-header"]):
                self.assertEqual(roll["data-dice-campaign"], str(self.campaign.pk))
                self.assertEqual(roll["data-dice-foe-token"], str(self.foe_token.pk))
                self.assertNotIn("data-dice-character", roll)
                self.assertTrue(roll["data-dice-description"])

    def test_the_head_links_the_foes_page_where_it_has_one(self):
        def new_tab_links():
            return (
                self.get(self.gm)
                .content.decode()
                .count(f'href="{self.serpent.get_absolute_url()}" target="_blank"')
            )

        self.assertEqual(new_tab_links(), 1)
        # A homebrew foe has no page.
        Foe.objects.filter(pk=self.serpent.pk).update(is_homebrew=True)
        self.assertEqual(new_tab_links(), 0)

    def test_panel_shows_role_tier_motives_features_and_protection_only_when_set(self):
        Foe.objects.filter(pk=self.serpent.pk).update(role="", tier=None)
        plain = FoeBlocks(self.get(self.gm).content.decode())
        self.assertEqual(
            (plain.badges, plain.motives, plain.features, plain.protection),
            ([], 0, [], {}),
        )
        normal, fire = equip_foe(self.serpent)
        blocks = FoeBlocks(self.get(self.gm).content.decode())
        self.assertIn("is-bruiser", blocks.badges[0])
        self.assertIn("is-tier-3", blocks.badges[1])
        self.assertEqual(blocks.motives, 1)
        self.assertEqual(blocks.features, ["passive", "action", "reaction"])
        # The token's full protection, then what it has spent.
        self.assertEqual(
            blocks.protection, {str(normal.pk): [2, 0], str(fire.pk): [1, 0]}
        )
        set_data(self.foe_token, protection_used={str(fire.pk): 1})
        response = self.get(self.gm)
        spent = FoeBlocks(response.content.decode())
        self.assertEqual(
            spent.protection, {str(normal.pk): [2, 0], str(fire.pk): [0, 1]}
        )

        def url(name, kind=None):
            kwargs = {"pk": self.foe_token.pk}
            if kind:
                kwargs["protection_type_pk"] = kind.pk
            return reverse(f"table:foe_protection_{name}", kwargs=kwargs)

        self.assertEqual(
            [(control[1], control[2]) for control in spent.controls],
            [
                (url("spend", normal), f"foe-health-protection-{normal.pk}-1"),
                (url("spend", normal), f"foe-health-protection-{normal.pk}-2"),
                (url("restore", fire), f"foe-health-protection-{fire.pk}-1"),
                (url("restore_all"), "foe-health-protection-restore-all"),
            ],
        )
        # Features roll nothing: the panel keeps its five rolls.
        self.assertEqual(spent.rolls_in_features, 0)
        self.assertEqual(len(DiceRolls(response.content.decode()).rolls), 5)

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

    def test_players_strangers_and_anonymous_are_refused(self):
        for user in (None, self.player, self.stranger):
            with self.subTest(user=user and user.username):
                response = self.get(user)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(FoeBlocks(response.content.decode()).features, [])
        # Even as the GM of another campaign.
        self.assertTrue(self.other_campaign.may_edit(self.gm))
        other = make_table(self.other_campaign, "Elsewhere")
        foreign = make_token(other, "Serpent", foe=self.serpent)
        self.assertEqual(self.get(self.player, pk=foreign.pk).status_code, 403)
        # Unknown tokens, and the tokens of a pet or character, are not found.
        character_token = make_token(self.table, "PC", character=self.character)
        for pk in (uuid.uuid4(), character_token.pk, self.pet_token.pk):
            with self.subTest(pk=pk):
                self.assertEqual(self.get(self.gm, pk=pk).status_code, 404)

    def test_the_panel_loads_features_and_protection_once(self):
        normal, fire = equip_foe(self.serpent)
        set_data(self.foe_token, protection_used={str(fire.pk): 1})
        self.client.force_login(self.gm)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                reverse("table:foe_panel", kwargs={"pk": self.foe_token.pk})
            )
        self.assertEqual(
            [
                (row.protection_type, row.value, row.used)
                for row in response.context["protection_rows"]
            ],
            [(normal, 2, 0), (fire, 1, 1)],
        )
        for table in ("rules_foefeature", "rules_foeprotection"):
            with self.subTest(table=table):
                self.assertEqual(
                    sum(f'FROM "{table}"' in query["sql"] for query in queries), 1
                )


@mock.patch(GROUP_SEND)
class FoeTokenHealthTests(TestCase):
    """``table:foe_health``: the GM wounds and heals a foe token's own health."""

    @classmethod
    def setUpTestData(cls):
        panel_world(cls)

    def post(self, mode, user=None, pk=None):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        url = reverse(
            "table:foe_health", kwargs={"pk": pk or self.foe_token.pk, "mode": mode}
        )
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(url)

    def test_a_token_without_health_starts_from_the_foes_health(self, _send):
        for junk in (None, "x", {"value": True}):
            with self.subTest(junk=junk):
                set_data(self.foe_token, health=junk)
                self.assertEqual(self.post("wound", self.gm).json()["health"], 11)
                self.assertEqual(
                    data_of(self.foe_token)["health"], {"value": 11, "max": 12}
                )

    def test_get_unknown_modes_tokens_and_other_users_are_rejected(self, _send):
        for user in (None, self.player, self.stranger):
            with self.subTest(user=user and user.username):
                self.assertEqual(self.post("wound", user).status_code, 403)
        self.client.force_login(self.gm)
        url = reverse(
            "table:foe_health", kwargs={"pk": self.foe_token.pk, "mode": "wound"}
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.post("kill", self.gm).status_code, 404)
        self.assertEqual(self.post("wound", self.gm, pk=uuid.uuid4()).status_code, 404)
        self.assertEqual(
            self.post("wound", self.gm, self.pet_token.pk).status_code, 404
        )
        self.assertEqual(data_of(self.foe_token)["health"], {"value": 9, "max": 12})

    def test_gm_wounds_and_heals_only_the_token_and_the_table_hears_it(self, send):
        other = place(self.table, self.serpent, self.gm)
        with CaptureQueriesContext(connection) as queries:
            response = self.post("wound", self.gm)
        self.assertEqual(response.json(), {"status": "ok", "health": 8, "max": 12})
        sent = sent_messages(send)
        for group in (self.table.gm_group, self.table.players_group):
            with self.subTest(group=group):
                (message,) = sent[group]
                self.assertEqual(message["type"], "object.upserted")
                self.assertEqual(
                    message["object"]["data"]["health"], {"value": 8, "max": 12}
                )
        # The table's lock, then the token's row: not the campaign or the rules foe,
        # which other requests share.
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertTrue(locks)
        for lock in locks:
            self.assertTrue(
                lock.endswith(f'FOR UPDATE OF "{TableObject._meta.db_table}"'), lock
            )
        # Two tokens of one foe keep their own health.
        self.assertEqual(data_of(other)["health"], {"value": 12, "max": 12})
        self.post("heal", self.gm)
        self.post("heal", self.gm)
        self.assertEqual(data_of(self.foe_token)["health"], {"value": 10, "max": 12})

        # Between zero and the token's maximum; unchanged, nothing is sent.
        set_data(self.foe_token, health={"value": 12, "max": 12})
        self.assertEqual(self.post("heal", self.gm).json()["health"], 12)
        set_data(self.foe_token, health={"value": 0, "max": 12})
        send.reset_mock()
        self.assertEqual(self.post("wound", self.gm).json()["health"], 0)
        send.assert_not_called()


@mock.patch(GROUP_SEND)
class FoeTokenProtectionTests(TestCase):
    """``table:foe_protection_*``: the GM spends and restores a foe token's own
    protection (``data.protection_used``), bounded by the foe's, as the server."""

    @classmethod
    def setUpTestData(cls):
        panel_world(cls)
        cls.normal = ProtectionType.objects.create(name_de="Normal", letter_de="N")
        cls.fire = ProtectionType.objects.create(name_de="Feuer", letter_de="F")
        cls.poison = ProtectionType.objects.create(name_de="Gift", letter_de="G")
        cls.serpent.foeprotection_set.create(protection_type=cls.normal, value=2)
        cls.serpent.foeprotection_set.create(protection_type=cls.fire, value=1)

    def post(self, action, kind=None, user=None, pk=None):
        if user is not None:
            self.client.force_login(user)
        kwargs = {"pk": pk or self.foe_token.pk}
        if kind is not None:
            kwargs["protection_type_pk"] = kind.pk
        name = action.replace("-", "_")
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse(f"table:foe_protection_{name}", kwargs=kwargs)
            )

    def spent(self, token=None):
        return data_of(token or self.foe_token).get("protection_used")

    def test_gm_spends_and_restores_within_the_foes_protection(self, send):
        other = place(self.table, self.serpent, self.gm)
        response = self.post("spend", self.normal, self.gm)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "protection": [
                    {
                        "protection_type": self.normal.pk,
                        "value": 2,
                        "used": 1,
                        "available": 1,
                    },
                    {
                        "protection_type": self.fire.pk,
                        "value": 1,
                        "used": 0,
                        "available": 1,
                    },
                ],
            },
        )
        # The GM sees the spent points; the players' token has none (the key's policy).
        sent = sent_messages(send)
        (gm_message,) = sent[self.table.gm_group]
        self.assertEqual(
            gm_message["object"]["data"]["protection_used"], {str(self.normal.pk): 1}
        )
        for message in sent.get(self.table.players_group, []):
            self.assertNotIn("protection_used", message["object"]["data"])

        # Spending stops at the foe's value, restoring at nothing spent; the other token
        # of the foe keeps its own.
        for _click in range(3):
            self.post("spend", self.normal)
        self.post("spend", self.fire)
        self.assertEqual(self.spent(), {str(self.normal.pk): 2, str(self.fire.pk): 1})
        self.post("restore", self.fire)
        self.post("restore", self.fire)
        self.assertEqual(self.spent(), {str(self.normal.pk): 2})
        self.assertIsNone(self.spent(other))

        # A kind the foe lacks is refused and changes nothing.
        response = self.post("spend", self.poison)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])
        # Unchanged, nothing is sent.
        send.reset_mock()
        self.post("restore", self.fire)
        send.assert_not_called()

        response = self.post("restore-all")
        self.assertEqual([row["used"] for row in response.json()["protection"]], [0, 0])
        self.assertEqual(self.spent(), {})

    def test_junk_in_the_token_data_counts_as_nothing_spent(self, _send):
        self.client.force_login(self.gm)
        # (A float infinity, junk too, never reaches the JSON column.)
        for junk in ([1, 2], "x", 5, None, {str(self.normal.pk): "2", "x": True}):
            with self.subTest(junk=junk):
                set_data(self.foe_token, protection_used=junk)
                panel = self.client.get(
                    reverse("table:foe_panel", kwargs={"pk": self.foe_token.pk})
                )
                self.assertEqual(
                    [row.used for row in panel.context["protection_rows"]], [0, 0]
                )
                self.assertEqual(self.post("spend", self.normal).status_code, 200)
                self.assertEqual(self.spent(), {str(self.normal.pk): 1})

    def test_only_the_gm_of_the_table_changes_it(self, _send):
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                for action, kind in (
                    ("spend", self.normal),
                    ("restore", self.normal),
                    ("restore-all", None),
                ):
                    self.assertEqual(self.post(action, kind, user).status_code, 403)
        self.client.logout()
        self.assertEqual(self.post("spend", self.normal).status_code, 403)
        self.client.force_login(self.gm)
        url = reverse(
            "table:foe_protection_spend",
            kwargs={"pk": self.foe_token.pk, "protection_type_pk": self.normal.pk},
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(
            self.post("spend", self.normal, pk=uuid.uuid4()).status_code, 404
        )
        self.assertIsNone(self.spent())


@mock.patch("apps.campaigns.consumers._send_to_discord")
@mock.patch("apps.campaigns.consumers._send_to_channel")
@mock.patch(GROUP_SEND)
class PetPanelTests(TestCase):
    """A pet token's panel: its owner's and the GM's, with the pet's own health and
    protection, and rolls the server makes for it."""

    @classmethod
    def setUpTestData(cls):
        panel_world(cls)

    def url(self, name, pk=None, **kwargs):
        return reverse(name, kwargs={"pk": pk or self.pet_token.pk, **kwargs})

    def post(self, user, name, pk=None, **kwargs):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url(name, pk, **kwargs))

    def rolled(self, send):
        """The last ``dice.rolled`` the GM's group got."""
        return [
            message
            for message in sent_messages(send)[self.table.gm_group]
            if message["type"] == "dice.rolled"
        ][-1]

    def test_owner_and_gm_open_the_panel_with_the_pets_protection(self, *_):
        normal, fire = equip_foe(self.ghoul)
        CharacterFoe.objects.get(pk=self.pet.pk).spend_protection(normal)
        for user in (self.player, self.gm):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.url("table:pet_panel"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
                self.assertEqual(response.context["pet"], self.pet)
                self.assertEqual(list(response.context["actions"]), [self.bite])
        blocks = FoeBlocks(response.content.decode())
        self.assertEqual(
            blocks.protection, {str(normal.pk): [1, 1], str(fire.pk): [1, 0]}
        )
        self.assertEqual(blocks.features, ["passive", "action", "reaction"])
        self.assertEqual(blocks.rolls_in_features, 0)
        # Spent and restored through the pet's token, as for a foe token.
        self.assertEqual(
            [control[1] for control in blocks.controls],
            [
                self.url("table:pet_protection_spend", protection_type_pk=normal.pk),
                self.url("table:pet_protection_restore", protection_type_pk=normal.pk),
                self.url("table:pet_protection_spend", protection_type_pk=fire.pk),
                self.url("table:pet_protection_restore_all"),
            ],
        )
        # The attribute tiles ask the server to roll: no client dice.
        for mode in ("strength", "dexterity", "mind"):
            self.assertContains(
                response,
                f'data-action-trigger-url="{self.url("table:pet_roll", mode=mode)}"',
            )
        self.assertEqual(DiceRolls(response.content.decode()).rolls, [])

    def test_other_players_hidden_and_foreign_tokens_are_refused(self, *_):
        url = self.url("table:pet_panel")
        for user in (None, self.other_player, self.stranger):
            with self.subTest(user=user and user.username):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)
        TableObject.objects.filter(pk=self.pet_token.pk).update(hidden=True)
        self.client.force_login(self.player)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(url).status_code, 200)
        # A foe token, no token, and the pet's token at another campaign's table.
        foreign = make_token(
            make_table(self.other_campaign, "Elsewhere"), "Rex", character_foe=self.pet
        )
        for pk in (self.foe_token.pk, uuid.uuid4(), foreign.pk):
            with self.subTest(pk=pk):
                response = self.client.get(self.url("table:pet_panel", pk))
                self.assertEqual(response.status_code, 404)

    def test_owner_and_gm_roll_the_pets_action_on_its_token(self, send, *_):
        # Two tokens of the pet: the dice land on the one whose panel rolled, whichever
        # has the lower id (Taflor's pick without a named token).
        second = place(self.table, self.pet, self.gm)
        for user in (self.player, self.gm):
            for token in (self.pet_token, second):
                with self.subTest(user=user.username, token=token.pk):
                    send.reset_mock()
                    self.client.force_login(user)
                    url = self.url(
                        "table:pet_action_roll", token.pk, action_pk=self.bite.pk
                    )
                    with self.captureOnCommitCallbacks(execute=True):
                        # Dice the client names are ignored.
                        response = self.client.post(
                            url, {"roll": "999d6", "character": self.other_character.pk}
                        )
                    self.assertEqual(response.json()["status"], "ok")
                    saved = Roll.objects.get(pk=response.json()["roll_id"])
                    self.assertEqual(
                        (saved.campaign, saved.character, saved.character_foe),
                        (self.campaign, self.character, self.pet),
                    )
                    self.assertEqual(saved.roll_string, "4d6")
                    self.assertEqual(saved.header, "Rex: Biss")
                    message = self.rolled(send)
                    self.assertEqual(message["token_id"], str(token.pk))
                    self.assertEqual(message["roller"], "Rex")
                    self.assertEqual(message["actor"], api.source_of(token).as_dict())
                    self.assertEqual(saved.entry["roll_id"], message["roll_id"])
                    self.assertNotIn("initiative", message)

    def test_a_hidden_tokens_roll_names_nobody_to_the_players(self, send, *_):
        TableObject.objects.filter(pk=self.pet_token.pk).update(hidden=True)
        response = self.post(self.gm, "table:pet_action_roll", action_pk=self.bite.pk)
        self.assertEqual(response.json()["status"], "ok")
        sent = sent_messages(send)
        gm = self.rolled(send)
        self.assertEqual(
            (gm["roller"], gm["token_id"]), ("Rex", str(self.pet_token.pk))
        )
        (players,) = [
            m for m in sent[self.table.players_group] if m["type"] == "dice.rolled"
        ]
        self.assertEqual(players["roll_id"], gm["roll_id"])
        self.assertEqual(
            (players["roller"], players["actor"], players["token_id"]),
            (None, None, None),
        )
        roll = Roll.objects.get(pk=response.json()["roll_id"])
        self.assertTrue(roll.entry["hidden"])

    def test_a_sheet_roll_carries_the_rollers_prefixed_skin_and_effects(self, send, *_):
        """No PhaseSix code picks a dice skin: the tray shows the roller's own, in the
        plugin-prefixed ids of Taflor's dice (``plugin:id``, or ``none`` for no effect)."""
        skin = next(s for s in taflor_dice.SKINS if s != taflor_dice.DEFAULT_SKIN)
        taflor_dice.save_preferences(self.player, {"skin": skin})
        for user, expected in (
            (self.player, skin),
            (self.gm, taflor_dice.DEFAULT_SKIN),
        ):
            with self.subTest(user=user.username):
                send.reset_mock()
                self.post(user, "table:pet_roll", mode="mind")
                message = self.rolled(send)
                self.assertEqual(message["skin"], expected)
                self.assertRegex(message["skin"], r"^[a-z0-9-]+:[a-z0-9-]+$")
                for event, effect in message["effects"].items():
                    with self.subTest(event=event):
                        self.assertRegex(effect, r"^(none|[a-z0-9-]+:[a-z0-9-]+)$")

    def test_owner_and_gm_test_the_pets_attributes_and_initiative(self, send, *_):
        with translation.override("de"):
            labels = {
                mode: translation.gettext(label)
                for mode, label in (
                    ("strength", "Strength"),
                    ("dexterity", "Dexterity"),
                    ("mind", "Mind"),
                )
            }
            description = translation.gettext("Attribute test (*%(attribute)s*d6)")
        for user in (self.player, self.gm):
            for mode, dice in (
                ("strength", "5d6"),
                ("dexterity", "3d6"),
                ("mind", "1d6"),
            ):
                with self.subTest(user=user.username, mode=mode):
                    response = self.post(user, "table:pet_roll", mode=mode)
                    saved = Roll.objects.get(pk=response.json()["roll_id"])
                    self.assertEqual(saved.roll_string, dice)
                    self.assertEqual(saved.header, f"Rex: {labels[mode]}")
                    self.assertEqual(
                        saved.description, description % {"attribute": labels[mode]}
                    )
                    self.assertEqual(saved.character_foe, self.pet)
                    self.assertEqual(
                        self.rolled(send)["token_id"], str(self.pet_token.pk)
                    )
        # Initiative: the foe's dexterity. Without a combat it is a roll only, which
        # leaves the character's latest initiative alone.
        response = self.post(self.player, "table:pet_roll", mode="initiative")
        saved = Roll.objects.get(pk=response.json()["roll_id"])
        self.assertEqual((saved.roll_string, saved.character_foe), ("3d6", self.pet))
        self.character.refresh_from_db()
        self.assertFalse(self.character.latest_initiative)
        self.assertFalse(Combatant.objects.exists())

    def test_the_pets_initiative_goes_into_the_combat_its_token_fights_in(self, *_):
        second = place(self.table, self.pet, self.gm)
        api.add_combatant(self.table, self.foe_token.pk)
        api.add_combatant(self.table, second.pk)

        def initiatives():
            return dict(
                Combatant.objects.values_list("token_id", "initiative").order_by()
            )

        # The token whose panel rolled is no combatant: a roll only.
        self.assertEqual(
            self.post(self.player, "table:pet_roll", mode="initiative").status_code,
            200,
        )
        self.assertEqual(initiatives(), {self.foe_token.pk: None, second.pk: None})
        # Its other token is: the roll's total is its initiative.
        response = self.post(
            self.player, "table:pet_roll", pk=second.pk, mode="initiative"
        )
        self.assertEqual(response.json()["status"], "ok")
        total = Roll.objects.get(pk=response.json()["roll_id"]).get_sum()
        self.assertEqual(initiatives(), {self.foe_token.pk: None, second.pk: total})
        # A second roll, the owner's or the GM's, keeps what is stored: here a value no
        # roll gives, so an equal total can't hide an overwrite.
        api.set_initiative(self.table, second.pk, -99)
        for user in (self.player, self.gm):
            with self.subTest(user=user.username):
                response = self.post(
                    user, "table:pet_roll", pk=second.pk, mode="initiative"
                )
                self.assertEqual(response.json()["status"], "ok")
                self.assertEqual(initiatives()[second.pk], -99)
        # An attribute roll changes no initiative.
        self.post(self.player, "table:pet_roll", pk=second.pk, mode="dexterity")
        self.assertEqual(initiatives()[second.pk], -99)

    def test_the_pet_rolls_with_its_own_minimum_not_its_owners(self, *_):
        """A pet has no minimum of its own yet: 5+, whatever its owner rolls with."""
        Lineage.objects.filter(pk=self.character.lineage_id).update(base_minimum_roll=4)
        self.assertEqual(Character.objects.get(pk=self.character.pk).minimum_roll, 4)
        for mode in ("mind", "initiative"):
            with self.subTest(mode=mode):
                response = self.post(self.player, "table:pet_roll", mode=mode)
                saved = Roll.objects.get(pk=response.json()["roll_id"])
                self.assertEqual(
                    (saved.character, saved.character_foe, saved.minimum_roll),
                    (self.character, self.pet, 5),
                )
        response = self.post(
            self.player, "table:pet_action_roll", action_pk=self.bite.pk
        )
        self.assertEqual(
            Roll.objects.get(pk=response.json()["roll_id"]).minimum_roll, 5
        )
        # The owner's own rolls keep the owner's minimum.
        owner_roll = send_roll(self.character.pk, "2d6", "Hit", "")
        self.assertEqual((owner_roll.character_foe, owner_roll.minimum_roll), (None, 4))

    def test_real_dice_roll_nothing(self, send, *_):
        self.campaign.__class__.objects.filter(pk=self.campaign.pk).update(
            roll_on_site=False
        )
        response = self.post(self.player, "table:pet_roll", mode="mind")
        self.assertEqual(response.json(), {"status": "manual", "roll_id": None})
        self.assertFalse(Roll.objects.exists())

    def test_foreign_actions_users_and_methods_cannot_roll(self, *_):
        foreign_action = FoeAction.objects.create(
            foe=self.serpent, name_en="Tail", skill=3
        )
        for name, kwargs in (
            ("table:pet_action_roll", {"action_pk": foreign_action.pk}),
            ("table:pet_roll", {"mode": "other"}),
            ("table:pet_action_roll", {"pk": self.foe_token.pk, "action_pk": 1}),
        ):
            with self.subTest(name=name, **kwargs):
                self.assertEqual(
                    self.post(self.player, name, **kwargs).status_code, 404
                )
        self.assertEqual(
            self.client.get(self.url("table:pet_roll", mode="initiative")).status_code,
            405,
        )
        for user in (self.other_player, self.stranger):
            with self.subTest(user=user.username):
                response = self.post(user, "table:pet_roll", mode="initiative")
                self.assertEqual(response.status_code, 403)
                # The table shows the reason as a notice (panel_embed.js).
                self.assertTrue(response.json()["error"])
        self.assertFalse(Roll.objects.exists())

    def test_health_changes_on_the_pet_and_its_tokens_follow(self, send, *_):
        response = self.post(self.player, "table:pet_health", mode="wound")
        self.assertEqual(response.json(), {"status": "ok", "health": 2, "max": 5})
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.health, 2)
        self.assertEqual(data_of(self.pet_token)["health"], {"value": 2, "max": 5})
        self.assertTrue(
            any(
                message["type"] == "object.upserted"
                for message in sent_messages(send)[self.table.players_group]
            )
        )
        self.assertEqual(
            self.post(self.other_player, "table:pet_health", mode="heal").status_code,
            403,
        )
        self.assertEqual(
            self.post(
                self.player, "table:pet_health", pk=uuid.uuid4(), mode="heal"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.post(self.gm, "table:pet_health", mode="heal").json()["health"], 3
        )
        self.assertEqual(
            self.post(self.gm, "table:pet_health", mode="kill").status_code, 404
        )

    def test_a_pets_tokens_follow_its_protection(self, send, *_):
        normal = ProtectionType.objects.create(name_de="Normal")
        fire = ProtectionType.objects.create(name_de="Feuer")
        self.ghoul.foeprotection_set.create(protection_type=normal, value=2)
        second = place(self.table, self.pet, self.gm)

        def post(user, action, kind=None):
            kwargs = {} if kind is None else {"protection_type_pk": kind.pk}
            name = f"table:pet_protection_{action.replace('-', '_')}"
            return self.post(user, name, **kwargs)

        # Owner and GM spend on the pet; both its tokens follow, and the players see a
        # pet's spent protection.
        response = post(self.player, "spend", normal)
        self.assertEqual(
            response.json()["protection"],
            [{"protection_type": normal.pk, "value": 2, "used": 1, "available": 1}],
        )
        send.reset_mock()
        post(self.gm, "spend", normal)
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.protection_used, {str(normal.pk): 2})
        for token in (self.pet_token, second):
            self.assertEqual(data_of(token)["protection_used"], {str(normal.pk): 2})
        player_view = sent_messages(send)[self.table.players_group][-1]
        self.assertEqual(
            player_view["object"]["data"]["protection_used"], {str(normal.pk): 2}
        )
        # A kind the foe lacks; another player; a hidden token for its owner.
        self.assertEqual(post(self.gm, "spend", fire).status_code, 400)
        self.assertEqual(post(self.other_player, "spend", normal).status_code, 403)
        TableObject.objects.filter(pk=self.pet_token.pk).update(hidden=True)
        response = post(self.player, "restore-all")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(response.json()["error"])
        self.assertEqual(post(self.gm, "restore", normal).status_code, 200)
        self.assertEqual(data_of(second)["protection_used"], {str(normal.pk): 1})


class VehiclePanelTests(TestCase):
    """A vehicle token's panel: the sheet's vehicle panel with its controls for the
    vehicle's editors and a Fahren roll with a driver."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.models import CharacterAttribute, CharacterSkill
        from apps.rules.models import Attribute, Skill

        panel_world(cls)
        cls.token = place(cls.table, cls.car, cls.gm)
        Vehicle.objects.filter(pk=cls.car.vehicle_id).update(handling=1)
        deftness = Attribute.objects.create(name_de="Geschick", identifier="deftness")
        driving = Skill.objects.create(
            name_de="Fahren", name_en="Driving", reference_attribute_1=deftness
        )
        for record, modifier in ((cls.character, 2), (cls.other_character, 0)):
            CharacterSkill.objects.create(character=record, skill=driving)
            CharacterAttribute.objects.create(
                character=record, attribute=deftness, modifier=modifier
            )

    def get(self, user, fragment=False):
        self.client.force_login(user)
        url = reverse("table:vehicle_panel", args=[self.token.pk])
        return self.client.get(url + ("?fragment=1" if fragment else ""))

    def drivers(self, response):
        return [
            (driver.character.name, driver.dice)
            for driver in response.context["drivers"]
        ]

    def test_the_gm_and_the_owner_get_the_sheets_vehicle_panel(self):
        controls = reverse(
            "characters:xhr_character_vehicle",
            kwargs={
                "pk": self.character.pk,
                "vehicle_pk": self.car.pk,
                "mode": "damage",
            },
        )
        for user in (self.gm, self.player):
            with self.subTest(user=user.username):
                response = self.get(user)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
                self.assertEqual(response.context["panel"].row, self.car)
                self.assertContains(response, controls)
                self.assertFalse(response.context["vehicles_addable"])
        self.assertEqual(self.get(self.other_player).status_code, 403)
        TableObject.objects.filter(pk=self.token.pk).update(hidden=True)
        self.assertEqual(self.get(self.player).status_code, 403)
        self.assertEqual(self.get(self.gm).status_code, 200)
        # A stranger's vehicle on the table plays nowhere here.
        bike = make_token(self.table, "Bike", character_vehicle=self.bike)
        self.client.force_login(self.gm)
        url = reverse("table:vehicle_panel", args=[bike.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_the_driver_is_a_character_the_user_may_roll_for(self):
        response = self.get(self.player)
        # Their own character only: Driving (skill row) + handling 1.
        driving = self.character.characterskill_set.get(skill__name_en="Driving").value
        self.assertEqual(self.drivers(response), [("Player character", driving + 1)])
        self.assertContains(response, f'data-dice-roll="{driving + 1}d6"')
        # The panel's own Fahren roll (the owner's) gives way to it.
        self.assertNotIn(
            "drive", [roll.key for roll in response.context["panel"].rolls]
        )
        # The GM may roll for every character at the table.
        names = [name for name, _dice in self.drivers(self.get(self.gm))]
        self.assertEqual(names, ["Player character", "Other character"])

    def test_drivers_roll_at_least_one_die_in_the_vehicles_room(self):
        # A character of no campaign rolls in a room of its own: its roll would be
        # dropped on the vehicle's socket, so it is no driver here.
        loner = character(self, "Loner", self.gm)
        make_token(self.table, "Loner", character=loner)
        Vehicle.objects.filter(pk=self.car.vehicle_id).update(handling=-3)
        drivers = self.drivers(self.get(self.gm))
        self.assertEqual(
            [name for name, _dice in drivers], ["Player character", "Other character"]
        )
        self.assertTrue(all(dice >= 1 for _name, dice in drivers), drivers)

    def test_the_panel_reloads_as_a_fragment(self):
        response = self.get(self.player, fragment=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [template.name for template in response.templates][0],
            "table_phasesix/panels/_vehicle_panel_body.html",
        )
