import io
import re

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from taflor_server import api

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.plots.models import Location, Plot, PlotElement
from apps.portal.templatetags.portal_extras import absolute_url
from apps.portal.views import IndexView
from apps.rules.models import Extension, Lineage
from apps.table_phasesix.tests.utils import make_table
from apps.worlds.models import World, WorldLeadImage

BRAND_HOST = "brand.example"


def png(name="art.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 18), "#335577").save(buffer, "PNG")
    return ContentFile(buffer.getvalue(), name)


def portrait_png(name="portrait.png"):
    """A portrait picture: red in its upper fifth, where a face would be, blue below."""
    image = Image.new("RGB", (60, 180), "#0000ff")
    image.paste((255, 0, 0), (0, 0, 60, 36))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return ContentFile(buffer.getvalue(), name)


@override_settings(ALLOWED_HOSTS=["testserver", BRAND_HOST])
class IndexTestData(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("index-gm")
        cls.player = User.objects.create_user("index-player")
        cls.stranger = User.objects.create_user("index-stranger")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.world_extension = Extension.objects.create(
            name_de="Vellmoor", identifier="vd2-vellmoor", type="w"
        )
        cls.epoch = Extension.objects.create(
            name_de="Gaslight", identifier="vd2-gas", type="e"
        )
        cls.brand_extension = Extension.objects.create(
            name_de="Brand", identifier="vd2-brand", type="w"
        )
        cls.brand = World.objects.create(
            is_core=True,
            is_showcase=True,
            name_de="Brandland",
            name_en="Brandland",
            slug="brandland",
            brand_name_de="Brandland",
            brand_name_en="Brandland",
            dns_domain_name=BRAND_HOST,
            brand_logo="brand_logos/brand.png",
            extension=cls.brand_extension,
        )
        cls.pronoun = Pronoun.objects.create(nominative_de="sie", dative_de="ihr")
        cls.lineage = Lineage.objects.create(name_de="Mensch", name_en="Human")

        cls.public_campaign = cls.campaign(
            "Public moor", cls.gm, may_appear_on_start_page=True
        )
        cls.public_table = make_table(cls.public_campaign, "Manor")
        cls.private_campaign = cls.campaign(
            "Hidden moor",
            cls.gm,
            may_appear_on_start_page=True,
            visibility=Campaign.Visibility.PARTICIPANTS,
        )
        cls.brand_campaign = cls.campaign(
            "Brand campaign",
            cls.stranger,
            world=cls.brand_extension,
            may_appear_on_start_page=True,
        )
        cls.public_character = cls.character(
            "Public hero", cls.player, may_appear_on_start_page=True, image=True
        )
        cls.brand_character = cls.character(
            "Brand hero",
            cls.stranger,
            world=cls.brand_extension,
            may_appear_on_start_page=True,
            image=True,
        )
        plot = Plot.objects.create(
            name="Moor plot",
            epoch_extension=cls.epoch,
            world_extension=cls.world_extension,
            created_by=cls.gm,
            campaign=cls.public_campaign,
        )
        cls.plot_npc = cls.character(
            "Plot ghost", cls.gm, may_appear_on_start_page=True, image=True, plot=plot
        )

    @classmethod
    def campaign(cls, name, user, world=None, **fields):
        return Campaign.objects.create(
            name=name,
            created_by=user,
            world_extension=world or cls.world_extension,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
            **fields,
        )

    @staticmethod
    def plot_part(campaign, visible=True):
        """A part of the campaign's plot, shown to visitors or for the GM alone."""
        return PlotElement.objects.create(
            plot=campaign.get_or_create_plot(), name="Prologue", is_visible=visible
        )

    @classmethod
    def character(cls, name, user, world=None, image=False, **fields):
        character = Character.objects.create(
            name=name,
            created_by=user,
            lineage=cls.lineage,
            pronoun=cls.pronoun,
            currency_map=cls.currency,
            **fields,
        )
        character.extensions.set([world or cls.world_extension, cls.epoch])
        if image:
            character.image.save("face.png", png(), save=True)
        return character

    def get_index(self, user=None, host=None):
        if user is not None:
            self.client.force_login(user)
        # In English: the tests read the page's texts.
        headers = {"accept-language": "en"}
        if host:
            headers["x-forwarded-host"] = host
        return self.client.get(reverse("index"), headers=headers)

    @staticmethod
    def section_html(response, title_id):
        """The landing page section labelled by title_id."""
        content = response.content.decode()
        start = content.index(f'aria-labelledby="{title_id}"')
        return content[start : content.index("</section>", start)]

    @staticmethod
    def thumbnails(html):
        """The pictures of the img tags in html, read from the thumbnail files."""
        images = []
        for src in re.findall(r'<img src="([^"]+)"', html):
            with default_storage.open(src.removeprefix(settings.MEDIA_URL)) as file:
                images.append(Image.open(file).convert("RGB"))
        return images


class AnonymousIndexTests(IndexTestData):
    def test_the_showcase_skips_private_campaigns_and_plot_npcs(self):
        Campaign.objects.exclude(pk=self.private_campaign.pk).update(
            may_appear_on_start_page=False
        )
        Character.objects.exclude(pk=self.plot_npc.pk).update(
            may_appear_on_start_page=False
        )

        response = self.get_index()

        self.assertIsNone(response.context["showcase_campaign"])
        self.assertIsNone(response.context["showcase_character"])
        self.assertNotContains(response, self.plot_npc.get_absolute_url())
        self.assertNotContains(response, self.private_campaign.get_absolute_url())

    def test_phasesix_shows_public_content_of_every_world(self):
        response = self.get_index()

        self.assertIn(
            response.context["showcase_character"],
            {self.public_character, self.brand_character},
        )
        # The tour shows the first world with an image; this one has none.
        self.assertIsNone(response.context["tour_world"])
        self.assertEqual(response.context["worlds"], [self.brand])
        self.assertNotIn("own_characters", response.context)
        # Without lead images, the hero shows fallback art.
        self.assertIsNone(response.context["lead_image"])
        self.assertIn(
            response.context["hero_fallback_image"], IndexView.HERO_FALLBACK_IMAGES
        )
        # The tour keeps its wide cards.
        html = self.section_html(response, "index-tour-title")
        self.assertEqual({image.size for image in self.thumbnails(html)}, {(800, 450)})

    def test_the_showcase_prefers_campaigns_whose_plot_visitors_see(self):
        def showcases(host=None):
            return {
                self.get_index(host=host).context["showcase_campaign"] for _ in range(5)
            }

        # Without visible plots, campaigns with a table come first.
        self.campaign("Tableless moor", self.gm, may_appear_on_start_page=True)
        hidden = self.plot_part(self.public_campaign, visible=False)
        hidden.locations.add(Location.objects.create(plot=hidden.plot, name="Crypt"))
        self.assertEqual(showcases(), {self.public_campaign})

        # A visible link of a hidden part shows visitors the plot.
        linked = self.campaign("Linked moor", self.gm, may_appear_on_start_page=True)
        part = self.plot_part(linked, visible=False)
        part.locations.add(
            Location.objects.create(plot=part.plot, name="Gate"),
            through_defaults={"is_visible": True},
        )
        self.assertEqual(showcases(), {linked})
        linked.delete()

        told = self.campaign("Told moor", self.gm, may_appear_on_start_page=True)
        self.plot_part(told)
        response = self.get_index()
        self.assertEqual(response.context["showcase_campaign"], told)
        self.assertIsNone(response.context["showcase_campaign"].newest_table_id)
        table = make_table(told, "Inn")
        response = self.get_index()
        self.assertEqual(
            response.context["showcase_campaign"].newest_table_id, table.pk
        )
        # An archived game's tables don't open: the tour doesn't link them.
        api.archive_game(table.game)
        response = self.get_index()
        self.assertIsNone(response.context["showcase_campaign"].newest_table_id)
        api.restore_game(table.game)

        # A brand picks only its own campaigns, falling back to its own one.
        self.assertEqual(showcases(BRAND_HOST), {self.brand_campaign})
        told_brand = self.campaign(
            "Told brand",
            self.stranger,
            world=self.brand_extension,
            may_appear_on_start_page=True,
        )
        self.plot_part(told_brand)
        self.assertEqual(showcases(BRAND_HOST), {told_brand})

    def test_a_brand_shows_its_lead_image_and_only_its_own_content(self):
        lead_image = WorldLeadImage.objects.create(
            world=self.brand, image=png("lead.png"), character=self.brand_character
        )

        response = self.get_index(host=BRAND_HOST)

        self.assertEqual(response.context["lead_image"], lead_image)
        self.assertIsNone(response.context["hero_fallback_image"])
        self.assertContains(response, lead_image.image.url)
        # The link preview keeps the brand's default image, not the cut-out.
        self.assertEqual(self.og_image(response), self.default_og_image(BRAND_HOST))
        self.assertEqual(response.context["showcase_character"], self.brand_character)
        self.assertEqual(response.context["showcase_campaign"], self.brand_campaign)
        self.assertEqual(response.context["tour_world"], self.brand)
        self.assertNotIn("worlds", response.context)

    def test_a_brand_hero_shows_only_its_own_worlds_lead_images(self):
        own = WorldLeadImage.objects.create(world=self.brand, image=png("own.png"))
        other_world = World.objects.create(
            is_core=True, name_de="Sternlos", brand_name_de="Sternlos"
        )
        other = WorldLeadImage.objects.create(world=other_world, image=png("other.png"))

        brand_heroes = {
            self.get_index(host=BRAND_HOST).context["lead_image"] for _ in range(8)
        }
        self.assertEqual(brand_heroes, {own})
        # PhaseSix itself shows the lead images of every world.
        self.assertEqual(
            {self.get_index().context["lead_image"] for _ in range(30)}, {own, other}
        )
        self.assertEqual(
            self.og_image(self.get_index()), self.default_og_image("phasesix.org")
        )

    @staticmethod
    def og_image(response):
        return re.search(
            r'<meta property="og:image" content="([^"]+)"', response.text
        ).group(1)

    @staticmethod
    def default_og_image(host):
        image = "phasesix.jpg"  # The test brand has no image of its own.
        return absolute_url(static(f"img/og/{image}"), host)


class LoggedInIndexTests(IndexTestData):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.played_campaign = cls.campaign("Played moor", cls.stranger)
        cls.character("Played hero", cls.player, campaign=cls.played_campaign)
        cls.campaign("Stranger moor", cls.stranger)

    def test_users_get_their_own_characters_and_campaigns(self):
        response = self.get_index(self.gm)

        # Users get their own content instead of the hero.
        self.assertNotIn("lead_image", response.context)
        # Plot NPCs are not own characters.
        self.assertEqual(response.context["own_characters"], [])
        # The table action opens the newest table or creates the first.
        self.assertEqual(
            {c: c.newest_table_id for c in response.context["own_campaigns"]},
            {self.public_campaign: self.public_table.pk, self.private_campaign: None},
        )
        # An archived game's table isn't linked: the button lands on the table list.
        api.archive_game(self.public_table.game)
        response = self.get_index(self.gm)
        self.assertEqual(
            {c: c.newest_table_id for c in response.context["own_campaigns"]},
            {self.public_campaign: None, self.private_campaign: None},
        )
        api.restore_game(self.public_table.game)

        response = self.get_index(self.player)
        self.assertEqual(
            {c.name for c in response.context["own_characters"]},
            {"Public hero", "Played hero"},
        )
        self.assertEqual(response.context["own_campaigns"], [self.played_campaign])
        self.assertFalse(response.context["more_own_characters"])

        for number in range(IndexView.OWN_CHARACTERS):
            self.character(f"Extra hero {number}", self.player)
        response = self.get_index(self.player)
        self.assertEqual(
            len(response.context["own_characters"]), IndexView.OWN_CHARACTERS
        )
        self.assertTrue(response.context["more_own_characters"])

        # A brand lists only its characters and campaigns.
        response = self.get_index(self.stranger, host=BRAND_HOST)
        self.assertEqual(response.context["own_campaigns"], [self.brand_campaign])
        self.assertEqual(response.context["own_characters"], [self.brand_character])

    def test_archived_characters_and_campaigns_leave_the_lists(self):
        hero = Character.objects.get(name="Played hero")
        hero.set_archived(True)
        self.played_campaign.set_archived_by(self.player, True)

        response = self.get_index(self.player)
        self.assertEqual(
            {c.name for c in response.context["own_characters"]}, {"Public hero"}
        )
        self.assertEqual(response.context["own_campaigns"], [])
        # Another participant's lists don't change.
        response = self.get_index(self.stranger)
        self.assertIn(self.played_campaign, response.context["own_campaigns"])

    def test_own_characters_and_campaigns_get_square_art_or_their_sigil(self):
        self.played_campaign.image.save("moor.png", png(), save=True)

        response = self.get_index(self.player)

        html = self.section_html(response, "index-own-characters-title")
        self.assertEqual(html.count("index-square-visual"), 2)
        self.assertNotIn("catalog-card-visual", html)
        self.assertEqual([image.size for image in self.thumbnails(html)], [(600, 600)])
        self.assertIn('alt=""', html)
        # "Played hero" has no picture.
        self.assertIn("gi-delapouite-person", html)
        self.assertIn(f'href="{self.public_character.get_absolute_url()}"', html)
        html = self.section_html(response, "index-own-campaigns-title")
        self.assertIn("index-campaign-card", html)
        self.assertEqual([image.size for image in self.thumbnails(html)], [(320, 320)])
        self.assertNotIn("gi-delapouite-scroll-quill", html)
        html = self.section_html(self.get_index(self.gm), "index-own-campaigns-title")
        self.assertEqual(html.count("gi-delapouite-scroll-quill"), 2)
        self.assertEqual(self.thumbnails(html), [])

    def test_portrait_art_keeps_its_upper_part_until_a_focal_point_is_set(self):
        user = User.objects.create_user("index-painter")
        character = self.character("Portrait hero", user)
        character.image.save("portrait.png", portrait_png(), save=True)

        html = self.section_html(self.get_index(user), "index-own-characters-title")
        (thumbnail,) = self.thumbnails(html)
        red, _, blue = thumbnail.getpixel((300, 20))
        self.assertGreater(red, 200)
        self.assertLess(blue, 80)

        # A focal point at the bottom wins.
        character.image_focal_x, character.image_focal_y = 50, 100
        character.save()
        html = self.section_html(self.get_index(user), "index-own-characters-title")
        (thumbnail,) = self.thumbnails(html)
        red, _, blue = thumbnail.getpixel((300, 20))
        self.assertLess(red, 80)
        self.assertGreater(blue, 200)
