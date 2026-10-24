import re
from io import BytesIO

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
