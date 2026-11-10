"""The GM's gather action uses one server request at the clicked world point."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("gather_client.mjs")


@skipUnless(NODE, "node is not installed")
class GatherClientTest(SimpleTestCase):
    def test_gather_menu_and_locked_notice(self):
        subprocess.run(
            [NODE, str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
