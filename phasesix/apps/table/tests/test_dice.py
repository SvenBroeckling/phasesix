import json
import re
import uuid
from pathlib import Path
from unittest.mock import PropertyMock, patch

from django.contrib.auth.models import AnonymousUser, User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from apps.armory.models import CurrencyMap
from apps.campaigns.consumers import DiceConsumer, roll_and_send, send_roll
from apps.campaigns.models import Campaign, Roll
from apps.characters import dice as roller
from apps.characters.models import Character, CharacterFoe, Pronoun
from apps.rules.models import Extension, Foe, FoeType, Lineage
from apps.table import dice
from apps.table.labels import table_labels
from apps.table.models import DicePreferences, Table, TableObject, TablePreferences


def fixed_roll(*values, modifier=0):
    return patch(
        "apps.campaigns.consumers.roll",
        return_value={"list": list(values), "modifier": modifier},
    )


class DieChainTests(TestCase):
    def test_exploded_sixes_split_into_their_throws_other_dice_do_not(self):
        for value, chain in (
            (1, [1]),
            (5, [5]),
            (7, [6, 1]),
            (11, [6, 5]),
            (17, [6, 6, 5]),
            (23, [6, 6, 6, 5]),
        ):
            with self.subTest(value=value):
                self.assertEqual(dice.die_chain(value), chain)
        self.assertEqual(dice.die_chain(12, sides=20), [12])
        self.assertEqual(dice.die_chain(12), [12])


class ExplodingDiceTests(TestCase):
    """Only a W6 showing a 6 explodes; other dice are one throw (decision 19)."""

    def throws(self, *values):
        return patch("apps.characters.dice.random.randint", side_effect=values)

    def test_a_w6_showing_six_explodes_until_it_does_not(self):
        for throws, value in (((5,), 5), ((6, 3), 9), ((6, 6, 1), 13)):
            with self.subTest(throws=throws), self.throws(*throws) as randint:
                self.assertEqual(roller.roll_single(6), value)
                self.assertEqual(randint.call_count, len(throws))

    def test_other_dice_never_explode(self):
        # The old rule exploded on a multiple of 6: a d12's 12, a d20's 18.
        for sides, throw in ((12, 12), (12, 6), (20, 18), (10, 6), (4, 4)):
            with self.subTest(sides=sides, throw=throw):
                with self.throws(throw, 5) as randint:
                    self.assertEqual(roller.roll_single(sides), throw)
                self.assertEqual(randint.call_count, 1)

    def test_seeded_rolls(self):
        import random

        random.seed(19)
        d12 = roller.roll("500d12")["list"]
        d20 = roller.roll("500d20")["list"]
        d6 = roller.roll("500d6")["list"]
        self.assertLessEqual(max(d12), 12)
        self.assertLessEqual(max(d20), 20)
        # Exploded W6 are above 6 and never a multiple of 6.
        self.assertGreater(max(d6), 6)
        self.assertFalse([v for v in d6 if v > 6 and v % 6 == 0])

    def test_only_w6_rolls_count_explosions_and_crits(self):
        d6 = Roll.objects.create(header="d6", roll_string="3d6", results_csv="11,6,4")
        d12 = Roll.objects.create(
            header="d12", roll_string="3d12+1", results_csv="12,11,6"
        )
        # Rolls without a roll string are the sheet's W6 rolls.
        bare = Roll.objects.create(header="bare", results_csv="11,7")

        self.assertEqual((d6.exploded_dice_count, d6.crit_count), (2, 1))
        self.assertEqual((d12.exploded_dice_count, d12.crit_count), (0, 0))
        self.assertEqual((bare.exploded_dice_count, bare.crit_count), (2, 1))
        self.assertEqual((d12.die_sides, bare.die_sides), (12, None))
        # The table shows no crit and no chain for the d12.
        self.assertFalse(dice.roll_entry(d12)["can_crit"])
        self.assertEqual(dice.roll_entry(d12)["dice"][0]["chain"], [12])
        self.assertTrue(dice.roll_entry(d6)["can_crit"])
        self.assertEqual(dice.roll_entry(d6)["dice"][0]["chain"], [6, 5])
        self.assertEqual(
            (d6.shows_crits, d12.shows_crits, bare.shows_crits), (True, False, True)
        )
        burst = Roll.objects.create(
            header="burst", roll_string="3d6", results_csv="11", can_crit=False
        )
        self.assertFalse(burst.shows_crits)

    def test_the_roll_list_colours_crits_only_on_w6(self):
        from django.template.loader import render_to_string

        def classes(roll):
            html = render_to_string(
                "campaigns/_dice_socket_results.html", {"roll": roll}
            )
            return re.findall(r'justify-content-center (\w+)">(\d+)<', html)

        d12 = Roll.objects.create(header="d12", roll_string="2d12", results_csv="11,3")
        d6 = Roll.objects.create(header="d6", roll_string="2d6", results_csv="11,3")

        self.assertEqual(classes(d12), [("success", "11"), ("fail", "3")])
        self.assertEqual(classes(d6), [("crit", "11"), ("fail", "3")])


@patch("apps.campaigns.consumers._send_to_channel")
@patch("apps.table.protocol.group_send")
class RollBridgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game_master = User.objects.create_user("game-master")
        cls.player = User.objects.create_user("player")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        cls.other_campaign = Campaign.objects.create(
            name="Other campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        cls.character = Character.objects.create(
            name="Zora",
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
        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beasts")
        )
        cls.foe = foe
        cls.ruins = Table.objects.create(campaign=cls.campaign, name="Ruins")
        cls.tavern = Table.objects.create(campaign=cls.campaign, name="Tavern")
        cls.elsewhere = Table.objects.create(campaign=cls.other_campaign, name="Away")

    def foe_token(self, table=None, **fields):
        return TableObject.objects.create(
            table=table or self.ruins, kind="token", foe=self.foe, **fields
        )

    def sent(self, group_send):
        return {call.args[0]: call.args[1] for call in group_send.call_args_list}

    def roll(self, *values, modifier=0, **kwargs):
        kwargs.setdefault("campaign_id", self.campaign.id)
        with (
            fixed_roll(*values, modifier=modifier),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return roll_and_send(
                kwargs.pop("character_id", None),
                kwargs.pop("roll_string", f"{len(values)}d6"),
                "Attack",
                "Claws",
                **kwargs,
            )

    def test_roll_reaches_both_groups_of_every_campaign_table(
        self, group_send, _send_to_channel
    ):
        self.roll(17, 11, 3, modifier=2, user=self.game_master)

        roll = Roll.objects.get()
        sent = self.sent(group_send)
        self.assertEqual(
            set(sent),
            {
                self.ruins.gm_group,
                self.ruins.players_group,
                self.tavern.gm_group,
                self.tavern.players_group,
            },
        )
        self.assertEqual(
            sent[self.ruins.gm_group],
            {
                "type": "dice.rolled",
                "roll_id": roll.pk,
                "at": int(roll.created_at.timestamp() * 1000),
                "roller": None,
                "color_user_id": None,
                "pet": None,
                "by_user_id": self.game_master.pk,
                "character_id": None,
                "foe_token_id": None,
                "character_foe_id": None,
                "header": "Attack",
                "description": "Claws",
                "roll_string": "3d6",
                "modifier": 2,
                "minimum_roll": 5,
                "can_crit": True,
                "total": 33,
                "dice": [
                    {"value": 17, "chain": [6, 6, 5]},
                    {"value": 11, "chain": [6, 5]},
                    {"value": 3, "chain": [3]},
                ],
                "skin": dice.DEFAULT_SKIN,
                "effects": dice.DEFAULT_EFFECTS,
                "effect_tint": "event",
                "player_color": None,
            },
        )
        self.assertEqual(sent[self.ruins.players_group], sent[self.ruins.gm_group])

        # Without on-site rolling nothing is broadcast.
        Campaign.objects.filter(pk=self.campaign.pk).update(roll_on_site=False)
        group_send.reset_mock()
        self.roll(4)
        group_send.assert_not_called()

        # A campaign without tables rolls without error.
        Campaign.objects.filter(pk=self.campaign.pk).update(roll_on_site=True)
        Table.objects.all().delete()
        rolls = Roll.objects.count()
        self.assertEqual(self.roll(11, 2), [11, 2])
        self.assertEqual(Roll.objects.count(), rolls + 1)
        group_send.assert_not_called()

    def test_skin_effects_and_colour_come_from_the_rolling_user(
        self, group_send, _send_to_channel
    ):
        def player_roll():
            group_send.reset_mock()
            self.roll(4, character_id=self.character.id, user=self.player)
            return self.sent(group_send)

        # Anonymous or unknown rollers get the defaults.
        for user in (None, AnonymousUser()):
            with self.subTest(user=user):
                group_send.reset_mock()
                self.roll(4, user=user)
                message = self.sent(group_send)[self.ruins.gm_group]
                self.assertIsNone(message["by_user_id"])
                self.assertEqual(message["skin"], dice.DEFAULT_SKIN)

        prefs = DicePreferences.objects.create(
            user=self.player, skin="dark", effects={"megacrit": "shake"}
        )
        message = player_roll()[self.ruins.players_group]
        self.assertEqual(message["by_user_id"], self.player.pk)
        self.assertEqual(message["character_id"], self.character.pk)
        self.assertEqual(message["skin"], "dark")
        self.assertEqual(message["effects"]["megacrit"], "shake")
        self.assertEqual(message["effects"]["six"], dice.DEFAULT_EFFECTS["six"])
        self.assertEqual(message["effect_tint"], "event")
        self.assertIsNone(message["player_color"])

        # A chosen colour stays home with event colours ...
        colour = TablePreferences.objects.create(user=self.player, color="#4fb3ff")
        message = player_roll()[self.ruins.players_group]
        self.assertEqual(message["effect_tint"], "event")
        self.assertIsNone(message["player_color"])

        # ... and travels with the roll with player colours.
        prefs.effect_tint = "player"
        prefs.save()
        sent = player_roll()
        for group in (self.ruins.gm_group, self.ruins.players_group):
            with self.subTest(group=group):
                self.assertEqual(sent[group]["effect_tint"], "player")
                self.assertEqual(sent[group]["player_color"], "#4fb3ff")

        # No colour chosen (or an invalid one): clients derive it from by_user_id.
        colour.color = "red"
        colour.save()
        message = player_roll()[self.ruins.players_group]
        self.assertEqual(message["effect_tint"], "player")
        self.assertIsNone(message["player_color"])
        self.assertEqual(message["by_user_id"], self.player.pk)

        # The table config carries the user's preferences.
        DicePreferences.objects.create(user=self.game_master, skin="dark")
        self.client.force_login(self.game_master)
        config = self.client.get(self.ruins.get_absolute_url()).context["config"]
        self.assertEqual(config["dice_prefs_url"], reverse("table:dice_prefs"))
        self.assertEqual(config["dice_prefs"]["skin"], "dark")

    def test_foreign_and_malformed_foe_tokens_are_dropped(
        self, group_send, _send_to_channel
    ):
        foreign = self.foe_token(table=self.elsewhere)
        character_token = TableObject.objects.create(
            table=self.ruins, kind="token", character=self.character
        )
        for token_id in (
            str(foreign.pk),
            str(character_token.pk),
            str(uuid.uuid4()),
            # The int id of a former CampaignFoe.
            1,
            "x",
            True,
            2**40,
        ):
            with self.subTest(token_id=token_id):
                group_send.reset_mock()
                self.roll(5, user=self.game_master, foe_token_id=token_id)
                sent = self.sent(group_send)
                self.assertIsNone(sent[self.ruins.gm_group]["foe_token_id"])

    def test_hidden_tokens_are_not_anchored_for_players(
        self, group_send, _send_to_channel
    ):
        token = self.foe_token(hidden=True)
        # Another token of the same foe does not reveal the hidden one.
        visible = self.foe_token()

        # A visible foe token anchors the roll for everyone.
        self.roll(5, user=self.game_master, foe_token_id=str(visible.pk))
        sent = self.sent(group_send)
        for group in (
            self.ruins.gm_group,
            self.ruins.players_group,
            self.tavern.players_group,
        ):
            self.assertEqual(sent[group]["foe_token_id"], str(visible.pk))
        self.assertNotIn("campaign_foe_id", sent[self.ruins.gm_group])

        group_send.reset_mock()
        self.roll(17, user=self.game_master, foe_token_id=str(token.pk))

        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["foe_token_id"], str(token.pk))
        players = sent[self.ruins.players_group]
        self.assertIsNone(players["foe_token_id"])
        self.assertEqual(players["dice"], sent[self.ruins.gm_group]["dice"])
        # The token is not on the other table; nothing to hide there.
        self.assertEqual(sent[self.tavern.players_group]["foe_token_id"], str(token.pk))

        # Hidden character tokens ...
        TableObject.objects.create(
            table=self.ruins, kind="token", character=self.character, hidden=True
        )
        group_send.reset_mock()
        self.roll(3, character_id=self.character.id, user=self.game_master)
        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["character_id"], self.character.pk)
        self.assertIsNone(sent[self.ruins.players_group]["character_id"])
        self.assertEqual(
            sent[self.tavern.players_group]["character_id"], self.character.pk
        )

        # ... and hidden pet tokens neither.
        pet = CharacterFoe.objects.create(character=self.character, foe=self.foe)
        TableObject.objects.create(
            table=self.ruins, kind="token", character_foe=pet, hidden=True
        )
        group_send.reset_mock()
        with fixed_roll(4), self.captureOnCommitCallbacks(execute=True):
            send_roll(
                self.character.id,
                "1d6",
                "Initiative",
                "",
                user=self.player,
                character_foe_id=pet.pk,
            )
        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["character_foe_id"], pet.pk)
        self.assertIsNone(sent[self.ruins.players_group]["character_foe_id"])
        self.assertEqual(sent[self.tavern.players_group]["character_foe_id"], pet.pk)

    def test_initiative_for_a_hidden_token_is_public_without_its_anchor(
        self, group_send, send_to_channel
    ):
        hidden = self.foe_token(hidden=True)
        self.campaign.discord_integration = True
        self.campaign.discord_webhook_url = "https://discord.invalid/hook"
        self.campaign.save()

        with (
            fixed_roll(4),
            self.captureOnCommitCallbacks(execute=True),
            patch("apps.campaigns.consumers.requests.post") as post,
        ):
            roll_obj = send_roll(
                None,
                "1d6",
                "Wolf: Initiative",
                "",
                campaign_id=self.campaign.id,
                user=self.game_master,
                token=hidden,
                batch="b1",
            )

        # Stored, logged, in the dice room and on Discord like any roll.
        self.assertEqual(Roll.objects.get().pk, roll_obj.pk)
        send_to_channel.assert_called_once()
        post.assert_called_once()
        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["token_id"], str(hidden.pk))
        self.assertTrue(sent[self.ruins.gm_group]["initiative"])
        players = sent[self.ruins.players_group]
        self.assertEqual(players["total"], 4)
        self.assertEqual(players["batch"], "b1")
        self.assertTrue(players["initiative"])
        # ... but the dice don't fly to the hidden token for players.
        self.assertIsNone(players["token_id"])
        self.assertIsNone(players["foe_token_id"])

    def test_sheet_rest_and_socket_rolls_reach_the_table(
        self, group_send, _send_to_channel
    ):
        # A sheet roll over the campaign socket.
        consumer = DiceConsumer()
        consumer.scope = {"user": self.player}
        consumer.room_name = self.character.ws_room_name
        with fixed_roll(11), self.captureOnCommitCallbacks(execute=True):
            consumer.receive(
                text_data=json.dumps(
                    {
                        "type": "dice_roll",
                        "roll": "1d6",
                        "header": "Agility",
                        "character": self.character.id,
                    }
                )
            )
        message = self.sent(group_send)[self.ruins.players_group]
        self.assertEqual(message["header"], "Agility")
        self.assertEqual(message["by_user_id"], self.player.pk)
        self.assertEqual(message["dice"], [{"value": 11, "chain": [6, 5]}])

        # A foe panel roll.
        token = self.foe_token()
        consumer = DiceConsumer()
        consumer.scope = {"user": self.game_master}
        consumer.room_name = self.campaign.ws_room_name
        group_send.reset_mock()
        with fixed_roll(2), self.captureOnCommitCallbacks(execute=True):
            consumer.receive(
                text_data=json.dumps(
                    {
                        "type": "dice_roll",
                        "roll": "1d6",
                        "header": "Wolf",
                        "campaign": self.campaign.id,
                        "foe_token": str(token.pk),
                    }
                )
            )
        message = self.sent(group_send)[self.ruins.gm_group]
        self.assertEqual(message["foe_token_id"], str(token.pk))
        self.assertEqual(message["by_user_id"], self.game_master.pk)

        # A rest on the sheet.
        group_send.reset_mock()
        self.client.force_login(self.player)

        with (
            patch.object(
                Character, "rest_wound_dice", new_callable=PropertyMock, return_value=1
            ),
            fixed_roll(17),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.post(
                reverse("characters:xhr_rest", kwargs={"pk": self.character.pk})
            )

        self.assertEqual(response.status_code, 302)
        message = self.sent(group_send)[self.tavern.players_group]
        self.assertEqual(message["character_id"], self.character.pk)
        self.assertEqual(message["by_user_id"], self.player.pk)
        self.assertEqual(message["dice"], [{"value": 17, "chain": [6, 6, 5]}])


class DicePreferencesViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("roller")
        cls.url = reverse("table:dice_prefs")

    def post(self, data, raw=None):
        return self.client.post(
            self.url,
            raw if raw is not None else json.dumps(data),
            content_type="application/json",
        )

    def test_post_stores_skin_and_changed_effects(self):
        self.client.force_login(self.user)
        # Defaults without stored preferences.
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "skin": dice.DEFAULT_SKIN,
                "effects": dice.DEFAULT_EFFECTS,
                "effect_tint": dice.DEFAULT_EFFECT_TINT,
            },
        )
        self.assertFalse(DicePreferences.objects.exists())

        response = self.post({"skin": "dark", "effects": {"one": "shake"}})
        self.assertEqual(response.status_code, 200)
        response = self.post({"effects": {"crit": "burst"}})

        self.assertEqual(
            response.json(),
            {
                "skin": "dark",
                "effects": {**dice.DEFAULT_EFFECTS, "one": "shake", "crit": "burst"},
                "effect_tint": "event",
            },
        )
        prefs = DicePreferences.objects.get(user=self.user)
        self.assertEqual(prefs.skin, "dark")
        self.assertEqual(prefs.effects, {"one": "shake", "crit": "burst"})
        self.assertEqual(self.client.get(self.url).json(), response.json())

        # Every skin is accepted and stored, every effect for every event.
        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                response = self.post({"skin": skin})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["skin"], skin)
                self.assertEqual(DicePreferences.objects.get(user=self.user).skin, skin)
                self.assertEqual(dice.dice_preferences(self.user)["skin"], skin)
        for effect in dice.EFFECTS:
            with self.subTest(effect=effect):
                effects = dict.fromkeys(dice.EVENTS, effect)
                response = self.post({"effects": effects})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["effects"], effects)
                self.assertEqual(dice.dice_preferences(self.user)["effects"], effects)

    def test_the_effect_colour_is_stored_and_switched_back(self):
        self.client.force_login(self.user)
        self.assertEqual(dice.DEFAULT_EFFECT_TINT, "event")

        response = self.post({"effect_tint": "player"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["effect_tint"], "player")
        self.assertEqual(
            DicePreferences.objects.get(user=self.user).effect_tint, "player"
        )
        # Other preferences are untouched by it, and it by them.
        response = self.post({"skin": "dark"})
        self.assertEqual(response.json()["effect_tint"], "player")
        response = self.post({"effect_tint": "event"})
        self.assertEqual(
            response.json(), {**response.json(), "skin": "dark", "effect_tint": "event"}
        )

    def test_invalid_values_are_refused(self):
        # Login is required.
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post({"skin": "dark"}).status_code, 403)

        self.client.force_login(self.user)
        self.client.handler.enforce_csrf_checks = True
        self.assertEqual(self.post({"skin": "dark"}).status_code, 403)
        self.client.handler.enforce_csrf_checks = False

        for data in (
            {"skin": "plutonium"},
            {"skin": None},
            {"effects": {"one": "explode"}},
            {"effects": {"twelve": "glow"}},
            {"effects": ["glow"]},
            {"effects": {"one": ["glow"]}},
            {"colour": "red"},
            {"effect_tint": "rainbow"},
            {"effect_tint": None},
            {"effect_tint": "#ff0000"},
            ["dark"],
            "dark",
        ):
            with self.subTest(data=data):
                response = self.post(data)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.assertEqual(self.post(None, raw="{nope").status_code, 400)
        deep = "[" * 100_000 + "]" * 100_000
        self.assertEqual(self.post(None, raw=deep).status_code, 400)
        self.assertFalse(DicePreferences.objects.exists())

        # Errors are translated.
        with translation.override("de"):
            response = self.client.post(
                self.url,
                json.dumps({"skin": "plutonium"}),
                content_type="application/json",
                headers={"accept-language": "de"},
            )
            self.assertEqual(
                str(DicePreferences._meta.verbose_name), "Würfeleinstellungen"
            )
        self.assertEqual(response.json(), {"error": "Unbekanntes Würfeldesign."})

        # Invalid stored values fall back to the defaults.
        DicePreferences.objects.create(
            user=self.user,
            skin="plutonium",
            effects={"one": "boom", "x": "glow"},
            effect_tint="rainbow",
        )
        self.assertEqual(
            dice.dice_preferences(self.user),
            {
                "skin": dice.DEFAULT_SKIN,
                "effects": dice.DEFAULT_EFFECTS,
                "effect_tint": dice.DEFAULT_EFFECT_TINT,
            },
        )


class SkinRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_skins_and_effects(self):
        source = (
            Path(dice.__file__).parent / "static" / "table" / "js" / "diceSkins.js"
        ).read_text(encoding="utf-8")
        block = re.search(r"const SKINS = \{(.*?)\n\};", source, re.DOTALL).group(1)
        names = re.findall(r"^  (\w+): \{", block, re.MULTILINE)

        self.assertEqual(tuple(names), dice.SKINS)

        # Every skin has a label and a known family.
        families = re.search(
            r"DICE_SKIN_FAMILIES = \[(.*?)\];", source, re.DOTALL
        ).group(1)
        families = set(re.findall(r'"(\w+)"', families))
        # Each entry runs from its name to the next one, on one line or several.
        entries = re.split(r"^  (\w+): \{", block, flags=re.M)[1:]
        skin_families = {
            name: found.group(1)
            for name, body in zip(entries[::2], entries[1::2], strict=True)
            if (found := re.search(r'\bfamily: "(\w+)"', body))
        }
        labels = table_labels()

        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                self.assertIn(f"dice.skin.{skin}", labels)
                self.assertIn(skin, skin_families, "the skin has no family entry")
                self.assertIn(skin_families[skin], families)
        for family in families:
            with self.subTest(family=family):
                self.assertIn(f"dice.family.{family}", labels)

        # The same effects, grouped, all with labels.
        source = (
            Path(dice.__file__).parent / "static" / "table" / "js" / "DiceEffects.js"
        ).read_text(encoding="utf-8")
        block = re.search(r"const EFFECTS = \{(.*?)\n\};", source, re.DOTALL).group(1)
        names = re.findall(r"^  (\w+): ", block, re.MULTILINE)

        self.assertEqual(tuple(names), dice.EFFECTS)

        groups = re.search(
            r"DICE_EFFECT_GROUPS = \[(.*?)\n\];", source, re.DOTALL
        ).group(1)
        grouped = re.findall(r'\["(\w+)", \[(.*?)\]\]', groups)
        members = [
            name for _group, body in grouped for name in re.findall(r'"(\w+)"', body)
        ]
        self.assertCountEqual(
            members, [name for name in dice.EFFECTS if name != "none"]
        )
        for group, _body in grouped:
            with self.subTest(group=group):
                self.assertIn(f"dice.effectGroup.{group}", labels)
        for name in dice.EFFECTS:
            with self.subTest(effect=name):
                self.assertIn(f"dice.effect.{name}", labels)

    def test_every_skin_fits_the_model_field(self):
        max_length = DicePreferences._meta.get_field("skin").max_length
        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                self.assertLessEqual(len(skin), max_length)
