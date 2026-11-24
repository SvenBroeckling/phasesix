from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase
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
from apps.table.table_settings import apply_table_patch, clean_table_patch
from apps.table.tests.sockets import TableSocketTestMixin, receive_until
from apps.table.tests.utils import (
    create_table_world,
    has_message,
    image_bytes,
    stored_table_files,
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

    def test_invalid_permissions_are_refused(self):
        for value in (
            True,
            {"token": {"create": True}},
            {"note": True},
            {"note": {"fly": True}},
            {"note": {"create": "yes"}},
            {"die": {"sides": True}},
            {"ping": 1},
            {"edit_all": "yes"},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_table_patch(self.table, {"player_permissions": value})

        # Broken stored parts fall back to their defaults.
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
        # The defaults are what players could always do.
        permissions = player_permissions(self.table)
        self.assertEqual(permissions, DEFAULTS)
        self.assertEqual(self.table.as_dict()["player_permissions"], DEFAULTS)
        self.assertTrue(permissions["measure"]["create"])
        self.assertFalse(any(permissions["note"].values()))
        self.assertFalse(permissions["path"]["create"])
        self.assertTrue(all(permissions["path"][key] for key in PROPERTIES["path"]))
        self.assertEqual(
            permissions["die"], {"create": True, "value": True, "skin": True}
        )
        self.assertTrue(permissions["ping"])
        self.assertFalse(permissions["edit_all"])

        # Partial patches merge.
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
        allow(self.table, {"edit_all": True})
        allow(self.table, {"ping": True})
        self.assertTrue(player_permissions(self.table)["edit_all"])

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertTrue(player_permissions(copy)["note"]["create"])


class SocketTestMixin(TableSocketTestMixin):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def send(self, socket, message):
        socket.send_json_to(message)
        return socket.receive_json_from()

    def create(self, socket, kind, **fields):
        return self.send(socket, {"type": "object.create", "kind": kind, **fields})

    def update(self, socket, object_id, patch):
        return self.send(
            socket, {"type": "object.update", "id": object_id, "patch": patch}
        )

    def allow(self, permissions):
        allow(self.table, permissions)

    def object_count(self):
        return TableObject.objects.filter(table=self.table).count()

    def controllers(self, object_id):
        return list(
            TableObject.objects.get(pk=object_id).controlled_by.values_list(
                "pk", flat=True
            )
        )


class PlayerPermissionTests(SocketTestMixin, TestCase):
    def test_players_create_no_notes_or_paths_by_default(self):
        player = self.join(self.player)

        for kind, fields in (
            ("note", {"data": {"text": "Hi"}}),
            ("path", {"data": {"nodes": PATH_NODES}}),
        ):
            with self.subTest(kind=kind):
                message = self.create(player, kind, **fields)
                self.assertEqual(message["type"], "error")
        self.assertEqual(self.object_count(), 0)

    def test_player_creates_a_note_they_control_when_allowed(self):
        self.allow({"note": {"create": True, "text": True}})
        player = self.join(self.player)

        message = self.create(
            player, "note", x=10, y=20, data={"text": "Watch the bell"}
        )

        self.assertEqual(message["type"], "object.upserted")
        note = message["object"]
        self.assertEqual(note["data"]["text"], "Watch the bell")
        self.assertEqual(self.controllers(note["id"]), [self.player.pk])

    def test_a_new_note_keeps_switched_off_properties_at_their_defaults(self):
        self.allow({"note": {"create": True, "text": True}})
        player = self.join(self.player)

        refused = self.create(player, "note", data={"text": "Hi", "style": "parchment"})
        accepted = self.create(player, "note", data={"text": ""})

        self.assertEqual(refused["type"], "error")
        self.assertEqual(
            refused["message"], "Players may not change the style of a note."
        )
        self.assertEqual(accepted["type"], "object.upserted")

    def test_player_changes_only_the_allowed_properties_of_their_note(self):
        self.allow({"note": {"create": True, "text": True}})
        player = self.join(self.player)
        note = (self.create(player, "note", data={"text": "a"}))["object"]

        text = self.update(player, note["id"], {"data": {"text": "b"}})
        style = self.update(
            player, note["id"], {"data": {"text": "b", "style": "slate"}}
        )
        moved = self.update(player, note["id"], {"x": 300, "y": 40})

        self.assertEqual(text["object"]["data"], {"text": "b"})
        self.assertEqual(style["type"], "error")
        self.assertEqual((moved["object"]["x"], moved["object"]["y"]), (300, 40))

        self.allow({"note": {"style": True}})
        restyled = self.update(
            player, note["id"], {"data": {"text": "b", "style": "slate"}}
        )
        self.assertEqual(restyled["object"]["data"]["style"], "slate")

        # A text label's ink follows the colour switch.
        label = self.update(player, note["id"], {"data": {"style": "label"}})
        ink = self.update(player, note["id"], {"data": {"ink": "red"}})
        self.allow({"note": {"color": True}})
        inked = self.update(player, note["id"], {"data": {"ink": "red"}})
        self.assertEqual(label["object"]["data"]["style"], "label")
        self.assertEqual(ink["message"], "Players may not change the colour of a note.")
        self.assertEqual(inked["object"]["data"]["ink"], "red")

    def restyle(self, object_id, style):
        TableObject.objects.filter(pk=object_id).update(
            data={"text": "a", "style": style}
        )

    def test_editing_the_text_keeps_a_look_the_player_may_not_change(self):
        self.allow({"note": {"create": True, "text": True}})
        player = self.join(self.player)
        note = (self.create(player, "note", data={"text": "a"}))["object"]
        self.restyle(note["id"], "parchment")

        message = self.update(player, note["id"], {"data": {"text": "b"}})

        self.assertEqual(message["object"]["data"], {"text": "b", "style": "parchment"})

    def test_the_alignment_of_a_note_follows_its_switch(self):
        self.allow({"note": {"create": True, "text": True}})
        player = self.join(self.player)

        refused = self.create(player, "note", data={"text": "a", "align": "center"})
        note = (self.create(player, "note", data={"text": "a"}))["object"]
        realigned = self.update(player, note["id"], {"data": {"align": "right"}})
        self.allow({"note": {"align": True}})
        allowed = self.update(player, note["id"], {"data": {"align": "right"}})

        self.assertEqual(refused["type"], "error")
        self.assertEqual(
            refused["message"], "Players may not change the alignment of a note."
        )
        self.assertEqual(realigned["type"], "error")
        self.assertEqual(allowed["object"]["data"]["align"], "right")

    def test_refusals_name_the_property_in_the_players_language(self):
        self.allow({"note": {"create": True, "text": True}})
        player = self.join(self.player, language=b"de")

        refused = self.create(player, "note", data={"text": "a", "style": "parchment"})

        self.assertEqual(
            refused["message"], "Spieler dürfen den Stil einer Notiz nicht ändern."
        )

    def test_players_still_change_no_note_they_do_not_control(self):
        self.allow({"note": {"create": True, "text": True}})
        gm = self.join(self.gm)
        player = self.join(self.player)
        note = (self.create(gm, "note", data={"text": "GM"}))["object"]
        player.receive_json_from()

        message = self.update(player, note["id"], {"data": {"text": "mine"}})

        self.assertEqual(message["type"], "error")

    def test_player_draws_a_path_when_allowed_and_may_not_restyle_it_when_off(
        self,
    ):
        self.allow({"path": {"create": True, "color": False}})
        player = self.join(self.player)

        path = (self.create(player, "path", data={"nodes": PATH_NODES}))["object"]
        reshaped = self.update(
            player,
            path["id"],
            {"data": {"nodes": [*PATH_NODES, {"x": 100, "y": 100}]}},
        )
        recolored = self.update(player, path["id"], {"data": {"color": "#ff0000"}})

        self.assertEqual(self.controllers(path["id"]), [self.player.pk])
        self.assertEqual(len(reshaped["object"]["data"]["nodes"]), 3)
        self.assertEqual(recolored["type"], "error")
        self.assertEqual(
            recolored["message"], "Players may not change the colour of a path."
        )

    def test_measures_follow_their_switches(self):
        self.allow({"measure": {"color": False}})
        player = self.join(self.player)
        measure = (self.create(player, "measure", width=100, height=10, data={}))[
            "object"
        ]

        recolored = self.update(player, measure["id"], {"data": {"color": "#00ff00"}})
        reshaped = self.update(player, measure["id"], {"data": {"shape": "circle"}})
        self.allow({"measure": {"create": False}})
        refused = self.create(player, "measure", data={})

        self.assertEqual(recolored["type"], "error")
        self.assertEqual(reshaped["object"]["data"]["shape"], "circle")
        self.assertEqual(refused["type"], "error")

    def player_die(self):
        die = TableObject.objects.create(
            table=self.table,
            kind="die",
            created_by=self.player,
            data={"sides": 6, "value": 6, "skin": "light"},
        )
        die.controlled_by.set([self.player])
        return str(die.pk)

    def test_dice_follow_their_switches(self):
        self.allow({"die": {"create": False, "value": False}})
        die_id = self.player_die()
        player = self.join(self.player)

        refused = (
            self.create(player, "die", data={"sides": 20}),
            self.send(player, {"type": "die.set", "id": die_id, "value": 2}),
            self.send(player, {"type": "die.roll", "id": die_id}),
            self.update(player, die_id, {"data": {"value": 2}}),
        )
        moved = self.update(player, die_id, {"x": 40})
        self.allow({"die": {"create": True, "value": True, "skin": False}})
        rolled = self.send(player, {"type": "die.roll", "id": die_id})
        # A new die takes any sides, but its skin is the player's own.
        placed = self.create(player, "die", data={"sides": 20, "value": 3})
        reskinned = self.create(player, "die", data={"skin": "gold"})

        self.assertEqual(refused[0]["message"], "only the game master may do this")
        for message in refused[1:]:
            self.assertEqual(message["message"], "Players may not set or roll a die.")
        self.assertEqual(moved["object"]["x"], 40)
        self.assertEqual(rolled["die"]["action"], "roll")
        self.assertEqual(placed["object"]["data"]["value"], 3)
        self.assertEqual(
            reskinned["message"], "Players may not change the skin of a die."
        )
        self.assertEqual(self.object_count(), 2)

    def test_players_delete_their_notes_while_they_may_create_them(self):
        self.allow({"note": {"create": True}})
        player = self.join(self.player)
        note = (self.create(player, "note", data={}))["object"]
        self.allow({"note": {"create": False}})

        refused = self.send(player, {"type": "object.delete", "id": note["id"]})
        self.allow({"note": {"create": True}})
        deleted = self.send(player, {"type": "object.delete", "id": note["id"]})

        self.assertEqual(refused["type"], "error")
        self.assertEqual(deleted["type"], "object.deleted")

    def test_the_gm_switches_pings_off_for_players(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        gm.send_json_to(
            {"type": "table.update", "patch": {"player_permissions": {"ping": False}}}
        )
        updated = player.receive_json_from()
        gm.receive_json_from()
        refused = self.send(player, {"type": "ping", "x": 1, "y": 2})
        gm.send_json_to({"type": "ping", "x": 1, "y": 2})
        heard = player.receive_json_from()

        self.assertFalse(updated["table"]["player_permissions"]["ping"])
        self.assertEqual(refused["type"], "error")
        self.assertEqual(heard["type"], "ping")

    def test_players_may_not_change_the_permissions(self):
        player = self.join(self.player)

        message = self.send(
            player,
            {
                "type": "table.update",
                "patch": {"player_permissions": {"note": {"create": True}}},
            },
        )

        self.assertEqual(message["type"], "error")


class EditAllTests(SocketTestMixin, TestCase):
    """``edit_all``: players change every object they see but the GM's fields."""

    def gm_object(self, kind="token", **fields):
        return str(
            TableObject.objects.create(
                table=self.table,
                kind=kind,
                name="GM's",
                width=100,
                height=100,
                created_by=self.gm,
                **fields,
            ).pk
        )

    def exists(self, object_id):
        return TableObject.objects.filter(pk=object_id).exists()

    def delete(self, socket, object_id):
        return self.send(socket, {"type": "object.delete", "id": object_id})

    def duplicate(self, socket, object_id):
        socket.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [object_id],
                "x": 500,
                "y": 500,
                "request": "r1",
            }
        )
        messages = receive_until(
            socket,
            lambda messages: any(
                m["type"] in ("object.duplicated", "error") for m in messages
            ),
        )
        return messages[-1] if messages[-1]["type"] == "error" else messages

    def test_players_move_change_delete_and_copy_every_visible_object(self):
        self.allow({"edit_all": True})
        token = self.gm_object()
        note = self.gm_object("note", data={"text": "GM"})
        player = self.join(self.player)

        moved = self.update(player, token, {"x": 300, "y": 40, "z": 7})
        changed = self.update(
            player,
            note,
            {"name": "Bell", "data": {"text": "mine", "style": "parchment"}},
        )
        copied = self.duplicate(player, token)
        deleted = self.delete(player, note)

        self.assertEqual(
            (moved["object"]["x"], moved["object"]["y"], moved["object"]["z"]),
            (300, 40, 7),
        )
        self.assertEqual(changed["object"]["name"], "Bell")
        self.assertEqual(
            changed["object"]["data"], {"text": "mine", "style": "parchment"}
        )
        copy_id = next(m for m in copied if m["type"] == "object.duplicated")["ids"][0]
        self.assertEqual(self.controllers(copy_id), [self.player.pk])
        self.assertEqual(deleted["type"], "object.deleted")
        self.assertFalse(self.exists(note))

    def test_players_may_not_copy_uploaded_files(self):
        self.allow({"edit_all": True})

        def make_image():
            obj = TableObject(table=self.table, kind="image", created_by=self.gm)
            obj.file.save("picture.png", ContentFile(image_bytes()), save=False)
            obj.save()
            return str(obj.pk)

        image = make_image()
        player = self.join(self.player)
        files = stored_table_files()

        copied = self.duplicate(player, image)

        self.assertEqual(
            copied,
            {
                "type": "error",
                "message": "only the game master may copy uploaded files",
            },
        )
        self.assertEqual(self.object_count(), 1)
        self.assertEqual(stored_table_files(), files)

    def test_players_create_every_kind_past_the_property_switches(self):
        self.allow({"edit_all": True, "note": {"create": False}})
        player = self.join(self.player)

        note = self.create(player, "note", data={"text": "a", "style": "parchment"})
        token = self.create(player, "token", x=50, y=50, name="Scout")

        self.assertEqual(note["object"]["data"]["style"], "parchment")
        self.assertEqual(token["object"]["name"], "Scout")
        self.assertEqual(self.controllers(token["object"]["id"]), [self.player.pk])

    def test_the_gm_fields_and_token_sources_stay_the_gms(self):
        self.allow({"edit_all": True})
        token = self.gm_object()
        player = self.join(self.player)

        for patch in (
            {"hidden": True},
            {"locked": True},
            {"layer": "map"},
            {"controlled_by": [self.player.pk]},
        ):
            with self.subTest(patch=patch):
                message = self.update(player, token, patch)
                self.assertEqual(message["type"], "error")
        for fields in (
            {"hidden": True},
            {"layer": "map"},
            {"character_id": self.character.pk},
        ):
            with self.subTest(fields=fields):
                message = self.create(player, "token", **fields)
                self.assertEqual(message["type"], "error")
        self.assertEqual(self.object_count(), 1)

    def test_locked_and_hidden_objects_stay_out_of_reach(self):
        self.allow({"edit_all": True})
        locked = self.gm_object(locked=True)
        hidden = self.gm_object(hidden=True)
        player = self.join(self.player)

        for object_id in (locked, hidden):
            with self.subTest(object_id=object_id):
                moved = self.update(player, object_id, {"x": 300})
                deleted = self.delete(player, object_id)
                copied = self.duplicate(player, object_id)
                self.assertEqual(moved["type"], "error")
                self.assertEqual(deleted["type"], "error")
                self.assertEqual(copied["type"], "error")
        self.assertEqual(self.object_count(), 2)

    def test_switching_it_off_takes_effect_at_once(self):
        self.allow({"edit_all": True})
        token = self.gm_object()
        player = self.join(self.player)
        moved = self.update(player, token, {"x": 300})

        self.allow({"edit_all": False})
        note = self.gm_object("note", data={"text": "GM"})
        refused = (
            self.update(player, token, {"x": 400}),
            self.update(player, note, {"data": {"text": "mine"}}),
            self.delete(player, token),
            self.duplicate(player, token),
            self.create(player, "token", x=0, y=0),
        )

        self.assertEqual(moved["type"], "object.upserted")
        for message in refused:
            self.assertEqual(message["type"], "error")
        self.assertTrue(self.exists(token))
        self.assertEqual(self.object_count(), 2)


class CreateRequestTests(SocketTestMixin, TestCase):
    def test_the_sender_hears_the_new_id_after_the_upsert(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        gm.send_json_to(
            {"type": "object.create", "kind": "note", "request": "n-1", "data": {}}
        )
        messages = receive_until(gm, has_message("object.created"))
        heard = receive_until(player, has_message("object.upserted"))

        self.assertEqual(
            [m["type"] for m in messages], ["object.upserted", "object.created"]
        )
        self.assertEqual(messages[1]["request"], "n-1")
        self.assertEqual(messages[1]["id"], messages[0]["object"]["id"])
        self.assertEqual([m["type"] for m in heard], ["object.upserted"])

    def test_a_player_hears_their_new_id_too(self):
        player = self.join(self.player)

        player.send_json_to(
            {"type": "object.create", "kind": "measure", "request": "m", "data": {}}
        )
        messages = receive_until(player, has_message("object.created"))

        self.assertEqual(messages[-1]["id"], messages[0]["object"]["id"])

    def test_without_a_request_there_is_no_reply(self):
        gm = self.join(self.gm)

        gm.send_json_to({"type": "object.create", "kind": "note", "data": {}})
        messages = receive_until(gm, has_message("object.upserted"))

        self.assertEqual([m["type"] for m in messages], ["object.upserted"])

    def test_a_broken_request_is_refused_before_anything_is_created(self):
        gm = self.join(self.gm)

        for request in (7, "x" * 65):
            with self.subTest(request=request):
                message = self.create(gm, "note", request=request, data={})
                self.assertEqual(message["type"], "error")
        self.assertEqual(self.object_count(), 0)
