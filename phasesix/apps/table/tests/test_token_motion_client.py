"""Token glides, trail marks, their renderer and the device trail setting (node)."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("token_motion_client.mjs")


@skipUnless(NODE, "node is not installed")
class TokenMotionClientTests(SimpleTestCase):
    def test_glide_trail_marks_renderer_and_settings(self):
        result = subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)
