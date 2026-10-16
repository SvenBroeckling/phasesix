"""Foes of the campaign plot as token sources: placing one creates a CampaignFoe."""

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings

from apps.campaigns.models import Campaign, CampaignFoe
from apps.plots.models import Plot, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table import protocol
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.sources import get_source, resolve_source, showcase, token_sources
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
)


def create_plot_foes(test):
    """A plot of the table's campaign with two foes, and a foreign plot foe.

    The Augura stands on two elements and is still one source; the Wolf is a
    campaign foe and no plot foe; the Dragon belongs to another campaign's plot.
    """
    foe_type = FoeType.objects.create(name_en="Beasts")
    test.augura = Foe.objects.create(
        name_en="Augura", name_de="Augura", type=foe_type, health=9
    )
    test.elemental = Foe.objects.create(
        name_en="Stone elemental", name_de="Stone elemental", type=foe_type, health=14
    )
    test.wolf = Foe.objects.create(name_en="Wolf", name_de="Wolf", type=foe_type)
    test.dragon = Foe.objects.create(name_en="Dragon", name_de="Drache", type=foe_type)
    test.campaign_wolf = CampaignFoe.objects.create(
        campaign=test.campaign, foe=test.wolf, health=3
    )
    plot = make_plot(test, test.campaign)
    first = PlotElement.objects.create(plot=plot, name="Cave")
    second = PlotElement.objects.create(plot=plot, name="Temple", ordering=1)
    first.foes.set([test.augura, test.elemental])
    second.foes.set([test.augura])
    test.other_campaign = Campaign.objects.create(
        name="Other",
        created_by=test.gm,
        world_extension=test.campaign.world_extension,
        epoch_extension=test.campaign.epoch_extension,
        currency_map=test.campaign.currency_map,
    )
    foreign = PlotElement.objects.create(
        plot=make_plot(test, test.other_campaign), name="Lair"
    )
    foreign.foes.set([test.dragon])


def make_plot(test, campaign):
    return Plot.objects.create(
        name="Plot",
        player_abstract="",
        gm_description="",
        epoch_extension=campaign.epoch_extension,
        world_extension=campaign.world_extension,
        created_by=test.gm,
        campaign=campaign,
    )


class PlotFoeSourceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_plot_foes(cls)

    def test_token_sources_list_each_plot_foe_once_with_full_health(self):
        foes = [
            source
            for source in token_sources(self.campaign)
            if source["kind"] in ("foe", "plot_foe")
        ]

        self.assertEqual(
            [(s["kind"], s["id"], s["name"], s["health"]) for s in foes],
            [
                ("foe", self.campaign_wolf.id, "Wolf", {"value": 3, "max": 6}),
                ("plot_foe", self.augura.id, "Augura", {"value": 9, "max": 9}),
                (
                    "plot_foe",
                    self.elemental.id,
                    "Stone elemental",
                    {"value": 14, "max": 14},
                ),
            ],
        )

    def test_plot_foes_stay_with_their_campaign(self):
        self.assertEqual(
            [(s["kind"], s["id"]) for s in token_sources(self.other_campaign)],
            [("plot_foe", self.dragon.id)],
        )

        Plot.objects.filter(campaign=self.other_campaign).delete()
        self.assertEqual(token_sources(self.other_campaign), [])

    def test_get_and_resolve_find_only_foes_of_the_campaign_plot(self):
        self.assertEqual(
            get_source(self.campaign, "plot_foe", self.augura.id), self.augura
        )
        self.assertEqual(
            resolve_source(self.campaign, foe_id=str(self.elemental.id)),
            ("plot_foe", self.elemental),
        )
        for foe in (self.dragon, self.wolf):
            with self.subTest(foe=foe.name), self.assertRaises(LookupError):
                resolve_source(self.campaign, foe_id=foe.id)
            with self.subTest(foe=foe.name), self.assertRaises(LookupError):
                get_source(self.campaign, "plot_foe", foe.id)
        with self.assertRaises(LookupError):
            resolve_source(
                self.campaign,
                foe_id=self.augura.id,
                campaign_foe_id=self.campaign_wolf.id,
            )

    def test_showcase_of_a_plot_foe_shows_the_foe(self):
        card = showcase(*resolve_source(self.campaign, foe_id=self.augura.id))

        self.assertEqual(
            (card["kind"], card["name"], card["image_url"]),
            ("plot_foe", "Augura", None),
        )


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlotFoeTokenTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        create_plot_foes(self)
        cache.delete(protocol._showcase_key(self.table))
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket

    async def create(self, socket, **fields):
        await socket.send_json_to({"type": "object.create", **fields})
        return await socket.receive_json_from()

    @database_sync_to_async
    def instances(self, foe):
        return list(
            CampaignFoe.objects.filter(campaign=self.campaign, foe=foe).order_by("pk")
        )

    @database_sync_to_async
    def object_count(self):
        return TableObject.objects.filter(table=self.table).count()

    async def test_each_placed_plot_foe_is_a_new_campaign_foe(self):
        gm = await self.join(self.gm)

        first = (
            await self.create(gm, kind="token", x=100, y=100, foe_id=self.augura.pk)
        )["object"]
        second = (
            await self.create(
                gm, kind="token", x=300, y=100, foe_id=self.augura.pk, name="Augura 2"
            )
        )["object"]

        instances = await self.instances(self.augura)
        self.assertEqual(len(instances), 2)
        self.assertEqual([i.health for i in instances], [9, 9])
        self.assertEqual(
            [first["campaign_foe_id"], second["campaign_foe_id"]],
            [i.pk for i in instances],
        )
        self.assertEqual(first["name"], "Augura")
        self.assertEqual(second["name"], "Augura 2")
        self.assertIsNone(first["character_id"])
        self.assertEqual(first["controlled_by"], [])
        self.assertEqual(first["data"]["health"], {"value": 9, "max": 9})
        self.assertEqual(first["data"]["border"]["color"], "#dc3545")
        self.assertNotIn("foe_id", first)

    async def test_placed_plot_foe_keeps_its_own_health(self):
        gm = await self.join(self.gm)
        first = (await self.create(gm, kind="token", foe_id=self.augura.pk))["object"]
        await self.create(gm, kind="token", foe_id=self.augura.pk)

        def wound_first():
            instance = CampaignFoe.objects.get(pk=first["campaign_foe_id"])
            instance.health = 2
            instance.save()

        await database_sync_to_async(wound_first)()

        message = await gm.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["id"], first["id"])
        self.assertEqual(message["object"]["data"]["health"], {"value": 2, "max": 9})
        self.assertTrue(await gm.receive_nothing())
        self.assertEqual([i.health for i in await self.instances(self.augura)], [2, 9])

    async def test_existing_campaign_foes_still_become_tokens(self):
        gm = await self.join(self.gm)

        token = (
            await self.create(gm, kind="token", campaign_foe_id=self.campaign_wolf.pk)
        )["object"]

        self.assertEqual(token["campaign_foe_id"], self.campaign_wolf.pk)
        self.assertEqual(len(await self.instances(self.wolf)), 1)

    async def test_rejected_plot_foes_create_nothing(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        cases = (
            (gm, {"kind": "token", "foe_id": self.dragon.pk}),
            (gm, {"kind": "token", "foe_id": self.wolf.pk}),
            (gm, {"kind": "token", "foe_id": "abc"}),
            (gm, {"kind": "note", "foe_id": self.augura.pk}),
            (
                gm,
                {
                    "kind": "token",
                    "foe_id": self.augura.pk,
                    "campaign_foe_id": self.campaign_wolf.pk,
                },
            ),
            (player, {"kind": "token", "foe_id": self.augura.pk}),
            (player, {"kind": "measure", "foe_id": self.augura.pk}),
        )
        for socket, fields in cases:
            with self.subTest(fields=fields, gm=socket is gm):
                message = await self.create(socket, **fields)
                self.assertEqual(message["type"], "error")

        self.assertEqual(await self.instances(self.augura), [])
        self.assertEqual(await self.object_count(), 0)

    async def test_gm_shows_a_plot_foe(self):
        gm = await self.join(self.gm)

        await gm.send_json_to({"type": "showcase.show", "foe_id": self.elemental.pk})

        card = (await gm.receive_json_from())["showcase"]
        self.assertEqual((card["kind"], card["name"]), ("plot_foe", "Stone elemental"))
        await gm.send_json_to({"type": "showcase.show", "foe_id": self.dragon.pk})
        self.assertEqual((await gm.receive_json_from())["type"], "error")
