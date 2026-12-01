"""Copying table objects (``object.duplicate``): files, links, offsets, permissions."""

import uuid

from django.core.files.base import ContentFile
from django.test import TestCase

from apps.table import protocol
from apps.table.models import Combat, Combatant, Table, TableObject
from apps.table.tests.sockets import TableSocketTestMixin, receive_until
from apps.table.tests.utils import create_table_world, has_message, image_bytes


def replied(messages):
    """A duplicate request is answered: copied, or refused."""
    return any(m["type"] in ("object.duplicated", "error") for m in messages)


NODES = [
    {"x": 0, "y": 50, "in": None, "out": [40, -50], "type": "smooth"},
    {"x": 200, "y": 50, "in": [-40, 50], "out": None, "type": "corner"},
]


class DuplicateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def duplicate(self, socket, objects, x=0.0, y=0.0, request="r1"):
        socket.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(obj.pk) for obj in objects],
                "x": x,
                "y": y,
                "request": request,
            }
        )
        return receive_until(socket, replied)

    def make(self, **fields):
        defaults = {"table": self.table, "kind": "note", "layer": "objects"}
        return TableObject.objects.create(**{**defaults, **fields})

    def make_image(self, **fields):
        obj = TableObject(table=self.table, kind="image", **fields)
        obj.file.save("picture.png", ContentFile(image_bytes()), save=False)
        obj.save()
        return obj

    def make_measure(self, controller, **fields):
        obj = self.make(
            kind="measure",
            width=320,
            height=8,
            data=protocol.measure_data({}, {"shape": "circle"}),
            **fields,
        )
        obj.controlled_by.set([controller])
        return obj

    def reply(self, messages):
        replies = [m for m in messages if m["type"] == "object.duplicated"]
        self.assertEqual(len(replies), 1, messages)
        return replies[0]

    def copies(self, reply):
        return {
            obj.pk: obj
            for obj in TableObject.objects.filter(pk__in=reply["ids"]).prefetch_related(
                "controlled_by"
            )
        }

    def test_gm_copies_an_image_with_its_own_file(self):
        image = self.make_image(
            name="Ruin", x=0, y=0, width=200, height=100, rotation=30, locked=True
        )
        gm = self.join(self.gm)
        messages = self.duplicate(gm, [image], x=500, y=500)

        reply = self.reply(messages)
        self.assertEqual(reply["request"], "r1")
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertNotEqual(copy.file.name, image.file.name)
        self.assertTrue(copy.file.name.startswith(f"table/{self.table.pk}/"))
        self.assertEqual(copy.file.storage.open(copy.file.name).read(), image_bytes())
        self.assertEqual(
            (copy.kind, copy.name, copy.x, copy.y, copy.width, copy.height),
            ("image", "Ruin", 400.0, 450.0, 200.0, 100.0),
        )
        self.assertEqual((copy.rotation, copy.locked), (30.0, True))
        self.assertEqual(copy.created_by_id, self.gm.pk)
        upserted = [m for m in messages if m["type"] == "object.upserted"]
        self.assertEqual([m["object"]["id"] for m in upserted], reply["ids"])
        self.assertLess(messages.index(upserted[-1]), messages.index(reply))

        gm.send_json_to({"type": "object.delete", "id": str(copy.pk)})
        receive_until(gm, has_message("object.deleted"))
        self.assertTrue(image.file.storage.exists(image.file.name))
        self.assertFalse(copy.file.storage.exists(copy.file.name))

        # A path keeps its data.
        data = protocol.path_data({}, {"nodes": NODES, "style": "dashed"})
        path = self.make(kind="path", width=200, height=100, data=data)
        reply = self.reply(self.duplicate(gm, [path], x=100, y=50))
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertEqual(copy.data, data)
        self.assertEqual((copy.x, copy.y), (0.0, 0.0))

    def test_a_token_keeps_its_links_and_health_but_not_combat(self):
        def setup():
            token = self.make(
                kind="token",
                layer="tokens",
                character=self.character,
                data={"health": 3},
            )
            token.controlled_by.set([self.player])
            combat = Combat.objects.create(table=self.table)
            Combatant.objects.create(combat=combat, token=token)
            return token

        token = setup()
        gm = self.join(self.gm)
        reply = self.reply(self.duplicate(gm, [token]))

        def check():
            copy = TableObject.objects.get(pk=reply["ids"][0])
            self.assertEqual(copy.character_id, self.character.pk)
            self.assertEqual(copy.layer, "tokens")
            self.assertEqual(copy.data, {"health": 3})
            self.assertEqual(copy.controller_ids(), [self.player.pk])
            self.assertFalse(copy.combatants.exists())

        check()

    def test_a_sternlos_token_copy_shows_the_civic_score_as_it_is_now(self):
        from apps.table.tests.test_civic_tokens import make_sternlos

        make_sternlos(self.character)
        token = self.make(
            kind="token",
            layer="tokens",
            character=self.character,
            data={"health": 3, "civic": {"score": 90, "stars": 5}},
        )
        gm = self.join(self.gm)
        reply = self.reply(self.duplicate(gm, [token]))

        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertEqual(copy.data["civic"], {"score": 40, "stars": 2})

    def test_a_group_keeps_its_offsets_and_goes_on_top_in_order(self):
        def setup():
            first = self.make(x=0, y=0, width=100, height=100, z=5)
            second = self.make(x=300, y=100, width=100, height=100, z=2, hidden=True)
            self.make(x=0, y=0, z=9)
            return first, second

        first, second = setup()
        gm = self.join(self.gm)
        # The group's box is 0..400 x 0..200, so its centre 200/100 moves to 1000/1000.
        reply = self.reply(self.duplicate(gm, [first, second], x=1000, y=1000))
        copies = self.copies(reply)
        first_copy, second_copy = (copies[uuid.UUID(id)] for id in reply["ids"])
        self.assertEqual((first_copy.x, first_copy.y), (800.0, 900.0))
        self.assertEqual((second_copy.x, second_copy.y), (1100.0, 1000.0))
        # The sources' order (second below first) stays, above the top z 9.
        self.assertEqual((second_copy.z, first_copy.z), (10, 11))
        self.assertTrue(second_copy.hidden)
        self.assertFalse(first_copy.hidden)

    def test_players_hear_only_visible_copies(self):
        def setup():
            return self.make(hidden=True), self.make()

        hidden, visible = setup()
        gm = self.join(self.gm)
        player = self.join(self.player)
        reply = self.reply(self.duplicate(gm, [hidden, visible]))
        messages = receive_until(player, has_message("object.upserted"))
        self.assertEqual(
            [m["object"]["id"] for m in messages if m["type"] == "object.upserted"],
            [reply["ids"][1]],
        )
        self.assertFalse([m for m in messages if m["type"] == "object.duplicated"])

    def test_players_copy_only_their_own_measures(self):
        def setup():
            return (
                self.make_image(),
                self.make_measure(self.other_player),
                self.make_measure(self.player, locked=True),
                self.make_measure(self.player, hidden=True),
            )

        image, foreign, locked, hidden = setup()
        own = self.make_measure(self.player)
        player = self.join(self.player)
        for objects, error in (
            ([image], "only the game master may do this"),
            ([own, foreign], "not allowed to move this object"),
            ([locked], "not allowed to move this object"),
            ([hidden], "unknown object"),
        ):
            with self.subTest(error=error):
                messages = self.duplicate(player, objects)
                self.assertEqual(messages, [{"type": "error", "message": error}])
        self.assertEqual(TableObject.objects.count(), 5)

        # Their own measures they may copy.
        reply = self.reply(self.duplicate(player, [own], x=10, y=10))
        copies = self.copies(reply)
        copy = copies[uuid.UUID(reply["ids"][0])]
        self.assertEqual(copy.kind, "measure")
        self.assertEqual(copy.data, own.data)
        self.assertEqual(copy.created_by_id, self.player.pk)
        self.assertEqual(copy.controller_ids(), [self.player.pk])

    def test_invalid_requests_create_nothing(self):
        def setup():
            other = Table.objects.create(campaign=self.campaign, name="Elsewhere")
            return self.make(), TableObject.objects.create(table=other, kind="note")

        own, foreign = setup()
        gm = self.join(self.gm)
        many = [str(uuid.uuid4()) for _ in range(protocol.MAX_DUPLICATE + 1)]
        base = {"type": "object.duplicate", "x": 0, "y": 0, "request": "r"}
        for content, error in (
            ({"ids": [str(own.pk), str(foreign.pk)]}, "unknown object"),
            ({"ids": [str(uuid.uuid4())]}, "unknown object"),
            ({"ids": ["nope"]}, "unknown object"),
            ({"ids": many}, "at most 50 objects at once"),
            ({"ids": []}, "ids must be a list of object ids"),
            ({"ids": [str(own.pk), str(own.pk)]}, "ids must not repeat"),
            ({"ids": [str(own.pk)], "x": "far"}, "x must be a number"),
            ({"ids": [str(own.pk)], "request": 7}, "request must be a short text"),
        ):
            with self.subTest(content=content):
                gm.send_json_to({**base, **content})
                messages = receive_until(gm, has_message("error"))
                self.assertEqual(messages, [{"type": "error", "message": error}])
        self.assertEqual(TableObject.objects.count(), 2)
