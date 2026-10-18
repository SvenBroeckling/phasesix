"""Measure objects: creation by everyone, validation, controller rights, carrying and rulers."""

from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import translation

from apps.table import consumers, protocol
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
)


class MeasureDataTests(SimpleTestCase):
    def test_defaults_fill_a_new_measure(self):
        self.assertEqual(
            protocol.measure_data({}, {}), {"shape": "line", "color": "#e8b04a"}
        )
        self.assertEqual(
            protocol.measure_data({}, {"shape": "cone"}),
            {"shape": "cone", "color": "#e8b04a", "angle": 60},
        )

    def test_patches_merge_over_the_current_data(self):
        current = {"shape": "cone", "color": "#112233", "angle": 90}
        self.assertEqual(
            protocol.measure_data(current, {"angle": 30}),
            {"shape": "cone", "color": "#112233", "angle": 30},
        )

    def test_invalid_data_is_refused(self):
        for data, error in (
            ([], "data must be an object"),
            ({"shape": "star"}, "shape must be line, circle, cone or rect"),
            ({"color": "gold"}, "color must be a colour like #1a2b3c"),
            ({"angle": 0}, "angle is out of range"),
            ({"angle": 181}, "angle is out of range"),
            ({"angle": "60"}, "angle must be a number"),
            ({"label": "x", "grid": {}}, "unknown measure data grid, label"),
        ):
            with self.subTest(data=data), translation.override("en"):
                with self.assertRaisesMessage(protocol.ProtocolError, error):
                    protocol.measure_data({}, data)

    def test_measures_keep_their_distance_on_a_map_resize(self):
        def grid_map(width, size):
            return TableObject(
                x=0,
                y=0,
                width=width,
                height=width,
                rotation=0,
                layer="map",
                data={"grid": {"enabled": True, "size": size}},
            )

        measure = TableObject(x=100, y=96, width=300, height=8, rotation=30)
        # A map resize scales its grid: the measure scales along, uncounted.
        self.assertEqual(
            protocol.carried_token_box(
                measure, grid_map(1000, 50), grid_map(1200, 60), measure=True
            ),
            (120.0, 115.2, 360.0, 9.6, 30.0),
        )
        # Moved only: the size stays, even when it is no whole number of cells.
        before, after = grid_map(1000, 50), grid_map(1000, 50)
        after.x = 40
        self.assertEqual(
            protocol.carried_token_box(measure, before, after, measure=True),
            (140.0, 96.0, 300.0, 8.0, 30.0),
        )
        # Locked measures keep their size.
        self.assertEqual(
            protocol.carried_token_box(
                measure,
                grid_map(1000, 50),
                grid_map(1200, 60),
                locked=True,
                measure=True,
            )[2:4],
            (300, 8),
        )


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class MeasureSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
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
        await socket.receive_json_from()
        return socket

    async def create(self, socket, **fields):
        await socket.send_json_to(
            {"type": "object.create", "kind": "measure", **fields}
        )
        return await socket.receive_json_from()

    def make(self, **fields):
        defaults = {
            "table": self.table,
            "kind": "measure",
            "layer": "objects",
            "width": 300,
            "height": 8,
            "data": {"shape": "line", "color": "#e8b04a"},
        }
        return TableObject.objects.create(**{**defaults, **fields})

    async def stored(self, pk):
        def load():
            obj = TableObject.objects.filter(pk=pk).first()
            if obj is None:
                return None
            return obj, obj.controller_ids()

        return await database_sync_to_async(load)()

    async def test_gm_creates_measures_with_defaults(self):
        gm = await self.join(self.gm)
        message = await self.create(gm, x=10, y=20)
        measure = message["object"]
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            (measure["kind"], measure["layer"], measure["width"], measure["height"]),
            ("measure", "objects", 320, 8),
        )
        self.assertEqual(measure["data"], {"shape": "line", "color": "#e8b04a"})
        self.assertEqual(measure["controlled_by"], [])

        cone = (await self.create(gm, x=0, y=0, hidden=True, data={"shape": "cone"}))[
            "object"
        ]
        self.assertEqual(cone["data"]["angle"], 60)
        self.assertTrue(cone["hidden"])

    async def test_players_create_measures_they_control(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        other = await self.join(self.other_player)
        message = await self.create(
            player, x=5, y=5, width=200, height=200, data={"shape": "circle"}
        )
        measure = message["object"]
        self.assertEqual(measure["controlled_by"], [self.player.pk])
        self.assertFalse(measure["hidden"])
        self.assertFalse(measure["locked"])
        self.assertEqual(measure["data"]["shape"], "circle")
        # Everyone sees a player's measure.
        for socket in (gm, other):
            self.assertEqual((await socket.receive_json_from())["object"], measure)

    async def test_players_create_nothing_else_and_set_no_gm_fields(self):
        player = await self.join(self.player)
        await player.send_json_to(
            {"type": "object.create", "kind": "note", "x": 0, "y": 0}
        )
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "error", "message": "only the game master may do this"},
        )
        for field, value in (
            ("hidden", True),
            ("locked", True),
            ("layer", "map"),
            ("controlled_by", [self.other_player.pk]),
            ("z", 5),
        ):
            with self.subTest(field=field):
                message = await self.create(player, x=0, y=0, **{field: value})
                self.assertEqual(
                    message,
                    {"type": "error", "message": f"not allowed to change {field}"},
                )
        self.assertFalse(await database_sync_to_async(TableObject.objects.exists)())

    async def test_invalid_measures_are_refused(self):
        gm = await self.join(self.gm)
        for fields, error in (
            ({"data": {"shape": "star"}}, "shape must be line, circle, cone or rect"),
            ({"data": {"angle": 500}}, "angle is out of range"),
            ({"data": {"text": "hi"}}, "unknown measure data text"),
            ({"layer": "map"}, "measures lie on the objects layer"),
        ):
            with self.subTest(fields=fields):
                message = await self.create(gm, x=0, y=0, **fields)
                self.assertEqual(message, {"type": "error", "message": error})

    async def test_controllers_change_their_measures_content(self):
        def setup():
            mine = self.make(name="Mine")
            mine.controlled_by.add(self.player)
            theirs = self.make(name="Theirs")
            theirs.controlled_by.add(self.other_player)
            token = TableObject.objects.create(
                table=self.table, kind="token", layer="tokens", width=50, height=50
            )
            token.controlled_by.add(self.player)
            return mine, theirs, token

        mine, theirs, token = await database_sync_to_async(setup)()
        player = await self.join(self.player)

        async def update(obj, patch):
            await player.send_json_to(
                {"type": "object.update", "id": str(obj.pk), "patch": patch}
            )
            return await player.receive_json_from()

        message = await update(
            mine,
            {
                "name": "Fireball",
                "data": {"shape": "circle", "color": "#ff0000"},
                "x": 9,
            },
        )
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            (
                message["object"]["name"],
                message["object"]["data"],
                message["object"]["x"],
            ),
            ("Fireball", {"shape": "circle", "color": "#ff0000"}, 9),
        )
        for obj, patch, error in (
            (mine, {"hidden": True}, "not allowed to change hidden"),
            (mine, {"layer": "map"}, "not allowed to change layer"),
            (
                mine,
                {"data": {"shape": "star"}},
                "shape must be line, circle, cone or rect",
            ),
            (theirs, {"x": 1}, "not allowed to move this object"),
            # Other kinds stay transform-only for players.
            (token, {"name": "Renamed"}, "not allowed to change name"),
        ):
            with self.subTest(patch=patch):
                message = await update(obj, patch)
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )

    async def test_controllers_delete_their_unlocked_measures(self):
        def setup():
            mine = self.make()
            mine.controlled_by.add(self.player)
            locked = self.make(locked=True)
            locked.controlled_by.add(self.player)
            theirs = self.make()
            note = TableObject.objects.create(
                table=self.table, kind="note", width=50, height=50
            )
            note.controlled_by.add(self.player)
            return mine, locked, theirs, note

        mine, locked, theirs, note = await database_sync_to_async(setup)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await player.send_json_to({"type": "object.delete", "id": str(mine.pk)})
        self.assertEqual(
            await gm.receive_json_from(), {"type": "object.deleted", "id": str(mine.pk)}
        )
        self.assertIsNone(await self.stored(mine.pk))
        await receive_until(player, has_message("object.deleted"))
        for obj, error in (
            (locked, "not allowed to move this object"),
            (theirs, "not allowed to move this object"),
            (note, "only the game master may do this"),
        ):
            with self.subTest(obj=obj.pk):
                await player.send_json_to({"type": "object.delete", "id": str(obj.pk)})
                message = await player.receive_json_from()
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )
                self.assertIsNotNone(await self.stored(obj.pk))

    async def test_gm_hides_a_players_measure(self):
        def setup():
            mine = self.make()
            mine.controlled_by.add(self.player)
            return mine

        mine = await database_sync_to_async(setup)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await gm.send_json_to(
            {"type": "object.update", "id": str(mine.pk), "patch": {"hidden": True}}
        )
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "object.deleted", "id": str(mine.pk)},
        )
        await gm.receive_json_from()
        # Hidden, it is gone for its controller too.
        await player.send_json_to(
            {"type": "object.update", "id": str(mine.pk), "patch": {"x": 1}}
        )
        self.assertEqual(
            (await player.receive_json_from())["message"], "unknown object"
        )

    async def test_measures_ride_along_with_their_battlemap(self):
        def setup():
            battlemap = TableObject.objects.create(
                table=self.table,
                kind="map",
                layer="map",
                width=1000,
                height=1000,
                data={"grid": {"enabled": True, "size": 50}},
            )
            on_map = self.make(x=100, y=96)
            locked = self.make(x=400, y=96, locked=True)
            hidden = self.make(x=600, y=96, hidden=True)
            off_map = self.make(x=3000, y=0)
            return battlemap, on_map, locked, hidden, off_map

        battlemap, on_map, locked, hidden, off_map = await database_sync_to_async(
            setup
        )()
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        def carried(measures):
            """The map's upsert, then one per carried measure."""

            def until(messages):
                kinds = [m["object"]["kind"] for m in messages]
                return "map" in kinds and kinds.count("measure") >= measures

            return until

        async def update(patch, measures=0):
            await gm.send_json_to(
                {"type": "object.update", "id": str(battlemap.pk), "patch": patch}
            )
            return {
                m["object"]["id"]: (
                    m["object"]["x"],
                    m["object"]["y"],
                    m["object"]["width"],
                    m["object"]["height"],
                )
                for m in await receive_until(gm, carried(measures))
                if m["object"]["kind"] == "measure"
            }

        # A grid-only change leaves measures alone.
        self.assertEqual(
            await update({"data": {"grid": {"enabled": True, "size": 70}}}), {}
        )
        # A move carries them all, locked and hidden ones included.
        moved = await update({"x": 100}, measures=3)
        self.assertEqual(
            moved,
            {
                str(on_map.pk): (200.0, 96.0, 300.0, 8.0),
                str(locked.pk): (500.0, 96.0, 300.0, 8.0),
                str(hidden.pk): (700.0, 96.0, 300.0, 8.0),
            },
        )
        player_ids = {
            m["object"]["id"] for m in await receive_until(player, carried(2))
        }
        self.assertNotIn(str(hidden.pk), player_ids)
        self.assertNotIn(str(off_map.pk), player_ids)
        # A resize scales the grid and the unlocked measures with it.
        resized = await update(
            {
                "width": 1400,
                "height": 1400,
                "data": {"grid": {"enabled": True, "size": 98}},
            },
            measures=3,
        )
        self.assertEqual(resized[str(on_map.pk)][2:], (420.0, 11.2))
        self.assertEqual(resized[str(locked.pk)][2:], (300.0, 8.0))

    async def test_rulers_reach_everyone_else(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        other = await self.join(self.other_player)
        await player.send_json_to(
            {"type": "ruler", "from": {"x": 1, "y": 2}, "to": {"x": 30.5, "y": -4}}
        )
        expected = {
            "type": "ruler",
            "by": self.player.pk,
            "name": "table-player",
            "gm": False,
            "from": {"x": 1.0, "y": 2.0},
            "to": {"x": 30.5, "y": -4.0},
        }
        self.assertEqual(await gm.receive_json_from(), expected)
        self.assertEqual(await other.receive_json_from(), expected)
        self.assertTrue(await player.receive_nothing())

        await gm.send_json_to({"type": "ruler", "clear": True})
        clear = {
            "type": "ruler",
            "by": self.gm.pk,
            "name": "table-gm",
            "gm": True,
            "clear": True,
        }
        self.assertEqual(await player.receive_json_from(), clear)
        self.assertEqual(await other.receive_json_from(), clear)
        # Nothing is stored.
        self.assertFalse(await database_sync_to_async(TableObject.objects.exists)())

    async def test_invalid_rulers_are_refused(self):
        player = await self.join(self.player)
        gm = await self.join(self.gm)
        for message, error in (
            ({}, "from and to must be points"),
            ({"from": {"x": 0, "y": 0}}, "from and to must be points"),
            (
                {"from": {"x": 0, "y": 0}, "to": {"x": "1", "y": 0}},
                "x must be a number",
            ),
            ({"from": {"x": 2e6, "y": 0}, "to": {"x": 1, "y": 0}}, "x is out of range"),
        ):
            with self.subTest(message=message):
                await player.send_json_to({"type": "ruler", **message})
                self.assertEqual(
                    await player.receive_json_from(),
                    {"type": "error", "message": error},
                )
        self.assertTrue(await gm.receive_nothing())

    async def test_rulers_are_throttled_but_clears_always_pass(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now in (10, 10.01, 10.06):
                clock.monotonic.return_value = now
                await player.send_json_to(
                    {
                        "type": "ruler",
                        "from": {"x": 0, "y": 0},
                        "to": {"x": now, "y": 0},
                    }
                )
                self.assertTrue(await player.receive_nothing(0.05))
            clock.monotonic.return_value = 10.07
            await player.send_json_to({"type": "ruler", "clear": True})
            self.assertTrue(await player.receive_nothing(0.05))
        received = []
        while not await gm.receive_nothing():
            message = await gm.receive_json_from()
            received.append("clear" if message.get("clear") else message["to"]["x"])
        self.assertEqual(received, [10, 10.06, "clear"])
