"""PhaseSix's pages around the table page (``views.pages``): a campaign's tables, opening and
creating them, a master plot's table on the curators desk, its preview and the sandbox. Ported from the
retired ``apps/table/tests/`` (test_open, test_master_table, test_preview)."""

import threading
import uuid
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.files.base import ContentFile
from django.db import close_old_connections
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.urls import NoReverseMatch, reverse
from taflor_server import api

from apps.plots.models import Plot
from apps.table_phasesix import bridge, sandbox
from apps.table_phasesix.host import master_plot_url, master_table_url
from apps.table_phasesix.tests.test_host import SKIN, page_config
from apps.table_phasesix.tests.utils import (
    Table,
    TableObject,
    create_table_world,
    image_bytes,
    make_table,
    make_token,
)
from apps.table_phasesix.views.pages import TableCreateView, TableOpenView
from apps.worlds.models import World


def table_url(table):
    return reverse("table:detail", kwargs={"pk": table.pk})


def set_draft(master, draft=True):
    """Make the (published) master a draft of the curators desk, or publish it again."""
    Plot.objects.filter(pk=master.pk).update(is_homebrew=draft)


class TableListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.url = reverse("table:list", kwargs={"campaign_slug": cls.campaign.slug})

    def test_the_campaigns_tables_for_its_members_and_more_for_its_gm(self):
        make_table(self.campaign, "Harbour")
        self.client.force_login(self.player)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        # By name, the master plot's table not among them.
        self.assertEqual(
            [table.name for table, _url in response.context["tables"]],
            ["Harbour", "Ruins"],
        )
        self.assertContains(response, table_url(self.table))
        self.assertNotIn("form", response.context)
        self.assertNotContains(
            response,
            reverse("table:create", kwargs={"campaign_slug": self.campaign.slug}),
        )

        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_the_gm_creates_a_named_table_and_lands_on_it(self):
        create_url = reverse(
            "table:create", kwargs={"campaign_slug": self.campaign.slug}
        )
        self.client.force_login(self.player)
        self.assertEqual(
            self.client.post(create_url, {"name": "Cave"}).status_code, 403
        )

        self.client.force_login(self.gm)
        self.assertContains(self.client.get(self.url), create_url)
        response = self.client.post(create_url, {"name": "Cave"})
        table = bridge.tables_of(self.campaign).get(name="Cave")
        self.assertRedirects(response, table_url(table), fetch_redirect_response=False)
        self.assertEqual(table.game_id, self.table.game_id)

        for name in ("", "x" * 81):
            with self.subTest(name=name):
                response = self.client.post(create_url, {"name": name})
                self.assertEqual(response.status_code, 400)
                self.assertIn("name", response.context["form"].errors)
        self.assertEqual(bridge.tables_of(self.campaign).count(), 2)
        self.assertEqual(self.client.get(create_url).status_code, 405)


class ArchivedGameTests(TestCase):
    """A game its GM archived on the management screen: PhaseSix's pages list its tables as
    archived without a way in, the GM gets the way to the screen that restores it, and
    nothing creates a table in it."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.list_url = reverse(
            "table:list", kwargs={"campaign_slug": cls.campaign.slug}
        )
        cls.open_url = reverse(
            "table:open", kwargs={"campaign_slug": cls.campaign.slug}
        )
        cls.create_url = reverse(
            "table:create", kwargs={"campaign_slug": cls.campaign.slug}
        )
        cls.screen_url = f"/table/manage/games/g/{cls.table.game.key}/"
        api.archive_game(cls.table.game)

    def test_the_campaign_link_says_archived_and_leads_the_gm_to_the_restore(self):
        from apps.table_phasesix.templatetags.table_tags import campaign_table_link

        self.assertEqual(
            campaign_table_link(self.campaign, self.gm),
            {
                "archived": True,
                "list_url": self.list_url,
                "manage_url": self.screen_url,
                "campaign_id": self.campaign.pk,
            },
        )
        self.assertIsNone(campaign_table_link(self.campaign, self.player)["manage_url"])
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        self.assertIsNone(
            campaign_table_link(self.campaign, self.stranger, viewers=True)
        )

        api.restore_game(self.table.game)
        self.assertEqual(
            campaign_table_link(self.campaign, self.gm)["url"], table_url(self.table)
        )

    def test_the_campaign_page_offers_no_way_into_the_table(self):
        # The page header needs a backdrop, and the test extensions have no image.
        self.campaign.backdrop_image.save("backdrop.png", ContentFile(image_bytes()))
        self.client.force_login(self.gm)
        response = self.client.get(self.campaign.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.screen_url)
        self.assertNotContains(response, table_url(self.table))
        self.assertNotContains(response, self.open_url)

        self.client.force_login(self.player)
        response = self.client.get(self.campaign.get_absolute_url())
        self.assertNotContains(response, self.screen_url)
        self.assertNotContains(response, table_url(self.table))
        self.assertNotContains(response, self.open_url)

    def test_the_table_list_shows_the_tables_as_archived(self):
        self.client.force_login(self.gm)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tables"], [(self.table, None)])
        self.assertTrue(response.context["archived"])
        self.assertContains(response, self.screen_url)
        self.assertNotContains(response, table_url(self.table))
        self.assertNotContains(response, self.create_url)
        self.assertNotIn("form", response.context)

        self.client.force_login(self.player)
        response = self.client.get(self.list_url)
        self.assertNotContains(response, self.screen_url)
        self.assertNotContains(response, table_url(self.table))

    def test_nothing_creates_or_opens_a_table_of_an_archived_game(self):
        self.client.force_login(self.gm)
        response = self.client.post(self.create_url, {"name": "Cave"})
        self.assertRedirects(response, self.list_url, fetch_redirect_response=False)
        Table.objects.filter(pk=self.table.pk).delete()
        for user in (self.gm, self.player):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.post(self.open_url)
                self.assertRedirects(
                    response, self.list_url, fetch_redirect_response=False
                )
        self.assertFalse(bridge.tables_of(self.campaign).exists())

        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(self.open_url).status_code, 403)


class TableOpenViewTests(TestCase):
    """POST /table/campaign/<slug>/open/ opens the newest table or creates one."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.url = reverse("table:open", kwargs={"campaign_slug": cls.campaign.slug})

    def post(self, user):
        if user is None:
            self.client.logout()
        else:
            self.client.force_login(user)
        return self.client.post(self.url)

    def test_strangers_and_anonymous_are_refused_on_participants_only_campaigns(self):
        self.assertEqual(self.post(self.stranger).status_code, 403)
        self.assertEqual(self.post(None).status_code, 403)

    def test_viewers_open_the_newest_table_of_a_world_viewable_campaign(self):
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        newer = make_table(self.campaign, "Harbour")
        for user in (self.gm, self.player, self.stranger, None):
            with self.subTest(user=user):
                self.assertRedirects(
                    self.post(user), table_url(newer), fetch_redirect_response=False
                )
        api.update_table(self.table, {"name": "Ruins again"})  # the newest now
        self.assertRedirects(
            self.post(self.player),
            table_url(self.table),
            fetch_redirect_response=False,
        )
        self.assertEqual(bridge.tables_of(self.campaign).count(), 2)

    def test_viewers_never_create_a_table(self):
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        bridge.tables_of(self.campaign).delete()
        list_url = reverse("table:list", kwargs={"campaign_slug": self.campaign.slug})
        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.assertRedirects(
                    self.post(user), list_url, fetch_redirect_response=False
                )
        self.assertFalse(bridge.tables_of(self.campaign).exists())

        # A member's click needs the CSRF token ...
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.player)
        self.assertEqual(client.post(self.url).status_code, 403)
        self.assertFalse(bridge.tables_of(self.campaign).exists())

        # ... and then creates the table in the campaign's game and lands on it.
        response = self.post(self.player)
        table = bridge.tables_of(self.campaign).get()
        self.assertRedirects(response, table_url(table), fetch_redirect_response=False)
        self.assertEqual(table.name, self.campaign.name)
        self.assertEqual(table.game, bridge.game_of(self.campaign))

        # The next click opens the same table instead of creating another one.
        response = self.post(self.gm)
        self.assertRedirects(response, table_url(table), fetch_redirect_response=False)
        self.assertEqual(bridge.tables_of(self.campaign).count(), 1)

    def test_unknown_campaign_is_404(self):
        self.client.force_login(self.gm)
        url = reverse("table:open", kwargs={"campaign_slug": "no-such-campaign"})
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 405)


class TableOpenRaceTests(TransactionTestCase):
    """Two clicks at the same time must not create two tables (or two games)."""

    def setUp(self):
        create_table_world(self)
        Table.objects.all().delete()
        bridge.game_of(self.campaign).delete()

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
            for user in (self.gm, self.player, self.gm, self.player)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(statuses, [302] * 4)
        self.assertEqual(bridge.tables_of(self.campaign).count(), 1)


class TableCreateRaceTests(TransactionTestCase):
    """A double submit of the create form before the campaign has a game creates one game
    and two tables, and no error (its game link is unique)."""

    def setUp(self):
        create_table_world(self)
        Table.objects.all().delete()
        bridge.game_of(self.campaign).delete()

    def test_concurrent_submits_share_one_game(self):
        view = TableCreateView.as_view()
        barrier = threading.Barrier(3)
        statuses = []
        errors = []

        def submit(name):
            try:
                request = RequestFactory().post("/", {"name": name})
                request.user = self.gm
                request._dont_enforce_csrf_checks = True
                barrier.wait()
                statuses.append(
                    view(request, campaign_slug=self.campaign.slug).status_code
                )
            except Exception as error:  # noqa: BLE001 - reported below
                errors.append(error)
            finally:
                close_old_connections()

        threads = [
            threading.Thread(target=submit, args=(name,))
            for name in ("Cave", "Harbour", "Tower")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(statuses, [302] * 3)
        tables = bridge.tables_of(self.campaign)
        self.assertEqual(
            sorted(tables.values_list("name", flat=True)), ["Cave", "Harbour", "Tower"]
        )
        self.assertEqual(len({table.game_id for table in tables}), 1)


class MasterTablePageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.detail_url = table_url(cls.master_table)
        cls.desk_url = master_table_url(cls.master, cls.master_table)
        cls.preview_url = reverse("table:preview", kwargs={"pk": cls.master_table.pk})

    def get(self, user, url, **kwargs):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return self.client.get(url, **kwargs)

    def test_the_table_url_of_a_master_only_leads_elsewhere(self):
        # A published master: everyone to the preview, staff to the curators desk.
        for user, target in (
            (None, self.preview_url),
            (self.stranger, self.preview_url),
            (self.gm, self.preview_url),
            (self.staff, self.desk_url),
        ):
            with self.subTest(user=user):
                self.assertRedirects(
                    self.get(user, self.detail_url),
                    target,
                    fetch_redirect_response=False,
                )

        # A draft: others are denied without learning about the plot.
        set_draft(self.master)
        for user in (None, self.player, self.stranger):
            with self.subTest(user=user, draft=True):
                response = self.get(user, self.detail_url)
                self.assertEqual(response.status_code, 403)
                self.assertNotContains(response, self.master.name, status_code=403)
                config = response.context["config"]
                self.assertEqual(
                    set(config), {"table_id", "identity", "labels", "debug"}
                )
                # The way back names nothing of the table (denied_links).
                self.assertEqual(config["identity"]["backUrl"], reverse("index"))
                self.assertEqual(config["identity"]["backLabel"], "Zur Startseite")
                self.assertEqual("loginUrl" in config["identity"], user is None)

        # A campaign's table shows at its address; a stranger to it gets the same way
        # back as to a master table, without the campaign's name.
        response = self.get(self.player, table_url(self.table))
        self.assertEqual(response.status_code, 200)
        response = self.get(self.stranger, table_url(self.table))
        self.assertEqual(response.status_code, 403)
        identity = response.context["config"]["identity"]
        self.assertEqual(identity["backUrl"], reverse("index"))
        self.assertNotContains(response, self.campaign.name, status_code=403)
        self.assertNotContains(response, self.table.name, status_code=403)

    def test_the_curators_desk_shows_the_master_table_to_staff(self):
        # Like the rest of the desk: others are sent to the login.
        for user in (None, self.stranger):
            with self.subTest(user=user):
                response = self.get(user, self.desk_url)
                self.assertEqual(response.status_code, 302)
                self.assertNotEqual(response.url, self.detail_url)

        # Staff open the master table, locked, with links back to the master plot and
        # to the table's preview, which leads back here.
        response = self.get(
            self.staff, self.desk_url, headers={"accept-language": "en"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["role"], "gm")
        config = page_config(response)
        identity = config["identity"]
        self.assertIs(identity["me"]["locked"], True)
        self.assertEqual(identity["backUrl"], master_plot_url(self.master))
        self.assertEqual(identity["backLabel"], self.master.name)
        self.assertEqual(
            identity["links"], [{"url": self.preview_url, "label": "Preview"}]
        )
        self.assertEqual(identity["myActors"], [])
        self.assertContains(response, self.preview_url)
        self.assertEqual(config["host"]["theme"], {"skin": SKIN})
        # The socket and the endpoints stay the core's.
        self.assertTrue(config["ws_url"].endswith(f"/ws/table/{self.master_table.pk}/"))
        self.assertNotIn("rolls", config["host"])
        # The favicon of the site (page_head).
        self.assertContains(response, "favicon-32x32.png")

        # Only a master's own table lives there.
        other = Plot.objects.create(
            name="Other master",
            created_by=self.staff,
            world_extension=self.master.world_extension,
            epoch_extension=self.master.epoch_extension,
        )
        make_table(other, "Other table")
        for plot, table in (
            (other, self.master_table),
            (self.master, self.table),
        ):
            with self.subTest(plot=plot.name, table=table.name):
                response = self.client.get(master_table_url(plot, table))
                self.assertEqual(response.status_code, 404)

    def test_the_way_back_without_the_desks_editor(self):
        from unittest import mock

        def without_editor(name, *args, **kwargs):
            if name == "curators_desk:master_plot":
                raise NoReverseMatch(name)
            return reverse(name, *args, **kwargs)

        with mock.patch("apps.table_phasesix.host.reverse", side_effect=without_editor):
            url = master_plot_url(self.master)

        self.assertEqual(url, reverse("curators_desk:dashboard"))


class CreateMasterTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.empty = Plot.objects.create(
            name="Empty master",
            created_by=cls.staff,
            world_extension=cls.master.world_extension,
            epoch_extension=cls.master.epoch_extension,
        )

    def url(self, plot):
        return reverse("table:create_master_table", kwargs={"pk": plot.pk})

    def test_staff_create_an_empty_master_table_once(self):
        self.client.force_login(self.staff)

        first = self.client.post(self.url(self.empty))
        second = self.client.post(self.url(self.empty))

        table = bridge.tables_of(self.empty).get()
        desk_url = master_table_url(self.empty, table)
        self.assertRedirects(first, desk_url, fetch_redirect_response=False)
        self.assertRedirects(second, desk_url, fetch_redirect_response=False)
        self.assertEqual(table.name, self.empty.name)
        self.assertFalse(TableObject.objects.filter(table=table).exists())
        self.assertTrue(bridge.scope_of(table).is_master)

        # A master with a table opens its newest one.
        response = self.client.post(self.url(self.master))
        self.assertRedirects(
            response,
            master_table_url(self.master, self.master_table),
            fetch_redirect_response=False,
        )

    def test_only_staff_posts_create_master_tables_of_masters(self):
        self.client.force_login(self.player)

        response = self.client.post(self.url(self.empty))

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.empty.has_table)

        # Campaign plots get no master table, and GET is not allowed.
        campaign_plot = Plot.objects.create(
            name="Campaign plot",
            created_by=self.gm,
            campaign=self.campaign,
            world_extension=self.master.world_extension,
            epoch_extension=self.master.epoch_extension,
        )
        self.client.force_login(self.staff)
        response = self.client.post(self.url(campaign_plot))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(campaign_plot.has_table)
        self.assertEqual(self.client.get(self.url(self.empty)).status_code, 405)


class ArchivedMasterGameTests(TestCase):
    """A master plot whose game staff archived on the management screen, as V1 did for
    campaigns (ArchivedGameTests): the curators desk and the chronicle mark its table as
    archived without a way in, staff get the way to the screen that restores it, and
    nothing opens, creates or previews the table until it is restored."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.screen_url = f"/table/manage/games/g/{cls.master_table.game.key}/"
        cls.create_url = reverse(
            "table:create_master_table", kwargs={"pk": cls.master.pk}
        )
        cls.desk_table_url = master_table_url(cls.master, cls.master_table)
        cls.preview_url = reverse("table:preview", kwargs={"pk": cls.master_table.pk})
        cls.library_url = reverse("plots:library_plot", kwargs={"pk": cls.master.pk})
        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beasts")
        )
        cls.token = make_token(cls.master_table, "Wolf", foe=foe)
        api.archive_game(cls.master_table.game)

    def get(self, user, url, **kwargs):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return self.client.get(url, **kwargs)

    def test_the_desk_marks_the_master_table_archived_with_the_restore(self):
        from apps.curators_desk.views import set_master_table_links

        set_master_table_links(self.master)
        self.assertTrue(self.master.table_archived)
        self.assertEqual(self.master.table_manage_url, self.screen_url)
        self.assertIsNone(self.master.table_url)
        self.assertIsNone(self.master.create_table_url)
        for url in (
            master_plot_url(self.master),
            reverse("curators_desk:master_plots"),
        ):
            with self.subTest(url=url):
                response = self.get(self.staff, url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, self.screen_url)
                self.assertNotContains(response, self.desk_table_url)
                self.assertNotContains(response, self.create_url)

        api.restore_game(self.master_table.game)
        set_master_table_links(self.master)
        self.assertFalse(self.master.table_archived)
        self.assertIsNone(self.master.table_manage_url)
        self.assertEqual(self.master.table_url, self.desk_table_url)

    def test_nothing_opens_creates_or_previews_the_table_of_an_archived_master(self):
        self.client.force_login(self.staff)
        response = self.client.post(self.create_url)
        self.assertRedirects(
            response, master_plot_url(self.master), fetch_redirect_response=False
        )
        self.assertEqual(self.get(self.staff, self.desk_table_url).status_code, 410)
        Table.objects.filter(pk=self.master_table.pk).delete()
        self.client.post(self.create_url)
        self.assertFalse(bridge.tables_of(self.master).exists())
        self.client.force_login(self.player)
        self.assertEqual(self.client.post(self.create_url).status_code, 403)

    def test_the_preview_leads_back_to_the_chronicle_while_archived(self):
        back = f"{self.preview_url}?{urlencode({'back': self.library_url})}"
        for user in (self.staff, self.player, None):
            with self.subTest(user=user):
                self.assertRedirects(
                    self.get(user, back),
                    self.library_url,
                    fetch_redirect_response=False,
                )
                self.assertEqual(
                    self.get(
                        user, portrait_url(self.master_table, self.token)
                    ).status_code,
                    404,
                )
        api.restore_game(self.master_table.game)
        self.assertEqual(self.get(self.player, back).status_code, 200)

    def test_the_chronicle_offers_no_preview_and_the_restore_to_staff(self):
        for user, manage_url in (
            (self.staff, self.screen_url),
            (self.player, None),
            (None, None),
        ):
            with self.subTest(user=user):
                response = self.get(user, self.library_url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["tables"], [])
                self.assertTrue(response.context["table_archived"])
                self.assertEqual(response.context["table_manage_url"], manage_url)
                self.assertNotContains(response, self.preview_url)

        api.restore_game(self.master_table.game)
        response = self.get(self.player, self.library_url)
        self.assertEqual(response.context["tables"], [self.master_table])
        self.assertFalse(response.context["table_archived"])
        self.assertContains(response, self.preview_url)


def portrait_url(table, token):
    return reverse(
        "table:preview_portrait", kwargs={"pk": table.pk, "object_id": token.pk}
    )


class TablePreviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import Foe, FoeType

        create_table_world(cls)
        cls.url = reverse("table:preview", kwargs={"pk": cls.master_table.pk})
        cls.library_url = reverse("plots:library_plot", kwargs={"pk": cls.master.pk})
        cls.foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beasts")
        )
        cls.token = make_token(cls.master_table, "Wolf", foe=cls.foe)
        cls.campaign_token = make_token(cls.table, "Wolf", foe=cls.foe)

    def get(self, user, url, *args, **kwargs):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return self.client.get(url, *args, **kwargs)

    def test_whoever_reads_the_chronicle_may_preview_the_master_table(self):
        campaign_url = reverse("table:preview", kwargs={"pk": self.table.pk})
        token_url = portrait_url(self.master_table, self.token)
        users = (self.staff, self.gm, self.player, self.stranger, None)
        for user in users:
            with self.subTest(user=user, draft=False):
                self.assertEqual(self.get(user, self.url).status_code, 200)
                self.assertEqual(self.get(user, token_url).status_code, 200)
                # A campaign's table has no preview.
                self.assertEqual(self.get(user, campaign_url).status_code, 404)

        # A draft is previewed by staff and its owner; what one may not preview does
        # not exist.
        set_draft(self.master)
        own = Plot.objects.create(
            name="Own master",
            created_by=self.player,
            world_extension=self.master.world_extension,
            epoch_extension=self.master.epoch_extension,
            is_homebrew=True,
        )
        own_table = make_table(own, "Own table")
        own_url = reverse("table:preview", kwargs={"pk": own_table.pk})
        for user, url, status in (
            (None, self.url, 404),
            (self.stranger, self.url, 404),
            (self.staff, self.url, 200),
            (self.stranger, own_url, 404),
            (self.player, own_url, 200),
            (None, token_url, 404),
            (self.stranger, token_url, 404),
            (self.staff, token_url, 200),
        ):
            with self.subTest(user=user, url=url):
                self.assertEqual(self.get(user, url).status_code, status)

    def test_the_snapshot_holds_everything_and_nothing_that_reaches_the_server(self):
        TableObject.objects.filter(pk=self.token.pk).update(hidden=True)

        response = self.client.get(self.url, headers={"accept-language": "en"})

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "table_phasesix/preview.html")
        config = response.context["config"]
        self.assertEqual(
            config["me"], {"user_id": None, "is_gm": False, "role": "preview"}
        )
        objects = {obj["id"]: obj for obj in config["objects"]}
        self.assertEqual(set(objects), {str(self.token.pk)})
        self.assertTrue(objects[str(self.token.pk)]["hidden"])
        self.assertEqual(config["labels"]["status.offline"], "Preview")
        self.assertEqual(config["theme"], {"skin": SKIN})
        self.assertEqual(config["gm_user_ids"], [])
        # Nothing to change the server with: the one endpoint reads a portrait.
        self.assertEqual(
            config["portrait_url"].replace("{id}", str(self.token.pk)),
            portrait_url(self.master_table, self.token),
        )
        for key in ("ws_url", "csrf_token", "identity", "host"):
            self.assertNotIn(key, config)
        self.assertNotIn("csrftoken", response.cookies)
        self.assertNotIn("master_table_url", response.context)
        self.assertContains(response, "data-preview-spoilers")
        self.assertContains(response, "table/js/preview/main.js")

    def test_a_table_named_after_its_plot_shows_the_name_once_in_the_title(self):
        for name, title in (
            (self.master.name, f"<title>{self.master.name} (Preview)</title>"),
            ("Harbour", f"<title>Harbour - {self.master.name} (Preview)</title>"),
        ):
            with self.subTest(name=name):
                api.update_table(self.master_table, {"name": name})
                response = self.client.get(self.url, headers={"accept-language": "en"})
                self.assertContains(response, title, html=True)

    def test_every_token_of_the_table_has_its_portrait_and_no_other(self):
        self.foe.image.save("wolf.png", ContentFile(image_bytes()), save=True)
        TableObject.objects.filter(pk=self.token.pk).update(hidden=True)
        url = portrait_url(self.master_table, self.token)

        # The hidden token of a foe with an image, to an anonymous visitor.
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["image_url"])
        self.assertEqual(self.client.post(url).status_code, 405)

        # A token without a source has none; other objects, other tables' tokens and
        # unknown ids are no tokens of this table.
        plain = TableObject.objects.create(
            table=self.master_table, kind=api.KIND_TOKEN, layer="tokens", name="Plain"
        )
        response = self.client.get(portrait_url(self.master_table, plain))
        self.assertEqual(response.json(), {"image_url": None})
        note = TableObject.objects.create(
            table=self.master_table, kind=api.KIND_NOTE, name="Note"
        )
        for object_id in (note.pk, self.campaign_token.pk, uuid.uuid4()):
            with self.subTest(object_id=object_id):
                response = self.client.get(
                    reverse(
                        "table:preview_portrait",
                        kwargs={"pk": self.master_table.pk, "object_id": object_id},
                    )
                )
                self.assertEqual(response.status_code, 404)

    def test_the_way_back_and_the_staff_link(self):
        # Without a world of the plot's extension: the library page.
        response = self.client.get(self.url)
        self.assertEqual(response.context["back_url"], self.library_url)

        # With one the visitor may view: its chronicle page.
        world = World.objects.create(
            is_core=True,
            name_de="Preview world",
            slug="preview-world",
            extension=self.master.world_extension,
            brand_logo="brand_logos/preview.png",
        )
        chronicle_url = reverse(
            "world:chronicle", kwargs={"world_slug": world.slug, "pk": self.master.pk}
        )
        response = self.client.get(self.url)
        self.assertEqual(response.context["back_url"], chronicle_url)

        # The chronicle pages pass their own address; only a path of this site counts.
        for back, expected in (
            (self.library_url, self.library_url),
            ("https://evil.example/", chronicle_url),
            ("//evil.example/", chronicle_url),
            ("javascript:alert(1)", chronicle_url),
            ("library", chronicle_url),
        ):
            with self.subTest(back=back):
                response = self.client.get(self.url, {"back": back})
                self.assertEqual(response.context["back_url"], expected)

        # Both chronicle pages offer the preview, with the way back to themselves.
        for url in (self.library_url, chronicle_url):
            with self.subTest(url=url):
                (table,) = self.client.get(url).context["tables"]
                self.assertEqual(table, self.master_table)
                self.assertEqual(
                    table.preview_url, f"{self.url}?{urlencode({'back': url})}"
                )
                back_url = self.client.get(table.preview_url).context["back_url"]
                self.assertEqual(back_url, url)

        # Staff get the link to the master table on the curators desk.
        response = self.get(self.staff, self.url)
        desk_url = master_table_url(self.master, self.master_table)
        self.assertEqual(response.context["master_table_url"], desk_url)
        self.assertContains(response, desk_url)


class SandboxTests(TestCase):
    url = "/table/try/"

    def get(self, **params):
        # In English: the test reads the note's text.
        return self.client.get(self.url, params, headers={"accept-language": "en"})

    def test_visitors_play_the_sea_cave_as_gm_or_player_and_nothing_reaches_the_server(
        self,
    ):
        self.assertEqual(reverse("table:sandbox"), self.url)
        # The start page links it.
        self.assertContains(self.client.get("/"), self.url)

        response = self.get()
        self.assertEqual(response.status_code, 200)
        config = response.context["config"]
        self.assertEqual(
            config["me"], {"user_id": sandbox.GM_ID, "is_gm": True, "role": "gm"}
        )
        # Taflor's offline config with the scene over it: no endpoint, socket or token.
        self.assertEqual(
            set(config),
            set(api.offline_config()) | set(sandbox.scene(as_player=False)),
        )
        self.assertEqual(config["theme"], {"skin": SKIN})
        objects = {obj["id"]: obj for obj in config["objects"]}
        hidden = {key for key, obj in objects.items() if obj["hidden"]}
        self.assertEqual(
            hidden,
            {
                "sandbox-gminfo-tunnel",
                "sandbox-gminfo-kesterby",
                "sandbox-gminfo-false-light",
                "sandbox-token-foe-101",
            },
        )
        tokens = [obj for obj in objects.values() if obj["kind"] == api.KIND_TOKEN]
        self.assertEqual(
            [token["name"] for token in tokens],
            [
                "Miles Mason",
                "Clarisse Loupe",
                "Ralph Arendt",
                "Coastal Smuggler",
                "Maud Garrow",
            ],
        )
        self.assertIn("Try this", objects["sandbox-note-try"]["html"])
        # Every roll rolls PhaseSix dice: the plugin's entry (``test_plugins``).
        self.assertEqual(config["dice_system"], "phasesix:phasesix")
        # Every picture ships as a static file: the page reads nothing from the database.
        for url in {obj["url"] for obj in objects.values() if obj["url"]}:
            with self.subTest(url=url):
                self.assertTrue(url.startswith(settings.STATIC_URL))
                self.assertIsNotNone(finders.find(url[len(settings.STATIC_URL) :]))
        with self.assertNumQueries(0):
            sandbox.scene(as_player=False)

        # Players get neither hidden objects nor GM info, like from the server.
        config = self.get(**{"as": "player"}).context["config"]
        self.assertEqual(config["me"]["user_id"], sandbox.PLAYER_ID)
        self.assertFalse(config["me"]["is_gm"])
        self.assertEqual(
            {obj["id"] for obj in config["objects"]},
            set(objects) - hidden,
        )
        # Nor the hidden foe's source.
        self.assertEqual(
            [source["name"] for source in config["sources"]],
            [token["name"] for token in tokens[:-1]],
        )
        self.assertIn(
            "You are a player now",
            next(o for o in config["objects"] if o["id"] == "sandbox-note-try")["html"],
        )
