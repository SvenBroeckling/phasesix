import json
import re
from pathlib import Path

from django.test import SimpleTestCase
from django.utils import translation

from apps.table.labels import table_labels

I18N_JS = Path(__file__).resolve().parent.parent / "static" / "table" / "js" / "i18n.js"
EFFECT_SETTINGS_JS = I18N_JS.with_name("effectSettings.js")


def english_labels() -> dict[str, str]:
    """The ``ENGLISH`` object of i18n.js as a dict."""
    source = I18N_JS.read_text(encoding="utf-8")
    block = re.search(r"const ENGLISH = \{(.*?)\n\};", source, re.DOTALL)
    assert block, f"ENGLISH not found in {I18N_JS}"
    pairs = re.findall(
        r'^\s*("(?:[^"\\]|\\.)*")\s*:\s*("(?:[^"\\]|\\.)*"),?\s*$',
        block.group(1),
        re.MULTILINE,
    )
    entries = [line for line in block.group(1).splitlines() if line.strip()]
    assert len(pairs) == len(entries), (
        "every ENGLISH entry must be a one-line string pair"
    )
    return {json.loads(key): json.loads(value) for key, value in pairs}


class TableLabelsTest(SimpleTestCase):
    def test_keys_match_the_javascript_labels(self):
        self.assertEqual(set(table_labels()), set(english_labels()))

    def test_english_texts_match_the_javascript_fallback(self):
        with translation.override("en"):
            self.assertEqual(table_labels(), english_labels())

    def test_every_performance_switch_has_labels_and_a_rank(self):
        source = EFFECT_SETTINGS_JS.read_text(encoding="utf-8")
        block = re.search(
            r"PERFORMANCE_EFFECTS = \[(.*?)\n\];", source, re.DOTALL
        ).group(1)
        keys = re.findall(r'\{ key: "([a-z-]+)"', block)
        self.assertTrue(keys)
        rank = re.search(r"const RANK = \{(.*?)\n\};", source, re.DOTALL).group(1)
        orders = dict(re.findall(r"^  (\w+): \[(.*?)\],$", rank, re.MULTILINE))
        self.assertEqual(set(orders), {"blink", "gecko"})
        for engine, order in orders.items():
            with self.subTest(engine=engine):
                self.assertCountEqual(re.findall(r'"([a-z-]+)"', order), keys)
        labels = table_labels()
        for key in keys:
            with self.subTest(key=key):
                self.assertIn(f"perf.{key}", labels)
                self.assertIn(f"perf.{key}.hint", labels)
        for cost in ("high", "medium", "low"):
            self.assertIn(f"perf.cost.{cost}", labels)

    def test_labels_are_german(self):
        with translation.override("de"):
            labels = table_labels()
        self.assertEqual(labels["table.aria"], "Spieltisch")
        self.assertEqual(labels["status.open"], "Verbunden")
        self.assertEqual(labels["map.title"], "Kampfkarte")
        self.assertEqual(labels["diceLog.roll"], "Wurf")
        self.assertEqual(labels["initiative.roll"], "Würfeln")
        self.assertEqual(labels["marker.style.light"], "Licht")
        self.assertEqual(labels["dice.skin.light"], "Hell")
        self.assertEqual(
            labels["upload.unsupported"], "Nicht unterstützter Dateityp: {type}"
        )

    def test_every_label_has_a_german_translation(self):
        english = english_labels()
        with translation.override("de"):
            labels = table_labels()
        same = {key for key, text in labels.items() if text == english[key]}
        # Words that are the same in German.
        self.assertEqual(
            same,
            {
                "status.offline",
                "media.pause",
                "media.seek",
                "inspector.name",
                "adventure.handouts",
                "combat.initiative",
                "dice.skin.obsidian",
                "dice.skin.bronze",
                "dice.skin.jade",
                "dice.skin.frost",
                "dice.skin.molten",
                "note.style.tablet",
                "world.wiki",
                "perm.prop.text",
                "perm.ping",
                "looks.ping",
                "frame.neon",
                "dice.skin.amethyst",
                "cursor.title",
                "dice.skin.cloisonne",
                "dice.skin.kintsugi",
                "ping.style.portal",
                "imageFrame.neon",
                "imageFrame.frost",
                "imageFrame.vignette",
                "presence.ms",
                "fog.style.frost",
                "marker.group.position",
                "marker.style.banner",
                "marker.style.frost",
                "marker.style.portal",
                "gminfo.fieldText",
                "gminfo.icon.info",
                "gminfo.icon.person",
                # "Name", "Handout" and "Text" are German words too.
                "upload.name",
                "kept.handout",
                "note.labelTitle",
                "add.label",
                # German says "Token" too (das Token, die Tokens).
                "selection.tokens",
                "layer.tokens",
                "tokens.open",
                "perm.tokens",
                # Two of the foe roles keep their names in German.
                "foe.role.standard",
                "foe.role.solo",
            },
        )
