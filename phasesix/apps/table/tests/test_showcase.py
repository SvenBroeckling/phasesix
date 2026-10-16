"""The GM's image showcase: a campaign source's whole image, shown to everyone."""

from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from PIL import Image

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.rules.models import Foe, FoeType
from apps.table import protocol
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    plot_element,
)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class ShowcaseTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        cache.delete(protocol._showcase_key(self.table))
        self.sockets = []
        # A wide portrait: the showcase keeps its whole width, unlike the
        # square token thumbnail.
        self.npc = Character.objects.create(
            name="Innkeeper",
            created_by=self.gm,
            plot=self.campaign.get_or_create_plot(),
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
            image=SimpleUploadedFile("inn.png", image_bytes((300, 100)), "image/png"),
        )
        foe = Foe.objects.create(
            name_en="Wolf",
            name_de="Wolf",
            type=FoeType.objects.create(name_en="Beasts"),
        )
        self.foe = foe
        plot_element(self.campaign, foe)
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        self.foreign_npc = Character.objects.create(
            name="Stranger",
            created_by=self.gm,
            plot=other.get_or_create_plot(),
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )
        self.foreign_foe = Foe.objects.create(name_en="Rat", type=foe.type)
        plot_element(other, self.foreign_foe)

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
        return socket, state

    async def leave(self, socket):
        self.sockets.remove(socket)
        await socket.disconnect()

    async def test_gm_shows_an_image_to_everyone(self):
        gm, state = await self.join(self.gm)
        self.assertIsNone(state["showcase"])
        player, _state = await self.join(self.player)

        await gm.send_json_to({"type": "showcase.show", "character_id": self.npc.pk})
        message = await gm.receive_json_from()
        self.assertEqual(message["type"], "showcase")
        showcase = message["showcase"]
        self.assertEqual(showcase["kind"], "npc")
        self.assertEqual(showcase["name"], "Innkeeper")
        self.assertEqual(len(showcase["key"]), 32)
        self.assertEqual(await player.receive_json_from(), message)

        # The whole image, not the square token crop.
        path = showcase["image_url"].removeprefix(settings.MEDIA_URL)
        with default_storage.open(path) as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (300, 100))

    async def test_foe_and_player_character_without_image(self):
        gm, _state = await self.join(self.gm)
        await gm.send_json_to({"type": "showcase.show", "foe_id": self.foe.pk})
        showcase = (await gm.receive_json_from())["showcase"]
        self.assertEqual(
            (showcase["kind"], showcase["name"], showcase["image_url"]),
            ("plot_foe", "Wolf", None),
        )
        await gm.send_json_to(
            {"type": "showcase.show", "character_id": self.character.pk}
        )
        second = (await gm.receive_json_from())["showcase"]
        self.assertEqual(
            (second["kind"], second["name"]), ("character", self.character.name)
        )
        self.assertNotEqual(second["key"], showcase["key"])

    async def test_players_may_not_show_or_hide(self):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        for message in (
            {"type": "showcase.show", "character_id": self.character.pk},
            {"type": "showcase.hide"},
        ):
            with self.subTest(message=message["type"]):
                await player.send_json_to(message)
                error = await player.receive_json_from()
                self.assertEqual(error["message"], "only the game master may do this")
        self.assertTrue(await gm.receive_nothing())

    async def test_only_sources_of_this_campaign(self):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        for fields in (
            {"character_id": self.foreign_npc.pk},
            {"foe_id": self.foreign_foe.pk},
            {"campaign_foe_id": 1},
            {"character_id": 999_999},
            {"character_id": "1"},
            {"character_id": True},
            {"character_id": self.npc.pk, "foe_id": self.foe.pk},
            {},
            {"image_url": "https://evil.example/x.png"},
        ):
            with self.subTest(fields=fields):
                await gm.send_json_to({"type": "showcase.show", **fields})
                self.assertEqual((await gm.receive_json_from())["type"], "error")
        self.assertTrue(await player.receive_nothing())
        self.assertIsNone(
            await database_sync_to_async(protocol.get_showcase)(self.table)
        )

    async def test_hide_reaches_everyone_and_reconnects_restore_the_showcase(self):
        gm, _state = await self.join(self.gm)
        await gm.send_json_to({"type": "showcase.show", "character_id": self.npc.pk})
        showcase = (await gm.receive_json_from())["showcase"]

        # A player who joins (or reconnects) later gets it with the state.
        player, state = await self.join(self.player)
        self.assertEqual(state["showcase"], showcase)
        await self.leave(player)
        player, state = await self.join(self.player)
        self.assertEqual(state["showcase"], showcase)

        await gm.send_json_to({"type": "showcase.hide"})
        hidden = {"type": "showcase", "showcase": None}
        self.assertEqual(await gm.receive_json_from(), hidden)
        self.assertEqual(await player.receive_json_from(), hidden)
        _socket, state = await self.join(self.player)
        self.assertIsNone(state["showcase"])

    def test_a_forgotten_showcase_expires(self):
        with mock.patch.object(protocol, "cache") as fake_cache:
            protocol.set_showcase(self.table, {"key": "k"})
        fake_cache.set.assert_called_once_with(
            protocol._showcase_key(self.table), {"key": "k"}, timeout=12 * 60 * 60
        )

    async def test_strangers_never_see_it(self):
        gm, _state = await self.join(self.gm)
        await gm.send_json_to({"type": "showcase.show", "character_id": self.npc.pk})
        await gm.receive_json_from()
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = self.stranger
        connected, _code = await socket.connect()
        self.assertFalse(connected)
