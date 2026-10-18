from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import translation

from apps.table.cloning import clone_table
from apps.table.models import TableObject
from apps.table.permissions import (
    DEFAULTS,
    KINDS,
    PROPERTIES,
    REFUSALS,
    player_permissions,
)
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.table_settings import apply_table_patch, clean_table_patch
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)

PATH_NODES = [{"x": 0, "y": 0}, {"x": 100, "y": 0}]


def allow(table, permissions):
    apply_table_patch(
        table, clean_table_patch(table, {"player_permissions": permissions})
    )


class RefusalTests(SimpleTestCase):
    def test_every_property_and_unguarded_key_has_its_own_sentence(self):
        expected = {
            (kind, prop) for kind in KINDS for prop in (*PROPERTIES[kind], None)
        }

        self.assertEqual(set(REFUSALS), expected)
        self.assertEqual(len({str(text) for text in REFUSALS.values()}), len(expected))

    def test_refusals_read_naturally_in_german(self):
        with translation.override("de"):
            self.assertEqual(
                str(REFUSALS["note", "style"]),
                "Spieler dürfen den Stil einer Notiz nicht ändern.",
            )
            self.assertEqual(
                str(REFUSALS["path", "markers"]),
                "Spieler dürfen die Anfangs- und Endmarkierung eines Pfads nicht "
                "ändern.",
            )


class PlayerPermissionSettingTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_defaults_are_what_players_could_always_do(self):
        permissions = player_permissions(self.table)

        self.assertEqual(permissions, DEFAULTS)
        self.assertEqual(self.table.as_dict()["player_permissions"], DEFAULTS)
        self.assertTrue(permissions["measure"]["create"])
        self.assertFalse(permissions["note"]["create"])
        self.assertFalse(any(permissions["note"].values()))
        self.assertFalse(permissions["path"]["create"])
        self.assertTrue(all(permissions["path"][key] for key in PROPERTIES["path"]))
        self.assertTrue(permissions["ping"])

    def test_partial_patches_merge(self):
        allow(self.table, {"note": {"create": True, "text": True}})
        allow(self.table, {"note": {"style": True}, "ping": False})

        self.table.refresh_from_db()
        permissions = player_permissions(self.table)
        self.assertEqual(
            {key for key, value in permissions["note"].items() if value},
            {"create", "text", "style"},
        )
        self.assertFalse(permissions["ping"])
        self.assertEqual(permissions["measure"], DEFAULTS["measure"])

    def test_invalid_permissions_are_refused(self):
        for value in (
            True,
            {"token": {"create": True}},
            {"note": True},
            {"note": {"fly": True}},
            {"note": {"create": "yes"}},
            {"ping": 1},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_table_patch(self.table, {"player_permissions": value})

    def test_broken_stored_parts_fall_back(self):
        self.table.settings = {
            "player_permissions": {
                "note": {"create": True, "text": "maybe", "wings": True},
                "path": "all",
                "ping": None,
            }
        }

        permissions = player_permissions(self.table)

        self.assertTrue(permissions["note"]["create"])
        self.assertFalse(permissions["note"]["text"])
        self.assertNotIn("wings", permissions["note"])
        self.assertEqual(permissions["path"], DEFAULTS["path"])
        self.assertTrue(permissions["ping"])

    def test_cloned_tables_keep_the_permissions(self):
        allow(self.table, {"note": {"create": True}})

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertTrue(player_permissions(copy)["note"]["create"])


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlayerPermissionTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []

    async def join(self, user, language=b"en"):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[
                (b"origin", b"http://testserver"),
                (b"accept-language", language),
            ],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        self.assertEqual((await socket.receive_json_from())["type"], "state")
        return socket

    async def send(self, socket, message):
        await socket.send_json_to(message)
        return await socket.receive_json_from()

    async def create(self, socket, kind, **fields):
        return await self.send(
            socket, {"type": "object.create", "kind": kind, **fields}
        )

    async def update(self, socket, object_id, patch):
        return await self.send(
            socket, {"type": "object.update", "id": object_id, "patch": patch}
        )

    @database_sync_to_async
    def allow(self, permissions):
        allow(self.table, permissions)

    @database_sync_to_async
    def object_count(self):
        return TableObject.objects.filter(table=self.table).count()

    @database_sync_to_async
    def controllers(self, object_id):
        return list(
            TableObject.objects.get(pk=object_id).controlled_by.values_list(
                "pk", flat=True
            )
        )

    async def test_players_create_no_notes_or_paths_by_default(self):
        player = await self.join(self.player)

        for kind, fields in (
            ("note", {"data": {"text": "Hi"}}),
            ("path", {"data": {"nodes": PATH_NODES}}),
        ):
            with self.subTest(kind=kind):
                message = await self.create(player, kind, **fields)
                self.assertEqual(message["type"], "error")
        self.assertEqual(await self.object_count(), 0)

    async def test_player_creates_a_note_they_control_when_allowed(self):
        await self.allow({"note": {"create": True, "text": True}})
        player = await self.join(self.player)

        message = await self.create(
            player, "note", x=10, y=20, data={"text": "Watch the bell"}
        )

        self.assertEqual(message["type"], "object.upserted")
        note = message["object"]
        self.assertEqual(note["data"]["text"], "Watch the bell")
        self.assertEqual(await self.controllers(note["id"]), [self.player.pk])

    async def test_a_new_note_keeps_switched_off_properties_at_their_defaults(self):
        await self.allow({"note": {"create": True, "text": True}})
        player = await self.join(self.player)

        refused = await self.create(
            player, "note", data={"text": "Hi", "style": "parchment"}
        )
        accepted = await self.create(player, "note", data={"text": ""})

        self.assertEqual(refused["type"], "error")
        self.assertEqual(
            refused["message"], "Players may not change the style of a note."
        )
        self.assertEqual(accepted["type"], "object.upserted")

    async def test_player_changes_only_the_allowed_properties_of_their_note(self):
        await self.allow({"note": {"create": True, "text": True}})
        player = await self.join(self.player)
        note = (await self.create(player, "note", data={"text": "a"}))["object"]

        text = await self.update(player, note["id"], {"data": {"text": "b"}})
        style = await self.update(
            player, note["id"], {"data": {"text": "b", "style": "slate"}}
        )
        moved = await self.update(player, note["id"], {"x": 300, "y": 40})

        self.assertEqual(text["object"]["data"], {"text": "b"})
        self.assertEqual(style["type"], "error")
        self.assertEqual((moved["object"]["x"], moved["object"]["y"]), (300, 40))

        await self.allow({"note": {"style": True}})
        restyled = await self.update(
            player, note["id"], {"data": {"text": "b", "style": "slate"}}
        )
        self.assertEqual(restyled["object"]["data"]["style"], "slate")

    @database_sync_to_async
    def restyle(self, object_id, style):
        TableObject.objects.filter(pk=object_id).update(
            data={"text": "a", "style": style}
        )

    async def test_editing_the_text_keeps_a_look_the_player_may_not_change(self):
        await self.allow({"note": {"create": True, "text": True}})
        player = await self.join(self.player)
        note = (await self.create(player, "note", data={"text": "a"}))["object"]
        await self.restyle(note["id"], "parchment")

        message = await self.update(player, note["id"], {"data": {"text": "b"}})

        self.assertEqual(message["object"]["data"], {"text": "b", "style": "parchment"})

    async def test_the_alignment_of_a_note_follows_its_switch(self):
        await self.allow({"note": {"create": True, "text": True}})
        player = await self.join(self.player)

        refused = await self.create(
            player, "note", data={"text": "a", "align": "center"}
        )
        note = (await self.create(player, "note", data={"text": "a"}))["object"]
        realigned = await self.update(player, note["id"], {"data": {"align": "right"}})
        await self.allow({"note": {"align": True}})
        allowed = await self.update(player, note["id"], {"data": {"align": "right"}})

        self.assertEqual(refused["type"], "error")
        self.assertEqual(
            refused["message"], "Players may not change the alignment of a note."
        )
        self.assertEqual(realigned["type"], "error")
        self.assertEqual(allowed["object"]["data"]["align"], "right")

    async def test_refusals_name_the_property_in_the_players_language(self):
        await self.allow({"note": {"create": True, "text": True}})
        player = await self.join(self.player, language=b"de")

        refused = await self.create(
            player, "note", data={"text": "a", "style": "parchment"}
        )

        self.assertEqual(
            refused["message"], "Spieler dürfen den Stil einer Notiz nicht ändern."
        )

    async def test_players_still_change_no_note_they_do_not_control(self):
        await self.allow({"note": {"create": True, "text": True}})
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        note = (await self.create(gm, "note", data={"text": "GM"}))["object"]
        await player.receive_json_from()

        message = await self.update(player, note["id"], {"data": {"text": "mine"}})

        self.assertEqual(message["type"], "error")

    async def test_player_draws_a_path_when_allowed_and_may_not_restyle_it_when_off(
        self,
    ):
        await self.allow({"path": {"create": True, "color": False}})
        player = await self.join(self.player)

        path = (await self.create(player, "path", data={"nodes": PATH_NODES}))["object"]
        reshaped = await self.update(
            player,
            path["id"],
            {"data": {"nodes": [*PATH_NODES, {"x": 100, "y": 100}]}},
        )
        recolored = await self.update(
            player, path["id"], {"data": {"color": "#ff0000"}}
        )

        self.assertEqual(await self.controllers(path["id"]), [self.player.pk])
        self.assertEqual(len(reshaped["object"]["data"]["nodes"]), 3)
        self.assertEqual(recolored["type"], "error")
        self.assertEqual(
            recolored["message"], "Players may not change the colour of a path."
        )

    async def test_measures_follow_their_switches(self):
        await self.allow({"measure": {"color": False}})
        player = await self.join(self.player)
        measure = (await self.create(player, "measure", width=100, height=10, data={}))[
            "object"
        ]

        recolored = await self.update(
            player, measure["id"], {"data": {"color": "#00ff00"}}
        )
        reshaped = await self.update(
            player, measure["id"], {"data": {"shape": "circle"}}
        )
        await self.allow({"measure": {"create": False}})
        refused = await self.create(player, "measure", data={})

        self.assertEqual(recolored["type"], "error")
        self.assertEqual(reshaped["object"]["data"]["shape"], "circle")
        self.assertEqual(refused["type"], "error")

    async def test_players_delete_their_notes_while_they_may_create_them(self):
        await self.allow({"note": {"create": True}})
        player = await self.join(self.player)
        note = (await self.create(player, "note", data={}))["object"]
        await self.allow({"note": {"create": False}})

        refused = await self.send(player, {"type": "object.delete", "id": note["id"]})
        await self.allow({"note": {"create": True}})
        deleted = await self.send(player, {"type": "object.delete", "id": note["id"]})

        self.assertEqual(refused["type"], "error")
        self.assertEqual(deleted["type"], "object.deleted")

    async def test_the_gm_switches_pings_off_for_players(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await gm.send_json_to(
            {"type": "table.update", "patch": {"player_permissions": {"ping": False}}}
        )
        updated = await player.receive_json_from()
        await gm.receive_json_from()
        refused = await self.send(player, {"type": "ping", "x": 1, "y": 2})
        await gm.send_json_to({"type": "ping", "x": 1, "y": 2})
        heard = await player.receive_json_from()

        self.assertFalse(updated["table"]["player_permissions"]["ping"])
        self.assertEqual(refused["type"], "error")
        self.assertEqual(heard["type"], "ping")

    async def test_players_may_not_change_the_permissions(self):
        player = await self.join(self.player)

        message = await self.send(
            player,
            {
                "type": "table.update",
                "patch": {"player_permissions": {"note": {"create": True}}},
            },
        )

        self.assertEqual(message["type"], "error")
