from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.armory.models import Item, ItemType
from apps.rules.models import Extension
from apps.search import registry
from apps.worlds.models import WikiPage, World


class SearchViewTests(TestCase):
    """The palette's live results and the results page."""

    @classmethod
    def setUpTestData(cls):
        core = Extension.objects.create(
            name_en="Core", identifier="core", is_mandatory=True
        )
        world = World.objects.create(name_de="Tirakan", slug="tirakan", is_core=True)
        WikiPage.objects.create(
            name_de="Die Silberorchidee", slug="silberorchidee", world=world
        )
        WikiPage.objects.create(
            name_de="Silberorchideenfeld", slug="silberfeld", world=world
        )
        cls.item = Item.objects.create(
            name_de="Silberorchideenblatt",
            description_de="Ein Blatt.",
            type=ItemType.objects.create(name_de="Zutaten"),
            weight=1,
            price=1,
        )
        cls.item.extensions.add(core)
        call_command("rebuild_search_index", stdout=StringIO())

    def palette(self, query):
        return self.client.get(reverse("search:palette"), {"q": query}).context

    def page(self, **params):
        return self.client.get(reverse("search:results"), params, **self.headers)

    headers = {}

    def test_the_palette_groups_live_hits_by_kind_from_two_characters(self):
        self.assertTrue(self.palette("s")["too_short"])

        context = self.palette("silberorch")

        self.assertEqual([group["key"] for group in context["groups"]][:1], ["wiki"])
        self.assertCountEqual(
            [group["key"] for group in context["groups"]], ["wiki", "item"]
        )
        self.assertEqual(context["preview"], context["groups"][0]["hits"][0])
        self.assertEqual(context["preview"].label, registry.get("wiki").label)

    def test_the_results_page_filters_pages_on_and_suggests(self):
        context = self.page(q="silberorch").context
        self.assertEqual(context["results"].total, 3)
        self.assertEqual(context["all_count"], 3)
        self.assertEqual(
            {facet["kind"].key: facet["count"] for facet in context["facets"]},
            {"wiki": 2, "item": 1},
        )
        # The best match leads; the type facet narrows and drops it.
        self.assertIsNotNone(context["best"])
        self.assertEqual(len(context["hits"]), 2)
        context = self.page(q="silberorch", type="item").context
        self.assertIsNone(context["best"])
        self.assertEqual([hit.object_id for hit in context["hits"]], [self.item.pk])
        # An unknown type is ignored.
        self.assertEqual(
            self.page(q="silberorch", type="nope").context["active_kind"], ""
        )

        # "Load more" fetches only the next rows.
        with patch("apps.search.views.PAGE_SIZE", 2):
            first = self.page(q="silberorch").context
            self.assertEqual(first["next_offset"], 2)
            response = self.client.get(
                reverse("search:results"),
                {"q": "silberorch", "offset": 2},
                headers={"HX-Request": "true"},
            )
        self.assertTemplateUsed(response, "search/_result_rows.html")
        self.assertTemplateNotUsed(response, "search/results.html")
        self.assertEqual(len(response.context["hits"]), 1)
        self.assertIsNone(response.context["next_offset"])

        context = self.page(q="Zilberorkidee").context
        self.assertEqual(context["results"].total, 0)
        self.assertEqual(context["results"].suggestion, "Die Silberorchidee")
