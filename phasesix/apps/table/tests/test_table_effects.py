import re
from pathlib import Path

from django.test import TestCase

from apps.table import table_settings
from apps.table.cloning import clone_table
from apps.table.labels import table_labels
from apps.table.protocol import ProtocolError
from apps.table.table_settings import (
    EFFECT_DEFAULTS,
    EFFECT_KINDS,
    apply_table_patch,
    clean_table_patch,
    table_effect,
)
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world

TABLE_EFFECTS_JS = (
    Path(__file__).resolve().parents[1] / "static/table/js/TableEffects.js"
)
EFFECT_MODULES = Path(__file__).resolve().parents[1] / "static/table/js/tableEffects"


class TableEffectSettingTests(TestCase):
    def setUp(self):
        create_table_world(self)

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
        # New tables have no effect.
        self.assertEqual(table_effect(self.table), EFFECT_DEFAULTS)
        self.assertEqual(self.table.as_dict()["effect"], EFFECT_DEFAULTS)

        # Partial patches merge and save, next to the grid defaults.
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
        cleaned = clean_table_patch(
            self.table, {"effect": {"kind": "rain"}, "grid_defaults": {"size": 70}}
        )
        apply_table_patch(self.table, cleaned)

        self.table.refresh_from_db()
        self.assertEqual(self.table.settings["effect"]["kind"], "rain")
        self.assertEqual(self.table.settings["grid_defaults"]["size"], 70)

        # Cloned tables keep the effect.
        apply_table_patch(
            self.table, clean_table_patch(self.table, {"effect": {"kind": "snow"}})
        )

        copy = clone_table(self.table, campaign=self.campaign)

        self.assertEqual(table_effect(copy)["kind"], "snow")

        self.table.settings = {
            "effect": {"kind": "volcano", "layer": "above", "intensity": 9}
        }

        self.assertEqual(
            table_effect(self.table), {**EFFECT_DEFAULTS, "layer": "above"}
        )

    def test_server_kinds_match_the_client(self):
        source = TABLE_EFFECTS_JS.read_text()
        kinds = re.search(
            r"export const EFFECT_KINDS = \[(.*?)\];", source, re.S
        ).group(1)

        self.assertEqual(tuple(re.findall(r'"(\w+)"', kinds)), EFFECT_KINDS)
        self.assertEqual(table_settings.EFFECT_LAYERS, ("below", "above"))

        # Every effect is accepted on both layers ...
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

        # ... and every client effect has a known group and labels.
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


class TableEffectUpdateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_gm_sets_the_effect_for_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        gm.send_json_to(
            {"type": "table.update", "patch": {"effect": {"kind": "thunderstorm"}}}
        )

        for socket in (gm, player):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "table.updated")
            self.assertEqual(message["table"]["effect"]["kind"], "thunderstorm")

    def test_players_may_not_set_the_effect(self):
        player = self.join(self.player)

        player.send_json_to(
            {"type": "table.update", "patch": {"effect": {"kind": "rain"}}}
        )

        message = player.receive_json_from()
        self.assertEqual(message["type"], "error")
