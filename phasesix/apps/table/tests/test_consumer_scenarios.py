"""Multi-client scenarios for the table websocket: a GM and two players.

``tests.py`` covers each message type on its own. These tests follow one
change through every connected client, so a hidden object never leaks to a
player and permissions follow GM changes (hide, lock, controlled_by) at once.
"""

import json
import uuid

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from apps.table.models import TableObject
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world


class TableScenarioTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.map = TableObject.objects.create(
            table=cls.table, kind="image", name="Map", layer="map", z=1
        )
        cls.secret = TableObject.objects.create(
            table=cls.table, kind="image", name="Secret", hidden=True, z=2
        )
        cls.hero = TableObject.objects.create(
            table=cls.table, kind="token", name="Hero", z=3
        )
        cls.hero.controlled_by.add(cls.player)

    def connect(self, user):
        socket = self.sockets.open(self.table, user, language=None)
        connected, _code = socket.connect()
        return connected, socket

    def join(self, user):
        connected, socket = self.connect(user)
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def join_all(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        other, _ = self.join(self.other_player)
        return gm, player, other

    def leave(self, socket):
        socket.disconnect()

    def update(self, socket, obj, **patch):
        socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )

    def preview(self, socket, obj, **patch):
        socket.send_json_to(
            {"type": "object.preview", "id": str(obj.pk), "patch": patch}
        )

    def send_raw_x(self, socket, literal):
        """Move the hero to x given as a raw JSON number literal."""
        message = {"type": "object.update", "id": str(self.hero.pk), "patch": {}}
        socket.send_to(
            text_data=json.dumps(message).replace("{}", f'{{"x": {literal}}}')
        )

    def assert_error(self, socket, object_id=None):
        message = socket.receive_json_from()
        self.assertEqual(message["type"], "error", message)
        if object_id is not None:
            self.assertEqual(message["id"], str(object_id))
        return message

    def assert_silent(self, *sockets):
        for socket in sockets:
            self.assertTrue(socket.receive_nothing())

    def assert_alive(self, socket):
        """The socket still answers after a rejected message."""
        self.update(socket, self.hero, x=1)
        message = socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted", message)

    def get(self, obj):
        return TableObject.objects.get(pk=obj.pk)

    @staticmethod
    def names(state):
        return [obj["name"] for obj in state["objects"]]

    # Access

    def participants_only(self):
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        self.campaign.save()

    def assert_denied(self, user):
        connected, socket = self.connect(user)
        self.assertTrue(connected)
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )

    def test_anonymous_and_strangers_only_watch_while_members_connect(self):
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                _socket, state = self.join(user)
                self.assertEqual(state["me"]["role"], "viewer")
        self.participants_only()
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                self.assert_denied(user)
        for user in (self.gm, self.player, self.other_player):
            with self.subTest(user=user):
                _socket, state = self.join(user)
                self.assertEqual(state["me"]["user_id"], user.pk)

    def test_player_who_left_the_campaign_reconnects_only_as_viewer(self):
        player, _ = self.join(self.player)
        self.leave(player)
        self.character.__class__.objects.filter(pk=self.character.pk).update(
            campaign=None
        )
        _socket, state = self.join(self.player)
        self.assertEqual(state["me"]["role"], "viewer")
        self.leave(_socket)
        self.participants_only()
        self.assert_denied(self.player)

    # Hide / unhide

    def test_hide_and_unhide_reach_every_player(self):
        gm, player, other = self.join_all()

        self.update(gm, self.hero, hidden=True)
        self.assertTrue((gm.receive_json_from())["object"]["hidden"])
        for socket in (player, other):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.hero.pk)},
            )

        # Hiding an object that is already hidden sends nothing new to players.
        self.update(gm, self.hero, hidden=True, x=40)
        gm.receive_json_from()
        self.assert_silent(player, other)

        self.update(gm, self.hero, hidden=False)
        gm.receive_json_from()
        for socket in (player, other):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["x"], 40)
            self.assertEqual(message["object"]["controlled_by"], [self.player.pk])

    def test_hidden_object_is_unknown_to_players(self):
        gm, player, other = self.join_all()

        self.update(player, self.secret, x=5)
        hidden_error = self.assert_error(player, self.secret.pk)
        missing = uuid.uuid4()
        player.send_json_to(
            {"type": "object.update", "id": str(missing), "patch": {"x": 5}}
        )
        missing_error = self.assert_error(player, missing)
        # Same answer as for an id that doesn't exist: nothing to learn.
        self.assertEqual(hidden_error["message"], missing_error["message"])

        self.preview(player, self.secret, x=5)
        self.assert_error(player, self.secret.pk)
        self.assert_silent(gm, other)
        self.assertEqual((self.get(self.secret)).x, 0)

    def test_previews_of_hidden_objects_stay_with_the_gm(self):
        gm, player, other = self.join_all()
        second_gm, _ = self.join(self.gm)

        self.preview(gm, self.secret, x=10, y=20)
        message = second_gm.receive_json_from()
        self.assertEqual(message["type"], "object.preview")
        self.assertEqual(message["id"], str(self.secret.pk))
        self.assertEqual(message["by"], self.gm.pk)
        self.assert_silent(gm, player, other)

    def test_hiding_an_object_stops_a_players_drag(self):
        gm, player, other = self.join_all()

        self.preview(player, self.hero, x=10)
        self.assertEqual((other.receive_json_from())["type"], "object.preview")
        gm.receive_json_from()

        self.update(gm, self.hero, hidden=True)
        gm.receive_json_from()
        player.receive_json_from()
        other.receive_json_from()

        self.preview(player, self.hero, x=20)
        self.assert_error(player, self.hero.pk)
        self.update(player, self.hero, x=20)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)
        self.assertEqual((self.get(self.hero)).x, 0)

    def test_hidden_object_created_for_a_player_appears_when_unhidden(self):
        gm, player, other = self.join_all()

        gm.send_json_to(
            {"type": "object.create", "kind": "token", "hidden": True,
             "controlled_by": [self.other_player.pk]}
        )  # fmt: skip
        created = (gm.receive_json_from())["object"]
        self.assert_silent(player, other)
        token = TableObject.objects.get(pk=created["id"])

        self.update(other, token, x=3)
        self.assert_error(other, token.pk)

        self.update(gm, token, hidden=False)
        gm.receive_json_from()
        for socket in (player, other):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["id"], created["id"])

        self.update(other, token, x=3)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 3)

    # Delete

    def test_deleting_hidden_and_visible_objects(self):
        gm, player, other = self.join_all()
        second_gm, _ = self.join(self.gm)

        gm.send_json_to({"type": "object.delete", "id": str(self.secret.pk)})
        for socket in (gm, second_gm):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.secret.pk)},
            )
        self.assert_silent(player, other)

        gm.send_json_to({"type": "object.delete", "id": str(self.secret.pk)})
        self.assert_error(gm, self.secret.pk)

        other.send_json_to({"type": "object.delete", "id": str(self.map.pk)})
        self.assert_error(other, self.map.pk)
        self.assert_silent(gm, player)

        gm.send_json_to({"type": "object.delete", "id": str(self.map.pk)})
        for socket in (gm, second_gm, player, other):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.map.pk)},
            )

    def test_moving_a_deleted_object_is_rejected(self):
        gm, player, other = self.join_all()
        gm.send_json_to({"type": "object.delete", "id": str(self.hero.pk)})
        for socket in (gm, player, other):
            socket.receive_json_from()

        self.update(player, self.hero, x=1)
        self.assert_error(player, self.hero.pk)
        self.preview(player, self.hero, x=1)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)

    # controlled_by

    def test_controlled_by_changes_take_effect_immediately(self):
        gm, player, other = self.join_all()

        self.update(other, self.hero, x=1)
        self.assert_error(other, self.hero.pk)

        self.update(gm, self.hero, controlled_by=[self.other_player.pk])
        for socket in (gm, player, other):
            message = socket.receive_json_from()
            self.assertEqual(message["object"]["controlled_by"], [self.other_player.pk])

        self.update(other, self.hero, x=2)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 2)

        self.update(player, self.hero, x=3)
        self.assert_error(player, self.hero.pk)
        self.preview(player, self.hero, x=3)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)

    def test_controlled_by_only_names_campaign_members(self):
        gm, player, _other = self.join_all()

        self.update(gm, self.hero, controlled_by=[self.stranger.pk])
        self.assert_error(gm, self.hero.pk)
        self.update(player, self.hero, controlled_by=[self.player.pk])
        self.assert_error(player, self.hero.pk)
        hero = self.get(self.hero)
        self.assertEqual(hero.controller_ids(), [self.player.pk])

    def test_controlled_by_change_of_hidden_object_stays_with_gm(self):
        gm, player, other = self.join_all()
        self.update(gm, self.secret, controlled_by=[self.player.pk])
        self.assertEqual(
            (gm.receive_json_from())["object"]["controlled_by"],
            [self.player.pk],
        )
        self.assert_silent(player, other)
        self.update(player, self.secret, x=1)
        self.assert_error(player, self.secret.pk)

    # Lock

    def test_lock_blocks_players_but_not_the_gm(self):
        gm, player, other = self.join_all()

        self.update(gm, self.hero, locked=True)
        for socket in (gm, player, other):
            self.assertTrue((socket.receive_json_from())["object"]["locked"])

        self.update(player, self.hero, x=5)
        self.assert_error(player, self.hero.pk)
        self.preview(player, self.hero, x=5)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)

        self.update(gm, self.hero, x=6)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 6)

        self.update(player, self.hero, locked=False)
        self.assert_error(player, self.hero.pk)

        self.update(gm, self.hero, locked=False)
        for socket in (gm, player, other):
            socket.receive_json_from()
        self.update(player, self.hero, x=7)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 7)

    # Reconnect

    def test_reconnect_gets_the_current_state(self):
        gm, player, _other = self.join_all()
        self.leave(player)

        self.update(gm, self.map, hidden=True)
        self.update(gm, self.secret, hidden=False, x=99)
        self.update(gm, self.hero, locked=True, controlled_by=[])
        for _ in range(3):
            gm.receive_json_from()

        _player, state = self.join(self.player)
        self.assertEqual(self.names(state), ["Secret", "Hero"])
        objects = {obj["name"]: obj for obj in state["objects"]}
        self.assertEqual(objects["Secret"]["x"], 99)
        self.assertTrue(objects["Hero"]["locked"])
        self.assertEqual(objects["Hero"]["controlled_by"], [])

        _gm, gm_state = self.join(self.gm)
        self.assertEqual(self.names(gm_state), ["Map", "Secret", "Hero"])

    def test_closed_socket_receives_no_broadcasts(self):
        gm, player, other = self.join_all()
        self.leave(other)
        self.update(gm, self.hero, x=11)
        self.assertEqual((player.receive_json_from())["object"]["x"], 11)
        gm.receive_json_from()
        self.assert_silent(other)

    # Malformed messages

    def test_malformed_messages_get_an_error_and_keep_the_socket(self):
        gm, player, other = self.join_all()
        hero = str(self.hero.pk)
        for raw in (" ", "not json", "[]", "null", '"text"', "{}"):
            with self.subTest(raw=raw):
                player.send_to(text_data=raw)
                self.assert_error(player)
        player.send_to(bytes_data=b"\x00\x01")
        self.assert_error(player)

        for message in (
            {"type": "object.dance"},
            {"type": "object.update"},
            {"type": "object.update", "id": None, "patch": {"x": 1}},
            {"type": "object.update", "id": 5, "patch": {"x": 1}},
            {"type": "object.update", "id": [hero], "patch": {"x": 1}},
            {"type": "object.update", "id": "no-uuid", "patch": {"x": 1}},
            {"type": "object.update", "id": hero},
            {"type": "object.update", "id": hero, "patch": None},
            {"type": "object.update", "id": hero, "patch": [1]},
            {"type": "object.update", "id": hero, "patch": {"x": "1"}},
            {"type": "object.update", "id": hero, "patch": {"x": True}},
            {"type": "object.update", "id": hero, "patch": {"x": None}},
            {"type": "object.update", "id": hero, "patch": {"width": 0}},
            {"type": "object.update", "id": hero, "patch": {"x": 1e7}},
            {"type": "object.update", "id": hero, "patch": {"x": 1, "y": "2"}},
            {"type": "object.update", "id": hero, "patch": {"x": 1, "colour": 1}},
            {"type": "object.preview", "id": hero, "patch": {"x": [1]}},
        ):
            with self.subTest(message=message):
                player.send_json_to(message)
                self.assert_error(player)
        self.assert_silent(gm, other)
        self.assertEqual((self.get(self.hero)).x, 0)
        self.assert_alive(player)

    def test_non_finite_numbers_are_rejected(self):
        player, _ = self.join(self.player)
        for literal in ("NaN", "Infinity", "-Infinity", "1e400"):
            with self.subTest(literal=literal):
                self.send_raw_x(player, literal)
                self.assert_error(player, self.hero.pk)
        self.assert_alive(player)

    def test_malformed_gm_messages_get_an_error(self):
        gm, player, _other = self.join_all()
        for message in (
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"hidden": "yes"}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"layer": "sky"}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"z": 1.5}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"data": [1]}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"controlled_by": [str(self.player.pk)]}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"data": {"text": "x" * 70_000}}},
            {"type": "object.create", "kind": None},
            {"type": "object.create", "kind": "note", "width": -1},
            {"type": "object.create", "kind": "note", "type2": 1},
            {"type": "object.delete", "id": "no-uuid"},
        ):  # fmt: skip
            with self.subTest(message=message):
                gm.send_json_to(message)
                self.assert_error(gm)
        self.assert_silent(player)
        self.assertEqual(TableObject.objects.count(), 3)
        self.assert_alive(gm)

    # Regressions: unhashable or unconvertible values once escaped the
    # validation, so the consumer raised and closed the sender's socket.

    # Was: consumers.receive: `content.get("type") not in self.handlers`
    # raises TypeError (unhashable type) for a list or object "type".
    def test_unhashable_message_type_gets_an_error(self):
        player, _ = self.join(self.player)
        player.send_json_to({"type": ["object.update"]})
        self.assert_error(player)
        self.assert_alive(player)

    # Was: protocol._clean_value: `value not in LAYERS` (a set) raises
    # TypeError for a list or object layer.
    def test_unhashable_layer_gets_an_error(self):
        gm, _ = self.join(self.gm)
        self.update(gm, self.hero, layer=["map"])
        self.assert_error(gm, self.hero.pk)
        self.assert_alive(gm)

    # Was: protocol._number: float() of a huge JSON integer raises
    # OverflowError instead of "x is out of range".
    def test_huge_integer_coordinate_gets_an_error(self):
        player, _ = self.join(self.player)
        self.send_raw_x(player, "1" + "0" * 400)
        self.assert_error(player, self.hero.pk)
        self.assert_alive(player)

    # Was: protocol._clean_value: character_id / campaign_foe_id go to
    # .filter(pk=value) unchecked; a string raises ValueError, a list TypeError.
    def test_non_integer_related_ids_get_an_error(self):
        gm, _ = self.join(self.gm)
        for message in (
            {"type": "object.create", "kind": "token", "character_id": "abc"},
            {"type": "object.create", "kind": "token", "foe_id": [1]},
        ):
            with self.subTest(message=message):
                gm.send_json_to(message)
                self.assert_error(gm)
        self.assert_alive(gm)
