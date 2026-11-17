"""The GM's atomic, grid-free placement of existing PC and pet tokens."""

import math
from types import SimpleNamespace
from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeType
from apps.table import operations, protocol
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
    has_message,
    receive_until,
)


def radius(obj):
    return math.hypot(obj.width, obj.height) / 2


def centre(obj, position):
    return position["x"] + obj.width / 2, position["y"] + obj.height / 2


class GatherLayoutTests(SimpleTestCase):
    def test_sizes_and_multiple_rings_never_overlap_and_centre_on_point(self):
        tokens = [
            SimpleNamespace(
                pk=i, x=0, y=0, width=32 + i % 4 * 20, height=40 + i % 3 * 15
            )
            for i in range(40)
        ]
        point = {"x": 2000, "y": -1500}
        positions = protocol.gather_token_positions(tokens, point)
        self.assertEqual(len(positions), len(tokens))
        for index, first in enumerate(tokens):
            a = centre(first, positions[first.pk])
            for second in tokens[index + 1 :]:
                b = centre(second, positions[second.pk])
                self.assertGreaterEqual(
                    math.dist(a, b) + 1e-7, radius(first) + radius(second) + 24
                )
        left = min(positions[token.pk]["x"] for token in tokens)
        right = max(positions[token.pk]["x"] + token.width for token in tokens)
        top = min(positions[token.pk]["y"] for token in tokens)
        bottom = max(positions[token.pk]["y"] + token.height for token in tokens)
        self.assertAlmostEqual((left + right) / 2, point["x"], delta=40)
        self.assertAlmostEqual((top + bottom) / 2, point["y"], delta=40)
        distances = [
            math.dist(centre(token, positions[token.pk]), (point["x"], point["y"]))
            for token in tokens
        ]
        self.assertGreater(max(distances), min(distances) * 2)

    def test_locked_token_at_target_remains_an_obstacle(self):
        tokens = [
            SimpleNamespace(pk=i, x=0, y=0, width=55, height=90) for i in range(3)
        ]
        locked = SimpleNamespace(pk=10, x=-80, y=-80, width=160, height=160)
        positions = protocol.gather_token_positions(tokens, {"x": 0, "y": 0}, [locked])
        for token in tokens:
            self.assertGreaterEqual(
                math.dist(centre(token, positions[token.pk]), (0, 0)),
                radius(token) + radius(locked) + 24,
            )

    def test_world_edge_keeps_whole_tokens_inside_bounds(self):
        tokens = [SimpleNamespace(pk=i, width=100, height=80) for i in range(8)]
        limit = protocol.MAX_COORDINATE
        positions = protocol.gather_token_positions(tokens, {"x": limit, "y": -limit})
        for token in tokens:
            self.assertGreaterEqual(positions[token.pk]["x"], -limit)
            self.assertGreaterEqual(positions[token.pk]["y"], -limit)
            self.assertLessEqual(positions[token.pk]["x"] + token.width, limit)
            self.assertLessEqual(positions[token.pk]["y"] + token.height, limit)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class GatherSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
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
        self.assertEqual((await socket.receive_json_from())["type"], "state")
        return socket

    @database_sync_to_async
    def make_tokens(self):
        foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast")
        )
        pet = CharacterFoe.objects.create(
            character=self.character, foe=foe, name="Hound"
        )
        npc = Character.objects.create(
            name="NPC",
            created_by=self.gm,
            plot=self.campaign.get_or_create_plot(),
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )
        other = Character.objects.get(created_by=self.other_player)
        foreign_table = Table.objects.create(campaign=self.campaign, name="Other table")
        return {
            "pc": TableObject.objects.create(
                table=self.table,
                kind="token",
                character=self.character,
                width=60,
                height=80,
            ),
            "other_pc": TableObject.objects.create(
                table=self.table, kind="token", character=other, width=140, height=60
            ),
            "pet": TableObject.objects.create(
                table=self.table, kind="token", character_foe=pet, width=50, height=50
            ),
            "hidden": TableObject.objects.create(
                table=self.table,
                kind="token",
                character=self.character,
                hidden=True,
                width=70,
                height=40,
            ),
            "locked": TableObject.objects.create(
                table=self.table,
                kind="token",
                character=self.character,
                locked=True,
                x=950,
                y=450,
                width=100,
                height=100,
            ),
            "foe": TableObject.objects.create(
                table=self.table, kind="token", foe=foe, x=20, y=30
            ),
            "npc": TableObject.objects.create(
                table=self.table, kind="token", character=npc, x=40, y=50
            ),
            "other_table": TableObject.objects.create(
                table=foreign_table, kind="token", character=self.character, x=60, y=70
            ),
        }

    @database_sync_to_async
    def positions(self, objects):
        return {
            key: TableObject.objects.filter(pk=obj.pk)
            .values("x", "y", "hidden", "character_id", "character_foe_id")
            .get()
            for key, obj in objects.items()
        }

    async def test_gm_gathers_only_existing_pc_and_pet_tokens_atomically(self):
        objects = await self.make_tokens()
        before = await self.positions(objects)
        player = await self.join(self.player)
        gm = await self.join(self.gm)
        await gm.send_json_to({"type": "tokens.gather", "x": 1000, "y": 500})
        messages = await receive_until(gm, has_message("tokens.gathered"))
        reply = next(
            message for message in messages if message["type"] == "tokens.gathered"
        )
        self.assertEqual(reply, {"type": "tokens.gathered", "moved": 4, "locked": 1})
        upserts = {
            message["object"]["id"]
            for message in messages
            if message["type"] == "object.upserted"
        }
        self.assertEqual(
            upserts,
            {str(objects[key].pk) for key in ("pc", "other_pc", "pet", "hidden")},
        )
        # The GM moved them, not the players who control them: their trail is the GM's.
        self.assertEqual(
            {
                message.get("by")
                for message in messages
                if message["type"] == "object.upserted"
            },
            {self.gm.pk},
        )
        after = await self.positions(objects)
        for key in ("locked", "foe", "npc", "other_table"):
            self.assertEqual(after[key], before[key])
        for key in ("pc", "other_pc", "pet", "hidden"):
            self.assertNotEqual(
                (after[key]["x"], after[key]["y"]), (before[key]["x"], before[key]["y"])
            )
            self.assertEqual(
                {
                    field: after[key][field]
                    for field in ("hidden", "character_id", "character_foe_id")
                },
                {
                    field: before[key][field]
                    for field in ("hidden", "character_id", "character_foe_id")
                },
            )
        moving_keys = ("pc", "other_pc", "pet", "hidden")
        for index, first_key in enumerate(moving_keys):
            first = objects[first_key]
            a = centre(first, after[first_key])
            for key in (*moving_keys[index + 1 :], "locked"):
                second = objects[key]
                self.assertGreaterEqual(
                    math.dist(a, centre(second, after[key])) + 1e-7,
                    radius(first) + radius(second) + 24,
                )
        player_messages = await receive_until(player, has_message("object.upserted", 3))
        self.assertEqual(
            {
                (message["object"]["id"], message.get("by"))
                for message in player_messages
                if message["type"] == "object.upserted"
            },
            {(str(objects[key].pk), self.gm.pk) for key in ("pc", "other_pc", "pet")},
        )

    async def test_on_a_battlemap_the_tokens_take_its_grid_and_cells(self):
        objects = await self.make_tokens()

        def make_map():
            return TableObject.objects.create(
                table=self.table,
                kind="image",
                layer="map",
                # Clear of the tokens, which all start off any map.
                x=500,
                y=0,
                width=2000,
                height=1000,
                data={"grid": {"enabled": True, "size": 50}},
            )

        await database_sync_to_async(make_map)()
        gm = await self.join(self.gm)
        await gm.send_json_to({"type": "tokens.gather", "x": 1500, "y": 500})
        await receive_until(gm, has_message("tokens.gathered"))

        def boxes():
            return {
                key: TableObject.objects.filter(pk=objects[key].pk)
                .values("x", "y", "width", "height")
                .get()
                for key in ("pc", "other_pc", "pet", "hidden")
            }

        for key, box in (await database_sync_to_async(boxes)()).items():
            with self.subTest(token=key):
                # From no grid each becomes one cell wide, keeping its aspect,
                # with its edges on the map's grid lines like a dropped token.
                self.assertEqual(box["width"], 50)
                self.assertEqual(box["x"] % 50, 0)
                self.assertTrue(500 <= box["x"] and box["x"] + box["width"] <= 2500)

    async def test_players_are_denied_and_invalid_points_do_not_move_tokens(self):
        objects = await self.make_tokens()
        before = await self.positions(objects)
        player = await self.join(self.player)
        await player.send_json_to({"type": "tokens.gather", "x": 1000, "y": 500})
        self.assertEqual((await player.receive_json_from())["type"], "error")
        gm = await self.join(self.gm)
        await gm.send_json_to({"type": "tokens.gather", "x": "bad", "y": 500})
        self.assertEqual((await gm.receive_json_from())["type"], "error")
        self.assertEqual(await self.positions(objects), before)

    async def test_failure_during_second_move_rolls_back_first_move(self):
        objects = await self.make_tokens()
        before = await self.positions(objects)
        gm = await self.join(self.gm)
        original = operations.update_object
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("simulated failure")
            return original(*args, **kwargs)

        with (
            patch(
                "apps.table.consumers.operations.update_object", side_effect=fail_second
            ),
            patch("apps.table.consumers.logger.exception"),
        ):
            await gm.send_json_to({"type": "tokens.gather", "x": 1000, "y": 500})
            self.assertEqual((await gm.receive_json_from())["type"], "error")
        self.assertEqual(await self.positions(objects), before)
        self.assertTrue(await gm.receive_nothing())
