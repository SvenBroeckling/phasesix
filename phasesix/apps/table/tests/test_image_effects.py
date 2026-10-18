"""Animated effects on single images and battlemaps (``data.effect``)."""

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import TestCase, TransactionTestCase, override_settings

from apps.table.cloning import clone_table
from apps.table.models import TableObject
from apps.table.protocol import (
    GM_FIELDS,
    ProtocolError,
    clean_object_effect,
    clean_patch,
)
from apps.table.routing import websocket_urlpatterns
from apps.table.table_settings import EFFECT_KINDS
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
)


class ImageEffectValidationTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_every_table_effect_is_accepted(self):
        for kind in EFFECT_KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(
                    clean_object_effect({"kind": kind, "intensity": 0.5}),
                    {"kind": kind, "intensity": 0.5},
                )

    def test_missing_keys_are_completed_and_intensity_rounded(self):
        self.assertEqual(
            clean_object_effect({"kind": "fog"}), {"kind": "fog", "intensity": 0.6}
        )
        self.assertEqual(
            clean_object_effect({"intensity": 0.333}),
            {"kind": "none", "intensity": 0.33},
        )
        self.assertIsNone(clean_object_effect(None))

    def test_invalid_effects_are_refused(self):
        for value in (
            "rain",
            ["rain"],
            {"kind": "volcano"},
            {"kind": ["rain"]},
            {"intensity": 0},
            {"intensity": 0.05},
            {"intensity": 1.5},
            {"intensity": True},
            {"intensity": "1"},
            {"intensity": float("nan")},
            {"kind": "rain", "layer": "above"},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_object_effect(value)

    def test_data_patches_clean_the_effect_and_keep_other_keys(self):
        cleaned = clean_patch(
            self.table,
            {
                "data": {
                    "effect": {"kind": "rain", "intensity": 1},
                    "grid": {"size": 64},
                }
            },
            GM_FIELDS,
        )

        self.assertEqual(
            cleaned["data"],
            {"effect": {"kind": "rain", "intensity": 1}, "grid": {"size": 64}},
        )
        with self.assertRaises(ProtocolError):
            clean_patch(self.table, {"data": {"effect": {"kind": "lava"}}}, GM_FIELDS)

    def test_cloned_tables_keep_image_effects(self):
        effect = {"kind": "snow", "intensity": 0.8}
        TableObject.objects.create(
            table=self.table, kind="map", layer="map", data={"effect": effect}
        )

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertEqual(copy.tableobject_set.get(kind="map").data["effect"], effect)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class ImageEffectUpdateTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []
        self.image = TableObject.objects.create(
            table=self.table, kind="image", width=200, height=100, data={"x": 1}
        )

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
        await socket.receive_json_from()
        return socket

    async def update(self, socket, data):
        await socket.send_json_to(
            {"type": "object.update", "id": str(self.image.pk), "patch": {"data": data}}
        )

    async def test_gm_sets_an_image_effect_for_everyone(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await self.update(gm, {"effect": {"kind": "fog", "intensity": 0.4}})

        for socket in (gm, player):
            messages = await receive_until(socket, has_message("object.upserted"))
            upserted = next(m for m in messages if m["type"] == "object.upserted")
            self.assertEqual(
                upserted["object"]["data"],
                {"x": 1, "effect": {"kind": "fog", "intensity": 0.4}},
            )
        await self.image.arefresh_from_db()
        self.assertEqual(self.image.data["effect"]["kind"], "fog")

    async def test_unknown_effects_are_refused(self):
        gm = await self.join(self.gm)

        await self.update(gm, {"effect": {"kind": "lava", "intensity": 0.4}})

        messages = await receive_until(gm, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        await self.image.arefresh_from_db()
        self.assertEqual(self.image.data, {"x": 1})

    async def test_players_may_not_set_an_image_effect(self):
        await database_sync_to_async(self.image.controlled_by.add)(self.player)
        player = await self.join(self.player)

        await self.update(player, {"effect": {"kind": "rain", "intensity": 1}})

        messages = await receive_until(player, has_message("error"))
        self.assertTrue(any(m["type"] == "error" for m in messages))
        await self.image.arefresh_from_db()
        self.assertNotIn("effect", self.image.data)

    async def test_duplicates_keep_the_effect(self):
        effect = {"kind": "embers", "intensity": 0.7}
        self.image.data = {"effect": effect}
        await database_sync_to_async(self.image.save)()
        gm = await self.join(self.gm)

        await gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.image.pk)],
                "x": 0,
                "y": 0,
                "request": "r1",
            }
        )

        messages = await receive_until(gm, has_message("object.duplicated"))
        reply = next(m for m in messages if m["type"] == "object.duplicated")
        copy = await TableObject.objects.aget(pk=reply["ids"][0])
        self.assertEqual(copy.data["effect"], effect)
