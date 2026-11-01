import re
from io import BytesIO

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from apps.worlds.models import WikiPage, WikiPageImage, World


class WikiPagePermissionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("world-owner")
        self.world = World.objects.create(
            name_de="World", brand_name_de="World", slug="world", created_by=self.owner
        )
        self.url = reverse(
            "worlds:xhr_create_wiki_page", kwargs={"world_pk": self.world.pk}
        )

    def test_non_editor_cannot_create_wiki_page(self):
        self.client.force_login(User.objects.create_user("visitor"))

        response = self.client.post(self.url, {"name_de": "Page", "name_en": "Page"})

        self.assertRedirects(
            response, self.world.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertFalse(WikiPage.objects.filter(world=self.world).exists())


class WikiPageQueryTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user("wiki-owner")
        self.world = World.objects.create(
            name_de="Queries", brand_name_de="Queries", slug="queries", created_by=owner
        )
        self.page = WikiPage.objects.create(
            name_de="Root", slug="query-root", world=self.world, created_by=owner
        )

    def add_children(self, count):
        start = self.page.wikipage_set.count()
        for i in range(start, start + count):
            WikiPage.objects.create(
                name_de=f"Child {i}",
                slug=f"query-child-{i}",
                world=self.world,
                parent=self.page,
            )

    def page_queries(self):
        url = reverse(
            "worlds:wiki_page",
            kwargs={"world_slug": self.world.slug, "slug": self.page.slug},
        )
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(queries)

    def test_child_page_index_queries_do_not_grow_with_children(self):
        self.add_children(1)
        # The first request in a process fills process-wide caches (e.g. content
        # types), so it can be heavier depending on which tests ran before it.
        self.page_queries()
        baseline = self.page_queries()
        self.add_children(5)

        self.assertEqual(self.page_queries(), baseline)


class WikiPageOpenGraphImageTests(TestCase):
    def setUp(self):
        self.world = World.objects.create(
            name_de="Graph", brand_name_de="Graph", slug="graph"
        )
        buffer = BytesIO()
        Image.new("RGB", (40, 30), "red").save(buffer, format="PNG")
        self.page = WikiPage.objects.create(
            name_de="Page",
            slug="graph-page",
            world=self.world,
            image=SimpleUploadedFile("page.png", buffer.getvalue()),
        )
        self.url = reverse(
            "worlds:wiki_page",
            kwargs={"world_slug": self.world.slug, "slug": self.page.slug},
        )

    def og_image(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        match = re.search(r'<meta property="og:image" content="([^"]+)"', response.text)
        self.assertIsNotNone(match)
        return match.group(1)

    @override_settings(MEDIA_URL="/media/")
    def test_og_image_with_relative_media_url_uses_brand_domain(self):
        url = self.og_image()

        self.assertRegex(url, r"^https://phasesix\.org/media/\S+\.(png|jpg)$")

    @override_settings(MEDIA_URL="https://media.example.org/media/")
    def test_og_image_with_absolute_media_url_is_not_prefixed(self):
        url = self.og_image()

        self.assertRegex(url, r"^https://media\.example\.org/media/\S+\.(png|jpg)$")
        self.assertEqual(url.count("://"), 1)


class WikiPageImageTagEscapingTests(TestCase):
    def setUp(self):
        self.world = World.objects.create(
            name_de="Escape", brand_name_de="Escape", slug="escape"
        )
        self.page = WikiPage.objects.create(
            name_de="Page",
            slug="escape-page",
            world=self.world,
            text_de=(
                'First <b onclick="alert(2)">line</b> {{evil|image-end}}\n\n'
                'Body {{evil|image-start,x" onload="alert(3)}}'
            ),
        )
        buffer = BytesIO()
        Image.new("RGB", (4, 3), "red").save(buffer, format="PNG")
        WikiPageImage.objects.create(
            wiki_page=self.page,
            caption='x" onerror="alert(1)',
            slug="evil",
            image=SimpleUploadedFile("evil.png", buffer.getvalue()),
        )

    def test_captions_classes_and_html_render_escaped(self):
        response = self.client.get(
            reverse(
                "worlds:wiki_page",
                kwargs={"world_slug": self.world.slug, "slug": self.page.slug},
            )
        )

        self.assertEqual(response.status_code, 200)
        # The first tag in the subtitle and in the body, the second in the body.
        self.assertContains(response, 'alt="x&quot; onerror=&quot;alert(1)"', count=3)
        self.assertContains(response, 'class="img-fluid image-end"', count=2)
        self.assertContains(response, 'class="img-fluid image-start"', count=1)
        self.assertContains(response, "First &lt;b onclick=&quot;alert(2)&quot;&gt;")
        for unsafe in ('onerror="', "onload", 'onclick="'):
            self.assertNotContains(response, unsafe)


class WikiLinkSuggestionTests(TestCase):
    """The ``[[`` suggestions list a world's active wiki pages as JSON."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("suggest-owner")
        cls.world = World.objects.create(
            name_de="Moorwelt",
            brand_name_de="Moor",
            slug="moorwelt",
            created_by=cls.owner,
        )
        cities = WikiPage.objects.create(
            name_de="Städte",
            name_en="Cities",
            slug="staedte",
            world=cls.world,
            ordering=2,
        )
        WikiPage.objects.create(
            name_de="Völker", slug="voelker", world=cls.world, ordering=1
        )
        WikiPage.objects.create(
            name_de="Hafenstadt Asgoran",
            short_name_de="Asgoran",
            slug="asgoran",
            world=cls.world,
            parent=cities,
        )
        WikiPage.objects.create(
            name_de="Altstadt", slug="altstadt", world=cls.world, parent=cities
        )
        WikiPage.objects.create(
            name_de="Stadtwache", slug="stadtwache", world=cls.world
        )
        WikiPage.objects.create(
            name_de="Stadtentwurf", slug="entwurf", world=cls.world, is_active=False
        )
        other = World.objects.create(
            name_de="Anderswo", brand_name_de="Anderswo", slug="anderswo"
        )
        WikiPage.objects.create(name_de="Stadt der Anderen", slug="anders", world=other)

    def suggest(self, query=None, lang="de", world="moorwelt"):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = lang
        url = reverse("world:xhr_wiki_link_suggestions", kwargs={"world_slug": world})
        return self.client.get(url, {} if query is None else {"q": query})

    def slugs(self, *args, **kwargs):
        response = self.suggest(*args, **kwargs)
        self.assertEqual(response.status_code, 200)
        return [page["slug"] for page in response.json()["pages"]]

    def test_without_a_query_it_lists_the_top_level_pages_in_order(self):
        self.assertEqual(self.slugs(), ["voelker", "staedte", "stadtwache"])

    def test_names_starting_with_the_query_come_first(self):
        # Inactive pages and pages of other worlds are left out.
        self.assertEqual(self.slugs("stadt"), ["stadtwache", "altstadt", "asgoran"])

    def test_a_page_gives_its_link_text_and_parent(self):
        self.assertEqual(
            self.suggest("asgoran").json()["pages"],
            [
                {
                    "slug": "asgoran",
                    "name": "Hafenstadt Asgoran",
                    "label": "Asgoran",
                    "parent": "Städte",
                }
            ],
        )

    def test_names_match_in_every_language(self):
        self.assertEqual(self.slugs("cities", lang="en"), ["staedte"])
        self.assertEqual(self.slugs("städte", lang="en"), ["staedte"])
        page = self.suggest("cities", lang="en").json()["pages"][0]
        self.assertEqual(page["label"], "Cities")

    def test_at_most_eight_pages_are_suggested(self):
        for number in range(10):
            WikiPage.objects.create(
                name_de=f"Turm {number}", slug=f"turm-{number}", world=self.world
            )
        self.assertEqual(len(self.slugs("turm")), 8)

    def test_an_inactive_world_is_suggested_only_to_its_editors(self):
        self.world.is_active = False
        self.world.save()

        self.assertEqual(self.suggest().status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.slugs(), ["voelker", "staedte", "stadtwache"])
