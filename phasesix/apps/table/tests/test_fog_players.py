"""Objects in unexplored fog of war never reach players, like hidden ones."""

import threading
from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import translation

from apps.table import cloning, combat, dice, fog, operations, plot_items, protocol
from apps.table.models import Combat, Combatant, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.test_fog import GRID
from apps.table.tests.test_operations import sent
from apps.table.tests.test_permissions import allow
from apps.table.tests.test_pets import create_pets
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    assert_fog_lock_first,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    receive_until,
)


def fog_world(test):
    """A 1000 px fog map at 0, 0 (50 px cells, 325 px reveal radius for a
    50 px token), the player's PC at (100, 100) with its surroundings explored,
    and a wolf at (800, 800) in the fog."""
    create_table_world(test)
    create_pets(test)
    test.map = TableObject.objects.create(
        table=test.table,
        kind=TableObject.KIND_MAP,
        layer=TableObject.LAYER_MAP,
        width=1000,
        height=1000,
        data={"grid": GRID, "fog": {"enabled": True}},
    )
    test.pc = token(test, 100, 100, character=test.character)
    test.wolf_token = token(test, 800, 800, foe=test.wolf)
    operations.reset_fog(test.table, test.map)


def token(test, x, y, **fields):
    """A 50 px token centred on x/y, saved without any fog bookkeeping."""
    return TableObject.objects.create(
        table=test.table,
        kind=TableObject.KIND_TOKEN,
        layer=TableObject.LAYER_TOKENS,
        x=x - 25,
        y=y - 25,
        width=50,
        height=50,
        **fields,
    )


def upserted_ids(group_send, group):
    return [
        message["object"]["id"]
        for message in sent(group_send, group)
        if message["type"] == "object.upserted"
    ]


def deleted_ids(group_send, group):
    return [
        message["id"]
        for message in sent(group_send, group)
        if message["type"] == "object.deleted"
    ]


@mock.patch("apps.table.protocol.group_send")
class FoggedObjectTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))
        self.players = self.table.players_group
        self.gm_group = self.table.gm_group

    def update(self, obj, **patch):
        with self.captureOnCommitCallbacks(execute=True):
            obj, _carried = operations.update_object(self.table, obj.pk, patch)
        return obj

    def move(self, obj, x, y):
        return self.update(obj, x=x - obj.width / 2, y=y - obj.height / 2)

    def note(self, x, y, **fields):
        obj = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_NOTE,
            x=x - 50,
            y=y - 50,
            width=100,
            height=100,
            **fields,
        )
        fog.refresh_fogged(self.table)
        obj.refresh_from_db()
        return obj

    def fogged(self, obj):
        obj.refresh_from_db()
        return obj.fogged

    def test_only_objects_in_unexplored_fog_are_fogged(self, group_send):
        self.assertTrue(self.fogged(self.wolf_token))
        self.assertTrue(self.wolf_token.hidden_from_players)
        self.assertIs(self.wolf_token.as_dict()["fogged"], True)
        self.assertFalse(self.fogged(self.pc))
        self.assertFalse(self.fogged(self.map))
        self.assertFalse(self.fogged(self.note(150, 150)))
        self.assertEqual(
            list(
                TableObject.objects.visible_to_players().filter(pk=self.wolf_token.pk)
            ),
            [],
        )

    def test_what_players_know_is_never_fogged(self, group_send):
        hidden_pc = token(self, 900, 100, character=self.character, hidden=True)
        pet = token(self, 900, 200, character_foe=self.pet)
        npc = token(self, 900, 300, character=self.npc_pet.character)
        npc_pet = token(self, 900, 400, character_foe=self.npc_pet)
        ruler = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_MEASURE, x=850, y=550
        )
        ruler.controlled_by.set([self.player])
        led_wolf = token(self, 900, 700, foe=self.wolf)
        led_wolf.controlled_by.set([self.other_player])
        gm_note = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_NOTE, x=850, y=650
        )
        other_map = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=850,
            y=850,
            width=100,
            height=100,
            z=-1,
        )
        fog.refresh_fogged(self.table)

        for known in (hidden_pc, other_map, pet, npc_pet, ruler, led_wolf):
            with self.subTest(known=known.kind):
                self.assertFalse(self.fogged(known))
        for unknown in (npc, gm_note, self.wolf_token):
            with self.subTest(unknown=unknown.kind):
                self.assertTrue(self.fogged(unknown))

    def test_controllers_take_an_object_out_of_the_fog_and_back(self, group_send):
        self.update(self.wolf_token, controlled_by=[self.player.pk])

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertEqual(
            upserted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

        group_send.reset_mock()
        self.update(self.wolf_token, controlled_by=[])

        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(
            deleted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

    def test_objects_players_made_stay_in_sight_in_the_fog(self, group_send):
        def mark(patch):
            patch["controlled_by"] = [self.player.pk]

        with self.captureOnCommitCallbacks(execute=True):
            mark_obj = operations.create_object(
                self.table,
                self.player,
                TableObject.KIND_MEASURE,
                {"x": 850, "y": 500},
                check=mark,
            )

        self.assertFalse(self.fogged(mark_obj))
        self.assertIn(str(mark_obj.pk), upserted_ids(group_send, self.players))

    def test_exploring_its_spot_sends_it_to_players(self, group_send):
        self.move(self.pc, 700, 700)

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        upsert = next(
            m["object"]
            for m in sent(group_send, self.players)
            if m["type"] == "object.upserted"
            and m["object"]["id"] == str(self.wolf_token.pk)
        )
        self.assertIs(upsert["fogged"], False)

    def test_a_hidden_object_coming_out_of_the_fog_stays_hidden(self, group_send):
        TableObject.objects.filter(pk=self.wolf_token.pk).update(hidden=True)
        self.move(self.pc, 700, 700)

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertNotIn(
            str(self.wolf_token.pk),
            upserted_ids(group_send, self.players)
            + deleted_ids(group_send, self.players),
        )
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.gm_group))

    def test_moving_into_unexplored_fog_deletes_it_for_players(self, group_send):
        clue = self.note(150, 150)
        self.move(clue, 900, 100)

        self.assertTrue(self.fogged(clue))
        self.assertEqual(deleted_ids(group_send, self.players), [str(clue.pk)])
        self.assertEqual(upserted_ids(group_send, self.players), [])
        gm_upsert = sent(group_send, self.gm_group)[0]["object"]
        self.assertIs(gm_upsert["fogged"], True)

    def test_moving_out_of_the_fog_sends_it_to_players(self, group_send):
        self.move(self.wolf_token, 150, 150)

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertEqual(
            upserted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

    def test_moving_within_the_fog_tells_players_nothing(self, group_send):
        self.move(self.wolf_token, 850, 800)

        self.assertEqual(sent(group_send, self.players), [])
        self.assertEqual(
            upserted_ids(group_send, self.gm_group), [str(self.wolf_token.pk)]
        )

    def test_switching_fog_off_and_on_sends_and_takes_back(self, group_send):
        self.update(self.map, data={"fog": {"enabled": False}})
        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))

        group_send.reset_mock()
        self.update(self.map, data={"fog": {"enabled": True}})
        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(
            deleted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

    def test_reset_puts_explored_objects_back_into_the_fog(self, group_send):
        self.move(self.pc, 700, 700)
        self.move(self.pc, 100, 100)
        self.assertFalse(self.fogged(self.wolf_token))
        group_send.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            operations.reset_fog(self.table, self.map)

        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(
            deleted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

    def test_objects_made_in_the_fog_are_fogged(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            clue = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_NOTE,
                {"x": 800, "y": 500, "data": {"text": "Secret"}},
            )
            # Picked items keep clear of every object, maps too: put it on one.
            with mock.patch(
                "apps.table.placement.place_free",
                side_effect=lambda _table, x, y, _width, _height: (x, y),
            ):
                handout = plot_items.create_note(
                    self.table, self.gm, "Map", "?", 800, 300
                )

        self.assertTrue(clue.fogged)
        self.assertTrue(self.fogged(clue))
        self.assertTrue(handout.fogged)
        self.assertNotIn(str(clue.pk), upserted_ids(group_send, self.players))
        self.assertIn(str(clue.pk), upserted_ids(group_send, self.gm_group))

    def test_a_pc_placed_in_the_fog_is_seen_and_reveals(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            hero = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {"character_id": self.character.pk, "x": 900, "y": 900},
            )

        self.assertFalse(self.fogged(hero))
        self.assertFalse(self.fogged(self.wolf_token))
        players = upserted_ids(group_send, self.players)
        self.assertIn(str(hero.pk), players)
        self.assertIn(str(self.wolf_token.pk), players)

    def test_a_new_fog_map_reveals_around_pcs_and_fogs_the_rest(self, group_send):
        hero = token(self, 2100, 2100, character=self.character)
        clue = self.note(2800, 2800)
        self.assertFalse(clue.fogged)

        with self.captureOnCommitCallbacks(execute=True):
            new_map = operations.create_file_object(
                self.table,
                self.gm,
                image_bytes(),
                "image/png",
                2500,
                2500,
                kind=TableObject.KIND_MAP,
                fields={
                    "width": 1000,
                    "height": 1000,
                    "data": {"grid": GRID, "fog": {"enabled": True}},
                },
            )

        self.assertTrue(fog.Mask.of(new_map).explored_at(new_map, 2100, 2100))
        self.assertFalse(self.fogged(hero))
        self.assertTrue(self.fogged(clue))
        self.assertEqual(deleted_ids(group_send, self.players), [str(clue.pk)])

    def test_deleting_the_fog_map_releases_what_lay_under_it(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            operations.delete_object(self.table, self.map)

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))

    def test_deleting_decides_from_the_state_under_the_lock(self, group_send):
        # Loaded before the GM put it on the map layer: deleting it still
        # releases what lies under it.
        stale = TableObject.objects.get(pk=self.map.pk)
        stale.layer, stale.x = TableObject.LAYER_OBJECTS, 5000

        with self.captureOnCommitCallbacks(execute=True):
            operations.delete_object(self.table, stale)

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))

    def test_moving_the_fog_map_away_releases_what_it_left(self, group_send):
        # Notes stay where they are when a map moves; tokens ride along.
        clue = self.note(900, 900)
        self.assertTrue(clue.fogged)

        self.update(self.map, x=5000)

        self.assertFalse(self.fogged(clue))
        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(upserted_ids(group_send, self.players).count(str(clue.pk)), 1)

    def test_a_map_raised_over_the_fog_map_releases_what_it_covers(self, group_send):
        clue = self.note(900, 900)
        cover = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=850,
            y=850,
            width=150,
            height=150,
            z=-5,
            data={"grid": GRID},
        )
        self.assertTrue(clue.fogged)

        self.update(cover, z=10)

        self.assertFalse(self.fogged(clue))
        self.assertIn(str(clue.pk), upserted_ids(group_send, self.players))

    def test_fogged_combatants_are_hidden_from_players(self, group_send):
        fight = Combat.objects.create(
            table=self.table, started=True, active=None, round=1
        )
        Combatant.objects.create(combat=fight, token=self.pc, initiative=5)
        wolf = Combatant.objects.create(
            combat=fight, token=self.wolf_token, initiative=9
        )
        fight.active = wolf
        fight.save()

        snapshot = combat.snapshot(combat.get_combat(self.table), False)
        self.assertEqual(
            [c["token_id"] for c in snapshot["combatants"]], [str(self.pc.pk)]
        )
        self.assertEqual(snapshot["active"], "hidden")
        gm = combat.snapshot(combat.get_combat(self.table), True)
        self.assertEqual(len(gm["combatants"]), 2)
        self.assertFalse(combat.may_act_for(self.wolf_token, self.player, False))

        self.move(self.pc, 700, 700)

        combats = [m for m in sent(group_send, self.players) if m["type"] == "combat"]
        self.assertEqual(len(combats[-1]["combat"]["combatants"]), 2)

    def test_dice_do_not_point_at_fogged_tokens(self, group_send):
        anchors = dice._hidden_anchors([self.table], "pk", self.wolf_token.pk)
        self.assertEqual(anchors, {self.table.pk})
        self.move(self.pc, 700, 700)
        self.assertEqual(
            dice._hidden_anchors([self.table], "pk", self.wolf_token.pk), set()
        )

    def test_a_cloned_table_fogs_what_lies_on_its_unexplored_maps(self, group_send):
        self.move(self.pc, 700, 700)
        self.assertFalse(self.fogged(self.wolf_token))

        clone = cloning.clone_table(self.table, plot=self.campaign.get_or_create_plot())

        wolf = clone.tableobject_set.get(foe=self.wolf)
        self.assertTrue(wolf.fogged)

    def test_a_reveal_follows_a_map_moved_before_it_took_the_lock(self, group_send):
        # The player's move committed with the map at 0, 0; the GM's move of
        # the map to x 2000 committed before the reveal locked it. The reveal
        # lands where the token now stands on the moved map.
        seen = TableObject.objects.get(pk=self.map.pk)
        TableObject.objects.filter(pk=self.map.pk).update(x=2000)
        moved = TableObject.objects.get(pk=self.pc.pk)
        moved.x, moved.y = 875, 475

        with (
            mock.patch("apps.table.protocol._battlemaps", return_value=[seen]),
            self.captureOnCommitCallbacks(execute=True),
        ):
            operations.reveal_for_token(moved, (600, 500))

        self.map.refresh_from_db()
        mask = fog.Mask.of(self.map)
        self.assertTrue(mask.explored_at(self.map, 2900, 500))
        self.assertTrue(mask.explored_at(self.map, 2600, 500))
        self.assertFalse(mask.explored_at(self.map, 2000 + 900 - 400, 900))


@mock.patch("apps.table.protocol.group_send")
class RemoveBattlemapTests(TestCase):
    """The GM makes a battlemap a plain image again (``operations.remove_battlemap``)."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))
        self.players = self.table.players_group
        # fog_world explored the map and fogged the wolf in the database.
        self.map.refresh_from_db()
        self.wolf_token.refresh_from_db()

    def remove(self, obj):
        with self.captureOnCommitCallbacks(execute=True):
            return operations.remove_battlemap(self.table, obj)

    def note(self, x, y, **fields):
        return TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_NOTE, x=x, y=y, **fields
        )

    def test_it_becomes_a_plain_image_without_grid_and_fog(self, group_send):
        self.map.data = {**self.map.data, "imageFrame": "gilded"}
        self.map.save()
        self.assertNotEqual(bytes(self.map.fog_explored), b"")

        self.remove(self.map)

        self.map.refresh_from_db()
        self.assertEqual(self.map.layer, TableObject.LAYER_OBJECTS)
        self.assertEqual(self.map.data, {"imageFrame": "gilded"})
        self.assertEqual(bytes(self.map.fog_explored), b"")
        self.assertFalse(self.map.fogged)
        # Nothing else lies on the objects layer, so its place in the stack stays.
        self.assertEqual(self.map.z, 0)
        upserted = [
            message["object"]
            for message in sent(group_send, self.players)
            if message["type"] == "object.upserted"
            and message["object"]["id"] == str(self.map.pk)
        ]
        self.assertEqual(upserted, [self.map.as_dict()])
        self.assertNotIn("fog", upserted[0])

    def test_what_its_fog_hid_comes_out(self, group_send):
        self.assertTrue(self.wolf_token.fogged)

        self.remove(self.map)

        self.wolf_token.refresh_from_db()
        self.assertFalse(self.wolf_token.fogged)
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        self.assertEqual(deleted_ids(group_send, self.players), [])

    def test_the_tokens_on_it_stay_and_are_no_longer_carried(self, group_send):
        boxes = {obj.pk: protocol._box(obj) for obj in (self.pc, self.wolf_token)}

        self.remove(self.map)
        with self.captureOnCommitCallbacks(execute=True):
            _obj, carried = operations.update_object(
                self.table, self.map.pk, {"x": 300}
            )

        self.assertEqual(carried, [])
        for token in (self.pc, self.wolf_token):
            token.refresh_from_db()
            self.assertEqual(protocol._box(token), boxes[token.pk])

    def test_it_goes_below_everything_on_the_objects_layer(self, group_send):
        self.note(2000, 0, z=3)
        self.note(2400, 0, z=-2)

        self.remove(self.map)

        self.map.refresh_from_db()
        self.assertEqual(self.map.z, -3)

    def test_an_image_left_in_another_maps_fog_is_fogged(self, group_send):
        cover = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_IMAGE,
            layer=TableObject.LAYER_MAP,
            x=850,
            y=850,
            width=150,
            height=150,
            z=5,
            data={"grid": GRID},
        )

        self.remove(cover)

        cover.refresh_from_db()
        self.assertTrue(cover.fogged)
        self.assertEqual(deleted_ids(group_send, self.players), [str(cover.pk)])
        self.assertNotIn(str(cover.pk), upserted_ids(group_send, self.players))

    def test_only_battlemaps_can_be_removed(self, group_send):
        image = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_IMAGE, x=2000
        )
        for obj, message in (
            (self.note(2000, 0), "only images can be battlemaps"),
            (self.pc, "only images can be battlemaps"),
            (image, "this image is no battlemap"),
        ):
            with self.subTest(kind=obj.kind):
                with self.assertRaisesMessage(protocol.ProtocolError, message):
                    self.remove(obj)
        group_send.assert_not_called()

    def test_using_it_again_starts_without_fog(self, group_send):
        self.remove(self.map)

        with self.captureOnCommitCallbacks(execute=True):
            obj, _carried = operations.update_object(
                self.table,
                self.map.pk,
                {"layer": TableObject.LAYER_MAP, "data": {"grid": GRID}},
            )

        self.assertNotIn("fog", obj.data)
        self.assertEqual(bytes(obj.fog_explored), b"")
        self.assertIsNone(obj.as_dict()["fog"])
        self.wolf_token.refresh_from_db()
        self.assertFalse(self.wolf_token.fogged)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
@disconnect_sockets
class FoggedSocketTests(TransactionTestCase):
    def setUp(self):
        fog_world(self)
        self.pet_token = token(self, 800, 200, character_foe=self.pet)
        fog.refresh_fogged(self.table)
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
        return socket, {obj["id"]: obj for obj in state["objects"]}

    async def test_players_neither_get_nor_change_fogged_objects(self):
        gm, gm_objects = await self.join(self.gm)
        player, player_objects = await self.join(self.player)
        wolf, pet = str(self.wolf_token.pk), str(self.pet_token.pk)

        self.assertNotIn(wolf, player_objects)
        # Their pet in the fog stays in sight: players know it.
        self.assertIn(pet, player_objects)
        self.assertIn(str(self.pc.pk), player_objects)
        self.assertIs(gm_objects[wolf]["fogged"], True)

        await gm.send_json_to(
            {"type": "object.preview", "id": wolf, "patch": {"x": 790}}
        )
        await gm.send_json_to(
            {"type": "object.update", "id": wolf, "patch": {"x": 780}}
        )
        upserts = await receive_until(
            gm, lambda received: any(m["type"] == "object.upserted" for m in received)
        )
        self.assertEqual(upserts[0]["object"]["id"], wolf)
        self.assertTrue(await player.receive_nothing())

        # Even while players may edit everything, a fogged object is unknown.
        await database_sync_to_async(allow)(self.table, {"edit_all": True})
        await player.send_json_to(
            {"type": "object.update", "id": wolf, "patch": {"x": 100}}
        )
        self.assertEqual(
            await player.receive_json_from(),
            {"type": "error", "message": "unknown object", "id": wolf},
        )

    async def test_duplicating_takes_the_fog_lock(self):
        gm, _objects = await self.join(self.gm)
        with mock.patch("apps.table.fog.lock", wraps=fog.lock) as lock:
            await gm.send_json_to(
                {
                    "type": "object.duplicate",
                    "ids": [str(self.wolf_token.pk)],
                    "x": 900,
                    "y": 900,
                    "request": "copy",
                }
            )
            await receive_until(
                gm,
                lambda received: any(
                    m["type"] == "object.duplicated" for m in received
                ),
            )
        self.assertTrue(lock.called)
        self.assertEqual(lock.call_args_list[0].args[0].pk, self.table.pk)

    async def test_duplicated_maps_reveal_and_duplicates_in_fog_are_fogged(self):
        def place():
            hero = token(self, 3000, 500, character=self.character)
            clue = TableObject.objects.create(
                table=self.table, kind=TableObject.KIND_NOTE, x=3350, y=450
            )
            return str(hero.pk), str(clue.pk)

        hero, clue = await database_sync_to_async(place)()
        gm, _objects = await self.join(self.gm)
        player, player_objects = await self.join(self.player)
        self.assertIn(clue, player_objects)

        await gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.map.pk), str(self.wolf_token.pk)],
                "x": 3000,
                "y": 500,
                "request": "copy",
            }
        )
        messages = await receive_until(
            gm, lambda received: any(m["type"] == "object.duplicated" for m in received)
        )
        copies = next(m["ids"] for m in messages if m["type"] == "object.duplicated")
        upserts = {
            m["object"]["id"]: m["object"]
            for m in messages
            if m["type"] == "object.upserted"
        }
        self.assertIsNotNone(upserts[copies[0]]["fog"])
        self.assertIs(upserts[copies[1]]["fogged"], True)
        self.assertIs(upserts[clue]["fogged"], True)

        def until(received):
            return any(m["type"] == "object.deleted" for m in received) and any(
                m["type"] == "object.upserted" and m["object"]["id"] == copies[0]
                for m in received
            )

        player_messages = await receive_until(player, until)
        self.assertEqual(
            [m["id"] for m in player_messages if m["type"] == "object.deleted"], [clue]
        )
        received = {
            m["object"]["id"] for m in player_messages if m["type"] == "object.upserted"
        }
        self.assertIn(copies[0], received)
        self.assertNotIn(copies[1], received)
        # The PC token under the copy stays in sight.
        self.assertNotIn(hero, [m.get("id") for m in player_messages])


class FoggedTransactionTests(TestCase):
    """``settle_new_objects`` works inside a caller's transaction."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    @mock.patch("apps.table.protocol.group_send")
    def test_settling_inside_a_transaction(self, group_send):
        with self.captureOnCommitCallbacks(execute=True), transaction.atomic():
            clue = TableObject.objects.create(
                table=self.table, kind=TableObject.KIND_NOTE, x=750, y=750
            )
            operations.settle_new_objects(self.table, [clue])
        self.assertTrue(clue.fogged)
        clue.refresh_from_db()
        self.assertTrue(clue.fogged)


@mock.patch("apps.table.protocol.group_send")
class FogLockTests(TestCase):
    """Every transaction that changes or works out ``fogged`` takes the
    table's fog lock before it locks or writes a row."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def assert_locks_first(self, action):
        with (
            CaptureQueriesContext(connection) as queries,
            self.captureOnCommitCallbacks(execute=True),
        ):
            action()
        assert_fog_lock_first(self, queries)

    def test_updates(self, group_send):
        for obj, patch in (
            (self.wolf_token, {"x": 500}),
            (self.map, {"data": {"fog": {"enabled": False}}}),
            (self.map, {"x": 10}),
        ):
            with self.subTest(patch=patch):
                self.assert_locks_first(
                    lambda obj=obj, patch=patch: operations.update_object(
                        self.table, obj.pk, patch
                    )
                )

    def test_creations(self, group_send):
        for action in (
            lambda: operations.create_object(
                self.table, self.gm, TableObject.KIND_NOTE, {"x": 800, "y": 500}
            ),
            lambda: operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 800, 800
            ),
            lambda: plot_items.create_note(self.table, self.gm, "Clue", "?", 0, 0),
        ):
            with self.subTest(action=action):
                self.assert_locks_first(
                    lambda action=action: transaction.atomic()(action)()
                )

    def test_reset_reveal_and_deleting_a_map(self, group_send):
        moved = TableObject.objects.select_related("table", "character").get(
            pk=self.pc.pk
        )
        moved.x = 600
        for action in (
            lambda: operations.reset_fog(self.table, self.map),
            lambda: operations.reveal_for_token(moved, (100, 100)),
            lambda: operations.delete_object(self.table, self.map),
        ):
            with self.subTest(action=action):
                self.assert_locks_first(action)

    def test_removing_a_battlemap(self, group_send):
        self.assert_locks_first(
            lambda: operations.remove_battlemap(self.table, self.map)
        )

    def test_deleting_locks_no_object_row(self, group_send):
        """delete_object reads the object again without a row lock, so it keeps
        combat.add's order: the combat first, then the token (its key share)."""
        Combat.objects.create(table=self.table)
        with (
            CaptureQueriesContext(connection) as queries,
            self.captureOnCommitCallbacks(execute=True),
        ):
            operations.delete_object(self.table, self.wolf_token)
        locks = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
        self.assertTrue(any('FROM "table_combat"' in sql for sql in locks))
        self.assertFalse(any('FROM "table_tableobject"' in sql for sql in locks))


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class FogLockRaceTests(TransactionTestCase):
    def setUp(self):
        fog_world(self)

    def test_a_move_waits_while_another_fog_change_runs(self):
        """A foe moved while a map change holds the fog lock waits for it, so it
        works its ``fogged`` out from the map's new state."""
        locked, release, moved = threading.Event(), threading.Event(), threading.Event()

        def map_change():
            try:
                with transaction.atomic():
                    fog.lock(self.table)
                    locked.set()
                    release.wait(10)
                    TableObject.objects.filter(pk=self.map.pk).update(fog_explored=b"")
            finally:
                connection.close()

        def move():
            try:
                operations.update_object(
                    self.table, self.wolf_token.pk, {"x": 75, "y": 75}
                )
                moved.set()
            finally:
                connection.close()

        holder = threading.Thread(target=map_change)
        holder.start()
        self.assertTrue(locked.wait(10))
        mover = threading.Thread(target=move)
        mover.start()
        self.assertFalse(moved.wait(0.5))
        release.set()
        self.assertTrue(moved.wait(10))
        holder.join(10)
        mover.join(10)
        # The move saw the cleared mask: the foe stands in unexplored fog.
        self.wolf_token.refresh_from_db()
        self.assertEqual((self.wolf_token.x, self.wolf_token.fogged), (75, True))
