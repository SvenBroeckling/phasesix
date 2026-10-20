import json
import re
from pathlib import Path
from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.characters.models import Character
from apps.table import preferences
from apps.table.models import TablePreferences
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)


class PreferencesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_defaults_without_stored_preferences(self):
        for user in (self.player, AnonymousUser(), None):
            with self.subTest(user=user):
                self.assertEqual(
                    preferences.preferences(user),
                    {
                        "token_frame": "classic",
                        "ping_style": "ripple",
                        "color": "",
                        "cursor_style": "arrow",
                    },
                )
        self.assertFalse(TablePreferences.objects.exists())

    def test_model_defaults_are_the_registry_defaults(self):
        prefs = TablePreferences.objects.create(user=self.player)

        self.assertEqual(prefs.token_frame, preferences.DEFAULT_TOKEN_FRAME)
        self.assertEqual(prefs.ping_style, preferences.DEFAULT_PING_STYLE)

    def test_save_stores_a_known_frame(self):
        for frame in preferences.TOKEN_FRAMES:
            with self.subTest(frame=frame):
                result = preferences.save_preferences(
                    self.player, {"token_frame": frame}
                )

                self.assertEqual(result["token_frame"], frame)
                self.assertEqual(result["ping_style"], "ripple")
                self.assertEqual(
                    TablePreferences.objects.get(user=self.player).token_frame, frame
                )

    def test_save_stores_a_known_ping_style(self):
        result = preferences.save_preferences(self.player, {"ping_style": "beacon"})

        self.assertEqual(result["ping_style"], "beacon")
        self.assertEqual(preferences.ping_style(self.player), "beacon")

    def test_every_ping_style_is_stored(self):
        for style in preferences.PING_STYLES:
            with self.subTest(style=style):
                result = preferences.save_preferences(
                    self.player, {"ping_style": style}
                )
                self.assertEqual(result["ping_style"], style)
                self.assertEqual(preferences.ping_style(self.player), style)

    def test_unknown_values_and_fields_are_rejected(self):
        for data in (
            {"token_frame": "lava"},
            {"token_frame": None},
            {"ping_style": "fireworks"},
            {"ping_style": None},
            {"skin": "dark"},
            ["vine"],
        ):
            with (
                self.subTest(data=data),
                self.assertRaises(preferences.PreferencesError),
            ):
                preferences.save_preferences(self.player, data)
        self.assertFalse(TablePreferences.objects.exists())

    def test_a_retired_stored_frame_reads_as_the_default(self):
        TablePreferences.objects.create(user=self.player, token_frame="retired")

        self.assertEqual(preferences.preferences(self.player)["token_frame"], "classic")

    def test_looks_give_players_their_characters_and_the_gm_the_rest(self):
        TablePreferences.objects.create(user=self.gm, token_frame="arcane")
        TablePreferences.objects.create(user=self.player, token_frame="vine")
        npc = Character.objects.create(
            name="Innkeeper",
            created_by=self.gm,
            campaign=self.campaign,
            plot=self.campaign.get_or_create_plot(),
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )
        other = Character.objects.get(created_by=self.other_player)

        looks = preferences.table_looks(self.table)

        self.assertEqual(looks["gm"], "arcane")
        self.assertEqual(
            looks["characters"],
            {str(self.character.pk): "vine", str(other.pk): "classic"},
        )
        # The plot's NPCs are no player's: they take the GM's frame.
        self.assertNotIn(str(npc.pk), looks["characters"])

    @patch("apps.table.protocol.group_send")
    def test_a_new_frame_is_sent_to_the_tables_of_the_users_campaigns(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"token_frame": "ember"})

        sent = {call.args[0]: call.args[1] for call in group_send.call_args_list}
        self.assertEqual(set(sent), {self.table.gm_group, self.table.players_group})
        message = sent[self.table.players_group]
        self.assertEqual(message["type"], "looks")
        self.assertEqual(
            message["looks"]["characters"][str(self.character.pk)], "ember"
        )

    @patch("apps.table.protocol.group_send")
    def test_an_unchanged_frame_or_a_stranger_sends_nothing(self, group_send):
        TablePreferences.objects.create(user=self.player, token_frame="ember")
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"token_frame": "ember"})
            preferences.save_preferences(self.player, {"ping_style": "ripple"})
            preferences.save_preferences(self.stranger, {"token_frame": "neon"})

        group_send.assert_not_called()


class ColorPreferencesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_a_colour_is_stored_in_lower_case_and_blank_is_automatic(self):
        result = preferences.save_preferences(self.player, {"color": "#AB12Ef"})
        self.assertEqual(result["color"], "#ab12ef")
        self.assertEqual(
            TablePreferences.objects.get(user=self.player).color, "#ab12ef"
        )

        result = preferences.save_preferences(self.player, {"color": ""})
        self.assertEqual(result["color"], "")

    def test_invalid_colours_and_cursor_styles_are_rejected(self):
        for data in (
            {"color": "red"},
            {"color": "#abc"},
            {"color": "#gggggg"},
            {"color": None},
            {"color": 123},
            {"color": "#ab12ef "},
            {"color": "#aabbcc\n"},
            {"cursor_style": "laser"},
        ):
            with (
                self.subTest(data=data),
                self.assertRaises(preferences.PreferencesError),
            ):
                preferences.save_preferences(self.player, data)
        self.assertFalse(TablePreferences.objects.exists())

    def test_cursor_style_defaults_to_the_arrow(self):
        prefs = TablePreferences.objects.create(user=self.player)
        self.assertEqual(prefs.cursor_style, "arrow")
        for style in preferences.CURSOR_STYLES:
            with self.subTest(style=style):
                self.assertEqual(
                    preferences.save_preferences(self.player, {"cursor_style": style})[
                        "cursor_style"
                    ],
                    style,
                )

    def test_a_broken_stored_colour_reads_as_automatic(self):
        TablePreferences.objects.create(user=self.player, color="blue")

        self.assertEqual(preferences.preferences(self.player)["color"], "")
        self.assertEqual(preferences.table_looks(self.table)["colors"], {})

    def test_looks_carry_the_chosen_colours_of_the_members_only(self):
        TablePreferences.objects.create(user=self.gm, color="#112233")
        TablePreferences.objects.create(user=self.player, color="#445566")
        TablePreferences.objects.create(user=self.other_player)
        TablePreferences.objects.create(user=self.stranger, color="#778899")

        self.assertEqual(
            preferences.table_looks(self.table)["colors"],
            {str(self.gm.pk): "#112233", str(self.player.pk): "#445566"},
        )

    @patch("apps.table.protocol.group_send")
    def test_a_new_colour_is_sent_to_the_users_tables(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"color": "#ff6b6b"})

        sent = {call.args[0]: call.args[1] for call in group_send.call_args_list}
        self.assertEqual(set(sent), {self.table.gm_group, self.table.players_group})
        self.assertEqual(
            sent[self.table.players_group]["looks"]["colors"],
            {str(self.player.pk): "#ff6b6b"},
        )

        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"color": "#ff6b6b"})
            preferences.save_preferences(self.player, {"cursor_style": "arrow"})
        group_send.assert_not_called()


class TablePreferencesViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.url = reverse("table:prefs")

    def post(self, data):
        return self.client.post(
            self.url, json.dumps(data), content_type="application/json"
        )

    def test_logged_in_users_only(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post({"token_frame": "vine"}).status_code, 403)
        self.assertFalse(TablePreferences.objects.exists())

    def test_get_and_post_the_own_preferences(self):
        TablePreferences.objects.create(user=self.gm, token_frame="gears")
        self.client.force_login(self.player)

        self.assertEqual(
            self.client.get(self.url).json(),
            {
                "token_frame": "classic",
                "ping_style": "ripple",
                "color": "",
                "cursor_style": "arrow",
            },
        )
        response = self.post({"token_frame": "coral"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["token_frame"], "coral")
        self.assertEqual(self.client.get(self.url).json()["token_frame"], "coral")
        # Nobody else's preferences change.
        self.assertEqual(
            TablePreferences.objects.get(user=self.gm).token_frame, "gears"
        )
        self.assertEqual(TablePreferences.objects.count(), 2)

    def test_invalid_input_is_a_bad_request(self):
        self.client.force_login(self.player)

        for body in (
            '{"token_frame": "lava"}',
            '{"user": 1}',
            "{",
            # A trailing newline once passed the colour check and broke the save (500).
            '{"color": "#aabbcc\\n"}',
        ):
            with self.subTest(body=body):
                response = self.client.post(
                    self.url, body, content_type="application/json"
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.assertFalse(TablePreferences.objects.exists())

    def test_page_config_carries_the_preferences(self):
        TablePreferences.objects.create(user=self.player, token_frame="thorns")
        self.client.force_login(self.player)

        config = self.client.get(self.table.get_absolute_url()).context["config"]

        self.assertEqual(config["prefs_url"], self.url)
        self.assertEqual(config["prefs"]["token_frame"], "thorns")


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class LooksBroadcastTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        TablePreferences.objects.create(user=self.gm, token_frame="runestone")
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def test_state_and_changes_reach_the_other_members(self):
        gm, state = await self.join(self.gm)
        self.assertEqual(state["looks"]["gm"], "runestone")
        self.assertEqual(state["looks"]["colors"], {})
        self.assertEqual(
            state["looks"]["characters"][str(self.character.pk)], "classic"
        )
        other, _state = await self.join(self.other_player)

        await database_sync_to_async(preferences.save_preferences)(
            self.player, {"token_frame": "celestial"}
        )

        for socket in (gm, other):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "looks")
            self.assertEqual(
                message["looks"]["characters"][str(self.character.pk)], "celestial"
            )
            self.assertEqual(message["looks"]["gm"], "runestone")


@patch("apps.table.protocol.group_send")
class PlayerChangeLooksTests(TestCase):
    """New looks reach a campaign's tables when its player characters change."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def sent_tables(self, group_send):
        return {call.args[0] for call in group_send.call_args_list}

    def test_a_joining_or_leaving_character_resends_the_looks(self, group_send):
        groups = {self.table.gm_group, self.table.players_group}
        with self.captureOnCommitCallbacks(execute=True):
            Character.objects.create(
                name="Newcomer",
                created_by=self.stranger,
                campaign=self.campaign,
                lineage=self.character.lineage,
                pronoun=self.character.pronoun,
                currency_map=self.character.currency_map,
            )
        self.assertEqual(self.sent_tables(group_send), groups)

        group_send.reset_mock()
        character = Character.objects.get(pk=self.character.pk)
        with self.captureOnCommitCallbacks(execute=True):
            character.campaign = None
            character.save()
        self.assertEqual(self.sent_tables(group_send), groups)
        message = group_send.call_args.args[1]
        self.assertNotIn(str(self.character.pk), message["looks"]["characters"])

        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            Character.objects.get(created_by=self.other_player).delete()
        self.assertEqual(self.sent_tables(group_send), groups)

    def test_other_character_saves_send_nothing(self, group_send):
        character = Character.objects.get(pk=self.character.pk)
        with self.captureOnCommitCallbacks(execute=True):
            character.name = "Renamed"
            character.save()

        group_send.assert_not_called()

    def test_a_character_without_campaign_sends_nothing(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            Character.objects.create(
                name="Loner",
                created_by=self.stranger,
                lineage=self.character.lineage,
                pronoun=self.character.pronoun,
                currency_map=self.character.currency_map,
            )

        group_send.assert_not_called()


class FrameRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_frames(self):
        source = (
            Path(preferences.__file__).parent
            / "static"
            / "table"
            / "js"
            / "objects"
            / "tokenFrames.js"
        ).read_text(encoding="utf-8")
        block = re.search(
            r"export const TOKEN_FRAMES = /\*\* @type \{const\} \*/ \(\[(.*?)\]\);",
            source,
            re.DOTALL,
        ).group(1)

        self.assertEqual(tuple(re.findall(r'"(\w+)"', block)), preferences.TOKEN_FRAMES)
        self.assertEqual(len(set(preferences.TOKEN_FRAMES)), 26)

    def test_server_and_client_know_the_same_ping_styles(self):
        source = (
            Path(preferences.__file__).parent / "static" / "table" / "js" / "Ping.js"
        ).read_text(encoding="utf-8")
        block = re.search(
            r"export const PING_STYLES = /\*\* @type \{const\} \*/ \(\[(.*?)\]\);",
            source,
            re.DOTALL,
        ).group(1)

        self.assertEqual(tuple(re.findall(r'"(\w+)"', block)), preferences.PING_STYLES)

    def test_every_frame_but_classic_has_a_builder_and_colours(self):
        root = Path(preferences.__file__).parent / "static" / "table"
        script = (root / "js" / "objects" / "tokenFrames.js").read_text(
            encoding="utf-8"
        )
        css = (root / "css" / "table.css").read_text(encoding="utf-8")
        for frame in preferences.TOKEN_FRAMES[1:]:
            with self.subTest(frame=frame):
                self.assertRegex(script, rf"\n  {frame}\(o\) \{{")
                self.assertIn(f'.table-token[data-frame="{frame}"] {{', css)
