"""Foes and entities whose text and image come from their wiki page
(``apps.worlds.shown``), and a foe's ``wiki_page``."""

from apps.characters.tests import make_character
from apps.knowledge.docs import image_url, read_frontmatter
from apps.knowledge.tests.test_foes import FoeEditTestCase
from apps.pantheon.models import Entity, EntityCategory
from apps.rules.models import Extension, Foe
from apps.worlds.models import World
from phasesix.test_utils import illustrated_wiki_page

OPENING = "The wiki opening about the beast."
LINKED = "The wiki opening about [[reitdrache|the beast]]."


class ShownInDocumentsTest(FoeEditTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.extension = Extension.objects.create(
            name_de="Drachenland", identifier="drachenland", type="w"
        )
        cls.world = World.objects.create(
            name_de="Drachenland",
            brand_name_de="Drachenland",
            slug="drachenland",
            extension=cls.extension,
            is_core=True,
        )
        cls.page = illustrated_wiki_page(cls.world, "reitdrache")
        cls.page_path = "/worlds/drachenland/wiki/reitdrache.md"
        cls.dragon = Foe.objects.create(
            name_de="Reitdrache", slug="reitdrache", type=cls.beast, wiki_page=cls.page
        )
        cls.god = Entity.objects.create(
            name_de="Drachengott",
            category=EntityCategory.objects.create(name_de="Götter"),
            wiki_page=cls.page,
        )
        for obj in (cls.dragon, cls.god):
            obj.extensions.add(cls.extension)
        cls.rider = make_character(cls.user, name="Reiterin", wiki_page=cls.page)
        cls.rider_path = f"/characters/{cls.rider.slug}.md"

    def make_private(self):
        World.objects.filter(pk=self.world.pk).update(
            is_core=False, visibility=World.Visibility.PRIVATE
        )

    def test_documents_show_and_mark_what_they_inherit(self):
        for path, field in (
            ("/foes/reitdrache.md", "short_description"),
            (f"/entities/{self.god.pk}.md", "description"),
            (self.rider_path, "description"),
        ):
            with self.subTest(path=path):
                text = self.call("read", path=path, lang="en")
                head = read_frontmatter(text)
                self.assertIn(LINKED, text)
                if path != self.rider_path:
                    self.assertEqual(head["description"], OPENING)
                self.assertEqual(head["image"], image_url(self.page.image))
                self.assertEqual(
                    head["inherited"], {field: self.page_path, "image": self.page_path}
                )
                if path != self.rider_path:
                    self.assertEqual(head["links"], [self.page_path])
        # Only its editors learn who a figure in disguise is.
        stranger = make_character(self.gm, name="Fremde", wiki_page=self.page)
        text = self.call("read", path=f"/characters/{stranger.slug}.md", lang="en")
        self.assertIn(LINKED, text)
        self.assertEqual(read_frontmatter(text)["inherited"], ["description", "image"])
        self.dragon.short_description_en = "Own."
        self.dragon.save()
        text = self.call("read", path="/foes/reitdrache.md", lang="en")
        self.assertEqual(read_frontmatter(text)["inherited"], {"image": self.page_path})
        own = self.call("read", path="/foes/wolf.md", lang="en")
        self.assertNotIn("inherited", read_frontmatter(own))

    def test_lists_and_the_search_show_the_opening_to_its_readers(self):
        for path in (
            "/worlds/drachenland/foes/index.md",
            "/extensions/drachenland/foes/index.md",
            "/extensions/drachenland/entities/index.md",
        ):
            with self.subTest(path=path):
                text = self.call("read", token=self.admin_token, path=path, lang="en")
                self.assertIn(OPENING, text)
        for query, expected in (("wiki opening", True), ("More.", False)):
            with self.subTest(query=query):
                hits = self.call("search", query=query, lang="en")
                self.assertEqual("/foes/reitdrache.md" in hits, expected)
                self.assertEqual(f"/entities/{self.god.pk}.md" in hits, expected)
                self.assertEqual(self.rider_path in hits, expected)
        self.make_private()
        text = self.call("read", path="/foes/reitdrache.md", lang="en")
        head = read_frontmatter(text)
        self.assertNotIn("wiki opening", text)
        for name in ("inherited", "image", "wiki_page"):
            self.assertNotIn(name, head)
        self.assertNotIn(
            "/foes/reitdrache.md", self.call("search", query="wiki opening", lang="en")
        )

    def test_a_superuser_links_a_canon_foe_to_one_page(self):
        path = "/foes/wolf.md"
        page = illustrated_wiki_page(self.world, "wolf-seite")
        page_path = "/worlds/drachenland/wiki/wolf-seite.md"

        def written(value):
            self.write(path, {"wiki_page": value}, token=self.admin_token)
            self.core.refresh_from_db()
            return self.core.wiki_page

        self.assertEqual(written(page_path), page)
        head = read_frontmatter(self.call("read", token=self.admin_token, path=path))
        self.assertEqual(head["wiki_page"], page_path)
        self.assertIn("wiki_page", head["fields"])
        self.assertIsNone(written(None))
        self.assertEqual(written("wolf-seite"), page)
        for value, message in (
            (self.page_path, "already belongs to /foes/reitdrache.md"),
            ("nowhere", "no wiki page"),
            (5, "expected a path"),
        ):
            with self.subTest(value=value):
                answer = self.write(
                    path,
                    {"wiki_page": value},
                    token=self.admin_token,
                    expect_error=True,
                )
                self.assertIn(message, answer)
        # Homebrew never links a page, not even by its author or a superuser.
        for token in (None, self.admin_token):
            answer = self.write(
                self.path, {"wiki_page": page_path}, token=token, expect_error=True
            )
            self.assertIn("only a superuser", answer)
