"""The GM's image showcase: a campaign source's whole image, shown to everyone."""

import json
import time
from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from PIL import Image

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.rules.models import Foe, FoeType
from apps.table import presence, protocol
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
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

    async def test_new_visible_character_token_sends_full_portrait(self):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)
        await gm.send_json_to(
            {"type": "object.create", "kind": "token", "character_id": self.npc.pk}
        )
        created = await gm.receive_json_from()
        self.assertEqual(created, await player.receive_json_from())
        token = created["object"]
        full_url = token["full_image_url"]
        self.assertTrue(full_url)
        self.assertNotEqual(full_url, token["url"])
        with default_storage.open(full_url.removeprefix(settings.MEDIA_URL)) as stored:
            with Image.open(stored) as image:
                self.assertEqual(image.size, (300, 100))

        await gm.send_json_to(
            {
                "type": "object.create",
                "kind": "token",
                "character_id": self.npc.pk,
                "hidden": True,
            }
        )
        hidden = await gm.receive_json_from()
        self.assertEqual(hidden["object"]["full_image_url"], full_url)
        self.assertTrue(await player.receive_nothing())

    async def test_full_character_portraits_only_follow_visible_tokens(self):
        def make_tokens():
            visible = TableObject.objects.create(
                table=self.table, kind="token", name="Innkeeper", character=self.npc
            )
            hidden = TableObject.objects.create(
                table=self.table,
                kind="token",
                name="Hidden innkeeper",
                character=self.npc,
                hidden=True,
            )
            foe = TableObject.objects.create(
                table=self.table, kind="token", name="Wolf", foe=self.foe
            )
            return str(visible.pk), str(hidden.pk), str(foe.pk)

        visible_id, hidden_id, foe_id = await database_sync_to_async(make_tokens)()
        _gm, gm_state = await self.join(self.gm)
        _player, player_state = await self.join(self.player)
        gm_objects = {obj["id"]: obj for obj in gm_state["objects"]}
        player_objects = {obj["id"]: obj for obj in player_state["objects"]}

        self.assertIn(hidden_id, gm_objects)
        self.assertNotIn(hidden_id, player_objects)
        full_url = player_objects[visible_id]["full_image_url"]
        self.assertEqual(gm_objects[visible_id]["full_image_url"], full_url)
        self.assertEqual(gm_objects[hidden_id]["full_image_url"], full_url)
        self.assertTrue(full_url)
        self.assertNotEqual(full_url, player_objects[visible_id]["url"])
        path = full_url.removeprefix(settings.MEDIA_URL)
        with default_storage.open(path) as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (300, 100))
        self.assertNotIn("full_image_url", player_objects[foe_id])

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

    async def test_strangers_never_see_it(self):
        gm, _state = await self.join(self.gm)
        await gm.send_json_to({"type": "showcase.show", "character_id": self.npc.pk})
        await gm.receive_json_from()
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        await database_sync_to_async(self.campaign.save)()
        socket.scope["user"] = self.stranger
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.assertEqual(
            await socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )
        await socket.disconnect()


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class CampaignShowcaseTests(TransactionTestCase):
    """ "Show to players" on the campaign page puts the image in the tables' showcase too."""

    def setUp(self):
        from apps.plots.models import Handout, Location
        from apps.table.models import Table

        create_table_world(self)
        cache.delete(protocol._showcase_key(self.table))
        self.second_table = Table.objects.create(campaign=self.campaign, name="Cellar")
        cache.delete(protocol._showcase_key(self.second_table))
        cache.delete(presence._key(self.table.pk))
        cache.delete(presence._key(self.second_table.pk))
        cache.delete(presence._campaign_key(self.campaign.pk))

        def upload(name):
            return SimpleUploadedFile(name, image_bytes((300, 100)), "image/png")

        foe = Foe.objects.create(
            name_en="Wolf",
            name_de="Wolf",
            type=FoeType.objects.create(name_en="Beasts"),
            image=upload("wolf.png"),
        )
        element = plot_element(self.campaign, foe)
        npc = Character.objects.create(
            name="Innkeeper",
            created_by=self.gm,
            plot=self.campaign.get_or_create_plot(),
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
            image=upload("inn.png"),
        )
        handout = Handout.objects.create(
            name="Letter", description="-", image=upload("letter.png")
        )
        location = Location.objects.create(
            name="Crypt", description="-", image=upload("crypt.png")
        )
        element.npc.add(npc)
        element.handouts.add(handout)
        element.locations.add(location)
        self.items = {
            "show_npc": (npc, "npc"),
            "show_handout": (handout, "handout"),
            "show_location": (location, "location"),
            "show_foe": (foe, "plot_foe"),
        }

    def consumer(self, user):
        from channels.layers import get_channel_layer
        from django.contrib.auth.models import AnonymousUser

        from apps.campaigns.consumers import DiceConsumer

        consumer = DiceConsumer()
        consumer.scope = {"user": user or AnonymousUser()}
        consumer.room_name = self.campaign.ws_room_name
        consumer.channel_layer = get_channel_layer()
        consumer.channel_name = "campaign-test"
        consumer.send = mock.Mock()
        return consumer

    def listen(self, group):
        """A channel in ``group``; ``heard`` returns what reached it."""
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        channel = async_to_sync(layer.new_channel)()
        async_to_sync(layer.group_add)(group, channel)
        return channel

    def heard(self, channel, *, messages_only=True):
        import asyncio

        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()

        async def drain():
            messages = []
            while True:
                try:
                    event = await asyncio.wait_for(layer.receive(channel), 0.05)
                except TimeoutError:
                    return messages
                messages.append(event["message"] if messages_only else event)

        return async_to_sync(drain)()

    def show(self, consumer, command, item):
        consumer.receive(
            text_data=json.dumps(
                {"type": command, "campaign": self.campaign.pk, "item": item.pk}
            )
        )

    def test_the_campaign_page_still_gets_its_reveal(self):
        from apps.table.models import Table, TableObject

        campaign_room = self.listen(self.campaign.ws_room_name)
        npc, _kind = self.items["show_npc"]

        self.show(self.consumer(self.gm), "show_npc", npc)

        [reveal] = self.heard(campaign_room)
        self.assertEqual(reveal, {"image_url": npc.image.url, "name": "Innkeeper"})

        # Every reveal reaches the showcase of every campaign table.
        for command, (item, kind) in self.items.items():
            with self.subTest(command=command):
                channels = [
                    self.listen(group)
                    for table in (self.table, self.second_table)
                    for group in (table.gm_group, table.players_group)
                ]
                self.show(self.consumer(self.gm), command, item)

                messages = [self.heard(channel) for channel in channels]
                showcase = messages[0][0]["showcase"]
                for heard in messages:
                    self.assertEqual(
                        heard, [{"type": "showcase", "showcase": showcase}]
                    )
                self.assertEqual(showcase["kind"], kind)
                self.assertEqual(showcase["name"], item.name)
                # The whole image, uncropped.
                path = showcase["image_url"].removeprefix(settings.MEDIA_URL)
                with default_storage.open(path) as stored, Image.open(stored) as image:
                    self.assertEqual(image.size, (300, 100))
                for table in (self.table, self.second_table):
                    self.assertEqual(protocol.get_showcase(table), showcase)
        # None of them lies on a table: the showcase needs no table object.
        self.assertFalse(TableObject.objects.exists())

        # Items of other campaigns are not shown.
        from apps.plots.models import Handout

        stray = Handout.objects.create(
            name="Stray",
            description="-",
            image=SimpleUploadedFile("stray.png", image_bytes(), "image/png"),
        )
        channel = self.listen(self.table.gm_group)
        self.show(self.consumer(self.gm), "show_handout", stray)
        self.assertEqual(self.heard(channel), [])

        # A forgotten showcase expires.
        with mock.patch.object(protocol, "cache") as fake_cache:
            protocol.set_showcase(self.table, {"key": "k"})
        fake_cache.set.assert_called_once_with(
            protocol._showcase_key(self.table), {"key": "k"}, timeout=12 * 60 * 60
        )

        # A campaign without a table reveals without error.
        Table.objects.filter(campaign=self.campaign).delete()
        self.heard(campaign_room)
        handout, _kind = self.items["show_handout"]
        with self.assertNoLogs("apps.campaigns.consumers", level="ERROR"):
            self.show(self.consumer(self.gm), "show_handout", handout)
        self.assertEqual(len(self.heard(campaign_room)), 1)

    def test_table_presence_suppresses_only_that_users_page_overlays(self):
        from apps.table.models import Table

        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        foreign_table = Table.objects.create(campaign=other, name="Foreign")
        cache.delete(presence._key(foreign_table.pk))
        presence.join(
            foreign_table, "foreign-device", presence.entry_for(self.player, "player")
        )
        campaign_room = self.listen(self.campaign.ws_room_name)
        table_room = self.listen(self.table.players_group)
        npc, _kind = self.items["show_npc"]
        self.show(self.consumer(self.gm), "show_npc", npc)
        [event] = self.heard(campaign_room, messages_only=False)

        self.assertEqual(event["campaign_id"], self.campaign.pk)
        self.assertCountEqual(event["table_ids"], [self.table.pk, self.second_table.pk])
        self.assertEqual(self.heard(table_room)[0]["type"], "showcase")

        first_page = self.consumer(self.player)
        second_device_page = self.consumer(self.player)
        other_user_page = self.consumer(self.stranger)
        anonymous_page = self.consumer(None)
        first_page.plot_item_reveal(event)
        self.assertEqual(first_page.send.call_count, 1)

        presence.join(
            self.table, "first-device", presence.entry_for(self.player, "player")
        )
        presence.join(
            self.second_table,
            "second-device",
            presence.entry_for(self.player, "player"),
        )
        with self.assertNumQueries(0):
            for page in (
                first_page,
                second_device_page,
                other_user_page,
                anonymous_page,
            ):
                page.plot_item_reveal(event)
        self.assertEqual(first_page.send.call_count, 1)
        second_device_page.send.assert_not_called()
        other_user_page.send.assert_called_once()
        anonymous_page.send.assert_called_once()

        presence.leave(self.table, "first-device")
        second_device_page.plot_item_reveal(event)
        second_device_page.send.assert_not_called()
        presence.leave(self.second_table, "second-device")
        second_device_page.plot_item_reveal(event)
        self.assertEqual(second_device_page.send.call_count, 1)

        presence.join(
            self.table, "stale-device", presence.entry_for(self.player, "player")
        )
        entries = cache.get(presence._key(self.table.pk))
        entries["stale-device"]["seen"] = time.time() - presence.STALE_SECONDS - 1
        cache.set(presence._key(self.table.pk), entries)
        second_device_page.plot_item_reveal(event)
        self.assertEqual(second_device_page.send.call_count, 2)

    def test_new_table_joined_after_reveal_send_suppresses_overlay_at_delivery(self):
        from apps.table.models import Table

        npc, _kind = self.items["show_npc"]
        campaign_room = self.listen(self.campaign.ws_room_name)
        table_room = self.listen(self.table.players_group)
        self.show(self.consumer(self.gm), "show_npc", npc)
        [event] = self.heard(campaign_room, messages_only=False)
        self.assertEqual(self.heard(table_room)[0]["type"], "showcase")

        new_table = Table.objects.create(campaign=self.campaign, name="New table")
        self.assertNotIn(new_table.pk, event["table_ids"])
        presence.join(
            new_table, "later-device", presence.entry_for(self.player, "player")
        )
        player_page = self.consumer(self.player)
        anonymous_page = self.consumer(None)
        other_user_page = self.consumer(self.stranger)
        with self.assertNumQueries(0):
            player_page.plot_item_reveal(event)
            anonymous_page.plot_item_reveal(event)
            other_user_page.plot_item_reveal(event)
        player_page.send.assert_not_called()
        anonymous_page.send.assert_called_once()
        other_user_page.send.assert_called_once()
