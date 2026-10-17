"""Multi-client scenarios for the table websocket: a GM and two players.

``tests.py`` covers each message type on its own. These tests follow one
change through every connected client, so a hidden object never leaks to a
player and permissions follow GM changes (hide, lock, controlled_by) at once.
"""

import functools
import json
import uuid
from unittest import expectedFailure

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.test import TransactionTestCase, override_settings

from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import IN_MEMORY_LAYERS, create_table_world


def scenario(test):
    """Disconnect every socket the test opened, also when it fails.

    Django runs async test methods through ``async_to_sync`` and never calls
    ``asyncTearDown``, so the sockets are closed here.
    """

    @functools.wraps(test)
    async def wrapper(self):
        try:
            await test(self)
        finally:
            for socket in self.sockets:
                try:
                    await socket.disconnect()
                except Exception:  # noqa: BLE001 - a crashed consumer re-raises here
                    pass

    return wrapper


def known_bug(test):
    """Mark an async scenario as an expected failure.

    ``unittest.expectedFailure`` has no effect on async test methods, because
    Django replaces them by an ``async_to_sync`` wrapper that drops the marker.
    The test runs from a sync method instead. Once the bug is fixed the test
    reports an unexpected success: then remove this decorator.
    """
    test = scenario(test)

    @functools.wraps(test)
    def wrapper(self):
        async_to_sync(test)(self)

    return expectedFailure(wrapper)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableScenarioTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.map = TableObject.objects.create(
            table=self.table, kind="image", name="Map", layer="map", z=1
        )
        self.secret = TableObject.objects.create(
            table=self.table, kind="image", name="Secret", hidden=True, z=2
        )
        self.hero = TableObject.objects.create(
            table=self.table, kind="token", name="Hero", z=3
        )
        self.hero.controlled_by.add(self.player)
        self.sockets = []

    async def connect(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        if connected:
            self.sockets.append(socket)
        return connected, socket

    async def join(self, user):
        connected, socket = await self.connect(user)
        self.assertTrue(connected)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def join_all(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        other, _ = await self.join(self.other_player)
        return gm, player, other

    async def leave(self, socket):
        self.sockets.remove(socket)
        await socket.disconnect()

    async def update(self, socket, obj, **patch):
        await socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )

    async def preview(self, socket, obj, **patch):
        await socket.send_json_to(
            {"type": "object.preview", "id": str(obj.pk), "patch": patch}
        )

    async def send_raw_x(self, socket, literal):
        """Move the hero to x given as a raw JSON number literal."""
        message = {"type": "object.update", "id": str(self.hero.pk), "patch": {}}
        await socket.send_to(
            text_data=json.dumps(message).replace("{}", f'{{"x": {literal}}}')
        )

    async def assert_error(self, socket, object_id=None):
        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "error", message)
        if object_id is not None:
            self.assertEqual(message["id"], str(object_id))
        return message

    async def assert_silent(self, *sockets):
        for socket in sockets:
            self.assertTrue(await socket.receive_nothing())

    async def assert_alive(self, socket):
        """The socket still answers after a rejected message."""
        await self.update(socket, self.hero, x=1)
        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted", message)

    async def get(self, obj):
        return await database_sync_to_async(TableObject.objects.get)(pk=obj.pk)

    @staticmethod
    def names(state):
        return [obj["name"] for obj in state["objects"]]

    # Access

    async def participants_only(self):
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        await database_sync_to_async(self.campaign.save)()

    async def assert_denied(self, user):
        connected, socket = await self.connect(user)
        self.assertTrue(connected)
        self.assertEqual(
            await socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )

    @scenario
    async def test_anonymous_and_strangers_only_watch_while_members_connect(self):
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                _socket, state = await self.join(user)
                self.assertEqual(state["me"]["role"], "viewer")
        await self.participants_only()
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                await self.assert_denied(user)
        for user in (self.gm, self.player, self.other_player):
            with self.subTest(user=user):
                _socket, state = await self.join(user)
                self.assertEqual(state["me"]["user_id"], user.pk)

    @scenario
    async def test_player_who_left_the_campaign_reconnects_only_as_viewer(self):
        player, _ = await self.join(self.player)
        await self.leave(player)
        await database_sync_to_async(
            lambda: self.character.__class__.objects.filter(
                pk=self.character.pk
            ).update(campaign=None)
        )()
        _socket, state = await self.join(self.player)
        self.assertEqual(state["me"]["role"], "viewer")
        await self.leave(_socket)
        await self.participants_only()
        await self.assert_denied(self.player)

    # Hide / unhide

    @scenario
    async def test_hide_and_unhide_reach_every_player(self):
        gm, player, other = await self.join_all()

        await self.update(gm, self.hero, hidden=True)
        self.assertTrue((await gm.receive_json_from())["object"]["hidden"])
        for socket in (player, other):
            self.assertEqual(
                await socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.hero.pk)},
            )

        # Hiding an object that is already hidden sends nothing new to players.
        await self.update(gm, self.hero, hidden=True, x=40)
        await gm.receive_json_from()
        await self.assert_silent(player, other)

        await self.update(gm, self.hero, hidden=False)
        await gm.receive_json_from()
        for socket in (player, other):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["x"], 40)
            self.assertEqual(message["object"]["controlled_by"], [self.player.pk])

    @scenario
    async def test_hidden_object_is_unknown_to_players(self):
        gm, player, other = await self.join_all()

        await self.update(player, self.secret, x=5)
        hidden_error = await self.assert_error(player, self.secret.pk)
        missing = uuid.uuid4()
        await player.send_json_to(
            {"type": "object.update", "id": str(missing), "patch": {"x": 5}}
        )
        missing_error = await self.assert_error(player, missing)
        # Same answer as for an id that doesn't exist: nothing to learn.
        self.assertEqual(hidden_error["message"], missing_error["message"])

        await self.preview(player, self.secret, x=5)
        await self.assert_error(player, self.secret.pk)
        await self.assert_silent(gm, other)
        self.assertEqual((await self.get(self.secret)).x, 0)

    @scenario
    async def test_previews_of_hidden_objects_stay_with_the_gm(self):
        gm, player, other = await self.join_all()
        second_gm, _ = await self.join(self.gm)

        await self.preview(gm, self.secret, x=10, y=20)
        message = await second_gm.receive_json_from()
        self.assertEqual(message["type"], "object.preview")
        self.assertEqual(message["id"], str(self.secret.pk))
        self.assertEqual(message["by"], self.gm.pk)
        await self.assert_silent(gm, player, other)

    @scenario
    async def test_hiding_an_object_stops_a_players_drag(self):
        gm, player, other = await self.join_all()

        await self.preview(player, self.hero, x=10)
        self.assertEqual((await other.receive_json_from())["type"], "object.preview")
        await gm.receive_json_from()

        await self.update(gm, self.hero, hidden=True)
        await gm.receive_json_from()
        await player.receive_json_from()
        await other.receive_json_from()

        await self.preview(player, self.hero, x=20)
        await self.assert_error(player, self.hero.pk)
        await self.update(player, self.hero, x=20)
        await self.assert_error(player, self.hero.pk)
        await self.assert_silent(gm, other)
        self.assertEqual((await self.get(self.hero)).x, 0)

    @scenario
    async def test_hidden_object_created_for_a_player_appears_when_unhidden(self):
        gm, player, other = await self.join_all()

        await gm.send_json_to(
            {"type": "object.create", "kind": "token", "hidden": True,
             "controlled_by": [self.other_player.pk]}
        )  # fmt: skip
        created = (await gm.receive_json_from())["object"]
        await self.assert_silent(player, other)
        token = await database_sync_to_async(TableObject.objects.get)(pk=created["id"])

        await self.update(other, token, x=3)
        await self.assert_error(other, token.pk)

        await self.update(gm, token, hidden=False)
        await gm.receive_json_from()
        for socket in (player, other):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["id"], created["id"])

        await self.update(other, token, x=3)
        for socket in (gm, player, other):
            self.assertEqual((await socket.receive_json_from())["object"]["x"], 3)

    # Delete

    @scenario
    async def test_deleting_hidden_and_visible_objects(self):
        gm, player, other = await self.join_all()
        second_gm, _ = await self.join(self.gm)

        await gm.send_json_to({"type": "object.delete", "id": str(self.secret.pk)})
        for socket in (gm, second_gm):
            self.assertEqual(
                await socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.secret.pk)},
            )
        await self.assert_silent(player, other)

        await gm.send_json_to({"type": "object.delete", "id": str(self.secret.pk)})
        await self.assert_error(gm, self.secret.pk)

        await other.send_json_to({"type": "object.delete", "id": str(self.map.pk)})
        await self.assert_error(other, self.map.pk)
        await self.assert_silent(gm, player)

        await gm.send_json_to({"type": "object.delete", "id": str(self.map.pk)})
        for socket in (gm, second_gm, player, other):
            self.assertEqual(
                await socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.map.pk)},
            )

    @scenario
    async def test_moving_a_deleted_object_is_rejected(self):
        gm, player, other = await self.join_all()
        await gm.send_json_to({"type": "object.delete", "id": str(self.hero.pk)})
        for socket in (gm, player, other):
            await socket.receive_json_from()

        await self.update(player, self.hero, x=1)
        await self.assert_error(player, self.hero.pk)
        await self.preview(player, self.hero, x=1)
        await self.assert_error(player, self.hero.pk)
        await self.assert_silent(gm, other)

    # controlled_by

    @scenario
    async def test_controlled_by_changes_take_effect_immediately(self):
        gm, player, other = await self.join_all()

        await self.update(other, self.hero, x=1)
        await self.assert_error(other, self.hero.pk)

        await self.update(gm, self.hero, controlled_by=[self.other_player.pk])
        for socket in (gm, player, other):
            message = await socket.receive_json_from()
            self.assertEqual(message["object"]["controlled_by"], [self.other_player.pk])

        await self.update(other, self.hero, x=2)
        for socket in (gm, player, other):
            self.assertEqual((await socket.receive_json_from())["object"]["x"], 2)

        await self.update(player, self.hero, x=3)
        await self.assert_error(player, self.hero.pk)
        await self.preview(player, self.hero, x=3)
        await self.assert_error(player, self.hero.pk)
        await self.assert_silent(gm, other)

    @scenario
    async def test_controlled_by_only_names_campaign_members(self):
        gm, player, _other = await self.join_all()

        await self.update(gm, self.hero, controlled_by=[self.stranger.pk])
        await self.assert_error(gm, self.hero.pk)
        await self.update(player, self.hero, controlled_by=[self.player.pk])
        await self.assert_error(player, self.hero.pk)
        hero = await self.get(self.hero)
        self.assertEqual(
            await database_sync_to_async(hero.controller_ids)(), [self.player.pk]
        )

    @scenario
    async def test_controlled_by_change_of_hidden_object_stays_with_gm(self):
        gm, player, other = await self.join_all()
        await self.update(gm, self.secret, controlled_by=[self.player.pk])
        self.assertEqual(
            (await gm.receive_json_from())["object"]["controlled_by"],
            [self.player.pk],
        )
        await self.assert_silent(player, other)
        await self.update(player, self.secret, x=1)
        await self.assert_error(player, self.secret.pk)

    # Lock

    @scenario
    async def test_lock_blocks_players_but_not_the_gm(self):
        gm, player, other = await self.join_all()

        await self.update(gm, self.hero, locked=True)
        for socket in (gm, player, other):
            self.assertTrue((await socket.receive_json_from())["object"]["locked"])

        await self.update(player, self.hero, x=5)
        await self.assert_error(player, self.hero.pk)
        await self.preview(player, self.hero, x=5)
        await self.assert_error(player, self.hero.pk)
        await self.assert_silent(gm, other)

        await self.update(gm, self.hero, x=6)
        for socket in (gm, player, other):
            self.assertEqual((await socket.receive_json_from())["object"]["x"], 6)

        await self.update(player, self.hero, locked=False)
        await self.assert_error(player, self.hero.pk)

        await self.update(gm, self.hero, locked=False)
        for socket in (gm, player, other):
            await socket.receive_json_from()
        await self.update(player, self.hero, x=7)
        for socket in (gm, player, other):
            self.assertEqual((await socket.receive_json_from())["object"]["x"], 7)

    # Reconnect

    @scenario
    async def test_reconnect_gets_the_current_state(self):
        gm, player, _other = await self.join_all()
        await self.leave(player)

        await self.update(gm, self.map, hidden=True)
        await self.update(gm, self.secret, hidden=False, x=99)
        await self.update(gm, self.hero, locked=True, controlled_by=[])
        for _ in range(3):
            await gm.receive_json_from()

        _player, state = await self.join(self.player)
        self.assertEqual(self.names(state), ["Secret", "Hero"])
        objects = {obj["name"]: obj for obj in state["objects"]}
        self.assertEqual(objects["Secret"]["x"], 99)
        self.assertTrue(objects["Hero"]["locked"])
        self.assertEqual(objects["Hero"]["controlled_by"], [])

        _gm, gm_state = await self.join(self.gm)
        self.assertEqual(self.names(gm_state), ["Map", "Secret", "Hero"])

    @scenario
    async def test_closed_socket_receives_no_broadcasts(self):
        gm, player, other = await self.join_all()
        await self.leave(other)
        await self.update(gm, self.hero, x=11)
        self.assertEqual((await player.receive_json_from())["object"]["x"], 11)
        await gm.receive_json_from()
        await self.assert_silent(other)

    # Malformed messages

    @scenario
    async def test_malformed_messages_get_an_error_and_keep_the_socket(self):
        gm, player, other = await self.join_all()
        hero = str(self.hero.pk)
        for raw in (" ", "not json", "[]", "null", '"text"', "{}"):
            with self.subTest(raw=raw):
                await player.send_to(text_data=raw)
                await self.assert_error(player)
        await player.send_to(bytes_data=b"\x00\x01")
        await self.assert_error(player)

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
                await player.send_json_to(message)
                await self.assert_error(player)
        await self.assert_silent(gm, other)
        self.assertEqual((await self.get(self.hero)).x, 0)
        await self.assert_alive(player)

    @scenario
    async def test_non_finite_numbers_are_rejected(self):
        player, _ = await self.join(self.player)
        for literal in ("NaN", "Infinity", "-Infinity", "1e400"):
            with self.subTest(literal=literal):
                await self.send_raw_x(player, literal)
                await self.assert_error(player, self.hero.pk)
        await self.assert_alive(player)

    @scenario
    async def test_malformed_gm_messages_get_an_error(self):
        gm, player, _other = await self.join_all()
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
                await gm.send_json_to(message)
                await self.assert_error(gm)
        await self.assert_silent(player)
        self.assertEqual(await database_sync_to_async(TableObject.objects.count)(), 3)
        await self.assert_alive(gm)

    # Regressions: unhashable or unconvertible values once escaped the
    # validation, so the consumer raised and closed the sender's socket.

    # Was: consumers.receive: `content.get("type") not in self.handlers`
    # raises TypeError (unhashable type) for a list or object "type".
    @scenario
    async def test_unhashable_message_type_gets_an_error(self):
        player, _ = await self.join(self.player)
        await player.send_json_to({"type": ["object.update"]})
        await self.assert_error(player)
        await self.assert_alive(player)

    # Was: protocol._clean_value: `value not in LAYERS` (a set) raises
    # TypeError for a list or object layer.
    @scenario
    async def test_unhashable_layer_gets_an_error(self):
        gm, _ = await self.join(self.gm)
        await self.update(gm, self.hero, layer=["map"])
        await self.assert_error(gm, self.hero.pk)
        await self.assert_alive(gm)

    # Was: protocol._number: float() of a huge JSON integer raises
    # OverflowError instead of "x is out of range".
    @scenario
    async def test_huge_integer_coordinate_gets_an_error(self):
        player, _ = await self.join(self.player)
        await self.send_raw_x(player, "1" + "0" * 400)
        await self.assert_error(player, self.hero.pk)
        await self.assert_alive(player)

    # Was: protocol._clean_value: character_id / campaign_foe_id go to
    # .filter(pk=value) unchecked; a string raises ValueError, a list TypeError.
    @scenario
    async def test_non_integer_related_ids_get_an_error(self):
        gm, _ = await self.join(self.gm)
        for message in (
            {"type": "object.create", "kind": "token", "character_id": "abc"},
            {"type": "object.create", "kind": "token", "foe_id": [1]},
        ):
            with self.subTest(message=message):
                await gm.send_json_to(message)
                await self.assert_error(gm)
        await self.assert_alive(gm)
