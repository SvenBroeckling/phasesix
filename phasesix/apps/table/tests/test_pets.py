from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.conf import settings
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import translation

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeType
from apps.table import combat, operations
from apps.table.models import Combatant, Table, TableObject
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.sources import (
    get_source,
    resolve_source,
    token_defaults,
    token_sources,
)
from apps.table.tests.test_combat import fixed_roll
from apps.table.tests.test_permissions import allow
from apps.table.tests.test_sources import png_file
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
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

    def test_pet_image_falls_back_to_its_foe(self):
        # Only the pets of player characters are sources, after the characters.
        sources = token_sources(self.campaign)
        self.assertEqual(
            [s["kind"] for s in sources], ["character", "character", "pet", "npc"]
        )
        self.assertEqual(
            [s for s in sources if s["kind"] == "pet"],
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

        defaults = token_defaults("pet", self.pet)
        self.assertEqual(defaults["character_foe_id"], self.pet.id)
        self.assertIsNone(defaults["character_id"])
        self.assertIsNone(defaults["foe_id"])
        self.assertIsNone(defaults["url"])
        self.pet.name = ""
        self.assertEqual(token_defaults("pet", self.pet)["name"], "Wolf")

        self.wolf.image = png_file("wolf.png")
        self.wolf.save()

        url = token_defaults("pet", self.pet)["url"]

        self.assertTrue(url.startswith(settings.MEDIA_URL))
        self.pet.image = png_file("rex.png")
        self.pet.save()
        self.assertNotEqual(token_defaults("pet", self.pet)["url"], url)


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

    def test_a_new_maximum_reaches_the_token(self):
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

        pet.max_health = 9
        with (
            mock.patch("apps.table.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            pet.save(update_fields=["max_health"])

        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 2, "max": 9})

        # Deleting the pet keeps its token.
        CharacterFoe.objects.filter(pk=self.pet.pk).delete()
        self.token.refresh_from_db()
        self.assertIsNone(self.token.character_foe_id)

    def edit(self, token, health, table=None):
        """The GM's ``object.update`` of ``token``'s health; the group_send mock."""
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            operations.update_object(
                table or self.table, token.pk, {"data": {"health": health}}
            )
        return group_send

    def health(self):
        pet = CharacterFoe.objects.get(pk=self.pet.pk)
        token = TableObject.objects.get(pk=self.token.pk)
        return pet.health, token.data["health"]

    def test_a_hand_edit_of_a_pet_token_is_its_companions_health(self):
        from django.urls import reverse

        second_table = Table.objects.create(campaign=self.campaign, name="Camp")
        second = TableObject.objects.create(
            table=second_table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            data={"health": {"value": 5, "max": 7}},
        )

        # A max the client sends is not the pet's.
        group_send = self.edit(self.token, {"value": 1, "max": 99})

        self.assertEqual(self.health(), (1, {"value": 1, "max": 7}))
        second.refresh_from_db()
        self.assertEqual(second.data["health"], {"value": 1, "max": 7})
        # The edited token goes out once (GM and players), the other one
        # from the mirror.
        sent = [call.args[1]["object"]["id"] for call in group_send.call_args_list]
        self.assertEqual(sorted(sent), sorted([str(self.token.pk), str(second.pk)] * 2))
        # The character sheet's companion sidebar shows the same.
        self.client.force_login(self.player)
        sidebar = self.client.get(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": self.pet.pk, "sidebar_template": "foe"},
            )
        )
        self.assertEqual(sidebar.context["object"].health, 1)

        # Within 0 and the maximum; what is no whole number changes nothing,
        # and the token shows the companion's health again.
        for health, expected in (
            ({"value": 50, "max": 7}, 7),
            ({"value": -3, "max": 7}, 0),
            ({"value": "4", "max": 7}, 0),
            ({"value": True, "max": 7}, 0),
            ({"value": 2.5, "max": 7}, 0),
            ("full", 0),
        ):
            with self.subTest(health=health):
                self.edit(self.token, health)
                self.assertEqual(
                    self.health(), (expected, {"value": expected, "max": 7})
                )

    def test_an_edit_on_the_table_and_a_wound_from_the_sheet_both_count(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.urls import reverse

        from apps.armory.models import ProtectionType

        normal = ProtectionType.objects.create(name_de="Normal")
        self.wolf.foeprotection_set.create(protection_type=normal, value=2)
        CharacterFoe.objects.get(pk=self.pet.pk).spend_protection(normal)
        self.edit(self.token, {"value": 2, "max": 7})
        self.assertEqual(self.health()[0], 2)

        # The sheet's wound click counts from the table's 2, under the
        # companion's lock; the spent protection stays.
        self.client.force_login(self.player)
        with (
            mock.patch("apps.table.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
            CaptureQueriesContext(connection) as queries,
        ):
            response = self.client.post(
                reverse(
                    "characters:foe_modify_health",
                    kwargs={"pk": self.pet.pk, "mode": "wound"},
                )
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            any(
                "FOR UPDATE" in query["sql"]
                and 'FROM "characters_characterfoe"' in query["sql"]
                for query in queries
            )
        )
        pet = CharacterFoe.objects.get(pk=self.pet.pk)
        self.assertEqual((pet.health, pet.protection_used), (1, {str(normal.pk): 1}))
        self.assertEqual(self.health()[1], {"value": 1, "max": 7})

        # A spent point of protection does not rewrite the health.
        with (
            mock.patch("apps.table.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            CharacterFoe.objects.get(pk=self.pet.pk).spend_protection(normal)
        token = TableObject.objects.get(pk=self.token.pk)
        self.assertEqual(token.data["health"], {"value": 1, "max": 7})
        self.assertEqual(token.data["protection_used"], {str(normal.pk): 2})

    def test_the_old_game_master_may_not_change_a_pet_that_left(self):
        # The character left the campaign; its pet's token stays on the
        # table (the MCP's object write goes through update_object too).
        Character.objects.filter(pk=self.character.pk).update(campaign=None)
        with (
            translation.override("en"),
            self.assertRaisesMessage(
                ProtocolError, "This companion can't be used here any more."
            ),
        ):
            operations.update_object(
                self.table,
                self.token.pk,
                {"name": "Fido", "data": {"health": {"value": 1, "max": 7}}},
            )
        token = TableObject.objects.get(pk=self.token.pk)
        self.assertEqual(
            (token.name, token.data["health"]), ("", {"value": 5, "max": 7})
        )
        self.assertEqual(CharacterFoe.objects.get(pk=self.pet.pk).health, 5)

    def test_a_foe_tokens_health_stays_its_own(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        foe_token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            foe=self.wolf,
            data={"health": {"value": 5, "max": 5}},
        )
        with CaptureQueriesContext(connection) as queries:
            self.edit(foe_token, {"value": 1, "max": 5})
        foe_token.refresh_from_db()
        self.assertEqual(foe_token.data["health"], {"value": 1, "max": 5})
        self.assertFalse(
            any('FROM "characters_characterfoe"' in query["sql"] for query in queries)
        )
        self.assertEqual(CharacterFoe.objects.get(pk=self.pet.pk).health, 5)

    def test_a_new_pet_token_takes_its_companions_health(self):
        # A pasted copy or an undone delete sends the health it had.
        pet = CharacterFoe.objects.get(pk=self.pet.pk)
        pet.health = 3
        pet.save(update_fields=["health"])
        with (
            mock.patch("apps.table.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            token = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {
                    "x": 0,
                    "y": 0,
                    "character_foe_id": self.pet.pk,
                    "data": {"health": {"value": 7, "max": 7}},
                },
            )
        self.assertEqual(token.data["health"], {"value": 3, "max": 7})
        self.assertEqual(CharacterFoe.objects.get(pk=self.pet.pk).health, 3)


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

    async def test_who_may_change_a_pet_tokens_health_on_the_table(self):
        await database_sync_to_async(allow)(self.table, {"edit_all": True})
        token = await database_sync_to_async(TableObject.objects.create)(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            data={"health": {"value": 5, "max": 7}},
        )
        owner = await self.join(self.player)
        other = await self.join(self.other_player)

        def update(value):
            return {
                "type": "object.update",
                "id": str(token.pk),
                "patch": {"data": {"health": {"value": value, "max": 7}}},
            }

        # Even while players may edit everything, another player may not.
        await other.send_json_to(update(1))
        message = await receive_until(other, has_message("error"))
        self.assertEqual(
            [m["message"] for m in message if m["type"] == "error"],
            ["only its owner or the game master may change a companion's health"],
        )
        pet = await CharacterFoe.objects.aget(pk=self.pet.pk)
        self.assertEqual(pet.health, 5)

        # The owner may, and the companion follows.
        await owner.send_json_to(update(2))
        await receive_until(owner, has_message("object.upserted"))
        pet = await CharacterFoe.objects.aget(pk=self.pet.pk)
        self.assertEqual(pet.health, 2)

    async def test_the_old_game_master_is_refused_once_the_character_left(self):
        token = await database_sync_to_async(TableObject.objects.create)(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            data={"health": {"value": 5, "max": 7}},
        )
        await Character.objects.filter(pk=self.character.pk).aupdate(campaign=None)
        gm = await self.join(self.gm)

        await gm.send_json_to(
            {
                "type": "object.update",
                "id": str(token.pk),
                "patch": {"x": 40, "data": {"health": {"value": 1, "max": 7}}},
            }
        )
        messages = await receive_until(gm, has_message("error"))
        self.assertEqual(
            [m["message"] for m in messages if m["type"] == "error"],
            ["This companion can't be used here any more."],
        )
        token = await TableObject.objects.aget(pk=token.pk)
        self.assertEqual((token.x, token.data["health"]), (0, {"value": 5, "max": 7}))
        pet = await CharacterFoe.objects.aget(pk=self.pet.pk)
        self.assertEqual(pet.health, 5)

    async def test_a_copy_of_a_pet_token_shows_its_companions_health(self):
        token = await database_sync_to_async(TableObject.objects.create)(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            # Set by hand before edits were written through.
            data={"health": {"value": 1, "max": 7}},
        )
        gm = await self.join(self.gm)
        await gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(token.pk)],
                "x": 500,
                "y": 0,
                "request": "copy",
            }
        )
        messages = await receive_until(gm, has_message("object.duplicated"))
        [copy_id] = [m for m in messages if m["type"] == "object.duplicated"][0]["ids"]
        copied = await TableObject.objects.aget(pk=copy_id)
        self.assertEqual(copied.data["health"], {"value": 5, "max": 7})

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

    @mock.patch("apps.campaigns.consumers._send_to_channel")
    async def test_the_owner_rolls_the_pets_initiative_on_its_token(self, _):
        token = await database_sync_to_async(TableObject.objects.create)(
            table=self.table, kind=TableObject.KIND_TOKEN, character_foe=self.pet
        )
        player = await self.join(self.player)
        await player.send_json_to({"type": "combat.add", "token_ids": [str(token.pk)]})
        await receive_until(player, has_message("combat"))

        with fixed_roll(4, 2, 1) as roll:
            await player.send_json_to(
                {"type": "combat.roll", "token_ids": [str(token.pk)]}
            )
            messages = await receive_until(player, has_message("dice.rolled"))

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

    def test_the_gm_leaves_pets_to_their_players(self, _):
        with self.captureOnCommitCallbacks(execute=True):
            combat.add(self.table, [str(self.token.pk)], self.gm, True)

        self.assertTrue(combat.is_pc_token(self.token))
        self.assertEqual(
            combat.combatants_to_roll(self.table, {"who": "npcs"}, self.gm, True), []
        )

        # The pet's owner controls and acts for it; pets roll their foe's dexterity.
        self.assertTrue(self.token.is_controlled_by(self.player))
        self.assertFalse(self.token.is_controlled_by(self.other_player))
        self.assertTrue(combat.may_act_for(self.token, self.player, False))
        self.assertFalse(combat.may_act_for(self.token, self.other_player, False))
        self.assertEqual(combat.initiative_dice(self.token), 3)
        self.assertGreaterEqual(combat.tiebreak(self.token), 3 * combat.TIEBREAK_SPREAD)
