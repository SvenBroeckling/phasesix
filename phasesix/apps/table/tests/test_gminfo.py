"""GM info: checked data, a fixed box at its anchor, and never a player's to see."""

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.table import fog, operations, protocol
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
)


class GmInfoDataTests(SimpleTestCase):
    def test_data_is_checked_and_a_new_one_completed(self):
        self.assertEqual(protocol.gminfo_data(None, {}), protocol.GMINFO_DEFAULTS)
        for icon in protocol.GMINFO_ICONS:
            with self.subTest(icon=icon):
                self.assertEqual(
                    protocol.gminfo_data(None, {"icon": icon, "text": "# Secret"}),
                    {"text": "# Secret", "icon": icon, "section": False},
                )
        # An update keeps what it doesn't name (data merges).
        self.assertEqual(
            protocol.gminfo_data({"text": "Old", "icon": "clue"}, {"section": True}),
            {"section": True},
        )
        too_long = "x" * (protocol.GMINFO_MAX_TEXT + 1)
        for data in (
            {"icon": "unknown"},
            {"section": "yes"},
            {"text": 5},
            {"text": too_long},
            {"style": "parchment"},
            [],
        ):
            with (
                self.subTest(data=str(data)[:40]),
                self.assertRaises(protocol.ProtocolError),
            ):
                protocol.gminfo_data({}, data)

    def test_a_new_one_is_hidden_and_centred_on_its_anchor(self):
        patch = operations.gminfo_patch(
            {"x": 100, "y": 50, "width": 300, "rotation": 30, "hidden": False}
        )
        self.assertEqual(
            {key: patch[key] for key in ("x", "y", "width", "height", "rotation")},
            {"x": 84.0, "y": 34.0, "width": 32, "height": 32, "rotation": 0},
        )
        self.assertIs(patch["hidden"], True)
        self.assertEqual(patch["data"], protocol.GMINFO_DEFAULTS)
        for refused in (
            {"layer": TableObject.LAYER_MAP},
            {"controlled_by": [3]},
            {"character_id": 1},
        ):
            with self.subTest(patch=refused), self.assertRaises(protocol.ProtocolError):
                operations.gminfo_patch(dict(refused))


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class GmInfoSocketTests(TransactionTestCase):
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

    async def send(self, socket, message):
        await socket.send_json_to(message)
        return await socket.receive_json_from()

    async def create(self, socket, **fields):
        return await self.send(
            socket, {"type": "object.create", "kind": "gminfo", **fields}
        )

    async def test_players_never_get_gm_info(self):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        created = await self.create(
            gm,
            x=200,
            y=100,
            hidden=False,
            name="Who left the outpost",
            data={
                "text": "## What happened\n\n**Varn** led them down.",
                "icon": "secret",
            },
        )
        self.assertEqual(created["type"], "object.upserted")
        info = created["object"]
        self.assertEqual(
            (info["kind"], info["hidden"], info["x"], info["width"], info["layer"]),
            ("gminfo", True, 184.0, 32, "objects"),
        )
        self.assertEqual(
            info["html"],
            "<h2>What happened</h2>\n<p><strong>Varn</strong> led them down.</p>",
        )
        # The GM moves, edits and resizes it; it keeps its box and stays hidden.
        moved = await self.send(
            gm,
            {
                "type": "object.update",
                "id": info["id"],
                "patch": {"x": 300, "width": 90, "data": {"section": True}},
            },
        )
        self.assertEqual((moved["object"]["x"], moved["object"]["width"]), (329.0, 32))
        self.assertEqual(moved["object"]["data"]["icon"], "secret")
        self.assertTrue(moved["object"]["data"]["section"])
        for patch in (
            {"hidden": False},
            {"layer": "map"},
            {"controlled_by": [self.player.pk]},
        ):
            with self.subTest(patch=patch):
                refused = await self.send(
                    gm, {"type": "object.update", "id": info["id"], "patch": patch}
                )
                self.assertEqual(refused["type"], "error")
        # Drag previews and copies stay with the GM too.
        await gm.send_json_to(
            {"type": "object.preview", "id": info["id"], "patch": {"x": 350}}
        )
        await gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [info["id"]],
                "x": 0,
                "y": 0,
                "request": "copy",
            }
        )
        copied = await receive_until(gm, has_message("object.duplicated"))
        copy = next(m["object"] for m in copied if m["type"] == "object.upserted")
        self.assertEqual((copy["kind"], copy["hidden"]), ("gminfo", True))
        self.assertTrue(await player.receive_nothing(timeout=0.3))

        # Even a row whose hidden flag got lost never reaches a player.
        await database_sync_to_async(TableObject.objects.filter(pk=info["id"]).update)(
            hidden=False
        )
        stored = await database_sync_to_async(TableObject.objects.get)(pk=info["id"])
        self.assertTrue(stored.hidden_from_players)
        self.assertFalse(
            await database_sync_to_async(
                lambda: (
                    self.table.tableobject_set.visible_to_players()
                    .filter(pk=info["id"])
                    .exists()
                )
            )()
        )
        self.assertFalse(fog.is_fogged(self.table, stored))
        _again, state = await self.join(self.player)
        self.assertNotIn(info["id"], [obj["id"] for obj in state["objects"]])
        await gm.send_json_to(
            {"type": "object.update", "id": info["id"], "patch": {"x": 10}}
        )
        await gm.send_json_to({"type": "object.delete", "id": info["id"]})
        await receive_until(gm, has_message("object.deleted"))
        self.assertTrue(await player.receive_nothing(timeout=0.3))

    async def test_players_cannot_create_or_touch_it_even_editing_everything(self):
        await database_sync_to_async(Table.objects.filter(pk=self.table.pk).update)(
            settings={"player_permissions": {"edit_all": True}}
        )
        gm, _state = await self.join(self.gm)
        info = (await self.create(gm, x=0, y=0, name="Trap"))["object"]
        player, _state = await self.join(self.player)
        self.assertEqual(
            (await self.create(player, x=0, y=0, name="Mine"))["type"], "error"
        )
        for message in (
            {"type": "object.update", "id": info["id"], "patch": {"x": 5}},
            {"type": "object.delete", "id": info["id"]},
            {"type": "object.duplicate", "ids": [info["id"]], "x": 0, "y": 0},
        ):
            with self.subTest(message=message["type"]):
                self.assertEqual((await self.send(player, message))["type"], "error")
        kinds = await database_sync_to_async(
            lambda: list(self.table.tableobject_set.values_list("kind", "name"))
        )()
        self.assertEqual(kinds, [("gminfo", "Trap")])
