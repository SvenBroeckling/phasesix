"""Wiki pages of the campaign world added to the table (``world_items``)."""

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.rules.models import Extension
from apps.table import world_items
from apps.table.models import TableObject
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    image_bytes,
)
from apps.worlds.models import WikiPage, World


def wiki_page(world, name, text="", image=None, **fields):
    page = WikiPage(world=world, name_en=name, name_de=name, text_en=text, **fields)
    if image:
        page.image = SimpleUploadedFile("page.png", image_bytes(image), "image/png")
    page.save()
    return page


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class WorldPickerTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.world = World.objects.create(
            name_en="Tirakan",
            slug="tirakan",
            extension=self.campaign.world_extension,
        )
        self.city = wiki_page(
            self.world, "Harbour city", "A city by the sea.", image=(800, 400)
        )
        self.market = wiki_page(
            self.world, "Market", "Next to [[harbour-city]] and [[x|the gate]]."
        )
        self.market.parent = self.city
        self.market.save()
        self.portrait = wiki_page(self.world, "Old portrait", image=(10, 10))
        wiki_page(self.world, "Empty page")
        wiki_page(self.world, "Hidden market", "Secret", is_active=False)
        other = World.objects.create(
            name_en="Other",
            slug="other",
            extension=Extension.objects.create(
                name_de="Other world", identifier="other", type="w"
            ),
        )
        self.foreign = wiki_page(other, "Foreign market", "Far away", image=(10, 10))
        self.list_url = reverse("table:world", kwargs={"pk": self.table.pk})
        self.add_url = reverse("table:world_add", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def listing(self, q=""):
        response = self.client.get(self.list_url, {"q": q}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def add(self, page, what, **data):
        page_id = page.pk if hasattr(page, "pk") else page
        return self.client.post(
            self.add_url,
            {"x": 0, "y": 0, "page": page_id, "what": what, **data},
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def added(self, page, what, **data):
        response = self.add(page, what, **data)
        self.assertEqual(response.status_code, 201, response.content)
        obj = TableObject.objects.get(pk=response.json()["id"])
        self.assertEqual(response.json(), obj.as_dict())
        return obj

    def test_gm_lists_the_world_pages_that_offer_something(self):
        listing = self.listing()

        self.assertEqual(listing["world"], {"name": "Tirakan"})
        self.assertFalse(listing["more"])
        self.assertEqual(
            [
                (p["name"], p["parent"], bool(p["image_url"]), p["has_text"])
                for p in listing["pages"]
            ],
            [
                ("Harbour city", None, True, True),
                ("Market", "Harbour city", False, True),
                ("Old portrait", None, True, False),
            ],
        )
        self.assertEqual(listing["pages"][0]["id"], self.city.pk)

    def test_search_matches_names_case_insensitively(self):
        names = [p["name"] for p in self.listing("MARK")["pages"]]

        self.assertEqual(names, ["Market"])
        self.assertEqual(self.listing("nothing like it")["pages"], [])

    def test_results_are_capped(self):
        for number in range(world_items.MAX_RESULTS + 1):
            wiki_page(self.world, f"Street {number:02}", "Cobbles")

        listing = self.listing("Street")

        self.assertEqual(len(listing["pages"]), world_items.MAX_RESULTS)
        self.assertTrue(listing["more"])

    def test_campaign_without_world_lists_none(self):
        self.world.is_active = False
        self.world.save()

        self.assertEqual(self.listing(), {"world": None, "pages": [], "more": False})
        self.assertEqual(self.add(self.city, "text").status_code, 404)

    def test_players_and_strangers_are_refused(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.list_url).status_code, 403)
                self.assertEqual(self.add(self.city, "image").status_code, 403)
        self.assertFalse(TableObject.objects.exists())

    def test_page_image_becomes_an_image_object(self):
        obj = self.added(self.city, "image", x=100, y=50)

        self.assertEqual((obj.kind, obj.name), ("image", "Harbour city"))
        self.assertEqual((obj.width, obj.height), (800, 400))
        self.assertEqual((obj.x, obj.y), (-300, -150))
        self.assertFalse(obj.hidden)
        self.assertTrue(obj.file.name.startswith(f"table/{self.table.pk}/"))
        with obj.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (800, 400))

    def test_page_text_becomes_a_visible_note_without_wiki_markup(self):
        self.city.slug = "harbour-city"
        self.city.short_name_en = "the harbour"
        self.city.save()
        self.market.text_en += " {{gallery-image|left}}"
        self.market.save()

        note = self.added(self.market, "text")

        self.assertEqual((note.kind, note.name, note.hidden), ("note", "Market", False))
        self.assertEqual(note.data, {"text": "Next to the harbour and the gate."})

    def test_hidden_adds_images_and_texts_hidden(self):
        for what in ("image", "text"):
            with self.subTest(what=what):
                self.assertTrue(self.added(self.city, what, hidden="1").hidden)
                self.assertFalse(self.added(self.city, what, hidden="0").hidden)

    def test_missing_or_foreign_pages_are_not_found(self):
        hidden = WikiPage.objects.get(name_en="Hidden market")
        for page, what in (
            (self.foreign, "text"),
            (self.foreign, "image"),
            (hidden, "text"),
            (self.market, "image"),
            (self.portrait, "text"),
            ("9999", "text"),
            ("x", "text"),
            ("", "text"),
        ):
            with self.subTest(page=page, what=what):
                self.assertEqual(self.add(page, what).status_code, 404)
        self.assertFalse(TableObject.objects.exists())

    def test_unknown_what_or_invalid_position_is_refused(self):
        for what, data in (("gm_notes", {}), ("text", {"x": "nan"})):
            with self.subTest(what=what):
                self.assertEqual(self.add(self.city, what, **data).status_code, 400)
        self.assertFalse(TableObject.objects.exists())

    def test_detail_config_names_the_endpoints(self):
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )

        config = response.context["config"]
        self.assertEqual(config["world_url"], self.list_url)
        self.assertEqual(config["world_add_url"], self.add_url)
