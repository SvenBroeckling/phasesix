"""Selection and arrangement calculations in the table client."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("selection_client.mjs")


@skipUnless(NODE, "node is not installed")
class SelectionClientTest(SimpleTestCase):
    def test_selection_arrangement_and_drag_guides(self):
        subprocess.run(
            [NODE, str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
