import re
from pathlib import Path

from channels.routing import URLRouter
from django.test import TestCase, TransactionTestCase, override_settings

from apps.table import table_settings
from apps.table.cloning import clone_table
from apps.table.labels import table_labels
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.table_settings import (
    EFFECT_DEFAULTS,
    EFFECT_KINDS,
    apply_table_patch,
    clean_table_patch,
    table_effect,
)
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)

TABLE_EFFECTS_JS = (
    Path(__file__).resolve().parents[1] / "static/table/js/TableEffects.js"
)
EFFECT_MODULES = Path(__file__).resolve().parents[1] / "static/table/js/tableEffects"


class TableEffectSettingTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_new_tables_have_no_effect(self):
        self.assertEqual(table_effect(self.table), EFFECT_DEFAULTS)
        self.assertEqual(self.table.as_dict()["effect"], EFFECT_DEFAULTS)

    def test_partial_effect_patches_merge_and_save(self):
        cleaned = clean_table_patch(self.table, {"effect": {"kind": "fog"}})
        apply_table_patch(self.table, cleaned)
        cleaned = clean_table_patch(
            self.table, {"effect": {"layer": "above", "intensity": 0.333}}
        )
        apply_table_patch(self.table, cleaned)

        self.table.refresh_from_db()
        self.assertEqual(
            self.table.as_dict()["effect"],
            {"kind": "fog", "layer": "above", "intensity": 0.33},
        )

    def test_effect_and_grid_defaults_share_the_settings(self):
        cleaned = clean_table_patch(
            self.table, {"effect": {"kind": "rain"}, "grid_defaults": {"size": 70}}
        )
        apply_table_patch(self.table, cleaned)

        self.table.refresh_from_db()
        self.assertEqual(self.table.settings["effect"]["kind"], "rain")
        self.assertEqual(self.table.settings["grid_defaults"]["size"], 70)

    def test_every_effect_is_accepted_on_both_layers(self):
        for kind in EFFECT_KINDS:
            for layer in ("below", "above"):
                with self.subTest(kind=kind, layer=layer):
                    cleaned = clean_table_patch(
                        self.table,
                        {"effect": {"kind": kind, "layer": layer, "intensity": 0.8}},
                    )
                    apply_table_patch(self.table, cleaned)

                    self.table.refresh_from_db()
                    self.assertEqual(
                        table_effect(self.table),
                        {"kind": kind, "layer": layer, "intensity": 0.8},
                    )

    def test_invalid_effects_are_refused(self):
        for value in (
            "rain",
            {"kind": "volcano"},
            {"layer": "middle"},
            {"intensity": 0},
            {"intensity": 1.5},
            {"intensity": True},
            {"speed": 2},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                clean_table_patch(self.table, {"effect": value})

    def test_broken_stored_effect_falls_back(self):
        self.table.settings = {
            "effect": {"kind": "volcano", "layer": "above", "intensity": 9}
        }

        self.assertEqual(
            table_effect(self.table), {**EFFECT_DEFAULTS, "layer": "above"}
        )

    def test_cloned_tables_keep_the_effect(self):
        apply_table_patch(
            self.table, clean_table_patch(self.table, {"effect": {"kind": "snow"}})
        )

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertEqual(table_effect(copy)["kind"], "snow")

    def test_server_kinds_match_the_client(self):
        source = TABLE_EFFECTS_JS.read_text()
        kinds = re.search(
            r"export const EFFECT_KINDS = \[(.*?)\];", source, re.S
        ).group(1)

        self.assertEqual(tuple(re.findall(r'"(\w+)"', kinds)), EFFECT_KINDS)
        self.assertEqual(table_settings.EFFECT_LAYERS, ("below", "above"))

    def test_every_client_effect_has_a_known_group_and_labels(self):
        source = TABLE_EFFECTS_JS.read_text()
        groups = re.search(
            r"export const EFFECT_GROUPS = \[(.*?)\];", source, re.S
        ).group(1)
        groups = set(re.findall(r'"(\w+)"', groups))
        defs = {}
        for path in EFFECT_MODULES.glob("*.js"):
            # A registry entry starts with `  kind: {` and runs until the next one.
            for body in re.split(r"^  \w+: \{", path.read_text(), flags=re.M)[1:]:
                label = re.search(r'label: "effect\.(\w+)"', body)
                group = re.search(r'group: "(\w+)"', body)
                if label:
                    defs[label.group(1)] = group.group(1) if group else None
        keys = table_labels()

        self.assertEqual(set(defs), set(EFFECT_KINDS) - {"none"})
        for kind, group in defs.items():
            with self.subTest(kind=kind):
                self.assertIn(group, groups)
                self.assertIn(f"effect.{kind}", keys)
        for group in groups:
            with self.subTest(group=group):
                self.assertIn(f"effect.group.{group}", keys)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableEffectUpdateTests(TransactionTestCase):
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
        await socket.receive_json_from()
        return socket

    async def test_gm_sets_the_effect_for_everyone(self):
        gm = await self.join(self.gm)
        player = await self.join(self.player)

        await gm.send_json_to(
            {"type": "table.update", "patch": {"effect": {"kind": "thunderstorm"}}}
        )

        for socket in (gm, player):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "table.updated")
            self.assertEqual(message["table"]["effect"]["kind"], "thunderstorm")

    async def test_players_may_not_set_the_effect(self):
        player = await self.join(self.player)

        await player.send_json_to(
            {"type": "table.update", "patch": {"effect": {"kind": "rain"}}}
        )

        message = await player.receive_json_from()
        self.assertEqual(message["type"], "error")
