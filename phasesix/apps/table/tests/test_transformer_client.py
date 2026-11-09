"""Client selection handle behavior, exercised with a small DOM stub in Node."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("transformer_client.mjs")


@skipUnless(NODE, "node is not installed")
class TransformerClientTest(SimpleTestCase):
    def test_token_handles_follow_the_current_selection(self):
        subprocess.run(
            [NODE, str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
