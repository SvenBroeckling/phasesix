"""Dice placed on the table: their data, ``die.set`` and ``die.roll``, who may use them."""

from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.table import consumers, protocol
from apps.table.cloning import clone_table
from apps.table.models import DicePreferences, TableObject
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)


class DieDataTests(SimpleTestCase):
    def test_a_new_die_shows_its_highest_value_in_its_creators_skin(self):
        for sides in protocol.DIE_SIDES:
            with self.subTest(sides=sides):
                self.assertEqual(
                    protocol.die_data(None, {"sides": sides}, default_skin="jade"),
                    {"sides": sides, "value": sides, "skin": "jade"},
                )
        self.assertEqual(
            protocol.die_data(None, {}),
            {"sides": 6, "value": 6, "skin": "light"},
        )
        self.assertEqual(
            protocol.die_data(None, {"sides": 20, "value": 1, "skin": "bronze"}),
            {"sides": 20, "value": 1, "skin": "bronze"},
        )

    def test_fewer_sides_keep_the_value_only_when_the_die_can_show_it(self):
        current = {"sides": 20, "value": 5, "skin": "ruby"}
        self.assertEqual(
            protocol.die_data(current, {"sides": 6}),
            {"sides": 6, "value": 5, "skin": "ruby"},
        )
        self.assertEqual(protocol.die_data(current, {"sides": 4})["value"], 4)
        self.assertEqual(protocol.die_data(current, {"value": 20})["value"], 20)

    def test_invalid_sides_values_skins_and_keys_are_refused(self):
        current = {"sides": 6, "value": 3, "skin": "light"}
        for patch in (
            {"sides": 7},
            {"sides": 100},
            {"sides": "6"},
            {"sides": 6.0},
            {"sides": True},
            {"value": 0},
            {"value": 7},
            {"value": 3.0},
            {"value": "3"},
            {"value": True},
            {"sides": 4, "value": 6},
            {"skin": "plush"},
            {"skin": None},
            {"color": "#ffffff"},
            [],
        ):
            with self.subTest(patch=patch), self.assertRaises(ProtocolError):
                protocol.die_data(current, patch)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class DieSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        DicePreferences.objects.create(user=self.gm, skin="jade")
        DicePreferences.objects.create(user=self.player, skin="ruby")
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
        self.assertEqual((await socket.receive_json_from())["type"], "state")
        return socket

    async def send(self, socket, message):
        await socket.send_json_to(message)
        return await socket.receive_json_from()

    async def create(self, socket, **data):
        return await self.send(
            socket,
            {"type": "object.create", "kind": "die", "x": 100, "y": 100, "data": data},
        )

    async def set(self, socket, die_id, value):
        return await self.send(
            socket, {"type": "die.set", "id": die_id, "value": value}
        )

    async def roll(self, socket, die_id):
        return await self.send(socket, {"type": "die.roll", "id": die_id})

    @database_sync_to_async
    def stored(self, die_id):
        return TableObject.objects.get(pk=die_id).data

    @database_sync_to_async
    def gm_die(self, **fields):
        return str(
            TableObject.objects.create(
                table=self.table,
                kind=TableObject.KIND_DIE,
                created_by=self.gm,
                data={"sides": 20, "value": 20, "skin": "jade"},
                **fields,
            ).pk
        )

    @database_sync_to_async
    def change(self, die_id, **fields):
        TableObject.objects.filter(pk=die_id).update(**fields)

    @database_sync_to_async
    def give(self, die_id, user):
        TableObject.objects.get(pk=die_id).controlled_by.set([user])

    async def test_the_gm_sets_and_rolls_and_everyone_hears_how(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        created = await self.create(gm, sides=20)
        die = created["object"]
        self.assertEqual(await player.receive_json_from(), created)
        # Centred on the drop point, in the GM's skin, controlled by nobody.
        self.assertEqual(
            (die["kind"], die["x"], die["y"], die["width"], die["height"]),
            ("die", 76, 76, protocol.DIE_SIZE, protocol.DIE_SIZE),
        )
        self.assertEqual(die["data"], {"sides": 20, "value": 20, "skin": "jade"})
        self.assertEqual(die["controlled_by"], [])

        set_message = await self.set(gm, die["id"], 7)
        with mock.patch("apps.table.dice.random.randint", return_value=13) as randint:
            roll_message = await self.roll(gm, die["id"])

        randint.assert_called_once_with(1, 20)
        for message, action, value in (
            (set_message, "set", 7),
            (roll_message, "roll", 13),
        ):
            with self.subTest(action=action):
                self.assertEqual(message["type"], "object.upserted")
                self.assertEqual(message["die"], {"action": action, "value": value})
                self.assertEqual(message["by"], self.gm.pk)
                self.assertEqual(message["object"]["data"]["value"], value)
                self.assertEqual(await player.receive_json_from(), message)
        self.assertEqual(
            await self.stored(die["id"]), {"sides": 20, "value": 13, "skin": "jade"}
        )

        # Invalid values and objects are refused with the id, nothing changes.
        note = (await self.send(gm, {"type": "object.create", "kind": "note"}))[
            "object"
        ]
        await player.receive_json_from()
        for object_id, value in (
            (die["id"], 21),
            (die["id"], 0),
            (die["id"], "5"),
            (die["id"], 5.0),
            (die["id"], None),
            (note["id"], 3),
            ("not-a-die", 3),
        ):
            with self.subTest(object_id=object_id, value=value):
                refused = await self.set(gm, object_id, value)
                self.assertEqual(refused["type"], "error")
                self.assertEqual(refused["id"], object_id)
        refused = await self.roll(gm, note["id"])
        self.assertEqual(refused["message"], "only dice can be set or rolled")
        self.assertEqual((await self.stored(die["id"]))["value"], 13)
        self.assertTrue(await player.receive_nothing())

    async def test_players_set_and_roll_only_the_dice_they_control(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        viewer = await self.join(self.stranger)
        die_id = await self.gm_die()

        not_theirs = await self.roll(player, die_id)
        watching = await self.set(viewer, die_id, 3)
        await self.give(die_id, self.player)
        given = await self.set(player, die_id, 3)
        await gm.receive_json_from()
        await viewer.receive_json_from()
        await self.change(die_id, locked=True)
        locked = await self.roll(player, die_id)
        gm_rolls_it = await self.roll(gm, die_id)
        await player.receive_json_from()
        await viewer.receive_json_from()
        await self.change(die_id, locked=False, hidden=True)
        hidden = await self.set(player, die_id, 4)
        # The GM rolls the hidden die: only the GM group hears it.
        gm_rolls_hidden = await self.roll(gm, die_id)
        self.assertEqual(gm_rolls_hidden["die"]["action"], "roll")
        self.assertTrue(await player.receive_nothing())
        self.assertTrue(await viewer.receive_nothing())

        self.assertEqual(
            not_theirs["message"],
            "Only the game master and whoever controls a die may set or roll it.",
        )
        self.assertEqual(watching["message"], "viewers cannot change the table")
        self.assertEqual(given["die"], {"action": "set", "value": 3})
        self.assertEqual(given["by"], self.player.pk)
        self.assertEqual(locked["message"], "This die is locked.")
        self.assertEqual(gm_rolls_it["die"]["action"], "roll")
        self.assertEqual(hidden["message"], "unknown object")

        # The die a player places is theirs, in their skin: they roll it and
        # change its skin, but its sides are the GM's.
        own = (await self.create(player, sides=8))["object"]
        await gm.receive_json_from()
        rolled = await self.roll(player, own["id"])
        reskinned = await self.send(
            player,
            {
                "type": "object.update",
                "id": own["id"],
                "patch": {"data": {"skin": "gold"}},
            },
        )
        resided = await self.send(
            player,
            {
                "type": "object.update",
                "id": own["id"],
                "patch": {"data": {"sides": 20}},
            },
        )

        self.assertEqual(own["controlled_by"], [self.player.pk])
        self.assertEqual(own["data"], {"sides": 8, "value": 8, "skin": "ruby"})
        self.assertTrue(1 <= rolled["die"]["value"] <= 8)
        self.assertEqual(reskinned["object"]["data"]["skin"], "gold")
        self.assertEqual(resided["message"], "Players may not change this on a die.")

    async def test_too_many_sets_and_rolls_are_refused_for_a_moment(self):
        gm = await self.join(self.gm)
        die_id = await self.gm_die()

        answers = []
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.1, 100.2, 100.3, 100.4, 100.5, 102.1):
                clock.monotonic.return_value = now
                answers.append(await self.set(gm, die_id, 4))

        self.assertEqual(
            [message["type"] for message in answers],
            ["object.upserted"] * 5 + ["error", "object.upserted"],
        )
        self.assertEqual(answers[5]["code"], consumers.DIE_THROTTLED)
        self.assertEqual(answers[5]["id"], die_id)

    def test_copies_and_cloned_tables_keep_the_die(self):
        die = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_DIE,
            data={"sides": 12, "value": 9, "skin": "ruby"},
        )
        die.controlled_by.set([self.player])

        copy = clone_table(self.table, campaign=self.campaign)
        (cloned,) = copy.tableobject_set.all()

        self.assertEqual((cloned.kind, cloned.data), ("die", die.data))
        self.assertEqual(cloned.controller_ids(), [])
