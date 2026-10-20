from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import TransactionTestCase, override_settings

from apps.table import consumers
from apps.table.models import TablePreferences
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PingAndViewPullTests(TransactionTestCase):
    """Pings for everyone and the GM's "bring players here"."""

    def setUp(self):
        create_table_world(self)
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

    async def test_a_players_ping_reaches_everyone_else(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        other = await self.join(self.other_player)

        await player.send_json_to({"type": "ping", "x": 120.5, "y": -40})
        expected = {
            "type": "ping",
            "x": 120.5,
            "y": -40.0,
            "by": self.player.pk,
            "name": "table-player",
            "gm": False,
            "style": "ripple",
        }
        self.assertEqual(await gm.receive_json_from(), expected)
        self.assertEqual(await other.receive_json_from(), expected)
        # The pinger shows its own ping locally and gets no echo.
        self.assertTrue(await player.receive_nothing())

    async def test_a_ping_carries_the_senders_style(self):
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.player, ping_style="lightning"
        )
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.gm, ping_style="portal"
        )
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await player.send_json_to({"type": "ping", "x": 1, "y": 2})
        self.assertEqual((await gm.receive_json_from())["style"], "lightning")
        await gm.send_json_to({"type": "ping", "x": 1, "y": 2})
        self.assertEqual((await player.receive_json_from())["style"], "portal")

    async def test_an_unknown_stored_style_pings_as_ripple(self):
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.player, ping_style="retired"
        )
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await player.send_json_to({"type": "ping", "x": 1, "y": 2})
        self.assertEqual((await gm.receive_json_from())["style"], "ripple")

    async def test_the_gms_ping_reaches_the_players(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        await gm.send_json_to({"type": "ping", "x": 0, "y": 0})
        message = await player.receive_json_from()
        self.assertEqual(
            (message["type"], message["by"], message["gm"]), ("ping", self.gm.pk, True)
        )
        self.assertTrue(await gm.receive_nothing())

    async def test_invalid_pings_are_refused(self):
        player = await self.join(self.player)
        gm = await self.join(self.gm)
        for ping, error in (
            ({"x": 1}, "y must be a number"),
            ({"x": "1", "y": 2}, "x must be a number"),
            ({"x": True, "y": 2}, "x must be a number"),
            ({"x": 1e7, "y": 2}, "x is out of range"),
            ({"x": 1, "y": 1e400}, "y is out of range"),
        ):
            with self.subTest(ping=ping):
                await player.send_json_to({"type": "ping", **ping})
                self.assertEqual(
                    await player.receive_json_from(),
                    {"type": "error", "message": error},
                )
        self.assertTrue(await gm.receive_nothing())

    async def test_pings_are_throttled_per_socket(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.1, 100.2, 100.3, 101.9, 102.15):
                clock.monotonic.return_value = now
                await player.send_json_to({"type": "ping", "x": now, "y": 0})
                # Let the consumer handle it while the clock shows ``now``.
                self.assertTrue(await player.receive_nothing(0.05))
        received = []
        while not await gm.receive_nothing():
            received.append((await gm.receive_json_from())["x"])
        # Three per two seconds: 100.3 and 101.9 are dropped, 102.15 is
        # more than two seconds after the first one.
        self.assertEqual(received, [100, 100.1, 100.2, 102.15])
        # Dropped pings are silent: no error for the pinger.
        self.assertTrue(await player.receive_nothing())

    async def test_gm_brings_the_players_to_a_rect(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        other = await self.join(self.other_player)
        rect = {"x": -200, "y": 50.5, "width": 1600, "height": 900}
        await gm.send_json_to({"type": "view.pull", "rect": rect})
        expected = {
            "type": "view.pull",
            "rect": {"x": -200.0, "y": 50.5, "width": 1600.0, "height": 900.0},
            "by": self.gm.pk,
        }
        self.assertEqual(await player.receive_json_from(), expected)
        self.assertEqual(await other.receive_json_from(), expected)
        self.assertTrue(await gm.receive_nothing())

    async def test_only_the_gm_pulls(self):
        player = await self.join(self.player)
        other = await self.join(self.other_player)
        gm = await self.join(self.gm)
        await player.send_json_to(
            {"type": "view.pull", "rect": {"x": 0, "y": 0, "width": 1, "height": 1}}
        )
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "error", "message": "only the game master may do this"},
        )
        self.assertTrue(await other.receive_nothing())
        self.assertTrue(await gm.receive_nothing())

    async def test_invalid_rects_are_refused(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        for rect, error in (
            (None, "rect must be an object"),
            ([0, 0, 1, 1], "rect must be an object"),
            ({"x": 0, "y": 0, "width": 0, "height": 1}, "width must be positive"),
            ({"x": 0, "y": 0, "width": 1, "height": -5}, "height must be positive"),
            ({"x": 0, "y": 0, "width": 1}, "height must be a number"),
            ({"x": 2e6, "y": 0, "width": 1, "height": 1}, "x is out of range"),
        ):
            with self.subTest(rect=rect):
                await gm.send_json_to({"type": "view.pull", "rect": rect})
                self.assertEqual(
                    await gm.receive_json_from(), {"type": "error", "message": error}
                )
        self.assertTrue(await player.receive_nothing())

    async def test_pulls_are_throttled(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        rect = {"x": 0, "y": 0, "width": 10, "height": 10}
        with mock.patch.object(consumers, "time") as clock:
            for now in (50, 50.2, 50.6):
                clock.monotonic.return_value = now
                await gm.send_json_to({"type": "view.pull", "rect": {**rect, "x": now}})
                self.assertTrue(await gm.receive_nothing(0.05))
        received = []
        while not await player.receive_nothing():
            received.append((await player.receive_json_from())["rect"]["x"])
        self.assertEqual(received, [50, 50.6])

    async def test_gm_brings_the_players_to_a_picked_point(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        rect = {"x": -200, "y": 50, "width": 1600, "height": 900}
        await gm.send_json_to({"type": "view.pull", "rect": rect, "x": 1000, "y": -10})
        # The size of the GM's view, centred on the picked point.
        self.assertEqual(
            (await player.receive_json_from())["rect"],
            {"x": 200.0, "y": -460.0, "width": 1600.0, "height": 900.0},
        )

    async def test_a_picked_point_at_the_edge_is_clamped(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        edge = 1_000_000
        rect = {"x": 0, "y": 0, "width": 1600, "height": 900}
        await gm.send_json_to(
            {"type": "view.pull", "rect": rect, "x": edge, "y": -edge}
        )
        self.assertEqual(
            (await player.receive_json_from())["rect"],
            {"x": edge - 1600.0, "y": -edge, "width": 1600.0, "height": 900.0},
        )

    async def test_invalid_points_are_refused(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        rect = {"x": 0, "y": 0, "width": 10, "height": 10}
        for point, error in (
            ({"x": 5}, "y must be a number"),
            ({"x": "5", "y": 0}, "x must be a number"),
            ({"x": 0, "y": 2e6}, "y is out of range"),
        ):
            with self.subTest(point=point):
                await gm.send_json_to({"type": "view.pull", "rect": rect, **point})
                self.assertEqual(
                    await gm.receive_json_from(), {"type": "error", "message": error}
                )
        self.assertTrue(await player.receive_nothing())
