"""Persistent table markers: validated looks, owner rights and copied colour snapshots."""

import re
from pathlib import Path

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.table import operations, protocol
from apps.table.cloning import clone_table
from apps.table.labels import table_labels
from apps.table.models import TableObject, TablePreferences
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
)

JS = Path(__file__).resolve().parent.parent / "static" / "table" / "js"


class MarkerStyleTests(SimpleTestCase):
    def test_styles_of_their_group_are_accepted_named_and_others_refused(self):
        # The style list itself is pinned against the client (test_js_clients).
        labels = table_labels()
        for group, styles in protocol.MARKER_STYLES.items():
            for style in styles:
                with self.subTest(group=group, style=style):
                    self.assertEqual(
                        protocol.marker_data({}, {"group": group, "style": style}),
                        {"group": group, "style": style},
                    )
                    self.assertTrue(labels[f"marker.style.{style}"].strip())
        self.assertEqual(
            protocol.marker_data({"color": "#123456"}, {"group": "effect"}),
            {"group": "effect", "style": "fire"},
            "the colour is never the client's to send back",
        )
        for patch in (
            {"group": "other"},
            {"group": "effect", "style": "pin"},
            {"group": "position", "style": "fire"},
            {"style": "unknown"},
            {"color": "#ffffff"},
            {"extra": True},
        ):
            with self.subTest(patch=patch), self.assertRaises(protocol.ProtocolError):
                protocol.marker_data({}, patch)

    def test_show_in_navigation_is_an_optional_boolean(self):
        current = {"group": "position", "style": "pin"}
        # Missing means off, and a restyle keeps a stored value (data merges).
        self.assertNotIn("navigation", protocol.marker_data(current, {"style": "bone"}))
        for value in (True, False):
            with self.subTest(value=value):
                self.assertIs(
                    protocol.marker_data(current, {"navigation": value})["navigation"],
                    value,
                )
        for value in (1, "yes", None):
            with (
                self.subTest(value=value),
                self.assertRaises(protocol.ProtocolError),
            ):
                protocol.marker_data(current, {"navigation": value})

    def test_the_client_uses_the_servers_marker_sizes(self):
        source = (JS / "objects" / "markerSize.js").read_text(encoding="utf-8")
        for name in ("MARKER_SIZE", "MARKER_EFFECT_MIN", "MARKER_EFFECT_MAX"):
            with self.subTest(name=name):
                value = re.search(rf"export const {name} = (\d+);", source).group(1)
                self.assertEqual(int(value), getattr(protocol, name))

    def test_position_markers_keep_their_size_and_effects_stay_in_bounds(self):
        box = {"x": 100, "y": 100, "width": 64, "height": 64, "rotation": 0}
        # A position marker can't be resized or turned: it stays 64 px, upright,
        # centred where the patch would have put it.
        self.assertEqual(
            protocol.marker_box(
                box, {"width": 200, "height": 100, "rotation": 30}, "position"
            ),
            {"x": 168.0, "y": 118.0, "width": 64, "height": 64, "rotation": 0},
        )
        self.assertEqual(protocol.marker_box(box, {"x": 5}, "position"), {"x": 5})
        for size, stored in ((10, 32), (300, 300), (9000, 4000)):
            with self.subTest(size=size):
                self.assertEqual(
                    protocol.marker_box(box, {"width": size, "rotation": 45}, "effect"),
                    {"width": stored, "rotation": 45},
                )
        # A new effect keeps the size it is placed with, a new pin gets its own.
        effect = operations.marker_patch(
            {"x": 0, "y": 0, "width": 250, "height": 250, "data": {"group": "effect"}}
        )
        self.assertEqual((effect["width"], effect["height"]), (250, 250))
        pin = operations.marker_patch(
            {"x": 0, "y": 0, "width": 250, "height": 250, "data": {"group": "position"}}
        )
        self.assertEqual(
            (pin["x"], pin["y"], pin["width"], pin["height"]), (93.0, 93.0, 64, 64)
        )


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class MarkerSocketTests(TransactionTestCase):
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
        return socket, state

    async def create(self, socket, **fields):
        await socket.send_json_to({"type": "object.create", "kind": "marker", **fields})
        return await socket.receive_json_from()

    async def update(self, socket, marker_id, patch):
        await socket.send_json_to(
            {"type": "object.update", "id": marker_id, "patch": patch}
        )
        return await socket.receive_json_from()

    @database_sync_to_async
    def stored(self, marker_id):
        return TableObject.objects.get(pk=marker_id)

    async def test_player_creates_marker_with_saved_colour_and_reload_keeps_it(self):
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.player, color="#4fb3ff"
        )
        player, _state = await self.join(self.player)
        message = await self.create(
            player, x=142.5, y=-38, data={"group": "effect", "style": "portal"}
        )
        self.assertEqual(message["type"], "object.upserted")
        marker = message["object"]
        self.assertEqual(
            (marker["x"], marker["y"], marker["layer"]), (142.5, -38.0, "objects")
        )
        self.assertEqual(
            marker["data"], {"group": "effect", "style": "portal", "color": "#4fb3ff"}
        )
        self.assertEqual(marker["created_by_id"], self.player.pk)
        self.assertEqual((marker["width"], marker["height"]), (64, 64))
        self.assertEqual(
            (await self.stored(marker["id"])).created_by_id, self.player.pk
        )

        await database_sync_to_async(
            TablePreferences.objects.filter(user=self.player).update
        )(color="#ff6b6b")
        _another, state = await self.join(self.player)
        reloaded = next(obj for obj in state["objects"] if obj["id"] == marker["id"])
        self.assertEqual(reloaded["data"]["color"], "#4fb3ff")

    async def test_invalid_group_style_and_client_colour_are_refused(self):
        gm, _state = await self.join(self.gm)
        for data in (
            {"group": "other"},
            {"group": "effect", "style": "pin"},
            {"style": "unknown"},
            {"color": "#ffffff"},
            {"group": "position", "extra": 1},
        ):
            with self.subTest(data=data):
                self.assertEqual((await self.create(gm, data=data))["type"], "error")
        marker = (await self.create(gm, data={"style": "pin"}))["object"]
        for data in ({"style": "portal"}, {"color": "#000000"}, {"extra": 1}):
            with self.subTest(data=data):
                self.assertEqual(
                    (await self.update(gm, marker["id"], {"data": data}))["type"],
                    "error",
                )
        self.assertEqual((await self.stored(marker["id"])).data, marker["data"])

    async def test_owner_may_move_restyle_and_delete_but_other_player_cannot(self):
        owner, _state = await self.join(self.player)
        marker = (await self.create(owner, data={"style": "bone"}))["object"]
        marker_id = marker["id"]
        changed = await self.update(
            owner, marker_id, {"x": 90, "data": {"style": "warning"}}
        )
        self.assertEqual(changed["object"]["x"], 90)
        self.assertEqual(changed["object"]["data"]["style"], "warning")
        await database_sync_to_async(
            self.table.__class__.objects.filter(pk=self.table.pk).update
        )(settings={"player_permissions": {"edit_all": True}})
        foreign, _state = await self.join(self.other_player)
        self.assertEqual(
            (await self.update(foreign, marker_id, {"x": 200}))["type"], "error"
        )
        await foreign.send_json_to({"type": "object.delete", "id": marker_id})
        self.assertEqual((await foreign.receive_json_from())["type"], "error")
        await foreign.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [marker_id],
                "x": 20,
                "y": 20,
                "request": "foreign",
            }
        )
        self.assertEqual((await foreign.receive_json_from())["type"], "error")
        gm, _state = await self.join(self.gm)
        self.assertEqual(
            (await self.update(gm, marker_id, {"x": 120}))["type"], "object.upserted"
        )
        await gm.send_json_to(
            {"type": "object.update", "id": marker_id, "patch": {"locked": True}}
        )
        await gm.receive_json_from()
        await owner.send_json_to(
            {"type": "object.update", "id": marker_id, "patch": {"x": 130}}
        )
        self.assertTrue(await receive_until(owner, has_message("error")))
        await gm.send_json_to({"type": "object.delete", "id": marker_id})
        self.assertEqual((await gm.receive_json_from())["type"], "object.deleted")
        await receive_until(owner, has_message("object.deleted"))
        self.assertFalse(
            await database_sync_to_async(
                TableObject.objects.filter(pk=marker_id).exists
            )()
        )
        own = (await self.create(owner, data={"style": "pin"}))["object"]
        await owner.send_json_to({"type": "object.delete", "id": own["id"]})
        self.assertTrue(await receive_until(owner, has_message("object.deleted")))
        self.assertFalse(
            await database_sync_to_async(
                TableObject.objects.filter(pk=own["id"]).exists
            )()
        )

    async def test_duplicate_snapshots_copiers_colour_and_author(self):
        await database_sync_to_async(TablePreferences.objects.create)(
            user=self.player, color="#4fb3ff"
        )
        owner, _state = await self.join(self.player)
        original = (await self.create(owner, x=50, y=30, data={"style": "pin"}))[
            "object"
        ]
        await database_sync_to_async(
            TablePreferences.objects.filter(user=self.player).update
        )(color="#ff6b6b")
        await owner.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [original["id"]],
                "x": 220,
                "y": 180,
                "request": "copy",
            }
        )
        messages = await receive_until(owner, has_message("object.duplicated"))
        copied_id = next(
            message["ids"][0]
            for message in messages
            if message["type"] == "object.duplicated"
        )
        copied = await self.stored(copied_id)
        self.assertEqual(copied.kind, TableObject.KIND_MARKER)
        self.assertEqual(
            copied.data, {"group": "position", "style": "pin", "color": "#ff6b6b"}
        )
        self.assertEqual(copied.created_by_id, self.player.pk)
        # Its creator owns it; markers have no controllers.
        self.assertFalse(await database_sync_to_async(copied.controlled_by.exists)())
        self.assertEqual((copied.x, copied.y), (188, 148))
        self.assertEqual((await self.stored(original["id"])).data["color"], "#4fb3ff")

    async def test_automatic_colour_is_null_through_restyle_reload_and_copies(self):
        # Without a colour of their own, every client shows the creator's
        # automatic colour (userColors.js), like the dice tint.
        owner, _state = await self.join(self.player)
        marker = (await self.create(owner, data={"style": "pin"}))["object"]
        self.assertEqual(
            marker["data"], {"group": "position", "style": "pin", "color": None}
        )
        changed = await self.update(
            owner, marker["id"], {"data": {"group": "effect", "style": "portal"}}
        )
        self.assertEqual(
            changed["object"]["data"],
            {"group": "effect", "style": "portal", "color": None},
        )
        _other_socket, state = await self.join(self.player)
        reloaded = next(obj for obj in state["objects"] if obj["id"] == marker["id"])
        self.assertEqual(reloaded["data"], changed["object"]["data"])

        # A table copy (master plot, adoption) is the copier's, but its markers
        # keep showing their creator's colour, through further copies too.
        @database_sync_to_async
        def copied_twice():
            plot = self.campaign.get_or_create_plot()
            first = clone_table(self.table, plot=plot, created_by=self.gm)
            second = clone_table(first, campaign=self.campaign, created_by=self.gm)
            return [
                table.tableobject_set.get(kind="marker") for table in (first, second)
            ]

        for copied in await copied_twice():
            self.assertEqual(copied.created_by_id, self.gm.pk)
            self.assertEqual(
                copied.data,
                {
                    "group": "effect",
                    "style": "portal",
                    "color": None,
                    "color_user_id": self.player.pk,
                },
            )
