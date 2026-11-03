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


class TableLinkPageTests(TestCase):
    """Who sees the "Open campaign table" action, where it leads, and its rendering on
    the campaign and character pages."""

    def setUp(self):
        create_table_world(self)
        # The page headers need a backdrop; the test world has no epoch image.
        for obj in (self.campaign, self.character):
            obj.backdrop_image = SimpleUploadedFile(
                "backdrop.gif", image_bytes(image_format="GIF"), "image/gif"
            )
            obj.save()
        self.table_url = reverse("table:detail", kwargs={"pk": self.table.pk})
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

    def test_participants_only_campaign_page_offers_viewers_nothing(self):
        # Members get the table, others nothing.
        expected = {
            "url": self.table_url,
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

        # Viewers watch the table of a world viewable campaign; only the campaign
        # page offers it.
        viewer_link = {
            "url": self.table_url,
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
                self.assertIsNone(campaign_table_link(self.campaign, user))
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                self.assertEqual(
                    campaign_table_link(self.campaign, user, viewers=True)["open_url"],
                    self.open_url,
                )

        # The PC page shows the campaign table to the GM and players, the NPC page
        # to the GM only; neither offers watching.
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
        self.assertEqual(character_table_link(self.npc, self.gm)["url"], self.table_url)
        for user in (self.player, self.other_player, self.stranger, AnonymousUser()):
            with self.subTest(user=user):
                self.assertIsNone(character_table_link(self.npc, user))

        # The table lookup is one query; players additionally need the
        # membership check.
        campaign = self.campaign.__class__.objects.select_related("created_by").get(
            pk=self.campaign.pk
        )
        with self.assertNumQueries(1):
            campaign_table_link(campaign, self.gm)
        with self.assertNumQueries(2):
            campaign_table_link(campaign, self.player)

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

        # The newest of several tables wins; other campaigns' tables are ignored.
        newer = Table.objects.create(campaign=self.campaign, name="Harbour")
        other = Table.objects.create(
            campaign=self.campaign.__class__.objects.create(
                name="Other campaign",
                created_by=self.gm,
                world_extension=self.campaign.world_extension,
                epoch_extension=self.campaign.epoch_extension,
                currency_map=self.campaign.currency_map,
            ),
            name="Elsewhere",
        )
        now = timezone.now()
        Table.objects.filter(pk=self.table.pk).update(modified_at=now)
        Table.objects.filter(pk=newer.pk).update(modified_at=now - timedelta(days=1))
        Table.objects.filter(pk=other.pk).update(modified_at=now + timedelta(days=2))
        self.assertEqual(
            campaign_table_link(self.campaign, self.player)["url"], self.table_url
        )
        Table.objects.filter(pk=newer.pk).update(modified_at=now + timedelta(days=1))
        self.assertEqual(
            campaign_table_link(self.campaign, self.player)["url"],
            reverse("table:detail", kwargs={"pk": newer.pk}),
        )

        # A character without campaign has no table.
        self.character.campaign = None
        self.character.save()
        self.assertIsNone(character_table_link(self.character, self.player))

    def test_pages_without_tables_post_to_the_open_view(self):
        self.table.delete()
        # Without tables, GM and players get the open form, viewers nothing.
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
        for user in (self.stranger, AnonymousUser()):
            with self.subTest(user=user, table=None):
                self.assertIsNone(
                    campaign_table_link(self.campaign, user, viewers=True)
                )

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
                        self.assertContains(response, f'action="{self.open_url}"')
                        self.assertContains(
                            response, f'form="open-table-{self.campaign.pk}"'
                        )
                        self.assertContains(response, "csrfmiddlewaretoken")
                    else:
                        self.assertNotContains(response, self.open_url)
