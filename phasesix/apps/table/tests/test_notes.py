import re
from pathlib import Path

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import (
    SimpleTestCase,
    TestCase,
    TransactionTestCase,
    override_settings,
)

from apps.table import note_markup, protocol
from apps.table.models import TableObject
from apps.table.note_markup import note_html
from apps.table.protocol import ProtocolError
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)

NOTE_STYLES_JS = (
    Path(__file__).resolve().parents[1] / "static/table/js/objects/noteStyles.js"
)


def js_keys(source, name):
    """The keys of the object literal ``export const <name> = {...}``."""
    body = re.search(rf"export const {name} = \{{(.*?)\n\}};", source, re.S).group(1)
    return tuple(re.findall(r"^  (\w+):", body, re.M))


class NoteDataTests(SimpleTestCase):
    def test_known_looks_are_accepted(self):
        patch = {"text": "Hi", "style": "slate", "font": "chalk", "size": "xl"}

        self.assertEqual(protocol.note_data(patch), patch)

    def test_every_alignment_is_accepted(self):
        for align in ("left", "center", "right", "justify"):
            with self.subTest(align=align):
                self.assertEqual(protocol.note_data({"align": align}), {"align": align})

    def test_text_and_colour_alone_stay_as_they_are(self):
        patch = {"text": "Hi", "color": "#ffeeaa"}

        self.assertEqual(protocol.note_data(patch), patch)

    def test_unknown_looks_are_refused(self):
        for patch in (
            {"style": "papyrus"},
            {"font": "comic"},
            {"size": "xxl"},
            {"style": None},
            {"size": 3},
            {"align": "middle"},
            {"align": None},
            {"align": ["center"]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ProtocolError):
                protocol.note_data(patch)

    def test_data_must_be_an_object(self):
        with self.assertRaises(ProtocolError):
            protocol.note_data(["style"])

    def test_server_lists_match_the_client(self):
        source = NOTE_STYLES_JS.read_text()

        self.assertEqual(js_keys(source, "NOTE_STYLES"), protocol.NOTE_STYLES)
        self.assertEqual(js_keys(source, "NOTE_FONTS"), protocol.NOTE_FONTS)
        self.assertEqual(js_keys(source, "NOTE_SIZES"), protocol.NOTE_SIZES)
        self.assertEqual(js_keys(source, "NOTE_ALIGNS"), protocol.NOTE_ALIGNS)


class NoteHtmlTests(SimpleTestCase):
    def test_markdown_is_rendered(self):
        self.assertEqual(
            note_html("## Clue\n**bold** and *slanted*\nnext line\n\n- one\n- two"),
            "<h2>Clue</h2>\n<p><strong>bold</strong> and <em>slanted</em><br>\n"
            "next line</p>\n<ul>\n<li>one</li>\n<li>two</li>\n</ul>",
        )

    def test_scripts_and_markup_attributes_are_stripped(self):
        html = note_html(
            "<script>alert(1)</script><b onclick='x()' style='color: red'>Hi</b>"
            "<iframe src='https://example.com'></iframe>"
        )
        self.assertNotIn("<script", html)
        self.assertNotIn("<iframe", html)
        self.assertNotIn("onclick", html)
        self.assertNotIn("style", html)
        self.assertIn("<b>Hi</b>", html)

    def test_images_are_left_out(self):
        html = note_html('![map](https://example.com/map.png) <img src="x.png">')
        self.assertNotIn("<img", html)
        self.assertNotIn("example.com", html)

    def test_links_open_in_a_new_tab_and_never_run_script(self):
        html = note_html(
            "[map](https://example.com/map) [evil](javascript:alert(1)) "
            '<a href="JaVaScRiPt:alert(1)">evil</a>'
        )
        self.assertIn(
            '<a target="_blank" rel="noopener" href="https://example.com/map">map</a>',
            html,
        )
        self.assertNotIn("javascript", html.lower())

    def test_only_short_texts_are_cached(self):
        note_markup._cached_render.cache_clear()
        note_html("*short*")
        note_html("*long*" + " word" * note_markup.CACHED_CHARACTERS)
        self.assertEqual(note_markup._cached_render.cache_info().currsize, 1)
        self.assertEqual(
            note_html("*long*" + " word" * note_markup.CACHED_CHARACTERS)[:22],
            "<p><em>long</em> word ",
        )

    def test_empty_or_odd_text_renders_nothing(self):
        for text in (None, "", "  \n ", 42, ["**x**"], {"a": 1}):
            with self.subTest(text=text):
                self.assertEqual(note_html(text), "")


class NoteShapeTests(TestCase):
    def test_only_notes_carry_html_outside_their_data(self):
        create_table_world(self)
        note = TableObject.objects.create(
            table=self.table, kind="note", data={"text": "*hi*"}
        )
        image = TableObject.objects.create(table=self.table, kind="image")
        self.assertEqual(note.as_dict()["html"], "<p><em>hi</em></p>")
        self.assertEqual(note.as_dict()["data"], {"text": "*hi*"})
        self.assertNotIn("html", image.as_dict())


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class NoteLookConsumerTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.note = TableObject.objects.create(
            table=self.table, kind="note", name="Clue", data={"text": "Hi"}
        )
        self.sockets = []

    async def join(self):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = self.gm
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        self.assertEqual((await socket.receive_json_from())["type"], "state")
        return socket

    async def note_data(self):
        note = await database_sync_to_async(TableObject.objects.get)(pk=self.note.pk)
        return note.data

    async def test_gm_changes_a_notes_look(self):
        socket = await self.join()

        await socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {
                    "data": {
                        "style": "parchment",
                        "font": "serif",
                        "size": "l",
                        "align": "center",
                    }
                },
            }
        )

        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        expected = {
            "text": "Hi",
            "style": "parchment",
            "font": "serif",
            "size": "l",
            "align": "center",
        }
        self.assertEqual(message["object"]["data"], expected)
        self.assertEqual(await self.note_data(), expected)

    async def test_changed_text_comes_back_rendered(self):
        socket = await self.join()

        await socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {"data": {"text": "**Found** it"}},
            }
        )

        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["html"], "<p><strong>Found</strong> it</p>")

    async def test_html_cannot_be_written(self):
        socket = await self.join()

        await socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {"html": "<script>alert(1)</script>"},
            }
        )

        self.assertEqual((await socket.receive_json_from())["type"], "error")

    async def test_unknown_look_is_refused(self):
        socket = await self.join()

        await socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {"data": {"font": "wingdings"}},
            }
        )

        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "error")
        self.assertEqual(await self.note_data(), {"text": "Hi"})

    async def test_new_note_may_bring_its_look(self):
        socket = await self.join()

        await socket.send_json_to(
            {
                "type": "object.create",
                "kind": "note",
                "x": 0,
                "y": 0,
                "data": {"text": "", "style": "hologram"},
            }
        )

        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["style"], "hologram")

    async def test_new_note_with_unknown_look_is_refused(self):
        socket = await self.join()

        await socket.send_json_to(
            {"type": "object.create", "kind": "note", "data": {"size": "huge"}}
        )

        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "error")
        count = await database_sync_to_async(
            TableObject.objects.filter(kind="note").count
        )()
        self.assertEqual(count, 1)
