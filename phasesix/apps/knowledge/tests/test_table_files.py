import re
import time
from unittest import mock
from urllib.parse import urlsplit

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from apps.knowledge.images import (
    TABLE_UPLOAD_URL_SALT,
    UPLOAD_URL_SALT,
    sign_upload,
)
from apps.knowledge.kinds.tables import ObjectsIndex
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.test_tables import TableFixture
from apps.knowledge.tests.utils import image_bytes
from apps.table import operations
from apps.table.models import TableObject
from apps.table.tests.utils import media_bytes, stored_table_files


def sent(group_send, group):
    """The messages ``group_send`` sent to ``group``, in order."""
    return [call.args[1] for call in group_send.call_args_list if call.args[0] == group]


@mock.patch("apps.table.protocol.group_send")
class TableUploadTest(TableFixture):
    def setUp(self):
        super().setUp()
        # No Authorization header and CSRF checks like a plain curl.
        self.curl = Client(enforce_csrf_checks=True)
        self.objects_path = f"/tables/{self.table.pk}/objects/index.md"

    def upload_url(self, fields, token=None):
        """The site path of the URL the ``table_upload_url`` tool returns."""
        text = self.call(
            "table_upload_url", token=token, path=self.objects_path, fields=fields
        )
        return urlsplit(re.search(r"https?://\S+/llm/table-upload/\S+", text)[0]).path

    def put(self, url, data, content_type="application/octet-stream"):
        with self.captureOnCommitCallbacks(execute=True):
            return self.curl.put(url, data, content_type)

    def created(self, response):
        self.assertEqual(response.status_code, 201, response.content)
        return TableObject.objects.get(pk=response.json()["id"])

    def assertRefused(self, response, status, message):
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn(message, response.content.decode())

    def test_a_map_spans_its_columns_with_the_table_grid(self, group_send):
        url = self.upload_url(
            {
                "kind": "map",
                "name": "Cave",
                "columns": 10,
                "locked": True,
                "position": {"col": 30, "row": 0},
                "grid": {"color": "#ffffff", "offset": [5, 0], "snap": False},
                "fog": {"enabled": True, "style": "stars"},
            }
        )
        response = self.put(url, image_bytes(size=(200, 100)))
        obj = self.created(response)

        self.assertEqual((obj.kind, obj.layer, obj.name), ("map", "map", "Cave"))
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (1500, 0, 500, 250))
        self.assertTrue(obj.locked)
        grid = obj.data["grid"]
        self.assertEqual(
            (grid["enabled"], grid["size"], grid["unit"], grid["amount"]),
            (True, 50, "ft", 5),
        )
        self.assertEqual((grid["color"], grid["offsetX"]), ("#ffffff", 5))
        self.assertIs(grid["snap"], False)
        self.assertEqual(obj.data["fog"], {"enabled": True, "style": "stars"})
        # A map is kept as a location of the plot, which only the GM hears of.
        self.assertEqual((obj.location.plot, obj.location.name), (self.plot, "Cave"))
        self.assertNotEqual(obj.location.image.name, obj.file.name)
        gm_shape = obj.as_dict(for_gm=True)
        self.assertEqual(gm_shape["plot_item"]["kind"], "location")
        self.assertEqual(
            sent(group_send, self.table.players_group),
            [{"type": "object.upserted", "object": obj.as_dict()}],
        )
        self.assertEqual(
            sent(group_send, self.table.gm_group),
            [{"type": "object.upserted", "object": gm_shape}],
        )
        location_path = f"/plots/{self.plot.pk}/locations/{obj.location_id}.md"
        self.assertEqual(
            response.json()["kept_as"],
            {"kind": "location", "name": "Cave", "path": location_path},
        )
        doc = self.read(f"/tables/{self.table.pk}/objects/{obj.pk}.md")
        self.assertIn(location_path, doc)

        # Without grid fields the map's grid is off; without a name (a raw
        # body has no file name) nothing is kept.
        response = self.put(self.upload_url({"kind": "map"}), image_bytes())
        obj = self.created(response)
        self.assertFalse(obj.data["grid"]["enabled"])
        self.assertEqual(obj.data["grid"]["size"], 50)
        self.assertIsNone(obj.plot_item)
        self.assertIsNone(response.json()["kept_as"])
        self.assertIn("no name", response.json()["not_kept"])

        # keep_as "none" keeps nothing.
        url = self.upload_url({"kind": "image", "name": "Sketch", "keep_as": "none"})
        response = self.put(url, image_bytes())
        self.assertIsNone(self.created(response).plot_item)
        self.assertEqual(response.json()["not_kept"], 'keep_as is "none"')

        # A hidden image reaches the game master only.
        group_send.reset_mock()
        url = self.upload_url(
            {"kind": "image", "width": 300, "hidden": True, "layer": "map"}
        )
        file = SimpleUploadedFile("Old letter.gif", image_bytes("GIF", (60, 40)))
        with self.captureOnCommitCallbacks(execute=True):
            response = self.curl.post(url, {"file": file})
        obj = self.created(response)
        self.assertEqual(
            response.json()["path"], f"/llm/tables/{self.table.pk}/objects/{obj.pk}.md"
        )
        self.assertEqual(
            (obj.kind, obj.layer, obj.name), ("image", "map", "Old letter")
        )
        # An image is kept as a handout by default, named like the object.
        self.assertEqual(obj.handout.name, "Old letter")
        self.assertEqual((obj.width, obj.height, obj.hidden), (300, 200, True))
        self.assertTrue(obj.file.name.endswith(".gif"))
        self.assertEqual(sent(group_send, self.table.players_group), [])
        self.assertEqual(len(sent(group_send, self.table.gm_group)), 1)

    def test_audio_and_video_get_a_player(self, group_send):
        url = self.upload_url({"kind": "audio", "loop": True, "volume": 0.5})
        audio = self.created(self.put(url, media_bytes("audio/mpeg")))
        self.assertEqual((audio.kind, audio.width, audio.height), ("audio", 320, 112))
        self.assertEqual(
            (audio.data["playback"]["loop"], audio.data["playback"]["volume"]),
            (True, 0.5),
        )
        self.assertTrue(audio.file.name.endswith(".mp3"))

        video = self.created(
            self.put(self.upload_url({"kind": "video"}), media_bytes("video/webm"))
        )
        self.assertEqual((video.kind, video.layer), ("video", "objects"))
        self.assertTrue(video.file.name.endswith(".webm"))
        self.assertFalse(video.data["playback"]["loop"])

    def test_auto_finds_a_free_spot(self, group_send):
        first = self.created(
            self.put(self.upload_url({"kind": "image"}), image_bytes(size=(80, 80)))
        )
        second = self.created(
            self.put(self.upload_url({"kind": "image"}), image_bytes(size=(80, 80)))
        )
        self.assertNotEqual((first.x, first.y), (second.x, second.y))

        # The position is placed when the file arrives, not when signing.
        url = self.upload_url(
            {"kind": "image", "position": {"near": str(self.trap.pk)}}
        )
        self.trap.x = 5000
        self.trap.save()
        obj = self.created(self.put(url, image_bytes(size=(40, 40))))
        self.assertGreater(obj.x, 5000 + self.trap.width)

        url = self.upload_url(
            {"kind": "image", "position": {"on": str(self.map.pk), "col": 2, "row": 1}}
        )
        self.map.rotation = 90
        self.map.save()
        obj = self.created(self.put(url, image_bytes(size=(40, 40))))
        self.assertEqual(obj.rotation, 90)

    def test_the_tool_checks_the_fields(self, group_send):
        missing = "00000000-0000-0000-0000-000000000000"
        for fields, message in (
            ({"kind": "note"}, "kind: one of map, image, audio, video"),
            ({"kind": "image", "columns": 3}, "unknown field 'columns' for a image"),
            ({"kind": "map", "columns": 3, "width": 90}, "columns or width"),
            ({"kind": "map", "columns": 0}, "columns: must be from 1 to 1000"),
            ({"kind": "map", "grid": {"size": 2}}, "grid.size"),
            ({"kind": "map", "grid": {"step": 2}}, "grid: unknown key 'step'"),
            ({"kind": "map", "grid": {"unit": "km"}}, "grid.unit"),
            ({"kind": "map", "fog": {"style": "smog"}}, "fog: unknown fog style"),
            ({"kind": "map", "fog": "on"}, "fog: fog must be an object"),
            (
                {"kind": "map", "grid": {"snap": "no"}},
                "grid.snap: expected true or false",
            ),
            ({"kind": "image", "width": "big"}, "width: expected a number"),
            ({"kind": "image", "keep_as": "npc"}, "keep_as: one of handout"),
            ({"kind": "map", "keep_as": "handout"}, "name: required to keep"),
            ({"kind": "audio", "volume": 2}, "volume: must be from 0 to 1"),
            ({"kind": "video", "hidden": "yes"}, "hidden: expected true or false"),
            ({"kind": "image", "position": "left"}, "position:"),
            ({"kind": "image", "position": {"near": missing}}, "no object"),
            # Objects of other tables are no objects of this one.
            (
                {"kind": "image", "position": {"near": str(self.other_object.pk)}},
                "no object",
            ),
            (
                {
                    "kind": "image",
                    "position": {"on": str(self.trap.pk), "col": 0, "row": 0},
                },
                "not on the map layer",
            ),
        ):
            with self.subTest(fields=fields):
                text = self.call(
                    "table_upload_url",
                    path=self.objects_path,
                    fields=fields,
                    expect_error=True,
                )
                self.assertIn(message, text)
        text = self.call(
            "table_upload_url",
            path=f"/tables/{self.table.pk}.md",
            fields={"kind": "map"},
            expect_error=True,
        )
        self.assertIn("the object list of a table", text)

    def test_wrong_files_are_refused_and_leave_the_url_usable(self, group_send):
        before = stored_table_files()
        url = self.upload_url({"kind": "audio"})
        self.assertRefused(self.put(url, image_bytes()), 400, "not audio")
        image_url = self.upload_url({"kind": "image"})
        self.assertRefused(
            self.put(image_url, media_bytes("audio/ogg")), 400, "Unsupported image"
        )
        self.assertRefused(self.put(image_url, b""), 400, "request body")
        self.assertEqual(stored_table_files(), before)
        group_send.assert_not_called()
        self.created(self.put(url, media_bytes("audio/ogg")))
        # The URL works once.
        self.assertRefused(self.put(url, image_bytes()), 410, "already been used")
        self.assertIn("table_upload_url", self.put(url, image_bytes()).content.decode())
        self.assertEqual(self.table.tableobject_set.filter(kind="audio").count(), 1)

        # A write that fails after storing a file leaves no file behind.
        def write(doc, fields):
            operations.create_file_object(
                self.table, self.user, image_bytes(), "image/png", 0, 0
            )
            raise ValidationError("later")

        before = stored_table_files()
        with mock.patch.object(ObjectsIndex, "write", write):
            text = self.call(
                "write",
                path=self.objects_path,
                fields={"kind": "note"},
                expect_error=True,
            )
        self.assertEqual(text, "later")
        self.assertEqual(stored_table_files(), before)
        self.assertFalse(self.table.tableobject_set.filter(kind="image").exists())

    @override_settings(TABLE_MAX_UPLOAD_MB=1)
    def test_files_above_the_size_limit_are_refused(self, group_send):
        data = image_bytes() + b"\0" * (1024 * 1024)
        url = self.upload_url({"kind": "image"})
        self.assertRefused(self.put(url, data), 413, "larger than 1 MB")
        file = SimpleUploadedFile("big.png", data)
        self.assertRefused(self.curl.post(url, {"file": file}), 413, "larger than 1 MB")
        self.assertEqual(self.table.tableobject_set.filter(kind="image").count(), 0)

    def test_expired_tampered_and_revoked_urls_are_refused(self, group_send):
        # Only the game master gets and uses a URL.
        for token in (self.player_token, self.outsider_token):
            with self.subTest(token=token):
                text = self.call(
                    "table_upload_url",
                    token=token,
                    path=self.objects_path,
                    fields={"kind": "map"},
                    expect_error=True,
                )
                self.assertIn("Only the game master", text)
        # Signed for a player by hand: the upload checks the role again.
        signed = sign_upload(
            AccessToken.objects.get(user=self.player),
            self.objects_path,
            {"kind": "map"},
            salt=TABLE_UPLOAD_URL_SALT,
        )
        response = self.put(f"/llm/table-upload/{signed}", image_bytes())
        self.assertRefused(response, 403, "Only the game master")
        self.assertEqual(self.table.tableobject_set.filter(kind="map").count(), 1)

        with mock.patch(
            "django.core.signing.time.time", return_value=time.time() - 16 * 60
        ):
            expired = self.upload_url({"kind": "image"})
        self.assertRefused(self.put(expired, image_bytes()), 410, "expired")

        url = self.upload_url({"kind": "image"})
        signed = url.removeprefix("/llm/table-upload/")
        payload = signing.loads(signed, salt=TABLE_UPLOAD_URL_SALT)
        payload["options"]["hidden"] = True
        forged = signing.dumps(
            payload, key="not-the-secret", salt=TABLE_UPLOAD_URL_SALT
        )
        # An image_upload_url signature is no table upload URL, and back.
        image_signed = signing.dumps(payload, salt=UPLOAD_URL_SALT)
        for bad in (signed[:-2], forged, image_signed):
            with self.subTest(bad=bad[-6:]):
                response = self.put(f"/llm/table-upload/{bad}", image_bytes())
                self.assertRefused(response, 400, "not a valid upload URL")
        response = self.curl.put(f"/llm/upload/{signed}", image_bytes(), "image/png")
        self.assertRefused(response, 400, "not a valid upload URL")

        self.user.access_tokens.all().delete()
        self.assertRefused(self.put(url, image_bytes()), 403, "has been revoked")
        self.assertEqual(self.table.tableobject_set.filter(kind="image").count(), 0)
        group_send.assert_not_called()

    def test_the_object_list_documents_the_file_kinds(self, group_send):
        text = self.read(self.objects_path)
        for heading in ("### map", "### image", "### audio", "### video"):
            self.assertIn(heading, text)
        self.assertIn("`columns`", text)
        text = self.call(
            "write",
            path=self.objects_path,
            fields={"kind": "map", "columns": 4},
            expect_error=True,
        )
        self.assertIn("call the table_upload_url tool", text)
