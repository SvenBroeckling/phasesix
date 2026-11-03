"""The table cloth's pattern: stored settings and the bundled files."""

import re
from pathlib import Path

from django.test import SimpleTestCase

from apps.table import table_settings
from apps.table.models import Table
from apps.table.protocol import ProtocolError

STATIC = Path(table_settings.__file__).parent / "static" / "table"


class PatternSettingsTests(SimpleTestCase):
    def test_stored_and_changed_patterns_are_cleaned(self):
        self.assertEqual(
            table_settings.pattern(Table(settings={})),
            table_settings.PATTERN_DEFAULTS,
        )
        # Broken stored values fall back to the defaults.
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

        # A change is merged over the current pattern.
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
