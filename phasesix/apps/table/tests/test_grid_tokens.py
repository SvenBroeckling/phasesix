"""Tokens on a battlemap follow its grid when it is switched on or resized."""

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.table import protocol
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    receive_until,
)


def box(x=0.0, y=0.0, width=100.0, height=100.0, **fields):
    return TableObject(x=x, y=y, width=width, height=height, **fields)


class ScaledTokenBoxTests(SimpleTestCase):
    def test_tokens_keep_their_cell_count_and_centre(self):
        # Two 50 px cells become two 70 px cells, centred on (150, 75).
        token = box(100, 50, 100, 50)
        self.assertEqual(
            protocol.scaled_token_box(token, 50, 70), (80.0, 40.0, 140.0, 70.0)
        )

        # Without an old grid a token is one cell.
        self.assertEqual(
            protocol.scaled_token_box(box(0, 0, 300, 150), None, 60),
            (120.0, 60.0, 60.0, 30.0),
        )

        # 125 / 50 = 2.5 rounds up to 3 like Math.round, not to 2 like round().
        self.assertEqual(protocol.scaled_token_box(box(width=125), 50, 10)[2], 30)
        self.assertEqual(protocol.scaled_token_box(box(width=124), 50, 10)[2], 20)
        self.assertEqual(protocol.scaled_token_box(box(width=10), 50, 40)[2], 40)

        # Values are rounded to two decimals.
        x, y, width, height = protocol.scaled_token_box(box(0, 0, 100, 30), 100, 33.333)
        self.assertEqual((x, y, width, height), (33.33, 10.0, 33.33, 10.0))


def map_box(x=0.0, y=0.0, width=1000.0, height=1000.0, rotation=0.0, **grid):
    data = {"grid": {"enabled": True, **grid}} if grid else {}
    return TableObject(
        x=x, y=y, width=width, height=height, rotation=rotation, layer="map", data=data
    )


class CarriedTokenBoxTests(SimpleTestCase):
    def test_a_grid_size_change_keeps_tokens_on_their_cells(self):
        before = map_box(size=50, offsetX=10, offsetY=20)
        after = map_box(size=70, offsetX=10, offsetY=20)
        for cells, (col, row) in ((1, (3, 4)), (2, (6, 1))):
            with self.subTest(cells=cells):
                token = box(10 + col * 50, 20 + row * 50, cells * 50, cells * 50)
                self.assertEqual(
                    protocol.carried_token_box(token, before, after),
                    (10 + col * 70, 20 + row * 70, cells * 70, cells * 70, 0.0),
                )

        # The client scales the grid with the map: 1000 -> 1200 makes 50 -> 60.
        before = map_box(size=50)
        after = map_box(width=1200, height=1200, size=60)
        self.assertEqual(
            protocol.carried_token_box(box(500, 300, 50, 50), before, after),
            (600.0, 360.0, 60.0, 60.0, 0.0),
        )
        # Moved and stretched at once: the place on the map is kept.
        before = map_box(100, 100, 1000, 500, size=40)
        after = map_box(50, 80, 2000, 1000, size=80)
        self.assertEqual(
            protocol.carried_token_box(box(280, 180, 40, 40), before, after),
            (410.0, 240.0, 80.0, 80.0, 0.0),
        )

        # Rotated maps count in their own frame.
        before = map_box(0, 0, 400, 200, rotation=90, size=50)
        after = map_box(0, 0, 400, 200, rotation=90, size=100)
        cx, cy = protocol._to_world(before, 75, 25)
        x, y, width, height, _rotation = protocol.carried_token_box(
            box(cx - 25, cy - 25, 50, 50), before, after
        )
        local = protocol._to_local(after, x + width / 2, y + height / 2)
        self.assertAlmostEqual(local[0], 150, places=2)
        self.assertAlmostEqual(local[1], 50, places=2)
        self.assertEqual((width, height), (100, 100))

        # Cell 16.5, 10.5 of a 50 px grid doesn't exist on 1000 px with 70 px cells.
        before = map_box(size=50)
        after = map_box(size=70)
        self.assertEqual(
            protocol.carried_token_box(box(800, 500, 50, 50), before, after),
            (930.0, 700.0, 70.0, 70.0, 0.0),
        )
        # Rotated: kept inside in the map's own frame.
        before = map_box(0, 0, 400, 200, rotation=90, size=50)
        after = map_box(0, 0, 400, 200, rotation=90, size=100)
        cx, cy = protocol._to_world(before, 375, 175)
        x, y, width, height, _rotation = protocol.carried_token_box(
            box(cx - 25, cy - 25, 50, 50), before, after
        )
        local = protocol._to_local(after, x + width / 2, y + height / 2)
        self.assertAlmostEqual(local[0], 350, places=2)
        self.assertAlmostEqual(local[1], 150, places=2)

        # Without an old grid the place on the map is kept.
        before = map_box()
        before.data = {"grid": {"enabled": False, "size": 30}}
        after = map_box(width=2000, size=64, offsetX=7)
        self.assertEqual(
            protocol.carried_token_box(box(275, 275, 50, 50), before, after),
            (568.0, 268.0, 64.0, 64.0, 0.0),
        )


class CarryAlongTests(SimpleTestCase):
    """Moving, turning or resizing a battlemap without changing its cell size."""

    def test_moves_and_turns_carry_tokens_without_resizing_them(self):
        before = map_box(size=50)
        after = map_box(300, -200, size=50)
        # 37 px is no whole number of cells: a move must not resize it.
        self.assertEqual(
            protocol.carried_token_box(box(100, 100, 37, 37), before, after),
            (400.0, -100.0, 37.0, 37.0, 0.0),
        )

        # A rotation turns centres and tokens.
        before = map_box(0, 0, 400, 200, size=50)
        after = map_box(0, 0, 400, 200, rotation=90, size=50)
        token = box(25, 25, 50, 50, rotation=350)
        x, y, width, height, rotation = protocol.carried_token_box(token, before, after)
        # Local (50, 50) of a map turned around its centre (200, 100): (250, -50).
        self.assertEqual((x, y, width, height), (225.0, -75.0, 50.0, 50.0))
        self.assertEqual(rotation, 80.0)

        # Locked tokens keep their size.
        before = map_box(size=50)
        after = map_box(width=1200, height=1200, size=60)
        self.assertEqual(
            protocol.carried_token_box(
                box(500, 300, 50, 50), before, after, locked=True
            ),
            (605.0, 365.0, 50.0, 50.0, 0.0),
        )

        # Positions stay in the coordinate range.
        edge = protocol.MAX_COORDINATE
        before = map_box(size=50)
        after = map_box(edge - 100, 0, size=50)
        x, _y, _w, _h, _r = protocol.carried_token_box(
            box(900, 0, 50, 50), before, after
        )
        self.assertEqual(x, edge)


class BattlemapChangedTests(SimpleTestCase):
    def grid(self, x=0.0, rotation=0.0, **grid):
        return box(
            x=x, rotation=rotation, layer="map", data={"grid": grid} if grid else {}
        )

    def test_only_box_and_grid_size_changes_of_battlemaps_carry(self):
        on = {"enabled": True, "size": 64}
        for before, after in (
            (on, {**on, "offsetX": 10, "color": "#ffffff", "opacity": 0.2}),
            (on, {**on, "enabled": False}),
            (on, {}),
            ({**on, "size": 2}, {**on, "size": 8}),
            ({}, {"enabled": False, "size": 30}),
            ({}, {"enabled": True, "size": "big"}),
            # Moved, but without an enabled grid it is no battlemap.
            (
                {"enabled": False, "size": 64, "x": 0},
                {"enabled": False, "size": 64, "x": 9},
            ),
        ):
            with self.subTest(before=before, after=after):
                self.assertFalse(
                    protocol.battlemap_changed(self.grid(**before), self.grid(**after))
                )

        # Box changes and grid size changes carry.
        on = {"enabled": True, "size": 64}
        for before, after in (
            # Grid switched on or resized; like the client, no cell below 8 px.
            ({}, on),
            ({"enabled": False, "size": 64}, on),
            (on, {**on, "size": 80}),
            (on, {**on, "size": 2}),
            # The box changed: moved, rotated.
            ({**on, "x": 0}, {**on, "x": 10}),
            ({**on, "rotation": 0}, {**on, "rotation": 90}),
        ):
            with self.subTest(before=before, after=after):
                self.assertTrue(
                    protocol.battlemap_changed(self.grid(**before), self.grid(**after))
                )

        # Only map layer objects are battlemaps.
        before = box(layer="objects", data={})
        after = box(layer="objects", x=50, data={"grid": {"enabled": True, "size": 64}})
        self.assertFalse(protocol.battlemap_changed(before, after))


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class GridChangeRescaleTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []
        self.map = self.create(
            kind="map",
            layer="map",
            z=0,
            x=0,
            y=0,
            width=1000,
            height=1000,
            data={"grid": {"enabled": True, "size": 50}},
        )
        # Two cells wide on the 50 px grid, centred on (200, 200).
        self.big = self.create(
            kind="token", layer="tokens", x=150, y=175, width=100, height=50
        )
        self.small = self.create(
            kind="token", layer="tokens", x=475, y=475, width=50, height=50
        )

    def create(self, **fields):
        return TableObject.objects.create(table=self.table, **fields)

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

    async def drain(self, socket, tokens=0):
        """The upserts of one map change: the map's own, then ``tokens`` tokens."""

        def until(messages):
            kinds = [
                m["object"]["kind"] for m in messages if m["type"] == "object.upserted"
            ]
            return (
                len(kinds) - kinds.count("token") >= 1
                and kinds.count("token") >= tokens
            )

        return await receive_until(socket, until)

    async def set_grid(self, socket, obj=None, **grid):
        obj = obj or self.map
        await socket.send_json_to(
            {
                "type": "object.update",
                "id": str(obj.pk),
                "patch": {"data": {"grid": grid}},
            }
        )

    async def boxes(self):
        def load():
            return {
                obj.pk: (obj.x, obj.y, obj.width, obj.height)
                for obj in TableObject.objects.filter(kind="token")
            }

        return await database_sync_to_async(load)()

    def changed(self, messages):
        return {
            m["object"]["id"]: (
                m["object"]["x"],
                m["object"]["y"],
                m["object"]["width"],
                m["object"]["height"],
            )
            for m in messages
            if m["type"] == "object.upserted" and m["object"]["kind"] == "token"
        }

    async def test_resizing_the_grid_keeps_each_tokens_cell_count(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await self.set_grid(gm, enabled=True, size=70)
        expected = {
            # Centres at cell 4, 4 and 10, 10 stay there: 280, 280 and 700, 700.
            str(self.big.pk): (210.0, 245.0, 140.0, 70.0),
            str(self.small.pk): (665.0, 665.0, 70.0, 70.0),
        }
        self.assertEqual(self.changed(await self.drain(gm, tokens=2)), expected)
        self.assertEqual(self.changed(await self.drain(player, tokens=2)), expected)
        boxes = await self.boxes()
        self.assertEqual(boxes[self.big.pk], (210.0, 245.0, 140.0, 70.0))

    async def test_switching_the_grid_on_makes_every_token_one_cell(self):
        def switch_off():
            self.map.data = {"grid": {"enabled": False, "size": 50}}
            self.map.save()

        await database_sync_to_async(switch_off)()
        gm = await self.join(self.gm)
        await self.set_grid(gm, enabled=True, size=60)
        self.assertEqual(
            self.changed(await self.drain(gm, tokens=2)),
            {
                str(self.big.pk): (170.0, 185.0, 60.0, 30.0),
                str(self.small.pk): (470.0, 470.0, 60.0, 60.0),
            },
        )

    async def test_offset_colour_or_switching_off_change_nothing(self):
        gm = await self.join(self.gm)
        before = await self.boxes()
        for grid in (
            {"enabled": True, "size": 50, "offsetX": 7, "color": "#ffffff"},
            {"enabled": False, "size": 50},
        ):
            with self.subTest(grid=grid):
                await self.set_grid(gm, **grid)
                messages = await self.drain(gm)
                self.assertEqual(len(messages), 1)
                self.assertEqual(self.changed(messages), {})
        self.assertEqual(await self.boxes(), before)

    async def test_only_unlocked_tokens_on_this_battlemap_change(self):
        def setup():
            # A second battlemap on top covers the small token.
            other = self.create(
                kind="image",
                layer="map",
                z=1,
                x=400,
                y=400,
                width=200,
                height=200,
                data={"grid": {"enabled": True, "size": 40}},
            )
            # An ungridded image on top doesn't hide the map below.
            self.create(kind="image", layer="map", z=2, x=0, y=0, width=300, height=300)
            locked = self.create(
                kind="token",
                layer="tokens",
                locked=True,
                x=700,
                y=700,
                width=50,
                height=50,
            )
            outside = self.create(
                kind="token", layer="tokens", x=2000, y=0, width=50, height=50
            )
            note = self.create(kind="note", x=800, y=100, width=50, height=50)
            return other, locked, outside, note

        other, locked, outside, note = await database_sync_to_async(setup)()
        gm = await self.join(self.gm)
        before = await self.boxes()
        await self.set_grid(gm, enabled=True, size=60)
        self.assertEqual(
            set(self.changed(await self.drain(gm, tokens=1))), {str(self.big.pk)}
        )
        after = await self.boxes()
        for unchanged in (self.small, locked, outside):
            self.assertEqual(after[unchanged.pk], before[unchanged.pk])
        refreshed = await database_sync_to_async(TableObject.objects.get)(pk=note.pk)
        self.assertEqual((refreshed.width, refreshed.height), (50, 50))

        # The other battlemap's own change rescales the small token only.
        await self.set_grid(gm, obj=other, enabled=True, size=80)
        self.assertEqual(
            self.changed(await self.drain(gm, tokens=1)),
            # Centre 500, 500 is cell 2.5, 2.5 of the other map: 600, 600 is its
            # corner, so the token is kept inside, centred on 560, 560.
            {str(self.small.pk): (520.0, 520.0, 80.0, 80.0)},
        )

    async def test_players_hear_nothing_about_hidden_tokens(self):
        def hide():
            self.small.hidden = True
            self.small.save()

        await database_sync_to_async(hide)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await self.set_grid(gm, enabled=True, size=70)
        self.assertEqual(
            set(self.changed(await self.drain(gm, tokens=2))),
            {str(self.big.pk), str(self.small.pk)},
        )
        player_messages = await self.drain(player, tokens=1)
        self.assertEqual(set(self.changed(player_messages)), {str(self.big.pk)})
        self.assertNotIn(str(self.small.pk), [m.get("id") for m in player_messages])

    async def test_membership_uses_the_maps_box_before_the_change(self):
        gm = await self.join(self.gm)
        # Moved away and regridded at once: the tokens that were on it follow.
        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.map.pk),
                "patch": {
                    "x": 5000,
                    "data": {"grid": {"enabled": True, "size": 70}},
                },
            }
        )
        self.assertEqual(
            set(self.changed(await self.drain(gm, tokens=2))),
            {str(self.big.pk), str(self.small.pk)},
        )

    async def test_players_cannot_change_grids(self):
        player = await self.join(self.player)
        await self.set_grid(player, enabled=True, size=70)
        message = await player.receive_json_from()
        self.assertEqual(message["type"], "error")
        self.assertEqual((await self.boxes())[self.big.pk], (150.0, 175.0, 100.0, 50.0))


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class BattlemapCarryTests(GridChangeRescaleTests):
    """Tokens move, turn and scale with their battlemap."""

    async def update(self, socket, obj, **patch):
        await socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )

    async def objects(self, *objs):
        def load():
            return {
                o.pk: (o.x, o.y, o.width, o.height, o.rotation)
                for o in TableObject.objects.filter(pk__in=[o.pk for o in objs])
            }

        return await database_sync_to_async(load)()

    def extras(self):
        locked = self.create(
            kind="token", layer="tokens", locked=True, x=600, y=600, width=40, height=40
        )
        hidden = self.create(
            kind="token", layer="tokens", hidden=True, x=800, y=100, width=50, height=50
        )
        note = self.create(kind="note", x=300, y=700, width=100, height=80)
        outside = self.create(
            kind="token", layer="tokens", x=2000, y=0, width=50, height=50
        )
        return locked, hidden, note, outside

    async def test_moving_a_battlemap_carries_its_tokens(self):
        locked, hidden, note, outside = await database_sync_to_async(self.extras)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await self.update(gm, self.map, x=300, y=-100)
        expected = {
            str(self.big.pk): (450.0, 75.0, 100.0, 50.0),
            str(self.small.pk): (775.0, 375.0, 50.0, 50.0),
            # Locked tokens ride along too, hidden ones with the GM's moves.
            str(locked.pk): (900.0, 500.0, 40.0, 40.0),
            str(hidden.pk): (1100.0, 0.0, 50.0, 50.0),
        }
        self.assertEqual(self.changed(await self.drain(gm, tokens=4)), expected)
        player_view = dict(expected)
        del player_view[str(hidden.pk)]
        player_messages = await self.drain(player, tokens=3)
        self.assertEqual(self.changed(player_messages), player_view)
        self.assertNotIn(str(hidden.pk), str(player_messages))
        stored = await self.objects(note, outside)
        self.assertEqual(stored[note.pk], (300, 700, 100, 80, 0))
        self.assertEqual(stored[outside.pk], (2000, 0, 50, 50, 0))

    async def test_turning_a_battlemap_turns_its_tokens(self):
        gm = await self.join(self.gm)
        await self.update(gm, self.map, rotation=90)
        messages = await self.drain(gm, tokens=2)
        tokens = {
            m["object"]["id"]: m["object"]
            for m in messages
            if m["object"]["kind"] == "token"
        }
        big = tokens[str(self.big.pk)]
        # Centre (200, 200) turned by 90° around (500, 500): (800, 200).
        self.assertEqual(
            (big["x"], big["y"], big["width"], big["height"], big["rotation"]),
            (750.0, 175.0, 100.0, 50.0, 90.0),
        )

    async def test_a_controlling_player_carries_only_what_they_see(self):
        def share():
            self.map.controlled_by.add(self.player)
            return self.create(
                kind="token",
                layer="tokens",
                hidden=True,
                x=800,
                y=100,
                width=50,
                height=50,
            )

        hidden = await database_sync_to_async(share)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await self.update(player, self.map, x=100)
        changed = set(self.changed(await self.drain(gm, tokens=2)))
        self.assertEqual(changed, {str(self.big.pk), str(self.small.pk)})
        self.assertEqual(
            set(self.changed(await self.drain(player, tokens=2))),
            {str(self.big.pk), str(self.small.pk)},
        )
        stored = await self.objects(hidden)
        self.assertEqual(stored[hidden.pk][:2], (800, 100))

    async def test_maps_without_an_enabled_grid_carry_nothing(self):
        def switch_off():
            self.map.data = {"grid": {"enabled": False, "size": 50}}
            self.map.save()

        await database_sync_to_async(switch_off)()
        gm = await self.join(self.gm)
        before = await self.boxes()
        await self.update(gm, self.map, x=500, rotation=45)
        self.assertEqual(self.changed(await self.drain(gm)), {})
        self.assertEqual(await self.boxes(), before)

    async def test_markers_ride_along_effects_scale_and_position_markers_stay_upright(
        self,
    ):
        def markers():
            effect = self.create(
                kind="marker",
                x=225,
                y=225,
                width=150,
                height=150,
                data={"group": "effect", "style": "fire"},
            )
            position = self.create(
                kind="marker",
                x=568,
                y=168,
                width=64,
                height=64,
                data={"group": "position", "style": "pin"},
            )
            return effect, position

        effect, position = await database_sync_to_async(markers)()
        ids = {str(effect.pk), str(position.pk)}

        def both(messages):
            return ids <= {
                m["object"]["id"] for m in messages if m["type"] == "object.upserted"
            }

        gm = await self.join(self.gm)
        await self.update(gm, self.map, rotation=90)
        await receive_until(gm, both)
        stored = await self.objects(effect, position)
        # Centres (300, 300) and (600, 200) turned around (500, 500).
        self.assertEqual(stored[effect.pk], (625.0, 225.0, 150.0, 150.0, 90.0))
        self.assertEqual(stored[position.pk], (768.0, 568.0, 64.0, 64.0, 0.0))
        # A resize scales the grid along: the effect grows with it, the pin stays.
        await self.update(
            gm,
            self.map,
            rotation=0,
            width=2000,
            height=2000,
            data={"grid": {"enabled": True, "size": 100}},
        )
        await receive_until(gm, both)
        stored = await self.objects(effect, position)
        self.assertEqual(stored[effect.pk][2:], (300.0, 300.0, 0.0))
        self.assertEqual(stored[position.pk][2:], (64.0, 64.0, 0.0))
        # Scaled a lot, the effect stops at its largest size, centred.
        await self.update(
            gm,
            self.map,
            width=40000,
            height=40000,
            data={"grid": {"enabled": True, "size": 2000}},
        )
        await receive_until(gm, both)
        stored = await self.objects(effect, position)
        self.assertEqual(stored[effect.pk][2:4], (4000.0, 4000.0))
