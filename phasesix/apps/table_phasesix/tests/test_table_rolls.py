"""The dice at PhaseSix's tables: the host's dice system, roll log and manual rolls, and
sheet rolls through ``api.broadcast_game_roll`` into the roll log."""

import random
from unittest import mock

from django.db import DatabaseError
from django.test import TestCase
from django.utils import translation
from kombu.exceptions import OperationalError
from taflor_server import api
from taflor_server.host import InitiativeSpec, RollResult

from apps.campaigns.consumers import send_roll
from apps.campaigns.models import Campaign, Roll
from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeType, Lineage
from apps.table_phasesix import bridge, dice_system, roll_log
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.tests.utils import (
    ScriptedRng,
    create_table_world,
    make_table,
    make_token,
)


def sent_messages(group_send):
    """``{group: [message, ...]}`` of a patched ``protocol.group_send``."""
    sent = {}
    for call in group_send.call_args_list:
        group, message = call.args[:2]
        sent.setdefault(group, []).append(message)
    return sent


class HostDiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast"), dexterity=3
        )
        cls.pet = CharacterFoe.objects.create(
            character=cls.character, foe=cls.foe, name="Hound"
        )

    def setUp(self):
        self.host = PhaseSixHost()

    def test_campaign_tables_log_rolls_and_master_tables_only_roll(self):
        self.assertIsInstance(
            self.host.dice_system(self.table), dice_system.PhaseSixDice
        )
        self.assertIsInstance(
            self.host.dice_system(self.master_table), dice_system.PhaseSixDice
        )
        log = self.host.roll_log(self.table)
        self.assertIsInstance(log, roll_log.CampaignRollLog)
        self.assertEqual(log.campaign, self.campaign)
        self.assertIsNone(self.host.roll_log(self.master_table))
        self.assertIn("rolls", self.host.table_capabilities(self.table))
        self.assertNotIn("rolls", self.host.table_capabilities(self.master_table))

    def test_real_dice_make_every_roll_manual_read_afresh(self):
        self.assertEqual(self.host.manual_rolls(self.table), "none")
        self.campaign.__class__.objects.filter(pk=self.campaign.pk).update(
            roll_on_site=False
        )
        self.assertEqual(self.host.manual_rolls(self.table), "all")
        self.assertEqual(self.host.manual_rolls(self.master_table), "none")

    def test_evaluate_takes_the_minimum_from_the_checked_actor_only(self):
        Lineage.objects.filter(pk=self.character.lineage_id).update(base_minimum_roll=4)
        system = self.host.dice_system(self.table)

        def sent(actor=None, **context):
            # As Taflor's clean_context passes it: the sender's keys, and the
            # checked actor under "taflor".
            return {**context, "taflor": {"actor": actor, "token": None}}

        character = bridge.source_ref("character", self.character.pk).as_dict()
        foe = bridge.source_ref("foe", self.foe.pk).as_dict()
        pet = bridge.source_ref("pet", self.pet.pk).as_dict()
        cases = (
            # (context, expression, ext)
            # Taflor 0.10 passes an empty context.
            ({}, "4d6+1", {"minimum": 5, "can_crit": True}),
            (sent(minimum=1), "4d6+1", {"minimum": 5, "can_crit": True}),
            (sent(character, minimum=1), "4d6+1", {"minimum": 4, "can_crit": True}),
            (sent(foe, minimum=9), "4d6+1", {"minimum": 5, "can_crit": True}),
            (sent(pet), "4d6+1", {"minimum": 5, "can_crit": True}),
            # Burst fire rules crits out, and a d20 cannot crit whatever is sent.
            (sent(character, can_crit=False), "2d6", {"minimum": 4, "can_crit": False}),
            (sent(can_crit=True), "1d20", {"minimum": 5, "can_crit": False}),
        )
        for context, expression, ext in cases:
            with self.subTest(context=context, expression=expression):
                result = system.evaluate(
                    system.parse(expression), context, random.Random(4)
                )
                self.assertEqual(result.ext, {"phasesix": ext})
        # A forged minimum of 1 changes no class: one die of 1 fails.
        result = system.evaluate(system.parse("1d6"), sent(minimum=1), ScriptedRng(1))
        self.assertEqual(result.classes, ["fail"])

    def test_evaluate_gives_a_roll_result_the_core_can_send(self):
        system = self.host.dice_system(self.table)
        rng = random.Random(4)
        result = system.evaluate(system.parse("4d6+1"), {}, rng)
        self.assertIsInstance(result, RollResult)
        self.assertEqual(result.ext, {"phasesix": {"minimum": 5, "can_crit": True}})
        self.assertEqual(sum(face.value for face in result.dice) + 1, result.total)
        with mock.patch("taflor_server.protocol.group_send"):
            message = api.broadcast_roll(self.table, result, self.gm)
        self.assertEqual(message["ext"], result.ext)
        self.assertEqual(message["classes"], result.classes)

    @translation.override("en")
    def test_initiative_by_the_tokens_source(self):
        system = self.host.dice_system(self.table)
        foe_token = make_token(self.table, "Wolf", foe=self.foe)
        pet_token = make_token(self.table, "Hound", character_foe=self.pet)
        character_token = make_token(self.table, "PC", character=self.character)
        loose = api.create_object(self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0})
        dexterity = InitiativeSpec("3d6", (3, 3), label="Initiative (Dexterity d6)")
        self.assertEqual(system.initiative(None, foe_token), dexterity)
        self.assertEqual(system.initiative(None, pet_token), dexterity)
        # No quickness row: one die.
        self.assertEqual(system.initiative(None, character_token).expression, "1d6")
        self.assertIsNone(system.initiative(None, loose))
        self.campaign.roll_on_site = False
        system = dice_system.PhaseSixDice(self.campaign)
        self.assertEqual(
            system.initiative(None, foe_token), InitiativeSpec(manual=True)
        )

    def test_a_table_roll_counts_for_the_campaigns_character_and_pet(self):
        log = self.host.roll_log(self.table)
        entry = {"roll_id": "r1", "at": 1, "dice": [], "ext": {}}
        for actor, character, pet in (
            (bridge.source_ref("character", self.character.pk), self.character, None),
            (bridge.source_ref("pet", self.pet.pk), self.character, self.pet),
            (bridge.source_ref("foe", self.foe.pk), None, None),
            (None, None, None),
        ):
            with self.subTest(actor=actor):
                roll = log.record(None, self.table, self.gm, actor, None, "all", entry)
                self.assertEqual((roll.character, roll.character_foe), (character, pet))
        stranger = Character.objects.create(
            name="Elsewhere",
            created_by=self.stranger,
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )
        roll = log.record(
            None,
            self.table,
            self.gm,
            bridge.source_ref("character", stranger.pk),
            None,
            "all",
            entry,
        )
        self.assertIsNone(roll.character)


@mock.patch("apps.campaigns.consumers._send_to_discord")
@mock.patch("apps.campaigns.consumers._send_to_channel")
@mock.patch("taflor_server.protocol.group_send")
class SheetRollTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        HostDiceTests.setUpTestData.__func__(cls)

    def roll(self, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            return send_roll(
                kwargs.pop("character_id", self.character.pk),
                kwargs.pop("roll_string", "3d6"),
                kwargs.pop("header", "Shooting"),
                kwargs.pop("description", ""),
                user=kwargs.pop("user", self.player),
                **kwargs,
            )

    def test_a_sheet_roll_lands_on_the_characters_token_and_is_logged_once(
        self, group_send, *_
    ):
        token = make_token(self.table, "PC", character=self.character)
        roll = self.roll(
            minimum_roll=4, can_crit=False, header="**Aim**", description="*Steady*hand"
        )
        roll.refresh_from_db()
        sent = sent_messages(group_send)
        gm_message = sent[self.table.gm_group][0]
        # The sheet's Markdown is for the campaign page; the table shows plain text.
        self.assertEqual(
            (gm_message["header"], gm_message["description"]), ("Aim", "Steady hand")
        )
        self.assertEqual(gm_message["token_id"], str(token.pk))
        self.assertEqual(gm_message["roller"], "Player character")
        self.assertEqual(gm_message["actor"], token.source)
        self.assertEqual(
            gm_message["ext"], {"phasesix": {"minimum": 4, "can_crit": False}}
        )
        self.assertEqual(roll.entry["roll_id"], gm_message["roll_id"])
        self.assertNotIn("hidden", roll.entry)
        # The campaign page keeps the dice highest first; the table has them in throw order.
        values = roll.get_dice_list()
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(
            sorted(roll_log.dice.die_values(roll.entry["dice"]), reverse=True), values
        )
        self.assertEqual(roll.entry["total"], roll.get_sum())
        # The history gives the stored entry, not a second one.
        page = roll_log.history(self.campaign, None, 10)
        self.assertEqual(page["records"], [roll.entry])

    def test_a_hidden_tokens_roll_names_nobody_to_players(self, group_send, *_):
        token = make_token(self.table, "PC", character=self.character)
        token.hidden = True
        token.save(update_fields=["hidden"])
        roll = self.roll()
        sent = sent_messages(group_send)
        players = sent[self.table.players_group][0]
        self.assertIsNone(players["roller"])
        self.assertIsNone(players["actor"])
        self.assertEqual(sent[self.table.gm_group][0]["roller"], "Player character")
        self.assertTrue(roll.entry["hidden"])

    def test_a_visible_token_on_another_table_names_the_roller_there(
        self, group_send, *_
    ):
        hidden = make_token(self.table, "PC", character=self.character)
        hidden.hidden = True
        hidden.save(update_fields=["hidden"])
        second = make_table(self.campaign, "Cellar")
        visible = make_token(second, "PC", character=self.character)
        roll = self.roll()
        sent = sent_messages(group_send)
        self.assertIsNone(sent[self.table.players_group][0]["roller"])
        there = sent[second.players_group][0]
        self.assertEqual(there["roller"], "Player character")
        self.assertEqual(there["token_id"], str(visible.pk))
        # The history keeps the roller from every table's players.
        self.assertTrue(roll.entry["hidden"])

    def test_every_table_gets_the_roll_and_a_foe_roll_lands_on_its_token(
        self, group_send, *_
    ):
        second = make_table(self.campaign, "Cellar")
        foe_token = make_token(second, "Wolf", foe=self.foe)
        roll = self.roll(
            character_id=None,
            campaign_id=self.campaign.pk,
            header="Wolf: Bite",
            user=self.gm,
            token_id=str(foe_token.pk),
        )
        sent = sent_messages(group_send)
        on_first = sent[self.table.gm_group][0]
        on_second = sent[second.gm_group][0]
        self.assertNotIn("token_id", on_first)
        self.assertEqual(on_second["token_id"], str(foe_token.pk))
        self.assertIsNone(on_first["roller"])
        # One roll on every table: one roll_id, the stored entry's.
        self.assertEqual(on_first["roll_id"], on_second["roll_id"])
        self.assertEqual(roll.entry["roll_id"], on_second["roll_id"])
        # A foe token of another campaign, a pet's token for a roll that isn't the pet's
        # and a malformed id land nowhere.
        group_send.reset_mock()
        for token_id in (
            str(make_token(self.master_table, foe=self.foe).pk),
            str(make_token(self.table, character_foe=self.pet).pk),
            "nope",
        ):
            with self.subTest(token_id=token_id):
                self.roll(
                    character_id=None,
                    campaign_id=self.campaign.pk,
                    user=self.gm,
                    token_id=token_id,
                )
                for messages in sent_messages(group_send).values():
                    self.assertTrue(all("token_id" not in m for m in messages))

    def test_a_hidden_wolfs_panel_rolls_on_that_wolf(
        self, group_send, send_to_channel, send_to_discord
    ):
        Campaign.objects.filter(pk=self.campaign.pk).update(
            discord_integration=True,
            discord_webhook_url="https://discord.example/api/webhooks/1/token",
        )
        hidden = make_token(self.table, "Wolf 1", foe=self.foe)
        hidden.hidden = True
        hidden.save(update_fields=["hidden"])
        make_token(self.table, "Wolf 2", foe=self.foe)
        roll = self.roll(
            character_id=None,
            campaign_id=self.campaign.pk,
            header="Wolf: Bite",
            user=self.gm,
            token_id=str(hidden.pk),
        )
        sent = sent_messages(group_send)
        self.assertEqual(sent[self.table.gm_group][0]["token_id"], str(hidden.pk))
        players = sent[self.table.players_group][0]
        self.assertIsNone(players["token_id"])
        self.assertIsNone(players["actor"])
        self.assertTrue(roll.entry["hidden"])

        # Nor does the header name the hidden foe, at the table, on the campaign
        # page, in the saved roll (its history) and on Discord. A visible one's
        # keeps its name.
        def headers():
            return (
                sent_messages(group_send)[self.table.players_group][-1]["header"],
                send_to_channel.call_args.args[1].header,
                Roll.objects.latest("pk").header,
                send_to_discord.call_args.args[0].header,
            )

        self.assertEqual(roll.entry["header"], "Bite")
        self.assertEqual(headers(), ("Bite",) * 4)
        visible = make_token(self.table, "Wolf 3", foe=self.foe)
        self.roll(
            character_id=None,
            campaign_id=self.campaign.pk,
            header="Wolf: Bite",
            user=self.gm,
            token_id=str(visible.pk),
        )
        self.assertEqual(headers(), ("Wolf: Bite",) * 4)

    def test_a_campaign_without_tables_keeps_its_roll_off_the_tables(
        self, group_send, *_
    ):
        other = Campaign.objects.create(
            name="No tables",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        # No game at all: no entry.
        roll = self.roll(character_id=None, campaign_id=other.pk, user=self.gm)
        self.assertIsNone(Roll.objects.get(pk=roll.pk).entry)
        # A game without tables: the entry is kept, nothing is sent.
        bridge.game_for(other)
        roll = self.roll(character_id=None, campaign_id=other.pk, user=self.gm)
        self.assertEqual(Roll.objects.get(pk=roll.pk).entry["total"], roll.get_sum())
        group_send.assert_not_called()

    def test_real_dice_roll_nothing(self, group_send, *_):
        self.campaign.roll_on_site = False
        self.campaign.save(update_fields=["roll_on_site"])
        self.assertIsNone(self.roll())
        self.assertFalse(Roll.objects.exists())
        group_send.assert_not_called()


@mock.patch("apps.campaigns.consumers._send_to_channel")
@mock.patch("taflor_server.protocol.group_send")
@mock.patch("apps.campaigns.consumers.requests.post")
class TableRollDiscordTests(TestCase):
    """Rolls made at a table reach the campaign's Discord as the sheet's rolls do."""

    @classmethod
    def setUpTestData(cls):
        HostDiceTests.setUpTestData.__func__(cls)
        Campaign.objects.filter(pk=cls.campaign.pk).update(
            discord_integration=True,
            discord_webhook_url="https://discord.example/api/webhooks/1/token",
        )
        cls.campaign.refresh_from_db()

    def evaluate(self):
        system = PhaseSixHost().dice_system(self.table)
        return system.evaluate(system.parse("3d6+1"), {}, random.Random(3))

    def table_roll(self, user, token=None, actor=None, header="", initiative=False):
        result = self.evaluate()
        with self.captureOnCommitCallbacks(execute=True):
            api.broadcast_roll(
                self.table,
                result,
                user,
                name=token.name if token is not None else None,
                header=header,
                token=token,
                actor=actor,
                record=True,
                initiative=initiative,
            )
        return Roll.objects.latest("pk"), result

    def posted(self, post):
        (call,) = post.call_args_list
        return call.kwargs["json"]

    def test_a_tray_roll_for_a_character_goes_to_discord(self, post, *_):
        actor = bridge.source_ref("character", self.character.pk)
        roll, result = self.table_roll(self.player, actor=actor, header="Shooting")

        self.assertEqual(roll.character, self.character)
        sent = self.posted(post)
        self.assertEqual(post.call_args.args[0], self.campaign.discord_webhook_url)
        self.assertEqual(sent["username"], self.character.name)
        dice_list = ", ".join(str(v) for v in roll.get_dice_list())
        self.assertEqual(
            sent["content"], f"**Shooting** {dice_list}+1 = {result.total}"
        )
        self.assertIn("avatar_url", sent)

    @translation.override("en")
    def test_initiative_rolls_of_a_foe_and_a_pet_name_their_token(self, post, *_):
        wolf = make_token(self.table, "Wolf", foe=self.foe)
        self.table_roll(self.gm, token=wolf, header="Initiative", initiative=True)
        sent = self.posted(post)
        self.assertEqual(sent["username"], self.campaign.name)
        self.assertTrue(sent["content"].startswith("**Wolf: Initiative** "))

        post.reset_mock()
        hound = make_token(self.table, "Hound", character_foe=self.pet)
        roll, _result = self.table_roll(
            self.player, token=hound, header="Initiative", initiative=True
        )
        self.assertEqual(roll.character_foe, self.pet)
        sent = self.posted(post)
        self.assertEqual(sent["username"], self.character.name)
        self.assertTrue(sent["content"].startswith("**Hound: Initiative** "))
        # The stored roll keeps the table's header.
        roll.refresh_from_db()
        self.assertEqual(roll.header, "Initiative")

    def test_a_roll_for_a_hidden_token_stays_off_discord(self, post, *_):
        wolf = make_token(self.table, "Wolf", foe=self.foe)
        api.update_object(self.table, wolf.pk, {"hidden": True})
        wolf.refresh_from_db()
        roll, _result = self.table_roll(
            self.gm, token=wolf, header="Initiative", initiative=True
        )
        self.assertTrue(roll.entry["hidden"])
        post.assert_not_called()

    def test_a_discord_failure_keeps_the_roll(self, post, *_):
        post.side_effect = ConnectionError("Discord is down")
        with self.assertLogs("apps.campaigns.consumers", "ERROR"):
            roll, _result = self.table_roll(self.gm, header="Luck")
        self.assertEqual(roll.header, "Luck")
        self.assertTrue(Roll.objects.filter(pk=roll.pk).exists())
        # Not even an error of the sender itself breaks the roll.
        with (
            mock.patch(
                "apps.campaigns.consumers._send_to_discord",
                side_effect=RuntimeError("broken"),
            ),
            # A robust on-commit callback: Django logs the error.
            self.assertLogs("django", "ERROR"),
        ):
            roll, _result = self.table_roll(self.gm, header="Again")
        self.assertEqual(roll.header, "Again")

    def test_record_queues_the_post_and_never_posts_itself(self, post, *_):
        hound = make_token(self.table, "Hound", character_foe=self.pet)
        with mock.patch(
            "apps.campaigns.tasks.post_roll_to_discord.apply_async"
        ) as queue:
            roll, _result = self.table_roll(
                self.player, token=hound, header="Initiative", initiative=True
            )
        # Without retries: a dead broker must not hold up each roll.
        queue.assert_called_once_with((roll.pk, "Hound: Initiative"), retry=False)
        post.assert_not_called()

        # Before the commit nothing is queued at all.
        result = self.evaluate()
        with mock.patch(
            "apps.campaigns.tasks.post_roll_to_discord.apply_async"
        ) as queue:
            api.broadcast_roll(self.table, result, self.gm, record=True)
            queue.assert_not_called()
        post.assert_not_called()

    def test_a_broker_error_is_swallowed(self, post, *_):
        with (
            mock.patch(
                "apps.campaigns.tasks.post_roll_to_discord.apply_async",
                side_effect=OperationalError("no broker"),
            ),
            # A robust on-commit callback: Django logs the error.
            self.assertLogs("django", "ERROR"),
        ):
            roll, _result = self.table_roll(self.gm, header="Luck")
        self.assertTrue(Roll.objects.filter(pk=roll.pk, header="Luck").exists())
        post.assert_not_called()

    def test_a_roll_that_cannot_be_logged_still_shows(self, post, group_send, *_):
        before = Roll.objects.count()
        with (
            mock.patch.object(
                Roll.objects, "create", side_effect=DatabaseError("disk full")
            ),
            self.assertLogs("apps.table_phasesix.roll_log", "ERROR"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.broadcast_roll(
                self.table, self.evaluate(), self.gm, header="Luck", record=True
            )
        self.assertEqual(Roll.objects.count(), before)
        # Taflor broadcast the dice all the same.
        rolled = [
            message
            for message in sent_messages(group_send).get(self.table.gm_group, [])
            if message["type"] == "dice.rolled"
        ]
        self.assertEqual([message["header"] for message in rolled], ["Luck"])
        post.assert_not_called()

    def test_a_campaign_without_the_integration_posts_nothing(self, post, *_):
        Campaign.objects.filter(pk=self.campaign.pk).update(discord_integration=False)
        roll, _result = self.table_roll(self.gm, header="Luck")
        self.assertEqual(roll.header, "Luck")
        post.assert_not_called()

    def test_a_sheet_roll_on_two_tables_goes_to_discord_once(self, post, *_):
        make_table(self.campaign, "Second table")
        with self.captureOnCommitCallbacks(execute=True):
            send_roll(self.character.pk, "3d6", "Shooting", "")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.posted(post)["username"], self.character.name)
