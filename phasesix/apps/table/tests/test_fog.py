"""Fog of war on battlemaps: settings, the explored mask, reveals and resets."""

import base64
import re
import zlib
from pathlib import Path
from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import translation

from apps.table import cloning, fog, operations, protocol
from apps.table.consumers import TableConsumer
from apps.table.models import TableObject
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.test_operations import sent
from apps.table.tests.test_permissions import allow
from apps.table.tests.test_pets import create_pets
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    receive_until,
)

# A 50 px grid of 1 m cells: the default range of 6 cells is 300 px, so a
# 50 px token reveals 325 px around its centre.
GRID = {"enabled": True, "size": 50, "offsetX": 0, "offsetY": 0}


def battlemap(**fields):
    """An unsaved 1000 × 1000 px map at 0, 0 (for the geometry only)."""
    values = {"x": 0, "y": 0, "width": 1000, "height": 1000, "rotation": 0}
    return TableObject(layer=TableObject.LAYER_MAP, **{**values, **fields})


def decoded_bits(wire):
    """The explored samples of a ``fog`` wire value, decoded as a client would."""
    data = zlib.decompress(base64.b64decode(wire["explored"]))
    count = wire["cols"] * wire["rows"]
    return [bool(data[i >> 3] >> (i & 7) & 1) for i in range(count)]


class MaskTests(SimpleTestCase):
    def test_the_long_side_has_256_samples(self):
        for (width, height), size in (
            ((1000, 500), (256, 128)),
            ((300, 1000), (77, 256)),
            ((640, 640), (256, 256)),
            ((5000, 3), (256, 1)),
        ):
            with self.subTest(width=width, height=height):
                mask = fog.Mask.for_box(width, height)
                self.assertEqual((mask.cols, mask.rows), size)

    def test_a_reveal_marks_the_samples_within_the_radius(self):
        target = battlemap()
        mask = fog.Mask.for_box(1000, 1000)

        self.assertTrue(mask.reveal(target, (500, 500), (500, 500), 100))

        self.assertTrue(mask.explored_at(target, 500, 500))
        self.assertTrue(mask.explored_at(target, 590, 500))
        self.assertTrue(mask.explored_at(target, 560, 560))
        self.assertFalse(mask.explored_at(target, 610, 500))
        self.assertFalse(mask.explored_at(target, 580, 580))
        self.assertFalse(mask.reveal(target, (500, 500), (500, 500), 100))

    def test_a_capsule_reveals_the_corridor_between_its_ends(self):
        target = battlemap()
        mask = fog.Mask.for_box(1000, 1000)
        mask.reveal(target, (100, 100), (900, 700), 50)

        # The middle of the way and its sides within 50 px of the line.
        self.assertTrue(mask.explored_at(target, 500, 400))
        self.assertTrue(mask.explored_at(target, 500 + 24, 400 - 32))
        self.assertTrue(mask.explored_at(target, 60, 100))
        self.assertTrue(mask.explored_at(target, 940, 700))
        self.assertFalse(mask.explored_at(target, 500 + 36, 400 - 48))
        self.assertFalse(mask.explored_at(target, 40, 100))
        self.assertFalse(mask.explored_at(target, 960, 700))

    def test_a_rotated_map_reveals_in_its_own_frame(self):
        # Turned by 90° around its centre (500, 250): world (500, -250) is the
        # middle of its left edge, local (0, 250).
        target = battlemap(height=500, rotation=90)
        mask = fog.Mask.for_box(1000, 500)
        mask.reveal(target, (500, -250), (500, -250), 30)

        self.assertTrue(mask.explored_at(target, 500, -230))
        self.assertFalse(mask.explored_at(target, 500, -200))
        # Sample (0, 64) holds local (0, 250); its mirror on the right is unexplored.
        explored = {
            (col, row)
            for row in range(mask.rows)
            for col in range(mask.cols)
            if mask.bits >> (row * mask.cols + col) & 1
        }
        self.assertIn((0, 64), explored)
        self.assertNotIn((mask.cols - 1, 64), explored)

    def test_points_off_the_map_are_unexplored(self):
        target = battlemap()
        mask = fog.Mask.for_box(1000, 1000)
        mask.reveal(target, (0, 0), (0, 0), 200)
        self.assertTrue(mask.explored_at(target, 10, 10))
        self.assertFalse(mask.explored_at(target, -10, 10))

    def test_the_stored_mask_is_the_wire_format_with_a_header(self):
        target = battlemap(width=1000, height=500)
        mask = fog.Mask.for_box(1000, 500)
        self.assertEqual(mask.encode(), b"")
        self.assertIsNone(fog.wire(b""))

        mask.reveal(target, (100, 100), (300, 400), 40)
        target.fog_explored = mask.encode()
        wire = fog.wire(target.fog_explored)

        self.assertEqual((wire["cols"], wire["rows"]), (256, 128))
        bits = decoded_bits(wire)
        expected = [bool(mask.bits >> i & 1) for i in range(mask.cols * mask.rows)]
        self.assertEqual(bits, expected)
        loaded = fog.Mask.of(target)
        self.assertEqual((loaded.cols, loaded.rows, loaded.bits), (256, 128, mask.bits))

    def test_a_resized_map_stretches_its_mask(self):
        target = battlemap()
        mask = fog.Mask.for_box(1000, 1000)
        mask.reveal(target, (100, 100), (100, 100), 50)
        target.fog_explored = mask.encode()
        target.width, target.height = 2000, 500

        resized = fog.Mask.of(target)

        self.assertEqual((resized.cols, resized.rows), (256, 256))
        self.assertTrue(resized.explored_at(target, 200, 50))
        self.assertFalse(resized.explored_at(target, 100, 100))


class ClientParityTests(SimpleTestCase):
    """The client's ``objects/fog.js`` uses the same lists and limits."""

    source = (
        Path(__file__).resolve().parents[1] / "static/table/js/objects/fog.js"
    ).read_text()

    def constant(self, name):
        return re.search(rf"export const {name} = (.*?);", self.source, re.S).group(1)

    def test_server_fog_styles_match_the_client(self):
        styles = re.findall(r'"(\w+)"', self.constant("FOG_STYLES"))
        self.assertEqual(tuple(styles), protocol.FOG_STYLES)
        self.assertEqual(
            self.constant("DEFAULT_FOG_STYLE"), f'"{protocol.FOG_STYLES[0]}"'
        )

    def test_mask_size_and_ranges_match_the_client(self):
        self.assertEqual(int(self.constant("MASK_SIDE")), fog.SAMPLES)
        self.assertEqual(
            int(self.constant("DEFAULT_RANGE_CELLS")), fog.DEFAULT_RANGE_CELLS
        )
        self.assertEqual(int(self.constant("MAX_RANGE")), protocol.MAX_FOG_RANGE)

    def test_the_clients_remove_battlemaps_like_the_server(self):
        js = Path(__file__).resolve().parents[1] / "static/table/js"
        self.assertIn('type: "battlemap.remove"', (js / "SyncClient.js").read_text())
        self.assertEqual(TableConsumer.handlers["battlemap.remove"], "remove_battlemap")
        # The harness refuses with the server's words.
        harness = (js / "OfflineSync.js").read_text()
        for message in ("only images can be battlemaps", "this image is no battlemap"):
            self.assertIn(f'"{message}"', harness)


class FogSettingsTests(SimpleTestCase):
    def test_missing_settings_read_as_off_six_cells_and_plain(self):
        target = battlemap(data={"grid": {**GRID, "amount": 1.5}})
        self.assertEqual(
            fog.fog_settings(target),
            {"enabled": False, "range": None, "style": "plain"},
        )
        self.assertEqual(fog.range_px(target), 300)
        target.data["fog"] = {"enabled": True, "range": 9, "style": "stars"}
        self.assertEqual(fog.range_cells(target), 6)
        self.assertTrue(fog.is_active(target))
        target.data["grid"]["enabled"] = False
        self.assertIsNone(fog.range_px(target))
        self.assertFalse(fog.is_active(target))

    def test_valid_fog_settings_pass(self):
        self.assertEqual(
            protocol.clean_fog({"enabled": True, "range": 4.567, "style": "static"}),
            {"enabled": True, "range": 4.57, "style": "static"},
        )
        self.assertEqual(protocol.clean_fog({}), {})
        for style in protocol.FOG_STYLES:
            with self.subTest(style=style):
                self.assertEqual(protocol.clean_fog({"style": style}), {"style": style})
        self.assertEqual(len(protocol.FOG_STYLES), 10)

    def test_invalid_fog_settings_are_refused(self):
        for value, error in (
            ("on", "fog must be an object"),
            ({"enabled": "yes"}, "enabled must be a boolean"),
            ({"enabled": 1}, "enabled must be a boolean"),
            ({"range": 0}, "range is out of range"),
            ({"range": 0.001}, "range is out of range"),
            ({"range": -3}, "range is out of range"),
            ({"range": 1000.5}, "range is out of range"),
            ({"range": float("nan")}, "range is out of range"),
            ({"range": "6"}, "range must be a number"),
            ({"range": True}, "range must be a number"),
            ({"style": "smoke"}, "unknown fog style"),
            ({"style": None}, "unknown fog style"),
            ({"colour": "#000000"}, "unknown field colour"),
        ):
            with self.subTest(value=value), translation.override("en"):
                with self.assertRaisesMessage(ProtocolError, error):
                    protocol.clean_patch(None, {"data": {"fog": value}}, ("data",))


@mock.patch("apps.table.protocol.group_send")
class RevealTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_pets(cls)
        cls.map = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=1000,
            height=1000,
            data={"grid": GRID, "fog": {"enabled": True}},
        )

    def setUp(self):
        self.enterContext(translation.override("en"))

    def token(self, x, y, **fields):
        """A 50 px token centred on x/y, made without revealing anything."""
        return TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            x=x - 25,
            y=y - 25,
            width=50,
            height=50,
            **fields,
        )

    def pc(self, x, y, **fields):
        return self.token(x, y, character=self.character, **fields)

    def update(self, obj, **patch):
        with self.captureOnCommitCallbacks(execute=True):
            obj, _carried = operations.update_object(self.table, obj.pk, patch)
        return obj

    def move(self, token, x, y):
        return self.update(token, x=x - 25, y=y - 25)

    def explored(self, x, y):
        self.map.refresh_from_db()
        return fog.Mask.of(self.map).explored_at(self.map, x, y)

    def assert_unexplored(self):
        self.map.refresh_from_db()
        self.assertEqual(bytes(self.map.fog_explored), b"")

    def test_placing_a_pc_token_reveals_around_it(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {"character_id": self.character.pk, "x": 500, "y": 500},
            )

        self.assertTrue(self.explored(500, 500))
        self.assertTrue(self.explored(500 + 315, 500))
        self.assertFalse(self.explored(500 + 340, 500))
        upserted = [
            message["object"]
            for message in sent(group_send, self.table.players_group)
            if message["object"]["id"] == str(self.map.pk)
        ]
        self.assertEqual(len(upserted), 1)
        self.assertEqual(upserted[0]["fog"], self.map.as_dict()["fog"])
        self.assertEqual(upserted[0]["fog"]["cols"], 256)

    def test_moving_a_pc_token_reveals_the_corridor_it_crossed(self, group_send):
        token = self.pc(100, 100)
        self.move(token, 900, 100)

        self.assertTrue(self.explored(500, 100))
        self.assertTrue(self.explored(500, 100 + 315))
        self.assertFalse(self.explored(500, 100 + 340))
        self.assertTrue(self.explored(100, 100))

    def test_tokens_of_others_reveal_nothing(self, group_send):
        tokens = {
            "foe": self.token(200, 200, foe=self.wolf),
            "pet": self.token(200, 200, character_foe=self.pet),
            "npc": self.token(200, 200, character=self.npc_pet.character),
            "plain": self.token(200, 200),
            "hidden pc": self.pc(200, 200, hidden=True),
        }
        for name, token in tokens.items():
            with self.subTest(token=name):
                self.move(token, 700, 700)
                self.assert_unexplored()

    def test_a_pc_token_coming_onto_the_map_reveals_only_where_it_lands(
        self, group_send
    ):
        token = self.pc(-2000, 500)
        self.move(token, 500, 500)

        self.assertTrue(self.explored(500, 500))
        self.assertFalse(self.explored(100, 500))

    def test_a_pc_token_shown_by_the_gm_reveals_where_it_stands(self, group_send):
        token = self.pc(300, 300, hidden=True)
        self.update(token, hidden=False)

        self.assertTrue(self.explored(300, 300))

    def test_tokens_off_fog_maps_reveal_nothing(self, group_send):
        self.update(self.map, data={"fog": {"enabled": False}})
        token = self.pc(100, 100)
        self.move(token, 500, 500)
        self.assert_unexplored()

        other = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=2000,
            width=500,
            height=500,
            data={"grid": GRID},
        )
        self.move(token, 2200, 200)
        # The token is on the other map, so switching fog on here reveals nothing.
        self.update(self.map, data={"fog": {"enabled": True}})
        self.move(token, 2300, 300)
        self.assert_unexplored()
        other.refresh_from_db()
        self.assertEqual(bytes(other.fog_explored), b"")

    def test_switching_fog_on_reveals_around_the_pcs_on_the_map(self, group_send):
        self.update(self.map, data={"fog": {"enabled": False}})
        self.pc(300, 300)
        self.token(700, 700, foe=self.wolf)
        self.pc(-500, -500)

        self.update(self.map, data={"fog": {"enabled": True}})

        self.assertTrue(self.explored(300, 300))
        self.assertFalse(self.explored(700, 700))
        self.assertFalse(self.explored(5, 5))

    def test_a_larger_range_reveals_more(self, group_send):
        self.update(self.map, data={"fog": {"enabled": False}})
        self.pc(300, 300)
        self.update(self.map, data={"fog": {"enabled": True, "range": 2}})
        self.assertTrue(self.explored(300 + 120, 300))
        self.assertFalse(self.explored(300 + 200, 300))

        self.update(self.map, data={"fog": {"enabled": True, "range": 5}})
        self.assertTrue(self.explored(300 + 270, 300))

    def test_other_changes_of_the_map_reveal_nothing(self, group_send):
        self.pc(300, 300)
        for patch in (
            {"data": {"fog": {"enabled": True, "style": "frost"}}},
            {"data": {"fog": {"enabled": True, "range": 3}}},
            {"data": {"grid": {**GRID, "color": "#ffffff"}}},
            {"x": 100, "width": 1200},
        ):
            with self.subTest(patch=patch):
                self.update(self.map, **patch)
                self.assert_unexplored()

    def test_the_mask_survives_a_map_move_and_resize(self, group_send):
        token = self.pc(500, 500)
        self.move(token, 520, 500)
        self.map.refresh_from_db()
        stored = bytes(self.map.fog_explored)

        self.update(self.map, x=1000, y=1000, width=2000, height=2000)

        self.map.refresh_from_db()
        self.assertEqual(bytes(self.map.fog_explored), stored)
        # The mask stretches with the map: local (520, 500) is now (1040, 1000).
        self.assertTrue(self.explored(1000 + 1040, 1000 + 1000))

    def test_switching_fog_off_keeps_the_explored_part(self, group_send):
        token = self.pc(500, 500)
        self.move(token, 520, 500)
        self.map.refresh_from_db()
        stored = bytes(self.map.fog_explored)

        self.update(self.map, data={"fog": {"enabled": False}})
        self.map.refresh_from_db()
        self.assertEqual(bytes(self.map.fog_explored), stored)
        self.update(self.map, data={"fog": {"enabled": True}})
        self.map.refresh_from_db()
        self.assertEqual(bytes(self.map.fog_explored), stored)

    def test_reset_explores_afresh_around_the_pcs(self, group_send):
        token = self.pc(100, 100)
        self.move(token, 900, 100)
        self.assertTrue(self.explored(100, 100))
        group_send.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            operations.reset_fog(self.table, self.map)

        self.assertFalse(self.explored(100, 100))
        self.assertTrue(self.explored(900, 100))
        self.assertEqual(
            sent(group_send, self.table.players_group),
            [{"type": "object.upserted", "object": self.map.as_dict()}],
        )

    def test_reset_without_pcs_leaves_nothing_explored(self, group_send):
        token = self.pc(100, 100)
        self.move(token, 900, 100)
        TableObject.objects.filter(pk=token.pk).delete()

        with self.captureOnCommitCallbacks(execute=True):
            operations.reset_fog(self.table, self.map)

        self.assert_unexplored()
        self.assertIsNone(self.map.as_dict()["fog"])

    def test_only_map_layer_objects_have_fog_to_reset(self, group_send):
        note = TableObject.objects.create(table=self.table, kind=TableObject.KIND_NOTE)
        with self.assertRaisesMessage(ProtocolError, "only battlemaps have fog of war"):
            operations.reset_fog(self.table, note)

    def test_maps_send_their_fog_and_other_objects_none(self, group_send):
        self.assertIsNone(self.map.as_dict()["fog"])
        note = TableObject.objects.create(table=self.table, kind=TableObject.KIND_NOTE)
        self.assertNotIn("fog", note.as_dict())

        token = self.pc(250, 750)
        self.move(token, 260, 750)
        self.map.refresh_from_db()
        wire = self.map.as_dict()["fog"]

        bits = decoded_bits(wire)
        mask = fog.Mask.of(self.map)
        step = 1000 / 256
        for col, row, expected in ((64, 192, True), (66, 192, True), (200, 192, False)):
            with self.subTest(col=col, row=row):
                self.assertEqual(bits[row * wire["cols"] + col], expected)
                self.assertEqual(
                    mask.explored_at(self.map, (col + 0.5) * step, (row + 0.5) * step),
                    expected,
                )

    def test_invalid_fog_is_refused_and_nothing_changes(self, group_send):
        with self.assertRaisesMessage(ProtocolError, "unknown fog style"):
            operations.update_object(
                self.table, self.map.pk, {"data": {"fog": {"style": "smog"}}}
            )
        self.map.refresh_from_db()
        self.assertEqual(self.map.data["fog"], {"enabled": True})

    def test_a_new_map_with_fog_on_reveals_around_the_pcs_under_it(self, group_send):
        self.pc(2300, 300)
        with self.captureOnCommitCallbacks(execute=True):
            new = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_MAP,
                {
                    "x": 2000,
                    "y": 0,
                    "width": 600,
                    "height": 600,
                    "layer": "map",
                    "z": 5,
                    "data": {"grid": GRID, "fog": {"enabled": True}},
                },
            )
        mask = fog.Mask.of(new)
        self.assertTrue(mask.explored_at(new, 2300, 300))
        self.assertFalse(mask.explored_at(new, 2300, 300 + 400))

    def test_a_cloned_table_keeps_the_fog_settings_but_not_the_explored_part(
        self, group_send
    ):
        token = self.pc(500, 500)
        self.move(token, 520, 500)

        clone = cloning.clone_table(self.table, plot=self.campaign.get_or_create_plot())

        copy = clone.tableobject_set.get(layer=TableObject.LAYER_MAP)
        self.assertEqual(copy.data["fog"], {"enabled": True})
        self.assertEqual(bytes(copy.fog_explored), b"")
        self.assertIsNone(copy.as_dict()["fog"])


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
@disconnect_sockets
class FogSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []
        self.map = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=1000,
            height=1000,
            data={"grid": GRID, "fog": {"enabled": True}},
        )
        self.token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            x=75,
            y=75,
            width=50,
            height=50,
            character=self.character,
        )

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

    async def map_upsert(self, socket):
        messages = await receive_until(
            socket,
            lambda received: any(
                m["type"] == "object.upserted" and m["object"]["id"] == str(self.map.pk)
                for m in received
            ),
        )
        return next(
            m["object"]
            for m in messages
            if m["type"] == "object.upserted" and m["object"]["id"] == str(self.map.pk)
        )

    async def stored(self):
        def load():
            return bytes(TableObject.objects.get(pk=self.map.pk).fog_explored)

        return await database_sync_to_async(load)()

    async def test_a_players_move_reveals_and_a_preview_does_not(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await player.send_json_to(
            {"type": "object.preview", "id": str(self.token.pk), "patch": {"x": 600}}
        )
        await player.handled()
        self.assertEqual(await self.stored(), b"")

        await player.send_json_to(
            {"type": "object.update", "id": str(self.token.pk), "patch": {"x": 600}}
        )

        for socket in (gm, player):
            upserted = await self.map_upsert(socket)
            self.assertEqual(upserted["fog"]["cols"], 256)
        self.assertNotEqual(await self.stored(), b"")

    async def test_the_gm_resets_fog_and_players_may_not(self):
        def explore():
            target = TableObject.objects.get(pk=self.map.pk)
            mask = fog.Mask.of(target)
            mask.reveal(target, (900, 900), (900, 900), 50)
            target.fog_explored = mask.encode()
            target.save()

        await database_sync_to_async(explore)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await player.send_json_to({"type": "fog.reset", "id": str(self.map.pk)})
        self.assertEqual(
            await player.receive_json_from(),
            {
                "type": "error",
                "message": "only the game master may do this",
                "id": str(self.map.pk),
            },
        )

        await gm.send_json_to({"type": "fog.reset", "id": str(self.map.pk)})
        upserted = await self.map_upsert(player)

        def mask():
            target = TableObject.objects.get(pk=self.map.pk)
            return target, fog.Mask.of(target)

        target, explored = await database_sync_to_async(mask)()
        self.assertFalse(explored.explored_at(target, 900, 900))
        self.assertTrue(explored.explored_at(target, 100, 100))
        self.assertEqual(upserted["fog"], fog.wire(target.fog_explored))

    async def test_the_gm_removes_a_battlemap_and_players_may_not(self):
        # Not even while the GM lets players edit everything.
        await database_sync_to_async(allow)(self.table, {"edit_all": True})
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        message = {"type": "battlemap.remove", "id": str(self.map.pk)}

        await player.send_json_to(message)
        self.assertEqual(
            await player.receive_json_from(),
            {
                "type": "error",
                "message": "only the game master may do this",
                "id": str(self.map.pk),
            },
        )
        self.assertEqual(await self.stored(), b"")

        await gm.send_json_to(message)
        upserted = await self.map_upsert(player)

        self.assertEqual(upserted["layer"], TableObject.LAYER_OBJECTS)
        self.assertEqual(upserted["data"], {})
        self.assertNotIn("fog", upserted)

    async def test_a_duplicated_map_starts_unexplored(self):
        def explore():
            target = TableObject.objects.get(pk=self.map.pk)
            mask = fog.Mask.of(target)
            mask.reveal(target, (500, 500), (500, 500), 100)
            target.fog_explored = mask.encode()
            target.save()

        await database_sync_to_async(explore)()
        gm = await self.join(self.gm)
        await gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.map.pk)],
                "x": 3000,
                "y": 0,
                "request": "copy",
            }
        )
        messages = await receive_until(
            gm,
            lambda received: any(m["type"] == "object.duplicated" for m in received),
        )
        copy = next(m["object"] for m in messages if m["type"] == "object.upserted")
        self.assertNotEqual(copy["id"], str(self.map.pk))
        self.assertEqual(copy["data"]["fog"], {"enabled": True})
        self.assertIsNone(copy["fog"])

        def stored_copy():
            return bytes(TableObject.objects.get(pk=copy["id"]).fog_explored)

        self.assertEqual(await database_sync_to_async(stored_copy)(), b"")
