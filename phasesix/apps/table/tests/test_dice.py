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
    def test_exploded_values_split_into_their_throws(self):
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

    def test_other_dice_keep_their_value(self):
        self.assertEqual(dice.die_chain(12, sides=20), [12])
        self.assertEqual(dice.die_chain(12), [12])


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
                "by_user_id": self.game_master.pk,
                "character_id": None,
                "foe_token_id": None,
                "character_foe_id": None,
                "header": "Attack",
                "description": "Claws",
                "roll_string": "3d6",
                "modifier": 2,
                "minimum_roll": 5,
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

    def test_skin_and_effects_come_from_the_rolling_user(
        self, group_send, _send_to_channel
    ):
        DicePreferences.objects.create(
            user=self.player, skin="dark", effects={"megacrit": "shake"}
        )

        self.roll(4, character_id=self.character.id, user=self.player)

        message = self.sent(group_send)[self.ruins.players_group]
        self.assertEqual(message["by_user_id"], self.player.pk)
        self.assertEqual(message["character_id"], self.character.pk)
        self.assertEqual(message["skin"], "dark")
        self.assertEqual(message["effects"]["megacrit"], "shake")
        self.assertEqual(message["effects"]["six"], dice.DEFAULT_EFFECTS["six"])
        self.assertEqual(message["effect_tint"], "event")
        self.assertIsNone(message["player_color"])

    def test_the_player_colour_travels_with_the_roll(
        self, group_send, _send_to_channel
    ):
        DicePreferences.objects.create(user=self.player, effect_tint="player")
        TablePreferences.objects.create(user=self.player, color="#4fb3ff")

        self.roll(4, character_id=self.character.id, user=self.player)

        for group in (self.ruins.gm_group, self.ruins.players_group):
            with self.subTest(group=group):
                message = self.sent(group_send)[group]
                self.assertEqual(message["effect_tint"], "player")
                self.assertEqual(message["player_color"], "#4fb3ff")

    def test_the_automatic_player_colour_is_left_to_the_clients(
        self, group_send, _send_to_channel
    ):
        # No colour chosen (or an invalid one): clients derive it from by_user_id.
        DicePreferences.objects.create(user=self.player, effect_tint="player")
        TablePreferences.objects.create(user=self.player, color="red")

        self.roll(4, character_id=self.character.id, user=self.player)

        message = self.sent(group_send)[self.ruins.players_group]
        self.assertEqual(message["effect_tint"], "player")
        self.assertIsNone(message["player_color"])
        self.assertEqual(message["by_user_id"], self.player.pk)

    def test_a_chosen_colour_stays_home_with_event_colours(
        self, group_send, _send_to_channel
    ):
        TablePreferences.objects.create(user=self.player, color="#4fb3ff")

        self.roll(4, character_id=self.character.id, user=self.player)

        message = self.sent(group_send)[self.ruins.players_group]
        self.assertEqual(message["effect_tint"], "event")
        self.assertIsNone(message["player_color"])

    def test_anonymous_or_unknown_roller_gets_the_defaults(
        self, group_send, _send_to_channel
    ):
        for user in (None, AnonymousUser()):
            with self.subTest(user=user):
                group_send.reset_mock()
                self.roll(4, user=user)
                message = self.sent(group_send)[self.ruins.gm_group]
                self.assertIsNone(message["by_user_id"])
                self.assertEqual(message["skin"], dice.DEFAULT_SKIN)

    def test_foe_roll_names_the_foe_token(self, group_send, _send_to_channel):
        token = self.foe_token()

        self.roll(5, user=self.game_master, foe_token_id=str(token.pk))

        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["foe_token_id"], str(token.pk))
        self.assertEqual(sent[self.ruins.players_group]["foe_token_id"], str(token.pk))
        self.assertEqual(sent[self.tavern.players_group]["foe_token_id"], str(token.pk))
        self.assertNotIn("campaign_foe_id", sent[self.ruins.gm_group])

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

    def test_hidden_foe_token_is_not_anchored_for_players(
        self, group_send, _send_to_channel
    ):
        token = self.foe_token(hidden=True)
        # Another token of the same foe does not reveal the hidden one.
        self.foe_token()

        self.roll(17, user=self.game_master, foe_token_id=str(token.pk))

        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["foe_token_id"], str(token.pk))
        players = sent[self.ruins.players_group]
        self.assertIsNone(players["foe_token_id"])
        self.assertEqual(players["dice"], sent[self.ruins.gm_group]["dice"])
        # The token is not on the other table; nothing to hide there.
        self.assertEqual(sent[self.tavern.players_group]["foe_token_id"], str(token.pk))

    def test_hidden_character_token_is_not_anchored_for_players(
        self, group_send, _send_to_channel
    ):
        TableObject.objects.create(
            table=self.ruins, kind="token", character=self.character, hidden=True
        )

        self.roll(3, character_id=self.character.id, user=self.game_master)

        sent = self.sent(group_send)
        self.assertEqual(sent[self.ruins.gm_group]["character_id"], self.character.pk)
        self.assertIsNone(sent[self.ruins.players_group]["character_id"])
        self.assertEqual(
            sent[self.tavern.players_group]["character_id"], self.character.pk
        )

    def test_hidden_pet_token_is_not_anchored_for_players(
        self, group_send, _send_to_channel
    ):
        pet = CharacterFoe.objects.create(character=self.character, foe=self.foe)
        TableObject.objects.create(
            table=self.ruins, kind="token", character_foe=pet, hidden=True
        )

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
        players = sent[self.ruins.players_group]
        self.assertEqual(players["total"], 4)
        self.assertEqual(players["batch"], "b1")
        # ... but the dice don't fly to the hidden token for players.
        self.assertIsNone(players["token_id"])
        self.assertIsNone(players["foe_token_id"])

    def test_campaign_without_tables_rolls_without_error(
        self, group_send, _send_to_channel
    ):
        Table.objects.all().delete()

        self.assertEqual(self.roll(11, 2), [11, 2])

        self.assertEqual(Roll.objects.count(), 1)
        group_send.assert_not_called()

    def test_roll_without_on_site_rolling_is_not_broadcast(
        self, group_send, _send_to_channel
    ):
        Campaign.objects.filter(pk=self.campaign.pk).update(roll_on_site=False)

        self.roll(4)

        group_send.assert_not_called()

    def test_sheet_roll_over_the_campaign_socket_reaches_the_table(
        self, group_send, _send_to_channel
    ):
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

    def test_foe_panel_roll_reaches_the_table(self, group_send, _send_to_channel):
        token = self.foe_token()
        consumer = DiceConsumer()
        consumer.scope = {"user": self.game_master}
        consumer.room_name = self.campaign.ws_room_name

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

    def test_rest_on_the_sheet_reaches_the_table(self, group_send, _send_to_channel):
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

    def test_defaults_without_stored_preferences(self):
        self.client.force_login(self.user)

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

    def test_post_stores_skin_and_changed_effects(self):
        self.client.force_login(self.user)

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

    def test_every_effect_is_accepted_for_every_event(self):
        self.client.force_login(self.user)
        for effect in dice.EFFECTS:
            with self.subTest(effect=effect):
                effects = dict.fromkeys(dice.EVENTS, effect)
                response = self.post({"effects": effects})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["effects"], effects)

    def test_every_skin_is_accepted(self):
        self.client.force_login(self.user)
        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                response = self.post({"skin": skin})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["skin"], skin)

    def test_the_newer_skins_and_effects_are_stored(self):
        self.client.force_login(self.user)
        for skin, effect in (
            ("bone", "lightning"),
            ("clockwork", "frostbloom"),
            ("ruby", "starfall"),
            ("neon", "lightning"),
            ("opal", "vortex"),
            ("pixel", "confetti"),
            ("porcelain", "halo"),
            ("sigil", "tendrils"),
            ("amber", "petals"),
        ):
            with self.subTest(skin=skin, effect=effect):
                response = self.post({"skin": skin, "effects": {"megacrit": effect}})
                self.assertEqual(response.status_code, 200)
                prefs = DicePreferences.objects.get(user=self.user)
                self.assertEqual(prefs.skin, skin)
                self.assertEqual(prefs.effects["megacrit"], effect)

    def test_the_looks_and_table_content_skins_are_accepted_and_stored(self):
        self.client.force_login(self.user)
        for skin in (
            "marble",
            "amethyst",
            "sapphire",
            "gold",
            "stone",
            "aurora",
            "carbon",
            "toxic",
            "parchment",
            "bloodmoon",
            "sakura",
            "tigerseye",
            "opal",
            "malachite",
            "amber",
            "meteorite",
            "titanium",
            "rust",
            "ammonite",
            "honeycomb",
            "dragonscale",
            "sigil",
            "cloisonne",
            "porcelain",
            "kintsugi",
            "circuit",
            "pixel",
        ):
            with self.subTest(skin=skin):
                response = self.post({"skin": skin})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["skin"], skin)
                prefs = DicePreferences.objects.get(user=self.user)
                self.assertEqual(prefs.skin, skin)
                self.assertEqual(dice.dice_preferences(self.user)["skin"], skin)

    def test_invalid_values_are_refused(self):
        self.client.force_login(self.user)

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

    def test_login_required(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post({"skin": "dark"}).status_code, 403)
        self.assertFalse(DicePreferences.objects.exists())

    def test_post_needs_csrf_token(self):
        self.client.force_login(self.user)
        self.client.handler.enforce_csrf_checks = True

        response = self.post({"skin": "dark"})

        self.assertEqual(response.status_code, 403)
        self.assertFalse(DicePreferences.objects.exists())

    def test_invalid_stored_values_fall_back_to_defaults(self):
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

    def test_table_config_carries_the_users_preferences(self):
        game_master = User.objects.create_user("game-master")
        currency = CurrencyMap.objects.create(name="Coins")
        campaign = Campaign.objects.create(
            name="Campaign",
            created_by=game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="epoch", type="e"
            ),
            currency_map=currency,
        )
        table = Table.objects.create(campaign=campaign, name="Ruins")
        DicePreferences.objects.create(user=game_master, skin="dark")
        self.client.force_login(game_master)

        response = self.client.get(table.get_absolute_url())

        config = response.context["config"]
        self.assertEqual(config["dice_prefs_url"], self.url)
        self.assertEqual(config["dice_prefs"]["skin"], "dark")

    def test_errors_are_translated(self):
        self.client.force_login(self.user)

        with translation.override("de"):
            response = self.client.post(
                self.url,
                json.dumps({"skin": "plutonium"}),
                content_type="application/json",
                headers={"accept-language": "de"},
            )

        self.assertEqual(response.json(), {"error": "Unbekanntes Würfeldesign."})
        with translation.override("de"):
            self.assertEqual(
                str(DicePreferences._meta.verbose_name), "Würfeleinstellungen"
            )


class SkinRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_skins(self):
        source = (
            Path(dice.__file__).parent / "static" / "table" / "js" / "diceSkins.js"
        ).read_text(encoding="utf-8")
        block = re.search(r"const SKINS = \{(.*?)\n\};", source, re.DOTALL).group(1)
        names = re.findall(r"^  (\w+): \{", block, re.MULTILINE)

        self.assertEqual(tuple(names), dice.SKINS)

    def test_every_skin_fits_the_model_field(self):
        max_length = DicePreferences._meta.get_field("skin").max_length
        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                self.assertLessEqual(len(skin), max_length)

    def test_every_skin_has_a_label_and_a_known_family(self):
        source = (
            Path(dice.__file__).parent / "static" / "table" / "js" / "diceSkins.js"
        ).read_text(encoding="utf-8")
        families = re.search(
            r"DICE_SKIN_FAMILIES = \[(.*?)\];", source, re.DOTALL
        ).group(1)
        families = set(re.findall(r'"(\w+)"', families))
        block = re.search(r"const SKINS = \{(.*?)\n\};", source, re.DOTALL).group(1)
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

    def test_server_and_client_know_the_same_effects(self):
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
        labels = table_labels()
        for group, _body in grouped:
            with self.subTest(group=group):
                self.assertIn(f"dice.effectGroup.{group}", labels)
        for name in dice.EFFECTS:
            with self.subTest(effect=name):
                self.assertIn(f"dice.effect.{name}", labels)
