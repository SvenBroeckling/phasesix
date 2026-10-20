import re
from pathlib import Path
from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from apps.campaigns.models import Campaign
from apps.table import consumers, preferences, table_settings
from apps.table.models import Table, TablePreferences
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class GhostCursorSocketTests(TransactionTestCase):
    """Everyone's mouse pointers, relayed live and never stored."""

    def setUp(self):
        create_table_world(self)
        # A world viewable campaign, so the stranger may watch as a viewer.
        self.campaign.visibility = Campaign.Visibility.PUBLIC
        self.campaign.save(update_fields=["visibility"])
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
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket

    async def test_a_cursor_reaches_everyone_else_with_its_style(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        other = await self.join(self.other_player)
        viewer = await self.join(self.stranger)

        await player.send_json_to({"type": "cursor", "x": 120.5, "y": -40})
        expected = {
            "type": "cursor",
            "x": 120.5,
            "y": -40.0,
            "by": self.player.pk,
            "name": "table-player",
            "gm": False,
            "style": "arrow",
        }
        self.assertEqual(await gm.receive_json_from(), expected)
        self.assertEqual(await other.receive_json_from(), expected)
        # Viewers watch along; the sender gets no echo.
        self.assertEqual(await viewer.receive_json_from(), expected)
        self.assertTrue(await player.receive_nothing())

    async def test_a_cursor_carries_the_senders_style(self):
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.player, cursor_style="wand"
        )
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.gm, cursor_style="retired"
        )
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertEqual((await gm.receive_json_from())["style"], "wand")
        # An unknown stored style shows as the arrow.
        await gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertEqual((await player.receive_json_from())["style"], "arrow")

    async def test_a_changed_style_shows_after_a_few_seconds(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now, style in ((100, None), (101, "comet"), (106, None)):
                if style:
                    await database_sync_to_async(preferences.save_preferences)(
                        self.player, {"cursor_style": style}
                    )
                clock.monotonic.return_value = now
                await player.send_json_to({"type": "cursor", "x": now, "y": 0})
                self.assertTrue(await player.receive_nothing(0.05))
        styles = []
        while not await gm.receive_nothing():
            styles.append((await gm.receive_json_from())["style"])
        # Read once on the first cursor, again after CURSOR_STYLE_SECONDS.
        self.assertEqual(styles, ["arrow", "arrow", "comet"])

    async def test_the_gms_cursor_reaches_the_players(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        message = await player.receive_json_from()
        self.assertEqual((message["by"], message["gm"]), (self.gm.pk, True))
        self.assertTrue(await gm.receive_nothing())

    async def test_leave_and_disconnect_drop_the_cursor(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        # Leaving before any cursor was shown sends nothing.
        await player.send_json_to({"type": "cursor.leave"})
        self.assertTrue(await gm.receive_nothing())

        await player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        await gm.receive_json_from()
        await player.send_json_to({"type": "cursor.leave"})
        leave = {"type": "cursor.leave", "by": self.player.pk}
        self.assertEqual(await gm.receive_json_from(), leave)

        await player.send_json_to({"type": "cursor", "x": 3, "y": 4})
        await gm.receive_json_from()
        await player.disconnect()
        self.sockets.remove(player)
        self.assertEqual(await gm.receive_json_from(), leave)

    async def test_viewers_cursors_are_refused(self):
        gm = await self.join(self.gm)
        viewer = await self.join(self.stranger)
        for message_type in ("cursor", "cursor.leave"):
            with self.subTest(message_type=message_type):
                await viewer.send_json_to({"type": message_type, "x": 1, "y": 2})
                self.assertEqual(
                    await viewer.receive_json_from(),
                    {"type": "error", "message": "viewers cannot change the table"},
                )
        self.assertTrue(await gm.receive_nothing())

    async def test_cursors_are_dropped_while_the_gm_switched_them_off(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        other = await self.join(self.other_player)

        await gm.send_json_to({"type": "table.update", "patch": {"cursors": False}})
        for socket in (gm, player, other):
            updated = await socket.receive_json_from()
            self.assertEqual(updated["type"], "table.updated")
            self.assertIs(updated["table"]["cursors"], False)

        await player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        await gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertTrue(await player.receive_nothing())
        self.assertTrue(await gm.receive_nothing())
        self.assertTrue(await other.receive_nothing())

        # Switched on again, they are relayed at once.
        await gm.send_json_to({"type": "table.update", "patch": {"cursors": True}})
        for socket in (gm, player, other):
            await socket.receive_json_from()
        await player.send_json_to({"type": "cursor", "x": 5, "y": 6})
        self.assertEqual((await other.receive_json_from())["x"], 5)

    async def test_a_table_switched_off_before_connecting_relays_nothing(self):
        await database_sync_to_async(Table.objects.filter(pk=self.table.pk).update)(
            settings={"cursors": False}
        )
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertTrue(await gm.receive_nothing())

    async def test_cursors_are_throttled_per_socket(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.02, 100.04, 100.06, 100.09, 100.12):
                clock.monotonic.return_value = now
                await player.send_json_to({"type": "cursor", "x": now, "y": 0})
                # Let the consumer handle it while the clock shows ``now``.
                self.assertTrue(await player.receive_nothing(0.05))
        received = []
        while not await gm.receive_nothing():
            received.append((await gm.receive_json_from())["x"])
        # At most one per CURSOR_MIN_INTERVAL (0.05 s): the rest are dropped silently.
        self.assertEqual(received, [100, 100.06, 100.12])

    async def test_invalid_cursors_are_refused(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        for cursor, error in (
            ({"x": 1}, "y must be a number"),
            ({"x": "1", "y": 2}, "x must be a number"),
            ({"x": 1e7, "y": 2}, "x is out of range"),
        ):
            with self.subTest(cursor=cursor):
                await player.send_json_to({"type": "cursor", **cursor})
                self.assertEqual(
                    await player.receive_json_from(),
                    {"type": "error", "message": error},
                )
        self.assertTrue(await gm.receive_nothing())

    async def test_players_may_not_switch_cursors(self):
        player = await self.join(self.player)
        await player.send_json_to({"type": "table.update", "patch": {"cursors": False}})
        message = await player.receive_json_from()
        self.assertEqual(message["type"], "error")
        table = await database_sync_to_async(Table.objects.get)(pk=self.table.pk)
        self.assertTrue(table_settings.cursors_enabled(table))


class CursorStyleRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_styles(self):
        source = (
            Path(consumers.__file__).parent
            / "static"
            / "table"
            / "js"
            / "cursorStyles.js"
        ).read_text(encoding="utf-8")
        block = re.search(r"CURSOR_STYLES = .*?\[(.*?)\]", source, re.DOTALL).group(1)

        self.assertEqual(
            tuple(re.findall(r'"(\w+)"', block)), preferences.CURSOR_STYLES
        )
        self.assertEqual(preferences.DEFAULT_CURSOR_STYLE, "arrow")
        self.assertEqual(len(set(preferences.CURSOR_STYLES)), 15)


class CursorSettingTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_cursors_are_on_by_default(self):
        self.assertTrue(table_settings.cursors_enabled(self.table))
        self.assertIs(self.table.as_dict()["cursors"], True)

    def test_the_switch_is_cleaned_and_stored(self):
        cleaned = table_settings.clean_table_patch(self.table, {"cursors": False})
        self.assertEqual(cleaned, {"cursors": False})
        table_settings.apply_table_patch(self.table, cleaned)
        self.table.refresh_from_db()
        self.assertIs(self.table.settings["cursors"], False)
        self.assertIs(self.table.as_dict()["cursors"], False)

    def test_only_booleans_are_accepted(self):
        for value in (0, 1, "false", None, {}):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                table_settings.clean_table_patch(self.table, {"cursors": value})

    def test_a_broken_stored_value_reads_as_on(self):
        self.table.settings = {"cursors": "no"}
        self.assertTrue(table_settings.cursors_enabled(self.table))
