from reversion.models import Version

from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import KnowledgeTestCase, create_user
from apps.rules.models import Extension, Foe, FoeType
from apps.worlds.models import WikiPage, World


class WorldTestCase(KnowledgeTestCase):
    """``owner`` runs the world; ``self.user`` only reads it."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner = create_user("owner")
        cls.owner_token = AccessToken.issue(cls.owner)
        cls.world = World.objects.create(
            name_de="Welt",
            name_en="World",
            brand_name_de="Welt",
            slug="welt",
            created_by=cls.owner,
            description_1_de="Eine Welt.",
            description_1_en="A world.",
            extension=Extension.objects.create(
                name_de="Welt", identifier="welt", type="w"
            ),
        )
        cls.city = cls.page(
            "city",
            name_de="Hauptstadt",
            name_en="Capital",
            text_de="Die Stadt am [[river|Fluss]].",
            text_en="The city by the [[river|river]] and [[nowhere|nothing]].",
        )
        cls.river = cls.page("river", name_de="Fluss", parent=cls.city)
        cls.hidden = cls.page(
            "hidden", name_de="Geheim", text_de="Stadt", is_active=False
        )
        secret = World.objects.create(
            name_de="Geheimwelt",
            brand_name_de="Geheimwelt",
            slug="geheimwelt",
            created_by=cls.owner,
            is_active=False,
        )
        cls.page("secret-city", name_de="Stadt", world=secret)

    @classmethod
    def page(cls, slug, **kwargs):
        kwargs.setdefault("world", cls.world)
        return WikiPage.objects.create(slug=slug, created_by=cls.owner, **kwargs)


class WorldReadTest(WorldTestCase):
    def test_worlds_index_lists_only_active_worlds(self):
        text = self.call("read", path="/worlds/index.md", lang="en")

        self.assertIn("* [World](/worlds/welt.md)", text)
        self.assertNotIn("geheimwelt", text)
        self.assertIn(
            "geheimwelt", self.call("read", token=self.owner_token, path="/worlds/")
        )

    def test_world_concept_is_translated(self):
        english = self.call("read", path="/worlds/welt.md", lang="en")
        german = self.call("read", path="/worlds/welt", lang="de")

        self.assertIn('type: "world"', english)
        self.assertIn('slug: "welt"', english)
        self.assertIn('lang: "en"', english)
        self.assertIn("# World\n\nA world.", english)
        self.assertIn("(/worlds/welt/wiki/index.md)", english)
        self.assertIn("# Welt\n\nEine Welt.", german)

    def test_inactive_world_is_hidden_from_readers(self):
        self.call("read", path="/worlds/geheimwelt.md", expect_error=True)
        self.call(
            "read", path="/worlds/geheimwelt/wiki/secret-city.md", expect_error=True
        )

    def test_wiki_page_reads_in_both_languages(self):
        english = self.call("read", path="/worlds/welt/wiki/city.md", lang="en")
        german = self.call("read", path="/worlds/welt/wiki/city.md", lang="de")

        self.assertIn('type: "wiki-page"', english)
        self.assertIn("# Capital\n\nThe city by the [[river|river]]", english)
        self.assertIn("editable: false", english)
        self.assertIn("fields: {}", english)
        self.assertIn("# Hauptstadt\n\nDie Stadt am [[river|Fluss]].", german)

    def test_fallback_texts_are_marked_untranslated(self):
        river = self.call("read", path="/worlds/welt/wiki/river.md", lang="en")
        city = self.call("read", path="/worlds/welt/wiki/city.md", lang="en")
        german = self.call("read", path="/worlds/welt/wiki/river.md", lang="de")

        self.assertIn('untranslated: ["name"]', river)
        self.assertIn("# Fluss", river)
        self.assertNotIn("untranslated", city)
        self.assertNotIn("untranslated", german)

    def test_wiki_page_lists_world_parent_children_and_links(self):
        city = self.call("read", path="/worlds/welt/wiki/city.md", lang="en")
        river = self.call("read", path="/worlds/welt/wiki/river.md", lang="en")

        self.assertIn('world: "/worlds/welt.md"', city)
        self.assertIn('children: ["/worlds/welt/wiki/river.md"]', city)
        # Links to pages that do not exist are left out.
        self.assertIn('links: ["/worlds/welt/wiki/river.md"]', city)
        self.assertNotIn("parent:", city)
        self.assertIn('parent: "/worlds/welt/wiki/city.md"', river)

    def test_inactive_page_is_hidden_from_readers_only(self):
        self.call("read", path="/worlds/welt/wiki/hidden.md", expect_error=True)
        listing = self.call("read", path="/worlds/welt/wiki/index.md")
        self.assertIn("/worlds/welt/wiki/city.md", listing)
        self.assertNotIn("hidden", listing)

        text = self.call(
            "read", token=self.owner_token, path="/worlds/welt/wiki/hidden.md"
        )
        self.assertIn("editable: true", text)
        self.assertIn('"parent": "Path of the parent page', text)

    def test_world_index_lists_top_level_pages(self):
        text = self.call("read", path="/worlds/welt/index.md", lang="en")

        self.assertIn("* [Capital](/worlds/welt/wiki/city.md) - The city", text)
        self.assertNotIn("river.md", text)

    def test_foes_lists_the_worlds_non_homebrew_foes(self):
        foe_type = FoeType.objects.create(name_de="Bestie")
        wolf = Foe.objects.create(name_de="Wolf", slug="wolf", type=foe_type)
        wolf.extensions.add(self.world.extension)
        own = Foe.objects.create(
            name_de="Eigen", slug="eigen", type=foe_type, is_homebrew=True
        )
        own.extensions.add(self.world.extension)
        Foe.objects.create(name_de="Fremd", slug="fremd", type=foe_type)

        text = self.call("read", path="/worlds/welt/foes/index.md")

        self.assertIn("* [Wolf](/foes/wolf.md)", text)
        self.assertNotIn("eigen", text)
        self.assertNotIn("fremd", text)


class WikiWriteTest(WorldTestCase):
    def test_owner_updates_a_page_with_a_revision(self):
        path = self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/river.md",
            lang="en",
            fields={"name": "River", "text": "Flows to [[city|the capital]]."},
        )

        self.assertEqual(path, "Saved /worlds/welt/wiki/river.md")
        self.river.refresh_from_db()
        self.assertEqual(self.river.name_en, "River")
        self.assertEqual(self.river.name_de, "Fluss")
        self.assertEqual(self.river.text_en, "Flows to [[city|the capital]].")
        version = Version.objects.get_for_object(self.river).get()
        self.assertEqual(version.revision.user, self.owner)
        self.assertEqual(version.revision.comment, "Edited via LLM access")

    def test_reader_cannot_update_a_page(self):
        self.call(
            "write",
            path="/worlds/welt/wiki/river.md",
            fields={"text": "Mine"},
            expect_error=True,
        )
        self.river.refresh_from_db()
        self.assertIsNone(self.river.text_de)

    def test_unknown_field_is_rejected(self):
        text = self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/river.md",
            fields={"text": "x", "is_active": False},
            expect_error=True,
        )

        self.assertIn("unknown field 'is_active'", text)
        self.river.refresh_from_db()
        self.assertTrue(self.river.is_active)

    def test_parent_can_be_moved_and_cleared_but_not_looped(self):
        self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/city.md",
            fields={"parent": "/worlds/welt/wiki/river.md"},
            expect_error=True,
        )
        self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/river.md",
            fields={"parent": None},
        )
        self.river.refresh_from_db()
        self.assertIsNone(self.river.parent)
        self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/river.md",
            fields={"parent": "/worlds/geheimwelt/wiki/secret-city.md"},
            expect_error=True,
        )

    def test_owner_creates_an_english_page(self):
        path = self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/",
            lang="en",
            fields={"name": "Harbour", "text": "Ships.", "parent": "city"},
        )

        page = WikiPage.objects.get(world=self.world, name_en="Harbour")
        self.assertEqual(path, f"Saved /worlds/welt/wiki/{page.slug}.md")
        self.assertEqual(page.name_de, "Harbour")
        self.assertEqual(page.parent, self.city)
        self.assertEqual(page.created_by, self.owner)
        self.assertEqual(Version.objects.get_for_object(page).count(), 1)

    def test_create_needs_world_may_edit(self):
        self.call(
            "write",
            path="/worlds/welt/wiki/index.md",
            fields={"name": "Mine"},
            expect_error=True,
        )
        self.assertFalse(WikiPage.objects.filter(name_de="Mine").exists())

    def test_create_needs_a_name(self):
        self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/wiki/",
            fields={"text": "Nameless"},
            expect_error=True,
        )

    def test_pages_cannot_be_deleted(self):
        self.call(
            "delete",
            token=self.owner_token,
            path="/worlds/welt/wiki/river.md",
            expect_error=True,
        )
        self.assertTrue(WikiPage.objects.filter(pk=self.river.pk).exists())


class WikiSearchTest(WorldTestCase):
    def test_search_finds_readable_pages_in_the_language(self):
        german = self.call("search", query="stadt", lang="de")
        english = self.call("search", query="stadt", lang="en")

        self.assertIn("/worlds/welt/wiki/city.md", german)
        self.assertNotIn("hidden", german)
        self.assertNotIn("secret-city", german)
        self.assertNotIn("/worlds/welt/wiki/city.md", english)

    def test_search_includes_what_the_owner_may_read(self):
        text = self.call("search", token=self.owner_token, query="stadt", lang="de")

        self.assertIn("/worlds/welt/wiki/hidden.md", text)
        self.assertIn("/worlds/geheimwelt/wiki/secret-city.md", text)

    def test_search_is_limited_to_the_path(self):
        text = self.call(
            "search",
            token=self.owner_token,
            query="stadt",
            path="/worlds/geheimwelt/",
            lang="de",
        )

        self.assertIn("secret-city", text)
        self.assertNotIn("/worlds/welt/", text)
