"""The box with the game values of a person on their wiki page, and the button
that copies them into a plot."""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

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
