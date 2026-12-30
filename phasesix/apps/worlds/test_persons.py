"""The box with the game values of a person on their wiki page, the button that
copies them into a plot, and the list of a world's persons."""

from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.characters.tests import make_character
from apps.plots.models import Plot
from apps.rules.models import Extension, Template, TemplateCategory
from apps.worlds.models import WikiPage, World


class PersonOnTheWikiPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gm, cls.reader, cls.author = (
            User.objects.create_user(f"person-{name}")
            for name in ("gm", "reader", "author")
        )
        cls.staff = User.objects.create_user("person-staff", is_staff=True)
        extension, cls.epoch = (
            Extension.objects.create(
                name_de=kind, identifier=f"person-{kind}", type=kind
            )
            for kind in ("w", "e")
        )
        cls.coins = CurrencyMap.objects.create(name="Taler")
        cls.world = World.objects.create(
            name_de="Tirakan",
            slug="person-w",
            created_by=cls.author,
            visibility=World.Visibility.PUBLIC,
            extension=extension,
        )
        cls.page = WikiPage.objects.create(
            name_de="Thyria", slug="thyria", world=cls.world, is_person=True
        )
        cls.original = make_character(None, name="Thyria", wiki_page=cls.page)
        cls.original.extensions.add(extension, cls.epoch)
        occupation = Template.objects.create(
            name_de="Kräuterfrau",
            category=TemplateCategory.objects.create(
                name_de="Beruf", name_en="Occupation"
            ),
        )
        cls.original.charactertemplate_set.create(template=occupation)
        cls.page.character = cls.original
        cls.page.save()
        cls.campaign = cls.create_campaign("Runde", cls.gm)

    def setUp(self):
        # The test character has no attributes.
        patcher = patch.object(Character, "get_attribute_value", return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)

    @classmethod
    def create_campaign(cls, name, user):
        return Campaign.objects.create(
            name=name,
            created_by=user,
            currency_map=cls.coins,
            world_extension=cls.world.extension,
            epoch_extension=cls.epoch,
        )

    def open_page(self, page=None):
        return self.client.get((page or self.page).get_absolute_url())

    def picker(self):
        return self.client.get(
            reverse("campaigns:xhr_person_plot_picker", args=[self.page.pk])
        )

    def copy(self, kind, target):
        return self.client.post(
            reverse(
                "campaigns:xhr_copy_person",
                kwargs={"wiki_page_pk": self.page.pk, "kind": kind, "pk": target.pk},
            )
        )

    def test_the_box_is_closed_and_offers_a_copy_to_who_has_a_plot(self):
        picker = reverse("campaigns:xhr_person_plot_picker", args=[self.page.pk])
        for user, copies in ((None, False), (self.reader, False), (self.gm, True)):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = self.open_page()
                # For large screens and above the text on small ones.
                self.assertContains(response, "<details class=", count=2)
                self.assertNotContains(response, "<details open")
                self.assertContains(response, "Kräuterfrau")
                self.assertContains(response, self.original.get_absolute_url())
                self.assertEqual(picker in response.content.decode(), copies)

    def test_a_person_without_an_original_has_no_box(self):
        page = WikiPage.objects.create(
            name_de="Feran", slug="feran", world=self.world, is_person=True
        )
        self.assertIsNone(self.open_page(page).context["person"])

    def test_the_copy_is_an_npc_of_the_users_own_plot(self):
        self.client.force_login(self.gm)
        self.assertFalse(self.picker().context["choices"].active[0].has_copy)

        response = self.copy("campaign", self.campaign)

        self.assertContains(response, "data-foe-campaign-added")
        npc = Character.objects.get(plot__campaign=self.campaign)
        self.assertEqual(
            (npc.wiki_page, npc.created_by, npc.is_plot_npc, npc.is_original),
            (self.page, self.gm, True, False),
        )
        self.assertEqual(list(self.campaign.plot.unassigned_npcs()), [npc])
        self.assertTrue(self.picker().context["choices"].active[0].has_copy)

    def test_staff_copy_into_the_masters_they_wrote(self):
        def master(user):
            return Plot.objects.create(
                name="Vorlage",
                player_abstract="",
                gm_description="",
                created_by=user,
                world_extension=self.world.extension,
                epoch_extension=self.epoch,
            )

        own = master(self.staff)
        master(self.author)
        self.client.force_login(self.staff)
        self.assertEqual(self.picker().context["choices"].masters, [own])
        self.assertEqual(self.copy("plot", own).status_code, 200)
        self.assertEqual(own.plot_npc_set.get().created_by, self.staff)
        self.client.force_login(self.author)
        self.assertEqual(self.copy("plot", own).status_code, 403)

    def test_refuses_foreign_plots_and_private_worlds(self):
        self.client.force_login(self.reader)
        self.assertEqual(self.copy("campaign", self.campaign).status_code, 403)
        self.client.logout()
        self.assertEqual(self.copy("campaign", self.campaign).status_code, 302)

        World.objects.filter(pk=self.world.pk).update(visibility="private")
        foreign = self.create_campaign("Andere", self.reader)
        self.client.force_login(self.reader)
        self.assertEqual(self.picker().status_code, 404)
        self.assertEqual(self.copy("campaign", foreign).status_code, 404)
        self.assertFalse(Character.objects.filter(cloned_from=self.original).exists())

    def test_the_sheet_of_the_original_offers_no_counters(self):
        copy = self.original.clone(created_by=self.author)
        self.client.force_login(self.author)
        for sidebar, counter in (
            ("grace", "attitude"),
            ("reputation", "xhr_reputation"),
            ("wounds", "health"),
            ("dice", "dice"),
            ("horror", "stress"),
            ("magic", "arcana"),
        ):
            for character, offered in ((self.original, False), (copy, True)):
                with self.subTest(sidebar=sidebar, offered=offered):
                    html = self.client.get(
                        reverse(
                            "characters:xhr_sidebar",
                            kwargs={"pk": character.pk, "sidebar_template": sidebar},
                        )
                    ).content.decode()
                    self.assertEqual(f"/{counter}/{character.pk}" in html, offered)


class PersonsPageTests(TestCase):
    """The page a world names as ``persons_page`` lists the world's persons."""

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user("persons-author")
        cls.world, cls.other = (
            World.objects.create(
                name_de=slug,
                slug=slug,
                created_by=cls.author,
                visibility=World.Visibility.PUBLIC,
            )
            for slug in ("persons-w", "persons-other")
        )
        cls.page = cls.create_page("Personen", text_de="Wer hier lebt.")
        cls.world.persons_page = cls.page
        cls.world.save()
        cls.zoe = cls.create_page("Zoë", is_person=True, name_en="Abby")
        cls.create_page(
            "Ärna",
            is_person=True,
            parent=cls.page,
            text_de="# Ärna\n\n{{bild|image-end}}\n\nSie *kennt* [[zoe|Zoë]].\n\nMehr.",
        )
        cls.bert = cls.create_page("Bert")
        cls.bert.character = make_character(None, name="Bert", wiki_page=cls.bert)
        cls.bert.save()
        cls.create_page("Gasse", parent=cls.page)
        cls.create_page("Fort", is_person=True, is_active=False)
        cls.create_page("Fremd", is_person=True, world=cls.other)

    @classmethod
    def create_page(cls, name, **fields):
        fields.setdefault("world", cls.world)
        return WikiPage.objects.create(name_de=name, **fields)

    def open_page(self, page=None):
        return self.client.get((page or self.page).get_absolute_url())

    def test_lists_the_persons_of_the_world_by_name(self):
        response = self.open_page()
        self.assertEqual(
            [str(page) for page in response.context["persons"]],
            ["Ärna", "Bert", "Zoë"],
        )
        self.assertEqual(
            [str(page) for page in response.context["subpages"]], ["Gasse"]
        )
        self.assertContains(response, 'id="persons-index-title"', count=1)
        self.assertContains(response, 'id="wiki-page-index-title"', count=1)
        # Only Bert has game values, and the card shows none of them.
        self.assertContains(response, "Mit Spielwerten", count=1)
        self.assertContains(
            response, f'Sie kennt <a href="{self.zoe.get_absolute_url()}">Zoë</a>.'
        )

        with translation.override("en"):
            self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
            names = [str(page) for page in self.open_page().context["persons"]]
        self.assertEqual(names, ["Abby", "Ärna", "Bert"])

    def test_other_pages_and_worlds_without_persons_show_no_list(self):
        self.assertNotContains(self.open_page(self.bert), "persons-index-title")
        WikiPage.objects.filter(world=self.world).exclude(pk=self.page.pk).delete()
        self.assertNotContains(self.open_page(), "wiki-page-index")

    def test_a_private_world_shows_it_to_its_authors(self):
        """With the inactive person, who is only there for them."""
        World.objects.filter(pk=self.world.pk).update(visibility="private")
        self.assertEqual(self.open_page().status_code, 404)
        self.client.force_login(self.author)
        self.assertEqual(
            [str(page) for page in self.open_page().context["persons"]],
            ["Ärna", "Bert", "Fort", "Zoë"],
        )

    def test_queries_do_not_grow_with_the_persons_and_pages(self):
        def queries():
            counts = []
            for shown in (self.page, self.world):
                with CaptureQueriesContext(connection) as captured:
                    self.open_page(shown)
                counts.append(len(captured))
            return counts

        # The first link loads the world's slugs once.
        self.create_page("Start", text_de="[[zoe|Zoë]] ruft.")
        queries()
        before = queries()
        for number in range(5):
            self.create_page(
                f"P{number}",
                parent=self.page,
                is_person=True,
                text_de="{{bild|x}} [[zoe|Zoë]] ruft.",
            )
            for parent in (self.page, None):
                self.create_page(
                    f"S{number} {parent}", parent=parent, text_de="[[zoe|Zoë]] ruft."
                )
        self.assertEqual(queries(), before)
