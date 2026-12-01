"""Status effect icons on character tokens, the GM's switches that hide them
and the civic stars from players, and civic stars only where Sternlos is
played (CV6)."""

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import transaction
from django.test import TestCase

from apps.characters.models import Character
from apps.rules.models import Foe, FoeType, StatusEffect
from apps.table import operations, protocol
from apps.table.models import Table, TableObject
from apps.table.protocol import ProtocolError
from apps.table.sources import KIND_CHARACTER, token_defaults
from apps.table.tests.sockets import TableSocketTestMixin, receive_until
from apps.table.tests.test_civic_tokens import make_sternlos, sternlos_extension
from apps.table.tests.test_permissions import allow
from apps.table.tests.utils import create_table_world, has_message

BLEEDING = {
    "name": {"de": "Blutend", "en": "Bleeding"},
    "icon": "fas fa-tint",
    "color": "danger",
    "value": 2,
}


class StatusTestCase(TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.bleeding = StatusEffect.objects.create(
            name_de="Blutend",
            name_en="Bleeding",
            fa_icon_class="fas fa-tint",
            color_class="text-danger",
            ordering=1,
        )
        self.prone = StatusEffect.objects.create(
            name_de="Liegend",
            name_en="Prone",
            fa_icon_class="fas fa-arrow-down",
            color_class="text-white",
            ordering=2,
        )

    def token(self, character=None, table=None, **data):
        return TableObject.objects.create(
            table=table or self.table,
            kind=TableObject.KIND_TOKEN,
            character=character or self.character,
            data={"shape": "round", "health": {"value": 6, "max": 6}, **data},
        )

    def committed(self, change):
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        return [(c.args[0], c.args[1]) for c in group_send.call_args_list]


class TokenStatusEffectTests(StatusTestCase):
    def test_a_token_starts_with_the_characters_status_effects(self):
        self.character.characterstatuseffect_set.create(
            status_effect=self.bleeding, base_value=2
        )
        data = token_defaults(KIND_CHARACTER, self.character)["data"]
        self.assertEqual(data["status_effects"], [BLEEDING])

        other = Character.objects.get(name="Other character")
        self.assertNotIn(
            "status_effects", token_defaults(KIND_CHARACTER, other)["data"]
        )
        foe = Foe.objects.create(
            name_de="Wolf", health=4, type=FoeType.objects.create(name_de="Tiere")
        )
        self.assertNotIn("status_effects", token_defaults("world_foe", foe)["data"])

    def test_status_changes_follow_live_and_a_last_one_removes_the_key(self):
        token = self.token()
        sent = self.committed(
            lambda: self.character.characterstatuseffect_set.create(
                status_effect=self.bleeding, base_value=1
            )
        )
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], [{**BLEEDING, "value": 1}])
        self.assertEqual(
            [group for group, _message in sent],
            [self.table.gm_group, self.table.players_group],
        )

        row = self.character.characterstatuseffect_set.get()

        def stack():
            row.base_value = 2
            row.save()

        self.committed(stack)
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], [BLEEDING])

        self.committed(row.delete)
        token.refresh_from_db()
        self.assertNotIn("status_effects", token.data)
        self.assertEqual(token.data["health"], {"value": 6, "max": 6})

    def test_several_changes_in_one_transaction_sync_once(self):
        self.token()

        def change():
            with transaction.atomic():
                for effect in (self.bleeding, self.prone):
                    self.character.characterstatuseffect_set.create(
                        status_effect=effect, base_value=1
                    )

        with (
            mock.patch("apps.table.signals.sync_token_health") as sync,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        self.assertEqual(sync.call_count, 1)
        self.assertEqual(sync.call_args.args[1], {"status_effects"})

    def test_no_client_patch_writes_the_status_effects(self):
        token = self.token(status_effects=[BLEEDING])
        operations.update_object(
            self.table, str(token.pk), {"data": {"status_effects": []}}
        )
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], [BLEEDING])

    def test_the_command_takes_them_fresh(self):
        token = self.token(status_effects=[{**BLEEDING, "value": 9}])
        self.character.characterstatuseffect_set.create(
            status_effect=self.prone, base_value=1
        )
        prone = [
            {
                "name": {"de": "Liegend", "en": "Prone"},
                "icon": "fas fa-arrow-down",
                "color": "white",
                "value": 1,
            }
        ]
        with mock.patch("apps.table.protocol.group_send"):
            call_command("sync_character_tokens", stdout=StringIO())
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], prone)


class CivicTableGateTests(StatusTestCase):
    """Civic stars only on tables where Sternlos is played."""

    def setUp(self):
        super().setUp()
        self.character = make_sternlos(self.character)
        # Another campaign's world: no stars there.
        self.campaign.world_extension = self.other_world = (
            self.campaign.epoch_extension.__class__.objects.create(
                name_de="Anderswo", identifier="elsewhere", type="w"
            )
        )
        self.campaign.save()

    def play_sternlos(self):
        self.campaign.world_extension = sternlos_extension()
        self.campaign.save()

    def test_no_stars_on_a_table_of_another_world(self):
        new = operations.create_object(
            self.table,
            self.gm,
            TableObject.KIND_TOKEN,
            {"character_id": self.character.pk},
        )
        self.assertNotIn("civic", new.data)

        self.play_sternlos()
        table = Table.objects.get(pk=self.table.pk)
        new = operations.create_object(
            table, self.gm, TableObject.KIND_TOKEN, {"character_id": self.character.pk}
        )
        self.assertEqual(new.data["civic"], {"score": 40, "stars": 2})

    def test_a_sync_takes_stale_stars_off_tokens_of_other_worlds(self):
        token = self.token(civic={"score": 40, "stars": 2})
        self.committed(lambda: self.character.modify_civic_score(5))
        token.refresh_from_db()
        self.assertNotIn("civic", token.data)

        self.play_sternlos()
        self.committed(lambda: self.character.modify_civic_score(5))
        token.refresh_from_db()
        self.assertEqual(token.data["civic"], {"score": 50, "stars": 3})


class HideFromPlayersTests(TableSocketTestMixin, StatusTestCase):
    def setUp(self):
        super().setUp()
        self.character = make_sternlos(self.character)
        self.hidden = self.token(
            status_effects=[BLEEDING],
            civic={"score": 40, "stars": 2},
            hide_status=True,
            hide_civic=True,
        )

    def test_players_get_neither_the_hidden_data_nor_the_switches(self):
        player = self.hidden.as_dict()["data"]
        self.assertNotIn("status_effects", player)
        self.assertNotIn("civic", player)
        self.assertNotIn("hide_status", player)
        self.assertEqual(player["health"], {"value": 6, "max": 6})

        gm = self.hidden.as_dict(for_gm=True)["data"]
        self.assertEqual(gm["status_effects"], [BLEEDING])
        self.assertIs(gm["hide_civic"], True)

        # One switch hides only its own part.
        self.hidden.data = {**self.hidden.data, "hide_civic": False}
        player = self.hidden.as_dict()["data"]
        self.assertEqual(player["civic"], {"score": 40, "stars": 2})
        self.assertNotIn("status_effects", player)

    def test_the_gm_switches_and_players_hear_it_without_the_data(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hidden.pk),
                "patch": {"data": {"hide_status": False}},
            }
        )
        messages = receive_until(player, has_message("object.upserted"))
        (upserted,) = [m for m in messages if m["type"] == "object.upserted"]
        self.assertEqual(upserted["object"]["data"]["status_effects"], [BLEEDING])
        self.assertNotIn("civic", upserted["object"]["data"])
        self.hidden.refresh_from_db()
        self.assertIs(self.hidden.data["hide_status"], False)

    def test_players_never_write_the_switches(self):
        allow(self.table, {"edit_all": True})
        self.hidden.controlled_by.set([self.player])
        player = self.join(self.player)
        player.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hidden.pk),
                "patch": {"data": {"hide_status": False, "shape": "square"}},
            }
        )
        receive_until(player, has_message("object.upserted"))
        self.hidden.refresh_from_db()
        self.assertIs(self.hidden.data["hide_status"], True)
        self.assertEqual(self.hidden.data["shape"], "square")

    def test_a_players_new_object_never_carries_the_switches(self):
        allow(self.table, {"edit_all": True})
        player = self.join(self.player)
        player.send_json_to(
            {
                "type": "object.create",
                "kind": "token",
                "request": "r1",
                "x": 10.0,
                "y": 10.0,
                "data": {"hide_status": True, "hide_civic": True, "shape": "square"},
            }
        )
        messages = receive_until(player, has_message("object.created"))
        (reply,) = [m for m in messages if m["type"] == "object.created"]
        new = TableObject.objects.get(pk=reply["id"])
        self.assertNotIn("hide_status", new.data)
        self.assertNotIn("hide_civic", new.data)
        self.assertEqual(new.data["shape"], "square")

    def test_switches_are_booleans(self):
        with self.assertRaises(ProtocolError):
            protocol.clean_patch(self.table, {"data": {"hide_civic": "yes"}}, ["data"])

    def test_a_copy_keeps_the_switches_and_reads_the_character_again(self):
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.hidden.pk)],
                "x": 0.0,
                "y": 0.0,
                "request": "r1",
            }
        )
        messages = receive_until(gm, has_message("object.duplicated"))
        (reply,) = [m for m in messages if m["type"] == "object.duplicated"]
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertIs(copy.data["hide_status"], True)
        self.assertIs(copy.data["hide_civic"], True)
        # The character has no status effect (any more); its civic score is 40.
        self.assertNotIn("status_effects", copy.data)
        self.assertEqual(copy.data["civic"], {"score": 40, "stars": 2})
