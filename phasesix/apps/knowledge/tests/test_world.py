import base64

from django.db import connection
from django.test.utils import CaptureQueriesContext
from reversion.models import Version

from apps.knowledge.docs import Context, image_url
from apps.knowledge.kinds.world import search_wiki
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import KnowledgeTestCase, create_user, image_bytes
from apps.rules.models import Extension, Foe, FoeType
from apps.worlds.models import WikiPage, WikiPageImage, World


class WorldTestCase(KnowledgeTestCase):
    """``owner`` runs the world; ``self.user`` only reads it."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner = create_user("owner")
        cls.owner_token = AccessToken.issue(cls.owner)
        cls.world = World.objects.create(
            is_core=True,
            name_de="Welt",
            name_en="World",
            brand_name_de="Welt",
            slug="welt",
            created_by=cls.owner,
            description_1_de="Eine Welt mit [[city|Hauptstadt]] und [[nowhere|nichts]].",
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
            "hidden",
            name_de="Geheim",
            text_de="Stadt",
            is_active=False,
            parent=cls.city,
        )
        # Sorted before the city, but only its text matches "Stadt".
        cls.page("market", name_de="Markt", text_de="Der Markt der Stadt.", ordering=1)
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
        self.assertIn("# Welt\n\nEine Welt mit [[city|Hauptstadt]]", german)
        # Links to pages that do not exist are left out.
        self.assertIn('links: ["/worlds/welt/wiki/city.md"]', german)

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
        self.assertIn(
            'children: [{"path": "/worlds/welt/wiki/river.md", "title": "Fluss"}]', city
        )
        # Links to pages that do not exist are left out.
        self.assertIn('links: ["/worlds/welt/wiki/river.md"]', city)
        self.assertNotIn("parent:", city)
        self.assertIn('parent: "/worlds/welt/wiki/city.md"', river)

    def test_wiki_page_children_have_titles_and_summaries(self):
        river = self.call("read", path="/worlds/welt/wiki/river.md", lang="en")
        owner = self.call(
            "read", token=self.owner_token, path="/worlds/welt/wiki/city.md"
        )

        self.assertIn("children: []", river)
        self.assertIn(
            '{"path": "/worlds/welt/wiki/hidden.md", "title": "Geheim", '
            '"description": "Stadt"}',
            owner,
        )

    def test_written_back_body_keeps_the_text(self):
        """Writing back exactly what was read changes nothing."""
        path = "/worlds/welt/wiki/city.md"
        read = self.call("read", token=self.owner_token, path=path, lang="de")
        body = read.split("# Hauptstadt\n\n", 1)[1].removesuffix("\n")

        self.call("write", token=self.owner_token, path=path, fields={"text": body})

        self.city.refresh_from_db()
        self.assertEqual(self.city.text_de, "Die Stadt am [[river|Fluss]].")
        again = self.call("read", token=self.owner_token, path=path, lang="de")
        self.assertEqual(again, read)

    def test_inactive_page_is_hidden_from_readers_only(self):
        self.call("read", path="/worlds/welt/wiki/hidden.md", expect_error=True)
        listing = self.call("read", path="/worlds/welt/wiki/index.md", lang="en")
        # Titles only, to keep big wikis small.
        self.assertIn("* [Capital](/worlds/welt/wiki/city.md)\n", listing)
        self.assertNotIn(" - ", listing)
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
        wolf = Foe.objects.create(
            name_de="Wolf",
            slug="wolf",
            type=foe_type,
            short_description_de="Heult. " * 50,
        )
        wolf.extensions.add(self.world.extension)
        own = Foe.objects.create(
            name_de="Eigen", slug="eigen", type=foe_type, is_homebrew=True
        )
        own.extensions.add(self.world.extension)
        Foe.objects.create(name_de="Fremd", slug="fremd", type=foe_type)

        text = self.call("read", path="/worlds/welt/foes/index.md")

        self.assertIn("* [Wolf](/foes/wolf.md) - Heult. Heult.", text)
        wolf_line = next(line for line in text.splitlines() if "wolf.md" in line)
        self.assertLessEqual(len(wolf_line), len("* [Wolf](/foes/wolf.md) - ") + 120)
        self.assertTrue(wolf_line.endswith("…"))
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
    def test_search_finds_readable_pages(self):
        text = self.call("search", query="stadt", lang="de")

        self.assertIn("/worlds/welt/wiki/city.md", text)
        self.assertNotIn("hidden", text)
        self.assertNotIn("secret-city", text)

    def test_search_lists_name_matches_before_text_matches(self):
        text = self.call("search", query="stadt", lang="de")

        self.assertLess(
            text.index("/worlds/welt/wiki/city.md"),
            text.index("/worlds/welt/wiki/market.md"),
        )

    def test_search_matches_the_fallback_language(self):
        text = self.call("search", query="fluss", lang="en")

        self.assertIn("* [Fluss](/worlds/welt/wiki/river.md)", text)

    def test_search_includes_what_the_owner_may_read(self):
        text = self.call("search", token=self.owner_token, query="stadt", lang="de")

        self.assertIn("/worlds/welt/wiki/hidden.md", text)
        self.assertIn("/worlds/geheimwelt/wiki/secret-city.md", text)

    def test_search_in_a_world_is_not_crowded_out_by_other_worlds(self):
        crowded = World.objects.create(
            is_core=True,
            name_de="Voll",
            brand_name_de="Voll",
            slug="voll",
            is_active=True,
        )
        WikiPage.objects.bulk_create(
            WikiPage(world=crowded, slug=f"stadt-{n}", name_de=f"Stadt {n}", ordering=0)
            for n in range(40)
        )
        text = self.call("search", query="stadt", path="/worlds/welt", lang="de")

        self.assertIn("/worlds/welt/wiki/city.md", text)
        self.assertIn("/worlds/welt/wiki/market.md", text)
        self.assertNotIn("/worlds/voll/", text)

    def test_search_fetches_pages_in_chunks(self):
        crowded = World.objects.create(
            is_core=True,
            name_de="Voll",
            brand_name_de="Voll",
            slug="voll",
            is_active=True,
        )
        WikiPage.objects.bulk_create(
            WikiPage(
                world=crowded, slug=f"page-{n}", name_de=f"Seite {n}", text_de="Turm"
            )
            for n in range(70)
        )
        WikiPage.objects.bulk_create(
            WikiPage(world=crowded, slug=f"turm-{n}", name_de=f"Turm {n}")
            for n in range(5)
        )
        ctx = Context(self.user, "de")
        with CaptureQueriesContext(connection) as queries:
            first = next(search_wiki(ctx, "turm"))
        self.assertTrue(first.path.endswith("/turm-0.md"), first.path)
        self.assertEqual(len(queries), 1)
        self.assertIn("LIMIT 30", queries[0]["sql"])

        paths = [entry.path for entry in search_wiki(ctx, "turm")]
        self.assertEqual(len(paths), 75)
        self.assertEqual(len(set(paths)), 75)
        self.assertTrue(all("/turm-" in path for path in paths[:5]))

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


class ImageUploadTest(WorldTestCase):
    def upload_tool(self, path, token=None, expect_error=False, **arguments):
        data = base64.b64encode(image_bytes()).decode()
        return self.call(
            "upload_image",
            token=token or self.owner_token,
            expect_error=expect_error,
            path=path,
            data=data,
            **arguments,
        )

    def test_owner_uploads_the_page_image_with_a_revision(self):
        text = self.upload_tool(
            "/worlds/welt/wiki/river.md",
            filename="River Map.png",
            copyright="Ada",
            copyright_url="https://example.com/ada",
        )

        self.river.refresh_from_db()
        self.assertRegex(self.river.image.name, r"^wiki_page_images/river-map.*\.png$")
        self.assertEqual(
            text,
            f"Saved image: {image_url(self.river.image)} "
            "(document /worlds/welt/wiki/river.md)",
        )
        self.assertTrue(text.startswith("Saved image: http"))
        self.assertEqual(self.river.image_copyright, "Ada")
        self.assertEqual(self.river.image_copyright_url, "https://example.com/ada")
        version = Version.objects.get_for_object(self.river).get()
        self.assertEqual(version.revision.user, self.owner)
        self.assertEqual(version.revision.comment, "Image uploaded via LLM access")

    def test_the_mirror_replaces_the_page_image(self):
        for options in ({}, {"multipart": True, "slot": "main"}):
            with self.subTest(**options):
                response = self.upload(
                    "worlds/welt/wiki/river.md", token=self.owner_token, **options
                )
                self.assertEqual(response.status_code, 200, response.content)
                self.river.refresh_from_db()
                self.assertEqual(
                    response.json(),
                    {
                        "path": "/llm/worlds/welt/wiki/river.md",
                        "image": image_url(self.river.image),
                    },
                )
        self.assertEqual(Version.objects.get_for_object(self.river).count(), 2)

    def test_additional_images_are_added_with_a_page_revision(self):
        response = self.upload(
            "worlds/welt/wiki/river.md",
            token=self.owner_token,
            slot="additional",
            caption="Harbour at dusk",
            copyright="Ada",
        )
        self.upload_tool(
            "/worlds/welt/wiki/river.md", slot="additional", caption="Harbour at dusk"
        )

        self.assertEqual(response.status_code, 200, response.content)
        first, second = WikiPageImage.objects.filter(wiki_page=self.river).order_by(
            "pk"
        )
        self.assertEqual(response.json()["image"], image_url(first.image))
        self.assertEqual(
            (first.caption, first.slug, first.image_copyright, first.created_by),
            ("Harbour at dusk", "harbour-at-dusk", "Ada", self.owner),
        )
        self.assertEqual(second.slug, "harbour-at-dusk-2")
        self.river.refresh_from_db()
        self.assertFalse(self.river.image)
        versions = Version.objects.get_for_object(self.river)
        self.assertEqual(versions.count(), 2)
        self.assertEqual(
            {v.revision.comment for v in versions}, {"Image uploaded via LLM access"}
        )

    def test_an_empty_caption_falls_back_to_the_page(self):
        self.upload_tool("/worlds/welt/wiki/river.md", slot="additional")
        self.upload_tool(
            "/worlds/welt/wiki/river.md", slot="additional", caption=" !!! "
        )

        untitled, symbols = WikiPageImage.objects.order_by("pk")
        self.assertEqual((untitled.caption, untitled.slug), ("Fluss", "fluss"))
        self.assertEqual((symbols.caption, symbols.slug), ("!!!", "river"))

    def test_too_long_captions_store_nothing(self):
        text = self.upload_tool(
            "/worlds/welt/wiki/river.md",
            slot="additional",
            caption="x" * 121,
            expect_error=True,
        )

        self.assertIn("caption", text)
        self.assertFalse(WikiPageImage.objects.exists())
        self.assertFalse(Version.objects.get_for_object(self.river).exists())

    def test_page_frontmatter_lists_images_and_slots_for_editors(self):
        self.upload_tool("/worlds/welt/wiki/river.md")
        self.upload_tool(
            "/worlds/welt/wiki/river.md", slot="additional", caption="Harbour"
        )
        self.river.refresh_from_db()
        extra = WikiPageImage.objects.get()

        owner = self.call(
            "read", token=self.owner_token, path="/worlds/welt/wiki/river.md"
        )
        reader = self.call("read", path="/worlds/welt/wiki/river.md")

        images = (
            f'images: [{{"url": "{image_url(extra.image)}", "caption": "Harbour", '
            '"tag": "{{harbour|image-end}}"}]'
        )
        for text in (owner, reader):
            self.assertIn(f'image: "{image_url(self.river.image)}"', text)
            self.assertIn(images, text)
        self.assertIn('image_slots: ["main", "additional"]', owner)
        self.assertNotIn("image_slots", reader)
        city = self.call("read", path="/worlds/welt/wiki/city.md")
        self.assertIn("images: []", city)
        self.assertNotIn("image:", city)

    def test_readers_cannot_upload_page_images(self):
        for slot in ("main", "additional"):
            with self.subTest(slot=slot):
                text = self.upload_tool(
                    "/worlds/welt/wiki/river.md",
                    token=self.token,
                    slot=slot,
                    expect_error=True,
                )
                self.assertIn("may not edit", text)
                response = self.upload("worlds/welt/wiki/river.md", slot=slot)
                self.assertEqual(response.status_code, 403)
        self.river.refresh_from_db()
        self.assertFalse(self.river.image)
        self.assertFalse(WikiPageImage.objects.exists())

    def test_unreadable_pages_and_worlds_are_not_found(self):
        for path in (
            "worlds/welt/wiki/hidden.md",
            "worlds/geheimwelt/wiki/secret-city.md",
            "worlds/geheimwelt.md",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.upload(path).status_code, 404)
                self.upload_tool(f"/{path}", token=self.token, expect_error=True)

    def test_unknown_slots_name_the_valid_ones(self):
        for path, slots in (
            ("worlds/welt/wiki/river.md", "main, additional"),
            ("worlds/welt.md", "main"),
        ):
            with self.subTest(path=path):
                text = self.upload_tool(f"/{path}", slot="backdrop", expect_error=True)
                self.assertEqual(
                    text, f"Unknown image slot 'backdrop'; image_slots: {slots}."
                )
                response = self.upload(path, token=self.owner_token, slot="backdrop")
                self.assertEqual(response.status_code, 400)
        self.assertFalse(WikiPageImage.objects.exists())

    def test_owner_uploads_the_world_image(self):
        text = self.upload_tool("/worlds/welt.md", copyright="Ada")
        response = self.upload(
            "worlds/welt.md", token=self.owner_token, multipart=True, filename="w.png"
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.world.refresh_from_db()
        self.assertIn("(document /worlds/welt.md)", text)
        self.assertEqual(response.json()["image"], image_url(self.world.image))
        self.assertEqual(self.world.image_copyright, "")
        owner = self.call("read", token=self.owner_token, path="/worlds/welt.md")
        reader = self.call("read", path="/worlds/welt.md")
        for read in (owner, reader):
            self.assertIn(f'image: "{image_url(self.world.image)}"', read)
        self.assertIn('image_slots: ["main"]', owner)
        self.assertNotIn("image_slots", reader)

    def test_readers_cannot_upload_the_world_image(self):
        text = self.upload_tool("/worlds/welt.md", token=self.token, expect_error=True)

        self.assertEqual(text, "You may not edit this world.")
        self.assertEqual(self.upload("worlds/welt.md").status_code, 403)
        self.world.refresh_from_db()
        self.assertFalse(self.world.image)
