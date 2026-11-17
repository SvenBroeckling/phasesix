import json
import re
from pathlib import Path
from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.characters.models import Character
from apps.table import preferences, presence
from apps.table.labels import table_labels
from apps.table.models import Table, TablePreferences
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    build_master_world,
    create_table_world,
    disconnect_sockets,
)


class PreferencesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_model_defaults_are_the_registry_defaults(self):
        defaults = {
            "token_frame": "classic",
            "ping_style": "ripple",
            "color": "",
            "cursor_style": "arrow",
            "trail_style": "steps",
        }
        for user in (self.player, AnonymousUser(), None):
            with self.subTest(user=user):
                self.assertEqual(preferences.preferences(user), defaults)
        self.assertFalse(TablePreferences.objects.exists())

        prefs = TablePreferences.objects.create(user=self.player)

        self.assertEqual(prefs.token_frame, preferences.DEFAULT_TOKEN_FRAME)
        self.assertEqual(prefs.ping_style, preferences.DEFAULT_PING_STYLE)
        self.assertEqual(prefs.cursor_style, "arrow")
        self.assertEqual(prefs.trail_style, preferences.DEFAULT_TRAIL_STYLE)
        # A retired stored frame or trail reads as the default.
        prefs.token_frame = "retired"
        prefs.trail_style = "retired"
        prefs.save()
        self.assertEqual(preferences.preferences(self.player)["token_frame"], "classic")
        self.assertEqual(preferences.preferences(self.player)["trail_style"], "steps")

    def test_unknown_values_and_fields_are_rejected(self):
        for data in (
            {"token_frame": "lava"},
            {"token_frame": None},
            {"ping_style": "fireworks"},
            {"ping_style": None},
            {"trail_style": "confetti"},
            {"trail_style": None},
            {"trail_style": ["steps"]},
            {"skin": "dark"},
            ["vine"],
        ):
            with (
                self.subTest(data=data),
                self.assertRaises(preferences.PreferencesError),
            ):
                preferences.save_preferences(self.player, data)
        self.assertFalse(TablePreferences.objects.exists())

        # Every known frame and ping style is stored.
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
        for style in preferences.PING_STYLES:
            with self.subTest(style=style):
                result = preferences.save_preferences(
                    self.player, {"ping_style": style}
                )
                self.assertEqual(result["ping_style"], style)
                self.assertEqual(preferences.ping_style(self.player), style)
        for style in preferences.TRAIL_STYLES:
            with self.subTest(trail=style):
                result = preferences.save_preferences(
                    self.player, {"trail_style": style}
                )
                self.assertEqual(result["trail_style"], style)
                self.assertEqual(
                    TablePreferences.objects.get(user=self.player).trail_style, style
                )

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

        # Looks carry the chosen colours of the members only; a broken stored
        # colour reads as automatic.
        TablePreferences.objects.filter(user=self.gm).update(color="#112233")
        TablePreferences.objects.filter(user=self.player).update(color="blue")
        TablePreferences.objects.create(user=self.other_player)
        TablePreferences.objects.create(user=self.stranger, color="#778899")
        self.assertEqual(
            preferences.table_looks(self.table)["colors"], {str(self.gm.pk): "#112233"}
        )
        self.assertEqual(preferences.preferences(self.player)["color"], "")

    def test_looks_carry_the_trail_each_member_chose(self):
        # Nobody chose: everyone has the default, which is not sent.
        self.assertEqual(preferences.table_looks(self.table)["trails"], {})

        TablePreferences.objects.create(user=self.gm, trail_style="wake")
        TablePreferences.objects.create(user=self.player, trail_style="none")
        # The default, a retired name and a user who is not at this table.
        TablePreferences.objects.create(user=self.other_player, trail_style="steps")
        TablePreferences.objects.create(user=self.stranger, trail_style="sparks")

        # Players and the GM alike, by user id; one query for all of them.
        with self.assertNumQueries(2):
            looks = preferences.table_looks(self.table)
        self.assertEqual(
            looks["trails"], {str(self.gm.pk): "wake", str(self.player.pk): "none"}
        )

        TablePreferences.objects.filter(user=self.gm).update(trail_style="retired")
        self.assertEqual(
            preferences.table_looks(self.table)["trails"],
            {str(self.player.pk): "none"},
        )


class ColorPreferencesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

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

        # A colour is stored in lower case, blank is automatic.
        result = preferences.save_preferences(self.player, {"color": "#AB12Ef"})
        self.assertEqual(result["color"], "#ab12ef")
        self.assertEqual(
            TablePreferences.objects.get(user=self.player).color, "#ab12ef"
        )
        result = preferences.save_preferences(self.player, {"color": ""})
        self.assertEqual(result["color"], "")
        for style in preferences.CURSOR_STYLES:
            with self.subTest(style=style):
                self.assertEqual(
                    preferences.save_preferences(self.player, {"cursor_style": style})[
                        "cursor_style"
                    ],
                    style,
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
            preferences.save_preferences(self.player, {"token_frame": "classic"})
            preferences.save_preferences(self.player, {"ping_style": "ripple"})
            preferences.save_preferences(self.player, {"trail_style": "steps"})
            preferences.save_preferences(self.stranger, {"token_frame": "neon"})
            preferences.save_preferences(self.stranger, {"trail_style": "wake"})
        group_send.assert_not_called()

    @patch("apps.table.protocol.group_send")
    def test_a_new_trail_is_sent_to_the_users_tables(self, group_send):
        for user in (self.player, self.gm):
            with self.subTest(user=user):
                group_send.reset_mock()
                with self.captureOnCommitCallbacks(execute=True):
                    preferences.save_preferences(user, {"trail_style": "sparks"})

                sent = {
                    call.args[0]: call.args[1] for call in group_send.call_args_list
                }
                self.assertEqual(
                    set(sent), {self.table.gm_group, self.table.players_group}
                )
                for message in sent.values():
                    self.assertEqual(message["type"], "looks")
                    self.assertEqual(message["looks"]["trails"][str(user.pk)], "sparks")

        # Saving the same trail again tells nobody.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"trail_style": "sparks"})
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
                "trail_style": "steps",
            },
        )
        response = self.post({"trail_style": "rainbow"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["trail_style"], "rainbow")
        response = self.post({"token_frame": "coral"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["token_frame"], "coral")
        self.assertEqual(self.client.get(self.url).json()["token_frame"], "coral")
        # Nobody else's preferences change.
        self.assertEqual(
            TablePreferences.objects.get(user=self.gm).token_frame, "gears"
        )
        self.assertEqual(TablePreferences.objects.count(), 2)

        # The table page carries the preferences.
        config = self.client.get(self.table.get_absolute_url()).context["config"]
        self.assertEqual(config["prefs_url"], self.url)
        self.assertEqual(config["prefs"]["token_frame"], "coral")
        self.assertEqual(config["prefs"]["trail_style"], "rainbow")

    def test_invalid_input_is_a_bad_request(self):
        # For logged-in users only.
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post({"token_frame": "vine"}).status_code, 403)

        self.client.force_login(self.player)

        for body in (
            '{"token_frame": "lava"}',
            '{"trail_style": "confetti"}',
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


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class LooksBroadcastTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        TablePreferences.objects.create(
            user=self.gm, token_frame="runestone", trail_style="wake"
        )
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
        # The GM's trail is known to everyone from the start, their own included.
        self.assertEqual(state["looks"]["trails"], {str(self.gm.pk): "wake"})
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

        # A player's new trail reaches the GM and the other players live.
        await database_sync_to_async(preferences.save_preferences)(
            self.player, {"trail_style": "stars"}
        )

        for socket in (gm, other):
            message = await socket.receive_json_from()
            self.assertEqual(message["type"], "looks")
            self.assertEqual(
                message["looks"]["trails"],
                {str(self.gm.pk): "wake", str(self.player.pk): "stars"},
            )


@patch("apps.table.protocol.group_send")
class PlayerChangeLooksTests(TestCase):
    """New looks reach a campaign's tables when its player characters change."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def sent_tables(self, group_send):
        return {call.args[0] for call in group_send.call_args_list}

    def test_a_joining_or_leaving_character_resends_the_looks(self, group_send):
        # Other saves, and characters without a campaign, send nothing.
        character = Character.objects.get(pk=self.character.pk)
        with self.captureOnCommitCallbacks(execute=True):
            character.name = "Renamed"
            character.save()
            Character.objects.create(
                name="Loner",
                created_by=self.stranger,
                lineage=self.character.lineage,
                pronoun=self.character.pronoun,
                currency_map=self.character.currency_map,
            )
        group_send.assert_not_called()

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

    def test_a_character_changing_hands_resends_its_tokens(self, group_send):
        from apps.table.models import TableObject

        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            name="Hero",
            character=self.character,
        )
        character = Character.objects.get(pk=self.character.pk)
        with self.captureOnCommitCallbacks(execute=True):
            character.change_player(self.other_player)
        upserted = [
            call.args[1]["object"]
            for call in group_send.call_args_list
            if call.args[1]["type"] == "object.upserted"
        ]
        self.assertEqual(
            {(entry["id"], tuple(entry["controlled_by"])) for entry in upserted},
            {(str(token.pk), (self.other_player.pk,))},
        )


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
        self.assertEqual(len(set(preferences.TOKEN_FRAMES)), 31)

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
        labels = table_labels()
        for style in preferences.PING_STYLES:
            with self.subTest(style=style):
                self.assertIn(f"ping.style.{style}", labels)

    def test_every_trail_style_has_a_label_and_the_default_is_one(self):
        # token_motion_client.mjs prints the client's TOKEN_TRAIL_STYLES, and
        # test_js_clients compares them with these.
        self.assertIn(preferences.DEFAULT_TRAIL_STYLE, preferences.TRAIL_STYLES)
        self.assertEqual(
            TablePreferences._meta.get_field("trail_style").default,
            preferences.DEFAULT_TRAIL_STYLE,
        )
        labels = table_labels()
        for style in preferences.TRAIL_STYLES:
            with self.subTest(style=style):
                self.assertIn(f"trail.{style}", labels)

    def test_every_trail_style_has_a_rule_in_the_stylesheet(self):
        # A style without one would be drawn as invisible marks.
        root = Path(preferences.__file__).parent / "static" / "table"
        source = (root / "js" / "tokenMotion.js").read_text(encoding="utf-8")
        block = re.search(r"const TRAIL_STYLES = \{(.*?)\n\};", source, re.DOTALL)
        names = re.findall(r"^\s*(\w+): \{", block.group(1), re.MULTILINE)
        self.assertEqual(("none", *names), preferences.TRAIL_STYLES)
        css = (root / "css" / "token-trails.css").read_text(encoding="utf-8")
        for name in names:
            with self.subTest(style=name):
                self.assertRegex(
                    css, rf"\n\.table-token-trail--{name}(::before|::after)?[ ,{{]"
                )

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
                self.assertIn(f"frame.{frame}", table_labels())


class ActingMembersLooksTests(TestCase):
    """Everyone who may act on a table is in its looks, for everyone."""

    @classmethod
    def setUpTestData(cls):
        build_master_world(cls)
        cls.colleague = User.objects.create_user("second-staff", is_staff=True)
        cls.former = User.objects.create_user(
            "former-staff", is_staff=True, is_active=False
        )
        cls.author = cls.master.created_by
        TablePreferences.objects.create(
            user=cls.author, token_frame="arcane", color="#aa0000"
        )
        TablePreferences.objects.create(
            user=cls.colleague, token_frame="neon", color="#112233", trail_style="wake"
        )
        TablePreferences.objects.create(user=cls.former, color="#445566")
        TablePreferences.objects.create(
            user=cls.stranger, color="#778899", trail_style="stars"
        )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def master_table_loaded(self):
        return Table.objects.select_related("campaign", "plot").get(
            pk=self.master_table.pk
        )

    def test_every_staff_member_is_in_the_looks_of_a_master_table(self):
        self.assertNotEqual(self.author, self.colleague)
        self.assertEqual(self.master_table.role_for(self.colleague), Table.ROLE_GM)
        table = self.master_table_loaded()

        # One query, however many game masters the table has.
        with self.assertNumQueries(1):
            looks = preferences.table_looks(table)

        self.assertEqual(
            looks["colors"],
            {str(self.author.pk): "#aa0000", str(self.colleague.pk): "#112233"},
        )
        self.assertEqual(looks["trails"], {str(self.colleague.pk): "wake"})
        # The GM's tokens wear one frame for everyone: the plot author's.
        self.assertEqual((looks["gm"], looks["gm_id"]), ("arcane", self.author.pk))
        self.assertEqual(looks["characters"], {})

        # A snapshot nobody acts on (the preview) names the author only.
        looks = preferences.table_looks(table, staff=False)
        self.assertEqual(looks["colors"], {str(self.author.pk): "#aa0000"})
        self.assertEqual(looks["trails"], {})

        # On a campaign's table staff are no GM: that is its creator alone.
        self.assertNotEqual(self.table.role_for(self.colleague), Table.ROLE_GM)
        looks = preferences.table_looks(self.table)
        self.assertNotIn(str(self.colleague.pk), looks["colors"])
        self.assertNotIn(str(self.colleague.pk), looks["trails"])
        self.assertEqual(looks["gm_id"], self.campaign.created_by_id)

    @patch("apps.table.protocol.group_send")
    def test_a_staff_members_change_reaches_the_open_master_tables(self, group_send):
        groups = {self.master_table.gm_group, self.master_table.players_group}

        def save(user, data):
            group_send.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                preferences.save_preferences(user, data)
            return {call.args[0]: call.args[1] for call in group_send.call_args_list}

        # A campaign's table is open all along: staff are nobody there, so none
        # of the colleague's changes may reach it.
        presence.join(self.table, "campaign", presence.entry_for(self.player, "player"))
        self.assertEqual(presence.tables_with_people([self.table.pk]), [self.table.pk])

        # Nobody has the master table open: nobody to tell (it gets the looks
        # when opened).
        self.assertEqual(save(self.colleague, {"color": "#00aa00"}), {})

        presence.join(
            self.master_table, "socket", presence.entry_for(self.author, "gm")
        )
        sent = save(self.colleague, {"color": "#0000aa"})
        self.assertEqual(set(sent), groups)
        for message in sent.values():
            self.assertEqual(message["type"], "looks")
            self.assertEqual(
                message["looks"]["colors"][str(self.colleague.pk)], "#0000aa"
            )
        # Back to the automatic colour: gone from the looks, for everyone at once.
        sent = save(self.colleague, {"color": ""})
        self.assertNotIn(
            str(self.colleague.pk), sent[self.master_table.gm_group]["looks"]["colors"]
        )
        sent = save(self.colleague, {"trail_style": "none"})
        self.assertEqual(
            sent[self.master_table.gm_group]["looks"]["trails"],
            {str(self.colleague.pk): "none"},
        )
        # Their frame is theirs to choose, but the GM's tokens keep the author's.
        sent = save(self.colleague, {"token_frame": "gears"})
        self.assertEqual(sent[self.master_table.gm_group]["looks"]["gm"], "arcane")

        # Who is no staff has nothing to do with master tables.
        self.assertEqual(save(self.stranger, {"color": "#123456"}), {})
        presence.leave(self.master_table, "socket")
        self.assertEqual(save(self.colleague, {"color": "#00aa00"}), {})

    def test_a_player_with_only_a_plot_character_is_in_the_looks(self):
        # The app keeps a character either in a campaign or on a plot, but
        # nothing in the database does: such a row still makes its creator a
        # player at the table (``Campaign.is_player``).
        odd = Character.objects.create(
            name="Half an NPC",
            created_by=self.stranger,
            campaign=self.campaign,
            plot=self.plot,
            lineage=self.character.lineage,
            pronoun=self.character.pronoun,
            currency_map=self.character.currency_map,
        )
        self.assertEqual(self.table.role_for(self.stranger), Table.ROLE_PLAYER)

        looks = preferences.table_looks(self.table)

        self.assertEqual(looks["colors"][str(self.stranger.pk)], "#778899")
        self.assertEqual(looks["trails"][str(self.stranger.pk)], "stars")
        # Its token is no player character's: it wears the GM's frame.
        self.assertNotIn(str(odd.pk), looks["characters"])
        self.assertIn(str(self.character.pk), looks["characters"])


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class SecondGameMasterLooksTests(TransactionTestCase):
    """Two staff members on a master plot's table see each other's choices."""

    def setUp(self):
        cache.clear()
        build_master_world(self)
        self.colleague = User.objects.create_user("second-staff", is_staff=True)
        TablePreferences.objects.create(user=self.gm, token_frame="arcane")
        TablePreferences.objects.create(
            user=self.colleague, token_frame="neon", color="#112233", trail_style="wake"
        )
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.master_table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def next_looks(self, socket):
        while True:
            message = await socket.receive_json_from()
            if message["type"] == "looks":
                return message["looks"]

    async def test_looks_on_connect_and_live_changes(self):
        author, state = await self.join(self.gm)
        # Known before the colleague ever connects.
        self.assertEqual(state["looks"]["colors"], {str(self.colleague.pk): "#112233"})
        self.assertEqual(state["looks"]["trails"], {str(self.colleague.pk): "wake"})
        colleague, state = await self.join(self.colleague)
        self.assertEqual(state["me"]["is_gm"], True)
        self.assertEqual(state["looks"]["trails"], {str(self.colleague.pk): "wake"})
        self.assertEqual(
            (state["looks"]["gm"], state["looks"]["gm_id"]), ("arcane", self.gm.pk)
        )

        # The colleague's change reaches the author, and their own client is
        # told by the server like everyone else's.
        await database_sync_to_async(preferences.save_preferences)(
            self.colleague, {"trail_style": "sparks", "color": ""}
        )
        for socket in (author, colleague):
            looks = await self.next_looks(socket)
            self.assertEqual(looks["trails"], {str(self.colleague.pk): "sparks"})
            self.assertEqual(looks["colors"], {})

        # Their frame never goes on the GM's tokens.
        await database_sync_to_async(preferences.save_preferences)(
            self.colleague, {"token_frame": "gears"}
        )
        for socket in (author, colleague):
            looks = await self.next_looks(socket)
            self.assertEqual((looks["gm"], looks["gm_id"]), ("arcane", self.gm.pk))
