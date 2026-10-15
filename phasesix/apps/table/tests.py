import io
import json
import time
from unittest import mock

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.campaigns.models import Campaign
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


def create_table_world(test):
    """A campaign with a GM, a player (one PC), a stranger and one table."""
    from apps.armory.models import CurrencyMap
    from apps.characters.models import Character, Pronoun
    from apps.rules.models import Extension, Lineage

    test.gm = User.objects.create_user("table-gm")
    test.player = User.objects.create_user("table-player")
    test.other_player = User.objects.create_user("table-other-player")
    test.stranger = User.objects.create_user("table-stranger")
    currency = CurrencyMap.objects.create(name="Coins")
    test.campaign = Campaign.objects.create(
        name="Table campaign",
        created_by=test.gm,
        world_extension=Extension.objects.create(
            name_de="World", identifier="world", type="w"
        ),
        epoch_extension=Extension.objects.create(
            name_de="Epoch", identifier="epoch", type="e"
        ),
        currency_map=currency,
    )
    pronoun = Pronoun.objects.create(
        nominative_de="they",
        dative_de="them",
        possessive_de="their",
        copula_verb_de="are",
    )
    lineage = Lineage.objects.create(name_de="Human")
    test.character = Character.objects.create(
        name="Player character",
        created_by=test.player,
        campaign=test.campaign,
        lineage=lineage,
        pronoun=pronoun,
        currency_map=currency,
    )
    Character.objects.create(
        name="Other character",
        created_by=test.other_player,
        campaign=test.campaign,
        lineage=lineage,
        pronoun=pronoun,
        currency_map=currency,
    )
    test.table = Table.objects.create(campaign=test.campaign, name="Ruins")


def image_bytes(size=(10, 10), image_format="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format=image_format)
    return buffer.getvalue()


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableViewTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.list_url = reverse(
            "table:list", kwargs={"campaign_slug": self.campaign.slug}
        )
        self.create_url = reverse(
            "table:create", kwargs={"campaign_slug": self.campaign.slug}
        )
        self.detail_url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.upload_url = reverse("table:upload", kwargs={"pk": self.table.pk})

    def assert_status_by_user(self, method, url, expected, data=None):
        for name, user in (
            ("anonymous", None),
            ("stranger", self.stranger),
            ("player", self.player),
            ("gm", self.gm),
        ):
            with self.subTest(user=name):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = getattr(self.client, method)(url, data or {})
                self.assertEqual(response.status_code, expected[name])

    def test_list_is_only_visible_to_campaign_members(self):
        self.assert_status_by_user(
            "get",
            self.list_url,
            {"anonymous": 403, "stranger": 403, "player": 200, "gm": 200},
        )

    def test_list_shows_create_form_only_to_gm(self):
        self.client.force_login(self.player)
        response = self.client.get(self.list_url)
        self.assertContains(response, self.detail_url)
        self.assertNotContains(response, self.create_url)
        self.client.force_login(self.gm)
        self.assertContains(self.client.get(self.list_url), self.create_url)

    def test_only_gm_creates_tables(self):
        self.assert_status_by_user(
            "post",
            self.create_url,
            {"anonymous": 403, "stranger": 403, "player": 403, "gm": 302},
            data={"name": "Tavern"},
        )
        table = Table.objects.get(name="Tavern")
        self.assertEqual(table.campaign, self.campaign)
        self.assertEqual(Table.objects.count(), 2)

    def test_create_rejects_get_and_empty_name(self):
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(self.create_url).status_code, 405)
        self.assertEqual(self.client.post(self.create_url, {}).status_code, 400)
        self.assertEqual(Table.objects.count(), 1)

    def test_detail_is_only_visible_to_campaign_members(self):
        self.assert_status_by_user(
            "get",
            self.detail_url,
            {"anonymous": 403, "stranger": 403, "player": 200, "gm": 200},
        )

    def test_detail_renders_client_config(self):
        self.client.force_login(self.player)
        response = self.client.get(self.detail_url)
        self.assertContains(response, '<div id="table-root"></div>', html=True)
        self.assertContains(response, "table/js/main.js")
        self.assertContains(response, "table/css/table.css")
        config = json.loads(
            response.content.decode()
            .split('<script id="table-config" type="application/json">')[1]
            .split("</script>")[0]
        )
        self.assertEqual(config["table_id"], self.table.pk)
        self.assertEqual(config["ws_url"], f"ws://testserver/ws/table/{self.table.pk}/")
        self.assertEqual(config["upload_url"], self.upload_url)
        self.assertTrue(config["csrf_token"])

    def test_campaign_page_links_tables_for_members_only(self):
        # The page header needs a backdrop; the test world extension has no image.
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.gif", image_bytes(image_format="GIF"), "image/gif"
        )
        self.campaign.save()
        url = self.campaign.get_absolute_url()
        for user, visible in (
            (self.gm, True),
            (self.player, True),
            (self.stranger, False),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(url)
                if visible:
                    self.assertContains(response, self.list_url)
                else:
                    self.assertNotContains(response, self.list_url)

    def upload(self, content, name, content_type, **data):
        return self.client.post(
            self.upload_url,
            {"file": SimpleUploadedFile(name, content, content_type), **data},
        )

    def test_only_gm_uploads(self):
        for user in (None, self.stranger, self.player):
            self.client.logout()
            if user:
                self.client.force_login(user)
            response = self.upload(image_bytes(), "a.png", "image/png")
            self.assertEqual(response.status_code, 403)
        self.assertFalse(TableObject.objects.exists())

    def test_upload_image_scales_to_world_size(self):
        self.client.force_login(self.gm)
        response = self.upload(
            image_bytes((2048, 1024)),
            "Map of <ruins>.html",
            "image/png",
            x="40",
            y="-5",
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["kind"], "image")
        self.assertEqual(data["name"], "Map of <ruins>")
        self.assertEqual((data["width"], data["height"]), (1024, 512))
        self.assertEqual((data["x"], data["y"]), (40 - 512, -5 - 256))
        self.assertTrue(data["url"].endswith(".png"))
        obj = TableObject.objects.get()
        self.assertEqual(str(obj.pk), data["id"])
        self.assertTrue(obj.file.name.startswith(f"table/{self.table.pk}/"))
        self.assertEqual(obj.created_by, self.gm)

    def test_upload_detects_video_and_audio(self):
        self.client.force_login(self.gm)
        for content_type, kind, extension in (
            ("video/webm", "video", ".webm"),
            ("audio/mpeg", "audio", ".mp3"),
        ):
            with self.subTest(content_type=content_type):
                response = self.upload(b"\x00" * 16, "clip.bin", content_type)
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["kind"], kind)
                self.assertTrue(response.json()["url"].endswith(extension))

    def test_uploaded_media_starts_stopped_with_server_stamp(self):
        self.client.force_login(self.gm)
        before = time.time() * 1000
        video = self.upload(b"\x00" * 16, "clip.webm", "video/webm").json()
        audio = self.upload(b"\x00" * 16, "drone.ogg", "audio/ogg").json()
        image = self.upload(image_bytes(), "a.png", "image/png").json()
        for obj, size in ((video, (480, 270)), (audio, (320, 112))):
            playback = obj["data"]["playback"]
            self.assertEqual((obj["width"], obj["height"]), size)
            self.assertEqual(
                {k: v for k, v in playback.items() if k != "updated_at"},
                {"playing": False, "loop": False, "volume": 0.8, "position": 0},
            )
            self.assertGreaterEqual(playback["updated_at"], before // 1)
        self.assertEqual(image["data"], {})

    def test_upload_rejects_other_files(self):
        self.client.force_login(self.gm)
        for content, content_type in (
            (b"<script>alert(1)</script>", "text/html"),
            (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml"),
            (b"not an image", "image/png"),
            (b"%PDF-1.4", "application/pdf"),
        ):
            with self.subTest(content_type=content_type):
                response = self.upload(content, "file", content_type)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post(self.upload_url).status_code, 400)
        self.assertFalse(TableObject.objects.exists())

    def test_upload_rejects_invalid_position(self):
        self.client.force_login(self.gm)
        for position in ("nan", "inf", "east"):
            response = self.upload(image_bytes(), "a.png", "image/png", x=position)
            self.assertEqual(response.status_code, 400)

    @override_settings(TABLE_MAX_UPLOAD_MB=0)
    def test_upload_enforces_size_limit(self):
        self.client.force_login(self.gm)
        response = self.upload(image_bytes(), "a.png", "image/png")
        self.assertEqual(response.status_code, 413)
        self.assertFalse(TableObject.objects.exists())


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableConsumerTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.visible = TableObject.objects.create(
            table=self.table, kind="image", name="Visible", z=1
        )
        self.hidden = TableObject.objects.create(
            table=self.table, kind="image", name="Secret", hidden=True, z=2
        )
        self.controlled = TableObject.objects.create(
            table=self.table, kind="token", name="Hero", z=3
        )
        self.controlled.controlled_by.add(self.player)
        self.sockets = []

    async def asyncTearDown(self):
        for socket in self.sockets:
            await socket.disconnect()

    async def connect(self, user, origin=b"http://testserver"):
        headers = [(b"origin", origin)] if origin else []
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=headers,
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        if connected:
            self.sockets.append(socket)
        return connected, socket

    async def join(self, user):
        connected, socket = await self.connect(user)
        self.assertTrue(connected)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def get(self, obj):
        return await database_sync_to_async(TableObject.objects.get)(pk=obj.pk)

    async def test_strangers_and_foreign_origins_are_rejected(self):
        for user in (AnonymousUser(), self.stranger):
            connected, _socket = await self.connect(user)
            self.assertFalse(connected)
        connected, _socket = await self.connect(self.gm, origin=b"http://evil.test")
        self.assertFalse(connected)
        connected, _socket = await self.connect(self.gm, origin=None)
        self.assertFalse(connected)

    async def test_unknown_table_is_rejected(self):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            "/ws/table/999999/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = self.gm
        connected, _code = await socket.connect()
        self.assertFalse(connected)

    async def test_state_on_connect_hides_hidden_objects_from_players(self):
        _gm, gm_state = await self.join(self.gm)
        self.assertEqual(gm_state["me"], {"user_id": self.gm.pk, "is_gm": True})
        self.assertEqual(
            gm_state["table"],
            {"id": self.table.pk, "name": "Ruins", "background_color": "#1b1d22"},
        )
        self.assertEqual(
            [obj["name"] for obj in gm_state["objects"]], ["Visible", "Secret", "Hero"]
        )

        _player, player_state = await self.join(self.player)
        self.assertEqual(
            player_state["me"], {"user_id": self.player.pk, "is_gm": False}
        )
        self.assertEqual(
            [obj["name"] for obj in player_state["objects"]], ["Visible", "Hero"]
        )
        hero = player_state["objects"][1]
        self.assertEqual(hero["id"], str(self.controlled.pk))
        self.assertEqual(hero["controlled_by"], [self.player.pk])
        self.assertEqual(
            set(hero),
            {
                "id", "kind", "name", "x", "y", "width", "height", "rotation", "z",
                "layer", "hidden", "locked", "url", "controlled_by", "character_id",
                "campaign_foe_id", "data",
            },
        )  # fmt: skip

    async def test_player_moves_controlled_object(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await player.send_json_to(
            {
                "type": "object.update",
                "id": str(self.controlled.pk),
                "patch": {"x": 10, "y": 20.5, "rotation": 90, "width": 50},
            }
        )
        for socket in (gm, player):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["x"], 10)
            self.assertEqual(message["object"]["width"], 50)
        obj = await self.get(self.controlled)
        self.assertEqual((obj.x, obj.y, obj.rotation), (10, 20.5, 90))

    async def test_player_moves_token_of_own_character(self):
        await database_sync_to_async(
            TableObject.objects.filter(pk=self.visible.pk).update
        )(character=self.character)
        player, _ = await self.join(self.player)
        await player.send_json_to(
            {"type": "object.update", "id": str(self.visible.pk), "patch": {"x": 5}}
        )
        message = await player.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual((await self.get(self.visible)).x, 5)

    async def test_player_may_not_move_other_objects(self):
        locked = await database_sync_to_async(TableObject.objects.create)(
            table=self.table, kind="token", locked=True
        )
        await database_sync_to_async(locked.controlled_by.add)(self.player)
        await database_sync_to_async(self.hidden.controlled_by.add)(self.player)
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        for obj, message in (
            (self.visible, "not allowed to move this object"),
            (locked, "not allowed to move this object"),
            (self.hidden, "unknown object"),
        ):
            for message_type in ("object.update", "object.preview"):
                with self.subTest(obj=obj.name, type=message_type):
                    await player.send_json_to(
                        {"type": message_type, "id": str(obj.pk), "patch": {"x": 99}}
                    )
                    error = await player.receive_json_from()
                    self.assertEqual(
                        error, {"type": "error", "message": message, "id": str(obj.pk)}
                    )
        self.assertTrue(await gm.receive_nothing())
        self.assertEqual((await self.get(self.visible)).x, 0)
        self.assertEqual((await self.get(locked)).x, 0)

    async def test_player_may_only_change_transform_fields(self):
        player, _ = await self.join(self.player)
        for patch in (
            {"name": "Renamed"},
            {"z": 10},
            {"data": {"note": "x"}},
            {"hidden": True},
            {"locked": True},
            {"layer": "map"},
            {"controlled_by": [self.other_player.pk]},
            {"x": 1, "hidden": True},
        ):
            with self.subTest(patch=patch):
                await player.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.controlled.pk),
                        "patch": patch,
                    }
                )
                error = await player.receive_json_from()
                self.assertEqual(error["type"], "error")
                self.assertIn("not allowed to change", error["message"])
        obj = await self.get(self.controlled)
        self.assertEqual((obj.name, obj.x, obj.hidden), ("Hero", 0, False))

    async def test_invalid_patches_are_rejected(self):
        gm, _ = await self.join(self.gm)
        for patch in (
            {"x": "east"},
            {"x": True},
            {"width": 0},
            {"x": 1e12},
            {"z": 1.5},
            {"layer": "sky"},
            {"hidden": "yes"},
            {"data": []},
            {"controlled_by": [self.stranger.pk]},
            {"unknown": 1},
            [],
        ):
            with self.subTest(patch=patch):
                await gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.visible.pk),
                        "patch": patch,
                    }
                )
                self.assertEqual((await gm.receive_json_from())["type"], "error")
        await gm.send_to(text_data="not json")
        self.assertEqual(
            await gm.receive_json_from(), {"type": "error", "message": "invalid json"}
        )
        await gm.send_json_to({"type": "object.update", "id": "nope", "patch": {}})
        self.assertEqual((await gm.receive_json_from())["message"], "unknown object")
        await gm.send_json_to({"type": "table.drop"})
        self.assertEqual(
            (await gm.receive_json_from())["message"], "unknown message type"
        )

    async def test_gm_updates_all_fields_and_merges_data(self):
        await database_sync_to_async(
            TableObject.objects.filter(pk=self.visible.pk).update
        )(data={"grid": {"size": 50}, "border": "gold"})
        gm, _ = await self.join(self.gm)
        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.visible.pk),
                "patch": {
                    "name": "Map",
                    "z": -4,
                    "layer": "map",
                    "locked": True,
                    "controlled_by": [self.player.pk, self.player.pk],
                    "data": {"grid": {"size": 70}},
                },
            }
        )
        obj = (await gm.receive_json_from())["object"]
        self.assertEqual(obj["data"], {"grid": {"size": 70}, "border": "gold"})
        self.assertEqual(obj["controlled_by"], [self.player.pk])
        self.assertEqual((obj["name"], obj["z"], obj["layer"]), ("Map", -4, "map"))
        self.assertTrue(obj["locked"])

    async def test_hiding_and_unhiding_reaches_players_as_delete_and_upsert(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        object_id = str(self.visible.pk)

        await gm.send_json_to(
            {"type": "object.update", "id": object_id, "patch": {"hidden": True}}
        )
        self.assertTrue((await gm.receive_json_from())["object"]["hidden"])
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "object.deleted", "id": object_id},
        )

        # Changes to a hidden object stay with the GM.
        await gm.send_json_to(
            {"type": "object.update", "id": object_id, "patch": {"x": 300}}
        )
        self.assertEqual((await gm.receive_json_from())["object"]["x"], 300)
        await gm.send_json_to(
            {"type": "object.preview", "id": object_id, "patch": {"x": 310}}
        )
        self.assertTrue(await player.receive_nothing())
        self.assertTrue(await gm.receive_nothing())

        await gm.send_json_to(
            {"type": "object.update", "id": object_id, "patch": {"hidden": False}}
        )
        await gm.receive_json_from()
        message = await player.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["x"], 300)
        self.assertFalse(message["object"]["hidden"])

    async def test_preview_goes_to_others_without_persisting(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        other, _ = await self.join(self.other_player)
        await player.send_json_to(
            {
                "type": "object.preview",
                "id": str(self.controlled.pk),
                "patch": {"x": 7, "y": 8},
            }
        )
        expected = {
            "type": "object.preview",
            "id": str(self.controlled.pk),
            "patch": {"x": 7.0, "y": 8.0},
            "by": self.player.pk,
        }
        self.assertEqual(await gm.receive_json_from(), expected)
        self.assertEqual(await other.receive_json_from(), expected)
        self.assertTrue(await player.receive_nothing())
        self.assertEqual((await self.get(self.controlled)).x, 0)

        await gm.send_json_to(
            {"type": "object.preview", "id": str(self.visible.pk), "patch": {"z": 3}}
        )
        self.assertEqual((await gm.receive_json_from())["type"], "error")

    async def test_gm_creates_objects_with_server_ids(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await gm.send_json_to(
            {
                "type": "object.create",
                "kind": "note",
                "x": 12,
                "y": 34,
                "data": {"text": "Hello"},
            }
        )
        created = (await gm.receive_json_from())["object"]
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "object.upserted", "object": created},
        )
        self.assertEqual(created["kind"], "note")
        self.assertEqual(created["layer"], "objects")
        self.assertEqual(created["z"], 4)
        self.assertEqual(created["data"], {"text": "Hello"})
        obj = await database_sync_to_async(TableObject.objects.get)(pk=created["id"])
        self.assertEqual(obj.created_by_id, self.gm.pk)

        await gm.send_json_to(
            {"type": "object.create", "kind": "token", "hidden": True,
             "character_id": self.character.pk}
        )  # fmt: skip
        token = (await gm.receive_json_from())["object"]
        self.assertEqual(token["layer"], "tokens")
        self.assertEqual(token["character_id"], self.character.pk)
        self.assertTrue(await player.receive_nothing())

        for message in (
            {"type": "object.create", "kind": "note", "id": "chosen-by-client"},
            {"type": "object.create", "kind": "image"},
            {"type": "object.create", "kind": "token", "character_id": 999999},
        ):
            with self.subTest(message=message):
                await gm.send_json_to(message)
                self.assertEqual((await gm.receive_json_from())["type"], "error")

        await player.send_json_to({"type": "object.create", "kind": "note"})
        self.assertEqual(
            (await player.receive_json_from())["message"],
            "only the game master may do this",
        )

    async def test_delete_is_gm_only_and_hidden_deletes_stay_with_gm(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await player.send_json_to(
            {"type": "object.delete", "id": str(self.controlled.pk)}
        )
        self.assertEqual((await player.receive_json_from())["type"], "error")

        await gm.send_json_to({"type": "object.delete", "id": str(self.hidden.pk)})
        self.assertEqual(
            await gm.receive_json_from(),
            {"type": "object.deleted", "id": str(self.hidden.pk)},
        )
        self.assertTrue(await player.receive_nothing())

        await gm.send_json_to({"type": "object.delete", "id": str(self.visible.pk)})
        for socket in (gm, player):
            self.assertEqual(
                await socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.visible.pk)},
            )
        remaining = await database_sync_to_async(
            lambda: list(TableObject.objects.values_list("name", flat=True))
        )()
        self.assertEqual(remaining, ["Hero"])

    async def test_upload_is_broadcast_to_connected_clients(self):
        player, _ = await self.join(self.player)
        await sync_to_async(self.client.force_login)(self.gm)
        response = await sync_to_async(self.client.post)(
            reverse("table:upload", kwargs={"pk": self.table.pk}),
            {"file": SimpleUploadedFile("a.png", image_bytes(), "image/png")},
        )
        self.assertEqual(response.status_code, 201)
        message = await player.receive_json_from()
        self.assertEqual(
            message, {"type": "object.upserted", "object": response.json()}
        )

    async def assert_still_serving(self, socket):
        await socket.send_json_to(
            {"type": "object.update", "id": str(self.visible.pk), "patch": {"x": 1}}
        )
        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")

    async def test_malformed_messages_never_close_the_socket(self):
        gm, _ = await self.join(self.gm)
        object_id = str(self.visible.pk)
        for text in (
            "[" * 100_000 + "]" * 100_000,
            '{"type": "object.update", "patch": '
            + '{"a":' * 50_000
            + "1"
            + "}" * 50_000
            + "}",
            "null",
            "[]",
            '"object.update"',
        ):
            with self.subTest(text=text[:40]):
                await gm.send_to(text_data=text)
                self.assertEqual((await gm.receive_json_from())["type"], "error")
        for message in (
            {"type": ["object.update"]},
            {"type": {"a": 1}},
            {"type": "object.update", "id": {"a": 1}, "patch": {"x": 1}},
            {"type": "object.update", "id": 12, "patch": {"x": 1}},
            {"type": "object.update", "id": None, "patch": {"x": 1}},
            {"type": "object.update", "id": object_id, "patch": {"x": 10**400}},
            {"type": "object.update", "id": object_id, "patch": {"z": 10**30}},
            {"type": "object.update", "id": object_id, "patch": {"layer": ["map"]}},
            {"type": "object.update", "id": object_id, "patch": {"layer": {"a": 1}}},
            {"type": "object.update", "id": object_id, "patch": {"name": 5}},
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"controlled_by": [[1]]},
            },
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"controlled_by": [10**30]},
            },
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"data": {"a": [[[[[[[[[[[[[[[[[[1]]]]]]]]]]]]]]]]]]}},
            },
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"data": {"text": "x" * 70_000}},
            },
            {"type": "object.create", "kind": ["note"]},
            {"type": "object.create", "kind": "token", "character_id": "abc"},
            {"type": "object.create", "kind": "token", "character_id": {"a": 1}},
            {"type": "object.create", "kind": "token", "character_id": True},
            {"type": "object.create", "kind": "token", "character_id": 10**30},
            {"type": "object.create", "kind": "token", "campaign_foe_id": -1},
            {"type": "object.create", "kind": "token", "campaign_foe_id": 1.5},
            {"type": "object.preview", "id": object_id, "patch": None},
            {"type": "object.delete", "id": ["x"]},
        ):
            with self.subTest(message=str(message)[:80]):
                await gm.send_json_to(message)
                error = await gm.receive_json_from()
                self.assertEqual(error["type"], "error")
                if message.get("id") == object_id:
                    self.assertEqual(error["id"], object_id)
                else:
                    self.assertNotIn("id", error)
        await self.assert_still_serving(gm)
        self.assertEqual((await self.get(self.visible)).name, "Visible")

    async def test_unexpected_errors_are_reported_not_fatal(self):
        gm, _ = await self.join(self.gm)
        with (
            mock.patch(
                "apps.table.protocol.apply_patch", side_effect=RuntimeError("boom")
            ),
            self.assertLogs("apps.table.consumers", "ERROR"),
        ):
            await gm.send_json_to(
                {"type": "object.update", "id": str(self.visible.pk), "patch": {"x": 9}}
            )
            self.assertEqual(
                await gm.receive_json_from(),
                {
                    "type": "error",
                    "message": "invalid message",
                    "id": str(self.visible.pk),
                },
            )
        await self.assert_still_serving(gm)

    async def test_playback_changes_are_stamped_with_server_time(self):
        await database_sync_to_async(
            TableObject.objects.filter(pk=self.visible.pk).update
        )(kind="audio", data={"title": "Drone"})
        gm, state = await self.join(self.gm)
        player, _ = await self.join(self.player)
        self.assertLessEqual(abs(state["server_time"] - time.time() * 1000), 5000)
        before = int(time.time() * 1000)
        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.visible.pk),
                "patch": {
                    "data": {
                        "playback": {
                            "playing": True,
                            "loop": True,
                            "volume": 0.5,
                            "position": 12.5,
                            "updated_at": 1,
                        }
                    }
                },
            }
        )
        for socket in (gm, player):
            data = (await socket.receive_json_from())["object"]["data"]
            self.assertEqual(data["title"], "Drone")
            self.assertGreaterEqual(data["playback"]["updated_at"], before)
            self.assertEqual(data["playback"]["position"], 12.5)
        stored = (await self.get(self.visible)).data["playback"]
        self.assertGreaterEqual(stored["updated_at"], before)

        for playback in (
            "play",
            {"playing": "yes"},
            {"volume": 2},
            {"volume": -0.1},
            {"position": -1},
            {"position": True},
            {"speed": 2},
        ):
            with self.subTest(playback=playback):
                await gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.visible.pk),
                        "patch": {"data": {"playback": playback}},
                    }
                )
                self.assertEqual((await gm.receive_json_from())["type"], "error")

        await gm.send_json_to(
            {"type": "object.create", "kind": "note", "data": {"playback": {}}}
        )
        created = (await gm.receive_json_from())["object"]
        self.assertGreaterEqual(created["data"]["playback"]["updated_at"], before)
