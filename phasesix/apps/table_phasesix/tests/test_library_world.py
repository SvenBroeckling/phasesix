"""The world library (``providers.world``): pages of the table's world wiki on the table."""

import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from taflor_server import api, shaping

from apps.rules.models import Extension
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.providers import world as world_library
from apps.table_phasesix.tests.utils import (
    TableObject,
    create_table_world,
    image_bytes,
    make_table,
)
from apps.worlds.models import WikiPage, World


def wiki_page(world, name, text="", image=None, **fields):
    page = WikiPage(world=world, name_en=name, name_de=name, text_en=text, **fields)
    if image:
        page.image = SimpleUploadedFile("page.png", image_bytes(image), "image/png")
    page.save()
    return page


class WorldLibraryTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.world = World.objects.create(
            name_en="Tirakan",
            slug="tirakan",
            extension=self.campaign.world_extension,
            visibility=World.Visibility.PUBLIC,
        )
        self.city = wiki_page(
            self.world, "Harbour city", "A city by the sea.", image=(800, 400)
        )
        self.market = wiki_page(
            self.world,
            "Market",
            "Next to [[harbour-city]] and [[x|the gate]].",
            parent=self.city,
        )
        self.portrait = wiki_page(self.world, "Old portrait", image=(10, 10))
        wiki_page(self.world, "Empty page")
        self.hidden = wiki_page(self.world, "Hidden market", "Secret", is_active=False)
        other = World.objects.create(
            name_en="Other",
            slug="other",
            extension=Extension.objects.create(
                name_de="Other world", identifier="other", type="w"
            ),
        )
        self.foreign = wiki_page(other, "Foreign market", "Far away", image=(10, 10))
        self.client.force_login(self.gm)

    def browse(self, q=""):
        response = self.client.get(
            reverse("table:library", kwargs={"pk": self.table.pk, "provider": "world"}),
            {"q": q},
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["entries"]

    def add(self, entry, q="", **body):
        return self.client.post(
            reverse(
                "table:library_action",
                kwargs={"pk": self.table.pk, "provider": "world", "action": "add"},
            ),
            json.dumps({"entry": entry, "x": 0, "y": 0, "q": q, **body}),
            content_type="application/json",
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def added(self, entry, q="", **body):
        response = self.add(entry, q, **body)
        self.assertEqual(response.status_code, 201, response.content)
        [shape] = response.json()["objects"]
        return TableObject.objects.get(pk=shape["id"])

    def test_gm_lists_the_world_pages_that_offer_something(self):
        entries = self.browse()
        self.assertEqual(
            [
                (
                    entry["id"],
                    entry["name"],
                    entry["kind"],
                    entry["label"],
                    entry["icon"],
                )
                for entry in entries
            ],
            [
                (
                    f"page:{self.city.pk}",
                    "Harbour city",
                    "wiki_image",
                    "Wiki image",
                    "image",
                ),
                (
                    f"page_text:{self.city.pk}",
                    "Harbour city",
                    "wiki_text",
                    "Wiki text",
                    "note",
                ),
                (
                    f"page_text:{self.market.pk}",
                    "Market",
                    "wiki_text",
                    "Wiki text",
                    "note",
                ),
                (
                    f"page:{self.portrait.pk}",
                    "Old portrait",
                    "wiki_image",
                    "Wiki image",
                    "image",
                ),
            ],
        )
        self.assertTrue(entries[0]["image_url"])
        # The search matches names case-insensitively, in any language.
        self.assertEqual([entry["name"] for entry in self.browse("MARK")], ["Market"])
        self.market.name_de = "Markt"
        self.market.save()
        self.assertEqual(len(self.browse("markt")), 1)
        self.assertEqual(self.browse("nothing like it"), [])
        # Pages have no folders.
        library = world_library.WorldLibrary()
        self.assertEqual(library.browse(self.table, self.gm, "", "page:1"), [])

    def test_results_are_capped(self):
        for number in range(world_library.MAX_PAGES + 1):
            wiki_page(self.world, f"Street {number:02}", "Cobbles")
        self.assertEqual(len(self.browse("Street")), world_library.MAX_PAGES)

    def test_campaign_without_world_lists_none(self):
        self.world.is_active = False
        self.world.save()
        self.assertEqual(self.browse(), [])
        with self.assertRaises(LookupError):
            world_library.WorldLibrary().add(
                self.table, None, f"page_text:{self.city.pk}", {}
            )

    def test_a_world_the_gm_may_not_read_lists_and_adds_nothing(self):
        self.world.visibility = World.Visibility.PRIVATE
        self.world.save()
        self.assertEqual(self.browse(), [])
        self.assertEqual(self.add(f"page_text:{self.city.pk}").status_code, 404)
        library = world_library.WorldLibrary()
        with self.assertRaises(LookupError):
            library.add(self.table, self.gm, f"page_text:{self.city.pk}", {})
        # The MCP sizes an entry without a user; the creating call has one.
        self.assertTrue(library.add(self.table, None, f"page_text:{self.city.pk}", {}))
        # Its author reads it again.
        self.world.created_by = self.gm
        self.world.save()
        self.assertEqual(len(self.browse()), 4)
        self.assertFalse(TableObject.objects.exists())

    def test_page_text_becomes_a_visible_note_with_its_wiki_links(self):
        self.market.text_en += " {{gallery-image|left}}"
        self.market.save()
        note = self.added(f"page_text:{self.market.pk}")
        self.assertEqual(
            (note.kind, note.name, note.hidden), (api.KIND_NOTE, "Market", False)
        )
        self.assertEqual(
            note.data, {"text": "Next to [[harbour-city]] and [[x|the gate]]."}
        )

    def test_note_texts_link_the_wiki_pages_of_the_tables_world(self):
        """``note_text`` (Taflor 1.1.0): wiki links in a stored note link the pages of the
        table's world when shown; a page the world has no active one of, and every page
        of a table without a world, shows its label."""
        self.city.slug = "harbour-city"
        self.city.short_name_de = self.city.short_name_en = "the *harbour*"
        self.city.save()
        text = (
            "Ask [[harbour-city]] and [[market|the stalls]] about [[nowhere|Nowhere]], "
            "[[hidden-market|it]] and [[foreign-market]].{{gallery-image|left}}"
        )
        self.hidden.slug, self.foreign.slug = "hidden-market", "foreign-market"
        for page in (self.hidden, self.foreign):
            page.save()
        self.market.slug = "market"
        self.market.save()
        host = PhaseSixHost()
        linked = (
            rf"Ask [the \*harbour\*]({self.city.get_absolute_url()}) and "
            f"[the stalls]({self.market.get_absolute_url()}) about Nowhere, it and "
            "foreign-market."
        )
        # PhaseSix has no GM-only wiki pages: both roles get the same links.
        for for_gm in (True, False):
            with self.subTest(for_gm=for_gm):
                self.assertEqual(host.note_text(self.table, None, text, for_gm), linked)
        # Without a link, not even the world is looked up.
        with self.assertNumQueries(0):
            self.assertEqual(
                host.note_text(self.table, None, "No links.", False), "No links."
            )
            self.assertEqual(
                host.note_text(self.table, None, "A map.{{map|x}}", False), "A map."
            )
        self.world.is_active = False
        self.world.save()
        self.assertEqual(
            host.note_text(self.table, None, text, False),
            "Ask harbour-city and the stalls about Nowhere, it and foreign-market.",
        )

    def test_note_texts_link_only_worlds_everyone_at_the_table_may_open(self):
        """Taflor caches a note's text per role, not per user: the links lead to the
        campaign's own world, which its viewers see, or to a world anyone sees. A
        private world from a world extension (a master plot's, which others preview)
        gets labels."""
        from apps.campaigns.models import Campaign

        self.market.slug = "market"
        self.market.save()
        host = PhaseSixHost()
        text = "See [[market|the stalls]]."
        linked = f"See [the stalls]({self.market.get_absolute_url()})."
        labelled = "See the stalls."
        # Fresh tables, so no scope is remembered from an earlier case.
        cases = (
            ("public world, campaign", World.Visibility.PUBLIC, None, False, linked),
            ("public world, master", World.Visibility.PUBLIC, None, True, linked),
            (
                "private world, campaign",
                World.Visibility.PRIVATE,
                None,
                False,
                labelled,
            ),
            ("private world, master", World.Visibility.PRIVATE, None, True, labelled),
            ("campaign's own", World.Visibility.PRIVATE, "own", False, linked),
        )
        for label, visibility, own, master, expected in cases:
            with self.subTest(label):
                World.objects.filter(pk=self.world.pk).update(visibility=visibility)
                Campaign.objects.filter(pk=self.campaign.pk).update(
                    world=self.world if own else None
                )
                record = (
                    self.master if master else Campaign.objects.get(pk=self.campaign.pk)
                )
                table = make_table(record, label)
                self.assertEqual(host.note_text(table, None, text, False), expected)

    def test_a_shown_note_links_the_page_and_keeps_its_text(self):
        self.market.slug = "market"
        self.market.save()
        text = "See [[market|the stalls]]."
        note = api.create_object(
            self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0, "data": {"text": text}}
        )
        html = shaping.shape(note, for_gm=False)["html"]
        self.assertIn(f'href="{self.market.get_absolute_url()}"', html)
        self.assertIn('target="_blank"', html)
        note.refresh_from_db()
        self.assertEqual(note.data["text"], text)

    def test_hidden_adds_images_and_texts_hidden(self):
        image = self.added(f"page:{self.city.pk}")
        self.assertEqual((image.kind, image.name), (api.KIND_IMAGE, "Harbour city"))
        self.assertEqual((image.width, image.height), (800, 400))
        self.assertFalse(image.hidden)
        self.assertNotEqual(image.file.name, self.city.image.name)
        for entry in (f"page:{self.city.pk}", f"page_text:{self.city.pk}"):
            with self.subTest(entry=entry):
                self.assertTrue(self.added(entry, hidden=True).hidden)

    def test_missing_or_foreign_pages_are_not_found(self):
        library = world_library.WorldLibrary()
        for entry in (
            f"page_text:{self.foreign.pk}",
            f"page:{self.foreign.pk}",
            f"page_text:{self.hidden.pk}",
            f"page:{self.market.pk}",
            f"page_text:{self.portrait.pk}",
            "page_text:9999",
            "page_text:x",
            "page_text:",
            f"text:{self.city.pk}",
            "",
        ):
            with self.subTest(entry=entry):
                with self.assertRaises(LookupError):
                    library.add(self.table, None, entry, {"x": 0, "y": 0})
        self.assertEqual(self.add(f"page:{self.foreign.pk}").status_code, 404)
        self.assertFalse(TableObject.objects.exists())

    def test_a_master_plot_reads_the_world_of_its_extension(self):
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse(
                "table:library",
                kwargs={"pk": self.master_table.pk, "provider": "world"},
            ),
            HTTP_ACCEPT_LANGUAGE="en",
        )
        self.assertEqual(len(response.json()["entries"]), 4)
