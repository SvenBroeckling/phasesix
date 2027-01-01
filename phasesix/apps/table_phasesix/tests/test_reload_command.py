"""``manage.py reload_open_tables``: open table pages reload once after a deploy."""

from io import StringIO
from unittest import mock

from asgiref.sync import async_to_sync, sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.management import call_command
from django.test import TransactionTestCase, override_settings
from taflor_server.routing import websocket_urlpatterns

from apps.table_phasesix.tests.utils import create_table_world

HOST = "phasesix.org"


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class ReloadOpenTablesTests(TransactionTestCase):
    """Through Taflor's own consumer, because the group names and the message are not part
    of its API: if an update changes them, these tests fail."""

    def setUp(self):
        create_table_world(self)
        # The origin check copies ALLOWED_HOSTS at import.
        for route in websocket_urlpatterns:
            patcher = mock.patch.object(route.callback, "allowed_origins", [HOST])
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_command(self, *args):
        out = StringIO()
        call_command("reload_open_tables", *args, stdout=out)
        return out.getvalue().strip()

    async def messages(self, table, user, *args):
        """What a page of ``user`` at ``table`` hears: the server's first message, and the
        ``protocol`` messages while the command runs with ``args``."""
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{table.pk}/",
            headers=[(b"origin", f"https://{HOST}".encode())],
        )
        socket.scope["user"] = user
        try:
            connected, _code = await socket.connect()
            self.assertTrue(connected)
            first = await socket.receive_json_from(timeout=5)
            while (await socket.receive_json_from(timeout=5))["type"] != "state":
                pass
            await sync_to_async(self.run_command)(*args)
            heard = []
            while not await socket.receive_nothing(timeout=0.3):
                heard.append(await socket.receive_json_from())
        finally:
            await socket.disconnect()
        return first, [message for message in heard if message["type"] == "protocol"]

    def test_every_open_page_hears_another_version_once(self):
        for table, user in (
            (self.table, self.gm),
            (self.table, self.player),
            (self.master_table, self.staff),
        ):
            with self.subTest(user=user.username):
                first, heard = async_to_sync(self.messages)(table, user)

                # The same message as the server's own, only with another version:
                # the page reloads on a whole number that isn't its own.
                self.assertEqual(first.keys(), {"type", "version"})
                self.assertEqual(first["type"], "protocol")
                self.assertGreater(first["version"], 0)
                self.assertEqual(heard, [{"type": "protocol", "version": 0}])

    def test_a_dry_run_sends_nothing(self):
        _first, heard = async_to_sync(self.messages)(self.table, self.gm, "--dry-run")

        self.assertEqual(heard, [])

    def test_it_prints_how_many_tables_it_addressed(self):
        self.assertEqual(
            self.run_command("--dry-run"),
            "2 tables would be told to reload their open pages.",
        )
        self.assertEqual(
            self.run_command(), "2 tables told to reload their open pages."
        )
