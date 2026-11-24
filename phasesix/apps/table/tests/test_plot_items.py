"""Plot images and texts on the table, their free placement, scene removal."""

import functools
import math
import os
import random
import threading
import time
from unittest import mock

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from apps.campaigns.models import Campaign
from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.table import operations, placement, plot_items, protocol
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    media_bytes,
    stored_table_files,
)


def stored_files():
    """Every file below MEDIA_ROOT, as relative paths."""
    root = settings.MEDIA_ROOT
    return {
        os.path.relpath(os.path.join(folder, name), root)
        for folder, _dirs, names in os.walk(root)
        for name in names
    }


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
    # One by one: set() and add() with several insert the links in set order.
    for location in (test.tavern, test.cellar):
        test.tavern_element.locations.add(location)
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
    for handout in (test.letter, test.map, test.rumour):
        test.tavern_element.handouts.add(handout)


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

    def test_many_positions_tile_next_to_each_other_and_cover_nothing(self):
        # A wall right of the request and a block on it.
        boxes = [(30, -500, 60, 500), (-40, -40, 0, 0)]
        positions = placement.free_positions(boxes, 30, 0, 0, 10, 10, margin=0)
        self.assertEqual(len(positions), 30)
        self.assertEqual(positions[0], (0, 0))
        rects = [(x, y, x + 10, y + 10) for x, y in positions]
        for index, rect in enumerate(rects):
            others = [*boxes, *rects[:index], *rects[index + 1 :]]
            self.assertFalse(any(placement._overlaps(rect, box) for box in others))
            # On the lattice through the first.
            self.assertEqual((rect[0] % 10, rect[1] % 10), (0, 0))
        self.assertEqual(placement.free_positions(boxes, 0, 0, 0, 10, 10), [])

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
                "foes": [],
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

    def test_a_scenes_locations_and_handouts_come_in_the_order_they_were_linked(
        self,
    ):
        from apps.plots.visibility import prepare_campaign_plot_elements

        # Linked again, the tavern and the letter come last, made first or not.
        for relation, item in (("locations", self.tavern), ("handouts", self.letter)):
            getattr(self.tavern_element, relation).remove(item)
            getattr(self.tavern_element, relation).add(item)
        tavern = next(
            element
            for element in self.client.get(self.plot_url).json()["plot"]["elements"]
            if element["id"] == self.tavern_element.pk
        )
        prepare_campaign_plot_elements([self.tavern_element], self.campaign, self.gm)
        self.assertEqual(
            [item["name"] for item in tavern["locations"]], ["Cellar", "Tavern"]
        )
        self.assertEqual(
            [item["name"] for item in tavern["handouts"]], ["Map", "Letter"]
        )
        # The campaign plot's chips show them in the same order.
        self.assertEqual(
            [link.item.name for link in self.tavern_element.location_links],
            ["Cellar", "Tavern"],
        )
        self.assertEqual(
            [link.item.name for link in self.tavern_element.handout_links],
            ["Map", "Rumour", "Letter"],
        )

    def test_the_listing_costs_the_same_queries_for_few_and_many_scenes(self):
        from apps.rules.models import Foe, FoeType

        def listing():
            return self.client.get(self.plot_url).json()["plot"]["elements"]

        listing()  # The first request also loads what stays cached.
        with self.assertNumQueries(12):
            self.assertEqual(len(listing()), 2)
        foe_type = FoeType.objects.create(name_de="Bestien")
        for number in range(6):
            scene = PlotElement.objects.create(
                plot=self.plot, parent=self.chapter, name=f"Scene {number}"
            )
            for kind in range(3):
                scene.locations.add(
                    Location.objects.create(
                        plot=self.plot, name=f"Place {number}{kind}", description="-"
                    )
                )
                scene.handouts.add(
                    Handout.objects.create(
                        plot=self.plot, name=f"Note {number}{kind}", description="-"
                    )
                )
                scene.foes.add(
                    Foe.objects.create(name_de=f"Foe {number}{kind}", type=foe_type)
                )
        with self.assertNumQueries(12):
            elements = listing()
        self.assertEqual(len(elements), 8)
        self.assertEqual(
            sorted(len(element["foes"]) for element in elements), [0, 0] + [3] * 6
        )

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
class SceneFoeTests(TestCase):
    """A scene's foes in the adventure picker with their count, and placing
    them as that many tokens (``table:plot_foe_add``)."""

    def setUp(self):
        from apps.plots.models import PlotElementFoe
        from apps.rules.models import Foe, FoeType

        create_plot_world(self)
        foe_type = FoeType.objects.create(name_de="Soldaten")
        self.legionary = Foe.objects.create(
            name_de="Legionär", type=foe_type, health=6, role="minion", tier=1
        )
        self.centurion = Foe.objects.create(
            name_de="Zenturio", type=foe_type, health=12
        )
        self.spy = Foe.objects.create(name_de="Spion", type=foe_type, health=4)
        for foe in (self.legionary, self.centurion, self.spy):
            foe.extensions.add(self.campaign.world_extension)
        # One by one: add() with several inserts the links in set order.
        self.tavern_element.foes.add(self.legionary)
        self.tavern_element.foes.add(self.centurion)
        PlotElementFoe.objects.filter(foe=self.legionary).update(
            count=3, is_visible=True
        )
        # In the pool, in no scene.
        self.plot.foes.add(self.spy)
        self.url = reverse("table:plot_foe_add", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def place(self, foe, element=None, **data):
        return self.client.post(
            self.url,
            {
                "x": 0,
                "y": 0,
                "element": self.tavern_element.pk if element is None else element,
                "foe": foe.pk,
                **data,
            },
        )

    def test_the_listing_carries_each_scenes_foes_with_their_count(self):
        from django.utils import translation

        from apps.rules.models import Foe

        plot = self.client.get(
            reverse("table:plot", kwargs={"pk": self.table.pk}),
            HTTP_ACCEPT_LANGUAGE="de",
        )
        with translation.override("de"):
            minion = str(Foe.Role.MINION.label)
        elements = {e["id"]: e for e in plot.json()["plot"]["elements"]}
        self.assertEqual(
            elements[self.tavern_element.pk]["foes"],
            [
                {
                    "id": self.legionary.pk,
                    "name": "Legionär",
                    "image_url": None,
                    "health": 6,
                    "type": "Soldaten",
                    "role": "minion",
                    "role_display": minion,
                    "tier": 1,
                    "count": 3,
                    "is_visible": True,
                },
                {
                    "id": self.centurion.pk,
                    "name": "Zenturio",
                    "image_url": None,
                    "health": 12,
                    "type": "Soldaten",
                    "role": None,
                    "role_display": None,
                    "tier": None,
                    "count": 1,
                    "is_visible": False,
                },
            ],
        )
        unassigned = elements[plot_items.UNASSIGNED_ELEMENT_ID]
        self.assertEqual(
            [(f["name"], f["count"]) for f in unassigned["foes"]], [("Spion", 1)]
        )
        self.assertEqual(unassigned["locations"], [])

    def test_gm_places_a_scene_foe_as_its_count_of_tokens(self):
        from django.test.utils import override_settings as settings_override

        existing = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            foe=self.legionary,
            x=-50,
            y=-50,
            width=100,
            height=100,
            data={"health": {"value": 2, "max": 6}},
        )
        # A battlemap with a 70 px grid under the drop point.
        TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=-1000,
            y=-1000,
            width=2000,
            height=2000,
            data={"grid": {"size": 70}},
        )
        with (
            settings_override(CHANNEL_LAYERS=IN_MEMORY_LAYERS),
            mock.patch.object(protocol, "group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.place(self.legionary, hidden="1")

        self.assertEqual(response.status_code, 201, response.content)
        shapes = response.json()["objects"]
        self.assertEqual(
            [shape["name"] for shape in shapes],
            ["Legionär 1", "Legionär 2", "Legionär 3"],
        )
        tokens = list(
            TableObject.objects.filter(pk__in=[shape["id"] for shape in shapes])
        )
        self.assertEqual(len(tokens), 3)
        for token in tokens:
            with self.subTest(token=token.name):
                self.assertEqual(token.foe, self.legionary)
                self.assertTrue(token.hidden)
                self.assertEqual(token.layer, TableObject.LAYER_TOKENS)
                self.assertEqual((token.width, token.height), (70, 70))
                self.assertEqual(token.data["health"], {"value": 6, "max": 6})
                # On the map, on no other token.
                self.assertTrue(-1000 <= token.x and token.x + 70 <= 1000)
                others = [
                    placement.bounds(o.x, o.y, o.width, o.height)
                    for o in TableObject.objects.filter(
                        layer=TableObject.LAYER_TOKENS
                    ).exclude(pk=token.pk)
                ]
                self.assertFalse(overlaps_any(token, others))
        # The token already there is untouched; each new one is broadcast to
        # the GM only, as they are hidden.
        existing.refresh_from_db()
        self.assertEqual(
            (existing.x, existing.data["health"]), (-50, {"value": 2, "max": 6})
        )
        self.assertEqual(
            [call.args[0] for call in group_send.call_args_list],
            [self.table.gm_group] * 3,
        )

        # A count of its own, a pool foe, one token keeps the foe's name.
        response = self.place(self.centurion, count="2")
        self.assertEqual(len(response.json()["objects"]), 2)
        response = self.place(self.spy, element=plot_items.UNASSIGNED_ELEMENT_ID)
        self.assertEqual(
            [shape["name"] for shape in response.json()["objects"]], ["Spion"]
        )

        # Placed again, the numbers go on from those on the table, and one
        # more spy beside the first one gets a number.
        response = self.place(self.legionary, count="2")
        self.assertEqual(
            [shape["name"] for shape in response.json()["objects"]],
            ["Legionär 4", "Legionär 5"],
        )
        response = self.place(self.spy, element=plot_items.UNASSIGNED_ELEMENT_ID)
        self.assertEqual(
            [shape["name"] for shape in response.json()["objects"]], ["Spion 1"]
        )

    def test_scene_foe_names_go_on_from_the_foes_tokens(self):
        # As long as a token name can be with a number up to 9.
        long_name = "x" * 118
        cases = [
            ("first one", 1, [], ["Skelett"]),
            ("first three", 3, [], ["Skelett 1", "Skelett 2", "Skelett 3"]),
            ("after three", 2, ["Skelett 1", "Skelett 3"], ["Skelett 4", "Skelett 5"]),
            ("after the plain name", 1, ["Skelett"], ["Skelett 1"]),
            ("three after it", 2, ["Skelett"], ["Skelett 1", "Skelett 2"]),
            ("one after numbers", 1, ["Skelett 2"], ["Skelett 3"]),
            # A hand-set name, or one of another name, takes no number.
            ("other names", 1, ["Knochenmann", "Skelettkrieger 7"], ["Skelett"]),
            (
                "cut for the number",
                2,
                [f"{long_name} 9"],
                [f"{long_name[:-1]} 10", f"{long_name[:-1]} 11"],
            ),
            ("after a cut one", 1, [f"{long_name[:-1]} 11"], [f"{long_name[:-1]} 12"]),
        ]
        for case, count, taken, expected in cases:
            name = long_name if "cut" in case else "Skelett"
            with self.subTest(case):
                self.assertEqual(
                    plot_items.scene_foe_names(name, count, taken), expected
                )

    def test_placing_many_costs_about_as_much_as_placing_few(self):
        # A busy table: 40 tokens and a gridded map under the drop point.
        TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=-3000,
            y=-3000,
            width=6000,
            height=6000,
            data={"grid": {"size": 70}},
        )
        TableObject.objects.bulk_create(
            TableObject(
                table=self.table,
                kind=TableObject.KIND_TOKEN,
                layer=TableObject.LAYER_TOKENS,
                foe=self.centurion,
                x=(index % 8) * 70 - 280,
                y=(index // 8) * 70 - 175,
                width=70,
                height=70,
                z=index,
            )
            for index in range(40)
        )
        costs = {}
        for count in (10, 99):
            # The capture outside the callbacks block, so it counts the
            # broadcasts that run after the commit too.
            with (
                mock.patch.object(protocol, "group_send") as group_send,
                CaptureQueriesContext(connection) as queries,
                self.captureOnCommitCallbacks(execute=True),
            ):
                response = self.place(self.legionary, count=str(count))
            self.assertEqual(response.status_code, 201)
            self.assertEqual(len(response.json()["objects"]), count)
            # One upsert each to the GM and, as they are visible, the players.
            self.assertEqual(group_send.call_count, 2 * count)
            costs[count] = len(queries)
        # The queries do not grow with the count, and stay few.
        self.assertEqual(costs[99], costs[10])
        self.assertLessEqual(costs[99], 25)
        # No two of the foe's tokens share a name.
        names = TableObject.objects.filter(foe=self.legionary).values_list(
            "name", flat=True
        )
        self.assertEqual(len(set(names)), 10 + 99)
        # No token covers another.
        tokens = list(TableObject.objects.filter(layer=TableObject.LAYER_TOKENS))
        self.assertEqual(len(tokens), 40 + 10 + 99)
        boxes = [placement.bounds(t.x, t.y, t.width, t.height) for t in tokens]
        for index, box in enumerate(boxes):
            others = boxes[:index] + boxes[index + 1 :]
            self.assertFalse(
                any(placement._overlaps(box, other) for other in others), tokens[index]
            )

    def test_only_the_gm_places_foes_of_the_tables_plot(self):
        before = TableObject.objects.count()
        for count in ("0", "100", "drei"):
            with self.subTest(count=count):
                self.assertEqual(
                    self.place(self.legionary, count=count).status_code, 400
                )
        # Not in that scene, not in the plot, unknown or malformed ids.
        for element, foe in (
            (self.chapter.pk, self.legionary),
            (plot_items.UNASSIGNED_ELEMENT_ID, self.legionary),
            ("x", self.legionary),
            (self.tavern_element.pk, self.spy),
        ):
            with self.subTest(element=element, foe=foe.name_de):
                self.assertEqual(self.place(foe, element=element).status_code, 404)
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        other_table = Table.objects.create(campaign=other, name="Other")
        response = self.client.post(
            reverse("table:plot_foe_add", kwargs={"pk": other_table.pk}),
            {
                "x": 0,
                "y": 0,
                "element": self.tavern_element.pk,
                "foe": self.legionary.pk,
            },
        )
        self.assertEqual(response.status_code, 404)
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.place(self.legionary).status_code, 403)
        self.assertEqual(TableObject.objects.count(), before)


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


class PlotItemFromTableTests(TestCase):
    """``plot_items.create_plot_item``: a table image kept as a handout or location."""

    def setUp(self):
        create_table_world(self)

    def image(self, table=None, kind=TableObject.KIND_IMAGE, name="Scan", **fields):
        obj = TableObject(
            table=table or self.table,
            kind=kind,
            name=name,
            created_by=self.gm,
            **fields,
        )
        obj.file.save("scan.png", ContentFile(image_bytes((40, 20))), save=False)
        obj.save()
        return obj

    def master_table(self):
        master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.campaign.epoch_extension,
            world_extension=self.campaign.world_extension,
            created_by=self.gm,
        )
        return Table.objects.create(plot=master, name="Master table")

    def test_an_image_becomes_an_unassigned_handout_or_location_of_the_tables_plot(
        self,
    ):
        cases = {
            # The campaign has no plot yet: its stub plot appears.
            "campaign without a plot": ("location", self.table),
            "campaign with a plot": ("handout", self.table),
            "master table": ("handout", self.master_table()),
        }
        for case, (kind, table) in cases.items():
            with self.subTest(case=case):
                obj = self.image(table, kind=TableObject.KIND_MAP)

                item = plot_items.create_plot_item(obj, kind, "  Old map ")

                plot = table.plot or Plot.objects.get(campaign=self.campaign)
                self.assertIsInstance(item, plot_items.KEEP_AS[kind])
                self.assertEqual(
                    (item.plot, item.name, item.description), (plot, "Old map", "")
                )
                self.assertIn(item, getattr(plot, f"unassigned_{kind}s")())
                # A file of its own with the same picture.
                self.assertNotEqual(item.image.name, obj.file.name)
                with item.image.open("rb") as copy, obj.file.open("rb") as original:
                    self.assertEqual(copy.read(), original.read())
                obj.refresh_from_db()
                self.assertEqual(obj.plot_item, item)
                self.assertEqual(obj.name, "Scan")
                self.assertEqual(
                    obj.as_dict(for_gm=True)["plot_item"],
                    {
                        "kind": kind,
                        "id": item.pk,
                        "name": "Old map",
                        "url": plot.get_editor_url(),
                    },
                )
                # The plot's handouts are the game master's.
                self.assertNotIn("plot_item", obj.as_dict())
        self.assertEqual(Plot.objects.filter(campaign=self.campaign).count(), 1)

    def test_what_cannot_become_a_handout_is_refused_and_leaves_nothing(self):
        # A failed copy leaves no stub plot behind either.
        missing = TableObject.objects.create(table=self.table, kind="image", data={})
        missing.file.name = "table/missing.png"
        missing.save()
        with self.assertRaises(plot_items.UnreadableImage):
            plot_items.create_plot_item(missing, "location", "Map")
        self.assertFalse(Plot.objects.filter(campaign=self.campaign).exists())

        image = self.image()
        linked = self.image()
        handout = plot_items.create_plot_item(linked, "handout", "Letter")
        audio = self.image(kind=TableObject.KIND_AUDIO)
        note = TableObject.objects.create(table=self.table, kind="note", data={})
        bare = TableObject.objects.create(table=self.table, kind="image", data={})
        refusals = {
            "unknown kind": (image, "npc", "Letter", plot_items.UnknownPlotItemKind),
            "no name": (image, "handout", "   ", plot_items.InvalidPlotItemName),
            "name not a string": (
                image,
                "handout",
                None,
                plot_items.InvalidPlotItemName,
            ),
            "name too long": (
                image,
                "handout",
                "x" * (plot_items.MAX_PLOT_ITEM_NAME + 1),
                plot_items.InvalidPlotItemName,
            ),
            "audio": (audio, "handout", "Song", plot_items.NotAnImage),
            "note": (note, "handout", "Clue", plot_items.NotAnImage),
            "image without file": (bare, "location", "Map", plot_items.NotAnImage),
            "already a handout": (
                linked,
                "location",
                "Map",
                plot_items.AlreadyPlotItem,
            ),
        }
        handouts, locations = Handout.objects.count(), Location.objects.count()
        files = stored_files()
        for case, (obj, kind, name, error) in refusals.items():
            with self.subTest(case=case), self.assertRaises(error) as raised:
                plot_items.create_plot_item(obj, kind, name)
            self.assertTrue(str(raised.exception))
        self.assertEqual(raised.exception.item, handout)
        self.assertEqual(
            (Handout.objects.count(), Location.objects.count()), (handouts, locations)
        )
        self.assertEqual(stored_files(), files)
        with self.assertRaises(plot_items.NoPlotScope):
            plot_items.table_plot(Table(name="Sandbox"))

    def test_both_sides_are_deleted_on_their_own(self):
        obj = self.image()
        handout = plot_items.create_plot_item(obj, "handout", "Letter")
        storage = handout.image.storage

        # Deleting the handout keeps the object, its file and other handouts' files.
        shared = Handout.objects.create(
            plot=handout.plot, name="Old copy", image=handout.image.name
        )
        with self.captureOnCommitCallbacks(execute=True):
            shared.delete()
        self.assertTrue(storage.exists(handout.image.name))
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            handout.delete()
        self.assertFalse(storage.exists(handout.image.name))
        obj.refresh_from_db()
        self.assertIsNone(obj.plot_item)
        self.assertNotIn("plot_item", obj.as_dict(for_gm=True))
        # The GM's table forgets the handout; the players hear nothing.
        self.assertEqual(
            [call.args for call in group_send.call_args_list],
            [
                (
                    self.table.gm_group,
                    {"type": "object.upserted", "object": obj.as_dict(for_gm=True)},
                )
            ],
        )
        self.assertTrue(obj.file.storage.exists(obj.file.name))

        # The image is free again, and deleting it keeps its location.
        location = plot_items.create_plot_item(obj, "location", "Tower")
        with self.captureOnCommitCallbacks(execute=True):
            obj.delete()
        location.refresh_from_db()
        self.assertTrue(storage.exists(location.image.name))

    def test_a_table_with_linked_images_loads_in_the_same_queries(self):
        def load():
            with CaptureQueriesContext(connection) as queries:
                shapes = [
                    obj.as_dict(for_gm=True)
                    for obj in self.table.tableobject_set.for_state(for_gm=True)
                ]
            return len(queries), shapes

        plot_items.create_plot_item(self.image(), "handout", "One")
        before, _shapes = load()
        for name in ("Two", "Three"):
            plot_items.create_plot_item(self.image(), "location", name)
        self.image()

        after, shapes = load()
        self.assertEqual(after, before)
        self.assertEqual(
            sorted(s.get("plot_item", {}).get("name", "") for s in shapes),
            ["", "One", "Three", "Two"],
        )
        # Players pay no joins for it and never see it.
        with CaptureQueriesContext(connection) as queries:
            shapes = [obj.as_dict() for obj in self.table.tableobject_set.for_state()]
        self.assertNotIn("plots_handout", " ".join(q["sql"] for q in queries))
        self.assertFalse(any("plot_item" in shape for shape in shapes))

    def upload(self, table=None, user=None, content=None, **fields):
        self.client.force_login(user or self.gm)
        file = fields.pop("file", None) or SimpleUploadedFile(
            "Old scan.png", content or image_bytes(), "image/png"
        )
        return self.client.post(
            reverse("table:upload", kwargs={"pk": (table or self.table).pk}),
            {"file": file, "x": 0, "y": 0, **fields},
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_an_upload_keeps_its_image_as_a_handout_or_location(self):
        # Without the new fields an upload is what it was.
        response = self.upload()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["name"], "Old scan")
        self.assertNotIn("plot_item", response.json())
        self.assertEqual(self.upload(name="  Tower ").json()["name"], "Tower")
        self.assertFalse(Plot.objects.exists())

        # The campaign's (stub) plot and a master table's plot get the item.
        self.gm.is_staff = True
        self.gm.save()
        master_table = self.master_table()
        for table, keep_as in ((self.table, "handout"), (master_table, "location")):
            with self.subTest(table=table.name):
                response = self.upload(table, name=" Letter ", keep_as=keep_as)
                self.assertEqual(response.status_code, 201, response.content)
                obj = TableObject.objects.get(pk=response.json()["id"])
                item = obj.plot_item
                self.assertEqual((obj.name, item.name), ("Letter", "Letter"))
                self.assertIsInstance(item, plot_items.KEEP_AS[keep_as])
                self.assertEqual(item.plot, plot_items.table_plot(table))
                self.assertEqual(response.json(), obj.as_dict(for_gm=True))

        # Audio ignores the choice, with a notice.
        response = self.upload(
            file=SimpleUploadedFile("drone.ogg", media_bytes("audio/ogg"), "audio/ogg"),
            name="Drone",
            keep_as="handout",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertIn("Only images are kept", response.json()["notice"])
        self.assertNotIn("plot_item", response.json())

        # Refusals make nothing, not even the object or a file.
        objects, files = TableObject.objects.count(), stored_files()
        refusals = {
            "unknown choice": ({"keep_as": "npc", "name": "X"}, "keep_as"),
            "no name": ({"keep_as": "handout"}, "name"),
            "blank name": ({"keep_as": "location", "name": "  "}, "name"),
            "long name": ({"name": "x" * 121}, "name"),
        }
        for case, (fields, code) in refusals.items():
            with self.subTest(case=case):
                response = self.upload(**fields)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], code)
                self.assertTrue(response.json()["error"])
        with mock.patch(
            "apps.table.plot_items.table_plot",
            side_effect=plot_items.NoPlotScope("No plot."),
        ):
            response = self.upload(name="Map", keep_as="handout")
        self.assertEqual(
            (response.status_code, response.json()),
            (400, {"error": "No plot.", "code": "no_plot"}),
        )
        self.assertEqual(TableObject.objects.count(), objects)
        self.assertEqual(stored_files(), files)
        # The game master's alone.
        response = self.upload(user=self.player, name="Map", keep_as="handout")
        self.assertEqual(response.status_code, 403)

    def test_an_image_on_the_table_is_kept_through_the_endpoint(self):
        image = self.image()
        note = TableObject.objects.create(table=self.table, kind="note", data={})
        elsewhere = self.image(Table.objects.create(campaign=self.campaign, name="B"))

        def keep(obj, user=None, **fields):
            self.client.force_login(user or self.gm)
            return self.client.post(
                reverse(
                    "table:keep_as",
                    kwargs={"pk": self.table.pk, "object_id": obj.pk},
                ),
                fields,
                HTTP_ACCEPT_LANGUAGE="en",
            )

        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                response = keep(image, user, keep_as="handout", name="Letter")
                self.assertEqual(response.status_code, 403)
        self.assertEqual(keep(elsewhere, keep_as="handout", name="L").status_code, 404)
        for obj, fields, code in (
            (image, {"name": "Letter"}, "keep_as"),
            (image, {"keep_as": "none", "name": "Letter"}, "keep_as"),
            (image, {"keep_as": "handout"}, "name"),
            (note, {"keep_as": "handout", "name": "Clue"}, "not_image"),
        ):
            with self.subTest(fields=fields, kind=obj.kind):
                response = keep(obj, **fields)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], code)
        self.assertFalse(Handout.objects.exists())

        response = keep(image, keep_as="handout", name="Letter")
        self.assertEqual(response.status_code, 201, response.content)
        handout = Handout.objects.get()
        self.assertEqual(
            response.json()["plot_item"],
            {
                "kind": "handout",
                "id": handout.pk,
                "name": "Letter",
                "url": handout.plot.get_editor_url(),
            },
        )
        # A second time names the item it is already.
        response = keep(image, keep_as="location", name="Map")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "already")
        self.assertEqual(response.json()["plot_item"]["id"], handout.pk)
        self.assertEqual(
            response.json()["error"], "This image is already the handout “Letter”."
        )
        self.assertFalse(Location.objects.exists())


class PlotItemRaceTests(TransactionTestCase):
    """Requests that wait for the lock of a keep see what it kept."""

    def setUp(self):
        create_table_world(self)

    def waiting_for_a_lock(self):
        """Whether another connection of this database waits for a lock."""
        with connection.cursor() as cursor:
            # The statistics are a snapshot per transaction otherwise.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = "
                "current_database() AND wait_event_type = 'Lock'"
            )
            return cursor.fetchone()[0] > 0

    def while_kept(self, obj, second):
        """Run ``second()`` in another connection while a keep of ``obj`` as
        the handout "First" holds its lock; return the keep and the outcome."""
        outcome = {}

        def run():
            try:
                outcome["value"] = second()
            except Exception as error:  # noqa: BLE001
                outcome["error"] = error
            finally:
                connection.close()

        thread = threading.Thread(target=run)
        with transaction.atomic():
            first = plot_items.create_plot_item(obj, "handout", "First")
            thread.start()
            deadline = time.monotonic() + 10
            while not self.waiting_for_a_lock():
                self.assertLess(time.monotonic(), deadline, f"never waited: {outcome}")
        thread.join(10)
        self.assertFalse(thread.is_alive())
        return first, outcome

    def image(self):
        obj = TableObject(table=self.table, kind="image", name="Scan")
        obj.file.save("scan.png", ContentFile(image_bytes()), save=False)
        obj.save()
        return obj

    def test_a_second_keep_finds_the_first_one(self):
        for kind in ("handout", "location"):
            with self.subTest(kind=kind):
                obj = self.image()
                stale = TableObject.objects.get(pk=obj.pk)
                first, outcome = self.while_kept(
                    obj,
                    functools.partial(
                        plot_items.create_plot_item, stale, kind, "Second"
                    ),
                )
                self.assertIsInstance(outcome.get("error"), plot_items.AlreadyPlotItem)
                self.assertEqual(outcome["error"].item, first)
                self.assertEqual(TableObject.objects.get(pk=obj.pk).handout, first)
        self.assertEqual(Handout.objects.count(), 2)
        self.assertFalse(Location.objects.exists())

    def test_an_update_that_waited_shows_the_new_link(self):
        obj = self.image()

        def update():
            with transaction.atomic():
                locked = TableObject.objects.select_for_update(of=("self",))
                got = operations.get_object(self.table, obj.pk, locked)
                return got.as_dict(for_gm=True).get("plot_item")

        first, outcome = self.while_kept(obj, update)
        self.assertNotIn("error", outcome)
        self.assertEqual(outcome["value"]["id"], first.pk)
