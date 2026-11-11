"""Accessible standalone marker picker and its responsive theme styles."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("marker_picker_client.mjs")
CSS = Path(__file__).parents[1] / "static/table/css/markers.css"


@skipUnless(NODE, "node is not installed")
class MarkerPickerClientTests(SimpleTestCase):
    def test_two_stage_names_keyboard_cancel_and_valid_result(self):
        subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True
        )

    def test_picker_styles_keep_names_focus_and_touch_targets(self):
        css = CSS.read_text(encoding="utf-8")
        for rule in (
            ".table-marker-picker__name",
            ".table-marker-picker__choice:focus-visible",
            "min-height: 44px",
            "max-width: 480px",
            "var(--table-accent-rgb",
        ):
            self.assertIn(rule, css)
