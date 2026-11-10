"""Pure token interpolation, trail events and device style preference."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("token_motion_client.mjs")


@skipUnless(NODE, "node is not installed")
class TokenMotionClientTests(SimpleTestCase):
    def test_bounded_remote_motion_direct_local_drag_and_trail_settings(self):
        subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True
        )
