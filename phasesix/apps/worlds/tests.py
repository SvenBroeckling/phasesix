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
            is_core=True, name_de="Escape", brand_name_de="Escape", slug="escape"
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


class OwnWorldTests(TestCase):
    """A game master's own world: seen through its campaigns, never listed."""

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

    def test_participants_see_the_own_world(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertEqual(self.visible(self.gm), {"kernwelt", "eigenwelt"})
        self.assertEqual(self.visible(self.player), {"kernwelt", "eigenwelt"})
        self.assertEqual(self.visible(self.stranger), {"kernwelt", "fremdwelt"})
        self.assertEqual(self.visible(AnonymousUser()), {"kernwelt"})
        self.assertIn("eigenwelt", self.visible(self.admin))

    def test_a_world_viewable_campaign_shows_its_world_to_everyone(self):
        from django.contrib.auth.models import AnonymousUser

        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()

        self.assertIn("eigenwelt", self.visible(AnonymousUser()))
        self.assertIn("eigenwelt", self.visible(self.stranger))

    def test_the_world_list_shows_core_worlds_only(self):
        self.client.force_login(self.gm)
        response = self.client.get(reverse("worlds:list"))

        self.assertContains(response, "Kernwelt")
        self.assertNotContains(response, "Eigenwelt")

    def test_strangers_do_not_find_the_world_or_its_pages(self):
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

    def test_search_leaves_out_pages_of_hidden_worlds(self):
        self.client.force_login(self.stranger)
        response = self.client.get(reverse("portal:xhr_search_results"), {"q": "a"})

        self.assertContains(response, "Markt")
        self.assertNotContains(response, "Hafen")

    def test_campaigns_plots_and_characters_resolve_their_world(self):
        from apps.worlds import resolve

        self.assertEqual(resolve.campaign_world(self.campaign), self.own)
        self.assertEqual(resolve.campaign_world(self.core_campaign), self.core)
        self.assertEqual(resolve.plot_world(self.plot), self.own)
        self.assertEqual(resolve.plot_world(self.master), self.core)
        self.assertEqual(resolve.character_world(self.pc), self.own)
        self.assertEqual(resolve.character_world(self.npc), self.own)
        self.assertEqual(resolve.character_world(self.loner), self.core)

    def test_wiki_links_stay_in_the_campaigns_own_world(self):
        from apps.worlds.wiki_links import WikiLinks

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
            HOLDING_ELEMENT_NAME,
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
        holding = cls.master.plotelement_set.create(
            name=HOLDING_ELEMENT_NAME, ordering=1
        )
        chapter.locations.add(
            Location.objects.create(name="Leuchtturm", description="Hoch und weiß.")
        )
        scene.handouts.add(Handout.objects.create(name="Brief", description="Siegel."))
        holding.locations.add(
            Location.objects.create(name="GM-VERSTECK", description="Nur für GMs.")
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

    def test_the_world_page_lists_its_published_masters(self):
        response = self.client.get(self.world.get_absolute_url())

        self.assertContains(response, 'id="chronicles"')
        self.assertContains(response, self.chronicle_url(self.master))
        self.assertNotContains(response, "Geheimer Meister")
        self.assertNotContains(response, "Fremder Meister")
        self.assertNotContains(response, "Kampagnenplot")

    def test_a_private_master_is_listed_for_its_owner_and_staff_only(self):
        for user, listed in (
            (self.gm, True),
            (self.staff, True),
            (self.stranger, False),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.world.get_absolute_url())
                self.assertEqual(
                    "Geheimer Meister" in response.content.decode(), listed
                )
                status = self.client.get(self.chronicle_url(self.private)).status_code
                self.assertEqual(status, 200 if listed else 404)

    def test_the_chronicle_tells_the_player_texts(self):
        response = self.client.get(self.chronicle_url(self.master))

        for text in (
            "Die Flut",
            "Das Wasser steigt",
            "SPIELER-KAPITEL",
            "Am Kai",
            "SPIELER-SZENE",
            "Leuchtturm",
            "Hoch und weiß.",
            "Brief",
        ):
            self.assertContains(response, text)
        self.assertContains(response, 'class="chronicle-numeral">I</span>')

    def test_the_chronicle_never_shows_gm_texts_npcs_or_held_material(self):
        response = self.client.get(self.chronicle_url(self.master))

        content = response.content.decode()
        for text in (
            "GM-BESCHREIBUNG",
            "GM-NOTIZ-KAPITEL",
            "GM-NOTIZ-SZENE",
            "GM-SCHURKE",
            "GM-VERSTECK",
            "NPCs and foes",
        ):
            self.assertNotIn(text, content)

    def test_wiki_links_resolve_to_the_world(self):
        response = self.client.get(self.chronicle_url(self.master))

        page_url = reverse(
            "world:wiki_page", kwargs={"world_slug": "chronikwelt", "slug": "hafen"}
        )
        self.assertContains(response, f'<a href="{page_url}">den Hafen</a>', html=True)

    def test_only_the_worlds_masters_are_its_chronicles(self):
        self.assertEqual(
            self.client.get(self.chronicle_url(self.foreign)).status_code, 404
        )
        self.assertEqual(
            self.client.get(
                self.chronicle_url(self.foreign, self.other_world)
            ).status_code,
            200,
        )

    def test_masters_of_own_world_campaigns_have_no_chronicle(self):
        from apps.plots.chronicle import world_chronicles

        self.client.force_login(self.admin)
        url = self.chronicle_url(self.generic_master, self.default_world)

        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(world_chronicles(self.own_world, self.admin).exists())
        response = self.client.get(self.own_world.get_absolute_url())
        self.assertNotContains(response, 'id="chronicles"')

    def test_play_this_story_starts_a_campaign_from_the_master(self):
        from django.utils.html import escape

        self.client.force_login(self.stranger)
        response = self.client.get(self.chronicle_url(self.master))

        self.assertContains(response, escape(self.master.get_adopt_url()))
        self.assertNotContains(response, self.master.get_editor_url())

    def test_visitors_are_asked_to_log_in_to_play_the_story(self):
        response = self.client.get(self.chronicle_url(self.master))

        self.assertContains(response, reverse("login"))
        self.assertNotContains(response, "plot_pk=")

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
        page = WikiPage.objects.get(slug="hafen")

        response = self.client.get(page.get_absolute_url())
        self.assertContains(response, f"{self.world.get_absolute_url()}#chronicles")
        response = self.client.get(self.other_world.get_absolute_url())
        self.assertContains(response, "#chronicles")
        self.client.force_login(self.gm)
        response = self.client.get(self.own_world.get_absolute_url())
        self.assertNotContains(response, "#chronicles")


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
