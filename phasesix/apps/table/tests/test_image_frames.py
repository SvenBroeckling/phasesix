"""Frames around single images and battlemaps (``data.imageFrame``)."""

import re
from pathlib import Path

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from apps.table.cloning import clone_table
from apps.table.labels import table_labels
from apps.table.models import TableObject
from apps.table.protocol import (
    GM_FIELDS,
    IMAGE_FRAMES,
    ProtocolError,
    clean_image_frame,
    clean_patch,
)
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
)

OBJECTS_JS = (
    Path(__file__).resolve().parent.parent / "static" / "table" / "js" / "objects"
)


class ImageFrameValidationTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_every_frame_is_accepted(self):
        self.assertEqual(len(IMAGE_FRAMES), 25)
        for name in IMAGE_FRAMES:
            with self.subTest(name=name):
                self.assertEqual(clean_image_frame(name), name)

    def test_none_removes_the_frame(self):
        self.assertIsNone(clean_image_frame(None))

    def test_unknown_and_non_string_frames_are_refused(self):
        for value in (
            "",
            "Wood",
            "velvet",
            "classic",
            1,
            True,
            ["wood"],
            {"name": "wood"},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_image_frame(value)

    def test_data_patches_clean_the_frame_and_keep_other_keys(self):
        cleaned = clean_patch(
            self.table,
            {"data": {"imageFrame": "neon", "effect": None, "grid": {"size": 64}}},
            GM_FIELDS,
        )

        self.assertEqual(
            cleaned["data"],
            {"imageFrame": "neon", "effect": None, "grid": {"size": 64}},
        )
        with self.assertRaises(ProtocolError):
            clean_patch(self.table, {"data": {"imageFrame": "velvet"}}, GM_FIELDS)

    def test_cloned_tables_keep_image_frames(self):
        TableObject.objects.create(
            table=self.table, kind="map", layer="map", data={"imageFrame": "iron"}
        )

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertEqual(
            copy.tableobject_set.get(kind="map").data["imageFrame"], "iron"
        )


class ImageFrameClientTests(SimpleTestCase):
    """The client's frame names (imageFrames.js) and labels follow ``IMAGE_FRAMES``."""

    def test_the_javascript_names_match_the_server(self):
        source = (OBJECTS_JS / "imageFrames.js").read_text(encoding="utf-8")
        block = re.search(r"IMAGE_FRAME_NAMES = [^\[]*\[(.*?)\]", source, re.DOTALL)
        self.assertIsNotNone(block)
        self.assertEqual(tuple(re.findall(r'"(\w+)"', block.group(1))), IMAGE_FRAMES)

    def test_every_drawn_frame_has_a_known_name(self):
        names = []
        for module in (
            "imageFrames.js",
            "imageFramesSet2.js",
            "imageFramesSet3.js",
            "imageFramesSet4.js",
        ):
            source = (OBJECTS_JS / module).read_text(encoding="utf-8")
            names += re.findall(r'^\s*name: "(\w+)",$', source, re.MULTILINE)
        self.assertTrue(names)
        self.assertLessEqual(set(names), set(IMAGE_FRAMES))
        self.assertEqual(len(names), len(set(names)))

    def test_every_frame_has_a_label(self):
        labels = table_labels()
        for name in ("title", "none", "hint", *IMAGE_FRAMES):
            with self.subTest(name=name):
                self.assertIn(f"imageFrame.{name}", labels)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class ImageFrameUpdateTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []
        self.image = TableObject.objects.create(
            table=self.table, kind="image", width=200, height=100, data={"x": 1}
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

    async def update(self, socket, data):
        await socket.send_json_to(
            {"type": "object.update", "id": str(self.image.pk), "patch": {"data": data}}
        )

    async def test_gm_sets_and_removes_an_image_frame_for_everyone(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        for frame in ("gilded", None):
            await self.update(gm, {"imageFrame": frame})

            for socket in (gm, player):
                messages = await receive_until(socket, has_message("object.upserted"))
                upserted = next(m for m in messages if m["type"] == "object.upserted")
                self.assertEqual(
                    upserted["object"]["data"], {"x": 1, "imageFrame": frame}
                )
            await self.image.arefresh_from_db()
            self.assertEqual(self.image.data["imageFrame"], frame)

    async def test_unknown_frames_are_refused(self):
        gm = await self.join(self.gm)

        await self.update(gm, {"imageFrame": "velvet"})

        messages = await receive_until(gm, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        await self.image.arefresh_from_db()
        self.assertEqual(self.image.data, {"x": 1})

    async def test_players_may_not_set_an_image_frame(self):
        await database_sync_to_async(self.image.controlled_by.add)(self.player)
        player = await self.join(self.player)

        await self.update(player, {"imageFrame": "wood"})

        messages = await receive_until(player, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        await self.image.arefresh_from_db()
        self.assertNotIn("imageFrame", self.image.data)

    async def test_duplicates_keep_the_frame(self):
        self.image.data = {"imageFrame": "polaroid"}
        await database_sync_to_async(self.image.save)()
        gm = await self.join(self.gm)

        await gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.image.pk)],
                "x": 0,
                "y": 0,
                "request": "r1",
            }
        )

        messages = await receive_until(gm, has_message("object.duplicated"))
        reply = next(m for m in messages if m["type"] == "object.duplicated")
        copy = await TableObject.objects.aget(pk=reply["ids"][0])
        self.assertEqual(copy.data["imageFrame"], "polaroid")
