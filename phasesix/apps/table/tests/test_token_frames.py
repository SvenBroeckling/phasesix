from importlib import import_module

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.apps import apps
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from apps.table import protocol
from apps.table.models import TableObject
from apps.table.preferences import TOKEN_FRAMES
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)

strip_migration = import_module("apps.table.migrations.0021_strip_token_border_style")


class CleanTokenLookTests(SimpleTestCase):
    def test_a_known_frame_is_kept_and_anything_else_means_default(self):
        for frame in TOKEN_FRAMES:
            with self.subTest(frame=frame):
                self.assertEqual(protocol.clean_token_frame(frame), frame)
        for value in (None, "lava", "", 3, ["vine"], {"frame": "vine"}):
            with self.subTest(value=value):
                self.assertIsNone(protocol.clean_token_frame(value))

    def test_the_retired_line_style_and_glow_are_dropped(self):
        self.assertEqual(
            protocol.clean_border(
                {"color": "#112233", "width": 5, "style": "dashed", "glow": 12}
            ),
            {"color": "#112233", "width": 5},
        )


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TokenFrameUpdateTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.token = TableObject.objects.create(
            table=self.table,
            kind="token",
            name="Hero",
            character=self.character,
            data={"border": {"color": "#c9a227", "width": 3}, "shape": "round"},
        )
        self.token.controlled_by.add(self.player)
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

    async def update(self, socket, data):
        await socket.send_json_to(
            {"type": "object.update", "id": str(self.token.pk), "patch": {"data": data}}
        )
        return await socket.receive_json_from()

    async def stored(self):
        token = await database_sync_to_async(TableObject.objects.get)(pk=self.token.pk)
        return token.data

    async def test_the_gm_sets_and_clears_a_tokens_frame_for_everyone(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        message = await self.update(gm, {"frame": "thorns"})
        self.assertEqual(message["object"]["data"]["frame"], "thorns")
        self.assertEqual(
            (await player.receive_json_from())["object"]["data"]["frame"], "thorns"
        )
        self.assertEqual((await self.stored())["frame"], "thorns")

        # null: the token follows its player's frame again.
        message = await self.update(gm, {"frame": None})
        self.assertIsNone(message["object"]["data"]["frame"])
        self.assertEqual((await self.stored())["border"]["width"], 3)

    async def test_an_unknown_frame_is_stored_as_default(self):
        gm = await self.join(self.gm)

        message = await self.update(gm, {"frame": "lava"})

        self.assertIsNone(message["object"]["data"]["frame"])
        self.assertIsNone((await self.stored())["frame"])

    async def test_a_border_loses_its_retired_style_and_glow(self):
        gm = await self.join(self.gm)

        await self.update(
            gm, {"border": {"color": "#00ff00", "width": 6, "style": "glow", "glow": 9}}
        )

        self.assertEqual(
            (await self.stored())["border"], {"color": "#00ff00", "width": 6}
        )

    async def test_a_player_may_not_change_the_frame_of_their_token(self):
        player = await self.join(self.player)

        error = await self.update(player, {"frame": "neon"})

        self.assertEqual(error["type"], "error")
        self.assertIn("not allowed to change", error["message"])
        self.assertNotIn("frame", await self.stored())


class StripBorderStyleMigrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_tokens_lose_style_and_glow_and_keep_the_rest(self):
        legacy = TableObject.objects.create(
            table=self.table,
            kind="token",
            data={
                "border": {
                    "color": "#123456",
                    "width": 7,
                    "style": "double",
                    "glow": 4,
                },
                "shape": "square",
                "frame": "vine",
            },
        )
        current = TableObject.objects.create(
            table=self.table,
            kind="token",
            data={"border": {"color": "#654321", "width": 2}},
        )
        odd = TableObject.objects.create(
            table=self.table, kind="token", data={"border": "gold"}
        )
        note = TableObject.objects.create(
            table=self.table, kind="note", data={"border": {"style": "dashed"}}
        )

        strip_migration.strip_border_style(apps, None)

        for obj in (legacy, current, odd, note):
            obj.refresh_from_db()
        self.assertEqual(
            legacy.data,
            {
                "border": {"color": "#123456", "width": 7},
                "shape": "square",
                "frame": "vine",
            },
        )
        self.assertEqual(current.data, {"border": {"color": "#654321", "width": 2}})
        self.assertEqual(odd.data, {"border": "gold"})
        # Only tokens had a line style.
        self.assertEqual(note.data, {"border": {"style": "dashed"}})
