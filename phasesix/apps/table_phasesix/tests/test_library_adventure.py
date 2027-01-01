"""The adventure library (``providers.adventure``): the table's plot on the table, and
pictures of the table kept as handouts and locations."""

import json
import os
import threading
from unittest import mock

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from taflor_server import api
from taflor_server.host import LIBRARY_ICONS, SourceKind, SourceRecord

from apps.campaigns.deletion import delete_campaign
from apps.campaigns.models import Campaign
from apps.plots.models import Handout, Location, Plot, PlotElement, PlotElementFoe
from apps.rules.models import Foe, FoeType
from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.providers import adventure
from apps.table_phasesix.tests.test_host import page_config
from apps.table_phasesix.tests.utils import (
    TableObject,
    create_table_world,
    image_bytes,
    make_table,
)


def make_plot(test, campaign, name="Plot"):
    return Plot.objects.create(
        name=name,
        player_abstract="",
        gm_description="",
        epoch_extension=campaign.epoch_extension,
        world_extension=campaign.world_extension,
        created_by=test.gm,
        campaign=campaign,
    )


def stored_files():
    """Every file below MEDIA_ROOT, as relative paths."""
    root = settings.MEDIA_ROOT
    return {
        os.path.relpath(os.path.join(folder, name), root)
        for folder, _dirs, names in os.walk(root)
        for name in names
    }


def picture(name, size=(10, 10)):
    return SimpleUploadedFile(f"{name}.png", image_bytes(size), "image/png")


def create_plot_world(test):
    """``create_table_world`` plus a plot: chapter 1 holds "At the tavern", with GM notes,
    a player summary, a location with a picture and a text (tavern), one with only a text
    (cellar), a handout with both (letter), one with a picture only (map), one with
    neither (rumour), and three wolves."""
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
        plot=test.plot,
        name="Tavern",
        description="Smoky",
        image=picture("tavern", (400, 200)),
    )
    test.cellar = Location.objects.create(
        plot=test.plot, name="Cellar", description="Dark"
    )
    # One by one: add() with several inserts the links in set order.
    for location in (test.tavern, test.cellar):
        test.tavern_element.locations.add(location)
    test.letter = Handout.objects.create(
        plot=test.plot,
        name="Letter",
        description="Sealed",
        image=picture("letter", (2048, 512)),
    )
    test.map = Handout.objects.create(
        plot=test.plot, name="Map", description="", image=picture("map")
    )
    test.rumour = Handout.objects.create(
        plot=test.plot, name="Rumour", description="  "
    )
    for handout in (test.letter, test.map, test.rumour):
        test.tavern_element.handouts.add(handout)
    test.foe_type = FoeType.objects.create(name_de="Bestien")
    test.wolf = Foe.objects.create(name_de="Wolf", name_en="Wolf", type=test.foe_type)
    PlotElementFoe.objects.create(
        plotelement=test.tavern_element, foe=test.wolf, count=3
    )


class FoeTokens:
    """A stand-in for the token source provider (SW4): foes by their name."""

    id = bridge.PROVIDER_ID

    def kinds(self, table):
        return [SourceKind("foe", "Foes")]

    def list(self, table, user, query, kind, filters):
        return []

    def resolve(self, table, ref):
        foe = bridge.record_of(ref)
        if foe is None:
            raise LookupError(ref)
        return SourceRecord(ref=ref, name=foe.name)

    def image(self, table, ref, user, size):
        return None

    def apply_token_patch(self, token, patch):
        return patch

    def policies(self):
        return []


def with_foe_tokens(test_func):
    return mock.patch.object(
        PhaseSixHost, "token_providers", lambda self, table: [FoeTokens()]
    )(test_func)


class LibraryClient:
    """The Taflor library endpoint of ``self.table`` as the GM uses it."""

    def browse(self, path="", q="", table=None):
        response = self.client.get(
            reverse(
                "table:library",
                kwargs={"pk": (table or self.table).pk, "provider": "adventure"},
            ),
            {"path": path, "q": q},
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["entries"]

    def post(self, action, body, table=None):
        return self.client.post(
            reverse(
                "table:library_action",
                kwargs={
                    "pk": (table or self.table).pk,
                    "provider": "adventure",
                    "action": action,
                },
            ),
            json.dumps(body),
            content_type="application/json",
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def add(self, entry, path="", **body):
        return self.post("add", {"entry": entry, "x": 0, "y": 0, "path": path, **body})

    def added(self, entry, path="", **body):
        response = self.add(entry, path, **body)
        self.assertEqual(response.status_code, 201, response.content)
        return [
            TableObject.objects.get(pk=shape["id"])
            for shape in response.json()["objects"]
        ]

    def tavern_path(self):
        return f"scene:{self.tavern_element.pk}"


class AdventureLibraryTests(LibraryClient, TestCase):
    def setUp(self):
        create_plot_world(self)
        self.client.force_login(self.gm)

    def test_campaign_without_plot_lists_none(self):
        # The plot as folders: the chapter, then the tavern scene inside it.
        self.assertEqual(
            self.browse(),
            [
                {
                    "id": f"scene:{self.chapter.pk}",
                    "name": "Chapter 1",
                    "kind": "folder",
                    "icon": "folder",
                    "path": f"scene:{self.chapter.pk}",
                }
            ],
        )
        self.assertEqual(
            [entry["name"] for entry in self.browse(f"scene:{self.chapter.pk}")],
            ["At the tavern"],
        )
        tavern = self.browse(self.tavern_path())
        h = self.tavern_element.pk
        self.assertEqual(
            [
                (
                    entry["id"],
                    entry["name"],
                    entry["kind"],
                    entry["label"],
                    entry["icon"],
                )
                for entry in tavern
            ],
            [
                (f"gm_notes:{h}", "At the tavern", "gm_notes", "GM notes", "text"),
                (
                    f"player_summary:{h}",
                    "At the tavern",
                    "player_summary",
                    "Player summary",
                    "note",
                ),
                (
                    f"location:{h}:{self.tavern.pk}",
                    "Tavern",
                    "location",
                    "Location",
                    "location",
                ),
                (
                    f"location_text:{h}:{self.tavern.pk}",
                    "Tavern",
                    "location_text",
                    "Location text",
                    "note",
                ),
                (
                    f"location_text:{h}:{self.cellar.pk}",
                    "Cellar",
                    "location_text",
                    "Location text",
                    "note",
                ),
                (
                    f"handout:{h}:{self.letter.pk}",
                    "Letter",
                    "handout",
                    "Handout",
                    "handout",
                ),
                (
                    f"handout_text:{h}:{self.letter.pk}",
                    "Letter",
                    "handout_text",
                    "Handout text",
                    "note",
                ),
                (f"handout:{h}:{self.map.pk}", "Map", "handout", "Handout", "handout"),
                (f"foe:{h}:{self.wolf.pk}", "Wolf", "foe", "Foe", "foe"),
            ],
        )
        self.assertTrue(
            all(entry["icon"] in LIBRARY_ICONS for entry in [*tavern, *self.browse()])
        )
        self.assertTrue(tavern[2]["image_url"])
        self.assertEqual(tavern[-1]["count"], 3)
        self.assertNotIn("count", tavern[0])
        # An unknown folder lists nothing.
        for path in ("scene:9999", "scene:x", "other"):
            with self.subTest(path=path):
                self.assertEqual(self.browse(path), [])

        self.plot.delete()
        self.assertEqual(self.browse(), [])
        self.assertEqual(self.add(f"gm_notes:{h}").status_code, 404)

    def test_what_no_scene_links_is_in_its_own_folder(self):
        Location.objects.create(plot=self.plot, name="Harbour", description="Wet")
        Handout.objects.create(plot=self.plot, name="Blank", description="")
        boar = Foe.objects.create(name_de="Keiler", name_en="Boar", type=self.foe_type)
        self.plot.foes.add(boar)
        top = self.browse()
        self.assertEqual(
            [entry["name"] for entry in top], ["Chapter 1", "Not in any scene"]
        )
        unassigned = self.browse(top[1]["path"])
        self.assertEqual(
            [(entry["name"], entry["label"]) for entry in unassigned],
            [("Harbour", "Location text"), ("Boar", "Foe")],
        )
        self.assertEqual(unassigned[1]["count"], 1)
        [note] = self.added(unassigned[0]["id"], top[1]["path"])
        self.assertEqual((note.name, note.data["text"]), ("Harbour", "Wet"))

    def test_a_search_lists_the_matches_below_the_folder(self):
        found = self.browse(q="TAV")
        self.assertEqual(
            [(entry["name"], entry["label"]) for entry in found],
            [
                ("At the tavern", "GM notes"),
                ("At the tavern", "Player summary"),
                ("Tavern", "Location"),
                ("Tavern", "Location text"),
            ],
        )
        self.assertEqual(
            self.browse(f"scene:{self.chapter.pk}", q="wolf")[0]["count"], 3
        )
        self.assertEqual(self.browse(q="nothing like this"), [])
        # Added as listed: the search names it.
        [gminfo] = self.added(found[0]["id"], q="TAV")
        self.assertEqual(gminfo.kind, api.KIND_GMINFO)

    def test_a_scenes_locations_and_handouts_come_in_the_order_they_were_linked(
        self,
    ):
        # Linked again, the tavern and the letter come last.
        for relation, item in (("locations", self.tavern), ("handouts", self.letter)):
            getattr(self.tavern_element, relation).remove(item)
            getattr(self.tavern_element, relation).add(item)
        names = [
            entry["name"]
            for entry in self.browse(self.tavern_path())
            if entry["label"]
            in ("Location", "Location text", "Handout", "Handout text")
        ]
        self.assertEqual(
            names, ["Cellar", "Tavern", "Tavern", "Map", "Letter", "Letter"]
        )

    def test_the_listing_costs_the_same_queries_for_few_and_many_scenes(self):
        def queries(path):
            self.browse(path)  # Thumbnails and sessions settle on the first.
            with CaptureQueriesContext(connection) as captured:
                self.browse(path)
            return len(captured)

        few = queries(f"scene:{self.chapter.pk}"), queries("")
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
                    Foe.objects.create(
                        name_de=f"Foe {number}{kind}", type=self.foe_type
                    )
                )
        many = queries(f"scene:{self.chapter.pk}"), queries("")
        self.assertEqual(many, few)
        self.assertEqual(len(self.browse(f"scene:{self.chapter.pk}")), 7)
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(len(self.browse(q="place")), 18)
        self.assertEqual(len(captured), few[1])

    def test_long_texts_get_taller_notes_up_to_a_limit(self):
        path = self.tavern_path()
        h = self.tavern_element.pk
        for entry, name, text in (
            (f"location_text:{h}:{self.cellar.pk}", "Cellar", "Dark"),
            (f"handout_text:{h}:{self.letter.pk}", "Letter", "Sealed"),
            (f"player_summary:{h}", "At the tavern", "You enter a smoky tavern."),
        ):
            with self.subTest(entry=entry):
                [note] = self.added(entry, path)
                self.assertEqual(
                    (note.kind, note.name, note.data, note.hidden),
                    (api.KIND_NOTE, name, {"text": text}, False),
                )
                self.assertEqual(
                    (note.width, note.height),
                    (adventure.NOTE_WIDTH, adventure.NOTE_HEIGHTS[0]),
                )
        # The GM's "add hidden" hides texts and pictures; GM notes are GM info, hidden.
        [hidden] = self.added(f"location_text:{h}:{self.cellar.pk}", path, hidden=True)
        self.assertTrue(hidden.hidden)
        [gminfo] = self.added(f"gm_notes:{h}", path)
        self.assertEqual(
            (gminfo.kind, gminfo.name, gminfo.hidden, gminfo.data["text"]),
            (api.KIND_GMINFO, "At the tavern", True, "The innkeeper lies."),
        )
        # GM info and notes keep their wiki links, which the table shows as links
        # (``PhaseSixHost.note_text``), and leave out gallery images.
        self.tavern_element.gm_notes = "Ask [[henny|Henny]] about [[cellar]].{{map|x}}"
        self.tavern_element.save()
        self.cellar.description = "Below [[the-tavern|the tavern]]"
        self.cellar.save()
        [gminfo] = self.added(f"gm_notes:{h}", path)
        self.assertEqual(gminfo.data["text"], "Ask [[henny|Henny]] about [[cellar]].")
        [note] = self.added(f"location_text:{h}:{self.cellar.pk}", path)
        self.assertEqual(note.data["text"], "Below [[the-tavern|the tavern]]")
        self.tavern_element.player_summary = "word " * 400
        self.tavern_element.save()
        [tall] = self.added(f"player_summary:{h}", path)
        self.assertEqual(tall.height, adventure.NOTE_HEIGHTS[1])
        self.assertEqual(tall.data["text"], ("word " * 400).strip())
        self.tavern_element.player_summary = "x" * 100_000
        self.tavern_element.save()
        [huge] = self.added(f"player_summary:{h}", path)
        self.assertEqual(len(huge.data["text"]), adventure.MAX_TEXT)

    def test_missing_or_foreign_things_are_not_found(self):
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        foreign = PlotElement.objects.create(
            plot=make_plot(self, other),
            name="Elsewhere",
            gm_notes="Secret",
            player_summary="Far away",
        )
        far = Location.objects.create(
            plot=foreign.plot, name="Far", description="Distant", image=picture("far")
        )
        foreign.locations.add(far)
        library = adventure.AdventureLibrary()
        h, c = self.tavern_element.pk, self.chapter.pk
        for entry in (
            f"location:{foreign.pk}:{far.pk}",
            f"location:{h}:{far.pk}",
            f"location_text:0:{far.pk}",
            f"gm_notes:{foreign.pk}",
            f"player_summary:{foreign.pk}",
            f"location:{c}:{self.tavern.pk}",
            f"handout:{c}:{self.letter.pk}",
            f"location:x:{self.tavern.pk}",
            f"location:{h}:9999",
            f"location:{h}",
            f"location:{h}:{self.tavern.pk}:1",
            f"scene:{h}",
            f"npc:{h}:1",
            f"foe:{c}:{self.wolf.pk}",
            f"foe:0:{self.wolf.pk}",
            "",
            # A picture or text that isn't there.
            f"location:{h}:{self.cellar.pk}",
            f"handout_text:{h}:{self.map.pk}",
            f"handout:{h}:{self.rumour.pk}",
            f"handout_text:{h}:{self.rumour.pk}",
            f"gm_notes:{c}",
            f"player_summary:{c}",
            "gm_notes:0",
        ):
            with self.subTest(entry=entry):
                with self.assertRaises(LookupError):
                    library.add(self.table, None, entry, {"x": 0, "y": 0})
        # The endpoint: an entry the browse doesn't list is unknown.
        response = self.add(f"location:{foreign.pk}:{far.pk}")
        self.assertEqual(
            (response.status_code, response.json()["code"]), (404, "object.unknown")
        )
        response = self.add(f"location:{h}:{self.tavern.pk}", f"scene:{c}")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(TableObject.objects.exists())

    def test_only_the_gm_uses_the_library(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                response = self.client.get(
                    reverse(
                        "table:library",
                        kwargs={"pk": self.table.pk, "provider": "adventure"},
                    )
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    self.add(f"gm_notes:{self.tavern_element.pk}").status_code, 403
                )
        self.assertFalse(TableObject.objects.exists())

    def test_pictures_are_copied_and_an_unreadable_one_is_refused(self):
        path = self.tavern_path()
        h = self.tavern_element.pk
        [obj] = self.added(f"location:{h}:{self.tavern.pk}", path)
        self.assertEqual((obj.kind, obj.name), (api.KIND_IMAGE, "Tavern"))
        self.assertEqual((obj.width, obj.height), (400, 200))
        self.assertNotEqual(obj.file.name, self.tavern.image.name)
        # A handout picture is sized like an upload.
        [obj] = self.added(f"handout:{h}:{self.letter.pk}", path)
        self.assertEqual((obj.width, obj.height), (api.MAX_IMAGE_SIDE, 256))
        self.tavern.image.storage.delete(self.tavern.image.name)
        response = self.add(f"location:{h}:{self.tavern.pk}", path)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(TableObject.objects.count(), 2)

    def test_a_master_plot_is_its_own_library(self):
        element = PlotElement.objects.create(
            plot=self.master, name="Gate", player_summary="Closed"
        )
        self.client.force_login(self.staff)
        entries = self.browse(f"scene:{element.pk}", table=self.master_table)
        self.assertEqual([entry["label"] for entry in entries], ["Player summary"])
        # The campaign's plot isn't the master table's.
        self.assertEqual(self.browse(self.tavern_path(), table=self.master_table), [])


class SceneFoeTests(LibraryClient, TestCase):
    def setUp(self):
        create_plot_world(self)
        self.client.force_login(self.gm)
        self.entry = f"foe:{self.tavern_element.pk}:{self.wolf.pk}"

    def test_add_gives_one_token_of_the_foe(self):
        specs = adventure.AdventureLibrary().add(self.table, None, self.entry, {})
        self.assertEqual(
            specs,
            [
                {
                    "kind": api.KIND_TOKEN,
                    "source": bridge.source_ref("foe", self.wolf.pk).as_dict(),
                }
            ],
        )

    @with_foe_tokens
    def test_gm_places_a_scene_foe_as_its_count_of_tokens(self):
        tokens = self.added(self.entry, self.tavern_path())
        self.assertEqual(
            [token.name for token in tokens], ["Wolf 1", "Wolf 2", "Wolf 3"]
        )
        self.assertTrue(all(token.kind == api.KIND_TOKEN for token in tokens))
        # The GM's own count, numbered on from the wolves on the table.
        more = self.added(self.entry, self.tavern_path(), count=2)
        self.assertEqual([token.name for token in more], ["Wolf 4", "Wolf 5"])
        response = self.add(self.entry, self.tavern_path(), count=100)
        self.assertEqual(response.status_code, 400)

    @with_foe_tokens
    def test_only_the_gm_places_foes_of_the_tables_plot(self):
        other = make_table(self.master, "Hall")
        self.client.force_login(self.staff)
        response = self.add(self.entry, self.tavern_path(), table=None)
        self.assertEqual(response.status_code, 403)
        response = self.post(
            "add",
            {"entry": self.entry, "x": 0, "y": 0, "path": self.tavern_path()},
            table=other,
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(TableObject.objects.exists())


def kept_world(test):
    create_plot_world(test)
    test.image = api.create_file_object(
        test.table,
        test.gm,
        ContentFile(image_bytes((40, 20))),
        "image/png",
        0,
        0,
        name="Ruined gate",
    )


class KeepAsTests(LibraryClient, TestCase):
    def setUp(self):
        kept_world(self)
        self.client.force_login(self.gm)

    def keep(self, obj, kind="handout", name=""):
        return self.post("keep", {"object": str(obj.pk), "kind": kind, "name": name})

    def test_an_image_becomes_a_handout_or_location_of_the_tables_plot(self):
        response = self.keep(self.image, "location", "The gate")
        self.assertEqual(response.status_code, 200, response.content)
        location = Location.objects.get(name="The gate")
        self.assertEqual(location.plot, self.plot)
        self.assertEqual(location.description, "")
        self.assertFalse(location.plotelement_set.exists())
        self.assertNotEqual(location.image.name, self.image.file.name)
        self.assertNotIn(self.image.pk.hex, location.image.name)
        self.assertEqual(
            response.json()["kept"],
            {
                "kind": "location",
                "id": location.pk,
                "name": "The gate",
                "url": self.plot.get_editor_url(),
            },
        )
        self.assertEqual(bridge.plot_item_of(self.image), location)
        # The GM sees what it was kept as, players don't.
        self.assertEqual(
            adventure.extend_object(self.image, True)["plot_item"]["id"], location.pk
        )
        self.assertEqual(adventure.extend_object(self.image, False), {})
        self.assertEqual(
            response.json()["object"]["meta"]["phasesix"]["plot_item"]["id"],
            location.pk,
        )
        # Without a name, the object's own.
        other = api.create_file_object(
            self.table,
            self.gm,
            ContentFile(image_bytes()),
            "image/png",
            0,
            0,
            name="Banner",
        )
        self.assertEqual(self.keep(other, "handout").json()["kept"]["name"], "Banner")

    def test_the_gms_page_names_what_was_kept_after_a_reload(self):
        library = adventure.AdventureLibrary()
        self.keep(self.image, "handout", "Gate")
        cliff = api.create_file_object(
            self.table, self.gm, ContentFile(image_bytes()), "image/png", 0, 0
        )
        self.keep(cliff, "location", "Cliff")
        # A kept picture of another table of the campaign, and an object kept as nothing.
        other_table = make_table(self.campaign, "Cellar")
        elsewhere = api.create_file_object(
            other_table, self.gm, ContentFile(image_bytes()), "image/png", 0, 0
        )
        library.keep_as(other_table, self.gm, elsewhere, "handout", "Cellar door")
        note = api.create_object(self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0})
        ids = [str(obj.pk) for obj in (self.image, cliff, elsewhere, note)]
        editor = self.plot.get_editor_url()
        with self.assertNumQueries(1):
            kept = library.kept(self.table, ids)
        self.assertEqual(
            kept,
            {
                str(self.image.pk): {
                    "kind": "handout",
                    "id": Handout.objects.get(name="Gate").pk,
                    "name": "Gate",
                    "url": editor,
                },
                str(cliff.pk): {
                    "kind": "location",
                    "id": Location.objects.get(name="Cliff").pk,
                    "name": "Cliff",
                    "url": editor,
                },
            },
        )
        # Only the ids asked for.
        self.assertEqual(
            list(library.kept(self.table, [str(cliff.pk)])), [str(cliff.pk)]
        )
        # The GM's page config carries it.
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        (entry,) = [
            provider
            for provider in config["host"]["library"]["providers"]
            if provider["id"] == library.id
        ]
        self.assertEqual(
            {key: value["name"] for key, value in entry["kept"].items()},
            {str(self.image.pk): "Gate", str(cliff.pk): "Cliff"},
        )

    def test_a_campaign_without_plot_gets_one(self):
        self.plot.delete()
        response = self.keep(self.image, "handout", "Gate")
        self.assertEqual(response.status_code, 200, response.content)
        handout = Handout.objects.get(name="Gate")
        self.assertEqual(handout.plot.campaign, self.campaign)

    def test_what_cannot_become_a_handout_is_refused_and_leaves_nothing(self):
        note = api.create_object(self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0})
        for obj, kind, name, status in (
            (note, "handout", "Note", 400),
            (self.image, "scene", "Gate", 400),
        ):
            with self.subTest(kind=kind, obj=obj.kind):
                response = self.keep(obj, kind, name)
                self.assertEqual(response.status_code, status, response.content)
                self.assertIn("error", response.json())
        # The endpoint cuts a name at 120 characters; the library refuses longer ones.
        with self.assertRaises(api.KeepRefused):
            adventure.AdventureLibrary().keep_as(
                self.table, self.gm, self.image, "handout", "x" * 121
            )
        unnamed = api.create_file_object(
            self.table, self.gm, ContentFile(image_bytes()), "image/png", 0, 0, name=" "
        )
        self.assertEqual(self.keep(unnamed, "handout", "").status_code, 400)
        self.image.file.storage.delete(self.image.file.name)
        self.assertEqual(self.keep(self.image, "handout", "Gate").status_code, 400)
        self.assertFalse(Handout.objects.filter(name="Gate").exists())
        self.assertFalse(Location.objects.filter(plot=self.plot, name="Gate").exists())
        self.assertFalse(ObjectLink.objects.exists())

    def test_a_late_failure_removes_the_copied_picture(self):
        before = stored_files()
        with (
            mock.patch.object(bridge, "link_plot_item", side_effect=RuntimeError("db")),
            self.assertRaises(RuntimeError),
        ):
            adventure.AdventureLibrary().keep_as(
                self.table, self.gm, self.image, "handout", "Gate"
            )
        self.assertEqual(stored_files(), before)
        self.assertFalse(Handout.objects.filter(name="Gate").exists())

    def test_an_object_kept_before_answers_with_the_first_one(self):
        self.assertEqual(self.keep(self.image, "handout", "Gate").status_code, 200)
        response = self.keep(self.image, "location", "Gate again")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "keep.already")
        self.assertEqual(response.json()["kept"]["name"], "Gate")
        self.assertEqual(Handout.objects.filter(name="Gate").count(), 1)
        self.assertFalse(Location.objects.filter(name="Gate again").exists())

    def test_both_sides_are_deleted_on_their_own(self):
        self.keep(self.image, "handout", "Gate")
        handout = Handout.objects.get(name="Gate")
        with (
            mock.patch.object(api, "object_changed") as changed,
            self.captureOnCommitCallbacks(execute=True),
        ):
            handout.name = "Old gate"
            handout.save()
        changed.assert_called_once()
        self.assertEqual(changed.call_args.args[0].pk, self.image.pk)
        with (
            mock.patch.object(api, "object_changed") as changed,
            self.captureOnCommitCallbacks(execute=True),
        ):
            handout.delete()
        changed.assert_called_once()
        self.assertTrue(TableObject.objects.filter(pk=self.image.pk).exists())
        self.assertEqual(adventure.extend_object(self.image, True), {})

        self.keep(self.image, "location", "Gate")
        location = Location.objects.get(name="Gate")
        api.delete_object(self.table, self.image)
        location.refresh_from_db()
        self.assertTrue(location.image)
        self.assertFalse(ObjectLink.objects.exists())

    def test_deleting_the_campaign_with_a_kept_picture_removes_it(self):
        # The plot's deletion queues an update of the kept picture, and the same
        # transaction deletes its table: the update finds nothing left to send.
        self.assertEqual(self.keep(self.image, "handout", "Gate").status_code, 200)
        storage, name = self.image.file.storage, self.image.file.name
        self.assertTrue(storage.exists(name))
        with self.captureOnCommitCallbacks(execute=True):
            delete_campaign(self.campaign)
        self.assertFalse(TableObject.objects.filter(pk=self.image.pk).exists())
        self.assertFalse(Handout.objects.filter(name="Gate").exists())
        self.assertFalse(storage.exists(name))

    def test_an_upload_keeps_its_image_as_a_handout_or_location(self):
        response = self.client.post(
            reverse("table:upload", kwargs={"pk": self.table.pk}),
            {
                "file": picture("cliff", (30, 30)),
                "x": 0,
                "y": 0,
                "name": "Cliff",
                "keep_library": "adventure",
                "keep_as": "location",
            },
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertEqual(response.status_code, 201, response.content)
        location = Location.objects.get(name="Cliff")
        self.assertEqual(response.json()["kept"]["id"], location.pk)
        self.assertEqual(
            bridge.plot_item_of(TableObject.objects.get(pk=response.json()["id"])),
            location,
        )

    def test_a_hidden_new_version_is_not_kept_under_a_name_players_know(self):
        """Players saw the image, so they know its id and address. The GM hides it,
        replaces its file and keeps the new version: neither leads to the kept file."""
        known = (self.image.pk.hex, os.path.basename(self.image.file.name))
        api.update_object(self.table, self.image.pk, {"hidden": True})
        response = self.client.post(
            reverse(
                "table:object_file",
                kwargs={"pk": self.table.pk, "object_id": self.image.pk},
            ),
            {"file": picture("secret", (30, 30))},
        )
        self.assertEqual(response.status_code, 200, response.content)
        for kind, model in (("handout", Handout), ("location", Location)):
            with self.subTest(kind):
                ObjectLink.objects.all().delete()
                self.assertEqual(self.keep(self.image, kind, kind).status_code, 200)
                image = model.objects.get(plot=self.plot, name=kind).image
                folder, name = os.path.split(image.name)
                self.assertTrue(image.storage.exists(image.name))
                for stem in known:
                    stem = os.path.splitext(stem)[0]
                    self.assertNotIn(stem, name)
                    self.assertFalse(image.storage.exists(f"{folder}/{stem}.png"))

    def test_a_picture_with_chunks_of_its_own_stays_as_it_is(self):
        """A Kanuba map has its tiles in RIFF chunks behind the picture of a WebP file.
        The upload, the kept location, a copy of the plot and the way back to the table
        store it byte for byte."""
        picture = image_bytes((40, 30), "WEBP", mode="RGBA", lossless=True)
        own = b"".join(
            name + len(data).to_bytes(4, "little") + data
            for name, data in ((b"KNBI", b"list"), (b"KNBD", bytes(range(256)) * 40))
        )
        size = len(picture) - 8 + len(own)
        content = b"RIFF" + size.to_bytes(4, "little") + picture[8:] + own
        response = self.client.post(
            reverse("table:upload", kwargs={"pk": self.table.pk}),
            {
                "file": SimpleUploadedFile("map.webp", content, "image/webp"),
                "name": "Map",
                "keep_library": "adventure",
                "keep_as": "location",
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        location = Location.objects.get(plot=self.plot, name="Map")
        scene = adventure.UNASSIGNED
        [added] = self.added(f"location:{scene}:{location.pk}", f"scene:{scene}")
        files = {
            "upload": TableObject.objects.get(pk=response.json()["id"]).file,
            "kept": location.image,
            "plot copy": self.plot.clone(None).locations.get(name="Map").image,
            "added again": added.file,
        }
        for name, file in files.items():
            with self.subTest(name), file.open("rb") as stored:
                self.assertEqual(stored.read(), content)
        self.assertEqual(len({file.name for file in files.values()}), len(files))

    def test_the_library_offers_handouts_and_locations_of_pictures(self):
        library = adventure.AdventureLibrary()
        self.assertEqual(
            [(kind["kind"], kind["objects"]) for kind in library.keep_kinds],
            [
                ("handout", [api.KIND_IMAGE, api.KIND_MAP]),
                ("location", [api.KIND_IMAGE, api.KIND_MAP]),
            ],
        )
        self.assertIsNone(library.keep_as(self.table, self.gm, self.image, "npc", "x"))


class KeepRaceTests(TransactionTestCase):
    """Two keeps of one picture at the same moment (a double click) keep it once."""

    def setUp(self):
        kept_world(self)

    def test_a_second_keep_finds_the_first_one(self):
        library = adventure.AdventureLibrary()
        results = []
        barrier = threading.Barrier(2)

        def keep(name):
            try:
                barrier.wait()
                obj = TableObject.objects.get(pk=self.image.pk)
                results.append(
                    library.keep_as(self.table, self.gm, obj, "handout", name)
                )
            except api.AlreadyKept as error:
                results.append(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=keep, args=(name,)) for name in "AB"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        kept = [result for result in results if isinstance(result, dict)]
        refused = [result for result in results if isinstance(result, api.AlreadyKept)]
        self.assertEqual((len(kept), len(refused)), (1, 1))
        self.assertEqual(refused[0].kept, kept[0])
        self.assertEqual(Handout.objects.filter(name__in="AB").count(), 1)
        self.assertEqual(ObjectLink.objects.count(), 1)


class HostLibraryTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_campaign_and_master_tables_offer_the_adventure_and_world(self):
        host = PhaseSixHost()
        for table in (self.table, self.master_table):
            with self.subTest(table=table.name):
                self.assertEqual(
                    [library.id for library in host.library_providers(table)],
                    ["adventure", "world"],
                )
