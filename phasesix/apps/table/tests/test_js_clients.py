"""Every ``.mjs`` client test below this directory, run with node.

New scripts are picked up automatically: ``test_*.mjs`` files use ``node:test`` and run
under ``node --test``, ``*_client.mjs`` scripts assert on their own and exit non-zero on
failure. Every other ``.mjs`` must be a known helper module (``HELPERS``). A failure shows
node's stderr. Without node the tests are skipped.
"""

import json
import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

from apps.table import convert, plot_items, preferences, protocol
from apps.table.models import TableObject
from apps.table.protocol import GMINFO_ICONS, GMINFO_SIZE, MARKER_STYLES

NODE = shutil.which("node")
TESTS = Path(__file__).parent
MODULES = sorted(TESTS.rglob("*.mjs"))
# Imported by the scripts, never run on their own.
HELPERS = {"js/fakes.mjs"}


def is_script(path):
    return path.name.startswith("test_") or path.name.endswith("_client.mjs")


SCRIPTS = [path for path in MODULES if is_script(path)]
# The texts whose note height gminfo_client.mjs prints (keep the two lists equal).
NOTE_HEIGHT_TEXTS = (
    "",
    "x\n",
    "a" * 100,
    "one\ntwo\n\nthree\n",
    "a\r\nb\u2028c" + "y" * 300,
    "line\n" * 10,
)
# Scripts whose stdout must match a server constant: name -> expected JSON value.
EXPECTED_STDOUT = {
    # The trails a user may choose: the server stores only these.
    "token_motion_client.mjs": lambda: {
        "trailStyles": list(preferences.TRAIL_STYLES),
        "defaultTrailStyle": preferences.DEFAULT_TRAIL_STYLE,
    },
    # What the consumer and the table's JavaScript speak, and the close code
    # for a client of another version.
    "protocol_version_client.mjs": lambda: {
        "protocolVersion": protocol.PROTOCOL_VERSION,
        "closeCode": protocol.CLOSE_PROTOCOL,
    },
    "marker_client.mjs": lambda: {
        group: list(styles) for group, styles in MARKER_STYLES.items()
    },
    "gminfo_client.mjs": lambda: {
        "size": GMINFO_SIZE,
        "icons": list(GMINFO_ICONS),
        "anchorOffset": convert.ANCHOR_OFFSET,
        "maxConvert": convert.MAX_CONVERT,
        "maxText": protocol.GMINFO_MAX_TEXT,
        "maxName": TableObject._meta.get_field("name").max_length,
        "maxCoordinate": protocol.MAX_COORDINATE,
        "noteWidth": plot_items.NOTE_WIDTH,
        "noteHeights": list(plot_items.NOTE_HEIGHTS),
        "noteLineCharacters": plot_items.NOTE_LINE_CHARACTERS,
        "noteLineHeight": plot_items.NOTE_LINE_HEIGHT,
        "noteHeightOf": [plot_items.note_height(text) for text in NOTE_HEIGHT_TEXTS],
    },
}


@skipUnless(NODE, "node is not installed")
class JsClientTests(SimpleTestCase):
    def test_every_client_script_passes(self):
        self.assertTrue(SCRIPTS, "no .mjs client tests found")
        for script in SCRIPTS:
            name = str(script.relative_to(TESTS))
            with self.subTest(script=name):
                command = [NODE, str(script)]
                if script.name.startswith("test_"):
                    command.insert(1, "--test")
                result = subprocess.run(
                    command, capture_output=True, text=True, timeout=60
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    f"{name} failed:\n{result.stderr or result.stdout}",
                )
                if expected := EXPECTED_STDOUT.get(name):
                    self.assertEqual(json.loads(result.stdout), expected())

    def test_every_module_is_a_script_or_a_known_helper(self):
        helpers = {
            str(path.relative_to(TESTS)) for path in MODULES if not is_script(path)
        }
        self.assertEqual(
            helpers, HELPERS, "name client tests *_client.mjs or test_*.mjs"
        )
        names = {str(script.relative_to(TESTS)) for script in SCRIPTS}
        self.assertLessEqual(set(EXPECTED_STDOUT), names)
