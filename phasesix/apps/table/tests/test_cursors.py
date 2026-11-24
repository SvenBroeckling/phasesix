import re
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase

from apps.campaigns.models import Campaign
from apps.table import consumers, preferences, table_settings
from apps.table.labels import table_labels
from apps.table.models import Table, TablePreferences
from apps.table.protocol import ProtocolError
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world


class GhostCursorSocketTests(TableSocketTestMixin, TestCase):
    """Everyone's mouse pointers, relayed live and never stored."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        # A world viewable campaign, so the stranger may watch as a viewer.
        cls.campaign.visibility = Campaign.Visibility.PUBLIC
        cls.campaign.save(update_fields=["visibility"])

    def test_a_cursor_reaches_everyone_else_with_its_style(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        other = self.join(self.other_player)
        viewer = self.join(self.stranger)

        player.send_json_to({"type": "cursor", "x": 120.5, "y": -40})
        expected = {
            "type": "cursor",
            "x": 120.5,
            "y": -40.0,
            "by": self.player.pk,
            "name": "table-player",
            "gm": False,
            "style": "arrow",
        }
        self.assertEqual(gm.receive_json_from(), expected)
        self.assertEqual(other.receive_json_from(), expected)
        # Viewers watch along; the sender gets no echo.
        self.assertEqual(viewer.receive_json_from(), expected)
        self.assertTrue(player.receive_nothing())

    def test_a_cursor_carries_the_senders_style(self):
        TablePreferences.objects.create(user=self.player, cursor_style="wand")
        TablePreferences.objects.create(user=self.gm, cursor_style="retired")
        gm = self.join(self.gm)
        player = self.join(self.player)

        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertEqual((gm.receive_json_from())["style"], "wand")
        # An unknown stored style shows as the arrow.
        gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertEqual((player.receive_json_from())["style"], "arrow")

    def test_a_changed_style_shows_after_a_few_seconds(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now, style in ((100, None), (101, "comet"), (106, None)):
                if style:
                    preferences.save_preferences(self.player, {"cursor_style": style})
                clock.monotonic.return_value = now
                player.send_json_to({"type": "cursor", "x": now, "y": 0})
                player.handled()
        styles = [(gm.receive_json_from())["style"] for _ in range(3)]
        # Read once on the first cursor, again after CURSOR_STYLE_SECONDS.
        self.assertEqual(styles, ["arrow", "arrow", "comet"])
        self.assertTrue(gm.receive_nothing())

    def test_the_gms_cursor_reaches_the_players(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        message = player.receive_json_from()
        self.assertEqual((message["by"], message["gm"]), (self.gm.pk, True))
        self.assertTrue(gm.receive_nothing())

    def test_leave_and_disconnect_drop_the_cursor(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        # Leaving before any cursor was shown sends nothing.
        player.send_json_to({"type": "cursor.leave"})
        self.assertTrue(gm.receive_nothing())

        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        gm.receive_json_from()
        player.send_json_to({"type": "cursor.leave"})
        leave = {"type": "cursor.leave", "by": self.player.pk}
        self.assertEqual(gm.receive_json_from(), leave)

        player.send_json_to({"type": "cursor", "x": 3, "y": 4})
        gm.receive_json_from()
        player.disconnect()
        self.assertEqual(gm.receive_json_from(), leave)

    def test_viewers_cursors_are_refused(self):
        gm = self.join(self.gm)
        viewer = self.join(self.stranger)
        for message_type in ("cursor", "cursor.leave"):
            with self.subTest(message_type=message_type):
                viewer.send_json_to({"type": message_type, "x": 1, "y": 2})
                self.assertEqual(
                    viewer.receive_json_from(),
                    {"type": "error", "message": "viewers cannot change the table"},
                )
        self.assertTrue(gm.receive_nothing())

    def test_cursors_are_dropped_while_the_gm_switched_them_off(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        other = self.join(self.other_player)

        # Players may not switch them.
        player.send_json_to({"type": "table.update", "patch": {"cursors": False}})
        self.assertEqual((player.receive_json_from())["type"], "error")

        gm.send_json_to({"type": "table.update", "patch": {"cursors": False}})
        for socket in (gm, player, other):
            updated = socket.receive_json_from()
            self.assertEqual(updated["type"], "table.updated")
            self.assertIs(updated["table"]["cursors"], False)

        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertTrue(player.receive_nothing())
        self.assertTrue(gm.receive_nothing())
        self.assertTrue(other.receive_nothing())

        # Switched on again, they are relayed at once.
        gm.send_json_to({"type": "table.update", "patch": {"cursors": True}})
        for socket in (gm, player, other):
            socket.receive_json_from()
        player.send_json_to({"type": "cursor", "x": 5, "y": 6})
        self.assertEqual((other.receive_json_from())["x"], 5)

    def test_a_table_switched_off_before_connecting_relays_nothing(self):
        Table.objects.filter(pk=self.table.pk).update(settings={"cursors": False})
        gm = self.join(self.gm)
        player = self.join(self.player)
        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertTrue(gm.receive_nothing())

    def test_cursors_are_throttled_per_socket(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.02, 100.04, 100.06, 100.09, 100.12):
                clock.monotonic.return_value = now
                player.send_json_to({"type": "cursor", "x": now, "y": 0})
                # Handled while the clock shows ``now``.
                player.handled()
        received = [(gm.receive_json_from())["x"] for _ in range(3)]
        # At most one per CURSOR_MIN_INTERVAL (0.05 s): the rest are dropped silently.
        self.assertEqual(received, [100, 100.06, 100.12])
        self.assertTrue(gm.receive_nothing())

    def test_invalid_cursors_are_refused(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        for cursor, error in (
            ({"x": 1}, "y must be a number"),
            ({"x": "1", "y": 2}, "x must be a number"),
            ({"x": 1e7, "y": 2}, "x is out of range"),
        ):
            with self.subTest(cursor=cursor):
                player.send_json_to({"type": "cursor", **cursor})
                self.assertEqual(
                    player.receive_json_from(),
                    {"type": "error", "message": error},
                )
        self.assertTrue(gm.receive_nothing())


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
        self.assertEqual(len(set(preferences.CURSOR_STYLES)), 18)
        labels = table_labels()
        for style in preferences.CURSOR_STYLES:
            with self.subTest(style=style):
                self.assertIn(f"cursor.style.{style}", labels)


class CursorSettingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_the_switch_is_cleaned_and_stored(self):
        self.assertTrue(table_settings.cursors_enabled(self.table))
        self.assertIs(self.table.as_dict()["cursors"], True)
        for value in (0, 1, "false", None, {}):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                table_settings.clean_table_patch(self.table, {"cursors": value})

        cleaned = table_settings.clean_table_patch(self.table, {"cursors": False})
        self.assertEqual(cleaned, {"cursors": False})
        table_settings.apply_table_patch(self.table, cleaned)
        self.table.refresh_from_db()
        self.assertIs(self.table.settings["cursors"], False)
        self.assertIs(self.table.as_dict()["cursors"], False)

        # A broken stored value reads as on.
        self.table.settings = {"cursors": "no"}
        self.assertTrue(table_settings.cursors_enabled(self.table))
