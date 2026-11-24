"""Frames around single images and battlemaps (``data.imageFrame``)."""

import re
from pathlib import Path

from django.test import SimpleTestCase, TestCase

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
from apps.table.tests.sockets import TableSocketTestMixin, receive_until
from apps.table.tests.utils import create_table_world, has_message

OBJECTS_JS = (
    Path(__file__).resolve().parent.parent / "static" / "table" / "js" / "objects"
)


class ImageFrameValidationTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_frames_are_cleaned_refused_and_kept_by_clones(self):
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

        # Every frame is accepted.
        self.assertEqual(len(IMAGE_FRAMES), 30)
        for name in IMAGE_FRAMES:
            with self.subTest(name=name):
                self.assertEqual(clean_image_frame(name), name)

        # None removes the frame.
        self.assertIsNone(clean_image_frame(None))

        # Unknown and non string frames are refused.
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

        # Cloned tables keep image frames.
        TableObject.objects.create(
            table=self.table, kind="map", layer="map", data={"imageFrame": "iron"}
        )

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertEqual(
            copy.tableobject_set.get(kind="map").data["imageFrame"], "iron"
        )


class ImageFrameClientTests(SimpleTestCase):
    """The client's frame names (imageFrames.js) and labels follow ``IMAGE_FRAMES``."""

    def test_the_javascript_names_and_labels_match_the_server(self):
        source = (OBJECTS_JS / "imageFrames.js").read_text(encoding="utf-8")
        block = re.search(r"IMAGE_FRAME_NAMES = [^\[]*\[(.*?)\]", source, re.DOTALL)
        self.assertIsNotNone(block)
        self.assertEqual(tuple(re.findall(r'"(\w+)"', block.group(1))), IMAGE_FRAMES)

        # Every frame has a label.
        labels = table_labels()
        for name in ("title", "none", "hint", *IMAGE_FRAMES):
            with self.subTest(name=name):
                self.assertIn(f"imageFrame.{name}", labels)

    def test_every_drawn_frame_has_a_known_name(self):
        names = []
        for module in (
            "imageFrames.js",
            "imageFramesSet2.js",
            "imageFramesSet3.js",
            "imageFramesSet4.js",
            "imageFramesSet5.js",
        ):
            source = (OBJECTS_JS / module).read_text(encoding="utf-8")
            names += re.findall(r'^\s*name: "(\w+)",$', source, re.MULTILINE)
        self.assertTrue(names)
        self.assertLessEqual(set(names), set(IMAGE_FRAMES))
        self.assertEqual(len(names), len(set(names)))


class ImageFrameUpdateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.image = TableObject.objects.create(
            table=cls.table, kind="image", width=200, height=100, data={"x": 1}
        )

    def update(self, socket, data):
        socket.send_json_to(
            {"type": "object.update", "id": str(self.image.pk), "patch": {"data": data}}
        )

    def test_gm_sets_and_removes_an_image_frame_for_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        for frame in ("gilded", None):
            self.update(gm, {"imageFrame": frame})

            for socket in (gm, player):
                messages = receive_until(socket, has_message("object.upserted"))
                upserted = next(m for m in messages if m["type"] == "object.upserted")
                self.assertEqual(
                    upserted["object"]["data"], {"x": 1, "imageFrame": frame}
                )
            self.image.refresh_from_db()
            self.assertEqual(self.image.data["imageFrame"], frame)

    def test_unknown_frames_are_refused(self):
        gm = self.join(self.gm)

        self.update(gm, {"imageFrame": "velvet"})

        messages = receive_until(gm, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        self.image.refresh_from_db()
        self.assertEqual(self.image.data, {"x": 1})

    def test_players_may_not_set_an_image_frame(self):
        self.image.controlled_by.add(self.player)
        player = self.join(self.player)

        self.update(player, {"imageFrame": "wood"})

        messages = receive_until(player, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        self.image.refresh_from_db()
        self.assertNotIn("imageFrame", self.image.data)

    def test_duplicates_keep_the_frame(self):
        self.image.data = {"imageFrame": "polaroid"}
        self.image.save()
        gm = self.join(self.gm)

        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.image.pk)],
                "x": 0,
                "y": 0,
                "request": "r1",
            }
        )

        messages = receive_until(gm, has_message("object.duplicated"))
        reply = next(m for m in messages if m["type"] == "object.duplicated")
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertEqual(copy.data["imageFrame"], "polaroid")
