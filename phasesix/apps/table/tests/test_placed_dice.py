"""Dice placed on the table: their data, ``die.set`` and ``die.roll``, who may use them,
and tossing dice and 3D objects (``object.update`` with ``fling``)."""

from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.table import consumers, operations, protocol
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

    async def toss(self, socket, object_id, patch, fling):
        return await self.send(
            socket,
            {"type": "object.update", "id": object_id, "patch": patch, "fling": fling},
        )

    @database_sync_to_async
    def stored(self, die_id):
        return TableObject.objects.get(pk=die_id).data

    @database_sync_to_async
    def box(self, object_id):
        obj = TableObject.objects.get(pk=object_id)
        return obj.x, obj.y, obj.rotation, obj.data

    @database_sync_to_async
    def fog_map(self, x):
        """A 1000 px map at ``x``, 0 with fog on and nothing explored."""
        operations.reset_fog(
            self.table,
            TableObject.objects.create(
                table=self.table,
                kind=TableObject.KIND_MAP,
                layer=TableObject.LAYER_MAP,
                x=x,
                width=1000,
                height=1000,
                data={"grid": {"enabled": True, "size": 50}, "fog": {"enabled": True}},
            ),
        )

    @database_sync_to_async
    def gm_prop(self):
        return str(
            TableObject.objects.create(
                table=self.table, kind="prop", data={"prop": "old-candle"}
            ).pk
        )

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
            ("die", 68, 68, 64, 64),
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

    async def test_a_toss_moves_and_rolls_in_one_upsert_for_everyone_who_sees_it(self):
        await self.fog_map(x=5000)
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        viewer = await self.join(self.stranger)
        die_id = await self.gm_die()
        prop_id = await self.gm_prop()

        with mock.patch("apps.table.dice.random.randint", return_value=13) as randint:
            rolled = await self.toss(
                gm,
                die_id,
                {"x": 300, "y": 200.5, "rotation": 45},
                {"ms": 800, "roll": True},
            )
        slid = await self.toss(gm, die_id, {"x": 10}, {"ms": 0})
        flown = await self.toss(gm, prop_id, {"x": 40, "y": 50}, {"ms": 1500})
        moved = await self.send(
            gm, {"type": "object.update", "id": die_id, "patch": {"y": 0}}
        )

        randint.assert_called_once_with(1, 20)
        self.assertEqual(rolled["type"], "object.upserted")
        self.assertEqual(rolled["fling"], {"ms": 800})
        self.assertEqual(rolled["die"], {"action": "roll", "value": 13})
        self.assertEqual(rolled["by"], self.gm.pk)
        self.assertEqual(
            [rolled["object"][key] for key in ("x", "y", "rotation")], [300, 200.5, 45]
        )
        self.assertEqual(rolled["object"]["data"]["value"], 13)
        # Without roll the die keeps its face; a prop flies the same way.
        self.assertEqual((slid["fling"], "die" in slid), ({"ms": 0}, False))
        self.assertEqual(slid["object"]["data"]["value"], 13)
        self.assertEqual((flown["fling"], "die" in flown), ({"ms": 1500}, False))
        # A plain update is as before.
        self.assertEqual(("fling" in moved, "die" in moved), (False, False))
        for socket in (player, viewer):
            for message in (rolled, slid, flown, moved):
                self.assertEqual(await socket.receive_json_from(), message)
        # The hint is not stored: a late joiner gets the box and the value.
        self.assertEqual(
            await self.box(die_id),
            (10, 0, 45, {"sides": 20, "value": 13, "skin": "jade"}),
        )

        # Tossed into unexplored fog, the GM's die leaves the players' tables
        # without its value or flight; a hidden die's toss stays with the GM.
        fogged = await self.toss(gm, die_id, {"x": 5400}, {"ms": 700, "roll": True})
        self.assertEqual(
            (fogged["die"]["action"], fogged["fling"]), ("roll", {"ms": 700})
        )
        for socket in (player, viewer):
            self.assertEqual(
                await socket.receive_json_from(),
                {"type": "object.deleted", "id": die_id},
            )
        await self.change(die_id, hidden=True, x=20)
        hidden = await self.toss(gm, die_id, {"x": 30}, {"ms": 700, "roll": True})
        self.assertEqual(hidden["die"]["action"], "roll")
        self.assertTrue(await player.receive_nothing())
        self.assertTrue(await viewer.receive_nothing())

    async def test_a_toss_that_breaks_a_rule_moves_nothing(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        viewer = await self.join(self.stranger)
        die_id = await self.gm_die()
        prop_id = await self.gm_prop()
        note_id = (await self.send(gm, {"type": "object.create", "kind": "note"}))[
            "object"
        ]["id"]
        await player.receive_json_from()
        await viewer.receive_json_from()
        move, toss = {"x": 500}, {"ms": 500}
        bad_toss = "a toss changes only x, y and rotation"
        bad_fling = "fling must be an object with ms and optionally roll"
        bad_ms = "fling ms must be a whole number from 0 to 1500"
        bad_roll = "fling roll may only be true"
        cases = [
            (gm, note_id, move, toss, "only dice and 3D objects can be tossed"),
            (
                gm,
                prop_id,
                move,
                {"ms": 5, "roll": True},
                "only dice can be set or rolled",
            ),
            *[
                (gm, die_id, patch, toss, bad_toss)
                for patch in ({}, [1], {"x": 1, "width": 9})
            ],
            (gm, die_id, {"data": {"value": 3}}, toss, bad_toss),
            *[
                (gm, die_id, move, fling, bad_fling)
                for fling in (None, [], {}, {"ms": 5, "spin": 1})
            ],
            *[
                (gm, die_id, move, {"ms": ms}, bad_ms)
                for ms in ("8", 8.0, True, -1, 1501, None)
            ],
            (gm, die_id, move, {"roll": True}, bad_ms),
            *[
                (gm, die_id, move, {"ms": 5, "roll": roll}, bad_roll)
                for roll in (False, "yes", 1)
            ],
            (player, die_id, move, toss, "not allowed to move this object"),
            (viewer, die_id, move, toss, "viewers cannot change the table"),
        ]
        for socket, object_id, patch, fling, error in cases:
            with self.subTest(object_id=object_id, patch=patch, fling=fling):
                refused = await self.toss(socket, object_id, patch, fling)
                self.assertEqual(refused["type"], "error")
                self.assertEqual(refused["message"], error)
                self.assertEqual(refused["id"], object_id)

        # The player's own die, while players may not roll: it slides, a roll is refused.
        await self.give(die_id, self.player)
        await database_sync_to_async(
            type(self.table).objects.filter(pk=self.table.pk).update
        )(settings={"player_permissions": {"die": {"value": False}}})
        no_roll = await self.toss(player, die_id, move, {"ms": 500, "roll": True})
        slides = await self.toss(player, die_id, {"x": 600}, {"ms": 500})
        await gm.receive_json_from()
        await viewer.receive_json_from()
        self.assertEqual(no_roll["message"], "Players may not set or roll a die.")
        self.assertEqual((slides["object"]["x"], "die" in slides), (600, False))
        for fields, error in (
            ({"locked": True}, "not allowed to move this object"),
            ({"hidden": True}, "unknown object"),
            ({"fogged": True}, "unknown object"),
        ):
            with self.subTest(**fields):
                await self.change(die_id, **fields)
                refused = await self.toss(player, die_id, move, toss)
                await self.change(die_id, locked=False, hidden=False, fogged=False)
                self.assertEqual(refused["message"], error)
        self.assertEqual(
            await self.box(die_id),
            (600, 0, 0, {"sides": 20, "value": 20, "skin": "jade"}),
        )
        self.assertTrue(await gm.receive_nothing())

    async def test_a_dozen_rolling_dice_toss_together_and_more_wait(self):
        gm = await self.join(self.gm)
        dice_ids = [await self.gm_die() for _ in range(12)]

        answers = []
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.5):
                clock.monotonic.return_value = now
                for die_id in dice_ids:
                    answers.append(
                        await self.toss(gm, die_id, {"x": 5}, {"ms": 900, "roll": True})
                    )
            clock.monotonic.return_value = 101
            too_many = await self.toss(gm, dice_ids[0], {"x": 6}, {"ms": 900})
            # Tosses do not use up the sets and rolls.
            rolled = await self.roll(gm, dice_ids[0])
            clock.monotonic.return_value = 102.1
            later = await self.toss(gm, dice_ids[0], {"x": 6}, {"ms": 900})

        self.assertEqual({message["type"] for message in answers}, {"object.upserted"})
        self.assertEqual(len(answers), consumers.FLING_LIMIT)
        self.assertEqual(
            (too_many["type"], too_many["code"], too_many["id"]),
            ("error", consumers.FLING_THROTTLED, dice_ids[0]),
        )
        self.assertEqual(too_many["code"], "fling.throttled")
        self.assertEqual((rolled["type"], later["type"]), ("object.upserted",) * 2)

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
