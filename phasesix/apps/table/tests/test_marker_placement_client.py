"""Client-side marker placement and ownership behavior."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

from apps.table.labels import table_labels
from apps.table.protocol import MARKER_STYLES

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("marker_placement_client.mjs")


@skipUnless(NODE, "node is not installed")
class MarkerPlacementClientTests(SimpleTestCase):
    def test_menu_placement_style_and_ownership(self):
        subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True
        )

    def test_every_server_style_has_a_nonvisual_name(self):
        labels = table_labels()
        self.assertEqual(set(MARKER_STYLES), {"position", "effect"})
        for styles in MARKER_STYLES.values():
            self.assertEqual(len(styles), 10)
            for style in styles:
                with self.subTest(style=style):
                    self.assertTrue(labels[f"marker.style.{style}"].strip())
