from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.test import TransactionTestCase, override_settings

import apps.campaigns.routing
import apps.table.routing
from apps.table.tests.utils import IN_MEMORY_LAYERS, create_table_world
from phasesix.asgi import application

HOSTS = ["phasesix.org", "tirakans-reiche.de", "division-v.de"]


def socket(user, host, path):
    """A socket through the whole ASGI stack, as a browser on ``host`` opens it."""
    session = SessionStore()
    session[SESSION_KEY] = str(user.pk)
    session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
    session[HASH_SESSION_KEY] = user.get_session_auth_hash()
    session.create()
    headers = [
        (b"host", host.encode()),
        (b"origin", f"https://{host}".encode()),
        (b"cookie", f"sessionid={session.session_key}".encode()),
    ]
    return WebsocketCommunicator(application, path, headers=headers)


async def receive(socket, message_type):
    while (message := await socket.receive_json_from(timeout=5))[
        "type"
    ] != message_type:
        pass
    return message


@override_settings(ALLOWED_HOSTS=HOSTS, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class MixedDomainTableTests(TransactionTestCase):
    """One table played from all three brand domains at once."""

    def setUp(self):
        create_table_world(self)
        # The origin validators copy ALLOWED_HOSTS at import, which
        # override_settings can't reach.
        for route in (
            apps.table.routing.websocket_urlpatterns
            + apps.campaigns.routing.websocket_urlpatterns
        ):
            patcher = patch.object(route.callback, "allowed_origins", HOSTS)
            patcher.start()
            self.addCleanup(patcher.stop)

    @patch("apps.campaigns.consumers._send_to_discord")
    def test_ping_showcase_and_roll_reach_players_on_other_domains(self, _discord):
        table_path = f"/ws/table/{self.table.pk}/"
        gm = socket(self.gm, "phasesix.org", table_path)
        player = socket(self.player, "tirakans-reiche.de", table_path)
        dice = socket(
            self.player,
            "division-v.de",
            f"/ws/campaign/{self.character.ws_room_name}/",
        )

        async def play():
            try:
                for each in (gm, player, dice):
                    self.assertTrue((await each.connect(timeout=5))[0])
                await receive(gm, "state")
                await receive(player, "state")
                await gm.send_json_to({"type": "ping", "x": 10, "y": 20})
                self.assertEqual((await receive(player, "ping"))["by"], self.gm.pk)
                await player.send_json_to({"type": "ping", "x": 30, "y": 40})
                self.assertEqual((await receive(gm, "ping"))["by"], self.player.pk)

                await gm.send_json_to(
                    {"type": "showcase.show", "character_id": self.character.pk}
                )
                for each in (gm, player):
                    shown = (await receive(each, "showcase"))["showcase"]
                    self.assertEqual(shown["name"], self.character.name)

                await dice.send_json_to(
                    {
                        "type": "dice_roll",
                        "roll": "2d6",
                        "header": "Agility",
                        "character": self.character.pk,
                    }
                )
                self.assertEqual(
                    (await receive(dice, "dice_roll"))["type"], "dice_roll"
                )
                for each in (gm, player):
                    rolled = await receive(each, "dice.rolled")
                    self.assertEqual(rolled["character_id"], self.character.pk)
                    self.assertEqual(rolled["by_user_id"], self.player.pk)
            finally:
                for each in (gm, player, dice):
                    await each.disconnect()

        async_to_sync(play)()
