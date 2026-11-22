from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.contrib.auth.models import AnonymousUser, User
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import NoReverseMatch, reverse

from apps.campaigns.models import Campaign
from apps.plots.models import Plot
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.sources import token_sources
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    build_master_world,
    build_plot_table_world,
    disconnect_sockets,
    set_draft,
)
from apps.table.views import master_plot_url, master_table_url

GM_ENDPOINTS = ("sources", "props", "plot", "world", "world_foes")


class MasterTableRoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_master_world(cls)

    def test_only_tables_of_masters_and_campaigns_are_openable(self):
        copy = self.master.clone(npc_map={})
        copy_table = Table.objects.create(plot=copy, name="Copy")

        openable = Table.objects.openable()

        self.assertIn(self.table, openable)
        self.assertIn(self.master_table, openable)
        self.assertNotIn(copy_table, openable)
        self.assertNotIn(self.master_table, Table.objects.in_campaigns())

        # Master tables are not listed in campaigns.
        self.client.force_login(self.gm)
        response = self.client.get(
            reverse("table:list", kwargs={"campaign_slug": self.campaign.slug})
        )
        self.assertNotIn(self.master_table, response.context["tables"])

        # Staff are the GM of a master table. It has neither players nor
        # viewers: everyone else is denied, whether it is published or a draft
        # (they look at its preview, ``test_preview``). Campaign tables keep
        # their roles.
        self.assertTrue(self.master_table.is_master)
        for draft in (False, True):
            set_draft(self.master, draft)
            self.assertEqual(self.master_table.role_for(self.gm), Table.ROLE_GM)
            for user in (self.player, self.stranger, None, AnonymousUser()):
                with self.subTest(user=user, draft=draft):
                    self.assertEqual(
                        self.master_table.role_for(user), Table.ROLE_DENIED
                    )
                    self.assertFalse(self.master_table.may_view_rolls(user))
        self.assertFalse(self.table.is_master)
        self.assertEqual(self.table.scope, self.campaign)
        self.assertEqual(self.table.role_for(self.gm), Table.ROLE_GM)
        self.assertEqual(self.table.role_for(self.player), Table.ROLE_PLAYER)

        # The token sources of a master are its NPCs and plot foes.
        sources = {(s["kind"], s["id"]) for s in token_sources(self.master)}
        self.assertEqual(
            sources, {("npc", self.master_npc.pk), ("plot_foe", self.foe.pk)}
        )

        # Owning the master does not make a user its GM.
        master = self.plot.make_master(self.player, with_table=True)
        self.assertEqual(master.tables.get().role_for(self.player), Table.ROLE_DENIED)


class MasterTableViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_master_world(cls)
        cls.detail_url = reverse("table:detail", kwargs={"pk": cls.master_table.pk})
        cls.desk_url = master_table_url(cls.master_table)

    def test_the_table_url_of_a_master_only_leads_elsewhere(self):
        preview_url = reverse("table:preview", kwargs={"pk": self.master_table.pk})
        # A published master: everyone to the preview, staff to the curators desk.
        for user, target in (
            (None, preview_url),
            (self.stranger, preview_url),
            (self.gm, self.desk_url),
        ):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = self.client.get(self.detail_url)
                self.assertRedirects(response, target, fetch_redirect_response=False)

        # A draft: others are denied without learning about the plot. The
        # dialog names neither a campaign nor players (there are none) and
        # leads to the plot library, also for someone who is logged in.
        set_draft(self.master)
        for user in (None, self.player, self.stranger):
            with self.subTest(user=user, draft=True):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = self.client.get(
                    self.detail_url, headers={"accept-language": "en"}
                )
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("master_plot", response.context)
                self.assertEqual(response.context["back_url"], reverse("plots:library"))
                self.assertEqual(response.context["back_label"], "Plots")
                config = response.context["config"]
                self.assertEqual(set(config), {"table_id", "me", "labels", "debug"})
                self.assertEqual(config["labels"]["access.back"], "To the plots")
                for key in ("access.member", "access.anonymous"):
                    text = config["labels"][key]
                    self.assertIn("not published or not open to you", text)
                    self.assertNotIn("campaign", text)
                    self.assertNotIn(self.master.name, text)
                self.assertEqual("login_url" in config["me"], user is None)

        # A campaign's table keeps its own words and its way back.
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk}),
            headers={"accept-language": "en"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.context["back_url"], self.campaign.get_absolute_url())
        labels = response.context["config"]["labels"]
        self.assertEqual(labels["access.back"], "Back to campaign")
        self.assertIn("players of this campaign", labels["access.member"])

    def test_the_curators_desk_shows_the_master_table_to_staff(self):
        def desk_url(plot, table):
            return reverse(
                "curators_desk:master_table",
                kwargs={"pk": plot.pk, "table_pk": table.pk},
            )

        # Like the rest of the desk: others are sent to the login.
        for user in (None, self.stranger):
            with self.subTest(user=user):
                if user:
                    self.client.force_login(user)
                response = self.client.get(self.desk_url)
                self.assertEqual(response.status_code, 302)
                self.assertNotEqual(response.url, self.detail_url)

        # Staff open the master table with links back to the master plot and
        # to the table's preview, which leads back here.
        self.client.force_login(self.gm)
        response = self.client.get(self.desk_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["role"], Table.ROLE_GM)
        self.assertEqual(response.context["master_plot"], self.master)
        self.assertEqual(response.context["back_url"], master_plot_url(self.master))
        # The preview's back link leads to the chronicle, as for everyone;
        # "Open master table" there is the way back here.
        self.assertEqual(
            response.context["preview_url"],
            reverse("table:preview", kwargs={"pk": self.master_table.pk}),
        )
        config = response.context["config"]
        # The page itself says the table opens locked (MasterLock.js).
        self.assertEqual(config["me"], {"role": Table.ROLE_GM, "locked": True})
        self.assertEqual(config["players"], [])
        self.assertEqual(config["my_characters"], [])
        self.assertNotIn("dice_log_url", config)
        # The socket and the endpoints stay the table app's.
        self.assertTrue(config["ws_url"].endswith(f"/ws/table/{self.master_table.pk}/"))
        self.assertEqual(
            config["upload_url"],
            reverse("table:upload", kwargs={"pk": self.master_table.pk}),
        )

        # Only a master's own table lives there.
        other = self.plot.make_master(self.gm, with_table=True)
        for plot, table in (
            (other, self.master_table),
            (self.plot, self.master_table),
            (self.master, self.table),
        ):
            with self.subTest(plot=plot, table=table):
                response = self.client.get(desk_url(plot, table))
                self.assertEqual(response.status_code, 404)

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

        self.client.force_login(self.gm)
        # The NPC picker offers the master's NPCs, the adventure picker its plot.
        response = self.client.get(
            reverse("table:sources", kwargs={"pk": self.master_table.pk})
        )
        npcs = [s["id"] for s in response.json()["sources"] if s["kind"] == "npc"]
        self.assertEqual(npcs, [self.master_npc.pk])
        response = self.client.get(
            reverse("table:plot", kwargs={"pk": self.master_table.pk})
        )
        self.assertEqual(response.json()["plot"]["name"], self.master.name)

        # The foe panel opens.
        token = self.master_table.tableobject_set.get(foe=self.foe)
        response = self.client.get(reverse("table:foe_panel", kwargs={"pk": token.pk}))
        self.assertEqual(response.status_code, 200)
        # Without a campaign nothing rolls: the attributes show, but not as rolls.
        self.assertIsNone(response.context["room_url"])
        self.assertContains(response, "foe-attribute-tile")
        self.assertNotContains(response, "dice-roll")

        # Staff open the panel of a master NPC they don't own.
        staff = User.objects.create_user("table-staff", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(
            reverse("table:character_panel", kwargs={"pk": self.master_npc.pk})
        )
        self.assertEqual(response.status_code, 200)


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
        self.assertRedirects(first, master_table_url(table))
        self.assertRedirects(second, master_table_url(table))
        self.assertEqual(table.name, self.master.name)
        self.assertFalse(table.tableobject_set.exists())
        self.assertTrue(table.is_master)

    def test_only_staff_posts_create_master_tables_of_masters(self):
        self.client.force_login(self.player)

        response = self.client.post(self.url(self.master))

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.master.has_table)

        # Campaign plots get no master table, and GET is not allowed.
        self.client.force_login(self.gm)
        response = self.client.post(self.url(self.plot))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.plot.has_table)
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

    async def test_everyone_but_staff_is_denied_the_socket(self):
        # Published or a draft: who is not staff gets the preview, never the socket.
        for draft in (False, True):
            await database_sync_to_async(set_draft)(self.master, draft)
            for user in (self.player, self.stranger, AnonymousUser()):
                with self.subTest(user=user, draft=draft):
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

    async def test_controllers_combat_and_view_pulls_are_refused(self):
        gm, _state = await self.join(self.gm)

        note = await self.create(
            gm, kind="note", x=0, y=0, controlled_by=[self.player.pk]
        )

        self.assertEqual(note["type"], "error")

        # Combat and view pulls are refused.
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
