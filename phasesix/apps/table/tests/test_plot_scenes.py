"""Scenes from plot locations, own images or empty, and their free placement."""

import math
import random
import time
from unittest import mock

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.campaigns.models import Campaign, CampaignFoe
from apps.characters.models import Character
from apps.plots.models import Location, Plot, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table import placement
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    stored_table_files,
)


def create_plot_world(test):
    """``create_table_world`` plus a plot with two elements, NPCs and foes."""
    create_table_world(test)
    test.plot = make_plot(test, test.campaign)
    test.chapter = PlotElement.objects.create(plot=test.plot, name="Chapter 1")
    test.tavern_element = PlotElement.objects.create(
        plot=test.plot, parent=test.chapter, name="At the tavern", ordering=1
    )
    test.tavern = Location.objects.create(
        name="Tavern",
        description="Smoky",
        image=SimpleUploadedFile("tavern.png", image_bytes((400, 200)), "image/png"),
    )
    test.cellar = Location.objects.create(name="Cellar", description="Dark")
    test.tavern_element.locations.set([test.tavern, test.cellar])
    test.innkeeper = make_npc(test, "Innkeeper", test.campaign)
    test.guard = make_npc(test, "Guard", test.campaign)
    test.tavern_element.npc.set([test.innkeeper, test.guard])
    beasts = FoeType.objects.create(name_en="Beasts")
    test.wolf = Foe.objects.create(
        name_en="Wolf", name_de="Wolf", type=beasts, health=7
    )
    test.rat = Foe.objects.create(name_en="Rat", name_de="Ratte", type=beasts, health=2)
    test.tavern_element.foes.set([test.wolf, test.rat])
    # The campaign already tracks a wounded rat: it is reused.
    test.campaign_rat = CampaignFoe.objects.create(
        campaign=test.campaign, foe=test.rat, health=1
    )


def make_plot(test, campaign):
    return Plot.objects.create(
        name="Plot",
        player_abstract="",
        gm_description="",
        epoch_extension=campaign.epoch_extension,
        world_extension=campaign.world_extension,
        created_by=test.gm,
        campaign=campaign,
    )


def make_npc(test, name, campaign):
    return Character.objects.create(
        name=name,
        created_by=test.gm,
        npc_campaign=campaign,
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )


def boxes_of(table, exclude=()):
    return [
        placement.bounds(o.x, o.y, o.width, o.height, o.rotation)
        for o in table.tableobject_set.exclude(pk__in=exclude)
    ]


def overlaps_any(scene, boxes):
    box = placement.bounds(scene.x, scene.y, scene.width, scene.height)
    return any(placement._overlaps(box, other) for other in boxes)


def brute_force_position(boxes, x, y, width, height, margin):
    """The nearest free candidate, tested against every box: the reference."""
    grown = [(a - margin, b - margin, c + margin, d + margin) for a, b, c, d in boxes]

    def free(cx, cy):
        rect = (cx, cy, cx + width, cy + height)
        return not any(placement._overlaps(rect, box) for box in grown)

    if free(x, y):
        return x, y
    candidates = [
        (max(b[2] for b in grown), y),
        (min(b[0] for b in grown) - width, y),
        (x, max(b[3] for b in grown)),
        (x, min(b[1] for b in grown) - height),
    ]
    for left, top, right, bottom in grown:
        for cy in (y, top, bottom - height):
            candidates += [(right, cy), (left - width, cy)]
        for cx in (x, left, right - width):
            candidates += [(cx, bottom), (cx, top - height)]
    return min(
        (c for c in candidates if free(*c)),
        key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2,
    )


class FreePositionTests(SimpleTestCase):
    def test_free_request_is_kept(self):
        self.assertEqual(
            placement.free_position([(0, 0, 100, 100)], 500, 0, 200, 100), (500, 0)
        )

    def test_overlapping_request_moves_next_to_the_content(self):
        x, y = placement.free_position([(0, 0, 100, 100)], 0, 0, 200, 100, margin=10)
        self.assertEqual((x, y), (110, 0))

    def test_crowded_table_is_never_overlapped(self):
        boxes = [
            (col * 150, row * 150, col * 150 + 100, row * 150 + 100)
            for row in range(12)
            for col in range(12)
        ]
        for request in ((0, 0), (700, 700), (1700, 300), (-50, 900)):
            with self.subTest(request=request):
                x, y = placement.free_position(boxes, *request, 400, 300, margin=20)
                rect = (x, y, x + 400, y + 300)
                grown = [(a - 20, b - 20, c + 20, d + 20) for a, b, c, d in boxes]
                self.assertFalse(any(placement._overlaps(rect, b) for b in grown))

    def test_pruned_search_finds_the_nearest_free_spot(self):
        rng = random.Random(7)
        for case in range(60):
            boxes = []
            for _ in range(rng.randrange(1, 40)):
                x, y = rng.uniform(-3000, 3000), rng.uniform(-3000, 3000)
                boxes.append((x, y, x + rng.uniform(50, 900), y + rng.uniform(50, 900)))
            request = (rng.uniform(-2000, 2000), rng.uniform(-2000, 2000))
            size = (rng.uniform(200, 1600), rng.uniform(200, 1000))
            with self.subTest(case=case):
                got = placement.free_position(boxes, *request, *size, margin=40)
                expected = brute_force_position(boxes, *request, *size, margin=40)
                self.assertAlmostEqual(
                    math.dist(got, request), math.dist(expected, request)
                )

    def test_dense_table_is_placed_quickly(self):
        # 2025 tokens, 50 px apart: the request in the middle must leave the
        # whole crowd behind.
        boxes = [
            (col * 150, row * 150, col * 150 + 100, row * 150 + 100)
            for row in range(45)
            for col in range(45)
        ]
        start = time.perf_counter()
        x, y = placement.free_position(boxes, 3000, 3000, 1600, 1000)
        elapsed = time.perf_counter() - start
        rect = (x, y, x + 1600, y + 1000)
        grown = [(a - 80, b - 80, c + 80, d + 80) for a, b, c, d in boxes]
        self.assertFalse(any(placement._overlaps(rect, b) for b in grown))
        self.assertLess(elapsed, 0.2)

    def test_result_stays_inside_the_coordinate_range(self):
        edge = placement.MAX_COORDINATE
        x, y = placement.free_position(
            [(edge - 500, 0, edge, 500)], edge - 400, 0, 1600, 1000
        )
        self.assertLessEqual(x + 1600, edge)
        self.assertGreaterEqual(x, -edge)

    def test_rotated_objects_count_with_their_turned_bounds(self):
        for got, expected in zip(
            placement.bounds(0, 0, 200, 100, 90), (50, -50, 150, 150), strict=True
        ):
            self.assertAlmostEqual(got, expected)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlotSceneViewTests(TestCase):
    def setUp(self):
        create_plot_world(self)
        self.plot_url = reverse("table:plot", kwargs={"pk": self.table.pk})
        self.create_url = reverse("table:scene_create", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def create(self, **data):
        return self.client.post(
            self.create_url, {"x": 0, "y": 0, **data}, HTTP_ACCEPT_LANGUAGE="en"
        )

    def from_tavern(self, **data):
        return self.create(
            element=self.tavern_element.pk, location=self.tavern.pk, **data
        )

    def test_gm_lists_the_plot_as_a_tree(self):
        plot = self.client.get(self.plot_url).json()["plot"]
        self.assertEqual(
            [(e["name"], e["depth"]) for e in plot["elements"]],
            [("Chapter 1", 0), ("At the tavern", 1)],
        )
        tavern = plot["elements"][1]
        self.assertEqual((tavern["npc_count"], tavern["foe_count"]), (2, 2))
        self.assertEqual(
            [(loc["name"], bool(loc["image_url"])) for loc in tavern["locations"]],
            [("Tavern", True), ("Cellar", False)],
        )

    def test_campaign_without_plot_lists_none(self):
        self.plot.delete()
        self.assertIsNone(self.client.get(self.plot_url).json()["plot"])

    def test_players_and_strangers_are_refused(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.plot_url).status_code, 403)
                self.assertEqual(self.from_tavern().status_code, 403)
        self.assertFalse(TableObject.objects.filter(kind="scene").exists())

    def test_scene_from_a_location_with_hidden_npcs_and_foes(self):
        response = self.from_tavern()
        self.assertEqual(response.status_code, 201)
        scene = TableObject.objects.get(kind="scene")
        self.assertEqual(response.json()["id"], str(scene.pk))
        self.assertEqual(scene.name, "Tavern")
        self.assertEqual((scene.width, scene.height), (1600, 800))
        self.assertEqual((scene.x, scene.y), (-800, -400))
        # A copy of the location image, inside the table's folder.
        self.assertTrue(scene.file.name.startswith(f"table/{self.table.pk}/"))
        self.assertNotEqual(scene.file.name, self.tavern.image.name)
        with scene.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (400, 200))

        tokens = list(TableObject.objects.filter(kind="token"))
        self.assertEqual(
            sorted(t.name for t in tokens), ["Guard", "Innkeeper", "Rat", "Wolf"]
        )
        self.assertTrue(all(t.hidden and t.controller_ids() == [] for t in tokens))
        for token in tokens:
            cx, cy = token.x + token.width / 2, token.y + token.height / 2
            self.assertTrue(scene.x < cx < scene.x + scene.width)
            self.assertTrue(scene.y < cy < scene.y + scene.height)
        # The wounded rat is the campaign's; the wolf got a CampaignFoe.
        rat = next(t for t in tokens if t.name == "Rat")
        self.assertEqual(rat.campaign_foe, self.campaign_rat)
        wolf = CampaignFoe.objects.get(campaign=self.campaign, foe=self.wolf)
        self.assertEqual(wolf.health, 7)
        self.assertEqual(next(t for t in tokens if t.name == "Wolf").campaign_foe, wolf)

    def test_npcs_and_foes_are_added_again_for_every_scene(self):
        self.from_tavern()
        before = boxes_of(self.table)
        second = TableObject.objects.get(pk=self.from_tavern().json()["id"])
        self.assertEqual(TableObject.objects.filter(kind="token").count(), 8)
        self.assertEqual(CampaignFoe.objects.filter(foe=self.wolf).count(), 1)
        self.assertFalse(overlaps_any(second, before))

    def test_location_without_image_gives_a_plain_scene(self):
        response = self.create(element=self.tavern_element.pk, location=self.cellar.pk)
        self.assertEqual(response.status_code, 201)
        scene = TableObject.objects.get(kind="scene")
        self.assertEqual(
            (scene.name, scene.width, scene.height), ("Cellar", 1600, 1000)
        )
        self.assertFalse(scene.file)
        self.assertEqual(TableObject.objects.filter(kind="token").count(), 4)

    def test_only_locations_of_this_campaigns_plot(self):
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        foreign_element = PlotElement.objects.create(
            plot=make_plot(self, other), name="Elsewhere"
        )
        foreign_location = Location.objects.create(name="Far", description="")
        foreign_element.locations.add(foreign_location)
        for element, location in (
            (foreign_element.pk, foreign_location.pk),
            (self.tavern_element.pk, foreign_location.pk),
            (self.chapter.pk, self.tavern.pk),
            ("x", self.tavern.pk),
            (self.tavern_element.pk, "9999"),
        ):
            with self.subTest(element=element, location=location):
                response = self.create(element=element, location=location)
                self.assertEqual(response.status_code, 404)
        self.assertFalse(TableObject.objects.exists())

    def test_failed_create_leaves_no_file_scene_or_campaign_foe(self):
        before = stored_table_files()
        with (
            mock.patch.object(
                TableObject.objects, "bulk_create", side_effect=RuntimeError("db")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.from_tavern()
        self.assertEqual(stored_table_files(), before)
        self.assertFalse(TableObject.objects.exists())
        self.assertFalse(CampaignFoe.objects.filter(foe=self.wolf).exists())

    def test_own_image_scene_is_sized_to_the_image(self):
        response = self.create(
            file=SimpleUploadedFile("forest.png", image_bytes((100, 300)), "image/png")
        )
        self.assertEqual(response.status_code, 201)
        scene = TableObject.objects.get(kind="scene")
        self.assertEqual(scene.name, "forest")
        self.assertAlmostEqual(scene.width, 1600 / 3)
        self.assertEqual(scene.height, 1600)
        self.assertTrue(scene.file)
        self.assertFalse(TableObject.objects.filter(kind="token").exists())

        audio = SimpleUploadedFile("a.mp3", b"ID3" + bytes(64), "audio/mpeg")
        self.assertEqual(self.create(file=audio).status_code, 400)

    def test_empty_scene(self):
        response = self.create(x=100, y=50)
        self.assertEqual(response.status_code, 201)
        scene = TableObject.objects.get(kind="scene")
        self.assertEqual((scene.name, scene.width, scene.height), ("Scene", 1600, 1000))
        self.assertEqual((scene.x, scene.y), (-700, -450))
        self.assertEqual(self.create(x="nan").status_code, 400)

    def test_new_scenes_never_cover_existing_objects(self):
        # A crowded table: a 6x6 grid of notes around the requested centre.
        for row in range(6):
            for col in range(6):
                TableObject.objects.create(
                    table=self.table,
                    kind="note",
                    x=-900 + col * 300,
                    y=-900 + row * 300,
                    width=200,
                    height=200,
                )
        for data in (
            {},
            {"location": self.tavern.pk, "element": self.tavern_element.pk},
        ):
            with self.subTest(data=data):
                before = boxes_of(self.table)
                response = self.create(**data)
                scene = TableObject.objects.get(pk=response.json()["id"])
                self.assertFalse(overlaps_any(scene, before))
                # Nothing was captured: the notes all lie outside the scene.
                self.assertEqual(TableObject.objects.filter(kind="note").count(), 36)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlotSceneBroadcastTests(TransactionTestCase):
    def setUp(self):
        create_plot_world(self)
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        await socket.receive_json_from()
        return socket

    async def drain(self, socket):
        messages = []
        while not await socket.receive_nothing(timeout=0.2):
            messages.append(await socket.receive_json_from())
        return messages

    async def test_players_get_the_scene_but_not_the_hidden_tokens(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        def post():
            self.client.force_login(self.gm)
            return self.client.post(
                reverse("table:scene_create", kwargs={"pk": self.table.pk}),
                {"element": self.tavern_element.pk, "location": self.tavern.pk},
            )

        response = await sync_to_async(post)()
        self.assertEqual(response.status_code, 201)
        gm_kinds = sorted(m["object"]["kind"] for m in await self.drain(gm))
        self.assertEqual(gm_kinds, ["scene", "token", "token", "token", "token"])
        player_messages = await self.drain(player)
        self.assertEqual([m["object"]["kind"] for m in player_messages], ["scene"])

    async def test_websocket_scene_create_is_placed_freely(self):
        await database_sync_to_async(TableObject.objects.create)(
            table=self.table, kind="note", x=-100, y=-100, width=200, height=200
        )
        gm = await self.join(self.gm)
        await gm.send_json_to(
            {"type": "object.create", "kind": "scene", "x": -800, "y": -500}
        )
        scene = (await gm.receive_json_from())["object"]
        self.assertNotEqual((scene["x"], scene["y"]), (-800, -500))
        box = placement.bounds(scene["x"], scene["y"], scene["width"], scene["height"])
        self.assertFalse(placement._overlaps(box, (-100, -100, 100, 100)))
