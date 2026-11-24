from django.test import TestCase

from apps.table import presence, protocol
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world


class ProtocolVersionTests(TableSocketTestMixin, TestCase):
    """The consumer tells every client its protocol version first and serves
    only clients of the same version, or of none."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def open(self, user, query=""):
        socket = self.sockets.open(
            self.table, user, query_string=query.removeprefix("?").encode()
        )
        socket.keep_protocol = True
        connected, _code = socket.connect()
        self.assertTrue(connected)
        return socket

    def test_the_same_version_and_no_version_are_served(self):
        # No version: a page loaded before versions existed.
        for query in (f"?v={protocol.PROTOCOL_VERSION}", ""):
            with self.subTest(query=query):
                socket = self.open(self.player, query)
                self.assertEqual(
                    socket.receive_json_from(),
                    {"type": "protocol", "version": protocol.PROTOCOL_VERSION},
                )
                state = socket.receive_json_from()
                self.assertEqual(state["type"], "state")
                socket.send_json_to({"type": "ping", "x": 1, "y": 2})
                socket.handled()

    def test_another_version_gets_the_servers_version_and_is_closed(self):
        gm = self.open(self.gm, f"?v={protocol.PROTOCOL_VERSION}")
        gm.receive_json_from()
        gm.receive_json_from()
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
                socket = self.open(self.player, f"?v={version}")
                self.assertEqual(
                    socket.receive_json_from(),
                    {"type": "protocol", "version": protocol.PROTOCOL_VERSION},
                )
                # No state, and the dedicated close code.
                self.assertEqual(
                    socket.receive_output(),
                    {"type": "websocket.close", "code": protocol.CLOSE_PROTOCOL},
                )
        # Nobody joined the table for the others, and the GM heard nothing.
        people = presence.current(self.table)
        self.assertEqual([person["user_id"] for person in people], [self.gm.pk])
        self.assertTrue(gm.receive_nothing())
