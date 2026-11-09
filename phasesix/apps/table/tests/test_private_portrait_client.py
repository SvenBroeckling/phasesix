"""Private character portraits use the client overlay without a showcase message."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("private_portrait_client.mjs")


@skipUnless(NODE, "node is not installed")
class PrivatePortraitClientTest(SimpleTestCase):
    def test_portrait_access_and_overlay(self):
        subprocess.run(
            [NODE, str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
