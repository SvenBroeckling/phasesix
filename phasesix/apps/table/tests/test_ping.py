from unittest import mock

from django.test import TestCase

from apps.table import consumers
from apps.table.models import TablePreferences
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world


class PingAndViewPullTests(TableSocketTestMixin, TestCase):
    """Pings for everyone and the GM's "bring players' view here"."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_a_players_ping_reaches_everyone_else(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        other = self.join(self.other_player)

        player.send_json_to({"type": "ping", "x": 120.5, "y": -40})
        expected = {
            "type": "ping",
            "x": 120.5,
            "y": -40.0,
            "by": self.player.pk,
            "name": "table-player",
            "gm": False,
            "style": "ripple",
        }
        self.assertEqual(gm.receive_json_from(), expected)
        self.assertEqual(other.receive_json_from(), expected)
        # The pinger shows its own ping locally and gets no echo.
        self.assertTrue(player.receive_nothing())

    def test_a_ping_carries_the_senders_style(self):
        TablePreferences.objects.create(user=self.player, ping_style="lightning")
        TablePreferences.objects.create(user=self.gm, ping_style="portal")
        gm = self.join(self.gm)
        player = self.join(self.player)

        player.send_json_to({"type": "ping", "x": 1, "y": 2})
        self.assertEqual((gm.receive_json_from())["style"], "lightning")
        gm.send_json_to({"type": "ping", "x": 1, "y": 2})
        self.assertEqual((player.receive_json_from())["style"], "portal")

    def test_an_unknown_stored_style_pings_as_ripple(self):
        TablePreferences.objects.create(user=self.player, ping_style="retired")
        gm = self.join(self.gm)
        player = self.join(self.player)

        player.send_json_to({"type": "ping", "x": 1, "y": 2})
        self.assertEqual((gm.receive_json_from())["style"], "ripple")

    def test_the_gms_ping_reaches_the_players(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        gm.send_json_to({"type": "ping", "x": 0, "y": 0})
        message = player.receive_json_from()
        self.assertEqual(
            (message["type"], message["by"], message["gm"]), ("ping", self.gm.pk, True)
        )
        self.assertTrue(gm.receive_nothing())

    def test_invalid_pings_are_refused(self):
        player = self.join(self.player)
        gm = self.join(self.gm)
        for ping, error in (
            ({"x": 1}, "y must be a number"),
            ({"x": "1", "y": 2}, "x must be a number"),
            ({"x": True, "y": 2}, "x must be a number"),
            ({"x": 1e7, "y": 2}, "x is out of range"),
            ({"x": 1, "y": 1e400}, "y is out of range"),
        ):
            with self.subTest(ping=ping):
                player.send_json_to({"type": "ping", **ping})
                self.assertEqual(
                    player.receive_json_from(),
                    {"type": "error", "message": error},
                )
        self.assertTrue(gm.receive_nothing())

    def test_pings_are_throttled_per_socket(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.1, 100.2, 100.3, 101.9, 102.15):
                clock.monotonic.return_value = now
                player.send_json_to({"type": "ping", "x": now, "y": 0})
                # Handled while the clock shows ``now``; dropped pings are
                # silent: no error for the pinger.
                player.handled()
        received = [(gm.receive_json_from())["x"] for _ in range(4)]
        # Three per two seconds: 100.3 and 101.9 are dropped, 102.15 is
        # more than two seconds after the first one.
        self.assertEqual(received, [100, 100.1, 100.2, 102.15])
        self.assertTrue(gm.receive_nothing())
        self.assertTrue(player.receive_nothing())

    def test_gm_brings_the_players_to_a_rect(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        other = self.join(self.other_player)
        rect = {"x": -200, "y": 50.5, "width": 1600, "height": 900}
        gm.send_json_to({"type": "view.pull", "rect": rect})
        expected = {
            "type": "view.pull",
            "rect": {"x": -200.0, "y": 50.5, "width": 1600.0, "height": 900.0},
            "by": self.gm.pk,
        }
        self.assertEqual(player.receive_json_from(), expected)
        self.assertEqual(other.receive_json_from(), expected)
        self.assertTrue(gm.receive_nothing())

    def test_only_the_gm_pulls(self):
        player = self.join(self.player)
        other = self.join(self.other_player)
        gm = self.join(self.gm)
        player.send_json_to(
            {"type": "view.pull", "rect": {"x": 0, "y": 0, "width": 1, "height": 1}}
        )
        self.assertEqual(
            player.receive_json_from(),
            {"type": "error", "message": "only the game master may do this"},
        )
        self.assertTrue(other.receive_nothing())
        self.assertTrue(gm.receive_nothing())

    def test_invalid_rects_are_refused(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        for rect, error in (
            (None, "rect must be an object"),
            ([0, 0, 1, 1], "rect must be an object"),
            ({"x": 0, "y": 0, "width": 0, "height": 1}, "width must be positive"),
            ({"x": 0, "y": 0, "width": 1, "height": -5}, "height must be positive"),
            ({"x": 0, "y": 0, "width": 1}, "height must be a number"),
            ({"x": 2e6, "y": 0, "width": 1, "height": 1}, "x is out of range"),
        ):
            with self.subTest(rect=rect):
                gm.send_json_to({"type": "view.pull", "rect": rect})
                self.assertEqual(
                    gm.receive_json_from(), {"type": "error", "message": error}
                )
        self.assertTrue(player.receive_nothing())

    def test_pulls_are_throttled(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        rect = {"x": 0, "y": 0, "width": 10, "height": 10}
        with mock.patch.object(consumers, "time") as clock:
            for now in (50, 50.2, 50.6):
                clock.monotonic.return_value = now
                gm.send_json_to({"type": "view.pull", "rect": {**rect, "x": now}})
                gm.handled()
        received = [(player.receive_json_from())["rect"]["x"] for _ in range(2)]
        self.assertEqual(received, [50, 50.6])
        self.assertTrue(player.receive_nothing())

    def test_gm_brings_the_players_to_a_picked_point(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        rect = {"x": -200, "y": 50, "width": 1600, "height": 900}
        gm.send_json_to({"type": "view.pull", "rect": rect, "x": 1000, "y": -10})
        # The size of the GM's view, centred on the picked point.
        self.assertEqual(
            (player.receive_json_from())["rect"],
            {"x": 200.0, "y": -460.0, "width": 1600.0, "height": 900.0},
        )

    def test_a_picked_point_at_the_edge_is_clamped(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        edge = 1_000_000
        rect = {"x": 0, "y": 0, "width": 1600, "height": 900}
        gm.send_json_to({"type": "view.pull", "rect": rect, "x": edge, "y": -edge})
        self.assertEqual(
            (player.receive_json_from())["rect"],
            {"x": edge - 1600.0, "y": -edge, "width": 1600.0, "height": 900.0},
        )

    def test_invalid_points_are_refused(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        rect = {"x": 0, "y": 0, "width": 10, "height": 10}
        for point, error in (
            ({"x": 5}, "y must be a number"),
            ({"x": "5", "y": 0}, "x must be a number"),
            ({"x": 0, "y": 2e6}, "y is out of range"),
        ):
            with self.subTest(point=point):
                gm.send_json_to({"type": "view.pull", "rect": rect, **point})
                self.assertEqual(
                    gm.receive_json_from(), {"type": "error", "message": error}
                )
        self.assertTrue(player.receive_nothing())
