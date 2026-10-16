from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.test import TestCase, TransactionTestCase, override_settings

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeType
from apps.table import combat
from apps.table.models import Combatant, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.sources import (
    get_source,
    resolve_source,
    token_defaults,
    token_sources,
)
from apps.table.tests.test_combat import fixed_roll
from apps.table.tests.test_sources import png_file
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
)


def create_pets(test):
    """A pet of the player's character, one of an NPC and one of a stranger's PC."""
    test.wolf = Foe.objects.create(
        name_en="Wolf",
        name_de="Wolf",
        dexterity=3,
        type=FoeType.objects.create(name_en="Beasts"),
    )
    test.pet = CharacterFoe.objects.create(
        character=test.character, foe=test.wolf, name="Rex", health=5, max_health=7
    )
    npc = Character.objects.create(
        name="Innkeeper",
        created_by=test.gm,
        plot=test.campaign.get_or_create_plot(),
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )
    test.npc_pet = CharacterFoe.objects.create(character=npc, foe=test.wolf)
    other_campaign = Campaign.objects.create(
        name="Other campaign",
        created_by=test.stranger,
        world_extension=test.campaign.world_extension,
        epoch_extension=test.campaign.epoch_extension,
        currency_map=test.campaign.currency_map,
    )
    stranger_character = Character.objects.create(
        name="Stranger",
        created_by=test.stranger,
        campaign=other_campaign,
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )
    test.foreign_pet = CharacterFoe.objects.create(
        character=stranger_character, foe=test.wolf
    )


class PetSourceTests(TestCase):
    """Pets of the campaign's player characters as token sources."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        create_pets(cls)

    def test_token_sources_list_the_pets_of_player_characters(self):
        pets = [s for s in token_sources(self.campaign) if s["kind"] == "pet"]

        self.assertEqual(
            pets,
            [
                {
                    "kind": "pet",
                    "id": self.pet.id,
                    "name": "Rex",
                    "image_url": None,
                    "owner_user_id": self.player.id,
                    "health": {"value": 5, "max": 7},
                }
            ],
        )

    def test_pets_follow_the_player_characters(self):
        kinds = [s["kind"] for s in token_sources(self.campaign)]

        self.assertEqual(kinds, ["character", "character", "pet", "npc"])

    def test_unnamed_pet_is_called_after_its_foe(self):
        self.pet.name = ""
        self.pet.save()

        self.assertEqual(token_defaults("pet", self.pet)["name"], "Wolf")

    def test_resolve_source_finds_only_pets_of_the_campaign(self):
        self.assertEqual(
            resolve_source(self.campaign, character_foe_id=self.pet.id),
            ("pet", self.pet),
        )
        self.assertEqual(get_source(self.campaign, "pet", self.pet.id), self.pet)
        for kwargs in (
            {"character_foe_id": self.npc_pet.id},
            {"character_foe_id": self.foreign_pet.id},
            {"character_foe_id": "abc"},
            {"character_foe_id": self.pet.id, "character_id": self.character.id},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(LookupError):
                resolve_source(self.campaign, **kwargs)

    def test_token_defaults_for_pet(self):
        defaults = token_defaults("pet", self.pet)

        self.assertEqual(defaults["name"], "Rex")
        self.assertEqual(defaults["controlled_by"], [self.player.id])
        self.assertEqual(defaults["character_foe_id"], self.pet.id)
        self.assertIsNone(defaults["character_id"])
        self.assertIsNone(defaults["foe_id"])
        self.assertEqual(defaults["data"]["health"], {"value": 5, "max": 7})
        self.assertIsNone(defaults["url"])

    def test_pet_image_falls_back_to_its_foe(self):
        self.wolf.image = png_file("wolf.png")
        self.wolf.save()

        url = token_defaults("pet", self.pet)["url"]

        self.assertTrue(url.startswith(settings.MEDIA_URL))
        self.pet.image = png_file("rex.png")
        self.pet.save()
        self.assertNotEqual(token_defaults("pet", self.pet)["url"], url)

    def test_pet_token_is_controlled_by_the_owner_of_the_character(self):
        token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, character_foe=self.pet
        )

        self.assertTrue(token.is_controlled_by(self.player))
        self.assertFalse(token.is_controlled_by(self.other_player))
        data = token.as_dict()
        self.assertEqual(data["character_foe_id"], self.pet.id)
        self.assertEqual(data["owner_character_id"], self.character.id)

    def test_other_objects_have_no_pet_owner(self):
        token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, character=self.character
        )

        self.assertIsNone(token.as_dict()["character_foe_id"])
        self.assertIsNone(token.as_dict()["owner_character_id"])

    def test_deleting_the_pet_keeps_the_token(self):
        token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, character_foe=self.pet
        )
        CharacterFoe.objects.filter(pk=self.pet.pk).delete()

        token.refresh_from_db()
        self.assertIsNone(token.character_foe_id)


class PetHealthSyncTests(TestCase):
    def setUp(self):
        create_table_world(self)
        create_pets(self)
        self.token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            data={"health": {"value": 5, "max": 7}},
        )

    def test_pet_health_updates_and_broadcasts_its_token(self):
        pet = CharacterFoe.objects.get(pk=self.pet.pk)
        pet.health = 2
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            pet.save()

        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 2, "max": 7})
        self.assertEqual(
            [call.args[1]["object"]["id"] for call in group_send.call_args_list],
            [str(self.token.pk)] * 2,
        )

    def test_a_new_maximum_reaches_the_token(self):
        pet = CharacterFoe.objects.get(pk=self.pet.pk)
        pet.max_health = 9
        with (
            mock.patch("apps.table.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            pet.save(update_fields=["max_health"])

        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 5, "max": 9})


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PetTokenConsumerTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        create_pets(self)
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"accept-language", b"en"), (b"origin", b"http://testserver")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        self.assertEqual((await socket.receive_json_from())["type"], "state")
        return socket

    async def create(self, socket, **fields):
        await socket.send_json_to({"type": "object.create", "kind": "token", **fields})
        return await socket.receive_json_from()

    async def test_gm_places_a_pet_token(self):
        gm = await self.join(self.gm)

        message = await self.create(gm, x=100, y=100, character_foe_id=self.pet.pk)

        token = message["object"]
        self.assertEqual(token["name"], "Rex")
        self.assertEqual(token["character_foe_id"], self.pet.pk)
        self.assertEqual(token["owner_character_id"], self.character.pk)
        self.assertEqual(token["controlled_by"], [self.player.pk])
        self.assertEqual(token["data"]["health"], {"value": 5, "max": 7})

    async def test_pets_outside_the_campaign_are_refused(self):
        gm = await self.join(self.gm)
        for pet in (self.foreign_pet, self.npc_pet):
            with self.subTest(pet=pet.pk):
                message = await self.create(gm, character_foe_id=pet.pk)
                self.assertEqual(message["type"], "error")
        count = database_sync_to_async(TableObject.objects.filter(kind="token").count)
        self.assertEqual(await count(), 0)

    async def test_owner_moves_the_pet_token(self):
        token = await database_sync_to_async(TableObject.objects.create)(
            table=self.table, kind=TableObject.KIND_TOKEN, character_foe=self.pet
        )
        player = await self.join(self.player)

        await player.send_json_to(
            {"type": "object.update", "id": str(token.pk), "patch": {"x": 42}}
        )

        message = await player.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["x"], 42)

    async def drain(self, socket):
        messages = []
        while not await socket.receive_nothing(timeout=0.2):
            messages.append(await socket.receive_json_from())
        return messages

    @mock.patch("apps.campaigns.consumers._send_to_channel")
    async def test_the_owner_rolls_the_pets_initiative_on_its_token(self, _):
        token = await database_sync_to_async(TableObject.objects.create)(
            table=self.table, kind=TableObject.KIND_TOKEN, character_foe=self.pet
        )
        player = await self.join(self.player)
        await player.send_json_to({"type": "combat.add", "token_ids": [str(token.pk)]})
        await self.drain(player)

        with fixed_roll(4, 2, 1) as roll:
            await player.send_json_to(
                {"type": "combat.roll", "token_ids": [str(token.pk)]}
            )
            messages = await self.drain(player)

        roll.assert_called_once_with("3d6")
        [rolled] = [m for m in messages if m["type"] == "dice.rolled"]
        self.assertEqual(rolled["token_id"], str(token.pk))
        self.assertEqual(rolled["character_foe_id"], self.pet.pk)
        self.assertEqual(rolled["character_id"], self.character.pk)
        self.assertEqual(rolled["header"], "Rex: Initiative")
        combatant = await Combatant.objects.aget(token=token)
        self.assertEqual(combatant.initiative, 7)
        # The pet's roll is not the owner's initiative.
        character = await Character.objects.aget(pk=self.character.pk)
        self.assertEqual(character.latest_initiative, 0)


@mock.patch("apps.table.protocol.group_send")
class PetCombatTests(TestCase):
    def setUp(self):
        create_table_world(self)
        create_pets(self)
        self.token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, character_foe=self.pet
        )

    def test_pets_roll_their_foes_dexterity(self, _):
        self.assertEqual(combat.initiative_dice(self.token), 3)
        self.assertGreaterEqual(combat.tiebreak(self.token), 3 * combat.TIEBREAK_SPREAD)

    def test_the_gm_leaves_pets_to_their_players(self, _):
        with self.captureOnCommitCallbacks(execute=True):
            combat.add(self.table, [str(self.token.pk)], self.gm, True)

        self.assertTrue(combat.is_pc_token(self.token))
        self.assertEqual(
            combat.combatants_to_roll(self.table, {"who": "npcs"}, self.gm, True), []
        )

    def test_the_owner_may_act_for_the_pet(self, _):
        self.assertTrue(combat.may_act_for(self.token, self.player, False))
        self.assertFalse(combat.may_act_for(self.token, self.other_player, False))
