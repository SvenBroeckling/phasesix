"""Saved views: each user's own named views on a table (``saved_views.set``)."""

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from apps.campaigns.models import Campaign
from apps.table.models import SavedView
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world

VIEW = {"id": "v1", "name": "Gate", "x": 0, "y": 0, "scale": 1}


class SavedViewTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        # A world viewable campaign, so the stranger may watch as a viewer.
        cls.campaign.visibility = Campaign.Visibility.PUBLIC
        cls.campaign.save(update_fields=["visibility"])

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def stored(self, user):
        return [view.as_dict() for view in self.table.saved_views.filter(user=user)]

    def test_each_user_saves_views_only_their_own_sockets_receive(self):
        gm, state = self.join(self.gm)
        self.assertEqual(state["saved_views"], [])
        self.assertNotIn("saved_views", state["table"])
        player, _ = self.join(self.player)
        other_tab, _ = self.join(self.player)
        viewer, state = self.join(self.stranger)
        self.assertEqual(state["saved_views"], [])

        views = [
            {
                "id": "a1b2c3d4",
                "name": "  Crypt gate ",
                "x": 1.234,
                "y": -5,
                "scale": 2,
            },
            {"id": "z9", "name": "Altar", "x": 0, "y": 0, "scale": 0.123456},
        ]
        player.send_json_to({"type": "saved_views.set", "saved_views": views})
        saved = [
            {"id": "a1b2c3d4", "name": "Crypt gate", "x": 1.23, "y": -5, "scale": 2},
            {"id": "z9", "name": "Altar", "x": 0, "y": 0, "scale": 0.1235},
        ]
        updated = {"type": "saved_views.updated", "saved_views": saved}
        # The sender and the player's other tab, nobody else.
        self.assertEqual(player.receive_json_from(), updated)
        self.assertEqual(other_tab.receive_json_from(), updated)
        for socket in (gm, player, other_tab, viewer):
            self.assertTrue(socket.receive_nothing())
        self.assertEqual(self.stored(self.player), saved)

        # The GM's own list is separate; the whole list is replaced, in its order.
        gm.send_json_to(
            {"type": "saved_views.set", "saved_views": [VIEW, {**VIEW, "id": "v0"}]}
        )
        self.assertEqual(
            [view["id"] for view in (gm.receive_json_from())["saved_views"]],
            ["v1", "v0"],
        )
        player.send_json_to({"type": "saved_views.set", "saved_views": saved[1:]})
        self.assertEqual((player.receive_json_from())["saved_views"], saved[1:])
        other_tab.receive_json_from()
        self.assertEqual(self.stored(self.player), saved[1:])
        self.assertEqual(len(self.stored(self.gm)), 2)

        # A socket that joins later starts with its user's list.
        _late, state = self.join(self.player)
        self.assertEqual(state["saved_views"], saved[1:])

    def test_invalid_lists_and_viewers_are_refused(self):
        player, _ = self.join(self.player)
        for value, error in (
            (None, "saved_views must be a list"),
            ({}, "saved_views must be a list"),
            (
                [{**VIEW, "id": f"v{i}"} for i in range(25)],
                "you can keep at most 24 saved views on a table",
            ),
            (
                [{**VIEW, "zoom": 1}],
                "a saved view must be an object with id, name, x, y and scale",
            ),
            (["Gate"], "a saved view must be an object with id, name, x, y and scale"),
            ([{**VIEW, "id": ""}], "a saved view needs a short id"),
            ([{**VIEW, "id": 7}], "a saved view needs a short id"),
            ([{**VIEW, "id": "a b"}], "a saved view needs a short id"),
            ([{**VIEW, "id": "x" * 33}], "a saved view needs a short id"),
            (
                [{**VIEW, "name": "  "}],
                "a saved view's name must have 1 to 60 characters",
            ),
            (
                [{**VIEW, "name": "x" * 61}],
                "a saved view's name must have 1 to 60 characters",
            ),
            ([{**VIEW, "x": "0"}], "x must be a number"),
            ([{**VIEW, "y": 2e6}], "y is out of range"),
            ([{**VIEW, "scale": 7}], "scale is out of range"),
            ([VIEW, VIEW], "saved views must have different ids"),
        ):
            with self.subTest(value=value):
                player.send_json_to({"type": "saved_views.set", "saved_views": value})
                self.assertEqual(
                    player.receive_json_from(),
                    {"type": "error", "message": error},
                )
        self.assertEqual(self.stored(self.player), [])

        for user in (self.stranger, AnonymousUser()):
            with self.subTest(viewer=user):
                viewer, state = self.join(user)
                self.assertEqual(state["saved_views"], [])
                viewer.send_json_to({"type": "saved_views.set", "saved_views": [VIEW]})
                self.assertEqual(
                    viewer.receive_json_from(),
                    {"type": "error", "message": "viewers cannot change the table"},
                )
        self.assertFalse(SavedView.objects.exists())
