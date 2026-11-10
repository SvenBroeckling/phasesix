"""Marker artwork, payload compatibility, and theme/motion wiring."""

import json
import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

from apps.table.protocol import MARKER_STYLES

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("marker_client.mjs")
TABLE = Path(__file__).parents[1]


@skipUnless(NODE, "node is not installed")
class MarkerClientTests(SimpleTestCase):
    def test_all_server_styles_render_and_cached_art_survives_updates(self):
        result = subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True
        )
        self.assertEqual(
            json.loads(result.stdout),
            {group: list(styles) for group, styles in MARKER_STYLES.items()},
        )

    def test_stylesheet_is_loaded_and_motion_respects_device_settings(self):
        template = (TABLE / "templates/table/table_detail.html").read_text(
            encoding="utf-8"
        )
        css = (TABLE / "static/table/css/markers.css").read_text(encoding="utf-8")
        self.assertIn("table/css/markers.css", template)
        self.assertIn("var(--marker-color, var(--table-accent))", css)
        self.assertIn("var(--table-black-rgb", css)
        self.assertIn("table-effect-off--image-effects", css)
        self.assertIn(".is-effects-reduced", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
