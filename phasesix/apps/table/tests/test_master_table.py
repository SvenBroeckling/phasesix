from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import NoReverseMatch, reverse

from apps.campaigns.models import Campaign
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.sources import token_sources
from apps.table.tests.test_plot_table import build_plot_table_world
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    disconnect_sockets,
)
from apps.table.views import master_plot_url

GM_ENDPOINTS = ("sources", "props", "plot", "world", "world_foes")


def build_master_world(test):
    """The plot table world with a master of the plot that carries its table.

    ``gm`` is staff; ``player`` and ``stranger`` are not. The wolf is a plot foe.
    """
    build_plot_table_world(test)
    test.element.foes.add(test.foe)
    test.master = test.plot.make_master(test.gm, with_table=True)
    test.master_table = test.master.tables.get()
    test.master_npc = test.master.plot_npc_set.get()


class MasterTableRoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_master_world(cls)

    def test_staff_are_the_gm_of_a_master_table_and_no_one_else(self):
        self.assertTrue(self.master_table.is_master)
        self.assertEqual(self.master_table.role_for(self.gm), Table.ROLE_GM)
        for user in (self.player, self.stranger, None):
            with self.subTest(user=user):
                self.assertEqual(self.master_table.role_for(user), Table.ROLE_DENIED)

    def test_owning_the_master_does_not_make_a_user_its_gm(self):
        master = self.plot.make_master(self.player, with_table=True)

        self.assertEqual(master.tables.get().role_for(self.player), Table.ROLE_DENIED)

    def test_campaign_tables_keep_their_roles(self):
        self.assertFalse(self.table.is_master)
        self.assertEqual(self.table.scope, self.campaign)
        self.assertEqual(self.table.role_for(self.gm), Table.ROLE_GM)
        self.assertEqual(self.table.role_for(self.player), Table.ROLE_PLAYER)

    def test_only_tables_of_masters_and_campaigns_are_openable(self):
        copy = self.master.clone(npc_map={})
        copy_table = Table.objects.create(plot=copy, name="Copy")

        openable = Table.objects.openable()

        self.assertIn(self.table, openable)
        self.assertIn(self.master_table, openable)
        self.assertNotIn(copy_table, openable)
        self.assertNotIn(self.master_table, Table.objects.in_campaigns())

    def test_master_tables_are_not_listed_in_campaigns(self):
        self.client.force_login(self.gm)

        response = self.client.get(
            reverse("table:list", kwargs={"campaign_slug": self.campaign.slug})
        )

        self.assertNotIn(self.master_table, response.context["tables"])

    def test_token_sources_of_a_master_are_its_npcs_and_plot_foes(self):
        sources = {(s["kind"], s["id"]) for s in token_sources(self.master)}

        self.assertEqual(
            sources, {("npc", self.master_npc.pk), ("plot_foe", self.foe.pk)}
        )


class MasterTableViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_master_world(cls)
        cls.detail_url = reverse("table:detail", kwargs={"pk": cls.master_table.pk})

    def test_staff_open_the_master_table_with_a_banner(self):
        self.client.force_login(self.gm)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["role"], Table.ROLE_GM)
        self.assertEqual(response.context["master_plot"], self.master)
        self.assertContains(response, "table-back-link--master")
        self.assertContains(response, f'href="{master_plot_url(self.master)}"')
        config = response.context["config"]
        self.assertEqual(config["players"], [])
        self.assertEqual(config["my_characters"], [])

    def test_others_are_denied_without_learning_about_the_plot(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)

                response = self.client.get(self.detail_url)

                self.assertEqual(response.status_code, 403)
                self.assertNotContains(response, self.master.name, status_code=403)
                self.assertNotContains(response, "table-back-link", status_code=403)

    def test_anonymous_users_are_denied(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 403)

    def test_banner_links_to_the_curators_desk_until_the_editor_exists(self):
        def without_editor(name, *args, **kwargs):
            if name == "curators_desk:master_plot":
                raise NoReverseMatch(name)
            return reverse(name, *args, **kwargs)

        with mock.patch("apps.table.views.reverse", side_effect=without_editor):
            url = master_plot_url(self.master)

        self.assertEqual(url, reverse("curators_desk:dashboard"))

    def test_gm_endpoints_answer_staff_only(self):
        for name in GM_ENDPOINTS:
            url = reverse(f"table:{name}", kwargs={"pk": self.master_table.pk})
            with self.subTest(name=name):
                self.client.force_login(self.gm)
                self.assertEqual(self.client.get(url).status_code, 200)
                self.client.force_login(self.stranger)
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_npc_picker_offers_the_masters_npcs(self):
        self.client.force_login(self.gm)

        response = self.client.get(
            reverse("table:sources", kwargs={"pk": self.master_table.pk})
        )

        npcs = [s["id"] for s in response.json()["sources"] if s["kind"] == "npc"]
        self.assertEqual(npcs, [self.master_npc.pk])

    def test_adventure_picker_lists_the_master_plot(self):
        self.client.force_login(self.gm)

        response = self.client.get(
            reverse("table:plot", kwargs={"pk": self.master_table.pk})
        )

        self.assertEqual(response.json()["plot"]["name"], self.master.name)

    def test_staff_open_the_panel_of_a_master_npc(self):
        # Not the NPC's owner: the panel opens for the master table's GM.
        staff = User.objects.create_user("table-staff", is_staff=True)
        self.client.force_login(staff)

        response = self.client.get(
            reverse("table:character_panel", kwargs={"pk": self.master_npc.pk})
        )

        self.assertEqual(response.status_code, 200)

    def test_foe_panel_of_a_master_table_has_no_dice(self):
        token = self.master_table.tableobject_set.get(foe=self.foe)
        self.client.force_login(self.gm)

        response = self.client.get(reverse("table:foe_panel", kwargs={"pk": token.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "panel-foe-rolls")


class CreateMasterTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)
        cls.master = cls.plot.make_master(cls.gm)

    def url(self, plot):
        return reverse("table:create_master_table", kwargs={"pk": plot.pk})

    def test_staff_create_an_empty_master_table_once(self):
        self.client.force_login(self.gm)

        first = self.client.post(self.url(self.master))
        second = self.client.post(self.url(self.master))

        table = self.master.tables.get()
        self.assertRedirects(first, table.get_absolute_url())
        self.assertRedirects(second, table.get_absolute_url())
        self.assertEqual(table.name, self.master.name)
        self.assertFalse(table.tableobject_set.exists())
        self.assertTrue(table.is_master)

    def test_others_may_not_create_a_master_table(self):
        self.client.force_login(self.player)

        response = self.client.post(self.url(self.master))

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.master.has_table)

    def test_campaign_plots_get_no_master_table(self):
        self.client.force_login(self.gm)

        response = self.client.post(self.url(self.plot))

        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.plot.has_table)

    def test_get_is_not_allowed(self):
        self.client.force_login(self.gm)

        self.assertEqual(self.client.get(self.url(self.master)).status_code, 405)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class MasterTableConsumerTests(TransactionTestCase):
    def setUp(self):
        build_master_world(self)
        self.sockets = []

    async def connect(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.master_table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        return socket

    async def join(self, user):
        socket = await self.connect(user)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def create(self, socket, **fields):
        await socket.send_json_to({"type": "object.create", **fields})
        return await socket.receive_json_from()

    async def test_others_are_denied_the_socket(self):
        for user in (self.player, self.stranger):
            socket = await self.connect(user)

            self.assertEqual(
                await socket.receive_output(),
                {"type": "websocket.close", "code": 4403},
            )

    async def test_staff_get_the_master_table_as_gm(self):
        _socket, state = await self.join(self.gm)

        self.assertTrue(state["me"]["is_gm"])
        self.assertTrue(state["table"]["master"])
        self.assertIsNone(state["combat"])

    async def test_staff_place_master_npcs_and_foes_but_no_player_characters(self):
        gm, _state = await self.join(self.gm)

        npc = await self.create(
            gm, kind="token", character_id=self.master_npc.pk, x=0, y=0
        )
        foe = await self.create(gm, kind="token", foe_id=self.foe.pk, x=0, y=0)
        campaign_npc = await self.create(
            gm, kind="token", character_id=self.npc.pk, x=0, y=0
        )
        pc = await self.create(
            gm, kind="token", character_id=self.character.pk, x=0, y=0
        )

        self.assertEqual(npc["object"]["character_id"], self.master_npc.pk)
        self.assertEqual(npc["object"]["controlled_by"], [])
        self.assertEqual(foe["object"]["foe_id"], self.foe.pk)
        self.assertEqual(campaign_npc["type"], "error")
        self.assertEqual(pc["type"], "error")

    async def test_controllers_cannot_be_named(self):
        gm, _state = await self.join(self.gm)

        note = await self.create(
            gm, kind="note", x=0, y=0, controlled_by=[self.player.pk]
        )

        self.assertEqual(note["type"], "error")

    async def test_combat_and_view_pulls_are_refused(self):
        gm, _state = await self.join(self.gm)
        token = await database_sync_to_async(
            lambda: str(self.master_table.tableobject_set.get(foe=self.foe).pk)
        )()

        for message in (
            {"type": "combat.add", "token_ids": [token]},
            {"type": "view.pull", "x": 0, "y": 0, "width": 10, "height": 10},
        ):
            await gm.send_json_to(message)
            reply = await gm.receive_json_from()

            self.assertEqual(reply["type"], "error")
            self.assertEqual(
                reply["message"], "a master table has no players or combat"
            )

    @database_sync_to_async
    def adopt(self):
        """A new campaign from the master, as /campaigns/new/ does it."""
        from apps.plots.models import Plot
        from apps.table.cloning import clone_plot_table

        campaign = Campaign.objects.create(
            name="Adopter",
            created_by=self.stranger,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        npc_map = {}
        Plot.objects.get(pk=self.master.pk).clone(
            campaign=campaign, npc_map=npc_map, owner=self.stranger
        )
        clone_plot_table(self.master, campaign, npc_map=npc_map)
        return campaign

    async def test_what_staff_add_is_adopted_with_remapped_npcs(self):
        gm, _state = await self.join(self.gm)
        npc = await self.create(
            gm, kind="token", character_id=self.master_npc.pk, x=0, y=0
        )
        await self.create(gm, kind="note", name="Prepared", x=0, y=0)

        campaign = await self.adopt()

        @database_sync_to_async
        def adopted():
            table = campaign.table_set.get()
            npc_copy = campaign.plot.plot_npc_set.get()
            tokens = table.tableobject_set.filter(name=npc["object"]["name"])
            return (
                set(tokens.values_list("character_id", flat=True)),
                npc_copy.pk,
                table.tableobject_set.filter(kind="note", name="Prepared").exists(),
                table.tableobject_set.filter(kind="map").exists(),
            )

        npc_ids, npc_copy, has_note, has_map = await adopted()
        self.assertEqual(npc_ids, {npc_copy})
        self.assertTrue(has_note)
        self.assertTrue(has_map)
        self.assertEqual(
            await database_sync_to_async(
                lambda: TableObject.objects.filter(
                    table=self.master_table, character=self.master_npc
                ).count()
            )(),
            2,
        )
