"""Table settings: name, table cloth, battlemap defaults, start view and grid
measurement."""

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.table import table_settings
from apps.table.defaults import seed_default_table
from apps.table.models import Table, TableObject
from apps.table.permissions import DEFAULTS as PERMISSION_DEFAULTS
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    stored_table_files,
)

DEFAULTS = {"size": 64, "color": "#000000", "opacity": 0.4, "unit": "m", "amount": 1}
PATTERN = {
    "enabled": False,
    "key": "linen",
    "color": None,
    "opacity": 0.3,
    "scale": 1.0,
}


class TableDictTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_new_tables_have_complete_defaults(self):
        self.assertEqual(
            self.table.as_dict(),
            {
                "id": self.table.pk,
                "name": self.table.name,
                "background_color": "#1b1d22",
                "cloth_image_url": None,
                "pattern": PATTERN,
                "grid_defaults": DEFAULTS,
                "start_view": None,
                "effect": {"kind": "none", "layer": "below", "intensity": 0.6},
                "player_permissions": PERMISSION_DEFAULTS,
                "cursors": True,
                "master": False,
            },
        )

    def test_broken_stored_start_view_reads_as_none(self):
        for stored in ({"x": 1, "y": 2}, {"x": 1, "y": 2, "scale": 99}, [1, 2, 3]):
            with self.subTest(stored=stored):
                self.table.start_view = stored
                self.assertIsNone(self.table.as_dict()["start_view"])

    def test_broken_stored_defaults_fall_back(self):
        self.table.settings = {
            "grid_defaults": {"size": 2, "color": "red", "unit": "ft", "amount": 5}
        }
        self.assertEqual(
            table_settings.grid_defaults(self.table),
            {**DEFAULTS, "unit": "ft", "amount": 5},
        )

    def test_seeded_map_takes_the_tables_grid_defaults(self):
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.png", image_bytes((400, 200)), "image/png"
        )
        self.campaign.save()
        self.table.settings = {
            "grid_defaults": {"size": 70, "unit": "ft", "amount": 5, "opacity": 0.6}
        }
        self.table.save()
        seed_default_table(self.table, self.gm)
        grid = TableObject.objects.get(table=self.table, kind="map").data["grid"]
        self.assertEqual(
            grid,
            {
                "enabled": False,
                "size": 70,
                "offsetX": 0,
                "offsetY": 0,
                "color": "#000000",
                "opacity": 0.6,
                "unit": "ft",
                "amount": 5,
            },
        )

    def test_detail_config_names_the_cloth_endpoint(self):
        self.client.force_login(self.gm)
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertEqual(
            response.context["config"]["cloth_url"],
            reverse("table:cloth", kwargs={"pk": self.table.pk}),
        )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableClothViewTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:cloth", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def image(self, name="cloth.png"):
        return SimpleUploadedFile(name, image_bytes((64, 32)), "image/png")

    def test_gm_sets_replaces_and_clears_the_cloth(self):
        before = stored_table_files()
        response = self.client.post(self.url, {"file": self.image()})
        self.assertEqual(response.status_code, 200)
        self.table.refresh_from_db()
        first = self.table.cloth_image.name
        self.assertTrue(first.startswith(f"table/{self.table.pk}/cloth-"))
        self.assertEqual(response.json(), self.table.as_dict())
        self.assertTrue(response.json()["cloth_image_url"].endswith(".png"))

        self.client.post(self.url, {"file": self.image("other.png")})
        self.table.refresh_from_db()
        self.assertNotEqual(self.table.cloth_image.name, first)
        # The old file is gone.
        self.assertEqual(len(stored_table_files() - before), 1)

        response = self.client.post(self.url, {"clear": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["cloth_image_url"])
        self.table.refresh_from_db()
        self.assertFalse(self.table.cloth_image)
        self.assertEqual(stored_table_files(), before)

    def test_only_the_gm_sets_the_cloth(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                response = self.client.post(self.url, {"file": self.image()})
                self.assertEqual(response.status_code, 403)
        self.table.refresh_from_db()
        self.assertFalse(self.table.cloth_image)

    def test_bad_files_are_refused(self):
        for data in (
            {},
            {"file": SimpleUploadedFile("a.mp3", b"ID3" + bytes(64), "audio/mpeg")},
            {"file": SimpleUploadedFile("broken.png", b"not a png", "image/png")},
        ):
            with self.subTest(data=data):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.table.refresh_from_db()
        self.assertFalse(self.table.cloth_image)

    @override_settings(TABLE_MAX_UPLOAD_MB=0)
    def test_size_limit(self):
        response = self.client.post(self.url, {"file": self.image()})
        self.assertEqual(response.status_code, 413)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableUpdateTests(TransactionTestCase):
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
        return socket, state

    async def refreshed(self):
        return await database_sync_to_async(Table.objects.get)(pk=self.table.pk)

    async def test_state_carries_the_table_settings(self):
        _socket, state = await self.join(self.player)
        self.assertEqual(state["table"]["grid_defaults"], DEFAULTS)
        self.assertEqual(state["table"]["pattern"], PATTERN)
        self.assertIsNone(state["table"]["cloth_image_url"])

    async def test_gm_updates_and_everyone_hears_it(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await gm.send_json_to(
            {
                "type": "table.update",
                "patch": {
                    "name": "  Crypt  ",
                    "background_color": "#AABBCC",
                    "pattern": {"enabled": True, "key": "hex", "opacity": 0.456},
                    "grid_defaults": {"size": 50, "unit": "ft", "amount": 5.5551},
                },
            }
        )
        expected = {
            "id": self.table.pk,
            "name": "Crypt",
            "background_color": "#aabbcc",
            "cloth_image_url": None,
            "pattern": {**PATTERN, "enabled": True, "key": "hex", "opacity": 0.46},
            "grid_defaults": {**DEFAULTS, "size": 50, "unit": "ft", "amount": 5.56},
            "start_view": None,
            "effect": {"kind": "none", "layer": "below", "intensity": 0.6},
            "player_permissions": PERMISSION_DEFAULTS,
            "cursors": True,
            "master": False,
        }
        for socket in (gm, player):
            self.assertEqual(
                await socket.receive_json_from(),
                {"type": "table.updated", "table": expected},
            )
        table = await self.refreshed()
        self.assertEqual(table.as_dict(), expected)

        # Partial grid defaults are merged over the stored ones.
        await gm.send_json_to(
            {"type": "table.update", "patch": {"grid_defaults": {"opacity": 0.8}}}
        )
        message = await gm.receive_json_from()
        self.assertEqual(
            message["table"]["grid_defaults"],
            {**DEFAULTS, "size": 50, "unit": "ft", "amount": 5.56, "opacity": 0.8},
        )
        await player.receive_json_from()

    async def test_gm_saves_and_clears_the_start_view(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        view = {"x": -120.456, "y": 300.004, "scale": 1.234567}
        await gm.send_json_to({"type": "table.update", "patch": {"start_view": view}})
        saved = {"x": -120.46, "y": 300.0, "scale": 1.2346}
        for socket in (gm, player):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "table.updated")
            self.assertEqual(message["table"]["start_view"], saved)
        self.assertEqual((await self.refreshed()).start_view, saved)

        # Players who join later start there.
        late, state = await self.join(self.player)
        self.assertEqual(state["table"]["start_view"], saved)

        await gm.send_json_to({"type": "table.update", "patch": {"start_view": None}})
        for socket in (gm, player, late):
            message = await socket.receive_json_from()
            self.assertIsNone(message["table"]["start_view"])
        self.assertIsNone((await self.refreshed()).start_view)

    async def test_players_may_not_save_a_start_view(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await player.send_json_to(
            {
                "type": "table.update",
                "patch": {"start_view": {"x": 0, "y": 0, "scale": 1}},
            }
        )
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "error", "message": "only the game master may do this"},
        )
        self.assertTrue(await gm.receive_nothing())
        self.assertIsNone((await self.refreshed()).start_view)

    async def test_players_may_not_update_the_table(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await player.send_json_to({"type": "table.update", "patch": {"name": "Mine"}})
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "error", "message": "only the game master may do this"},
        )
        self.assertTrue(await gm.receive_nothing())
        self.assertEqual((await self.refreshed()).name, self.table.name)

    async def test_invalid_patches_are_refused(self):
        gm, _ = await self.join(self.gm)
        for patch, error in (
            (None, "patch must be a non-empty object"),
            ({}, "patch must be a non-empty object"),
            ({"campaign": 3}, "unknown field campaign"),
            ({"name": "   "}, "name must not be empty"),
            ({"name": 5}, "name must not be empty"),
            (
                {"background_color": "red"},
                "background_color must be a colour like #1a2b3c",
            ),
            ({"cloth_mode": "tile"}, "unknown field cloth_mode"),
            ({"pattern": "hex"}, "pattern must be an object"),
            ({"pattern": {"key": "plaid"}}, "unknown pattern"),
            ({"pattern": {"enabled": 1}}, "enabled must be a boolean"),
            ({"pattern": {"color": "red"}}, "color must be a colour like #1a2b3c"),
            ({"pattern": {"opacity": 1.2}}, "opacity is out of range"),
            ({"pattern": {"scale": 0.1}}, "scale is out of range"),
            ({"pattern": {"scale": "2"}}, "scale must be a number"),
            ({"pattern": {"tint": 1}}, "unknown field tint"),
            ({"grid_defaults": []}, "grid_defaults must be an object"),
            ({"grid_defaults": {"size": 4}}, "size is out of range"),
            ({"grid_defaults": {"size": "64"}}, "size must be a number"),
            ({"grid_defaults": {"opacity": 1.5}}, "opacity is out of range"),
            (
                {"grid_defaults": {"color": "#12345"}},
                "color must be a colour like #1a2b3c",
            ),
            ({"grid_defaults": {"unit": "km"}}, "unit must be m or ft"),
            ({"grid_defaults": {"amount": 0}}, "amount is out of range"),
            ({"grid_defaults": {"amount": 0.001}}, "amount is out of range"),
            ({"grid_defaults": {"amount": 1001}}, "amount is out of range"),
            ({"grid_defaults": {"offsetX": 3}}, "unknown field offsetX"),
            (
                {"start_view": {"x": 0, "y": 0}},
                "start_view must be an object with x, y and scale",
            ),
            (
                {"start_view": {"x": 0, "y": 0, "scale": 1, "rotation": 0}},
                "start_view must be an object with x, y and scale",
            ),
            (
                {"start_view": [0, 0, 1]},
                "start_view must be an object with x, y and scale",
            ),
            ({"start_view": {"x": "0", "y": 0, "scale": 1}}, "x must be a number"),
            ({"start_view": {"x": 0, "y": True, "scale": 1}}, "y must be a number"),
            ({"start_view": {"x": 2e6, "y": 0, "scale": 1}}, "x is out of range"),
            ({"start_view": {"x": 0, "y": 0, "scale": 0.05}}, "scale is out of range"),
            ({"start_view": {"x": 0, "y": 0, "scale": 7}}, "scale is out of range"),
        ):
            with self.subTest(patch=patch):
                await gm.send_json_to({"type": "table.update", "patch": patch})
                self.assertEqual(
                    await gm.receive_json_from(), {"type": "error", "message": error}
                )
        table = await self.refreshed()
        self.assertEqual(table.as_dict()["grid_defaults"], DEFAULTS)
        self.assertIsNone(table.start_view)

    async def test_grid_measurement_is_validated(self):
        def create_map():
            return TableObject.objects.create(
                table=self.table,
                kind="map",
                layer="map",
                width=500,
                height=500,
                data={"grid": {"enabled": True, "size": 50}},
            )

        battlemap = await database_sync_to_async(create_map)()
        gm, _ = await self.join(self.gm)

        async def update(grid):
            await gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(battlemap.pk),
                    "patch": {"data": {"grid": {"enabled": True, "size": 50, **grid}}},
                }
            )
            return await gm.receive_json_from()

        message = await update({"unit": "ft", "amount": 2.505})
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            (
                message["object"]["data"]["grid"]["unit"],
                message["object"]["data"]["grid"]["amount"],
            ),
            ("ft", 2.5),
        )
        for grid, error in (
            ({"unit": "yd"}, "unit must be m or ft"),
            ({"amount": -1}, "amount is out of range"),
            ({"amount": "5"}, "amount must be a number"),
            ({"amount": True}, "amount must be a number"),
            ({"snap": "no"}, "snap must be a boolean"),
            ({"snap": 0}, "snap must be a boolean"),
            ({"snap": None}, "snap must be a boolean"),
        ):
            with self.subTest(grid=grid):
                message = await update(grid)
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )

    async def test_grid_snapping_is_a_boolean(self):
        def create_map():
            return TableObject.objects.create(
                table=self.table,
                kind="map",
                layer="map",
                width=500,
                height=500,
                data={"grid": {"enabled": True, "size": 50}},
            )

        battlemap = await database_sync_to_async(create_map)()
        gm, _ = await self.join(self.gm)
        for snap in (False, True):
            with self.subTest(snap=snap):
                await gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(battlemap.pk),
                        "patch": {
                            "data": {
                                "grid": {"enabled": True, "size": 50, "snap": snap}
                            }
                        },
                    }
                )
                message = await gm.receive_json_from()
                self.assertEqual(message["type"], "object.upserted")
                self.assertIs(message["object"]["data"]["grid"]["snap"], snap)
                await database_sync_to_async(battlemap.refresh_from_db)()
                self.assertIs(battlemap.data["grid"]["snap"], snap)
