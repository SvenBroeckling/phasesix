import io
import re
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse
from PIL import Image

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.plots.models import Location, Plot, PlotElement
from apps.portal.views import IndexView
from apps.rules.models import Extension, Lineage
from apps.table.models import Table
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


def sandbox_reverse(exists):
    """``reverse`` for the ``{% url %}`` tag, with or without ``table:sandbox``.

    The sandbox is built in another task; the page must render either way.
    """

    def fake_reverse(viewname, *args, **kwargs):
        if viewname == "table:sandbox":
            if exists:
                return "/table/try/"
            raise NoReverseMatch(viewname)
        return reverse(viewname, *args, **kwargs)

    # The tag imports ``reverse`` when it renders.
    return patch("django.urls.reverse", fake_reverse)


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
        cls.public_table = Table.objects.create(
            campaign=cls.public_campaign, name="Manor"
        )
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
    def index_html(response):
        """The landing page content, without the navigation and the footer."""
        content = response.content.decode()
        start = content.index('<div class="atmospheric-index">')
        return content[start : content.index("<footer", start)]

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
    def test_visitors_get_the_hero_the_newcomer_steps_and_the_tour(self):
        response = self.get_index()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "New to role-playing games?")
        self.assertContains(response, "Download the rulebook")
        self.assertContains(response, reverse("rulebook:download"))
        self.assertContains(response, reverse("characters:create_character"))
        self.assertNotContains(response, "Your characters")
        self.assertNotContains(response, "Welcome,")

    def test_stale_copy_and_inline_styles_are_gone(self):
        html = self.index_html(self.get_index())

        self.assertNotIn("roll20", html.lower())
        self.assertNotIn("discord", html.lower())
        self.assertNotIn("fa-flag me-1", html)
        self.assertNotIn("<h5", html)
        self.assertNotIn("style=", html)

    def test_the_tour_opens_the_showcase_campaign_its_table_and_its_homebrew(self):
        response = self.get_index()

        self.assertEqual(response.context["showcase_campaign"], self.public_campaign)
        url = self.public_campaign.get_absolute_url()
        self.assertContains(response, f'href="{url}"')
        self.assertContains(response, f'href="{url}#homebrew"')
        self.assertContains(response, f'href="{self.public_table.get_absolute_url()}"')
        self.assertContains(response, "Watch its table")
        self.assertContains(response, reverse("worlds:list"))
        self.assertContains(response, reverse("armory:material_overview"))
        self.assertContains(response, reverse("rules:foe_list"))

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
        self.assertContains(response, f'href="{reverse("worlds:list")}"')

    def test_the_showcase_picks_campaigns_whose_plot_visitors_see(self):
        # The moor with the table has a part and a link for the GM alone.
        hidden = self.plot_part(self.public_campaign, visible=False)
        hidden.locations.add(Location.objects.create(name="Crypt"))
        told = self.campaign("Told moor", self.gm, may_appear_on_start_page=True)
        self.plot_part(told)

        for _ in range(5):
            response = self.get_index()
            self.assertEqual(response.context["showcase_campaign"], told)
        self.assertNotContains(response, "Watch its table")

        table = Table.objects.create(campaign=told, name="Inn")
        response = self.get_index()
        self.assertContains(response, f'href="{table.get_absolute_url()}"')
        self.assertContains(response, "Watch its table")

    def test_a_visible_link_of_a_hidden_part_shows_visitors_the_plot(self):
        # Without it, the moor with the table would come first.
        linked = self.campaign("Linked moor", self.gm, may_appear_on_start_page=True)
        part = self.plot_part(linked, visible=False)
        part.locations.add(
            Location.objects.create(name="Crypt"),
            through_defaults={"is_visible": True},
        )

        for _ in range(5):
            response = self.get_index()
            self.assertEqual(response.context["showcase_campaign"], linked)

    def test_without_visible_plots_campaigns_with_a_table_come_first(self):
        self.campaign("Tableless moor", self.gm, may_appear_on_start_page=True)
        self.plot_part(self.public_campaign, visible=False)

        for _ in range(5):
            response = self.get_index()
            self.assertEqual(
                response.context["showcase_campaign"], self.public_campaign
            )

    def test_without_a_showcase_campaign_the_tour_offers_create_and_material(self):
        Campaign.objects.update(may_appear_on_start_page=False)

        response = self.get_index()

        self.assertIsNone(response.context["showcase_campaign"])
        self.assertContains(response, f'href="{reverse("campaigns:create")}"')
        self.assertContains(response, "Browse the material")
        self.assertNotContains(response, "#homebrew")
        self.assertNotContains(response, "Watch its table")

    def test_a_brand_picks_only_its_own_campaigns_with_visible_plots(self):
        self.plot_part(self.public_campaign)
        told = self.campaign(
            "Told brand",
            self.stranger,
            world=self.brand_extension,
            may_appear_on_start_page=True,
        )
        self.plot_part(told)

        for _ in range(5):
            response = self.get_index(host=BRAND_HOST)
            self.assertEqual(response.context["showcase_campaign"], told)

        told.delete()
        response = self.get_index(host=BRAND_HOST)
        # The brand falls back to its own campaign, not the told moor.
        self.assertEqual(response.context["showcase_campaign"], self.brand_campaign)

    def test_a_brand_shows_only_its_own_content(self):
        response = self.get_index(host=BRAND_HOST)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["showcase_character"], self.brand_character)
        self.assertEqual(response.context["showcase_campaign"], self.brand_campaign)
        self.assertEqual(response.context["tour_world"], self.brand)
        self.assertNotIn("worlds", response.context)
        self.assertContains(response, f'href="{self.brand.get_absolute_url()}"')
        self.assertContains(response, "Explore Brandland")
        self.assertNotContains(response, self.public_character.get_absolute_url())
        self.assertNotContains(response, self.public_campaign.get_absolute_url())

    def test_the_hero_shows_fallback_art_without_lead_images(self):
        response = self.get_index()

        self.assertIsNone(response.context["lead_image"])
        fallback = response.context["hero_fallback_image"]
        self.assertIn(fallback, IndexView.HERO_FALLBACK_IMAGES)
        self.assertContains(response, static(fallback))

    def test_the_hero_shows_a_lead_image_of_the_brand(self):
        lead_image = WorldLeadImage.objects.create(
            world=self.brand, image=png("lead.png"), character=self.brand_character
        )

        response = self.get_index(host=BRAND_HOST)

        self.assertEqual(response.context["lead_image"], lead_image)
        self.assertIsNone(response.context["hero_fallback_image"])
        self.assertContains(response, lead_image.image.url)

    def test_the_tour_keeps_its_wide_cards(self):
        html = self.section_html(self.get_index(), "index-tour-title")

        self.assertIn("catalog-card-visual", html)
        self.assertNotIn("index-square-visual", html)
        self.assertEqual({image.size for image in self.thumbnails(html)}, {(800, 450)})

    def test_sandbox_links_appear_only_when_the_sandbox_exists(self):
        for exists in (False, True):
            with self.subTest(exists=exists), sandbox_reverse(exists):
                response = self.get_index()

                if exists:
                    self.assertContains(response, 'href="/table/try/"')
                    self.assertContains(response, "Try the table")
                else:
                    self.assertNotContains(response, "Try the table")


class LoggedInIndexTests(IndexTestData):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.played_campaign = cls.campaign("Played moor", cls.stranger)
        cls.character("Played hero", cls.player, campaign=cls.played_campaign)
        cls.campaign("Stranger moor", cls.stranger)

    def test_users_get_a_welcome_strip_instead_of_the_hero(self):
        response = self.get_index(self.gm)

        self.assertContains(response, "Welcome, Index-gm")
        self.assertContains(response, "Your characters")
        self.assertContains(response, "Your campaigns")
        self.assertNotContains(response, "New to role-playing games?")
        self.assertNotIn("lead_image", response.context)
        # The feature tour follows.
        self.assertContains(response, "Rules & material")

    def test_campaigns_list_the_game_master_and_the_player_roles(self):
        gm_response = self.get_index(self.gm)
        player_response = self.get_index(self.player)

        self.assertEqual(
            set(gm_response.context["own_campaigns"]),
            {self.public_campaign, self.private_campaign},
        )
        self.assertContains(gm_response, "Game master")
        self.assertEqual(
            player_response.context["own_campaigns"], [self.played_campaign]
        )
        self.assertContains(player_response, "Player")

    def test_the_table_action_opens_the_newest_table_or_creates_the_first(self):
        gm_html = self.index_html(self.get_index(self.gm))
        player_html = self.index_html(self.get_index(self.player))

        self.assertIn(f'href="{self.public_table.get_absolute_url()}"', gm_html)
        open_url = reverse(
            "table:open", kwargs={"campaign_slug": self.private_campaign.slug}
        )
        self.assertIn(f'action="{open_url}"', gm_html)
        open_url = reverse(
            "table:open", kwargs={"campaign_slug": self.played_campaign.slug}
        )
        self.assertIn(f'action="{open_url}"', player_html)
        self.assertIn("csrfmiddlewaretoken", player_html)

    def test_own_characters_skip_plot_npcs_and_other_users(self):
        response = self.get_index(self.gm)

        self.assertEqual(response.context["own_characters"], [])
        self.assertNotContains(response, self.plot_npc.get_absolute_url())
        response = self.get_index(self.player)
        self.assertEqual(
            {c.name for c in response.context["own_characters"]},
            {"Public hero", "Played hero"},
        )

    def test_many_characters_link_to_the_profile(self):
        self.assertFalse(self.get_index(self.player).context["more_own_characters"])
        for number in range(IndexView.OWN_CHARACTERS):
            self.character(f"Extra hero {number}", self.player)

        response = self.get_index(self.player)

        self.assertEqual(len(response.context["own_characters"]), 3)
        self.assertTrue(response.context["more_own_characters"])
        self.assertContains(
            response, f"{self.player.profile.get_absolute_url()}#characters"
        )

    def test_a_brand_lists_only_its_characters_and_campaigns(self):
        response = self.get_index(self.stranger, host=BRAND_HOST)

        self.assertEqual(response.context["own_campaigns"], [self.brand_campaign])
        self.assertEqual(response.context["own_characters"], [self.brand_character])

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
