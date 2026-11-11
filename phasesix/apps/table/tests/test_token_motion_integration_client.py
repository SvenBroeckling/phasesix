"""Token motion integrates with table updates without changing authoritative positions."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("token_motion_integration_client.mjs")


@skipUnless(NODE, "node is not installed")
class TokenMotionIntegrationClientTests(SimpleTestCase):
    def test_remote_local_settings_and_reduced_motion(self):
        subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True
        )
