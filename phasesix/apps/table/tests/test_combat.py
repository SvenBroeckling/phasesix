"""The combat tracker: permissions, order, turns, hidden tokens and initiative rolls."""

from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import translation

from apps.campaigns.models import Roll
from apps.characters.models import Character
from apps.rules.models import Foe, FoeType
from apps.table import combat
from apps.table.models import Combat, Combatant, TableObject
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    receive_until,
)


def fixed_roll(*values):
    return patch(
        "apps.campaigns.consumers.roll",
        return_value={"list": list(values), "modifier": 0},
    )


def create_combat_world(test):
    """The table world plus tokens: two PCs, an NPC, a foe, a hidden foe, a plain one."""
    create_table_world(test)
    character = test.character
    test.other_character = Character.objects.get(created_by=test.other_player)
    test.npc = Character.objects.create(
        name="Ferryman",
        created_by=test.gm,
        plot=test.campaign.get_or_create_plot(),
        lineage=character.lineage,
        pronoun=character.pronoun,
        currency_map=character.currency_map,
    )
    foe = Foe.objects.create(
        name_en="Wolf", dexterity=3, type=FoeType.objects.create(name_en="Beasts")
    )
    test.wolf = foe

    def token(name, **fields):
        return TableObject.objects.create(
            table=test.table, kind=TableObject.KIND_TOKEN, name=name, **fields
        )

    test.pc = token("Player character", character=character)
    test.other_pc = token("Other character", character=test.other_character)
    test.npc_token = token("Ferryman", character=test.npc)
    test.wolf_token = token("Wolf", foe=foe)
    test.hidden_wolf = token("Hidden wolf", foe=foe, hidden=True)
    test.plain = token("Statue")
    test.note = TableObject.objects.create(
        table=test.table, kind=TableObject.KIND_NOTE, name="Note"
    )


def ids(*tokens):
    return [str(token.pk) for token in tokens]


@patch("apps.campaigns.consumers._send_to_channel")
@patch("apps.table.protocol.group_send")
class CombatTests(TestCase):
    def setUp(self):
        create_combat_world(self)

    def run_on_commit(self, function, *args):
        with self.captureOnCommitCallbacks(execute=True):
            return function(*args)

    def add(self, *tokens, user=None, is_gm=True):
        self.run_on_commit(combat.add, self.table, ids(*tokens), user or self.gm, is_gm)

    def initiative(self, token, value, user=None, is_gm=True):
        self.run_on_commit(
            combat.set_initiative,
            self.table,
            {"token_id": str(token.pk), "value": value},
            user or self.gm,
            is_gm,
        )

    def combatant(self, token):
        return Combatant.objects.get(token=token)

    def snapshot(self, for_gm=True):
        return combat.snapshot(combat.get_combat(self.table), for_gm)

    def order(self, for_gm=True):
        return [c["token_id"] for c in self.snapshot(for_gm)["combatants"]]

    def last_sent(self, group_send, group):
        sent = [
            call.args[1]
            for call in group_send.call_args_list
            if call.args[0] == group and call.args[1]["type"] == "combat"
        ]
        return sent[-1]["combat"] if sent else "nothing"

    # Permissions

    def test_the_gm_adds_any_token_and_creates_the_combat(self, group_send, _):
        self.add(self.pc, self.wolf_token, self.hidden_wolf)

        self.assertEqual(
            self.snapshot(),
            {
                "round": 1,
                "started": False,
                "active": None,
                "combatants": [
                    {"token_id": token_id, "initiative": None, "rolled": False}
                    for token_id in ids(self.pc, self.wolf_token, self.hidden_wolf)
                ],
            },
        )
        self.assertEqual(
            self.last_sent(group_send, self.table.gm_group), self.snapshot()
        )
        self.assertEqual(
            [
                c["token_id"]
                for c in self.last_sent(group_send, self.table.players_group)[
                    "combatants"
                ]
            ],
            ids(self.pc, self.wolf_token),
        )

    def test_players_add_and_remove_only_the_tokens_they_control(self, *_):
        self.add(self.pc, user=self.player, is_gm=False)
        self.assertEqual(self.order(), ids(self.pc))

        for token in (self.other_pc, self.wolf_token, self.hidden_wolf, self.note):
            with self.subTest(token=token.name), self.assertRaises(ProtocolError):
                self.add(token, user=self.player, is_gm=False)
        with self.assertRaises(ProtocolError):
            self.run_on_commit(
                combat.remove, self.table, ids(self.pc), self.other_player, False
            )
        self.run_on_commit(combat.remove, self.table, ids(self.pc), self.player, False)
        self.assertEqual(self.order(), [])

    def test_strangers_and_players_may_not_run_the_combat(self, *_):
        self.add(self.pc, self.wolf_token)
        for function, args in (
            (combat.begin, (self.table, False)),
            (combat.end, (self.table, False)),
            (combat.activate, (self.table, str(self.pc.pk), False)),
            (combat.step, (self.table, -1, self.player, False)),
        ):
            with self.subTest(function=function.__name__):
                with self.assertRaises(ProtocolError):
                    function(*args)
        with self.assertRaises(ProtocolError):
            combat.combatants_to_roll(self.table, {"who": "npcs"}, self.player, False)
        with self.assertRaises(ProtocolError):
            self.initiative(self.pc, 9, user=self.stranger, is_gm=False)
        self.initiative(self.pc, 9, user=self.player, is_gm=False)
        self.assertEqual(self.combatant(self.pc).initiative, 9)

    def test_adding_a_present_token_again_is_ignored(self, *_):
        self.add(self.pc)
        self.add(self.pc, self.wolf_token)
        self.assertEqual(self.order(), ids(self.pc, self.wolf_token))

    def test_bad_input_is_refused(self, *_):
        for token_ids in (None, [], "x", ["no-uuid"], [{"id": 1}]):
            with self.subTest(token_ids=token_ids), self.assertRaises(ProtocolError):
                combat.add(self.table, token_ids, self.gm, True)
        self.add(self.pc)
        for value in (1000, -100, "5", 2.5, True, None):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                self.initiative(self.pc, value)
        with self.assertRaises(ProtocolError):
            self.initiative(self.wolf_token, 5)
        with self.assertRaises(ProtocolError):
            combat.step(self.table, 1, self.gm, True)

    # Order

    def test_the_order_is_initiative_then_tiebreak_unrolled_last(self, *_):
        self.add(self.pc, self.other_pc, self.wolf_token, self.plain)
        Combatant.objects.filter(token=self.pc).update(tiebreak=1000)
        Combatant.objects.filter(token=self.other_pc).update(tiebreak=3000)
        self.initiative(self.pc, 8)
        self.initiative(self.other_pc, 8)
        self.initiative(self.wolf_token, 12)
        # Join order until it starts.
        self.assertEqual(
            self.order(), ids(self.pc, self.other_pc, self.wolf_token, self.plain)
        )

        self.run_on_commit(combat.begin, self.table, True)

        snapshot = self.snapshot()
        self.assertTrue(snapshot["started"])
        self.assertEqual(snapshot["round"], 1)
        self.assertEqual(snapshot["active"], str(self.wolf_token.pk))
        self.assertEqual(
            self.order(), ids(self.wolf_token, self.other_pc, self.pc, self.plain)
        )

    def test_the_tiebreak_follows_quickness_and_dexterity(self, *_):
        with patch.object(Character, "get_attribute_value", return_value=4):
            self.assertGreaterEqual(combat.tiebreak(self.pc), 4000)
        self.assertGreaterEqual(combat.tiebreak(self.wolf_token), 3000)
        self.assertLess(combat.tiebreak(self.wolf_token), 4000)
        self.assertLess(combat.tiebreak(self.plain), 1000)

    def test_the_combat_begins_once_the_last_initiative_is_in(self, *_):
        self.add(self.pc, self.wolf_token)
        self.initiative(self.pc, 4)
        self.assertFalse(self.snapshot()["started"])

        self.initiative(self.wolf_token, 9)

        snapshot = self.snapshot()
        self.assertTrue(snapshot["started"])
        self.assertEqual(snapshot["active"], str(self.wolf_token.pk))
        self.assertEqual(self.order(), ids(self.wolf_token, self.pc))

    def test_late_joiners_go_last_until_they_roll(self, *_):
        self.add(self.pc, self.wolf_token)
        self.initiative(self.pc, 4)
        self.initiative(self.wolf_token, 9)
        self.run_on_commit(combat.step, self.table, 1, self.gm, True)
        self.run_on_commit(combat.step, self.table, 1, self.gm, True)

        self.add(self.other_pc, self.npc_token)

        self.assertEqual(self.combatant(self.other_pc).joined_round, 2)
        self.assertEqual(
            self.order(), ids(self.wolf_token, self.pc, self.other_pc, self.npc_token)
        )
        self.initiative(self.npc_token, 6)
        self.assertEqual(
            self.order(), ids(self.wolf_token, self.npc_token, self.pc, self.other_pc)
        )
        self.assertEqual(self.snapshot()["active"], str(self.wolf_token.pk))

    # Turns

    def started(self, *tokens):
        self.add(*tokens)
        for value, token in enumerate(reversed(tokens), start=1):
            self.initiative(token, value)

    def test_next_and_prev_wrap_and_count_rounds(self, *_):
        self.started(self.pc, self.wolf_token, self.npc_token)

        def step(direction):
            self.run_on_commit(combat.step, self.table, direction, self.gm, True)
            snapshot = self.snapshot()
            return snapshot["active"], snapshot["round"]

        pc, wolf, npc = ids(self.pc, self.wolf_token, self.npc_token)
        self.assertEqual(step(-1), (npc, 1))
        self.assertEqual(step(1), (pc, 2))
        self.assertEqual(step(1), (wolf, 2))
        self.assertEqual(step(1), (npc, 2))
        self.assertEqual(step(1), (pc, 3))
        self.assertEqual(step(-1), (npc, 2))
        self.assertEqual(step(-1), (wolf, 2))

    def test_the_active_player_may_end_their_turn(self, *_):
        self.started(self.pc, self.other_pc)

        with self.assertRaises(ProtocolError):
            combat.step(self.table, 1, self.other_player, False)
        with self.assertRaises(ProtocolError):
            combat.step(self.table, -1, self.player, False)
        self.run_on_commit(combat.step, self.table, 1, self.player, False)

        self.assertEqual(self.snapshot()["active"], str(self.other_pc.pk))
        with self.assertRaises(ProtocolError):
            combat.step(self.table, 1, self.player, False)

    def test_the_gm_hands_the_turn_to_anyone(self, *_):
        self.started(self.pc, self.wolf_token, self.npc_token)
        self.run_on_commit(combat.activate, self.table, str(self.npc_token.pk), True)
        self.assertEqual(self.snapshot()["active"], str(self.npc_token.pk))
        with self.assertRaises(ProtocolError):
            combat.activate(self.table, str(self.plain.pk), True)

    def test_removing_the_active_combatant_hands_the_turn_on(self, *_):
        self.started(self.pc, self.wolf_token, self.npc_token)
        self.run_on_commit(combat.remove, self.table, ids(self.pc), self.gm, True)
        self.assertEqual(self.snapshot()["active"], str(self.wolf_token.pk))

        self.run_on_commit(combat.activate, self.table, str(self.npc_token.pk), True)
        self.run_on_commit(
            combat.remove, self.table, ids(self.npc_token), self.gm, True
        )
        snapshot = self.snapshot()
        self.assertEqual(
            (snapshot["active"], snapshot["round"]), (ids(self.wolf_token)[0], 2)
        )

        self.run_on_commit(
            combat.remove, self.table, ids(self.wolf_token), self.gm, True
        )
        snapshot = self.snapshot()
        self.assertEqual((snapshot["active"], snapshot["combatants"]), (None, []))
        self.assertTrue(Combat.objects.filter(table=self.table).exists())

    def test_end_deletes_the_combat(self, group_send, _):
        self.started(self.pc, self.wolf_token)
        self.run_on_commit(combat.end, self.table, True)
        self.assertFalse(Combat.objects.exists())
        self.assertIsNone(self.last_sent(group_send, self.table.gm_group))
        self.assertIsNone(self.last_sent(group_send, self.table.players_group))

    # Hidden tokens

    def test_players_never_see_hidden_combatants(self, *_):
        self.started(self.pc, self.hidden_wolf, self.wolf_token)

        self.assertEqual(self.order(for_gm=False), ids(self.pc, self.wolf_token))
        self.assertEqual(self.snapshot(for_gm=False)["active"], str(self.pc.pk))
        self.run_on_commit(combat.step, self.table, 1, self.gm, True)
        self.assertEqual(self.snapshot(for_gm=False)["active"], "hidden")
        self.assertEqual(self.snapshot()["active"], str(self.hidden_wolf.pk))

    def test_rolling_for_npcs_skips_pcs_rolled_and_sourceless_tokens(self, *_):
        self.add(self.pc, self.npc_token, self.wolf_token, self.hidden_wolf, self.plain)
        self.initiative(self.wolf_token, 3)

        combatants = combat.combatants_to_roll(
            self.table, {"who": "npcs"}, self.gm, True
        )

        self.assertEqual(
            [c.token for c in combatants], [self.npc_token, self.hidden_wolf]
        )


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
@patch("apps.campaigns.consumers._send_to_channel")
class CombatSocketTests(TransactionTestCase):
    def setUp(self):
        create_combat_world(self)
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        state = await socket.receive_json_from()
        return socket, state

    async def drain(self, socket, until):
        """The messages the socket gets until ``until(messages)`` holds, then
        any that follow within 0.2 s (see ``receive_until``)."""
        return await receive_until(socket, until)

    def count(self, message_type, number):
        return lambda messages: len(self.of_type(messages, message_type)) >= number

    def of_type(self, messages, message_type):
        return [m for m in messages if m["type"] == message_type]

    async def test_state_carries_the_combat(self, _):
        gm, state = await self.join(self.gm)
        self.assertIsNone(state["combat"])
        await gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.hidden_wolf)}
        )
        await self.drain(gm, self.count("combat", 1))

        _player, state = await self.join(self.player)

        self.assertEqual(
            state["combat"],
            {
                "round": 1,
                "started": False,
                "active": None,
                "combatants": [
                    {"token_id": str(self.pc.pk), "initiative": None, "rolled": False}
                ],
            },
        )

    async def test_a_stranger_cannot_join_and_a_player_is_refused(self, _):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        await database_sync_to_async(self.campaign.save)()
        socket.scope["user"] = self.stranger
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.assertEqual(
            await socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )
        await socket.disconnect()

        player, _state = await self.join(self.player)
        await player.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.wolf_token)}
        )
        await player.send_json_to({"type": "combat.end"})
        errors = self.of_type(await self.drain(player, self.count("error", 2)), "error")
        self.assertEqual(
            [e["message"] for e in errors],
            ["not allowed to act for this token", "only the game master may do this"],
        )

    async def test_rolls_go_through_the_dice_and_are_stored(self, send_to_channel):
        """Every roll is public, a hidden token's too; players just get no anchor for it."""
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        await gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.hidden_wolf)}
        )
        await self.drain(gm, self.count("combat", 1))
        await self.drain(player, self.count("combat", 1))

        with fixed_roll(5, 3):
            await player.send_json_to(
                {"type": "combat.roll", "token_ids": ids(self.pc)}
            )
            player_messages = await self.drain(player, self.count("combat", 1))
        await self.drain(gm, self.count("combat", 1))
        with fixed_roll(17):
            await gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            gm_messages = await self.drain(gm, self.count("combat", 1))
        player_messages += await self.drain(player, self.count("combat", 1))

        rolls = self.of_type(player_messages, "dice.rolled")
        self.assertEqual(
            [(r["initiative"], r["token_id"], r["total"]) for r in rolls],
            [(True, str(self.pc.pk), 8), (True, None, 17)],
        )
        self.assertEqual(rolls[0]["header"], "Initiative")
        self.assertNotIn("batch", rolls[0])
        gm_rolls = self.of_type(gm_messages, "dice.rolled")
        self.assertEqual(
            [(r["token_id"], r["total"]) for r in gm_rolls],
            [(str(self.hidden_wolf.pk), 17)],
        )
        last = self.of_type(player_messages, "combat")[-1]["combat"]
        self.assertTrue(last["started"])
        self.assertEqual(last["active"], "hidden")
        self.assertEqual(
            last["combatants"],
            [{"token_id": str(self.pc.pk), "initiative": 8, "rolled": True}],
        )
        wolf = await Combatant.objects.aget(token=self.hidden_wolf)
        self.assertEqual(wolf.initiative, 17)
        self.assertEqual(
            sorted([r.header async for r in Roll.objects.all()]),
            ["Initiative", "Wolf: Initiative"],
        )
        self.assertEqual(send_to_channel.call_count, 2)
        character = await Character.objects.aget(pk=self.character.pk)
        self.assertEqual(character.latest_initiative, 8)

    async def test_the_rolls_of_one_request_share_a_batch(self, _):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        await gm.send_json_to(
            {
                "type": "combat.add",
                "token_ids": ids(self.npc_token, self.wolf_token, self.hidden_wolf),
            }
        )
        await self.drain(gm, self.count("combat", 1))
        await self.drain(player, self.count("combat", 1))

        with fixed_roll(4):
            await gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            gm_messages = await self.drain(gm, self.count("combat", 3))
        player_messages = await self.drain(player, self.count("combat", 3))
        gm_rolls = self.of_type(gm_messages, "dice.rolled")
        player_rolls = self.of_type(player_messages, "dice.rolled")

        batches = {r["batch"] for r in gm_rolls}
        self.assertEqual(len(gm_rolls), 3)
        self.assertEqual(len(batches), 1)
        self.assertEqual(
            [(r["token_id"], r["batch"]) for r in player_rolls],
            [
                (str(self.npc_token.pk), *batches),
                (str(self.wolf_token.pk), *batches),
                (None, *batches),
            ],
        )

    async def test_real_dice_ask_for_a_manual_entry(self, _):
        self.campaign.roll_on_site = False
        await self.campaign.asave()
        player, _state = await self.join(self.player)
        await player.send_json_to({"type": "combat.add", "token_ids": ids(self.pc)})
        await self.drain(player, self.count("combat", 1))

        await player.send_json_to({"type": "combat.roll", "token_ids": ids(self.pc)})
        messages = await self.drain(player, self.count("error", 1))

        self.assertEqual(
            self.of_type(messages, "error"),
            [
                {
                    "type": "error",
                    "message": "Roll your dice and enter the result",
                    "code": "combat.manual",
                }
            ],
        )
        self.assertEqual(await Roll.objects.acount(), 0)
        await player.send_json_to(
            {"type": "combat.set_initiative", "token_id": str(self.pc.pk), "value": 7}
        )
        messages = await self.drain(player, self.count("combat", 1))
        combat_message = self.of_type(messages, "combat")[-1]
        self.assertEqual(combat_message["combat"]["combatants"][0]["initiative"], 7)
        self.assertTrue(combat_message["combat"]["started"])

    async def test_real_dice_switched_on_while_connected_ask_for_a_manual_entry(
        self, _
    ):
        player, _state = await self.join(self.player)
        await player.send_json_to({"type": "combat.add", "token_ids": ids(self.pc)})
        await self.drain(player, self.count("combat", 1))
        # The socket loaded the campaign at connect; the GM switches later.
        self.campaign.roll_on_site = False
        await self.campaign.asave()

        await player.send_json_to({"type": "combat.roll", "token_ids": ids(self.pc)})
        errors = self.of_type(await self.drain(player, self.count("error", 1)), "error")

        self.assertEqual([e.get("code") for e in errors], ["combat.manual"])
        self.assertEqual(await Roll.objects.acount(), 0)

    async def test_deleting_the_active_token_hands_the_turn_on(self, _):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        await gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.wolf_token, self.pc)}
        )
        for token, value in ((self.wolf_token, 9), (self.pc, 2)):
            await gm.send_json_to(
                {
                    "type": "combat.set_initiative",
                    "token_id": str(token.pk),
                    "value": value,
                }
            )
        await self.drain(gm, self.count("combat", 3))
        await self.drain(player, self.count("combat", 3))

        await gm.send_json_to({"type": "object.delete", "id": str(self.wolf_token.pk)})

        messages = await self.drain(player, self.count("combat", 1))
        last = self.of_type(messages, "combat")[-1]["combat"]
        self.assertEqual(last["active"], str(self.pc.pk))
        self.assertEqual([c["token_id"] for c in last["combatants"]], [str(self.pc.pk)])

    async def test_hiding_a_combatant_resends_the_players_snapshot(self, _):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        await gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.wolf_token)}
        )
        await self.drain(gm, self.count("combat", 1))
        await self.drain(player, self.count("combat", 1))

        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.wolf_token.pk),
                "patch": {"hidden": True},
            }
        )
        hidden = self.of_type(
            await self.drain(player, self.count("combat", 1)), "combat"
        )
        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.wolf_token.pk),
                "patch": {"hidden": False},
            }
        )
        shown = self.of_type(
            await self.drain(player, self.count("combat", 1)), "combat"
        )

        self.assertEqual(
            [c["token_id"] for c in hidden[-1]["combat"]["combatants"]],
            ids(self.pc),
        )
        self.assertEqual(
            [c["token_id"] for c in shown[-1]["combat"]["combatants"]],
            ids(self.pc, self.wolf_token),
        )

    async def test_errors_are_translated(self, _):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"de")],
        )
        socket.scope["user"] = self.gm
        await socket.connect()
        self.sockets.append(socket)
        await socket.receive_json_from()
        await socket.send_json_to({"type": "combat.next"})
        error = await socket.receive_json_from()
        with translation.override("de"):
            self.assertEqual(error["message"], "Es läuft kein Kampf")
