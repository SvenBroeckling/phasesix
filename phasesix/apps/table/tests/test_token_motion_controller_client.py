"""TokenMotionController: remote moves glide, local moves stay direct (node)."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("token_motion_controller_client.mjs")


@skipUnless(NODE, "node is not installed")
class TokenMotionControllerClientTests(SimpleTestCase):
    def test_remote_glides_local_moves_and_device_settings(self):
        result = subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)
