"""The table's roll history UI merges authorized pages with live rolls."""

import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

NODE = shutil.which("node")
SCRIPT = Path(__file__).with_name("dice_log_client.mjs")


@skipUnless(NODE, "node is not installed")
class DiceLogClientTest(SimpleTestCase):
    def test_history_live_pagination_and_mobile_sheet(self):
        subprocess.run(
            [NODE, str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
