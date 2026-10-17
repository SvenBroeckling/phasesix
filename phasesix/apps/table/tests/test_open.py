import threading

from django.db import close_old_connections
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse

from apps.table.models import Table
from apps.table.tests.utils import create_table_world
from apps.table.views import TableOpenView


class TableOpenViewTests(TestCase):
    """POST /table/campaign/<slug>/open/ opens the newest table or creates one."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:open", kwargs={"campaign_slug": self.campaign.slug})

    def post(self, user):
        if user is None:
            self.client.logout()
        else:
            self.client.force_login(user)
        return self.client.post(self.url)

    def test_members_without_tables_create_one_and_land_on_it(self):
        self.table.delete()
        response = self.post(self.player)
        table = Table.objects.get(campaign=self.campaign)
        self.assertRedirects(
            response, table.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertEqual(table.name, self.campaign.name)

        # The next click opens the same table instead of creating another one.
        response = self.post(self.gm)
        self.assertRedirects(
            response, table.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertEqual(Table.objects.filter(campaign=self.campaign).count(), 1)

    def test_gm_without_tables_creates_one(self):
        self.table.delete()
        response = self.post(self.gm)
        table = Table.objects.get(campaign=self.campaign)
        self.assertRedirects(
            response, table.get_absolute_url(), fetch_redirect_response=False
        )

    def test_existing_tables_open_the_newest(self):
        newer = Table.objects.create(campaign=self.campaign, name="Harbour")
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                response = self.post(user)
                self.assertRedirects(
                    response, newer.get_absolute_url(), fetch_redirect_response=False
                )
        self.table.save()  # bumps modified_at
        self.assertRedirects(
            self.post(self.player),
            self.table.get_absolute_url(),
            fetch_redirect_response=False,
        )
        self.assertEqual(Table.objects.filter(campaign=self.campaign).count(), 2)

    def test_strangers_and_anonymous_are_refused_on_participants_only_campaigns(self):
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        self.assertEqual(self.post(self.stranger).status_code, 403)
        self.assertEqual(self.post(None).status_code, 403)

    def test_viewers_open_the_newest_table_of_a_world_viewable_campaign(self):
        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.assertRedirects(
                    self.post(user),
                    self.table.get_absolute_url(),
                    fetch_redirect_response=False,
                )

    def test_viewers_never_create_a_table(self):
        self.table.delete()
        list_url = reverse("table:list", kwargs={"campaign_slug": self.campaign.slug})
        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.assertRedirects(
                    self.post(user), list_url, fetch_redirect_response=False
                )
        self.assertFalse(Table.objects.exists())

    def test_get_is_not_allowed(self):
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_unknown_campaign_is_404(self):
        self.client.force_login(self.gm)
        url = reverse("table:open", kwargs={"campaign_slug": "no-such-campaign"})
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_csrf_is_required(self):
        self.table.delete()
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.player)
        self.assertEqual(client.post(self.url).status_code, 403)
        self.assertFalse(Table.objects.exists())


class TableOpenRaceTests(TransactionTestCase):
    """Two clicks at the same time must not create two tables."""

    def setUp(self):
        create_table_world(self)
        self.table.delete()

    def test_concurrent_clicks_create_one_table(self):
        view = TableOpenView.as_view()
        barrier = threading.Barrier(4)
        statuses = []
        errors = []

        def click(user):
            try:
                request = RequestFactory().post("/")
                request.user = user
                barrier.wait()
                statuses.append(
                    view(request, campaign_slug=self.campaign.slug).status_code
                )
            except Exception as error:  # noqa: BLE001 - reported below
                errors.append(error)
            finally:
                close_old_connections()

        threads = [
            threading.Thread(target=click, args=(user,))
            for user in (self.gm, self.player, self.other_player, self.player)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(statuses, [302] * 4)
        self.assertEqual(Table.objects.filter(campaign=self.campaign).count(), 1)
