import io
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation
from PIL import Image

from apps.portal.tests.test_wrapup import YEAR, WrapUpFixtureMixin, local
from apps.portal.wrapup.og_image import (
    OG_HEIGHT,
    OG_STYLES,
    OG_WIDTH,
    OgContent,
    _logo,
    _phasesix_logo,
    og_brand,
    og_digest,
    og_stats,
    render_og_image,
)
from apps.worlds.models import World

BRAND_HOST = "brand.example"


def png(color):
    output = io.BytesIO()
    Image.new("RGBA", (40, 40), color).save(output, "PNG")
    return output.getvalue()


class WrapUpImageTests(WrapUpFixtureMixin, TestCase):
    """The Open Graph image of the player's WrapUp 2025, viewed in 2026."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.brand = World.objects.create(
            name_de="Markenwelt",
            name_en="Brand world",
            brand_name_de="Markenreiche",
            brand_name_en="Brand realms",
            slug="og-brand",
            dns_domain_name=BRAND_HOST,
            scss_file="theme/tirakan.scss",
            brand_logo=SimpleUploadedFile("og-brand.png", png("red")),
        )

    def setUp(self):
        super().setUp()
        now = patch("django.utils.timezone.now", return_value=local(2026, 12, 1, 12))
        now.start()
        self.addCleanup(now.stop)

    def image_url(self, user=None, year=YEAR):
        pk = (user or self.player).pk
        return reverse("portal:wrapup_image", kwargs={"pk": pk, "year": year})

    def get(self, url=None, language="en", **headers):
        return self.client.get(
            url or self.image_url(), headers={"accept-language": language, **headers}
        )

    def test_image_is_a_cached_jpeg_in_the_request_language(self):
        with patch(
            "apps.portal.wrapup.og_image.render_og_image", wraps=render_og_image
        ) as render:
            response = self.get()
            again = self.get()
            not_modified = self.get(if_none_match=response["ETag"])
            german = self.get(language="de")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        image = Image.open(io.BytesIO(response.content))
        self.assertEqual((image.format, image.size), ("JPEG", (OG_WIDTH, OG_HEIGHT)))
        self.assertIn("public", response["Cache-Control"])
        self.assertIn("max-age=86400", response["Cache-Control"])
        self.assertIn("Accept-Language", response["Vary"])
        self.assertEqual(again.content, response.content)
        self.assertEqual(not_modified.status_code, 304)
        # Drawn once per language; the repeat and the 304 come from the cache.
        self.assertEqual(render.call_count, 2)
        self.assertNotEqual(german["ETag"], response["ETag"])
        content = render.call_args_list[0].args[0]
        self.assertEqual(content.title, "Wrapup-player's WrapUp 2025")
        self.assertEqual(
            content.stats,
            (
                ("5", "Rolls"),
                ("16", "Dice thrown"),
                ("3", "Play days"),
                ("3", "Characters played"),
            ),
        )
        self.assertIsNotNone(content.badge)

        # A new name is a new image under a new ETag.
        User.objects.filter(pk=self.player.pk).update(username="ash@example.org")
        with patch("apps.portal.wrapup.og_image.render_og_image") as render:
            render.return_value = b"jpeg"
            renamed = self.get(if_none_match=response["ETag"])
        self.assertEqual(renamed.status_code, 200)
        # E-mail usernames show only their local part, as on the page.
        self.assertEqual(render.call_args.args[0].title, "Ash's WrapUp 2025")

    def test_image_404s_where_the_page_does(self):
        for url in (
            self.image_url(year=2022),
            self.image_url(year=2027),
            reverse("portal:wrapup_image", kwargs={"pk": 999999, "year": YEAR}),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.get(url).status_code, 404)
        # A user without rolls still has a WrapUp, and so an image.
        self.assertEqual(self.get(self.image_url(self.visitor)).status_code, 200)

    @override_settings(COMPRESS_ENABLED=False)
    @patch(
        "apps.campaigns.models.get_thumbnail",
        return_value=SimpleNamespace(url="/static/campaign.png"),
    )
    def test_page_shares_the_image_unless_the_year_is_empty(self, thumbnail):
        page = self.client.get(self.url())
        empty = self.client.get(self.url(self.visitor))

        self.assertEqual(page.context["og_image_url"], self.image_url())
        self.assertContains(page, f'content="https://phasesix.org{self.image_url()}"')
        self.assertContains(page, '<meta property="og:image:width" content="1200"/>')
        # A year without headline numbers keeps the year's art.
        self.assertIsNone(empty.context["og_image_url"])
        self.assertContains(empty, "/static/img/wrapup_2025.jpg")

    @override_settings(ALLOWED_HOSTS=[BRAND_HOST])
    def test_brand_hosts_get_their_name_logo_and_style(self):
        default = og_brand(SimpleNamespace(world=None))
        with translation.override("en"):
            brand = og_brand(SimpleNamespace(world=self.brand))

        self.assertEqual((default.name, default.domain), ("Phase Six", "phasesix.org"))
        self.assertIsNotNone(default.logo)
        self.assertEqual((brand.name, brand.domain), ("Brand realms", BRAND_HOST))
        self.assertEqual(brand.style, OG_STYLES["theme/tirakan.scss"])
        self.assertTrue(brand.logo_name.startswith("brand_logos/og-brand"))

        with patch(
            "apps.portal.wrapup.og_image.render_og_image", wraps=render_og_image
        ) as render:
            branded = self.get(host=BRAND_HOST)
        self.assertEqual(branded.status_code, 200)
        self.assertEqual(render.call_args.args[1].name, brand.name)
        # A logo that cannot be read leaves only the name.
        broken = SimpleNamespace(**{**vars(brand), "logo": io.BytesIO(b"no image")})
        self.assertTrue(render_og_image(render.call_args.args[0], broken))
        # So does one over Pillow's decompression bomb limit.
        self.assertIsNotNone(_logo(brand))
        with patch.object(Image, "MAX_IMAGE_PIXELS", 10):
            self.assertIsNone(_logo(brand))

    def test_phasesix_logo_is_looked_up_once(self):
        _phasesix_logo.cache_clear()
        self.addCleanup(_phasesix_logo.cache_clear)
        with patch(
            "apps.portal.wrapup.og_image.finders.find", return_value="/logo.png"
        ) as find:
            first = og_brand(SimpleNamespace(world=None))
            second = og_brand(SimpleNamespace(world=None))
        self.assertEqual((first.logo, second.logo), ("/logo.png", "/logo.png"))
        find.assert_called_once()

    def test_new_art_for_a_year_changes_the_digest(self):
        """Swapping a year's art file draws new images without bumping OG_VERSION."""
        content = OgContent(title="WrapUp", stats=(), badge=None, year=YEAR)
        brand = og_brand(SimpleNamespace(world=None))
        before = og_digest(content, brand)
        self.assertEqual(og_digest(content, brand), before)
        with patch(
            "apps.portal.wrapup.og_image.wrapup_art",
            return_value="img/wrapup_2023.jpg",
        ):
            self.assertNotEqual(og_digest(content, brand), before)

    def test_labels_are_singular_for_one(self):
        def hero(count):
            return SimpleNamespace(
                rolls=count, dice=count, play_days=count, characters_played=count
            )

        with translation.override("de"):
            one, two = og_stats(hero(1)), og_stats(hero(1234))
            nothing = og_stats(hero(0))

        self.assertEqual(
            one,
            (
                ("1", "Wurf"),
                ("1", "Geworfener Würfel"),
                ("1", "Spieltag"),
                ("1", "Gespielter Charakter"),
            ),
        )
        self.assertEqual(
            [label for _number, label in two],
            ["Würfe", "Geworfene Würfel", "Spieltage", "Gespielte Charaktere"],
        )
        self.assertEqual(two[0][0], "1.234")
        self.assertEqual(nothing, ())
