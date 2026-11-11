"""Short-lived token trail rendering stays bounded and respects effect settings."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("token_trail_renderer_client.mjs")


@skipUnless(NODE, "node is not installed")
class TokenTrailRendererClientTests(SimpleTestCase):
    def test_trail_shapes_expiry_cap_and_device_gates(self):
        subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True
        )
