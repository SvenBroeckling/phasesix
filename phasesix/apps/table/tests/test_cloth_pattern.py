"""The table cloth's pattern: stored settings, the bundled files and the tile migration."""

import re
from pathlib import Path

from django.test import SimpleTestCase

from apps.table import table_settings
from apps.table.models import Table
from apps.table.protocol import ProtocolError
from phasesix.migration_testing import MigratedBackTestCase

STATIC = Path(table_settings.__file__).parent / "static" / "table"


class PatternSettingsTests(SimpleTestCase):
    def test_a_table_without_a_pattern_reads_the_defaults(self):
        self.assertEqual(
            table_settings.pattern(Table(settings={})),
            table_settings.PATTERN_DEFAULTS,
        )

    def test_broken_stored_values_fall_back(self):
        table = Table(
            settings={
                "pattern": {
                    "enabled": "yes",
                    "key": "hex",
                    "color": "blue",
                    "opacity": 0.5,
                    "scale": 99,
                    "tint": 3,
                }
            }
        )
        self.assertEqual(
            table_settings.pattern(table),
            {**table_settings.PATTERN_DEFAULTS, "key": "hex", "opacity": 0.5},
        )

    def test_a_change_is_merged_over_the_current_pattern(self):
        table = Table(settings={"pattern": {"enabled": True, "key": "stars"}})
        self.assertEqual(
            table_settings.clean_pattern(
                table, {"color": "#AABBCC", "scale": 2.345, "opacity": 0}
            ),
            {
                "enabled": True,
                "key": "stars",
                "color": "#aabbcc",
                "opacity": 0,
                "scale": 2.35,
            },
        )
        # A colour of None goes back to the one derived from the background.
        self.assertIsNone(table_settings.clean_pattern(table, {"color": None})["color"])

    def test_invalid_values_are_refused(self):
        table = Table(settings={})
        for value in (
            {"key": "plaid"},
            {"key": None},
            {"enabled": "true"},
            {"opacity": -0.1},
            {"opacity": True},
            {"scale": 5},
            {"color": "#abc"},
            {"unknown": 1},
        ):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                table_settings.clean_pattern(table, value)


class PatternRegistryTests(SimpleTestCase):
    def test_server_and_client_know_the_same_patterns(self):
        source = (STATIC / "js" / "clothPatterns.js").read_text(encoding="utf-8")
        block = re.search(r"export const PATTERNS = \{(.*?)\n\};", source, re.DOTALL)
        names = re.findall(r"^  (\w+): \{", block.group(1), re.MULTILINE)
        self.assertEqual(
            tuple(names),
            tuple(
                key
                for key in table_settings.PATTERNS
                if key != table_settings.PATTERN_IMAGE
            ),
        )

    def test_every_bundled_pattern_has_its_file(self):
        for key in table_settings.PATTERNS:
            if key == table_settings.PATTERN_IMAGE:
                continue
            with self.subTest(key=key):
                path = STATIC / "patterns" / f"{key}.svg"
                self.assertTrue(path.is_file())
                self.assertIn("<svg", path.read_text(encoding="utf-8"))

    def test_the_bundled_patterns_stay_small(self):
        total = sum(path.stat().st_size for path in (STATIC / "patterns").glob("*.svg"))
        self.assertLess(total, 300 * 1024)


class ClothPatternMigrationTests(MigratedBackTestCase):
    """table/0018 + 0019: a tiled cloth image becomes the pattern ``image``."""

    migrate_to = [("table", "0017_table_plot")]
    migrated = [("table", "0019_remove_table_cloth_mode")]

    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.rules.models import Extension

        OldTable = self.old_apps.get_model("table", "Table")
        gm = User.objects.create_user("pattern-gm")
        campaign = Campaign.objects.create(
            name="Pattern campaign",
            created_by=gm,
            world_extension=Extension.objects.create(
                name_de="World", identifier="p-w", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="p-e", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        self.tiled = OldTable.objects.create(
            campaign_id=campaign.pk,
            name="Tiled",
            cloth_mode="tile",
            settings={"grid_defaults": {"size": 50}},
        ).pk
        self.covered = OldTable.objects.create(
            campaign_id=campaign.pk, name="Covered", cloth_mode="cover"
        ).pk

    def migrate(self, targets):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def test_forwards_a_tiled_cloth_becomes_the_image_pattern(self):
        apps = self.migrate(self.migrated)
        NewTable = apps.get_model("table", "Table")

        tiled = NewTable.objects.get(pk=self.tiled)
        self.assertEqual(tiled.settings["grid_defaults"], {"size": 50})
        self.assertEqual(
            table_settings.pattern(tiled),
            {
                "enabled": True,
                "key": "image",
                "color": None,
                "opacity": 1.0,
                "scale": 1.0,
            },
        )
        covered = NewTable.objects.get(pk=self.covered)
        self.assertNotIn("pattern", covered.settings)

    def test_backwards_the_image_pattern_tiles_again(self):
        self.migrate(self.migrated)
        apps = self.migrate(self.migrate_to)
        OldTable = apps.get_model("table", "Table")

        self.assertEqual(OldTable.objects.get(pk=self.tiled).cloth_mode, "tile")
        self.assertEqual(OldTable.objects.get(pk=self.covered).cloth_mode, "cover")
