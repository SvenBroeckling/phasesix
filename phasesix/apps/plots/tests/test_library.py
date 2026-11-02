from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.campaigns.models import Campaign
from apps.plots.models import HOLDING_ELEMENT_NAME, Location, Plot
from apps.rules.models import Extension
from apps.worlds.models import WikiPage, World

WORLD_HOST = "library.example.org"


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class PlotLibraryTests(TestCase):
    """The master plots on the material page."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap

        cls.staff = User.objects.create_user("library-staff", is_staff=True)
        cls.gm = User.objects.create_user("library-gm")
        cls.stranger = User.objects.create_user("library-stranger")
        cls.extension = Extension.objects.create(
            name_de="Bibliothekswelt", identifier="library-world", type="w"
        )
        hidden_extension = Extension.objects.create(
            name_de="Verborgen", identifier="library-hidden", type="w"
        )
        cls.epoch = Extension.objects.create(
            name_de="Sturmzeit", identifier="library-epoch", type="e"
        )
        cls.world = World.objects.create(
            is_core=True,
            name_de="Bibliothekswelt",
            brand_name_de="Bibliothek",
            slug="bibliothekswelt",
            extension=cls.extension,
            dns_domain_name=WORLD_HOST,
            brand_logo="brand_logos/library.png",
        )
        hidden_world = World.objects.create(
            name_de="Verborgene Welt",
            brand_name_de="Verborgen",
            slug="verborgene-welt",
            extension=hidden_extension,
            created_by=cls.gm,
        )
        WikiPage.objects.create(name_de="Hafen", slug="hafen", world=cls.world)
        WikiPage.objects.create(name_de="Gruft", slug="gruft", world=hidden_world)
        plot = {"epoch_extension": cls.epoch, "created_by": cls.staff}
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
            gm_notes="GM-NOTIZ",
        )
        chapter.locations.add(
            Location.objects.create(name="Leuchtturm", description="Hoch und weiß.")
        )
        cls.master.plotelement_set.create(
            name=HOLDING_ELEMENT_NAME, ordering=1
        ).locations.add(
            Location.objects.create(name="GM-VERSTECK", description="Nur für GMs.")
        )
        cls.hidden_master = Plot.objects.create(
            name="Fremde Gruft",
            player_abstract="Unter der [[gruft|Gruft]].",
            gm_description="",
            world_extension=hidden_extension,
            **plot,
        )
        cls.private = Plot.objects.create(
            name="Geheimer Meister",
            player_abstract="",
            gm_description="",
            world_extension=cls.extension,
            is_homebrew=True,
            **{**plot, "created_by": cls.gm},
        )
        campaign = Campaign.objects.create(
            name="Laufend",
            created_by=cls.gm,
            world_extension=cls.extension,
            epoch_extension=cls.epoch,
            currency_map=CurrencyMap.objects.create(name="Library coins"),
        )
        Plot.objects.create(
            name="Kampagnenplot",
            player_abstract="",
            gm_description="",
            world_extension=cls.extension,
            campaign=campaign,
            **plot,
        )

    def plot_url(self, plot):
        return reverse("plots:library_plot", kwargs={"pk": plot.pk})

    def test_the_generic_site_lists_the_published_masters_of_every_world(self):
        response = self.client.get(reverse("plots:library"))

        self.assertContains(response, self.plot_url(self.master))
        self.assertContains(response, self.plot_url(self.hidden_master))
        self.assertNotContains(response, "Geheimer Meister")
        self.assertNotContains(response, "Kampagnenplot")

    def test_a_world_lists_only_its_own_masters(self):
        response = self.client.get(reverse("plots:library"), HTTP_HOST=WORLD_HOST)

        self.assertContains(response, self.plot_url(self.master))
        self.assertNotContains(response, "Fremde Gruft")
        status = self.client.get(
            self.plot_url(self.hidden_master), HTTP_HOST=WORLD_HOST
        ).status_code
        self.assertEqual(status, 404)

    def test_a_private_master_is_shown_to_its_owner_only(self):
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.plot_url(self.private)).status_code, 404)

        self.client.force_login(self.gm)
        response = self.client.get(reverse("plots:library"))
        self.assertContains(response, "Geheimer Meister")
        self.assertEqual(self.client.get(self.plot_url(self.private)).status_code, 200)

    def test_the_plot_page_tells_only_the_player_texts(self):
        self.client.force_login(self.stranger)
        response = self.client.get(self.plot_url(self.master))

        for text in ("Das Wasser steigt", "SPIELER-KAPITEL", "Leuchtturm"):
            self.assertContains(response, text)
        for text in ("GM-BESCHREIBUNG", "GM-NOTIZ", "GM-VERSTECK"):
            self.assertNotContains(response, text)
        self.assertContains(response, self.master.get_adopt_url().replace("&", "&amp;"))

    def test_wiki_links_lead_only_into_worlds_the_user_may_view(self):
        response = self.client.get(self.plot_url(self.master))
        page_url = reverse(
            "world:wiki_page", kwargs={"world_slug": "bibliothekswelt", "slug": "hafen"}
        )
        self.assertContains(response, f'<a href="{page_url}">den Hafen</a>', html=True)

        response = self.client.get(self.plot_url(self.hidden_master))
        self.assertNotContains(response, "verborgene-welt/gruft")
        self.assertContains(response, "Unter der Gruft.")

    def test_the_material_page_leads_to_the_plots(self):
        library_url = reverse("plots:library")

        self.assertContains(
            self.client.get(reverse("armory:material_overview")), library_url
        )
        self.assertContains(self.client.get(self.plot_url(self.master)), library_url)
