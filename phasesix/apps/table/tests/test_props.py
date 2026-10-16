"""3D props: the library per world, prop objects, sizing, carrying and the endpoint."""

import importlib

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.rules.models import Extension
from apps.table.models import TableObject, TableProp
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
)


def create_props(test):
    """Tirakan and Phase Six as world extensions, the core, and a prop for each."""
    test.tirakan = Extension.objects.create(
        name_de="Tirakan", identifier="tirakan", type="w"
    )
    test.phasesix = Extension.objects.create(
        name_de="Phase Six", identifier="phasesix", type="w"
    )
    test.core = Extension.objects.get_or_create(
        identifier="core",
        defaults={"name_de": "Core", "type": "x", "is_mandatory": True},
    )[0]
    test.candle = prop(
        "candle",
        "Candle",
        test.tirakan,
        procedural="candle",
        size=0.12,
        light_color="#ffb35c",
        light_flicker=True,
        ordering=2,
    )
    test.lamp = prop(
        "electric-lamp",
        "Electric lamp",
        test.phasesix,
        procedural="lamp",
        size=0.35,
        ordering=3,
    )
    test.chest = prop(
        "chest", "Chest", test.core, procedural="candle", size=1.5, ordering=1
    )
    test.old = prop(
        "old-candle", "Old candle", test.tirakan, procedural="candle", is_active=False
    )


def prop(identifier, name, extension, **fields):
    obj = TableProp.objects.create(
        identifier=identifier, name_en=name, name_de=name, **fields
    )
    obj.extensions.add(extension)
    return obj


def tirakan_world(test):
    """The table world, its campaign playing in Tirakan."""
    create_table_world(test)
    create_props(test)
    test.campaign.world_extension = test.tirakan
    test.campaign.save()


class TablePropModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tirakan_world(cls)

    def test_a_prop_is_a_model_file_or_a_procedural_mesh(self):
        for fields in ({}, {"procedural": "lamp", "model_file": "table_props/x.glb"}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                TableProp(
                    identifier="x", name_en="X", name_de="X", **fields
                ).full_clean()
        TableProp(
            identifier="x", name_en="X", name_de="X", procedural="lamp"
        ).full_clean()
        TableProp(
            identifier="y", name_en="Y", name_de="Y", model_file="table_props/y.glb"
        ).full_clean()

    def test_the_database_refuses_both_or_neither(self):
        for fields in ({}, {"procedural": "lamp", "model_file": "table_props/x.glb"}):
            with (
                self.subTest(fields=fields),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                TableProp.objects.create(identifier="x", name_en="X", **fields)

    def test_only_glb_files_and_hex_colours(self):
        bad = TableProp(
            identifier="x",
            name_en="X",
            name_de="X",
            model_file="table_props/x.obj",
            light_color="orange",
        )
        with self.assertRaises(ValidationError) as caught:
            bad.full_clean()
        self.assertEqual(
            set(caught.exception.message_dict) - {"__all__"},
            {"model_file", "light_color"},
        )

    def test_a_tirakan_campaign_sees_its_props_and_the_core(self):
        self.assertEqual(
            list(TableProp.objects.for_campaign(self.campaign)),
            [self.chest, self.candle],
        )

    def test_a_phase_six_campaign_sees_the_lamp_not_the_candle(self):
        self.campaign.world_extension = self.phasesix
        self.assertEqual(
            list(TableProp.objects.for_campaign(self.campaign)), [self.chest, self.lamp]
        )

    def test_the_prop_definition(self):
        self.assertEqual(
            self.candle.as_dict(),
            {
                "identifier": "candle",
                "name": "Candle",
                "model_url": None,
                "procedural": "candle",
                "preview_url": None,
                "size": 0.12,
                "light": {
                    "color": "#ffb35c",
                    "radius": 3.0,
                    "intensity": 1.0,
                    "flicker": True,
                },
                "credit": None,
            },
        )
        self.assertIsNone(self.chest.as_dict()["light"])
        model = TableProp(identifier="m", name_en="M", model_file="table_props/m.glb")
        self.assertTrue(model.as_dict()["model_url"].endswith("table_props/m.glb"))
        self.assertIsNone(model.as_dict()["procedural"])


class SeedTests(TestCase):
    def seed(self):
        migration = importlib.import_module(
            "apps.table.migrations.0010_seed_table_props"
        )
        migration.seed(django_apps, None)

    def test_seed_gives_each_world_its_light(self):
        tirakan = Extension.objects.create(
            name_de="Tirakan", identifier="tirakan", type="w"
        )
        phasesix = Extension.objects.create(
            name_de="Phase Six", identifier="phasesix", type="w"
        )

        self.seed()
        self.seed()  # twice is harmless

        candle = TableProp.objects.get(identifier="candle")
        lamp = TableProp.objects.get(identifier="electric-lamp")
        self.assertEqual(
            (candle.procedural, list(candle.extensions.all())), ("candle", [tirakan])
        )
        self.assertEqual(
            (lamp.procedural, list(lamp.extensions.all())), ("lamp", [phasesix])
        )
        self.assertTrue(candle.light_flicker)
        self.assertFalse(lamp.light_flicker)

    def test_seed_skips_props_of_missing_worlds(self):
        self.seed()
        self.assertFalse(TableProp.objects.exists())


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PropEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tirakan_world(cls)
        cls.url = reverse("table:props", kwargs={"pk": cls.table.pk})

    def test_only_the_gm_gets_the_library(self):
        for user, status in (
            (None, 403),
            (self.stranger, 403),
            (self.player, 403),
            (self.gm, 200),
        ):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, status)

    def test_library_in_order_for_the_campaigns_world(self):
        self.client.force_login(self.gm)
        props = self.client.get(self.url).json()["props"]
        self.assertEqual([p["identifier"] for p in props], ["chest", "candle"])
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_detail_config_names_the_endpoint(self):
        self.client.force_login(self.gm)
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertEqual(response.context["config"]["props_url"], self.url)


class PropAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tirakan_world(cls)
        cls.admin = User.objects.create_superuser("admin", "admin@example.com", "pw")

    def test_admin_pages_load(self):
        self.client.force_login(self.admin)
        # A preview image shows in the list and on the change page.
        self.candle.preview = SimpleUploadedFile(
            "candle.png", b"x", content_type="image/png"
        )
        self.candle.save()
        for url in (
            reverse("admin:table_tableprop_changelist"),
            reverse("admin:table_tableprop_add"),
            reverse("admin:table_tableprop_change", args=[self.candle.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PropSocketTests(TransactionTestCase):
    def setUp(self):
        tirakan_world(self)
        self.sockets = []

    def add_map(self, grid=None, x=0, y=0, size=1000):
        return TableObject.objects.create(
            table=self.table,
            kind="map",
            name="Map",
            layer="map",
            x=x,
            y=y,
            width=size,
            height=size,
            z=0,
            data={"grid": grid} if grid else {},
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
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def create(self, socket, **fields):
        await socket.send_json_to({"type": "object.create", "kind": "prop", **fields})
        return await socket.receive_json_from()

    async def test_gm_places_a_prop_sized_from_the_grid(self):
        await database_sync_to_async(self.add_map)(
            {"enabled": True, "size": 50, "amount": 1.5, "unit": "m"}
        )
        gm, _state = await self.join(self.gm)

        message = await self.create(gm, x=500, y=400, data={"prop": "chest"})

        prop = message["object"]
        self.assertEqual(message["type"], "object.upserted")
        # 1.5 m on a grid of 1.5 m per 50 px cell.
        self.assertEqual((prop["width"], prop["height"]), (50, 50))
        self.assertEqual((prop["x"], prop["y"]), (475, 375))
        self.assertEqual(
            (prop["kind"], prop["layer"], prop["name"]), ("prop", "objects", "Chest")
        )
        self.assertEqual(prop["data"], {"prop": "chest"})

    async def test_sizes_in_feet_tiny_props_and_off_the_maps(self):
        await database_sync_to_async(self.add_map)(
            {"enabled": True, "size": 60, "amount": 5, "unit": "ft"}
        )
        gm, _state = await self.join(self.gm)
        # 1.5 m = 4.92 ft = 0.98 cells of 5 ft.
        chest = (await self.create(gm, x=100, y=100, data={"prop": "chest"}))["object"]
        self.assertAlmostEqual(chest["width"], 59.06, places=2)
        # A 12 cm candle would be 1.4 px: it gets the minimum.
        candle = (await self.create(gm, x=100, y=100, data={"prop": "candle"}))[
            "object"
        ]
        self.assertEqual(candle["width"], 24)
        # Off every map.
        off = (await self.create(gm, x=5000, y=5000, data={"prop": "chest"}))["object"]
        self.assertEqual((off["width"], off["height"]), (64, 64))

    async def test_players_unknown_inactive_and_foreign_props_are_refused(self):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        message = await self.create(player, x=0, y=0, data={"prop": "candle"})
        self.assertEqual(
            message, {"type": "error", "message": "only the game master may do this"}
        )
        for data in (
            {"prop": "dragon"},
            {"prop": "electric-lamp"},
            {"prop": "old-candle"},
            {},
            {"prop": "candle", "glow": 1},
        ):
            with self.subTest(data=data):
                message = await self.create(gm, x=0, y=0, data=data)
                self.assertEqual(message["type"], "error")
        count = database_sync_to_async(TableObject.objects.filter(kind="prop").count)
        self.assertEqual(await count(), 0)

    async def test_gm_switches_the_light_and_bad_data_is_refused(self):
        gm, _state = await self.join(self.gm)
        prop = (await self.create(gm, x=0, y=0, data={"prop": "candle"}))["object"]

        async def update(data):
            await gm.send_json_to(
                {"type": "object.update", "id": prop["id"], "patch": {"data": data}}
            )
            return await gm.receive_json_from()

        message = await update({"light": False})
        self.assertEqual(message["object"]["data"], {"prop": "candle", "light": False})
        for data in ({"light": "off"}, {"prop": "electric-lamp"}, {"colour": "red"}):
            with self.subTest(data=data):
                self.assertEqual((await update(data))["type"], "error")
        self.assertEqual(
            (await update({"prop": "chest"}))["object"]["data"]["prop"], "chest"
        )

    async def test_props_ride_on_a_moved_and_resized_battlemap(self):
        battlemap = await database_sync_to_async(self.add_map)(
            {"enabled": True, "size": 50, "amount": 1, "unit": "m"}
        )
        gm, _state = await self.join(self.gm)
        prop = (await self.create(gm, x=275, y=275, data={"prop": "chest"}))["object"]
        self.assertEqual((prop["x"], prop["width"]), (237.5, 75))

        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(battlemap.pk),
                "patch": {
                    "x": 100,
                    "width": 2000,
                    "height": 2000,
                    "data": {
                        "grid": {"enabled": True, "size": 100, "amount": 1, "unit": "m"}
                    },
                },
            }
        )
        await gm.receive_json_from()
        carried = (await gm.receive_json_from())["object"]

        # Twice the map and the grid: twice the size, still 1.5 m; centre at 2 × 275 + 100.
        self.assertEqual(carried["id"], prop["id"])
        self.assertEqual(carried["width"], 150)
        self.assertEqual(carried["x"] + carried["width"] / 2, 650)

    async def test_state_carries_the_props_for_both_groups(self):
        await database_sync_to_async(TableObject.objects.create)(
            table=self.table, kind="prop", name="Old", data={"prop": "old-candle"}
        )
        _gm, gm_state = await self.join(self.gm)
        _player, player_state = await self.join(self.player)

        for state in (gm_state, player_state):
            with self.subTest(gm=state is gm_state):
                # The world's props, and the inactive one that lies on the table.
                self.assertEqual(set(state["props"]), {"chest", "candle", "old-candle"})
                self.assertEqual(state["props"]["candle"], self.candle.as_dict())
