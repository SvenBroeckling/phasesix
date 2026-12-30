import base64

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from reversion.models import Version

from apps.knowledge.docs import Context, image_url
from apps.knowledge.kinds.world import search_wiki
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import KnowledgeTestCase, create_user, image_bytes
from apps.rules.models import Extension, Foe, FoeType
from apps.worlds.models import WikiPage, WikiPageImage, World


class WorldTestCase(KnowledgeTestCase):
    """``owner`` runs the world (a core world, so staff); ``self.user`` only reads it."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner = create_user("owner", is_staff=True)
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
    def test_fallback_texts_are_marked_untranslated(self):
        river = self.call("read", path="/worlds/welt/wiki/river.md", lang="en")
        city = self.call("read", path="/worlds/welt/wiki/city.md", lang="en")
        german = self.call("read", path="/worlds/welt/wiki/river.md", lang="de")

        self.assertIn('untranslated: ["name"]', river)
        self.assertIn("# Fluss", river)
        self.assertNotIn("untranslated", city)
        self.assertNotIn("untranslated", german)

        self.assertIn('world: "/worlds/welt.md"', city)
        # Readers get only the active children; owners also the hidden ones.
        self.assertIn(
            'children: [{"path": "/worlds/welt/wiki/river.md", "title": "Fluss"}]', city
        )
        # Links to pages that do not exist are left out.
        self.assertIn('links: ["/worlds/welt/wiki/river.md"]', city)
        self.assertNotIn("parent:", city)
        self.assertIn('parent: "/worlds/welt/wiki/city.md"', river)
        owner = self.call(
            "read", token=self.owner_token, path="/worlds/welt/wiki/city.md"
        )
        self.assertIn(
            '{"path": "/worlds/welt/wiki/hidden.md", "title": "Geheim", '
            '"description": "inactive, only its editors see it. Stadt"}',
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
        self.call("read", path="/worlds/geheimwelt.md", expect_error=True)
        self.call(
            "read", path="/worlds/geheimwelt/wiki/secret-city.md", expect_error=True
        )
        self.assertNotIn("geheimwelt", self.call("read", path="/worlds/index.md"))
        self.assertIn(
            "geheimwelt", self.call("read", token=self.owner_token, path="/worlds/")
        )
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

    def test_a_foe_hidden_in_a_world_is_missing_in_its_list_only(self):
        epoch = Extension.objects.create(name_de="Z", identifier="z", type="e")
        self.world.extension.fixed_epoch = epoch
        self.world.extension.save()
        World.objects.create(
            is_core=True,
            name_de="Nachbar",
            brand_name_de="Nachbar",
            slug="nachbar",
            created_by=self.owner,
            extension=Extension.objects.create(
                name_de="Nachbar", identifier="nachbar", type="w", fixed_epoch=epoch
            ),
        )
        officer = Foe.objects.create(
            name_de="Polizist",
            slug="polizist",
            type=FoeType.objects.create(name_de="Leute"),
        )
        officer.extensions.add(epoch)
        officer.hidden_in_worlds.add(self.world.extension)

        link = "/foes/polizist.md"
        self.assertNotIn(link, self.call("read", path="/worlds/welt/foes/index.md"))
        self.assertIn(link, self.call("read", path="/worlds/nachbar/foes/index.md"))
        self.assertIn(link, self.call("read", path="/extensions/z/foes/index.md"))
        self.assertIn("Polizist", self.call("read", path=link))

    def test_a_community_world_lists_the_foes_of_its_campaigns_rules(self):
        from apps.knowledge.tests.utils import create_campaign

        foe_type = FoeType.objects.create(name_de="Bestie")
        community = World.objects.create(
            name_de="Salz",
            brand_name_de="Salz",
            slug="salz",
            created_by=self.owner,
            visibility=World.Visibility.PUBLIC,
        )
        campaign = create_campaign("Salz", self.owner)
        campaign.world = community
        campaign.save()
        core = Extension.objects.create(
            name_de="Kern", identifier="kern", type="x", is_mandatory=True
        )
        foes = {}
        for slug, extension in (
            ("kraken", core),
            ("dandy", campaign.epoch_extension),
            ("robot", Extension.objects.create(name_de="Z", identifier="z", type="e")),
        ):
            foes[slug] = Foe.objects.create(name_de=slug, slug=slug, type=foe_type)
            foes[slug].extensions.add(extension)

        text = self.call("read", path="/worlds/salz/foes/index.md")
        self.assertIn("/foes/kraken.md", text)
        self.assertIn("/foes/dandy.md", text)
        self.assertNotIn("robot", text)
        self.assertIn("the world's campaigns are set in", text)
        # The campaigns' one world hides a foe here too.
        foes["dandy"].hidden_in_worlds.add(campaign.world_extension)
        text = self.call("read", path="/worlds/salz/foes/index.md")
        self.assertIn("/foes/kraken.md", text)
        self.assertNotIn("dandy", text)

        # Without a campaign: every active extension's, as the generic brand.
        campaign.world = None
        campaign.save()
        text = self.call("read", path="/worlds/salz/foes/index.md")
        for slug in foes:
            self.assertIn(f"/foes/{slug}.md", text)
        self.assertIn("no campaign yet", text)


class WikiWriteTest(WorldTestCase):
    def test_authors_write_the_name_and_description_of_their_own_world(self):
        from apps.knowledge.prompts import world_prompt

        own = World.objects.create(
            name_de="Eigen", brand_name_de="Eigen", slug="eigen", created_by=self.owner
        )
        own.members.add(self.user)
        prompt = world_prompt(own, self.user, "en")
        self.assertIn("/worlds/eigen.md", prompt)
        self.assertIn("The world is still empty.", prompt)

        self.call(
            "write",
            path="/worlds/eigen.md",
            lang="en",
            fields={"name": "Nebel", "description_1": "Fog."},
        )
        own.refresh_from_db()
        self.assertEqual(
            (own.name_de, own.name_en, own.description_1_en), ("Nebel", "Nebel", "Fog.")
        )
        self.assertNotIn("still empty", world_prompt(own, self.user, "en"))
        # Core worlds are edited in the admin.
        self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt.md",
            fields={"description_1": "Mine"},
            expect_error=True,
        )

    def test_the_image_prompt_is_read_by_readers_and_written_by_authors(self):
        own = World.objects.create(
            name_de="Eigen", brand_name_de="Eigen", slug="eigen", created_by=self.owner
        )
        own.members.add(self.user)
        path = "/worlds/eigen/image-prompt.md"
        self.assertIn(path, self.call("read", path="/worlds/eigen.md"))
        empty = self.call("read", path=path)
        self.assertIn("no image prompt yet", empty)
        self.assertIn("editable: true", empty)
        # Long Markdown with headings, code blocks and HTML-like text comes back
        # exactly as written (only surrounding blank space is dropped).
        prompt = (
            "# Image style\n\nOne look for <every> image & plot:\n\n"
            "```\nA heavy oil painting, about YEAR.\n```\n\n"
            + '- Upload with image_upload_url(path, slot="main").\n'
            * 40
        ).strip()
        self.call("write", path=path, fields={"image_prompt": f"  {prompt}\n\n"})
        own.refresh_from_db()
        self.assertEqual(own.image_prompt, prompt)
        self.assertTrue(self.call("read", path=path).endswith(f"\n\n{prompt}\n"))
        for fields in ({"image_prompt": 3}, {"style": "x"}):
            with self.subTest(fields=fields):
                self.call("write", path=path, fields=fields, expect_error=True)
        # A core world is edited in the admin; without its own prompt it says
        # there is none (its extension has no prompt to fall back on).
        core = self.call("read", path="/worlds/welt/image-prompt.md")
        self.assertIn("no image prompt yet", core)
        self.assertIn("editable: false", core)
        self.call(
            "write",
            token=self.owner_token,
            path="/worlds/welt/image-prompt.md",
            fields={"image_prompt": "Mine"},
            expect_error=True,
        )

    def test_reader_cannot_update_a_page(self):
        self.call(
            "write",
            path="/worlds/welt/wiki/river.md",
            fields={"text": "Mine"},
            expect_error=True,
        )
        self.river.refresh_from_db()
        self.assertIsNone(self.river.text_de)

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
        version = Version.objects.get_for_object(self.river).get()
        self.assertEqual(version.revision.user, self.owner)
        self.assertEqual(version.revision.comment, "Edited via LLM access")
        self.call(
            "delete",
            token=self.owner_token,
            path="/worlds/welt/wiki/river.md",
            expect_error=True,
        )
        self.assertTrue(WikiPage.objects.filter(pk=self.river.pk).exists())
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


class WikiSearchTest(WorldTestCase):
    def test_search_finds_readable_pages(self):
        text = self.call("search", query="stadt", lang="de")

        self.assertIn("/worlds/welt/wiki/city.md", text)
        self.assertNotIn("hidden", text)
        self.assertNotIn("secret-city", text)
        # Name matches come before text matches.
        self.assertLess(
            text.index("/worlds/welt/wiki/city.md"),
            text.index("/worlds/welt/wiki/market.md"),
        )
        text = self.call("search", token=self.owner_token, query="stadt", lang="de")
        self.assertIn("/worlds/welt/wiki/hidden.md", text)
        self.assertIn("/worlds/geheimwelt/wiki/secret-city.md", text)
        text = self.call("search", query="fluss", lang="en")
        self.assertIn("* [Fluss](/worlds/welt/wiki/river.md)", text)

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
        WikiPage.objects.bulk_create(
            WikiPage(world=crowded, slug=f"stadt-{n}", name_de=f"Stadt {n}", ordering=0)
            for n in range(40)
        )
        # A search in one world is not crowded out by the others.
        text = self.call("search", query="stadt", path="/worlds/welt", lang="de")
        self.assertIn("/worlds/welt/wiki/city.md", text)
        self.assertIn("/worlds/welt/wiki/market.md", text)
        self.assertNotIn("/worlds/voll/", text)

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

    def test_an_empty_caption_falls_back_to_the_page(self):
        self.upload_tool("/worlds/welt/wiki/river.md", slot="additional")
        self.upload_tool(
            "/worlds/welt/wiki/river.md", slot="additional", caption=" !!! "
        )

        self.upload_tool(
            "/worlds/welt/wiki/river.md",
            slot="additional",
            caption="Fluss",
            copyright="Ada",
        )

        untitled, symbols, again = WikiPageImage.objects.order_by("pk")
        self.assertEqual((untitled.caption, untitled.slug), ("Fluss", "fluss"))
        self.assertEqual((symbols.caption, symbols.slug), ("!!!", "river"))
        self.assertEqual(
            (again.slug, again.image_copyright, again.created_by),
            ("fluss-2", "Ada", self.owner),
        )

    def test_page_frontmatter_lists_images_and_slots_for_editors(self):
        self.upload_tool("/worlds/welt/wiki/river.md")
        self.upload_tool(
            "/worlds/welt/wiki/river.md", slot="additional", caption="Harbour"
        )
        self.upload_tool("/worlds/welt/wiki/river.md", slot="backdrop", copyright="Ada")
        self.river.refresh_from_db()
        extra = WikiPageImage.objects.get()
        versions = Version.objects.get_for_object(self.river)
        self.assertEqual(
            {(v.revision.user, v.revision.comment) for v in versions},
            {(self.owner, "Image uploaded via LLM access")},
        )
        self.assertEqual(versions.count(), 3)
        self.assertEqual(self.river.backdrop_copyright, "Ada")
        self.assertNotEqual(self.river.backdrop_image.name, self.river.image.name)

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
            self.assertIn(f'backdrop: "{image_url(self.river.backdrop_image)}"', text)
            self.assertIn(images, text)
        self.assertIn('image_slots: ["main", "backdrop", "additional"]', owner)
        self.assertNotIn("image_slots", reader)
        city = self.call("read", path="/worlds/welt/wiki/city.md")
        self.assertIn("images: []", city)
        self.assertNotIn("image:", city)

    def test_readers_cannot_upload_page_images(self):
        for slot in ("main", "backdrop", "additional"):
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
        text = self.upload_tool(
            "/worlds/welt/wiki/river.md",
            slot="additional",
            caption="x" * 121,
            expect_error=True,
        )
        self.assertIn("caption", text)
        self.assertFalse(Version.objects.get_for_object(self.river).exists())
        self.river.refresh_from_db()
        self.assertFalse(self.river.image)
        self.assertFalse(self.river.backdrop_image)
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
            ("worlds/welt/wiki/river.md", "main, backdrop, additional"),
            ("worlds/welt.md", "main"),
        ):
            with self.subTest(path=path):
                text = self.upload_tool(f"/{path}", slot="cover", expect_error=True)
                self.assertEqual(
                    text, f"Unknown image slot 'cover'; image_slots: {slots}."
                )
                response = self.upload(path, token=self.owner_token, slot="cover")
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


class MultiWorldLinksTest(KnowledgeTestCase):
    """The MCP shows a foe of two worlds with the first world in
    ``World.ordering`` and lists its wiki links across both (WL1)."""

    def test_the_foe_doc_names_the_first_world_and_links_both(self):
        foe_type = FoeType.objects.create(name_de="Bestie")
        worlds = {}
        for slug, ordering in (("tirakan", 1), ("froeleikrfold", 4)):
            worlds[slug] = World.objects.create(
                is_core=True,
                name_de=slug,
                brand_name_de=slug,
                slug=f"wl1-{slug}",
                ordering=ordering,
                extension=Extension.objects.create(
                    name_de=slug, identifier=f"wl1-{slug}", type="w"
                ),
            )
        tirakan, froeleikrfold = worlds["tirakan"], worlds["froeleikrfold"]
        WikiPage.objects.create(world=tirakan, slug="ancatir", name_de="Ancatir")
        WikiPage.objects.create(world=froeleikrfold, slug="suedmeer", name_de="Meer")
        foe = Foe.objects.create(
            name_de="Fel'war",
            slug="felwar",
            type=foe_type,
            short_description_de="Bei [[ancatir|Ancatir]] und im [[suedmeer|Meer]].",
        )
        # Froeleikrfold's world is the older one; the ordering decides.
        foe.extensions.add(froeleikrfold.extension, tirakan.extension)

        text = self.call("read", path="/foes/felwar.md")
        self.assertIn('world: "/worlds/wl1-tirakan.md"', text)
        self.assertIn(
            'links: ["/worlds/wl1-tirakan/wiki/ancatir.md", '
            '"/worlds/wl1-froeleikrfold/wiki/suedmeer.md"]',
            text,
        )


@override_settings(WORLD_SLUG_REDIRECTS={"alte-welt": "welt"})
class RenamedWorldTest(WorldTestCase):
    """SL1: the old paths of a renamed world open its documents at the new path."""

    def test_read_opens_the_new_document(self):
        for old, new in (
            ("/worlds/alte-welt.md", "/worlds/welt.md"),
            ("/worlds/alte-welt", "/worlds/welt.md"),
            ("/worlds/alte-welt/index.md", "/worlds/welt/index.md"),
            ("/worlds/alte-welt/wiki/city.md", "/worlds/welt/wiki/city.md"),
        ):
            with self.subTest(old=old):
                self.assertEqual(
                    self.call("read", path=old), self.call("read", path=new)
                )

    def test_search_below_the_old_path_searches_the_world(self):
        self.assertEqual(
            self.call("search", query="Stadt", path="/worlds/alte-welt"),
            self.call("search", query="Stadt", path="/worlds/welt"),
        )

    def test_the_mirror_redirects_to_the_new_path(self):
        response = self.mirror("worlds/alte-welt/wiki/city.md?lang=en")

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/llm/worlds/welt/wiki/city.md?lang=en")
        self.assertEqual(self.mirror("worlds/welt/wiki/city.md").status_code, 200)

    def test_the_search_api_takes_the_old_slug(self):
        def search(world):
            response = self.client.get(
                "/llm/search", {"q": "Stadt", "world": world}, headers=self.auth()
            )
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()

        self.assertEqual(search("alte-welt"), search("welt"))

    def test_other_paths_stay_unknown(self):
        text = self.call("read", path="/worlds/no-such-world.md", expect_error=True)
        self.assertIn("no-such-world", text)
