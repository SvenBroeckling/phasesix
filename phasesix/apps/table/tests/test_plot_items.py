"""Plot images and texts on the table, their free placement, scene removal."""

import math
import random
from unittest import mock

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.campaigns.models import Campaign
from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.table import placement, plot_items, protocol
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    stored_table_files,
)


def create_plot_world(test):
    """``create_table_world`` plus a plot with two elements, locations and handouts.

    The tavern element has texts, an image with a description (tavern,
    letter), a description without image (cellar), an image without
    description (map) and a handout with neither (rumour).
    """
    create_table_world(test)
    test.plot = make_plot(test, test.campaign)
    test.chapter = PlotElement.objects.create(plot=test.plot, name="Chapter 1")
    test.tavern_element = PlotElement.objects.create(
        plot=test.plot,
        parent=test.chapter,
        name="At the tavern",
        ordering=1,
        gm_notes="The innkeeper lies.",
        player_summary="You enter a smoky tavern.",
    )
    test.tavern = Location.objects.create(
        plot=test.tavern_element.plot,
        name="Tavern",
        description="Smoky",
        image=SimpleUploadedFile("tavern.png", image_bytes((400, 200)), "image/png"),
    )
    test.cellar = Location.objects.create(
        plot=test.tavern_element.plot, name="Cellar", description="Dark"
    )
    test.tavern_element.locations.set([test.tavern, test.cellar])
    test.letter = Handout.objects.create(
        plot=test.tavern_element.plot,
        name="Letter",
        description="Sealed",
        image=SimpleUploadedFile("letter.png", image_bytes((2048, 512)), "image/png"),
    )
    test.map = Handout.objects.create(
        plot=test.tavern_element.plot,
        name="Map",
        description="",
        image=SimpleUploadedFile("map.png", image_bytes((100, 100)), "image/png"),
    )
    test.rumour = Handout.objects.create(
        plot=test.tavern_element.plot, name="Rumour", description="  "
    )
    test.tavern_element.handouts.set([test.letter, test.map, test.rumour])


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


def boxes_of(table, exclude=()):
    return [
        placement.bounds(o.x, o.y, o.width, o.height, o.rotation)
        for o in table.tableobject_set.exclude(pk__in=exclude)
    ]


def overlaps_any(obj, boxes):
    box = placement.bounds(obj.x, obj.y, obj.width, obj.height)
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
    def test_pruned_search_finds_the_nearest_free_spot(self):
        self.assertEqual(
            placement.free_position([(0, 0, 100, 100)], 500, 0, 200, 100), (500, 0)
        )
        self.assertEqual(
            placement.free_position([(0, 0, 100, 100)], 0, 0, 200, 100, margin=10),
            (110, 0),
        )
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

        # The result stays inside the coordinate range.
        edge = placement.MAX_COORDINATE
        x, y = placement.free_position(
            [(edge - 500, 0, edge, 500)], edge - 400, 0, 1600, 1000
        )
        self.assertLessEqual(x + 1600, edge)
        self.assertGreaterEqual(x, -edge)

        # Rotated objects count with their turned bounds.
        for got, expected in zip(
            placement.bounds(0, 0, 200, 100, 90), (50, -50, 150, 150), strict=True
        ):
            self.assertAlmostEqual(got, expected)

    def test_dense_table_is_placed_quickly(self):
        # 2025 tokens, 50 px apart: the request in the middle must leave the
        # whole crowd behind.
        boxes = [
            (col * 150, row * 150, col * 150 + 100, row * 150 + 100)
            for row in range(45)
            for col in range(45)
        ]
        # The work is counted, not timed: under a loaded parallel run even
        # this thread's CPU time grows. The grid index needs about 115,000
        # overlap tests here; checking every candidate against every box
        # would need about 40 million.
        overlaps = placement._overlaps
        tests = 0

        def counting(a, b):
            nonlocal tests
            tests += 1
            return overlaps(a, b)

        with mock.patch.object(placement, "_overlaps", counting):
            x, y = placement.free_position(boxes, 3000, 3000, 1600, 1000)
        rect = (x, y, x + 1600, y + 1000)
        grown = [(a - 80, b - 80, c + 80, d + 80) for a, b, c, d in boxes]
        self.assertFalse(any(overlaps(rect, b) for b in grown))
        self.assertLess(tests, 250_000)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlotAddViewTests(TestCase):
    def setUp(self):
        create_plot_world(self)
        self.plot_url = reverse("table:plot", kwargs={"pk": self.table.pk})
        self.add_url = reverse("table:plot_add", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def add(self, what, item=None, element=None, **data):
        data = {
            "x": 0,
            "y": 0,
            "element": element or self.tavern_element.pk,
            "what": what,
            **data,
        }
        if item is not None:
            data["id"] = item.pk if hasattr(item, "pk") else item
        return self.client.post(self.add_url, data, HTTP_ACCEPT_LANGUAGE="en")

    def added(self, what, item=None, **data):
        response = self.add(what, item, **data)
        self.assertEqual(response.status_code, 201, response.content)
        obj = TableObject.objects.get(pk=response.json()["id"])
        self.assertEqual(response.json(), obj.as_dict())
        return obj

    def test_campaign_without_plot_lists_none(self):
        # The GM lists the plot as a tree with what it offers.
        plot = self.client.get(self.plot_url).json()["plot"]
        self.assertEqual(plot["name"], "Plot")
        self.assertEqual(
            [(e["name"], e["depth"]) for e in plot["elements"]],
            [("Chapter 1", 0), ("At the tavern", 1)],
        )
        chapter, tavern = plot["elements"]
        self.assertEqual(
            chapter,
            {
                "id": self.chapter.pk,
                "name": "Chapter 1",
                "depth": 0,
                "has_gm_notes": False,
                "has_player_summary": False,
                "locations": [],
                "handouts": [],
            },
        )
        self.assertTrue(tavern["has_gm_notes"])
        self.assertTrue(tavern["has_player_summary"])

        def offered(items):
            return [(i["name"], bool(i["image_url"]), i["has_text"]) for i in items]

        # Items with neither an image nor a description are left out.
        self.assertEqual(
            offered(tavern["locations"]),
            [("Tavern", True, True), ("Cellar", False, True)],
        )
        self.assertEqual(
            offered(tavern["handouts"]),
            [("Letter", True, True), ("Map", True, False)],
        )
        self.assertIsNone(tavern["locations"][1]["image_url"])
        self.assertEqual(tavern["locations"][0]["id"], self.tavern.pk)

        # The table page names the endpoints.
        config = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        ).context["config"]
        self.assertEqual(config["plot_add_url"], self.add_url)
        self.assertEqual(config["plot_url"], self.plot_url)
        for old in ("scene_create_url", "scene_image_url", "plot_image_url"):
            self.assertNotIn(old, config)

        self.plot.delete()
        self.assertIsNone(self.client.get(self.plot_url).json()["plot"])

    def test_long_texts_get_taller_notes_up_to_a_limit(self):
        for what, item, name, text, hidden in (
            ("location_text", self.cellar, "Cellar", "Dark", False),
            ("handout_text", self.letter, "Letter", "Sealed", False),
            (
                "player_summary",
                None,
                "At the tavern",
                "You enter a smoky tavern.",
                False,
            ),
        ):
            with self.subTest(what=what):
                obj = self.added(what, item)
                self.assertEqual(
                    (obj.kind, obj.name, obj.data, obj.hidden, obj.layer),
                    ("note", name, {"text": text}, hidden, "objects"),
                )
                self.assertEqual(obj.width, plot_items.NOTE_WIDTH)
                self.assertEqual(obj.height, plot_items.NOTE_HEIGHTS[0])
                self.assertFalse(obj.file)

        # "hidden" adds images and texts hidden; GM notes stay hidden anyway.
        for what, item in (
            ("location", self.tavern),
            ("handout_text", self.letter),
            ("player_summary", None),
        ):
            with self.subTest(what=what):
                self.assertTrue(self.added(what, item, hidden="1").hidden)
                self.assertFalse(self.added(what, item, hidden="0").hidden)
        # An element's GM notes become GM info, hidden whatever "hidden" says.
        gm_info = self.added("gm_notes", hidden="0")
        self.assertEqual(
            (gm_info.kind, gm_info.name, gm_info.hidden, gm_info.width),
            ("gminfo", "At the tavern", True, protocol.GMINFO_SIZE),
        )
        self.assertEqual(
            gm_info.data,
            {"text": "The innkeeper lies.", "icon": "info", "section": False},
        )

        self.tavern_element.player_summary = "# Arrival\n\nA **smoky** tavern."
        self.tavern_element.save()
        self.assertEqual(
            self.add("player_summary").json()["html"],
            "<h1>Arrival</h1>\n<p>A <strong>smoky</strong> tavern.</p>",
        )

        self.tavern_element.player_summary = "word " * 400
        self.tavern_element.save()
        tall = self.added("player_summary")
        self.assertEqual(tall.height, plot_items.NOTE_HEIGHTS[1])
        self.assertEqual(tall.data["text"], ("word " * 400).strip())
        self.tavern_element.player_summary = "x" * 100_000
        self.tavern_element.save()
        huge = self.added("player_summary")
        self.assertEqual(len(huge.data["text"]), plot_items.MAX_NOTE_CHARACTERS)

        # New objects never cover existing ones: a 6x6 grid of notes around
        # the requested centre.
        TableObject.objects.all().delete()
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
        for what, item in (
            ("location", self.tavern),
            ("location", self.tavern),
            ("gm_notes", None),
            ("handout_text", self.letter),
        ):
            with self.subTest(what=what):
                before = boxes_of(self.table)
                self.assertFalse(overlaps_any(self.added(what, item), before))

    def test_missing_or_foreign_things_are_not_found(self):
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        foreign_element = PlotElement.objects.create(
            plot=make_plot(self, other),
            name="Elsewhere",
            gm_notes="Secret",
            player_summary="Far away",
        )
        foreign_location = Location.objects.create(
            plot=foreign_element.plot,
            name="Far",
            description="Distant",
            image=SimpleUploadedFile("far.png", image_bytes((10, 10)), "image/png"),
        )
        foreign_element.locations.add(foreign_location)
        for what, item, element in (
            ("location", foreign_location, foreign_element.pk),
            ("location", foreign_location, None),
            ("location_text", foreign_location, None),
            ("gm_notes", None, foreign_element.pk),
            ("player_summary", None, foreign_element.pk),
            ("location", self.tavern, self.chapter.pk),
            ("handout", self.letter, self.chapter.pk),
            ("location", self.tavern, "x"),
            ("location", "9999", None),
            ("location", "x", None),
            ("location", None, None),
            ("handout", "9999", None),
            # An image or text that isn't there.
            ("location", self.cellar, None),
            ("handout_text", self.map, None),
            ("handout", self.rumour, None),
            ("handout_text", self.rumour, None),
            ("gm_notes", None, self.chapter.pk),
            ("player_summary", None, self.chapter.pk),
        ):
            with self.subTest(what=what, item=item, element=element):
                self.assertEqual(self.add(what, item, element).status_code, 404)
        self.plot.delete()
        self.assertEqual(self.add("location", self.tavern).status_code, 404)
        self.assertFalse(TableObject.objects.exists())

    def test_unknown_what_or_invalid_position_is_refused(self):
        for what, data in (
            ("scene", {}),
            ("", {}),
            ("location", {"x": "nan"}),
            ("location", {"y": "2e6"}),
        ):
            with self.subTest(what=what, data=data):
                self.assertEqual(self.add(what, self.tavern, **data).status_code, 400)
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.plot_url).status_code, 403)
                self.assertEqual(self.add("location", self.tavern).status_code, 403)
                self.assertEqual(self.add("gm_notes").status_code, 403)
        self.assertFalse(TableObject.objects.exists())

    def test_unusable_image_is_refused(self):
        # A failed create leaves no file behind.
        before = stored_table_files()
        with (
            mock.patch.object(
                TableObject, "save", side_effect=RuntimeError("db"), autospec=True
            ),
            self.assertRaises(RuntimeError),
        ):
            self.add("location", self.tavern)
        self.assertEqual(stored_table_files(), before)
        self.assertFalse(TableObject.objects.exists())

        obj = self.added("location", self.tavern, x=100, y=50)
        self.assertEqual(
            (obj.kind, obj.name, obj.layer), ("image", "Tavern", "objects")
        )
        self.assertEqual((obj.width, obj.height), (400, 200))
        self.assertEqual((obj.x, obj.y), (-100, -50))
        self.assertFalse(obj.hidden)
        # A copy of the location image, inside the table's folder.
        self.assertTrue(obj.file.name.startswith(f"table/{self.table.pk}/"))
        self.assertNotEqual(obj.file.name, self.tavern.image.name)
        with obj.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (400, 200))
        # No NPC or foe tokens come along any more.
        self.assertEqual(TableObject.objects.count(), 1)
        # A handout image is sized like an upload.
        obj = self.added("handout", self.letter)
        self.assertEqual((obj.kind, obj.name), ("image", "Letter"))
        self.assertEqual((obj.width, obj.height), (1024, 256))

        self.tavern.image.storage.delete(self.tavern.image.name)
        self.assertEqual(self.add("location", self.tavern).status_code, 400)
        self.assertEqual(TableObject.objects.count(), 2)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlotAddBroadcastTests(TransactionTestCase):
    def setUp(self):
        create_plot_world(self)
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
        await socket.receive_json_from()
        return socket

    def post(self, what, item=None, **data):
        self.client.force_login(self.gm)
        data = {"element": self.tavern_element.pk, "what": what, **data}
        if item is not None:
            data["id"] = item.pk
        return self.client.post(
            reverse("table:plot_add", kwargs={"pk": self.table.pk}), data
        )

    async def test_everyone_gets_the_new_image(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        response = await sync_to_async(self.post)("handout", self.letter)
        self.assertEqual(response.status_code, 201)
        for socket in (gm, player):
            message = await socket.receive_json_from()
            self.assertEqual(message["object"], response.json())
            self.assertTrue(await socket.receive_nothing())

    async def test_only_the_gm_gets_the_gm_notes(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        response = await sync_to_async(self.post)("gm_notes")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["hidden"])
        message = await gm.receive_json_from()
        self.assertEqual(message["object"], response.json())
        self.assertTrue(await player.receive_nothing())

    async def test_only_the_gm_gets_what_is_added_hidden(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        response = await sync_to_async(self.post)("handout", self.letter, hidden="1")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["hidden"])
        message = await gm.receive_json_from()
        self.assertEqual(message["object"], response.json())
        self.assertTrue(await player.receive_nothing())

    async def test_gm_notes_never_reach_the_players(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        response = await sync_to_async(self.post)("gm_notes", hidden="0")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["hidden"])
        self.assertEqual((await gm.receive_json_from())["object"], response.json())
        self.assertTrue(await player.receive_nothing())

    async def test_scenes_can_no_longer_be_created(self):
        gm = await self.join(self.gm)
        await gm.send_json_to(
            {"type": "object.create", "kind": "scene", "x": 0, "y": 0}
        )
        self.assertEqual(
            await gm.receive_json_from(), {"type": "error", "message": "unknown kind"}
        )
        self.assertFalse(await database_sync_to_async(TableObject.objects.exists)())
