import re
from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.campaigns.models import Campaign
from apps.plots.chronicle import Chronicle, world_chronicles
from apps.plots.models import Location, Plot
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
            Location.objects.create(
                plot=cls.master, name="Leuchtturm", description="Hoch und weiß."
            )
        )
        # A scene told only to the GM, and one without any GM notes.
        cls.master.plotelement_set.create(
            name="Was wirklich geschah",
            parent=chapter,
            gm_notes="Der Wärter öffnete [[hafen|das Hafentor]].",
        )
        cls.master.plotelement_set.create(
            name="Am Kai", parent=chapter, player_summary="SPIELER-SZENE"
        )
        # A location in no scene: only the game master sees it.
        Location.objects.create(
            plot=cls.master, name="GM-VERSTECK", description="Nur für GMs."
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

    def test_a_world_lists_only_its_own_masters(self):
        # The generic site lists the published masters of every world the
        # visitor may view.
        self.client.force_login(self.gm)
        response = self.client.get(reverse("plots:library"))
        self.assertCountEqual(
            response.context["plots"], [self.master, self.hidden_master, self.private]
        )

        response = self.client.get(reverse("plots:library"), HTTP_HOST=WORLD_HOST)

        self.assertContains(response, self.plot_url(self.master))
        self.assertNotContains(response, "Fremde Gruft")
        status = self.client.get(
            self.plot_url(self.hidden_master), HTTP_HOST=WORLD_HOST
        ).status_code
        self.assertEqual(status, 404)

    def test_filters_narrow_the_library_and_keep_each_other(self):
        # The master is medium (3–5 sessions) and involved; the hidden one a
        # straightforward one-shot. Unset values drop out under a filter. Its
        # world is public here, so anonymous visitors see both.
        World.objects.filter(slug="verborgene-welt").update(
            visibility=World.Visibility.PUBLIC
        )
        Plot.objects.filter(pk=self.master.pk).update(
            complexity=Plot.Complexity.INVOLVED, sessions_min=3, sessions_max=5
        )
        Plot.objects.filter(pk=self.hidden_master.pk).update(
            complexity=Plot.Complexity.STRAIGHTFORWARD, sessions_min=1, sessions_max=1
        )
        library_url = reverse("plots:library")
        for params, expected in (
            ({}, [self.master, self.hidden_master]),
            ({"length": "medium"}, [self.master]),
            ({"length": "oneshot"}, [self.hidden_master]),
            ({"length": "long"}, []),
            ({"complexity": "1"}, [self.hidden_master]),
            ({"length": "medium", "complexity": "2"}, [self.master]),
            ({"length": "medium", "complexity": "1"}, []),
            # Unknown values are ignored.
            ({"length": "epic", "complexity": "9"}, [self.master, self.hidden_master]),
        ):
            with self.subTest(params=params):
                response = self.client.get(library_url, params)
                self.assertCountEqual(response.context["plots"], expected)

        # The brand world's library filters its own masters.
        response = self.client.get(
            library_url, {"complexity": "1"}, HTTP_HOST=WORLD_HOST
        )
        self.assertCountEqual(response.context["plots"], [])

        # Each chip keeps the other filter; "all" drops only its own.
        response = self.client.get(library_url, {"length": "short", "complexity": "3"})
        self.assertEqual(
            response.context["selected_filters"], {"length": "short", "complexity": "3"}
        )
        length, complexity, _world = response.context["filters"]
        chips = {chip["value"]: chip for chip in length["chips"]}
        self.assertEqual(chips[None]["url"], "?complexity=3")
        self.assertEqual(chips["long"]["url"], "?length=long&complexity=3")
        self.assertTrue(chips["short"]["active"])
        chips = {chip["value"]: chip for chip in complexity["chips"]}
        self.assertEqual(chips[None]["url"], "?length=short")
        self.assertEqual(chips["2"]["url"], "?length=short&complexity=2")
        self.assertTrue(chips["3"]["active"])
        # Without a filter the "all" chips are the active ones and lead back to the page.
        length, complexity, _world = self.client.get(library_url).context["filters"]
        self.assertTrue(length["chips"][0]["active"])
        self.assertEqual(length["chips"][0]["url"], library_url)

    def test_a_world_lists_its_masters_in_play_order(self):
        # Masters with a place come first by place, the others after them,
        # newest first; the library filters keep that order.
        fields = {
            "player_abstract": "",
            "gm_description": "",
            "world_extension": self.extension,
            "epoch_extension": self.epoch,
            "created_by": self.staff,
        }
        newest = Plot.objects.create(name="Neueste", **fields)
        first = Plot.objects.create(name="Erste", play_order=1, **fields)
        Plot.objects.filter(pk=self.master.pk).update(play_order=3)
        Plot.objects.filter(pk__in=[first.pk, newest.pk]).update(
            complexity=Plot.Complexity.INTRICATE
        )
        Plot.objects.filter(pk=newest.pk).update(
            created_at=first.created_at + timedelta(days=1)
        )

        self.assertEqual(
            list(world_chronicles(self.world, self.staff)),
            [first, self.master, newest, self.private],
        )
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("plots:library"), {"complexity": "3"}, HTTP_HOST=WORLD_HOST
        )
        self.assertEqual(list(response.context["plots"]), [first, newest])

    def test_the_generic_library_goes_by_world_and_filters_by_world(self):
        # The hidden world is public here, so anonymous visitors see its
        # master too. Within the library world: two masters with a place and
        # an optional one without, the newest.
        World.objects.filter(slug="verborgene-welt").update(
            visibility=World.Visibility.PUBLIC
        )
        fields = {
            "player_abstract": "",
            "gm_description": "",
            "world_extension": self.extension,
            "epoch_extension": self.epoch,
            "created_by": self.staff,
        }
        first = Plot.objects.create(name="Erste", play_order=1, **fields)
        optional = Plot.objects.create(name="Freie", **fields)
        Plot.objects.filter(pk=optional.pk).update(
            created_at=first.created_at + timedelta(days=1)
        )
        Plot.objects.filter(pk=self.master.pk).update(
            play_order=5, complexity=Plot.Complexity.INVOLVED
        )
        url = reverse("plots:library")

        def listed(response):
            return [
                (plot.name, plot.play_rank, plot.play_optional)
                if hasattr(plot, "play_rank")
                else plot.name
                for plot in response.context["plots"]
            ]

        # Without a world: by world (the extensions' ordering, then
        # identifier), within it in play order, the optional plot after it.
        response = self.client.get(url)
        self.assertEqual(
            listed(response), ["Fremde Gruft", "Erste", "Die Flut", "Freie"]
        )
        Extension.objects.filter(identifier="library-hidden").update(ordering=200)
        response = self.client.get(url)
        self.assertEqual(
            listed(response), ["Erste", "Die Flut", "Freie", "Fremde Gruft"]
        )
        self.assertNotContains(response, "plot-order-numeral")
        # The world row offers the worlds with masters the visitor sees.
        length, complexity, world = response.context["filters"]
        self.assertEqual(
            [(chip["value"], chip["label"]) for chip in world["chips"]],
            [
                (None, "Alle Welten"),
                ("library-world", "Bibliothekswelt"),
                ("library-hidden", "Verborgen"),
            ],
        )

        for params, expected in (
            # One world: ranks among its masters, the one without a place optional.
            (
                {"world": "library-world"},
                [("Erste", 1, False), ("Die Flut", 2, False), ("Freie", None, True)],
            ),
            # Other filters keep the ranks of the whole order.
            ({"world": "library-world", "complexity": "2"}, [("Die Flut", 2, False)]),
            # A world without any order has no marks.
            ({"world": "library-hidden"}, [("Fremde Gruft", None, False)]),
            # Unknown worlds are ignored.
            ({"world": "nowhere"}, ["Erste", "Die Flut", "Freie", "Fremde Gruft"]),
        ):
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(listed(response), expected)
        response = self.client.get(url, {"world": "library-world", "length": "medium"})
        self.assertEqual(
            response.context["selected_filters"],
            {"length": "medium", "world": "library-world"},
        )
        world = response.context["filters"][2]
        chips = {chip["value"]: chip for chip in world["chips"]}
        self.assertEqual(chips[None]["url"], "?length=medium")
        self.assertEqual(
            chips["library-hidden"]["url"], "?length=medium&world=library-hidden"
        )
        response = self.client.get(url, {"world": "library-world"})
        self.assertContains(response, 'class="plot-order-numeral"', count=2)
        self.assertContains(response, 'class="plot-order-numeral is-optional"', count=1)
        self.assertTrue(response.context["play_optional"])
        self.assertContains(response, "plot-library-order-hint", count=1)
        # The world tiles count each world's masters; the chosen world gets a
        # header with the way back and to its page.
        tiles = {
            chip["value"]: chip for chip in response.context["world_filter"]["chips"]
        }
        self.assertEqual(
            [
                tiles[value]["count"]
                for value in (None, "library-world", "library-hidden")
            ],
            [4, 3, 1],
        )
        self.assertEqual(response.context["chosen_world"]["world"], self.world)
        self.assertContains(response, 'class="plot-finder-world-header"')
        self.assertContains(response, f'href="{self.world.get_absolute_url()}"')
        self.assertNotContains(response, 'class="plot-finder-world-list"')
        self.assertContains(self.client.get(url), 'class="plot-finder-world-list"')
        # Filters that leave only optional plots keep the hint on the marks.
        Plot.objects.filter(pk=optional.pk).update(
            complexity=Plot.Complexity.STRAIGHTFORWARD
        )
        response = self.client.get(url, {"world": "library-world", "complexity": "1"})
        self.assertEqual(listed(response), [("Freie", None, True)])
        self.assertTrue(response.context["play_ordered"])
        self.assertContains(response, "plot-library-order-hint", count=1)

        # A brand site shows its world's order and has no world filter.
        response = self.client.get(
            url, {"world": "library-hidden"}, HTTP_HOST=WORLD_HOST
        )
        self.assertEqual(len(response.context["filters"]), 2)
        self.assertNotIn("world", response.context["selected_filters"])
        self.assertIsNone(response.context["world_filter"])
        self.assertNotContains(response, "plot-finder-world")
        self.assertEqual(
            listed(response),
            [("Erste", 1, False), ("Die Flut", 2, False), ("Freie", None, True)],
        )

    def test_a_private_master_is_shown_to_its_owner_only(self):
        from apps.table.models import Table

        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.plot_url(self.private)).status_code, 404)

        self.client.force_login(self.gm)
        response = self.client.get(reverse("plots:library"))
        self.assertContains(response, "Geheimer Meister")
        self.assertEqual(self.client.get(self.plot_url(self.private)).status_code, 200)

        # A master's tables are offered as a preview to every visitor of its
        # page, also on the world's chronicle page: a draft's to its owner and staff.
        table = Table.objects.create(plot=self.master, name="Hafen")
        private_table = Table.objects.create(plot=self.private, name="Gruft")
        chronicle_url = reverse(
            "world:chronicle",
            kwargs={"world_slug": "bibliothekswelt", "pk": self.master.pk},
        )
        self.client.logout()
        for url in (self.plot_url(self.master), chronicle_url):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).context["tables"], [table])
        self.client.force_login(self.gm)
        response = self.client.get(self.plot_url(self.private))
        self.assertEqual(response.context["tables"], [private_table])
        self.client.force_login(self.staff)
        response = self.client.get(self.plot_url(self.private))
        self.assertEqual(response.context["tables"], [private_table])

        # The masters of a private master world are adopted only by its
        # creator and members; others, who see the world through a public
        # campaign in it, see the button disabled.
        hidden_world = World.objects.get(slug="verborgene-welt")
        World.objects.filter(pk=hidden_world.pk).update(is_master_world=True)
        Campaign.objects.filter(name="Laufend").update(world=hidden_world)
        adopt_url = self.hidden_master.get_adopt_url()
        for user, may_adopt in ((self.stranger, False), (self.gm, True)):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.plot_url(self.hidden_master))

                content = response.content.decode()
                self.assertEqual(adopt_url in content, may_adopt)
                # The button shows in the toolbar and in the GM notice, each
                # disabled one described by its own notice.
                notices = re.findall(r'id="(plot-adopt-notice[^"]*)"', content)
                self.assertEqual(len(notices), 0 if may_adopt else 2)
                self.assertEqual(len(set(notices)), len(notices))

    def test_wiki_links_lead_only_into_worlds_the_user_may_view(self):
        response = self.client.get(self.plot_url(self.master))
        page_url = reverse(
            "world:wiki_page", kwargs={"world_slug": "bibliothekswelt", "slug": "hafen"}
        )
        self.assertContains(response, f'<a href="{page_url}">den Hafen</a>', html=True)
        # The GM texts follow in collapsed spoilers, for anonymous visitors
        # too, with their wiki links resolved; empty ones get none. The held
        # material stays hidden.
        self.assertContains(
            response, '<details class="story-seal" data-chronicle-spoiler>', count=3
        )
        self.assertNotContains(response, "data-chronicle-spoiler open")
        for text in ("GM-BESCHREIBUNG", "GM-NOTIZ"):
            self.assertContains(response, text)
        self.assertContains(
            response, f'<a href="{page_url}">das Hafentor</a>', html=True
        )
        self.assertNotContains(response, "GM-VERSTECK")

    def test_the_share_preview_shows_player_text_and_the_first_image(self):
        def png(name):
            buffer = BytesIO()
            Image.new("RGB", (40, 30), "red").save(buffer, format="PNG")
            return SimpleUploadedFile(name, buffer.getvalue())

        response = self.client.get(self.plot_url(self.master))
        preview = response.context["opengraph"]
        self.assertEqual(preview.description, "Die Flut kam über den Hafen.")
        self.assertIsNone(preview.image)

        # Without an abstract, the first player summary; never GM text. An
        # image of material in no scene (the GM's) never shows.
        self.master.player_abstract = ""
        hidden = Location.objects.get(name="GM-VERSTECK")
        hidden.image = png("hidden.png")
        hidden.save()
        tower = Location.objects.get(name="Leuchtturm")
        self.assertIsNone(Chronicle(self.master).opengraph.image)
        tower.image = png("tower.png")
        tower.save()
        preview = Chronicle(self.master).opengraph
        self.assertEqual(preview.description, "SPIELER-KAPITEL")
        self.assertRegex(preview.image, r"\.(png|jpg)$")
        self.assertEqual(preview.image_alt, "Leuchtturm")
        tower_image = preview.image
        for gm_text in ("GM-BESCHREIBUNG", "GM-NOTIZ", "Wärter", "GM-VERSTECK"):
            self.assertNotIn(gm_text, f"{preview.description} {preview.image_alt}")
        self.master.plotelement_set.update(player_summary="")
        self.assertEqual(Chronicle(self.master).opengraph.description, "")

        # The plot's own image comes first.
        self.master.image = png("flood.png")
        self.master.save()
        preview = Chronicle(self.master).opengraph
        self.assertEqual(preview.image_alt, "Die Flut")
        self.assertNotEqual(preview.image, tower_image)

    def test_masters_of_a_world_the_user_may_not_view_are_hidden(self):
        """A master of a world that is (or became) private is hidden with it,
        in the library and on its page (user decision, 2026-11-12)."""
        for user, visible in ((None, False), (self.stranger, False), (self.gm, True)):
            with self.subTest(user=user):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                plots = self.client.get(reverse("plots:library")).context["plots"]
                self.assertEqual(self.hidden_master in plots, visible)
                status = self.client.get(self.plot_url(self.hidden_master)).status_code
                self.assertEqual(status, 200 if visible else 404)

        self.client.force_login(self.stranger)
        World.objects.filter(slug="verborgene-welt").update(
            visibility=World.Visibility.PUBLIC
        )
        self.assertEqual(
            self.client.get(self.plot_url(self.hidden_master)).status_code, 200
        )

    def test_the_material_tabs_lead_to_the_plots(self):
        library_url = reverse("plots:library")

        # Material opens the foe list; its tabs (armory/_tabs.html) lead on.
        self.assertContains(self.client.get(reverse("rules:foe_list")), library_url)
        self.assertContains(self.client.get(self.plot_url(self.master)), library_url)
