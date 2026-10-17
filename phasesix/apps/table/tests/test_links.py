from datetime import timedelta

from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.characters.models import Character
from apps.table.models import Table
from apps.table.templatetags.table_tags import (
    campaign_table_link,
    character_table_link,
)
from apps.table.tests.utils import create_table_world, image_bytes


class TableLinkTests(TestCase):
    """Who sees the "Open campaign table" action and where it leads."""

    def setUp(self):
        create_table_world(self)  # one table, "Ruins"
        self.list_url = reverse(
            "table:list", kwargs={"campaign_slug": self.campaign.slug}
        )
        self.open_url = reverse(
            "table:open", kwargs={"campaign_slug": self.campaign.slug}
        )
        self.npc = Character.objects.create(
            name="Innkeeper",
            created_by=self.gm,
            plot=self.campaign.get_or_create_plot(),
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )

    def detail_url(self, table):
        return reverse("table:detail", kwargs={"pk": table.pk})

    def test_members_get_the_table_and_others_nothing(self):
        expected = {
            "url": self.detail_url(self.table),
            "open_url": self.open_url,
            "list_url": self.list_url,
            "has_table": True,
            "campaign_id": self.campaign.pk,
        }
        for user, link in (
            (self.gm, expected),
            (self.player, expected),
            (self.other_player, expected),
            (self.stranger, None),
            (AnonymousUser(), None),
            (None, None),
        ):
            with self.subTest(user=user):
                self.assertEqual(campaign_table_link(self.campaign, user), link)

    def test_viewers_watch_the_newest_table_of_a_world_viewable_campaign(self):
        viewer_link = {
            "url": self.detail_url(self.table),
            "has_table": True,
            "viewer": True,
            "campaign_id": self.campaign.pk,
        }
        for user in (self.stranger, AnonymousUser(), None):
            with self.subTest(user=user):
                self.assertEqual(
                    campaign_table_link(self.campaign, user, viewers=True),
                    viewer_link,
                )
                # Only the campaign page offers it.
                self.assertIsNone(campaign_table_link(self.campaign, user))
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                self.assertEqual(
                    campaign_table_link(self.campaign, user, viewers=True)["open_url"],
                    self.open_url,
                )

    def test_viewers_get_nothing_without_a_table_or_on_participants_only(self):
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        for user in (self.stranger, AnonymousUser()):
            with self.subTest(user=user):
                self.assertIsNone(
                    campaign_table_link(self.campaign, user, viewers=True)
                )
        self.assertTrue(
            campaign_table_link(self.campaign, self.player, viewers=True)["has_table"]
        )
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        self.table.delete()
        for user in (self.stranger, AnonymousUser()):
            with self.subTest(user=user, table=None):
                self.assertIsNone(
                    campaign_table_link(self.campaign, user, viewers=True)
                )

    def test_npc_and_pc_pages_never_offer_watching(self):
        for character in (self.character, self.npc):
            for user in (self.stranger, AnonymousUser()):
                with self.subTest(character=character, user=user):
                    self.assertIsNone(character_table_link(character, user))

    def test_newest_of_several_tables_wins(self):
        newer = Table.objects.create(campaign=self.campaign, name="Harbour")
        now = timezone.now()
        Table.objects.filter(pk=self.table.pk).update(modified_at=now)
        Table.objects.filter(pk=newer.pk).update(modified_at=now - timedelta(days=1))
        self.assertEqual(
            campaign_table_link(self.campaign, self.player)["url"],
            self.detail_url(self.table),
        )
        Table.objects.filter(pk=newer.pk).update(modified_at=now + timedelta(days=1))
        self.assertEqual(
            campaign_table_link(self.campaign, self.player)["url"],
            self.detail_url(newer),
        )

    def test_without_tables_gm_and_players_get_the_open_form(self):
        self.table.delete()
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                self.assertEqual(
                    campaign_table_link(self.campaign, user),
                    {
                        "url": None,
                        "open_url": self.open_url,
                        "list_url": self.list_url,
                        "has_table": False,
                        "campaign_id": self.campaign.pk,
                    },
                )
        self.assertIsNone(campaign_table_link(self.campaign, self.stranger))
        self.assertIsNone(character_table_link(self.npc, self.player))

    def test_other_campaigns_tables_are_ignored(self):
        other = Table.objects.create(campaign=self.campaign, name="Elsewhere")
        other.campaign = self.campaign.__class__.objects.create(
            name="Other campaign",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        other.save()
        self.assertEqual(
            campaign_table_link(self.campaign, self.gm)["url"],
            self.detail_url(self.table),
        )

    def test_table_lookup_is_one_query(self):
        campaign = self.campaign.__class__.objects.select_related("created_by").get(
            pk=self.campaign.pk
        )
        with self.assertNumQueries(1):
            campaign_table_link(campaign, self.gm)
        # Players additionally need the membership check.
        with self.assertNumQueries(2):
            campaign_table_link(campaign, self.player)

    def test_pc_page_shows_the_campaign_table_to_gm_and_players(self):
        for user, visible in (
            (self.gm, True),
            (self.player, True),
            (self.other_player, True),
            (self.stranger, False),
            (AnonymousUser(), False),
        ):
            with self.subTest(user=user):
                link = character_table_link(self.character, user)
                self.assertEqual(link is not None, visible)

    def test_npc_page_shows_the_table_to_the_gm_only(self):
        self.assertEqual(
            character_table_link(self.npc, self.gm)["url"],
            self.detail_url(self.table),
        )
        for user in (self.player, self.other_player, self.stranger):
            with self.subTest(user=user):
                self.assertIsNone(character_table_link(self.npc, user))

    def test_character_without_campaign_has_no_table(self):
        self.character.campaign = None
        self.character.save()
        self.assertIsNone(character_table_link(self.character, self.player))


class TableLinkPageTests(TestCase):
    """The action is rendered on the campaign and character pages."""

    def setUp(self):
        create_table_world(self)
        # The page headers need a backdrop; the test world has no epoch image.
        for obj in (self.campaign, self.character):
            obj.backdrop_image = SimpleUploadedFile(
                "backdrop.gif", image_bytes(image_format="GIF"), "image/gif"
            )
            obj.save()
        self.table_url = reverse("table:detail", kwargs={"pk": self.table.pk})

    def assert_action(self, url, user, visible):
        if user is not None:
            self.client.force_login(user)
        else:
            self.client.logout()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        if visible:
            self.assertContains(response, "page-action-primary")
            self.assertContains(response, f'href="{self.table_url}"')
        else:
            self.assertNotContains(response, "page-action-primary")
            self.assertNotContains(response, self.table_url)

    def test_campaign_page(self):
        url = self.campaign.get_absolute_url()
        for user in (self.gm, self.player, self.stranger, None):
            with self.subTest(user=user):
                self.assert_action(url, user, True)

    def test_campaign_page_lets_viewers_watch_the_table(self):
        url = self.campaign.get_absolute_url()
        open_url = reverse("table:open", kwargs={"campaign_slug": self.campaign.slug})
        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = self.client.get(url)
                # The eye of "Watch table", without the participants' menu.
                self.assertContains(response, "fa-eye")
                self.assertContains(response, f'href="{self.table_url}"')
                self.assertNotContains(response, open_url)
                self.assertNotContains(response, "dropdown-toggle-split")
        self.client.force_login(self.player)
        response = self.client.get(url)
        self.assertContains(response, "dropdown-toggle-split")
        self.assertNotContains(response, "fa-eye")

    def test_campaign_page_without_table_offers_viewers_nothing(self):
        self.table.delete()
        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertNotContains(
                    self.client.get(self.campaign.get_absolute_url()),
                    "page-action-primary",
                )

    def test_participants_only_campaign_page_offers_viewers_nothing(self):
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        url = self.campaign.get_absolute_url()
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                self.assert_action(url, user, True)
        # The page itself is closed to them; the invite link shows no action.
        invite = reverse(
            "campaigns:detail",
            kwargs={"slug": self.campaign.slug, "hash": self.campaign.campaign_hash},
        )
        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assert_action(invite, user, False)

    def test_pages_without_tables_post_to_the_open_view(self):
        self.table.delete()
        open_url = reverse("table:open", kwargs={"campaign_slug": self.campaign.slug})
        for url in (
            self.campaign.get_absolute_url(),
            self.character.get_absolute_url(),
        ):
            for user, visible in (
                (self.gm, True),
                (self.player, True),
                (self.stranger, False),
            ):
                with self.subTest(url=url, user=user):
                    self.client.force_login(user)
                    response = self.client.get(url)
                    if visible:
                        self.assertContains(response, f'action="{open_url}"')
                        self.assertContains(
                            response, f'form="open-table-{self.campaign.pk}"'
                        )
                        self.assertContains(response, "csrfmiddlewaretoken")
                    else:
                        self.assertNotContains(response, open_url)

    def test_character_page(self):
        url = self.character.get_absolute_url()
        for user, visible in (
            (self.gm, True),
            (self.player, True),
            (self.other_player, True),
            (self.stranger, False),
        ):
            with self.subTest(user=user):
                self.assert_action(url, user, visible)
