"""A user who hides their credits (``Profile.hide_credits``) is not named as a
creator anywhere on the site (``portal.credits``)."""

from django.contrib.auth.models import User
from django.db import connection
from django.template.loader import render_to_string
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from apps.portal.credits import credited_users, shows_credit
from apps.portal.models import Profile
from apps.worlds.models import World


class CreditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("credit-owner")
        Profile.objects.filter(user=cls.owner).update(hide_credits=True)
        cls.owner.refresh_from_db()
        cls.author = User.objects.create_user("credit-author")
        cls.member = User.objects.create_user("credit-member")

    def world(self, slug, created_by, **fields):
        return World.objects.create(
            name_de=slug,
            brand_name_de=slug,
            slug=slug,
            created_by=created_by,
            visibility=World.Visibility.PUBLIC,
            **fields,
        )

    def test_the_rule(self):
        self.assertFalse(shows_credit(None))
        self.assertFalse(shows_credit(""))
        self.assertFalse(shows_credit(self.owner))
        self.assertTrue(shows_credit(self.author))
        self.assertEqual(
            credited_users([self.owner, self.author, self.member]),
            [self.author, self.member],
        )

    def test_the_made_by_label_leaves_out_who_hides_credits(self):
        # Every homebrew and material card names its creator through this include.
        with translation.override("en"):
            for creator, shown in ((self.author, True), (self.owner, False)):
                with self.subTest(creator=creator.username):
                    html = render_to_string(
                        "homebrew/_made_by_label.html", {"creator": creator}
                    )
                    self.assertEqual("Made by" in html, shown)
                    self.assertEqual(creator.username in html, shown)

    def test_a_worlds_authors_leave_out_who_hides_credits(self):
        world = self.world("credit-world", self.owner)
        world.members.add(self.member)
        response = self.client.get(world.get_absolute_url())
        self.assertNotContains(response, "credit-owner")
        self.assertContains(response, "credit-member")
        # Only the hidden creator: no authors line at all.
        world.members.clear()
        with translation.override("en"):
            response = self.client.get(world.get_absolute_url())
        self.assertNotContains(response, "Authors")

    def test_the_world_list_names_creators_without_a_query_per_card(self):
        def community_cards():
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(reverse("worlds:list"))
            return response, len(queries)

        self.world("credit-a", self.author)
        response, one = community_cards()
        self.assertContains(response, "credit-author")
        for n in range(3):
            self.world(f"credit-{n}", User.objects.create_user(f"credit-{n}"))
        self.world("credit-hidden", self.owner)
        response, five = community_cards()
        self.assertEqual(five, one)
        self.assertNotContains(response, "credit-owner")
