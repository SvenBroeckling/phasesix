import json
import re
import tempfile
from contextlib import contextmanager
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.contrib.staticfiles import finders
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.db.models.fields.files import FieldFile
from django.templatetags.static import static
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import get_resolver, reverse
from django.utils import translation
from PIL import Image
from reversion.models import Version

from apps.portal.templatetags.portal_extras import absolute_url
from apps.rules.models import Extension, filter_for_extensions
from apps.worlds import text_backup
from apps.worlds.middleware import WorldSlugRedirectMiddleware
from apps.worlds.models import Language, LanguageGroup, WikiPage, WikiPageImage, World
from apps.worlds.shown import (
    NO_VIEWER,
    Reader,
    as_markdown,
    excerpt,
    page_opening,
)
from phasesix.test_utils import admin_change_form_data, illustrated_wiki_page
from phasesix.utils import plain_text, strip_wiki_tags


class WikiPagePermissionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("world-owner")
        self.world = World.objects.create(
            name_de="World", brand_name_de="World", slug="world", created_by=self.owner
        )
        self.url = reverse(
            "worlds:xhr_create_wiki_page", kwargs={"world_pk": self.world.pk}
        )

    def test_only_editors_open_the_new_page_form(self):
        """Others don't even learn the names of the world or the parent page."""
        parent = WikiPage.objects.create(
            name_de="Parent", slug="parent", world=self.world
        )
        child_url = reverse(
            "worlds:xhr_create_wiki_page",
            kwargs={"world_pk": self.world.pk, "parent_pk": parent.pk},
        )
        visitor = User.objects.create_user("visitor")
        for user in (visitor, None):
            for url in (self.url, child_url):
                with self.subTest(user=user, url=url):
                    self.client.logout()
                    if user is not None:
                        self.client.force_login(user)
                    self.assertEqual(self.client.get(url).status_code, 404)
                    response = self.client.post(url, {"name_de": "Page"})
                    self.assertEqual(response.status_code, 404)
        self.assertEqual(WikiPage.objects.filter(world=self.world).count(), 1)

        self.client.force_login(self.owner)
        response = self.client.get(child_url)
        self.assertEqual(response.context["parent"], parent)
        # A parent page of another world is not found.
        other = World.objects.create(
            name_de="Other", brand_name_de="Other", slug="other"
        )
        foreign = WikiPage.objects.create(
            name_de="Foreign", slug="foreign", world=other
        )
        foreign_url = reverse(
            "worlds:xhr_create_wiki_page",
            kwargs={"world_pk": self.world.pk, "parent_pk": foreign.pk},
        )
        self.assertEqual(self.client.get(foreign_url).status_code, 404)

    def test_sidebars_render_only_their_own_templates(self):
        page = WikiPage.objects.create(name_de="Page", slug="page", world=self.world)
        self.client.force_login(self.owner)
        for name, slug, template, status in (
            ("worlds:xhr_sidebar", page.slug, "images", 200),
            ("worlds:xhr_sidebar", page.slug, "world_settings", 404),
            ("worlds:xhr_sidebar", page.slug, "_search_links", 404),
            ("worlds:xhr_world_sort_sidebar", self.world.slug, "sort_sub_pages", 200),
            ("worlds:xhr_world_sort_sidebar", self.world.slug, "images", 404),
        ):
            with self.subTest(view=name, template=template):
                url = reverse(name, kwargs={"slug": slug, "sidebar_template": template})
                self.assertEqual(self.client.get(url).status_code, status)


class WikiPageQueryTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user("wiki-owner")
        self.world = World.objects.create(
            is_core=True,
            name_de="Queries",
            brand_name_de="Queries",
            slug="queries",
            created_by=owner,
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


def png_upload(name):
    buffer = BytesIO()
    Image.new("RGB", (40, 30), "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue())


class WikiPageBackdropTests(TestCase):
    def setUp(self):
        self.world = World.objects.create(
            is_core=True, name_de="Backdrop", brand_name_de="Backdrop", slug="bd"
        )
        # Every page has an image of its own; the header backdrop never shows it.
        self.parent = WikiPage.objects.create(
            name_de="Parent",
            slug="bd-parent",
            world=self.world,
            image=png_upload("p.png"),
        )
        self.child = WikiPage.objects.create(
            name_de="Child",
            slug="bd-child",
            world=self.world,
            parent=self.parent,
            image=png_upload("c.png"),
        )
        self.grandchild = WikiPage.objects.create(
            name_de="Grandchild",
            slug="bd-grandchild",
            world=self.world,
            parent=self.child,
            image=png_upload("g.png"),
        )

    def test_backdrop_falls_back_to_ancestors_then_the_world_never_the_own_image(self):
        self.assertIsNone(self.grandchild.get_backdrop_image_source())
        self.assertIsNone(self.grandchild.get_backdrop_image_url())

        self.world.image = png_upload("w.png")
        self.world.save()
        self.assertEqual(
            self.grandchild.get_backdrop_image_source(), (self.world, "image")
        )

        self.parent.backdrop_image = png_upload("pb.png")
        self.parent.save()
        self.grandchild.refresh_from_db()
        self.assertEqual(
            self.grandchild.get_backdrop_image_source(),
            (self.parent, "backdrop_image"),
        )

        self.grandchild.backdrop_image = png_upload("gb.png")
        self.grandchild.save()
        self.assertEqual(
            self.grandchild.get_backdrop_image_source(),
            (self.grandchild, "backdrop_image"),
        )
        self.assertIsNotNone(self.grandchild.get_backdrop_image_url())

    def test_editors_upload_and_remove_the_backdrop_others_may_not(self):
        url = reverse(
            "worlds:xhr_upload_image",
            kwargs={"slug": self.child.slug, "kind": "backdrop_image"},
        )
        self.client.force_login(User.objects.create_user("bd-visitor"))
        self.assertEqual(
            self.client.post(url, {"file": png_upload("x.png")}).status_code, 403
        )

        self.client.force_login(User.objects.create_user("bd-staff", is_staff=True))
        self.client.post(url, {"file": png_upload("b.png"), "copyright": "Ada"})
        self.child.refresh_from_db()
        self.assertEqual(self.child.backdrop_copyright, "Ada")
        self.assertNotEqual(self.child.backdrop_image.name, self.child.image.name)

        self.client.post(url, {"clear": "1"})
        self.child.refresh_from_db()
        self.assertFalse(self.child.backdrop_image)
        self.assertTrue(self.child.image)

    def test_an_additional_image_is_saved_and_listed_in_the_images_sidebar(self):
        self.client.force_login(User.objects.create_user("bd-add", is_staff=True))
        response = self.client.post(
            reverse(
                "worlds:xhr_upload_image",
                kwargs={"slug": self.child.slug, "kind": "additional_image"},
            ),
            {"file": png_upload("a.png"), "caption": "Harbour", "copyright": "Ada"},
        )

        self.assertRedirects(
            response, self.child.get_absolute_url(), fetch_redirect_response=False
        )
        image = self.child.wikipageimage_set.get()
        self.assertEqual((image.caption, image.image_copyright), ("Harbour", "Ada"))
        sidebar = self.client.get(
            reverse(
                "worlds:xhr_sidebar",
                kwargs={"slug": self.child.slug, "sidebar_template": "images"},
            )
        )
        self.assertEqual(sidebar.status_code, 200)
        self.assertContains(sidebar, 'alt="Harbour"')

    def test_an_upload_without_a_file_changes_nothing(self):
        """The sidebar comes back with a message (400): no image row, no copyright saved."""
        self.client.force_login(User.objects.create_user("bd-empty", is_staff=True))
        image_name = self.child.image.name
        for kind in ("page_image", "additional_image", "backdrop_image"):
            with self.subTest(kind=kind):
                response = self.client.post(
                    reverse(
                        "worlds:xhr_upload_image",
                        kwargs={"slug": self.child.slug, "kind": kind},
                    ),
                    {"file": "", "caption": "Empty", "copyright": "Ada"},
                )
                self.assertEqual(response.status_code, 400)
                self.assertTemplateUsed(response, "worlds/sidebar/images.html")
                self.assertTrue(response.context["error_message"])
                self.assertFalse(WikiPageImage.objects.exists())
                self.child.refresh_from_db()
                self.assertEqual(self.child.image.name, image_name)
                self.assertIsNone(self.child.image_copyright)
                self.assertIsNone(self.child.backdrop_copyright)


class WikiPageOpenGraphImageTests(TestCase):
    def setUp(self):
        self.world = World.objects.create(
            is_core=True, name_de="Graph", brand_name_de="Graph", slug="graph"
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

    def test_og_image_with_relative_media_url_uses_brand_domain(self):
        for media_url, pattern in (
            ("/media/", r"^https://phasesix\.org/media/\S+\.(png|jpg)$"),
            # An absolute media URL is not prefixed again.
            (
                "https://media.example.org/media/",
                r"^https://media\.example\.org/media/\S+\.(png|jpg)$",
            ),
        ):
            with self.subTest(media_url=media_url), self.settings(MEDIA_URL=media_url):
                url = self.og_image()

                self.assertRegex(url, pattern)
                self.assertEqual(url.count("://"), 1)


@override_settings(
    ALLOWED_HOSTS=["phasesix.org", "tr.test", "nx.test", "sl.test", "other.test"]
)
class BrandOpenGraphImageTests(TestCase):
    """Pages without an image of their own get the default og:image of the brand."""

    @classmethod
    def setUpTestData(cls):
        for slug, host in (
            ("tirakans-reiche", "tr.test"),
            ("nexus", "nx.test"),
            ("sternlos", "sl.test"),
            ("other", "other.test"),
        ):
            World.objects.create(
                name_de=slug,
                brand_name_de=slug,
                slug=slug,
                dns_domain_name=host,
                brand_logo="brand_logos/logo.png",
            )

    def test_each_brand_host_gets_its_default_og_image(self):
        for host, image in (
            ("phasesix.org", "phasesix.jpg"),
            ("tr.test", "tirakans-reiche.jpg"),
            ("nx.test", "nexus.jpg"),
            ("sl.test", "sternlos.jpg"),
            ("other.test", "phasesix.jpg"),
        ):
            with self.subTest(host=host):
                response = self.client.get(
                    reverse("django_registration_complete"), headers={"host": host}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.context["brand_og_image"],
                    static(f"img/og/{image}"),
                )
                match = re.search(
                    r'<meta property="og:image" content="([^"]+)"', response.text
                )
                self.assertEqual(
                    match.group(1),
                    absolute_url(static(f"img/og/{image}"), host),
                )
                with Image.open(finders.find(f"img/og/{image}")) as og_image:
                    self.assertEqual(
                        (og_image.format, og_image.size), ("JPEG", (1200, 630))
                    )


class OpenGraphPreviewTests(TestCase):
    """World and wiki page previews fall back to parent pages and the world."""

    def png(self, name):
        buffer = BytesIO()
        Image.new("RGB", (40, 30), "red").save(buffer, format="PNG")
        return SimpleUploadedFile(name, buffer.getvalue())

    def test_previews_fall_back_to_parent_pages_and_the_world(self):
        from apps.worlds.models import WorldLeadImage
        from apps.worlds.opengraph import wiki_page_opengraph, world_opengraph

        world = World.objects.create(
            is_core=True,
            name_de="Vorschau",
            brand_name_de="Vorschau",
            slug="vorschau",
            description_1_de="# Vorschau\n\nEine Welt aus [[hafen|Häfen]].",
        )
        parent = WikiPage.objects.create(
            name_de="Küste", slug="kueste", world=world, text_de="## Lage\n\nAm Meer."
        )
        page = WikiPage.objects.create(
            name_de="Hafen", slug="hafen", world=world, parent=parent, text_de=""
        )
        self.assertEqual(world_opengraph(world).description, "Eine Welt aus Häfen.")
        self.assertIsNone(world_opengraph(world).image)
        preview = wiki_page_opengraph(page)
        self.assertEqual(
            (preview.description, preview.image), ("Eine Welt aus Häfen.", None)
        )
        self.assertEqual(wiki_page_opengraph(parent).description, "Am Meer.")

        WorldLeadImage.objects.create(world=world, image=self.png("lead.png"))
        self.assertEqual(world_opengraph(world).image_alt, str(world))
        self.assertIsNotNone(wiki_page_opengraph(page).image)
        parent.image = self.png("coast.png")
        parent.save()
        self.assertEqual(wiki_page_opengraph(page).image_alt, "Küste")
        page.image = self.png("harbour.png")
        page.save()
        preview = wiki_page_opengraph(page)
        self.assertEqual(preview.image_alt, "Hafen")
        self.assertRegex(preview.image, r"\.(png|jpg)$")

        response = self.client.get(world.get_absolute_url())
        self.assertEqual(response.context["opengraph"], world_opengraph(world))


class WikiPageLeadTests(TestCase):
    def test_short_text_and_initial_follow_the_text_without_wiki_markup(self):
        long_link = "[[a-very-long-slug-" + "x" * 1000 + "|Label]]"
        for text, short, initial in (
            ("", True, False),
            ("Die Astrale Magie", True, True),
            # A wiki link counts as its label only and opens with that label.
            (long_link + " text", True, True),
            ("x" * 1000, False, True),
            ('"Es ist nun der zwoelfte Monat"', True, False),
            ("> A quoted line", True, False),
            ("**Bold** start", True, False),
        ):
            with self.subTest(text=text[:30]):
                page = WikiPage(name_de="Page", text_de=text)

                self.assertEqual(page.has_short_text, short)
                self.assertEqual(page.text_starts_with_letter, initial)

    def test_the_lead_text_is_the_first_paragraph_as_plain_text(self):
        page = WikiPage(text_de="\n  \n**Lead** with [[slug|a link]]\n\nBody")

        self.assertEqual(page.lead_text, "Lead with a link")


class WikiPageImageTagEscapingTests(TestCase):
    def setUp(self):
        self.world = World.objects.create(
            is_core=True, name_de="Escape", brand_name_de="Escape", slug="escape"
        )
        self.page = WikiPage.objects.create(
            name_de="Page",
            slug="escape-page",
            world=self.world,
            text_de=(
                'First "quoted" & <b onclick="alert(2)">line</b> {{evil|image-end}}\n\n'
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
        self.assertContains(response, 'alt="x&quot; onerror=&quot;alert(1)"', count=2)
        self.assertContains(response, 'class="img-fluid image-end"', count=1)
        self.assertContains(response, 'class="img-fluid image-start"', count=1)
        # The description is the lead as plain text, without markup or image tags.
        self.assertContains(
            response,
            '<meta property="og:description" content="First &quot;quoted&quot; &amp; line"/>',
        )
        for unsafe in ('onerror="', "onload", 'onclick="'):
            self.assertNotContains(response, unsafe)


class WikiLinkSuggestionTests(TestCase):
    """The ``[[`` suggestions list a world's active wiki pages as JSON."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("suggest-owner")
        cls.world = World.objects.create(
            is_core=True,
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

    def test_names_starting_with_the_query_come_first(self):
        # Inactive pages and pages of other worlds are left out.
        self.assertEqual(self.slugs("stadt"), ["stadtwache", "altstadt", "asgoran"])
        # Without a query, the top-level pages in their order.
        self.assertEqual(self.slugs(), ["voelker", "staedte", "stadtwache"])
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
        # Names match in every language; the label is in the active one.
        self.assertEqual(self.slugs("cities", lang="en"), ["staedte"])
        self.assertEqual(self.slugs("städte", lang="en"), ["staedte"])
        page = self.suggest("cities", lang="en").json()["pages"][0]
        self.assertEqual(page["label"], "Cities")

        for number in range(10):
            WikiPage.objects.create(
                name_de=f"Turm {number}", slug=f"turm-{number}", world=self.world
            )
        self.assertEqual(len(self.slugs("turm")), 8)

        # An inactive world is suggested only to its editors.
        self.world.is_active = False
        self.world.save()
        self.assertEqual(self.suggest().status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.slugs("stadt"), ["stadtwache", "altstadt", "asgoran"])


class InactivePageTests(TestCase):
    """An inactive wiki page is only there for who may edit its world."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.tests import make_character

        names = ("author", "member", "stranger", "page-creator")
        cls.users = {name: User.objects.create_user(f"off-{name}") for name in names}
        cls.users["staff"] = User.objects.create_user("off-staff", is_staff=True)
        cls.users["superuser"] = User.objects.create_superuser("off-superuser")
        cls.users["anonymous"] = AnonymousUser()
        cls.world = World.objects.create(
            name_de="Moor",
            slug="off-moor",
            created_by=cls.users["author"],
            visibility=World.Visibility.PUBLIC,
        )
        cls.world.members.add(cls.users["member"])
        cls.top = cls.create_page("Oben")
        cls.off = cls.create_page(
            "Verborgen",
            parent=cls.top,
            is_active=False,
            is_person=True,
            created_by=cls.users["page-creator"],
        )
        cls.child = cls.create_page(
            "Kind", parent=cls.off, text_de="Zu [[verborgen|dort]] {{geheim}}."
        )
        cls.off_top = cls.create_page("Randseite", is_active=False)
        cls.image = cls.off.wikipageimage_set.create(
            caption="Geheim", slug="geheim", image="secret.png"
        )
        cls.off.character = make_character(None, name="Person", wiki_page=cls.off)
        cls.off.save()

    @classmethod
    def create_page(cls, name, **fields):
        return WikiPage.objects.create(name_de=name, world=cls.world, **fields)

    def log_in(self, name):
        self.client.logout()
        if name != "anonymous":
            self.client.force_login(self.users[name])

    def test_only_editors_of_the_world_find_it(self):
        editors = {"author", "member", "superuser"}
        for is_core in (False, True):
            if is_core:
                World.objects.filter(pk=self.world.pk).update(is_core=True)
                editors = {"staff", "superuser"}
            page = WikiPage.objects.get(pk=self.off.pk)
            for name, user in self.users.items():
                with self.subTest(name, is_core=is_core):
                    sees = name in editors
                    found = WikiPage.objects.visible_to(user)
                    self.assertEqual(found.filter(pk=page.pk).exists(), sees)
                    self.assertTrue(found.filter(pk=self.child.pk).exists())
                    self.assertEqual(page.may_view(user), sees)
                    # The original's sheet follows the page.
                    self.assertEqual(page.character.may_view_sheet(user), sees)

    def test_pages_name_it_to_editors_only(self):
        sort_url = reverse(
            "worlds:xhr_wiki_page_sort_sidebar",
            kwargs={"slug": self.top.slug, "sidebar_template": "sort_sub_pages"},
        )
        urls = {
            "world": self.world.get_absolute_url(),
            "parent": self.top.get_absolute_url(),
            "child": self.child.get_absolute_url(),
            "sort": sort_url,
            "links": reverse(
                "worlds:xhr_sidebar",
                kwargs={"slug": self.top.slug, "sidebar_template": "links"},
            ),
        }
        for user, sees in (("stranger", False), ("author", True)):
            self.log_in(user)
            self.assertEqual(
                self.client.get(self.off.get_absolute_url()).status_code,
                200 if sees else 404,
            )
            for name, url in urls.items():
                with self.subTest(name, user=user):
                    html = self.client.get(url).content.decode()
                    named = "Verborgen" in html or "Randseite" in html
                    self.assertEqual(named, sees)
        self.log_in("stranger")
        upload = reverse(
            "worlds:xhr_upload_image", kwargs={"slug": self.off.slug, "kind": "image"}
        )
        self.assertEqual(self.client.post(upload).status_code, 404)

    def test_a_subpage_leaves_it_out(self):
        """The link, the picture, the image, the backdrop and the search's context."""
        from apps.rules.models import Foe
        from apps.rules.templatetags.rules_extras import replace_wiki_tags
        from apps.search.registry import get
        from apps.worlds.opengraph import wiki_page_images

        pages = WikiPage.objects.all()
        pages.filter(pk=self.top.pk).update(image="top.png")
        pages.filter(pk=self.off.pk).update(image="off.png", backdrop_image="off.png")
        child = pages.get(pk=self.child.pk)
        self.assertEqual(child.active_parent, self.top)
        self.assertEqual(child.get_image()["image"].name, "top.png")
        self.assertIsNone(child.get_backdrop_image_source())
        self.assertEqual(
            [page for page, _field, _alt in wiki_page_images(child)], [child, self.top]
        )
        self.assertEqual(get("wiki").document(child)["context"], "Moor › Oben")
        self.assertEqual(replace_wiki_tags(child.text_de, self.world), "Zu dort .")
        with patch("apps.rules.templatetags.rules_extras.get_thumbnail"):
            for page, shows in ((child, False), (self.off, True)):
                html = replace_wiki_tags("{{geheim}}", self.world, page)
                self.assertEqual("secret.png" in html, shows)
        self.assertIsNone(Foe(wiki_page=self.off).linked_page)
        self.assertEqual(Foe(wiki_page=child).linked_page, child)
        # Parents that name each other end the search for an active one.
        WikiPage.objects.filter(pk=self.off.pk).update(parent=self.off_top)
        WikiPage.objects.filter(pk=self.off_top.pk).update(parent=self.off)
        self.assertIsNone(WikiPage.objects.get(pk=self.child.pk).active_parent)


class OwnWorldTests(TestCase):
    """A user's world: seen by its authors and through its campaigns, listed
    once published."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.plots.models import Plot
        from apps.rules.models import Extension, Lineage

        cls.gm = User.objects.create_user("own-gm")
        cls.player = User.objects.create_user("own-player")
        cls.stranger = User.objects.create_user("own-stranger")
        cls.admin = User.objects.create_superuser("own-admin")
        generic = Extension.objects.create(
            name_de="Phase Six", identifier="own-generic", type="w"
        )
        core_extension = Extension.objects.create(
            name_de="Kern", identifier="own-core", type="w"
        )
        epoch = Extension.objects.create(
            name_de="Moderne", identifier="own-epoch", type="e"
        )
        cls.core = World.objects.create(
            is_core=True,
            is_showcase=True,
            name_de="Kernwelt",
            brand_name_de="Kern",
            slug="kernwelt",
            extension=core_extension,
        )
        cls.own = World.objects.create(
            name_de="Eigenwelt",
            brand_name_de="Eigen",
            slug="eigenwelt",
            created_by=cls.gm,
        )
        cls.other = World.objects.create(
            name_de="Fremdwelt", brand_name_de="Fremd", slug="fremdwelt"
        )
        currency_map = CurrencyMap.objects.create(name="Coins")
        common = {
            "epoch_extension": epoch,
            "currency_map": currency_map,
            "visibility": Campaign.Visibility.PARTICIPANTS,
        }
        cls.campaign = Campaign.objects.create(
            name="Eigen",
            created_by=cls.gm,
            world_extension=generic,
            world=cls.own,
            **common,
        )
        cls.other_campaign = Campaign.objects.create(
            name="Fremd",
            created_by=cls.stranger,
            world_extension=generic,
            world=cls.other,
            **common,
        )
        cls.core_campaign = Campaign.objects.create(
            name="Kern", created_by=cls.gm, world_extension=core_extension, **common
        )
        character = {
            "pronoun": Pronoun.objects.create(nominative_de="sie", dative_de="ihr"),
            "lineage": Lineage.objects.create(name_de="Mensch"),
            "currency_map": currency_map,
        }
        cls.pc = Character.objects.create(
            name="Held", created_by=cls.player, campaign=cls.campaign, **character
        )
        plot = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": epoch,
            "created_by": cls.gm,
        }
        cls.plot = Plot.objects.create(
            name="Plot", campaign=cls.campaign, world_extension=generic, **plot
        )
        cls.npc = Character.objects.create(name="Schurke", plot=cls.plot, **character)
        cls.master = Plot.objects.create(
            name="Meister", world_extension=core_extension, **plot
        )
        cls.loner = Character.objects.create(
            name="Wanderer", created_by=cls.player, **character
        )
        cls.loner.extensions.add(core_extension)
        cls.page = WikiPage.objects.create(name_de="Hafen", slug="hafen", world=cls.own)
        WikiPage.objects.create(name_de="Markt", slug="markt", world=cls.other)
        WikiPage.objects.create(name_de="Burg", slug="burg", world=cls.core)

    def visible(self, user):
        return set(World.objects.visible_to(user).values_list("slug", flat=True))

    def test_the_world_list_shows_showcase_worlds_and_published_ones_only(self):
        self.client.force_login(self.gm)
        list_url = reverse("worlds:list")
        response = self.client.get(list_url)
        self.assertEqual(list(response.context["object_list"]), [self.core])
        self.assertEqual(list(response.context["community_worlds"]), [])

        # A published showcase world is listed once, among the showcase worlds.
        self.own.visibility = World.Visibility.PUBLIC
        self.own.is_showcase = True
        self.own.save()
        response = self.client.get(list_url)
        self.assertCountEqual(response.context["object_list"], [self.core, self.own])
        self.assertEqual(list(response.context["community_worlds"]), [])
        # Made private, a user's world leaves the showcase; a core world stays
        # whatever its visibility.
        World.objects.filter(pk=self.own.pk).update(visibility=World.Visibility.PRIVATE)
        self.assertEqual(self.core.visibility, World.Visibility.PRIVATE)
        self.assertEqual(list(World.objects.showcase()), [self.core])
        World.objects.filter(pk=self.own.pk).update(visibility=World.Visibility.PUBLIC)

        # Master worlds are active and have their own world extension.
        World.objects.filter(pk__in=[self.core.pk, self.own.pk]).update(
            is_master_world=True
        )
        self.assertEqual(list(World.objects.master()), [self.core])
        World.objects.filter(pk=self.core.pk).update(is_active=False)
        self.assertEqual(list(World.objects.master()), [])
        self.assertEqual(list(World.objects.showcase()), [self.own])

    def test_strangers_do_not_find_the_world_or_its_pages(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertEqual(self.visible(self.gm), {"kernwelt", "eigenwelt"})
        self.assertEqual(self.visible(self.player), {"kernwelt", "eigenwelt"})
        self.assertEqual(self.visible(self.stranger), {"kernwelt", "fremdwelt"})
        self.assertEqual(self.visible(AnonymousUser()), {"kernwelt"})
        self.assertIn("eigenwelt", self.visible(self.admin))
        urls = (
            self.own.get_absolute_url(),
            self.page.get_absolute_url(),
            reverse(
                "world:xhr_wiki_link_suggestions", kwargs={"world_slug": "eigenwelt"}
            ),
        )
        for user, status in ((self.stranger, 404), (self.player, 200)):
            self.client.force_login(user)
            for url in urls:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, status)

        # A world-viewable campaign shows its world to everyone.
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        self.assertIn("eigenwelt", self.visible(AnonymousUser()))
        self.assertIn("eigenwelt", self.visible(self.stranger))

    def test_authors_edit_the_world_and_only_its_creator_manages_it(self):
        from django.contrib.auth.models import AnonymousUser

        from apps.campaigns.own_worlds import own_worlds

        staff = User.objects.create_user("own-staff", is_staff=True)
        self.own.members.add(self.player)
        cases = (
            (self.gm, True, True),
            (self.player, True, False),
            (self.stranger, False, False),
            (staff, False, False),
            (AnonymousUser(), False, False),
            (self.admin, True, True),
        )
        for user, edit, manage in cases:
            with self.subTest(user=str(user)):
                self.assertEqual(self.own.may_edit(user), edit)
                self.assertEqual(self.page.may_edit(user), edit)
                self.assertEqual(self.own.may_manage(user), manage)
        # Core worlds are edited by staff, and managed by nobody.
        self.assertTrue(self.core.may_edit(staff))
        self.assertFalse(self.core.may_edit(self.gm))
        self.assertFalse(self.core.may_manage(self.admin))
        # Members see the world and set their campaigns in it.
        self.assertIn("eigenwelt", self.visible(self.player))
        self.assertEqual(list(own_worlds(self.player)), [self.own])

    def test_a_published_world_is_listed_for_everyone(self):
        from django.contrib.auth.models import AnonymousUser

        list_url = reverse("worlds:list")
        self.assertNotIn(
            self.own, self.client.get(list_url).context["community_worlds"]
        )
        # The cards name the campaigns (with their plots) the viewer may see.
        card = World.objects.for_cards(self.gm).get(pk=self.own.pk)
        self.assertEqual((card.listed_campaigns, card.page_count), ([self.campaign], 1))
        self.client.force_login(self.stranger)
        profile = self.client.get(self.gm.profile.get_absolute_url())
        self.assertEqual(list(profile.context["worlds"]), [])

        self.own.visibility = World.Visibility.PUBLIC
        self.own.save()

        self.assertIn("eigenwelt", self.visible(AnonymousUser()))
        self.assertEqual(
            list(self.client.get(list_url).context["community_worlds"]), [self.own]
        )
        profile = self.client.get(self.gm.profile.get_absolute_url())
        self.assertEqual(list(profile.context["worlds"]), [self.own])
        # The participants-only campaign stays hidden from the stranger.
        self.assertEqual(profile.context["worlds"][0].listed_campaigns, [])
        # Its creator sets the visibility; a member's settings form has none.
        self.own.members.add(self.player)
        self.client.force_login(self.player)
        settings_url = reverse(
            "worlds:xhr_world_settings", kwargs={"slug": "eigenwelt"}
        )
        response = self.client.get(settings_url)
        self.assertNotIn("visibility", response.context["form"].fields)
        # Every author writes the image prompt, kept as one text for both languages.
        self.client.post(
            settings_url,
            {
                "name": "Eigenwelt",
                "visibility": "private",
                "image_prompt": "Ink, teal.",
            },
        )
        self.own.refresh_from_db()
        self.assertEqual(self.own.visibility, World.Visibility.PUBLIC)
        self.assertEqual(self.own.image_prompt, "Ink, teal.")
        self.assertEqual(
            self.client.get(settings_url).context["form"].initial["image_prompt"],
            "Ink, teal.",
        )

    def test_staff_promote_a_world_to_a_master_world_with_its_campaigns(self):
        staff = User.objects.create_user("own-curator", is_staff=True)
        promote = reverse(
            "worlds:xhr_promote_master_world", kwargs={"slug": "eigenwelt"}
        )
        showcase = reverse("worlds:xhr_toggle_showcase", kwargs={"slug": "eigenwelt"})
        generic = self.campaign.world_extension
        self.npc.extensions.set([generic, self.campaign.epoch_extension])
        self.client.force_login(self.gm)
        self.assertEqual(self.client.post(promote).status_code, 403)
        self.assertEqual(self.client.post(showcase).status_code, 403)
        # Staff find a private world of others as anyone does: not at all.
        self.client.force_login(staff)
        self.assertEqual(self.client.get(promote).status_code, 404)

        World.objects.filter(pk=self.own.pk).update(
            visibility=World.Visibility.PUBLIC, created_for_campaign=True
        )
        response = self.client.get(promote)
        self.assertEqual(list(response.context["campaigns"]), [self.campaign])
        self.client.post(promote)
        self.own.refresh_from_db()
        extension = self.own.extension
        self.assertEqual(
            (extension.type, extension.is_active, extension.name_de),
            ("w", True, "Eigenwelt"),
        )
        self.assertEqual(
            (self.own.is_master_world, self.own.created_for_campaign), (True, False)
        )
        self.assertIn(self.own, World.objects.master())
        self.campaign.refresh_from_db()
        self.plot.refresh_from_db()
        self.assertEqual(self.campaign.world_extension, extension)
        self.assertEqual(self.plot.world_extension, extension)
        for character in (self.pc, self.npc):
            with self.subTest(character=character.name):
                extensions = set(character.extensions.all())
                self.assertIn(extension, extensions)
                self.assertNotIn(generic, extensions)
        self.assertIn(self.campaign.epoch_extension, self.npc.extensions.all())
        # A master world is promoted once.
        self.assertEqual(self.client.post(promote).status_code, 404)

        self.client.post(showcase)
        self.assertIn(self.own, World.objects.showcase())
        self.client.post(showcase)
        self.assertNotIn(self.own, World.objects.showcase())

    def test_making_a_used_world_private_asks_first(self):
        from apps.campaigns.models import Campaign

        World.objects.filter(pk=self.own.pk).update(visibility=World.Visibility.PUBLIC)
        guest = Campaign.objects.create(
            name="Gast",
            created_by=self.stranger,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
            world=self.own,
        )
        settings_url = reverse(
            "worlds:xhr_world_settings", kwargs={"slug": "eigenwelt"}
        )
        data = {"name": "Eigenwelt", "visibility": "private"}
        self.client.force_login(self.gm)
        response = self.client.post(settings_url, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["private_warning"],
            {"master_plots": [], "campaigns": [guest]},
        )
        self.own.refresh_from_db()
        self.assertEqual(self.own.visibility, World.Visibility.PUBLIC)

        response = self.client.post(settings_url, data | {"confirm_private": "1"})
        self.assertEqual(response.status_code, 302)
        self.own.refresh_from_db()
        self.assertEqual(self.own.visibility, World.Visibility.PRIVATE)

    def test_the_invite_link_makes_authors_and_the_creator_removes_them(self):
        url = self.own.get_invite_url()
        self.assertEqual(self.client.get(url).status_code, 302)  # to the login
        self.client.force_login(self.stranger)
        wrong = reverse("worlds:join", kwargs={"slug": "eigenwelt", "token": "x"})
        self.assertEqual(self.client.get(wrong).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url)
        self.assertTrue(self.own.is_member(self.stranger))
        self.assertTrue(self.own.may_edit(self.stranger))

        remove = reverse("worlds:xhr_remove_member", kwargs={"slug": "eigenwelt"})
        self.own.members.add(self.player)
        # A member may not remove another one, but may leave.
        response = self.client.post(remove, {"user": self.player.pk})
        self.assertEqual(response.status_code, 403)
        self.client.post(remove, {"user": self.stranger.pk})
        self.assertFalse(self.own.is_member(self.stranger))
        self.client.force_login(self.gm)
        self.client.post(remove, {"user": self.player.pk})
        self.assertFalse(self.own.is_member(self.player))

        # A new link revokes the old one; only the creator renews it.
        renew = reverse("worlds:xhr_renew_invite", kwargs={"slug": "eigenwelt"})
        self.client.post(renew)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.player)
        self.assertEqual(self.client.post(renew).status_code, 403)

    def test_a_new_world_starts_with_the_kickoff_wizard(self):
        from django.utils import translation

        self.client.force_login(self.stranger)
        response = self.client.post(
            reverse("worlds:create"), {"name": "Nebelreich"}, HTTP_HX_REQUEST="true"
        )
        world = World.objects.get(name_de="Nebelreich")
        self.assertEqual(response["HX-Redirect"], world.get_absolute_url())
        self.assertEqual(
            (world.created_by, world.visibility, world.is_core),
            (self.stranger, World.Visibility.PRIVATE, False),
        )
        self.assertTrue(world.needs_kickoff)
        self.assertIn("kickoff_form", self.client.get(world.get_absolute_url()).context)
        kickoff = reverse("worlds:kickoff", kwargs={"slug": world.slug})
        response = self.client.post(kickoff, {"name": "Nebelreich"})
        self.assertTrue(response.context["kickoff_form"].non_field_errors())

        world.visibility = World.Visibility.PUBLIC
        world.save()
        self.client.force_login(self.player)
        self.assertNotIn(
            "kickoff_form", self.client.get(world.get_absolute_url()).context
        )
        self.assertEqual(self.client.post(kickoff, {"name": "X"}).status_code, 403)

        self.client.force_login(self.stranger)
        with translation.override("en"):
            self.client.post(
                kickoff,
                {
                    "name": "Nebelreich",
                    "description": "Fog hides everything.",
                    "place_0_name": "Graufurt",
                    "place_0_text": "A ford in the fog.",
                    "person_0_name": "Die Nebelkönigin",
                },
                HTTP_ACCEPT_LANGUAGE="en",
            )
        world.refresh_from_db()
        self.assertEqual(world.description_1_en, "Fog hides everything.")
        pages = {page.name_de: page for page in world.wikipage_set.all()}
        self.assertEqual(
            set(pages), {"Orte", "Graufurt", "Personen", "Die Nebelkönigin"}
        )
        self.assertEqual(pages["Graufurt"].parent, pages["Orte"])
        self.assertEqual(pages["Graufurt"].text_en, "A ford in the fog.")
        self.assertEqual(pages["Orte"].name_en, "Places")
        self.assertTrue(pages["Die Nebelkönigin"].text_de)
        self.assertFalse(world.needs_kickoff)
        self.assertEqual(self.client.post(kickoff, {"name": "X"}).status_code, 409)

    def test_link_search_lists_pages_of_visible_worlds_with_or_without_a_query(self):
        self.client.force_login(self.stranger)
        for world, query, expected in [
            ("fremdwelt", None, {"Markt"}),
            ("fremdwelt", "mar", {"Markt"}),
            ("fremdwelt", "xyz", set()),
            # The game master's own world is hidden from the stranger.
            ("eigenwelt", None, set()),
        ]:
            with self.subTest(world=world, query=query):
                response = self.client.get(
                    reverse("worlds:xhr_search_links", args=[world]),
                    {"q": query} if query else {},
                )
                self.assertEqual(
                    {page.name for page in response.context["pages"]}, expected
                )

    def test_campaigns_plots_and_characters_resolve_their_world(self):
        from apps.worlds import resolve
        from apps.worlds.wiki_links import WikiLinks

        self.assertEqual(resolve.campaign_world(self.campaign), self.own)
        self.assertEqual(resolve.campaign_world(self.core_campaign), self.core)
        self.assertEqual(resolve.plot_world(self.plot), self.own)
        self.assertEqual(resolve.plot_world(self.master), self.core)
        self.assertEqual(resolve.character_world(self.pc), self.own)
        self.assertEqual(resolve.character_world(self.npc), self.own)
        self.assertEqual(resolve.character_world(self.loner), self.core)
        # Wiki links of a plot or NPC stay in the campaign's own world.
        html = WikiLinks.for_plot(self.plot).replace("[[hafen|H]] [[markt|M]]")
        self.assertEqual(html, f'<a href="{self.page.get_absolute_url()}">H</a> M')
        html = WikiLinks.for_character(self.npc).replace("[[hafen|H]]")
        self.assertIn(self.page.get_absolute_url(), html)


class ChronicleTests(TestCase):
    """Masters told on their world's page: player texts only, published ones."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.plots.models import (
            Handout,
            Location,
            Plot,
            PlotElementNpc,
        )
        from apps.rules.models import Extension, Lineage

        cls.staff = User.objects.create_user("chronicle-staff", is_staff=True)
        cls.gm = User.objects.create_user("chronicle-gm")
        cls.stranger = User.objects.create_user("chronicle-stranger")
        cls.admin = User.objects.create_superuser("chronicle-admin")
        cls.extension = Extension.objects.create(
            name_de="Chronikwelt", identifier="chronicle-world", type="w"
        )
        other_extension = Extension.objects.create(
            name_de="Andere", identifier="chronicle-other", type="w"
        )
        generic = Extension.objects.create(
            name_de="Phase Six", identifier="chronicle-generic", type="w"
        )
        cls.epoch = Extension.objects.create(
            name_de="Sturmzeit", identifier="chronicle-epoch", type="e"
        )
        cls.world = World.objects.create(
            is_core=True,
            name_de="Chronikwelt",
            brand_name_de="Chronik",
            slug="chronikwelt",
            extension=cls.extension,
        )
        cls.other_world = World.objects.create(
            is_core=True,
            name_de="Anderwelt",
            brand_name_de="Anders",
            slug="anderwelt",
            extension=other_extension,
        )
        cls.default_world = World.objects.create(
            is_default=True,
            is_active=True,
            name_de="Phase Six",
            brand_name_de="Phase Six",
            slug="phase-six-chronicle",
            extension=generic,
        )
        cls.own_world = World.objects.create(
            is_core=False,
            name_de="Eigenwelt",
            brand_name_de="Eigen",
            slug="chronik-eigenwelt",
            created_by=cls.gm,
        )
        WikiPage.objects.create(name_de="Hafen", slug="hafen", world=cls.world)
        plot = {
            "epoch_extension": cls.epoch,
            "created_by": cls.staff,
            "is_homebrew": False,
        }
        cls.master = Plot.objects.create(
            name="Die Flut",
            player_abstract="Die Flut kam über [[hafen|den Hafen]].",
            gm_description="GM-BESCHREIBUNG",
            world_extension=cls.extension,
            **plot,
        )
        chapter = cls.master.plotelement_set.create(
            name="Das Wasser steigt",
            player_summary="SPIELER-KAPITEL",
            gm_notes="GM-NOTIZ-KAPITEL",
            ordering=0,
        )
        scene = cls.master.plotelement_set.create(
            name="Am Kai",
            parent=chapter,
            player_summary="SPIELER-SZENE",
            gm_notes="GM-NOTIZ-SZENE",
        )
        chapter.locations.add(
            Location.objects.create(
                plot=cls.master, name="Leuchtturm", description="Hoch und weiß."
            )
        )
        scene.handouts.add(
            Handout.objects.create(plot=cls.master, name="Brief", description="Siegel.")
        )
        # A location in no scene.
        Location.objects.create(
            plot=cls.master, name="GM-VERSTECK", description="Nur für GMs."
        )
        currency_map = CurrencyMap.objects.create(name="Chronicle coins")
        npc = Character.objects.create(
            name="GM-SCHURKE",
            plot=cls.master,
            pronoun=Pronoun.objects.create(nominative_de="er", dative_de="ihm"),
            lineage=Lineage.objects.create(name_de="Mensch"),
            currency_map=currency_map,
        )
        PlotElementNpc.objects.create(plotelement=scene, character=npc, is_visible=True)
        cls.private = Plot.objects.create(
            name="Geheimer Meister",
            player_abstract="",
            gm_description="",
            world_extension=cls.extension,
            **{**plot, "created_by": cls.gm, "is_homebrew": True},
        )
        cls.foreign = Plot.objects.create(
            name="Fremder Meister",
            player_abstract="",
            gm_description="",
            world_extension=other_extension,
            **plot,
        )
        cls.generic_master = Plot.objects.create(
            name="Eigener Meister",
            player_abstract="",
            gm_description="",
            world_extension=generic,
            **plot,
        )
        campaign = Campaign.objects.create(
            name="Laufend",
            created_by=cls.gm,
            world_extension=cls.extension,
            epoch_extension=cls.epoch,
            currency_map=currency_map,
            visibility=Campaign.Visibility.PUBLIC,
        )
        Plot.objects.create(
            name="Kampagnenplot",
            player_abstract="",
            gm_description="",
            world_extension=cls.extension,
            campaign=campaign,
            **plot,
        )

    def chronicle_url(self, plot, world=None):
        return reverse(
            "world:chronicle",
            kwargs={"world_slug": (world or self.world).slug, "pk": plot.pk},
        )

    def test_a_private_master_is_listed_for_its_owner_and_staff_only(self):
        for user, listed in (
            (self.gm, True),
            (self.staff, True),
            (self.stranger, False),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.world.get_absolute_url())
                # Neither other worlds' masters nor campaign plots are listed.
                self.assertCountEqual(
                    response.context["chronicles"],
                    [self.master, self.private] if listed else [self.master],
                )
                status = self.client.get(self.chronicle_url(self.private)).status_code
                self.assertEqual(status, 200 if listed else 404)

    def test_the_index_shows_a_masters_scope_and_no_order_without_one(self):
        from apps.plots.models import Plot

        Plot.objects.filter(pk=self.master.pk).update(
            complexity=2, sessions_min=3, sessions_max=5
        )
        response = self.client.get(self.world.get_absolute_url())
        self.assertContains(
            response, 'class="plot-scope-line chronicle-index-scope"', count=1
        )
        self.assertContains(response, "plot-scope-complexity", count=1)
        self.assertContains(response, "plot-scope-length", count=1)
        # No plot has a place in the suggested order: no numeral, no hint.
        self.assertFalse(response.context["chronicles_ordered"])
        self.assertFalse(response.context["chronicles_optional"])
        self.assertEqual(
            [plot.play_rank for plot in response.context["chronicles"]], [None]
        )
        self.assertNotContains(response, "plot-order-numeral")

    def test_the_rank_counts_only_the_plots_the_visitor_sees(self):
        from apps.plots.models import Plot

        later = Plot.objects.create(
            name="Nach der Flut",
            player_abstract="",
            gm_description="",
            world_extension=self.extension,
            epoch_extension=self.epoch,
            created_by=self.staff,
            is_homebrew=False,
        )
        # The private master comes between the two public ones; a newer
        # master without a place follows them.
        for plot, play_order in ((self.master, 10), (self.private, 20), (later, 30)):
            Plot.objects.filter(pk=plot.pk).update(play_order=play_order)
        Plot.objects.create(
            name="Ohne Platz",
            player_abstract="",
            gm_description="",
            world_extension=self.extension,
            epoch_extension=self.epoch,
            created_by=self.staff,
            is_homebrew=False,
        )
        for user, expected in (
            (
                self.stranger,
                [("Die Flut", 1), ("Nach der Flut", 2), ("Ohne Platz", None)],
            ),
            (
                self.gm,
                [
                    ("Die Flut", 1),
                    ("Geheimer Meister", 2),
                    ("Nach der Flut", 3),
                    ("Ohne Platz", None),
                ],
            ),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.world.get_absolute_url())
                chronicles = response.context["chronicles"]
                self.assertEqual(
                    [(plot.name, plot.play_rank) for plot in chronicles], expected
                )
                self.assertTrue(response.context["chronicles_ordered"])
                # The card shows the rank as a numeral, never the stored number.
                self.assertContains(
                    response, 'class="plot-order-numeral"', count=len(expected) - 1
                )
                self.assertContains(response, '<span aria-hidden="true">II</span>')
                # The plot without a place is optional: a ◇ instead of a numeral.
                self.assertTrue(response.context["chronicles_optional"])
                self.assertContains(
                    response, 'class="plot-order-numeral is-optional"', count=1
                )

    def test_wiki_links_resolve_to_the_world(self):
        response = self.client.get(self.chronicle_url(self.master))

        page_url = reverse(
            "world:wiki_page", kwargs={"world_slug": "chronikwelt", "slug": "hafen"}
        )
        self.assertContains(response, f'<a href="{page_url}">den Hafen</a>', html=True)
        # The chronicle tells the chapters and scenes with their material; the
        # GM texts and NPCs wait behind spoilers (chronicle.may_see_spoilers),
        # the held material is never shown.
        chronicle = response.context["chronicle"]
        self.assertEqual(
            [chapter.name for chapter in chronicle.chapters], ["Das Wasser steigt"]
        )
        self.assertEqual(chronicle.chapters[0].chapter_numeral, "I")
        self.assertEqual(
            [scene.name for scene in chronicle.chapters[0].scenes], ["Am Kai"]
        )
        self.assertEqual(
            [location.name for location in chronicle.locations], ["Leuchtturm"]
        )
        self.assertEqual([handout.name for handout in chronicle.handouts], ["Brief"])
        for text in ("SPIELER-KAPITEL", "SPIELER-SZENE", "Hoch und weiß."):
            self.assertContains(response, text)
        self.assertContains(
            response, '<details class="story-seal" data-chronicle-spoiler>', count=3
        )
        self.assertNotContains(response, "data-chronicle-spoiler open")
        self.assertNotContains(response, "GM-VERSTECK")
        # Masters of other worlds are told only on their own world.
        self.assertEqual(
            self.client.get(self.chronicle_url(self.foreign)).status_code, 404
        )
        response = self.client.get(self.chronicle_url(self.foreign, self.other_world))
        self.assertEqual(response.status_code, 200)

    def test_the_adopt_url_carries_the_epoch_and_extensions(self):
        from apps.rules.models import Extension

        extra = Extension.objects.create(
            name_de="Magie", identifier="chronicle-magic", type="x"
        )
        self.master.extensions.add(extra)

        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.extension.pk, "epoch_pk": self.epoch.pk},
        )
        self.assertEqual(
            self.master.get_adopt_url(),
            f"{url}?plot_pk={self.master.pk}&extensions={extra.pk}",
        )

    def test_the_world_tabs_lead_to_the_chronicles(self):
        from apps.plots.chronicle import world_chronicles

        page = WikiPage.objects.get(slug="hafen")

        response = self.client.get(page.get_absolute_url())
        self.assertContains(response, f"{self.world.get_absolute_url()}#chronicles")
        response = self.client.get(self.other_world.get_absolute_url())
        self.assertContains(response, "#chronicles")
        self.client.force_login(self.gm)
        response = self.client.get(self.own_world.get_absolute_url())
        self.assertNotContains(response, "#chronicles")
        # Own worlds and the default world, whose generic extension the own
        # worlds' campaigns share, have no chronicles.
        self.client.force_login(self.admin)
        self.assertFalse(world_chronicles(self.own_world, self.admin).exists())
        url = self.chronicle_url(self.generic_master, self.default_world)
        self.assertEqual(self.client.get(url).status_code, 404)


class WikiPageCharacterCardTests(TestCase):
    """Embedded character cards name a participants-only campaign only to
    who may view it (``CampaignQuerySet.viewable_by``)."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.knowledge.tests.utils import create_campaign, create_user
        from apps.worlds.models import WikiPageEmbedding

        cls.gm = create_user("card-gm")
        cls.member = create_user("card-member")
        cls.other = create_user("card-other")
        cls.staff = create_user("card-staff", is_staff=True, is_superuser=True)
        world = World.objects.create(
            is_core=True, name_de="Cards", brand_name_de="Cards", slug="cards"
        )
        cls.page = WikiPage.objects.create(name_de="Heroes", slug="heroes", world=world)
        for name, visibility in (
            ("Hidden", Campaign.Visibility.PARTICIPANTS),
            ("Open", Campaign.Visibility.PUBLIC),
        ):
            campaign = create_campaign(name, gm=cls.gm, players=[cls.member])
            campaign.visibility = visibility
            campaign.save()
            character = campaign.character_set.get()
            character.extensions.add(campaign.epoch_extension)
            WikiPageEmbedding.objects.create(wiki_page=cls.page, character=character)

    def test_participants_see_their_campaign_names_others_do_not(self):
        url = reverse(
            "worlds:wiki_page",
            kwargs={"world_slug": self.page.world.slug, "slug": self.page.slug},
        )
        for label, viewer, hidden in (
            ("game master", self.gm, True),
            ("player", self.member, True),
            ("other user", self.other, False),
            ("staff", self.staff, False),
            ("anonymous", None, False),
        ):
            with self.subTest(viewer=label):
                self.client.logout()
                if viewer is not None:
                    self.client.force_login(viewer)
                response = self.client.get(url)
                self.assertContains(response, "<small>Open</small>", html=True)
                self.assertContains(
                    response, "<small>Hidden</small>", count=int(hidden), html=True
                )


class PersonLinkTests(TestCase):
    """A page links only its own original, a world only its own persons page."""

    def test_links_across_pages_and_worlds_are_refused(self):
        from apps.characters.tests import make_character

        worlds = [
            World.objects.create(name_de=slug, slug=slug)
            for slug in ("links-a", "links-b")
        ]
        page, other = [
            WikiPage.objects.create(name_de="Seite", slug=world.slug, world=world)
            for world in worlds
        ]
        author = User.objects.create_user("links-author")
        for character in (
            make_character(None, name="Fremd", wiki_page=other),
            make_character(author, name="Kopie", wiki_page=page),
            make_character(None, name="Ohne"),
        ):
            page.character = character
            with self.subTest(character=str(character)):
                self.assertRaises(ValidationError, page.save)
        page.character = make_character(None, name="Original", wiki_page=page)
        page.save()

        world = worlds[0]
        world.persons_page = other
        self.assertRaises(ValidationError, world.save)
        world.persons_page = page
        world.save()
        # The persons page stays in its world.
        page.world = worlds[1]
        self.assertRaises(ValidationError, page.full_clean)


class WikiPageContentsTests(TestCase):
    """A wiki page's headings have anchors, which its table of contents links."""

    def test_the_contents_link_the_two_upper_heading_levels(self):
        world = World.objects.create(name_de="Inhalt", slug="inhalt", is_core=True)
        page = WikiPage.objects.create(
            name_de="Reiche",
            slug="reiche",
            world=world,
            text_de="## Die [[reiche|Reiche]] & Völker\n\n### Orks\n\n#### Tief\n\n## Orks",
        )
        html = self.client.get(page.get_absolute_url()).content.decode()
        for anchor, title in (
            ("section-die-reiche-volker", "Die Reiche &amp; Völker"),
            ("section-orks", "Orks"),
            ("section-orks-2", "Orks"),
        ):
            self.assertEqual(html.count(f'id="{anchor}"'), 1)
            self.assertIn(f'href="#{anchor}">{title}</a>', html)
        self.assertIn('id="section-tief"', html)
        self.assertNotIn('href="#section-tief"', html)

        # One heading needs no contents.
        WikiPage.objects.filter(pk=page.pk).update(text_de="## Orks")
        html = self.client.get(page.get_absolute_url()).content.decode()
        self.assertNotIn("wiki-article-contents", html)

        # The subpages are listed once, with a text and without one.
        WikiPage.objects.create(name_de="Kind", slug="kind", world=world, parent=page)
        for text in ("## Orks", ""):
            WikiPage.objects.filter(pk=page.pk).update(text_de=text)
            with self.subTest(text=text):
                response = self.client.get(page.get_absolute_url())
                self.assertContains(response, 'class="wiki-page-index mt-5"', count=1)

        # The world's page does the same with its descriptions, taken together.
        for texts in (("## Norden", "## Süden"), ("", "")):
            World.objects.filter(pk=world.pk).update(
                description_1_de=texts[0], description_2_de=texts[1]
            )
            with self.subTest(texts=texts):
                response = self.client.get(world.get_absolute_url())
                self.assertContains(response, 'class="wiki-page-index mt-5"', count=1)
                for anchor in ("section-norden", "section-suden"):
                    for link in (f'id="{anchor}"', f'href="#{anchor}"'):
                        self.assertContains(response, link, count=1 if texts[0] else 0)

        # Equal headings in different descriptions get different anchors.
        World.objects.filter(pk=world.pk).update(
            description_1_de="## Norden", description_2_de="## Norden"
        )
        response = self.client.get(world.get_absolute_url())
        for anchor in ("section-norden", "section-norden-2"):
            for link in (f'id="{anchor}"', f'href="#{anchor}"'):
                self.assertContains(response, link, count=1)

    def test_a_text_names_the_language_it_is_written_in(self):
        world = World.objects.create(name_de="Sprache", slug="sprache", is_core=True)
        page = WikiPage.objects.create(
            name_de="Seite", slug="seite", world=world, text_de="Ein Text."
        )
        for text_en, language in (("", "de"), ("A text.", "en")):
            WikiPage.objects.filter(pk=page.pk).update(text_en=text_en)
            with self.subTest(text_en=text_en):
                response = self.client.get(
                    page.get_absolute_url(), headers={"accept-language": "en"}
                )
                self.assertContains(response, f'has-initial" lang="{language}"')

        # Without a text there is no language to name.
        WikiPage.objects.create(name_de="Kind", slug="kind", world=world, parent=page)
        WikiPage.objects.filter(pk=page.pk).update(text_de="", text_en="")
        for obj, text in ((page, "wiki-text"), (world, "world-text")):
            with self.subTest(without_text=text):
                response = self.client.get(obj.get_absolute_url())
                self.assertContains(response, f'class="{text} clearfix')
                self.assertNotContains(response, 'lang="None"')

        # A world's descriptions fall back one by one.
        World.objects.filter(pk=world.pk).update(
            description_1_de="Eins.",
            description_2_de="Zwei.",
            description_2_en="Two.",
            description_3_de="Drei.",
        )
        for active, first, second in (("en", "de", "en"), ("de", "de", None)):
            with self.subTest(active=active):
                html = self.client.get(
                    world.get_absolute_url(), headers={"accept-language": active}
                ).content.decode()
                self.assertIn(f'<div class="world-text clearfix" lang="{first}">', html)
                self.assertEqual(html.count('<div lang="'), 1 if second else 0)
                if second:
                    self.assertInHTML(f'<div lang="{second}"><p>Two.</p></div>', html)


class WikiPageSpellEmbeddingTests(TestCase):
    """A wiki page's embedded spell origin lists the origin's canon spells in
    the page's world, never homebrew or another world's."""

    def test_the_embedding_lists_the_worlds_canon_spells(self):
        from apps.magic.models import BaseSpell, SpellOrigin, SpellType, SpellVariant
        from apps.rules.models import Attribute
        from apps.worlds.models import WikiPageEmbedding

        world_extension = Extension.objects.create(
            name_de="Welt", identifier="embed-world", type="w"
        )
        elsewhere = Extension.objects.create(
            name_de="Anderswo", identifier="embed-elsewhere", type="w"
        )
        retired = Extension.objects.create(
            name_de="Alt", identifier="embed-retired", is_active=False
        )
        brand = World.objects.create(
            name_de="Welt", slug="embed-world", extension=world_extension
        )
        community = World.objects.create(name_de="Eigen", slug="embed-own")
        origin = SpellOrigin.objects.create(name_de="Arkan")
        spell_fields = {
            "origin": origin,
            "type": SpellType.objects.create(
                name_de="Hexerei",
                reference_attribute=Attribute.objects.create(
                    name_de="Geist", identifier="embed-mind", kind="per"
                ),
            ),
            "variant": SpellVariant.objects.create(name_de="Angriff"),
            "spell_point_cost": 1,
        }
        for name, extension, homebrew in (
            ("Welt", world_extension, False),
            ("Anderswo", elsewhere, False),
            ("Alt", retired, False),
            ("Hausgebraut", world_extension, True),
        ):
            BaseSpell.objects.create(
                name_de=name, is_homebrew=homebrew, **spell_fields
            ).extensions.add(extension)

        for world, spells in (
            (brand, ["Welt"]),
            # A world of its own shows every active extension's spells.
            (community, ["Welt", "Anderswo"]),
        ):
            with self.subTest(world=world.slug):
                page = WikiPage.objects.create(
                    name_de="Magie", slug=f"magie-{world.slug}", world=world
                )
                embedding = WikiPageEmbedding.objects.create(
                    wiki_page=page, spell_origin=origin
                )
                self.assertEqual(
                    [spell.name_de for spell in embedding.spells()], spells
                )
        self.assertFalse(
            WikiPageEmbedding.objects.create(wiki_page=page).spells().exists()
        )


class LanguageGroupListingTests(TestCase):
    def test_a_language_in_several_extensions_is_listed_once(self):
        group = LanguageGroup.objects.create(name_de="Old tongues")
        language = Language.objects.create(
            name_de="Elvish",
            country_name_de="Elves",
            amount_of_people_speaking=10,
            group=group,
        )
        language.extensions.add(
            Extension.objects.create(name_de="Core", identifier="core", type="x"),
            Extension.objects.create(name_de="Epoch", identifier="epoch", type="e"),
        )

        # The language modal's category check and the catalog it adds from
        # (CharacterObject.get_category_qs, catalog) narrow the group's languages
        # to the character's extensions, both of them here.
        listed = filter_for_extensions(group.child_item_qs(), Extension.objects.all())

        self.assertEqual(list(listed), [language])


TIRAKAN_HOST = "tirakan.example.org"
FROELEIKRFOLD_HOST = "froeleikrfold.example.org"


@override_settings(ALLOWED_HOSTS=["testserver", TIRAKAN_HOST, FROELEIKRFOLD_HOST])
class MultiWorldWikiLinkTests(TestCase):
    """Canon content of several worlds links its wiki tags across them, the
    context's world first, then by ``World.ordering`` (WL1)."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import Item, ItemType
        from apps.rules.models import Foe, FoeType

        cls.author = User.objects.create_user("wl1-author")
        cls.core = Extension.objects.create(
            name_de="Kern", identifier="wl1-core", is_mandatory=True
        )
        cls.worlds = {}
        for slug, host, ordering in (
            ("tirakan", TIRAKAN_HOST, 1),
            ("froeleikrfold", FROELEIKRFOLD_HOST, 4),
        ):
            extension = Extension.objects.create(
                name_de=slug, identifier=f"wl1-{slug}", type="w"
            )
            cls.worlds[slug] = World.objects.create(
                name_de=slug,
                brand_name_de=slug,
                slug=f"wl1-{slug}",
                extension=extension,
                dns_domain_name=host,
                ordering=ordering,
                brand_logo="brand_logos/wl1.png",
                is_core=True,
            )
        tirakan, froeleikrfold = cls.worlds["tirakan"], cls.worlds["froeleikrfold"]
        # Wiki page slugs are unique site-wide: each slug is one world's.
        other = World.objects.create(
            name_de="Fremd", brand_name_de="Fremd", slug="wl1-other"
        )
        for world, slug in (
            (tirakan, "ancatir"),
            (froeleikrfold, "suedmeer"),
            (other, "fremdort"),
        ):
            WikiPage.objects.create(
                world=world, slug=slug, name_de=slug, created_by=cls.author
            )
        text = (
            "Lauert bei [[ancatir|Ancatir]], im [[suedmeer|Südmeer]] und nie in "
            "[[fremdort|Fremdort]]."
        )
        cls.foe = Foe.objects.create(
            name_de="Fel'war",
            slug="felwar",
            type=FoeType.objects.create(name_de="Bestie"),
            short_description_de=text,
        )
        cls.item = Item.objects.create(
            name_de="Kompass",
            description_de=text,
            type=ItemType.objects.create(name_de="Kram"),
            price=1,
            weight=1,
        )
        for obj in (cls.foe, cls.item):
            obj.extensions.add(froeleikrfold.extension, tirakan.extension)

    def url(self, world, slug):
        return reverse(
            "worlds:wiki_page", kwargs={"world_slug": world.slug, "slug": slug}
        )

    def test_the_order_is_the_context_world_then_world_ordering(self):
        from apps.worlds.wiki_links import WikiLinks, object_worlds

        tirakan, froeleikrfold = self.worlds["tirakan"], self.worlds["froeleikrfold"]
        self.assertEqual(
            object_worlds(self.foe, worlds=World.objects.all()),
            [tirakan, froeleikrfold],
        )
        self.assertEqual(
            object_worlds(self.foe, froeleikrfold, worlds=World.objects.all()),
            [froeleikrfold, tirakan],
        )
        links = WikiLinks.for_object(self.foe, froeleikrfold)
        self.assertEqual(links.world, froeleikrfold)
        html = links.replace("[[ancatir|A]] [[suedmeer|S]] [[fremdort|F]]")
        self.assertIn(f'<a href="{self.url(tirakan, "ancatir")}">A</a>', html)
        self.assertIn(f'<a href="{self.url(froeleikrfold, "suedmeer")}">S</a>', html)
        # A page of a world the foe isn't in stays its label.
        self.assertTrue(html.endswith(" F"))

    def test_both_brands_link_the_foe_and_the_item(self):
        from django.utils import translation

        tirakan, froeleikrfold = self.worlds["tirakan"], self.worlds["froeleikrfold"]
        for host in (TIRAKAN_HOST, FROELEIKRFOLD_HOST):
            for path in (
                reverse("rules:foe_detail", kwargs={"slug": self.foe.slug}),
                self.item.get_absolute_url(),
            ):
                with self.subTest(host=host, path=path), translation.override("de"):
                    html = self.client.get(path, HTTP_HOST=host).content.decode()
                    # Each world's page links from both brands.
                    self.assertIn(f'href="{self.url(tirakan, "ancatir")}"', html)
                    self.assertIn(f'href="{self.url(froeleikrfold, "suedmeer")}"', html)
                    self.assertNotIn("fremdort", html)
                    self.assertNotIn("[[", html)

    def test_a_private_worlds_pages_link_only_for_who_may_see_it(self):
        from django.utils import translation

        tirakan, froeleikrfold = self.worlds["tirakan"], self.worlds["froeleikrfold"]
        # A community world like the real Froeleikrfold: private, its creator's.
        World.objects.filter(pk=froeleikrfold.pk).update(
            is_core=False,
            visibility=World.Visibility.PRIVATE,
            created_by=self.author,
            dns_domain_name=None,
        )
        suedmeer = f'href="{self.url(froeleikrfold, "suedmeer")}"'
        stranger = User.objects.create_user("wl1-stranger")
        for user, linked in ((None, False), (stranger, False), (self.author, True)):
            if user is None:
                self.client.logout()
            else:
                self.client.force_login(user)
            for path in (
                reverse("rules:foe_detail", kwargs={"slug": self.foe.slug}),
                self.item.get_absolute_url(),
            ):
                with self.subTest(user=user, path=path), translation.override("de"):
                    html = self.client.get(path, HTTP_HOST=TIRAKAN_HOST)
                    html = html.content.decode()
                    self.assertIn(f'href="{self.url(tirakan, "ancatir")}"', html)
                    self.assertEqual(suedmeer in html, linked)
                    self.assertIn("Südmeer", html)


STERNLOS_HOST = "sternlos.example.org"


@override_settings(ALLOWED_HOSTS=["testserver", STERNLOS_HOST])
class WorldDescriptionLinkTests(TestCase):
    """A world's description shows its wiki links as links where one fits and
    as labels elsewhere, never as raw ``[[…]]`` (WD1)."""

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user("wd1-author")
        cls.world = World.objects.create(
            name_de="Sternlos",
            brand_name_de="Sternlos",
            slug="sternlos",
            is_core=True,
            is_showcase=True,
            dns_domain_name=STERNLOS_HOST,
            brand_logo="brand_logos/sternlos.png",
            extension=Extension.objects.create(
                name_de="Sternlos", identifier="wd1-sternlos", type="w"
            ),
            description_1_de="Mitten in [[owl|OWL]] und [[nowhere|Nirgends]].",
            description_2_de="Seit [[owl|tausend Jahren]].",
        )
        cls.page = WikiPage.objects.create(
            world=cls.world, slug="owl", name_de="Ostwestfalen", created_by=cls.author
        )
        cls.page_url = reverse(
            "worlds:wiki_page", kwargs={"world_slug": "sternlos", "slug": "owl"}
        )

    def get(self, url, **kwargs):
        from django.utils import translation

        with translation.override("de"):
            return self.client.get(url, **kwargs).content.decode()

    def test_the_start_page_card_shows_the_labels(self):
        html = self.get("/")
        self.assertIn("Mitten in OWL und Nirgends.", html)
        self.assertNotIn("[[", html)

    def test_the_world_list_links_the_worlds_pages(self):
        html = self.get(reverse("worlds:list"))
        self.assertIn(f'<a href="{self.page_url}">OWL</a>', html)
        self.assertIn("Nirgends", html)
        self.assertNotIn("[[", html)

    def test_the_brands_start_page_links_them_and_its_meta_has_labels(self):
        html = self.get("/", HTTP_HOST=STERNLOS_HOST)
        self.assertIn(f'<a href="{self.page_url}">OWL</a>', html)
        self.assertIn('content="Mitten in OWL und Nirgends."', html)
        self.assertNotIn("[[", html)

    def test_search_and_plain_outputs_have_labels(self):
        from apps.search.providers.content import WorldProvider
        from apps.worlds.templatetags.world_extras import plain_text

        self.assertEqual(
            plain_text(self.world.description_1), "Mitten in OWL und Nirgends."
        )
        document = WorldProvider().document(self.world)
        self.assertNotIn("[[", f"{document}")

    def test_a_private_worlds_links_only_for_who_may_see_it(self):
        World.objects.filter(pk=self.world.pk).update(
            is_core=False, visibility=World.Visibility.PRIVATE, created_by=self.author
        )
        link = f'<a href="{self.page_url}">OWL</a>'
        self.client.logout()
        html = self.get("/", HTTP_HOST=STERNLOS_HOST)
        self.assertNotIn(link, html)
        self.assertIn("Mitten in OWL und Nirgends.", html)
        self.assertNotIn("[[", html)
        # The creator gets the links: the tags ask ``visible_to`` for the viewer.
        from django.contrib.auth.models import AnonymousUser
        from django.template import Context, Template

        template = Template(
            "{% load world_extras %}{% world_description_inline world %}|"
            "{% world_description world %}"
        )
        world = World.objects.get(pk=self.world.pk)
        for user, linked in ((AnonymousUser(), False), (self.author, True)):
            with self.subTest(user=user):
                html = template.render(Context({"world": world, "user": user}))
                self.assertEqual(html.count(link), 2 if linked else 0, html)
                self.assertNotIn("[[", html)


class WorldSlugRenameTests(TestCase):
    """SL1: the Sternlos world moves from ``projekt-2070`` to ``sternlos``;
    URLs with the old slug answer 301 with the new one."""

    def world(self, slug, **kwargs):
        return World.objects.create(
            name_de=slug, brand_name_de=slug, slug=slug, **kwargs
        )

    def test_old_urls_answer_301_with_the_new_slug(self):
        world = self.world("sternlos", is_core=True)
        WikiPage.objects.create(name_de="Stadt", slug="stadt", world=world)
        self.assertEqual(settings.WORLD_SLUG_REDIRECTS["projekt-2070"], "sternlos")

        self.assertEqual(self.client.get("/world/sternlos").status_code, 200)
        self.assertEqual(self.client.get("/world/sternlos/stadt").status_code, 200)
        for old, new in (
            ("/world/projekt-2070", "/world/sternlos"),
            ("/world/projekt-2070/stadt", "/world/sternlos/stadt"),
            (
                "/world/projekt-2070/stadt?lang=en&x=1",
                "/world/sternlos/stadt?lang=en&x=1",
            ),
            ("/world/projekt-2070/chronicles/5", "/world/sternlos/chronicles/5"),
        ):
            with self.subTest(old=old):
                response = self.client.get(old)
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response["Location"], new)

    def test_world_slug_urls_redirect_and_wiki_page_slug_urls_do_not(self):
        world = self.world("sternlos", is_core=True)
        # A wiki page may carry the old world slug as its own slug.
        WikiPage.objects.create(name_de="P", slug="projekt-2070", world=world)
        self.client.force_login(User.objects.create_user("reader"))

        for old, new in (
            (
                "/world/world_sidebar/projekt-2070/sort_sub_pages",
                "/world/world_sidebar/sternlos/sort_sub_pages",
            ),
            ("/world/world_settings/projekt-2070/", "/world/world_settings/sternlos/"),
        ):
            with self.subTest(old=old):
                response = self.client.get(old)
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response["Location"], new)
        for path, status in (
            ("/world/sidebar/projekt-2070/links/", 200),
            ("/world/wikipage_sidebar/projekt-2070/sort_sub_pages", 200),
            ("/world/upload_image/projekt-2070/image", 405),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, status)

    def test_every_slug_url_is_classified(self):
        """A new worlds URL with a ``slug`` argument must be added to
        WORLD_SLUG_URL_NAMES if that slug is a world's."""
        wiki_page_slug_urls = {
            "xhr_sidebar",
            "xhr_wiki_page_sort_sidebar",
            "xhr_upload_image",
        }
        slug_urls = {
            pattern.name
            for pattern in get_resolver("apps.worlds.urls").url_patterns
            if "slug" in pattern.pattern.converters
            and "world_slug" not in pattern.pattern.converters
        }
        self.assertEqual(
            slug_urls,
            WorldSlugRedirectMiddleware.WORLD_SLUG_URL_NAMES | wiki_page_slug_urls,
        )

    def test_unknown_slugs_and_other_methods_stay_404(self):
        self.world("sternlos", is_core=True)

        for path in ("/world/no-such-world", "/world/no-such-world/stadt"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
        # A missing page of the renamed world is not bounced back and forth.
        self.assertEqual(self.client.get("/world/sternlos/nowhere").status_code, 404)
        self.client.force_login(User.objects.create_user("staff", is_staff=True))
        self.assertEqual(
            self.client.post("/world/projekt-2070/showcase/toggle/").status_code, 404
        )

    @override_settings(ALLOWED_HOSTS=["sternlos.de"])
    def test_the_brand_host_still_finds_the_renamed_world(self):
        self.world(
            "sternlos", dns_domain_name="sternlos.de", brand_logo="brand_logos/l.png"
        )

        response = self.client.get(
            reverse("django_registration_complete"), headers={"host": "sternlos.de"}
        )

        self.assertEqual(response.wsgi_request.world.slug, "sternlos")
        self.assertEqual(
            response.context["brand_og_image"], static("img/og/sternlos.jpg")
        )


class ExcerptTests(SimpleTestCase):
    """The opening of a wiki page shown elsewhere (``apps.worlds.shown``)."""

    def test_it_is_the_first_paragraph_without_headings_tables_and_pictures(self):
        for name, text in (
            ("heading", "# Groto\n\nEine Stadt."),
            ("underlined heading", "Groto\n=====\nEine Stadt.\n\nMehr."),
            ("table", "Volk | Lage\n---|---\nZwerge | Süden\n\nEine Stadt."),
            (
                "table with a border",
                "| Volk | [[a|b]] |\n|--|--|\n| x | y |\n\nEine Stadt.",
            ),
            ("picture", "{{karte|float-end}}\n\nEine Stadt.\n\n---\n\nMehr."),
            ("lines", "\r\n\r\nEine\r\n**Stadt**.\r\n\r\nMehr."),
            ("underlined heading of two lines", "Groto,\ndie Stadt\n---\nEine Stadt."),
            ("a list above a rule", "- Eine\n- Stadt.\n---\nMehr."),
        ):
            with self.subTest(name):
                self.assertEqual(excerpt(text).plain, "Eine Stadt.")
        for text in (None, "", "# Groto", "a | b\n--|--\n1 | 2"):
            with self.subTest(text=text):
                self.assertEqual(excerpt(text), ("", ""))

    def test_links_are_labels_in_plain_text_and_stay_in_the_other(self):
        found = excerpt(
            "Bei [[groto|*Groto*]] & [[asgoran]], <b>x</b> [web](http://y)."
        )
        self.assertEqual(found.plain, "Bei Groto & asgoran, x web.")
        self.assertEqual(found.linked, "Bei [[groto|Groto]] & [[asgoran]], x web.")

    def test_it_ends_with_a_sentence_after_at_most_80_words(self):
        # The third sentence would pass the limit; the abbreviations end none.
        sentence = "Wort " * 30 + "am 3. Mai z. B. [[a|bei Dr. Wolf]]."
        found = excerpt(" ".join([sentence] * 3))
        self.assertEqual(
            len(found.plain.split()), 2 * len(excerpt(sentence).plain.split())
        )
        self.assertTrue(found.plain.endswith("bei Dr. Wolf."))
        self.assertTrue(found.linked.endswith("[[a|bei Dr. Wolf]]."))
        endless = excerpt("wort " * 100).plain
        self.assertEqual(endless, "wort " * 80 + "…")


class ShownFromWikiPageTests(TestCase):
    """What an object without a text or image shows of its wiki page, and to whom."""

    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import Foe, FoeType

        cls.owner = User.objects.create_user("shown-owner")
        cls.other = User.objects.create_user("shown-other")
        cls.world = World.objects.create(
            name_de="Core", slug="shown-core", is_core=True, brand_name_de="Core"
        )
        cls.page = illustrated_wiki_page(cls.world, "reitdrache")
        cls.foe = Foe.objects.create(
            name_de="Reitdrache",
            type=FoeType.objects.create(name_de="Tiere"),
            wiki_page=cls.page,
        )

    def test_the_languages_follow_own_text_then_the_page_then_german(self):
        own_de, own_en = "Eigener Text", "Own text"
        page_de, page_en = (
            "Der Wikieinstieg über das Tier.",
            "The wiki opening about the beast.",
        )
        cases = (
            # own de, own en, page en, shown in German, shown in English
            (own_de, own_en, True, own_de, own_en),
            ("", "", True, page_de, page_en),
            (" ", None, False, page_de, page_de),
            (own_de, "", True, own_de, page_en),
            (own_de, "", False, own_de, own_de),
            ("", own_en, True, page_de, own_en),
        )
        text_en = self.page.text_en
        for de, en, has_english, german, english in cases:
            self.foe.short_description_de, self.foe.short_description_en = de, en
            self.page.text_en = text_en if has_english else ""
            for language, expected in (("de", german), ("en", english)):
                with self.subTest(de=de, en=en, language=language):
                    with translation.override(language):
                        shown = self.foe.shown_text(NO_VIEWER)
                    self.assertEqual(shown.plain, expected)
                    self.assertEqual(
                        shown.page is not None, expected in (page_de, page_en)
                    )

    def test_only_readers_of_the_page_see_its_text_and_image(self):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign

        campaign = Campaign.objects.create(
            name="Shown",
            created_by=self.owner,
            world=self.world,
            world_extension=Extension.objects.create(
                name_de="W", identifier="shown-w", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="E", identifier="shown-e", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
            visibility=Campaign.Visibility.PARTICIPANTS,
        )
        elsewhere = World.objects.create(
            name_de="Private", slug="shown-private", brand_name_de="P"
        )
        readers = {
            "owner": self.owner,
            "other": self.other,
            "anonymous": AnonymousUser(),
            "nobody": NO_VIEWER,
            "campaign": Reader(NO_VIEWER, campaign=campaign),
        }
        everyone = set(readers)
        private = {"is_core": False, "visibility": World.Visibility.PRIVATE}
        public = {"is_core": False, "visibility": World.Visibility.PUBLIC}
        for name, world, active, expected in (
            ("core", {"is_core": True}, True, everyone),
            ("published", public, True, everyone),
            ("private", private, True, {"owner", "campaign"}),
            ("inactive page", public, False, set()),
            ("inactive world", {**public, "is_active": False}, True, {"owner"}),
        ):
            values = {"created_by": self.owner, "is_active": True, **world}
            World.objects.filter(pk=self.world.pk).update(**values)
            WikiPage.objects.filter(pk=self.page.pk).update(is_active=active)
            foe = type(self.foe).objects.get(pk=self.foe.pk)
            with self.subTest(name):
                self.assertEqual(
                    {who for who, by in readers.items() if foe.shown_text(by).page},
                    expected,
                )
                self.assertEqual(
                    {who for who, by in readers.items() if foe.shown_image_owner(by)},
                    expected,
                )
        # A campaign's group sees the campaign's own world, not any private one.
        World.objects.filter(pk=self.world.pk).update(is_active=True, **private)
        WikiPage.objects.filter(pk=self.page.pk).update(is_active=True)
        campaign.world = elsewhere
        foe = type(self.foe).objects.get(pk=self.foe.pk)
        self.assertIsNone(foe.shown_image_owner(Reader(NO_VIEWER, campaign=campaign)))

    def test_only_the_pages_own_image_counts(self):
        child = WikiPage.objects.create(
            name_de="Kind", slug="kind", world=self.world, parent=self.page
        )
        self.foe.wiki_page = child
        self.assertEqual(child.get_image()["image"], self.page.image)
        self.assertIsNone(self.foe.shown_image_owner(NO_VIEWER))
        with self.assertRaises(ValueError):
            Reader(None)


class WikiPageLinksTests(TestCase):
    """Foes, gods and characters keep what they show when their wiki page goes, and
    the original of a person goes with its page (``apps.worlds.wiki_page_links``)."""

    GERMAN = "Der Wikieinstieg über [[thyria|das Tier]]."
    ENGLISH = "The wiki opening about [[thyria|the beast]]."

    @classmethod
    def setUpTestData(cls):
        from apps.characters.tests import make_character
        from apps.pantheon.models import Entity, EntityCategory
        from apps.rules.models import Foe, FoeType

        cls.user = User.objects.create_user("links-user")
        cls.admin = User.objects.create_superuser("links-admin")
        cls.world = World.objects.create(
            name_de="Core", slug="links-core", is_core=True, brand_name_de="Core"
        )
        cls.page = illustrated_wiki_page(cls.world, "thyria", image_focal_x=20)
        cls.other_page = illustrated_wiki_page(cls.world, "groto")
        cls.foe = Foe.objects.create(
            name_de="Thyria",
            type=FoeType.objects.create(name_de="Menschen"),
            wiki_page=cls.page,
            short_description_de="Eigener Text",
        )
        cls.god = Entity.objects.create(
            name_de="Göttin",
            category=EntityCategory.objects.create(name_de="Götter"),
            wiki_page=cls.page,
        )
        cls.original = make_character(None, name="Thyria", wiki_page=cls.page)
        cls.page.character = cls.original
        cls.page.save()
        # After going back to an older version, a page may not name its original.
        cls.unnamed = make_character(None, name="Groto", wiki_page=cls.other_page)
        cls.copy = make_character(cls.user, name="Kopie", wiki_page=cls.page)
        cls.own = make_character(
            cls.user, name="Eigen", wiki_page=cls.page, description="Eigener Text"
        )

    def fresh(self, obj):
        return type(obj).objects.get(pk=obj.pk)

    def assert_kept(self, *objects):
        """Each has lost the page, but has its text and a copy of its image."""
        texts = {
            self.foe: {
                "short_description_de": "Eigener Text",
                "short_description_en": self.ENGLISH,
            },
            self.god: {
                "description_de": self.GERMAN,
                "description_en": self.ENGLISH,
            },
            self.copy: {"description": self.GERMAN},
            self.own: {"description": "Eigener Text"},
        }
        for obj in objects:
            with self.subTest(obj=str(obj)):
                obj = self.fresh(obj)
                self.assertIsNone(obj.wiki_page)
                self.assertEqual(
                    {name: getattr(obj, name) for name in texts[obj]}, texts[obj]
                )
                self.assertNotEqual(obj.image.name, self.page.image.name)
                with obj.image.open("rb") as own, self.page.image.open("rb") as pages:
                    self.assertEqual(own.read(), pages.read())
                self.assertEqual(obj.image_focal_x, 20)

    def test_foes_and_gods_hold_a_page_until_their_links_are_released(self):
        from django.db.models import ProtectedError

        from apps.characters.models import Character

        for delete in (
            self.page.delete,
            self.world.delete,
            WikiPage.objects.filter(world=self.world).delete,
        ):
            with self.assertRaises(ProtectedError):
                delete()
        self.assertEqual(self.fresh(self.copy).description, None)

        out = StringIO()
        call_command("release_wiki_links", "links-core", "--dry-run", stdout=out)
        self.assertEqual(self.fresh(self.foe).wiki_page, self.page)
        call_command("release_wiki_links", "links-core", "thyria", stdout=out)
        self.assert_kept(self.foe, self.god, self.copy, self.own)
        self.assertEqual(self.fresh(self.original).wiki_page, self.page)
        self.world.delete()
        self.assertFalse(WikiPage.objects.exists())
        self.assertEqual(
            set(Character.objects.values_list("name", flat=True)), {"Kopie", "Eigen"}
        )
        with self.assertRaises(CommandError):
            call_command("release_wiki_links", "links-core")

    def test_copies_never_hold_a_page_and_its_original_goes_with_it(self):
        from apps.characters.models import Character

        for name, delete in (
            ("a page", lambda: self.page.delete()),
            ("several pages", lambda: WikiPage.objects.all().delete()),
            ("a world", lambda: self.world.delete()),
        ):
            with self.subTest(name), transaction.atomic():
                for obj in (self.foe, self.god):
                    type(obj).objects.filter(pk=obj.pk).update(wiki_page=None)
                delete()
                self.assert_kept(self.copy, self.own)
                left = set(Character.objects.values_list("name", flat=True))
                gone = {"Thyria"} if name == "a page" else {"Thyria", "Groto"}
                self.assertEqual(left, {"Thyria", "Groto", "Kopie", "Eigen"} - gone)
                transaction.set_rollback(True)

    def test_a_save_without_the_page_keeps_what_was_shown(self):
        for obj in (self.foe, self.god, self.copy):
            obj = self.fresh(obj)
            obj.wiki_page = None
            obj.save()
            # Emptying a text later keeps it empty.
            obj = self.fresh(obj)
            obj.save()
        self.assert_kept(self.foe, self.god, self.copy)
        # A page nobody could read gave nothing.
        WikiPage.objects.filter(pk=self.page.pk).update(is_active=False)
        own = self.fresh(self.own)
        own.wiki_page = None
        own.save()
        self.assertFalse(own.image)
        # An original needs somebody who owns it.
        original = self.fresh(self.unnamed)
        original.wiki_page = None
        with self.assertRaises(ValidationError):
            original.save()

    def test_nothing_gets_out_that_not_everyone_could_read(self):
        """A foe and a player's sheet are public, a plot's character is there for
        its campaign, which may read its own world."""
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.tests import make_character
        from apps.plots.models import Plot

        extensions = {
            f"{name}_extension": Extension.objects.create(
                name_de=name, identifier=f"links-{name}", type=name[0]
            )
            for name in ("world", "epoch")
        }
        campaign = Campaign.objects.create(
            name="Runde",
            created_by=self.user,
            currency_map=CurrencyMap.objects.create(name="Taler"),
            **extensions,
        )
        plot = Plot.objects.create(
            name="Plot", created_by=self.user, campaign=campaign, **extensions
        )
        npc = make_character(self.user, name="NSC", wiki_page=self.page, plot=plot)
        claimed = make_character(
            self.user,
            name="Vergeben",
            wiki_page=self.page,
            plot=plot,
            campaign=campaign,
            is_pregen=True,
        )
        Character = type(npc)
        Character.objects.filter(pk=self.copy.pk).update(campaign=campaign)
        type(self.god).objects.update(wiki_page=None)
        self.own.delete()
        everyone = {self.foe, self.copy, npc, claimed}

        def written(obj):
            obj = self.fresh(obj)
            texts = {obj.description} if obj != self.foe else {obj.short_description_en}
            self.assertEqual(bool(obj.image), texts != {None} and texts != {""})
            return bool(obj.image)

        def release(*options):
            out = StringIO()
            call_command("release_wiki_links", "links-core", *options, stdout=out)
            return out.getvalue()

        def confirmation(name, obj):
            self.client.force_login(self.admin)
            url = reverse(f"admin:worlds_{name}_delete", args=[obj.pk])
            context = self.client.get(url).context
            return str(context["deleted_objects"][0])

        for state, world, own_world, open_to in (
            ("private", {"is_core": False}, None, set()),
            ("inactive", {"is_active": False}, None, set()),
            ("inactive, the campaign's", {"is_active": False}, self.world, set()),
            ("private, the campaign's", {"is_core": False}, self.world, {npc}),
        ):
            with self.subTest(state), transaction.atomic():
                World.objects.filter(pk=self.world.pk).update(**world)
                Campaign.objects.update(world=own_world)
                closed = everyone - open_to

                with self.subTest("release"), transaction.atomic():
                    self.assertIn("Still linked", release("--dry-run"))
                    self.assertTrue(all(self.fresh(o).wiki_page for o in everyone))
                    release()
                    for obj in everyone:
                        self.assertEqual(written(obj), obj in open_to)
                        self.assertEqual(
                            self.fresh(obj).wiki_page is None, obj in open_to
                        )
                    # The operator can decide to publish them.
                    self.assertNotIn("Still linked", release("--publish"))
                    for obj in everyone:
                        self.assertTrue(written(obj))
                        self.assertIsNone(self.fresh(obj).wiki_page)
                    transaction.set_rollback(True)

                with self.subTest("a plain save"), transaction.atomic():
                    for obj in map(self.fresh, everyone):
                        obj.wiki_page = None
                        obj.save()
                        self.assertEqual(written(obj), obj in open_to)
                    transaction.set_rollback(True)

                for name, obj in (("wikipage", self.page), ("world", self.world)):
                    with self.subTest("delete", obj=name), transaction.atomic():
                        type(self.foe).objects.update(wiki_page=None)
                        lost = len(closed - {self.foe})
                        self.assertTrue(confirmation(name, obj).startswith(f"{lost} "))
                        self.fresh(obj).delete()
                        for copy in (self.copy, npc, claimed):
                            self.assertEqual(written(copy), copy in open_to)
                            self.assertIsNone(self.fresh(copy).wiki_page)
                        transaction.set_rollback(True)
                transaction.set_rollback(True)

        # The admin names what stays linked, other people's characters by number.
        World.objects.update(is_core=False)
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:worlds_world_changelist"),
            {"action": "release_wiki_links", "_selected_action": self.world.pk},
            follow=True,
        )
        message = str(list(response.context["messages"])[-1])
        self.assertIn("Thyria", message)
        self.assertNotIn("Kopie", message)
        self.assertEqual(self.fresh(self.foe).wiki_page, self.page)

    def test_a_missing_image_file_stops_nothing_but_any_other_error_does(self):
        copy = self.fresh(self.copy)
        with patch.object(FieldFile, "open", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                copy.take_from_page(self.page)
        copy = self.fresh(self.copy)
        with (
            patch.object(FieldFile, "open", side_effect=FileNotFoundError),
            self.assertLogs("apps.worlds.shown", "WARNING"),
        ):
            self.assertEqual(copy.take_from_page(self.page), ["description"])

    def test_a_text_that_only_looks_like_markdown_stays_the_same(self):
        for text in (
            "3. Mai: *Stern* und unter_strich_ bei [[a_b|Dr. *Wolf*]].",
            "- kein Punkt",
            "Ganz normal, mit [[a_b|Link]].",
        ):
            with self.subTest(text):
                self.assertEqual(plain_text(as_markdown(text)), strip_wiki_tags(text))
        self.assertEqual(as_markdown(self.GERMAN), self.GERMAN)

    def test_another_original_needs_a_decision_about_the_old_one(self):
        from apps.characters.models import Character
        from apps.characters.tests import make_character

        new = make_character(None, name="Neu", wiki_page=self.page)
        for value in (new, None):
            page = self.fresh(self.page)
            page.character = value
            for check in (page.save, page.clean):
                with self.assertRaises(ValidationError) as raised:
                    check()
                self.assertIn("character", raised.exception.error_dict)
        self.fresh(self.page).save()

        with transaction.atomic():
            # The form warns of it: the sheet is public, even of a private world.
            World.objects.update(is_core=False)
            self.fresh(self.page).set_original(new, former=self.user)
            kept = self.fresh(self.original)
            self.assertEqual((kept.created_by, kept.wiki_page), (self.user, None))
            self.assertEqual(kept.description, self.GERMAN)
            self.assertTrue(kept.image)
            transaction.set_rollback(True)
        # Without a user the old one can only go.
        self.fresh(self.page).set_original(new)
        self.assertFalse(Character.objects.filter(pk=self.original.pk).exists())
        self.fresh(self.page).set_original(None)
        self.assertFalse(Character.objects.filter(pk=new.pk).exists())

    def test_a_page_others_show_stays_active(self):
        def refused(page):
            page = self.fresh(page)
            page.is_active = False
            try:
                page.clean()
            except ValidationError as error:
                return error.message_dict["is_active"][0]
            return None

        message = refused(self.page)
        self.assertIn("Göttin", message)
        # The characters are other people's: only how many there are.
        self.assertNotIn("Kopie", message)
        # The original alone doesn't matter, and neither does who shows its own.
        self.assertIsNone(refused(self.other_page))
        self.other_page.text_en = ""
        self.other_page.image = None
        self.other_page.save()
        self.foe.wiki_page = self.other_page
        self.foe.save()
        self.assertIsNone(refused(self.other_page))
        # An inactive page can still be edited.
        WikiPage.objects.filter(pk=self.page.pk).update(is_active=False)
        self.assertIsNone(refused(self.page))

    def test_the_admin_asks_shows_the_errors_and_releases_the_links(self):
        from apps.characters.models import Character
        from apps.characters.tests import make_character

        self.client.force_login(self.admin)
        pages = reverse("admin:worlds_wikipage_changelist")
        change = reverse("admin:worlds_wikipage_change", args=[self.page.pk])

        # The list can't switch off a page that others show.
        response = self.client.get(pages)
        formset = response.context["cl"].formset
        data = {
            f"{form.prefix}-{name}": form[name].value() or ""
            for form in formset.forms
            for name in form.fields
        }
        data |= {
            f"{formset.prefix}-TOTAL_FORMS": len(formset.forms),
            f"{formset.prefix}-INITIAL_FORMS": len(formset.forms),
            "_save": "1",
        }
        prefix = next(f.prefix for f in formset.forms if f.instance == self.page)
        del data[f"{prefix}-is_active"]
        response = self.client.post(pages, data)
        errors = next(
            f.errors
            for f in response.context["cl"].formset.forms
            if f.instance == self.page
        )
        self.assertEqual(set(errors), {"is_active"})
        self.assertContains(response, "Göttin")

        # Deleting names what holds the page and the original that goes with it.
        delete = reverse("admin:worlds_wikipage_delete", args=[self.page.pk])
        context = self.client.get(delete).context
        self.assertEqual(len(context["protected"]), 2)
        self.assertIn([self.original.name], context["deleted_objects"])

        new = make_character(None, name="Neu", wiki_page=self.page)
        for choice, creator in (("keep", self.admin), ("delete", None)):
            old = self.fresh(self.page).character
            data = admin_change_form_data(self.client.get(change))
            data |= {
                "character": new.pk if choice == "keep" else "",
                "former_original": choice,
            }
            with self.subTest(choice):
                self.assertEqual(self.client.post(change, data).status_code, 302)
                old = Character.objects.filter(pk=old.pk).first()
                self.assertEqual(old and old.created_by, creator)

        action = {"action": "release_wiki_links", "_selected_action": self.world.pk}
        self.client.post(reverse("admin:worlds_world_changelist"), action)
        self.assert_kept(self.foe, self.god, self.copy, self.own)


class SavedTextsTests(TestCase):
    """The commands that move texts into the wiki, and the way back
    (``apps.worlds.text_backup``)."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.tests import make_character
        from apps.rules.models import Foe, FoeType

        cls.user = User.objects.create_user("saved-user")
        cls.world = World.objects.create(
            name_de="Core", slug="saved-core", is_core=True, brand_name_de="Core"
        )
        cls.page = illustrated_wiki_page(cls.world, "reitdrache")
        cls.person_page = illustrated_wiki_page(cls.world, "thyria", name_de="Thyria")
        cls.foe = Foe.objects.create(
            name_de="Reitdrache",
            slug="reitdrache",
            type=FoeType.objects.create(name_de="Tiere"),
            wiki_page=cls.page,
            short_description_de="Ein *großes* [[groto|Tier]]. Es fliegt.",
            image=cls.page.image.name,
        )
        cls.person = make_character(cls.user, name="Lehrmeisterin", image="gone.png")
        cls.person.characternote_set.create(subject="Privat", text="")
        cls.person.contact_set.create(name="Kontakt")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = str(Path(folder.name) / "texts.json")

    def run_command(self, name, *args, **options):
        out = StringIO()
        call_command(name, *args, stdout=out, **options)
        return out.getvalue()

    def restore(self, *options):
        return self.run_command("saved_texts", "restore", self.file, *options)

    def state(self):
        """Every column of the objects but the time of the last change."""
        rows = []
        for obj in (self.foe, self.person, self.page, self.person_page):
            row = type(obj).objects.filter(pk=obj.pk).values().get()
            del row["modified_at"]
            rows.append(
                {k: "" if k == "image" and not v else v for k, v in row.items()}
            )
        return rows

    def test_saved_values_come_back_exactly(self):
        """Also empty ones, a link, and the name of an image whose file is missing."""
        before = self.state()
        names = ["foe:reitdrache", f"character:{self.person.slug}", "page:reitdrache"]
        self.run_command("saved_texts", "save", self.file, *names)
        with self.assertRaises(CommandError):
            self.run_command("saved_texts", "save", self.file, *names)

        type(self.foe).objects.filter(pk=self.foe.pk).update(
            short_description_de=None,
            short_description_en="New",
            image="",
            wiki_page=None,
        )
        # The person gets a page. Without it again, it must not take its text.
        type(self.person).objects.filter(pk=self.person.pk).update(
            wiki_page=self.person_page, image="", image_focal_x=1
        )
        WikiPage.objects.filter(pk=self.page.pk).update(text_de="", image_copyright="X")
        changed = self.state()

        # Nobody knows whether these changes were meant to be undone.
        self.assertIn("Left 9", self.restore())
        self.assertIn("Would restore 9", self.restore("--dry-run", "--overwrite"))
        self.assertEqual(self.state(), changed)
        out = self.restore("--overwrite")
        self.assertIn("Ein *großes*", out)
        self.assertNotIn("Left", out)
        self.assertEqual(self.state(), before)
        self.assertIn("Restored 0", self.restore())

        # An image whose file is gone by now stays away, with all that belongs to it.
        self.foe.image.save("own.png", SimpleUploadedFile("own.png", b"x"))
        self.file += "2"
        self.run_command("saved_texts", "save", self.file, "foe:reitdrache")
        self.foe.image.delete()
        type(self.foe).objects.update(image_focal_x=1)
        self.assertIn("Left 2", self.restore("--overwrite"))
        # Another object with the same id is left alone.
        type(self.foe).objects.update(created_at="2020-01-01T00:00Z")
        self.assertIn("another object", self.restore("--overwrite"))

        for name in ("foe:nobody", "dog:rex", "entity:x", "foe"):
            with self.subTest(name), self.assertRaises(CommandError):
                self.run_command("saved_texts", "save", self.file + "3", name)

    def approved(self, foe=None, de=None, en=None, **fields):
        """The entry of ``foe`` (or an entity) in a file of approved texts, right for
        what is stored; ``de`` and ``en`` replace some of its texts."""
        foe = foe or self.foe
        page = WikiPage.objects.get(pk=foe.wiki_page_id)
        kind = foe._meta.model_name
        if kind == "foe":
            entry = {"foe": foe.slug}
        else:
            entry = {"entity": foe.pk, "name": foe.name_de}
        entry |= {"page": page.slug, "world": page.world.slug}
        for language, given in (("de", de), ("en", en)):
            entry[language] = {
                f"old_{kind}": getattr(foe, f"{foe.shown_text_field}_{language}") or "",
                "old_opening": page_opening(getattr(page, f"text_{language}")),
                "new": None,
                **(given or {}),
            }
        return entry | fields

    def move(self, *entries, options=(), **content):
        texts = Path(self.file).with_name("approved.json")
        texts.write_text(json.dumps({"version": 1, "foes": entries, **content}))
        return self.run_command("move_texts_to_wiki", str(texts), self.file, *options)

    def entity(self, name, page, **texts):
        from apps.pantheon.models import Entity, EntityCategory

        category, _new = EntityCategory.objects.get_or_create(name_de="Götter")
        return Entity.objects.create(
            name_de=name, category=category, wiki_page=page, **texts
        )

    def other_foe(self, name):
        """A foe with its own page and an English text."""
        page = illustrated_wiki_page(self.world, name.lower(), name_de=name)
        return type(self.foe).objects.create(
            name_de=name,
            slug=name.lower(),
            type=self.foe.type,
            wiki_page=page,
            short_description_de="Alt.",
            short_description_en="Old.",
        )

    def test_approved_texts_become_the_openings_of_the_pages(self):
        new = "Neu und [[groto|*groß*]]."
        pages = WikiPage.objects.filter(pk=self.page.pk)
        pages.update(
            text_de="# Titel\r\n\r\nWikieinstieg.\r\n\r\nRest.\r\n", text_en=""
        )
        before = self.state()
        self.foe.refresh_from_db()
        changed, untouched = self.other_foe("Wolf"), self.other_foe("Bär")
        # Line endings and the whitespace around a text don't count.
        entries = [
            self.approved(
                de={"old_opening": " Wikieinstieg.\n", "new": f"{new}\n"},
                en={"new": "Brand new."},
            ),
            self.approved(changed, de={"old_foe": "Uralt.", "new": "X."}),
            self.approved(untouched, en={"new": "English only."}),
        ]
        self.entity("Drachengott", self.page)
        out = self.move(*entries, options=["--dry-run"])
        self.assertIn("Also linked to the page: Drachengott", out)
        self.assertIn("Would change 2, nothing to change at 0, left 1, of 3.", out)
        self.assertEqual(self.state(), before)
        self.assertFalse(Path(self.file).exists())

        out = self.move(*entries)
        for text in ("in the file: Uralt.", "now:         Alt.", f"new        : {new}"):
            self.assertIn(text, out)
        for foe in (self.foe, changed, untouched):
            foe.refresh_from_db()
        page = pages.get()
        self.assertEqual(page.text_de, f"# Titel\r\n\r\n{new}\r\n\r\nRest.\r\n")
        self.assertEqual(page.text_en, "Brand new.")
        self.assertEqual(self.foe.short_description_de, "")
        for language, text in (
            ("de", "Neu und [[groto|groß]]."),
            ("en", "Brand new."),
        ):
            with translation.override(language):
                self.assertEqual(self.foe.shown_text(NO_VIEWER).linked, text)
        self.assertEqual(changed.short_description_de, "Alt.")
        self.assertEqual(
            (untouched.short_description_de, untouched.short_description_en),
            ("Alt.", ""),
        )
        (version,) = Version.objects.get_for_object(page)
        self.assertIn("foe reitdrache", version.revision.comment)

        # Once more: nothing left to do, and the file stays.
        saved, self.file = self.file, self.file + "2"
        self.assertIn("Changed 0, nothing to change at 2, left 1", self.move(*entries))
        self.assertFalse(Path(self.file).exists())
        self.file = saved
        with self.assertRaisesMessage(CommandError, "exists already"):
            self.move(*entries)

        # Single objects of the file, then the rest without what changed since.
        with self.assertRaisesMessage(CommandError, "not in the file"):
            self.restore("foe:wolf")
        # One half alone says what the other one shows.
        out = self.restore("--dry-run", "foe:reitdrache")
        self.assertIn(f"page {page.pk} ({page}) is in the file too and would st", out)
        self.assertIn("de: Neu und [[groto|groß]].", out)
        out = self.restore(f"page:{untouched.wiki_page.slug}")
        self.assertIn(f"foe {untouched.pk} (Bär) is in the file too and stays", out)
        self.assertNotIn("Reitdrache", out)
        self.assertNotIn(
            "in the file too",
            self.restore(f"foe:{untouched.slug}", f"page:{untouched.wiki_page.slug}"),
        )
        untouched.refresh_from_db()
        self.assertEqual(untouched.short_description_en, "Old.")
        self.assertEqual(pages.get().text_en, "Brand new.")
        pages.update(text_de="Neuer")
        self.assertIn("text_de: changed again", self.restore())
        self.restore("--overwrite")
        self.assertEqual(self.state(), before)

    def test_the_list_of_entities_empties_what_the_page_shows_anyway(self):
        pages = {}
        for name, text in {
            "same": "Ein *Gott* des [[groto|Sturms]].\r\n\r\nRest.",
            "contained": "Ein alter Gott des Sturms und der See, sehr alt.",
            "different": "Etwas anderes.",
            "lost-link": "Ein Gott des Sturms.",
            "empty": "Ein Gott des Sturms.",
            "homebrew": "Ein Gott des Sturms.",
        }.items():
            pages[name] = illustrated_wiki_page(self.world, name, name_de=name)
            WikiPage.objects.filter(pk=pages[name].pk).update(text_de=text, text_en="")
        own = {
            "same": "Ein Gott\r\ndes Sturms.",
            "contained": "Ein Gott des Sturms und der See.",
            "lost-link": "Ein Gott des [[groto|Sturms]].",
            "empty": "",
        }
        entities = {
            name: self.entity(
                name, page, description_de=own.get(name, "Ein Gott des Sturms.")
            )
            for name, page in pages.items()
        }
        type(self.foe.wiki_page).objects.filter(pk=pages["same"].pk).update(
            text_en="A god."
        )
        entities["homebrew"].is_homebrew = True
        entities["homebrew"].save()
        listed = Path(self.file).with_name("listed.json")
        self.run_command("list_entity_openings", str(listed))
        with self.assertRaises(CommandError):
            self.run_command("list_entity_openings", str(listed))
        rows = json.loads(listed.read_text())["entities"]
        self.assertEqual(
            {row["name"]: (row["de"]["status"], row["en"]["status"]) for row in rows},
            {
                "same": ("same", "empty"),
                "contained": ("contained", "empty"),
                "different": ("different", "empty"),
                "lost-link": ("contained", "empty"),
            },
        )
        self.assertEqual(
            [row["name"] for row in rows if row["de"]["new"] is not None], ["same"]
        )

        # As it is, the file only empties the one text.
        before = list(WikiPage.objects.order_by("pk").values())
        out = self.run_command("move_texts_to_wiki", str(listed), self.file)
        self.assertIn("Changed 1, nothing to change at 3, left 0, of 4.", out)
        self.assertEqual(list(WikiPage.objects.order_by("pk").values()), before)
        same = entities["same"]
        same.refresh_from_db()
        self.assertEqual(same.description_de, "")
        records = json.loads(Path(self.file).read_text())["records"]
        self.assertEqual([entry["kind"] for entry in records], ["entity"])
        self.restore(f"entity:{same.pk}")
        same.refresh_from_db()
        self.assertEqual(same.description_de, own["same"])

    def test_objects_that_share_a_page_need_the_same_opening(self):
        pages = WikiPage.objects.filter(pk=self.page.pk)
        pages.update(text_de="Wikieinstieg.")
        god = self.entity("Gott", self.page, description_de="Alt.")
        twin = self.entity("Zwilling", self.page)
        new, other = {"new": "Neu."}, {"new": "Anders."}
        changed = {"old_entity": "Uralt.", "new": "Neu."}
        for name, entries, text in (
            ("another text", [(god, new), (self.foe, other)], "different new"),
            # It has none of its own, so it would show the new one.
            ("no text", [(god, new), (twin, None)], "different new openings"),
            ("one is skipped", [(god, changed), (self.foe, new)], "is left as it is"),
        ):
            with self.subTest(name):
                file = {"foes": [], "entities": []}
                for obj, de in entries:
                    section = "foes" if obj == self.foe else "entities"
                    file[section].append(self.approved(obj, de=de))
                out = self.move(*file["foes"], entities=file["entities"])
                self.assertIn(text, out)
                self.assertIn("Changed 0, nothing to change at 0, left 2", out)
                self.assertEqual(pages.get().text_de, "Wikieinstieg.")

        entities = [self.approved(god, de=new), self.approved(twin, de=new)]
        out = self.move(self.approved(de=new), entities=entities)
        self.assertIn("Changed 3", out)
        self.assertEqual(pages.get().text_de, "Neu.")
        for obj in (god, twin, self.foe):
            obj.refresh_from_db()
            with translation.override("de"):
                self.assertEqual(obj.shown_text(NO_VIEWER).plain, "Neu.")
        self.restore()
        god.refresh_from_db()
        self.assertEqual(god.description_de, "Alt.")
        self.assertEqual(pages.get().text_de, "Wikieinstieg.")

        renamed = self.approved(god, de=new) | {"name": "Götze"}
        self.file += "2"
        self.assertIn("its name is Gott", self.move(entities=[renamed]))
        with self.assertRaisesMessage(CommandError, "entity is no id"):
            self.move(entities=[renamed | {"entity": "gott"}])

    def test_a_foe_that_must_not_change_is_left_as_it_is(self):
        from apps.rules.models import Extension

        before = self.state()
        wolf = self.other_foe("Wolf")
        core = Extension.objects.create(name_de="Kern", identifier="kern")
        new = {"new": "Neu."}
        cases = {
            "there is no such foe": ({}, {"foe": "nobody"}),
            "its wiki page is reitdrache": ({}, {"page": "thyria"}),
            "in the world saved-core": ({}, {"world": "elsewhere"}),
            "it is homebrew": ({"foe": {"is_homebrew": True}}, {}),
            "it has no wiki page": ({"foe": {"wiki_page": None}}, {}),
            "not everyone can read": ({"page": {"is_active": False}}, {}),
            "holds a picture": ({"page": {"text_de": "{{bild}} Text."}}, {}),
            # English has no text and falls back to German, which would change.
            "en: it would show another text": ({"page": {"text_en": ""}}, {}),
        }
        for reason, (stored, fields) in cases.items():
            with self.subTest(reason), transaction.atomic():
                entry = self.approved(de=new) | fields
                for name, obj in (
                    ("foe", self.foe),
                    ("page", self.page),
                    ("world", self.world),
                ):
                    if name in stored:
                        type(obj).objects.filter(pk=obj.pk).update(**stored[name])
                if "page" in stored:
                    entry = self.approved(de=new)
                changed = self.state()
                out = self.move(entry, self.approved(wolf, de=new))
                self.assertIn(reason, out)
                # The others of the group go on.
                self.assertIn("Changed 1, nothing to change at 0, left 1", out)
                self.assertEqual(self.state(), changed)
                Path(self.file).unlink()
                transaction.set_rollback(True)
        self.assertEqual(self.state(), before)

        self.foe.extensions.add(core)
        entry = self.approved(de=new)
        self.assertIn("also belongs to Kern", self.move(entry))
        self.assertEqual(self.state(), before)
        self.move(entry, options=["--also-elsewhere", "reitdrache"])
        self.assertNotEqual(self.state(), before)

    def test_a_bad_file_of_approved_texts_changes_nothing(self):
        before = self.state()
        good = self.approved(de={"new": "Neu."})
        cases = {
            "version 1": ([good], {"version": 2}),
            "gods is unknown": ([good], {"gods": []}),
            "is empty": ([], {}),
            "in the file twice": ([good, good], {}),
            "en is missing": ([{k: v for k, v in good.items() if k != "en"}], {}),
            "page is no slug": ([good | {"page": 5}], {}),
            "old_foe is no text": ([self.approved(de={"old_foe": None})], {}),
            "it is empty": ([self.approved(de={"new": " "})], {}),
            "81 words": ([self.approved(de={"new": "Wort " * 81})], {}),
            "more than one": ([self.approved(de={"new": "Eins.\n\nZwei."})], {}),
            "a heading": ([self.approved(de={"new": "# Eins\nZwei."})], {}),
            "a list": ([self.approved(de={"new": "- Eins"})], {}),
            "a picture": ([self.approved(de={"new": "Eins {{bild}}."})], {}),
        }
        for message, (entries, content) in cases.items():
            with (
                self.subTest(message),
                self.assertRaisesMessage(CommandError, message),
            ):
                self.move(*entries, **content)
            self.assertEqual(self.state(), before)

        # Nor without the way back.
        self.file = str(Path(self.file).parent / "missing" / "texts.json")
        texts = Path(self.file).parent.parent / "approved.json"
        texts.write_text(json.dumps({"version": 1, "foes": [good]}))
        with self.assertRaises(CommandError):
            self.run_command("move_texts_to_wiki", str(texts), self.file)
        self.assertEqual(self.state(), before)

    def test_an_edit_at_the_same_moment_is_not_lost(self):
        """Between looking the objects up and locking them."""
        from apps.worlds import approved_openings, text_backup

        # A stand-in for the wait: the edit is there once the lock is held.
        pages = WikiPage.objects.filter(pk=self.page.pk)
        lock = text_backup.lock

        def edit_then_lock(edit):
            def edited(*objects):
                edit()
                lock(*objects)

            return patch.object(text_backup, "lock", edited)

        lock_all = approved_openings._lock

        def edited(entries):
            pages.update(text_de="Gerade geändert.")
            return lock_all(entries)

        entry = self.approved(de={"new": "Neu."})
        with patch.object(approved_openings, "_lock", edited):
            self.assertIn("now:         Gerade geändert.", self.move(entry))
        self.assertEqual(pages.get().text_de, "Gerade geändert.")

        def give_original():
            from apps.characters.tests import make_character

            page = WikiPage.objects.get(pk=self.person_page.pk)
            page.character = make_character(None, wiki_page=page)
            page.save()

        with (
            edit_then_lock(give_original),
            self.assertRaisesMessage(CommandError, "has an original already"),
        ):
            self.run_command(
                "create_person_original",
                self.person.slug,
                "thyria",
                self.file + "2",
            )

    def test_a_damaged_file_restores_nothing(self):
        self.run_command("saved_texts", "save", self.file, "foe:reitdrache")
        good = Path(self.file).read_text()
        content = json.loads(good)
        del content["records"][0]["before"]["image"]
        for name, text in (
            ("cut off", good[:-20]),
            ("a missing value", json.dumps(content)),
            ("another file", "[]"),
        ):
            Path(self.file).write_text(text)
            with self.subTest(name), self.assertRaises(CommandError):
                self.restore()

    def test_an_original_is_copied_from_a_character_and_deleted_again(self):
        Character = type(self.person)
        before = self.state()
        args = ("create_person_original", self.person.slug, "thyria", self.file)
        self.run_command(*args, dry_run=True)
        self.assertEqual(Character.objects.count(), 1)

        self.run_command(*args)
        self.person_page.refresh_from_db()
        original = self.person_page.character
        self.assertTrue(original.is_original)
        self.assertTrue(self.person_page.is_person)
        self.assertEqual(original.name, "Thyria")
        self.assertEqual(original.shown_image_owner(NO_VIEWER), self.person_page)
        with self.assertRaises(CommandError):
            self.run_command(*args[:3], self.file + "2")

        self.assertIn("is deleted", self.restore("--dry-run"))
        self.assertEqual(Character.objects.count(), 2)
        with transaction.atomic():
            # With another original since, the page stays that of a person.
            from apps.characters.tests import make_character

            other = make_character(None, name="Andere", wiki_page=self.person_page)
            self.person_page.set_original(other)
            self.assertIn("Left 2", self.restore())
            self.person_page.refresh_from_db()
            self.assertTrue(self.person_page.is_person)
            transaction.set_rollback(True)
        self.restore()
        self.assertEqual(self.state(), before)
        self.assertEqual(Character.objects.get(), self.person)

    def test_an_original_publishes_only_what_the_command_lists(self):
        from apps.armory.models import Item, ItemType
        from apps.rules.models import StatusEffect

        Character = type(self.person)
        backdrop = SimpleUploadedFile("tower.png", b"x")
        self.person.backdrop_image.save("tower.png", backdrop, save=False)
        self.person.backdrop_copyright = "Jemand"
        self.person.image_copyright = "Bildautor"
        self.person.image_copyright_url = "https://example.com/bild"
        self.person.image_focal_x = 7
        for name, value in {
            "date_of_birth": "119 EC",
            "health": 1,
            "stress": 3,
            "grace": 4,
            "attitude": 0,
            "reputation": 220,
        }.items():
            setattr(self.person, name, value)
        self.person.save()
        kind = ItemType.objects.create(name_de="Dinge")
        item, brewed = (
            Item.objects.create(
                name_de=name, type=kind, weight=1, price=1, is_homebrew=is_homebrew
            )
            for name, is_homebrew in (("Fackel", False), ("Geheimding", True))
        )
        self.person.characteritem_set.create(item=item, charges_used=2)
        self.person.characterstatuseffect_set.create(
            status_effect=StatusEffect.objects.create(name_de="Vergiftet")
        )

        def create(*options, name="1"):
            return self.run_command(
                "create_person_original",
                self.person.slug,
                "thyria",
                self.file + name,
                *options,
            )

        # What would get out by accident stops the command, by name.
        brewed_row = self.person.characteritem_set.create(item=brewed)
        companion = self.person.characterfoe_set.create(
            foe=self.foe, name="Rex", health=1, max_health=5
        )
        for options in ((), ("--dry-run",), ("--with", "backdrop")):
            with self.subTest(options), self.assertRaises(CommandError) as raised:
                create(*options)
            self.assertIn("Geheimding", str(raised.exception))
            self.assertIn("Rex", str(raised.exception))

        everything = ("backdrop", "homebrew", "companions", "reputation", "currency")
        media = set(Path(settings.MEDIA_ROOT).rglob("*.png"))
        listed = create("--dry-run", "--with", *everything)
        for text in ("119 EC", "Fackel", "Geheimding", "Rex", "220", "tower"):
            self.assertIn(text, listed)
        self.assertEqual(set(Path(settings.MEDIA_ROOT).rglob("*.png")), media)
        self.assertEqual(Character.objects.count(), 1)
        with transaction.atomic():
            create("--with", *everything)
            copy = Character.objects.get(name="Thyria").characterfoe_set.get()
            self.assertEqual(copy.health, 5)
            transaction.set_rollback(True)

            files = set(Path(settings.MEDIA_ROOT).rglob("*.png")) - media
            self.assertTrue(files)
            for file in files:
                file.unlink()
        # The page's old state can't be saved: no original and no files of it.
        Path(self.file + "3").touch()
        for name, message in (("3", "exists already"), ("/no/file", "No such file")):
            with self.subTest(name), self.assertRaisesMessage(CommandError, message):
                create("--with", *everything, name=name)
        self.assertEqual(set(Path(settings.MEDIA_ROOT).rglob("*.png")), media)
        self.assertEqual(Character.objects.count(), 1)

        # After an error behind the commit the original is there, with its files.
        saved = text_backup.saved

        @contextmanager
        def saved_too_late(*args):
            with saved(*args):
                yield
            raise ValueError("too late")

        with (
            patch.object(text_backup, "saved", saved_too_late),
            self.assertRaisesMessage(CommandError, "too late"),
        ):
            create("--with", *everything, name="4")
        backdrop = Character.objects.get(name="Thyria").backdrop_image
        self.assertTrue(backdrop.storage.exists(backdrop.name))
        self.run_command("saved_texts", "restore", self.file + "4")
        self.assertEqual(Character.objects.count(), 1)

        brewed_row.delete()
        companion.delete()
        listed = create("--dry-run")
        self.assertIn("Fackel", listed)
        attitude = Character._meta.get_field("attitude").verbose_name
        self.assertIn(f"  {attitude}: 0\n", listed)
        for text in (
            "Lehrmeisterin",
            "220",
            "tower",
            "Jemand",
            "Vergiftet",
            "Bildautor",
        ):
            self.assertNotIn(text, listed.split("can read:")[1])
        create(name="2")
        original = Character.objects.get(name="Thyria")
        self.assertIsNone(original.cloned_from)
        self.assertFalse(original.backdrop_image)
        self.assertIsNone(original.image_copyright)
        self.assertIsNone(original.image_copyright_url)
        self.assertEqual(original.image_focal_x, 50)
        self.assertEqual(original.date_of_birth, "119 EC")
        self.assertEqual(
            (original.health, original.arcana, original.stress, original.grace),
            (original.max_health, original.max_arcana, 0, 0),
        )
        self.assertEqual(original.reputation_available, 0)
        self.assertEqual(original.characteritem_set.get().charges_used, 0)
        for rows in ("characternote_set", "contact_set", "characterstatuseffect_set"):
            self.assertFalse(getattr(original, rows).exists())

    def test_an_original_can_follow_another_entity(self):
        from apps.pantheon.models import Entity, EntityCategory
        from apps.rules.models import Extension

        Character = type(self.person)
        pantheon, elsewhere = (
            Extension.objects.create(name_de=name, identifier=name)
            for name in ("pantheon", "elsewhere")
        )
        demons = EntityCategory.objects.create(name_de="Dämonen")

        def entity(name, extension=pantheon, **fields):
            created = Entity.objects.create(name_de=name, category=demons, **fields)
            created.extensions.add(extension)
            return created

        own, other = entity("Thzularn"), entity("Brahas")
        self.person.entity = own
        self.person.save()

        def create(entity_id, *options):
            return self.run_command(
                "create_person_original",
                self.person.slug,
                "thyria",
                self.file,
                "--entity",
                str(entity_id),
                *options,
            )

        def refused(entity_id, message):
            with (
                self.subTest(message),
                self.assertRaisesMessage(CommandError, message),
            ):
                create(entity_id)

        refused(other.pk, "doesn't have the extension Pantheon")
        self.person.extensions.add(pantheon)
        refused(0, "There is no entity 0")
        refused(entity("Fremd", elsewhere).pk, "none of the extensions")
        foreign = entity("Hausgott", is_homebrew=True)
        refused(foreign.pk, "homebrew of others")
        mine = entity("Eigener", is_homebrew=True, homebrew_character=self.person)
        refused(mine.pk, "it has homebrew: Eigener")
        self.assertEqual(Character.objects.count(), 1)

        self.assertIn("the same as the copied", create(own.pk, "--dry-run"))
        before = self.state()
        for options in (("--dry-run",), ()):
            out = create(other.pk, *options)
            self.assertIn(f"follows Brahas ({other.pk}), not the one of", out)
            self.assertNotIn("Thzularn", out)
        self.assertEqual(Character.objects.get(name="Thyria").entity, other)
        self.assertNotIn("Brahas", Path(self.file).read_text())
        self.restore()
        self.assertEqual(self.state(), before)

    def test_an_original_can_have_approved_values_of_its_own(self):
        """``--values``: what the file names and nothing else differs, and the
        original only exists if it is exactly as the file expects."""
        from apps.armory.models import Item, ItemType, Weapon, WeaponType
        from apps.rules.models import (
            Attribute,
            Extension,
            Skill,
            Template,
            TemplateCategory,
        )
        from apps.vehicles.models import Vehicle, VehicleType

        Character = type(self.person)
        core = Extension.objects.filter(is_mandatory=True).first()
        core = core or Extension.objects.create(
            name_de="Kern", identifier="core-values", is_mandatory=True
        )
        magic, epoch = (
            Extension.objects.create(name_de=name, identifier=name, type=kind)
            for name, kind in (("Zaubereien", "x"), ("Vorzeit", "e"))
        )
        strength = Attribute.objects.create(
            name_de="Stärke", identifier="values-strength", kind="phy"
        )
        Skill.objects.create(name_de="Ringen", kind="p", reference_attribute_1=strength)
        for attribute in Attribute.objects.all():
            self.person.characterattribute_set.create(attribute=attribute)
        for skill in Skill.objects.all():
            self.person.characterskill_set.create(skill=skill)
        category = TemplateCategory.objects.create(name_de="Berufe")
        weapon_type = WeaponType.objects.create(name_de="Klingen")
        item_type = ItemType.objects.create(name_de="Dinge")

        def create(model, name, extension=core, **fields):
            created = model.objects.create(name_de=name, **fields)
            created.extensions.add(extension)
            return created

        gear = {"weight": 1, "price": 1}
        guard, wizard = (
            create(Template, name, extension, category=category, cost=cost)
            for name, extension, cost in (("Wache", core, 3), ("Magier", magic, 7))
        )
        guard.templatemodifier_set.create(attribute=strength, attribute_modifier=1)
        wizard.templatemodifier_set.create(attribute=strength, attribute_modifier=2)
        self.person.add_template(guard)
        sword, sabre = (
            create(Weapon, name, type=weapon_type, **gear)
            for name in ("Schwert", "Säbel")
        )
        kept = self.person.characterweapon_set.create(weapon=sword)
        # Of a later epoch, but the character has it.
        rapier = create(Weapon, "Degen", epoch, type=weapon_type, **gear)
        self.person.characterweapon_set.create(weapon=rapier)
        axe = create(Weapon, "Streitaxt", epoch, type=weapon_type, **gear)
        torch, hatbox = (
            create(Item, name, type=item_type, **gear)
            for name in ("Fackel", "Hutschachtel")
        )
        brewed = create(Item, "Geheimding", type=item_type, is_homebrew=True, **gear)
        for item in (torch, brewed):
            self.person.characteritem_set.create(item=item)

        self.person.date_of_birth = "119 EC"
        self.person.save()
        vehicle = Vehicle.objects.create(
            name_de="Karren", type=VehicleType.objects.create(name_de="Wagen")
        )
        self.person.charactervehicle_set.create(vehicle=vehicle, name="Beule")

        def entry(obj, **more):
            return {"id": obj.pk, "name": obj.name_de, **more}

        person = Character.objects.get(pk=self.person.pk)
        values = {
            "wiki_page": "/worlds/saved-core/wiki/thyria.md",
            "source_npc": f"/characters/{self.person.slug}.md",
            "size": 190,
            "deity": None,
            "extensions": [entry(magic)],
            "templates": [entry(wizard, cost=7, category="Berufe")],
            "templates_cost": 7,
            "weapons": [entry(sword, quantity=2), entry(sabre), entry(rapier)],
            "items": [entry(hatbox, path=f"/items/{hatbox.pk}.md", quantity=3)],
            "own_names": ["Beule"],
            "expected": {
                "attributes": {
                    row.attribute.name: row.value
                    for row in person.characterattribute_set.all()
                }
                | {"Stärke": 3},
                "skills": {
                    row.skill.name: row.value for row in person.characterskill_set.all()
                }
                | {"Ringen": 3},
                "knowledge": {},
                "aspect_bonuses": {},
            },
        }
        source = str(Path(self.file).with_name("values.json"))
        rows = (
            "characterweapon_set",
            "characteritem_set",
            "charactertemplate_set",
            "extensions",
        )

        def source_state():
            person = Character.objects.get(pk=self.person.pk)
            return [self.state()] + [
                list(getattr(person, name).order_by("pk").values()) for name in rows
            ]

        def run(content, *options):
            Path(source).write_text(json.dumps({"persons": [content]}))
            return self.run_command(
                "create_person_original",
                self.person.slug,
                "thyria",
                self.file,
                "--values",
                source,
                *options,
            )

        before = source_state()
        expected = values["expected"]
        for message, changes in {
            "colour is unknown": {"colour": "red"},
            "charges is unknown": {"items": [entry(hatbox, charges=1)]},
            "no person for": {"wiki_page": "/worlds/other/wiki/thyria.md"},
            "copies /characters/other.md": {"source_npc": "/characters/other.md"},
            "is Hutschachtel, not Hut": {"items": [{"id": hatbox.pk, "name": "Hut"}]},
            "is not the id": {"items": [entry(hatbox, path="/items/0.md")]},
            "is there twice": {"items": [entry(hatbox), entry(hatbox)]},
            "extensions: Geheimding": {"items": [entry(brewed)]},
            "extensions: Magier": {"extensions": []},
            "extensions: Streitaxt": {"weapons": [entry(axe)]},
            "more than the character has (1)": {"weapons": [entry(rapier, quantity=2)]},
            "can be added: Vorzeit": {"extensions": [entry(epoch)]},
            "costs 7, not 8": {"templates": [entry(wizard, cost=8)]},
            "lineage: the character has": {"lineage": "Elfen"},
            "items, name: ['Kiste'] is not a text": {
                "items": [{"id": hatbox.pk, "name": ["Kiste"]}]
            },
            "aspect_bonuses, knowledge is missing": {
                "expected": {key: expected[key] for key in ("attributes", "skills")}
            },
            "list in own_names: Beule": {"own_names": []},
            "nothing is called Rostlaube": {"own_names": ["Beule", "Rostlaube"]},
            "7, expected 9": {"templates_cost": 9},
            "Stärke: 3, expected 5\nRingen: 3, expected nothing": {
                "expected": expected
                | {
                    "attributes": expected["attributes"] | {"Stärke": 5},
                    "skills": {
                        k: v for k, v in expected["skills"].items() if k != "Ringen"
                    },
                }
            },
            "Kochen: not there, expected 2": {
                "expected": expected | {"knowledge": {"Kochen": 2}}
            },
        }.items():
            with (
                self.subTest(message),
                self.assertRaises(CommandError) as raised,
            ):
                run(values | changes)
            self.assertIn(message.casefold(), str(raised.exception).casefold())
        with self.assertRaisesMessage(CommandError, "leave out --entity"):
            run(values, "--entity", "none")
        self.assertEqual(Character.objects.count(), 1)
        self.assertEqual(source_state(), before)

        listed = run(values, "--dry-run")
        self.assertIn("on the character already: Degen, Karren.", listed)
        birth = Character._meta.get_field("date_of_birth").verbose_name
        unchecked = listed.split("nothing compared them: ")[1]
        self.assertIn(str(birth), unchecked)
        self.assertIn(str(Vehicle._meta.verbose_name), unchecked)
        self.assertNotIn("weapon", unchecked)
        for text in (
            "*190",
            "*Magier",
            "Beule (own name of Karren)",
            "Schwert, *Schwert, *Säbel",
            "*3 Hutschachtel",
        ):
            self.assertIn(text, listed)
        for text in ("Wache", "Fackel", "Geheimding"):
            self.assertNotIn(text, listed)
        self.assertEqual(Character.objects.count(), 1)

        run(values)
        self.assertEqual(source_state()[1:], before[1:])
        original = Character.objects.get(name="Thyria")
        self.assertEqual(original.reputation, 7)
        self.assertEqual(original.characteritem_set.get().quantity, 3)
        self.assertIn(magic, original.extensions.all())
        self.assertTrue(type(kept).objects.filter(pk=kept.pk).exists())
        self.restore()
        self.assertEqual(source_state(), before)

    def test_an_original_can_follow_no_entity(self):
        from apps.pantheon.models import Entity, EntityCategory

        demons = EntityCategory.objects.create(name_de="Dämonen")
        self.person.entity = Entity.objects.create(name_de="Thzularn", category=demons)
        self.person.save()
        args = ("create_person_original", self.person.slug, "thyria", self.file)
        out = self.run_command(*args, "--entity", "none")
        self.assertIn("follows no entity", out)
        self.assertNotIn("Thzularn", out)
        self.assertIsNone(type(self.person).objects.get(name="Thyria").entity)
