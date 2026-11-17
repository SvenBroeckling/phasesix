from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import TransactionTestCase, override_settings

from apps.table import presence, protocol
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class ProtocolVersionTests(TransactionTestCase):
    """The consumer tells every client its protocol version first and serves
    only clients of the same version, or of none."""

    def setUp(self):
        create_table_world(self)
        self.sockets = []

    async def open(self, user, query=""):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/{query}",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.keep_protocol = True
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        return socket

    async def test_the_same_version_and_no_version_are_served(self):
        # No version: a page loaded before versions existed.
        for query in (f"?v={protocol.PROTOCOL_VERSION}", ""):
            with self.subTest(query=query):
                socket = await self.open(self.player, query)
                self.assertEqual(
                    await socket.receive_json_from(),
                    {"type": "protocol", "version": protocol.PROTOCOL_VERSION},
                )
                state = await socket.receive_json_from()
                self.assertEqual(state["type"], "state")
                await socket.send_json_to({"type": "ping", "x": 1, "y": 2})
                await socket.handled()

    async def test_another_version_gets_the_servers_version_and_is_closed(self):
        gm = await self.open(self.gm, f"?v={protocol.PROTOCOL_VERSION}")
        await gm.receive_json_from()
        await gm.receive_json_from()
        # Older, newer (after a rollback) and unreadable versions alike.
        for version in (
            protocol.PROTOCOL_VERSION - 1,
            protocol.PROTOCOL_VERSION + 1,
            "",
            "abc",
            "1.5",
            "9" * 40,
        ):
            with self.subTest(version=version):
                socket = await self.open(self.player, f"?v={version}")
                self.assertEqual(
                    await socket.receive_json_from(),
                    {"type": "protocol", "version": protocol.PROTOCOL_VERSION},
                )
                # No state, and the dedicated close code.
                self.assertEqual(
                    await socket.receive_output(),
                    {"type": "websocket.close", "code": protocol.CLOSE_PROTOCOL},
                )
        # Nobody joined the table for the others, and the GM heard nothing.
        people = await database_sync_to_async(presence.current)(self.table)
        self.assertEqual([person["user_id"] for person in people], [self.gm.pk])
        self.assertTrue(await gm.receive_nothing())
