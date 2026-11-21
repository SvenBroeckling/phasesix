import re
from pathlib import Path

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.test import (
    SimpleTestCase,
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
    return tuple(re.findall(r'^  "?(\w+)"?:', body, re.M))


class NoteDataTests(SimpleTestCase):
    def test_data_must_be_an_object(self):
        with self.assertRaises(ProtocolError):
            protocol.note_data(["style"])
        for patch in (
            {"style": "papyrus"},
            {"font": "comic"},
            {"size": "xxl"},
            {"style": None},
            {"ink": "gold"},
            {"ink": None},
            {"color": "red"},
            {"color": "#fff"},
            {"color": 16777215},
            {"color": "#ffeeaa; background: url(x)"},
            {"size": 3},
            {"align": "middle"},
            {"align": None},
            {"align": ["center"]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ProtocolError):
                protocol.note_data(patch)

    def test_server_lists_match_the_client(self):
        source = NOTE_STYLES_JS.read_text()

        self.assertEqual(js_keys(source, "NOTE_STYLES"), protocol.NOTE_STYLES)
        self.assertEqual(js_keys(source, "NOTE_FONTS"), protocol.NOTE_FONTS)
        self.assertEqual(js_keys(source, "NOTE_SIZES"), protocol.NOTE_SIZES)
        self.assertEqual(js_keys(source, "NOTE_ALIGNS"), protocol.NOTE_ALIGNS)
        self.assertEqual(js_keys(source, "NOTE_INKS"), protocol.NOTE_INKS)
        sizes = re.findall(
            r'^  "?(\w+)"?: \{ label: "[\w.]+", px: (\d+) \}', source, re.M
        )
        self.assertEqual({size: int(px) for size, px in sizes}, protocol.NOTE_SIZE_PX)
        # A label's own font, size and alignment, used where the note names none.
        label = re.search(r"^  label: \{ (.*) \},$", source, re.M).group(1)
        self.assertEqual(
            dict(re.findall(r'(font|size|align): "(\w+)"', label)),
            protocol.LABEL_DEFAULTS,
        )
        for patch in (
            {"text": "Hi", "style": "slate", "font": "chalk", "size": "xl"},
            {"text": "Hi", "color": "#ffeeaa"},
            {"color": None},
            {"text": "The Old Mill", "style": "label", "size": "4xl", "ink": "black"},
            *({"align": align} for align in protocol.NOTE_ALIGNS),
        ):
            with self.subTest(patch=patch):
                self.assertEqual(protocol.note_data(patch), patch)


class NoteHtmlTests(SimpleTestCase):
    def test_markdown_is_rendered_without_scripts_or_images(self):
        self.assertEqual(
            note_html("## Clue\n**bold** and *slanted*\nnext line\n\n- one\n- two"),
            "<h2>Clue</h2>\n<p><strong>bold</strong> and <em>slanted</em><br>\n"
            "next line</p>\n<ul>\n<li>one</li>\n<li>two</li>\n</ul>",
        )
        for text in (None, "", "  \n ", 42, ["**x**"], {"a": 1}):
            with self.subTest(text=text):
                self.assertEqual(note_html(text), "")

        html = note_html(
            "<script>alert(1)</script><b onclick='x()' style='color: red'>Hi</b>"
            "<iframe src='https://example.com'></iframe>"
            '![map](https://example.com/map.png) <img src="x.png">'
        )
        for snippet in ("<script", "<iframe", "onclick", "style", "<img", "example"):
            with self.subTest(snippet=snippet):
                self.assertNotIn(snippet, html)
        self.assertIn("<b>Hi</b>", html)

        html = note_html(
            "[map](https://example.com/map) [evil](javascript:alert(1)) "
            '<a href="JaVaScRiPt:alert(1)">evil</a>'
        )
        self.assertIn(
            '<a target="_blank" rel="noopener" href="https://example.com/map">map</a>',
            html,
        )
        self.assertNotIn("javascript", html.lower())

        note_markup._cached_render.cache_clear()
        note_html("*short*")
        note_html("*long*" + " word" * note_markup.CACHED_CHARACTERS)
        self.assertEqual(note_markup._cached_render.cache_info().currsize, 1)
        self.assertEqual(
            note_html("*long*" + " word" * note_markup.CACHED_CHARACTERS)[:22],
            "<p><em>long</em> word ",
        )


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
