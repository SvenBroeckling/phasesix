"""Path objects: data validation, the style whitelist, GM creation, controller edits, previews."""

import re
from pathlib import Path
from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import translation

from apps.table import consumers, path_styles, protocol
from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
)

OBJECTS_JS = Path(__file__).resolve().parents[1] / "static/table/js/objects"
NODES = [
    {"x": 0, "y": 50, "in": None, "out": [40, -50], "type": "smooth"},
    {"x": 200, "y": 50, "in": [-40, 50], "out": None, "type": "corner"},
]


def registry_ids(filename, constant):
    """The top-level keys of ``export const <constant> = {...}`` in a client module."""
    source = (OBJECTS_JS / filename).read_text()
    match = re.search(
        rf"export const {constant} = \{{\n(.*?)\n\}};", source, flags=re.DOTALL
    )
    return re.findall(r'^  "?([\w-]+)"?: \{', match.group(1), flags=re.MULTILINE)


class PathStyleSyncTests(SimpleTestCase):
    def test_server_whitelists_match_the_client_registries(self):
        self.assertEqual(
            sorted(registry_ids("pathStyles.js", "PATH_STYLES")),
            sorted(path_styles.PATH_STYLES),
        )
        self.assertEqual(
            sorted(registry_ids("pathExtras.js", "PATH_MARKERS")),
            sorted(path_styles.PATH_MARKERS),
        )
        self.assertEqual(
            sorted(registry_ids("pathMotions.js", "PATH_MOTIONS")),
            sorted(path_styles.PATH_MOTIONS),
        )

    def test_the_built_in_line_styles_are_registered(self):
        for style in ("solid", "dashed", "dotted", "double"):
            self.assertIn(style, path_styles.PATH_STYLES)


class PathDataTests(SimpleTestCase):
    def test_defaults_fill_a_new_path(self):
        self.assertEqual(
            protocol.path_data({}, {"nodes": NODES}),
            {
                "nodes": NODES,
                "closed": False,
                "style": "solid",
                "opacity": 1.0,
                "start": "none",
                "end": "none",
                "label": "",
                "label_side": "above",
                "motion": "none",
                "motion_speed": 1.0,
            },
        )

    def test_motions_are_checked(self):
        data = protocol.path_data(
            {}, {"nodes": NODES, "motion": "trail", "motion_speed": 2}
        )
        self.assertEqual((data["motion"], data["motion_speed"]), ("trail", 2))

    def test_the_old_animate_flag_becomes_the_styles_own_motion(self):
        data = protocol.path_data({}, {"nodes": NODES, "animate": True})
        self.assertEqual(data["motion"], "own")
        self.assertNotIn("animate", data)
        # A chosen motion wins, and switching the flag off changes nothing.
        data = protocol.path_data(
            {}, {"nodes": NODES, "animate": True, "motion": "wave"}
        )
        self.assertEqual(data["motion"], "wave")
        self.assertEqual(
            protocol.path_data({}, {"nodes": NODES, "animate": False})["motion"], "none"
        )

    def test_nodes_are_completed_and_rounded(self):
        data = protocol.path_data(
            {}, {"nodes": [{"x": 1.23456, "y": 2}, {"x": 3, "y": 4, "out": [1, 2.005]}]}
        )
        self.assertEqual(
            data["nodes"],
            [
                {"x": 1.23, "y": 2.0, "in": None, "out": None, "type": "corner"},
                {"x": 3.0, "y": 4.0, "in": None, "out": [1.0, 2.0], "type": "corner"},
            ],
        )

    def test_patches_merge_over_the_current_data(self):
        current = protocol.path_data({}, {"nodes": NODES, "style": "dashed"})
        data = protocol.path_data(
            current,
            {"color": "#112233", "width": 12, "end": "arrow", "label": "To the crypt"},
        )
        self.assertEqual(
            (data["style"], data["color"], data["width"], data["end"], data["label"]),
            ("dashed", "#112233", 12.0, "arrow", "To the crypt"),
        )
        self.assertEqual(data["nodes"], NODES)

    def test_long_labels_are_cut(self):
        data = protocol.path_data({}, {"nodes": NODES, "label": "x" * 200})
        self.assertEqual(len(data["label"]), 120)

    def test_invalid_data_is_refused(self):
        node = {"x": 0, "y": 0}
        for data, error in (
            ([], "data must be an object"),
            ({}, "a path needs nodes"),
            ({"nodes": [node]}, "a path has 2 to 200 nodes"),
            ({"nodes": [node] * 201}, "a path has 2 to 200 nodes"),
            ({"nodes": "M0 0"}, "nodes must be a list"),
            ({"nodes": [node, {"x": 1}]}, "y must be a number"),
            ({"nodes": [node, {"x": 1, "y": 1, "z": 2}]}, "invalid path node"),
            ({"nodes": [node, {"x": 1, "y": 1, "in": [1]}]}, "invalid path node"),
            ({"nodes": [node, {"x": 1, "y": 2e6}]}, "y is out of range"),
            ({"nodes": [node, {"x": 1, "y": 1, "type": "sharp"}]}, "unknown type"),
            ({"nodes": [node, node], "style": "lasers"}, "unknown style"),
            ({"nodes": [node, node], "end": "skull"}, "unknown end"),
            ({"nodes": [node, node], "label_side": "left"}, "unknown label_side"),
            ({"nodes": [node, node], "color": "gold"}, "color must be a colour"),
            ({"nodes": [node, node], "width": 0}, "width is out of range"),
            ({"nodes": [node, node], "width": 81}, "width is out of range"),
            ({"nodes": [node, node], "spacing": 5}, "spacing is out of range"),
            ({"nodes": [node, node], "opacity": 0}, "opacity is out of range"),
            ({"nodes": [node, node], "closed": 1}, "closed must be true or false"),
            ({"nodes": [node, node], "label": 5}, "label must be text"),
            ({"nodes": [node, node], "shape": "line"}, "unknown path data shape"),
            ({"nodes": [node, node], "motion": "dance"}, "unknown motion"),
            ({"nodes": [node, node], "motion": None}, "unknown motion"),
            (
                {"nodes": [node, node], "motion_speed": 0.1},
                "motion_speed is out of range",
            ),
            (
                {"nodes": [node, node], "motion_speed": 5},
                "motion_speed is out of range",
            ),
            (
                {"nodes": [node, node], "animate": "yes"},
                "animate must be true or false",
            ),
        ):
            with self.subTest(data=data), translation.override("en"):
                with self.assertRaisesMessage(protocol.ProtocolError, error):
                    protocol.path_data({}, data)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PathSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        socket.state = await socket.receive_json_from()
        return socket

    async def create(self, socket, **fields):
        await socket.send_json_to({"type": "object.create", "kind": "path", **fields})
        return await socket.receive_json_from()

    def make(self, **fields):
        defaults = {
            "table": self.table,
            "kind": "path",
            "layer": "objects",
            "width": 200,
            "height": 100,
            "data": protocol.path_data({}, {"nodes": NODES}),
        }
        return TableObject.objects.create(**{**defaults, **fields})

    async def update(self, socket, obj, patch):
        await socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )
        return await socket.receive_json_from()

    async def test_gm_creates_paths(self):
        gm = await self.join(self.gm)
        message = await self.create(
            gm,
            x=10,
            y=20,
            width=200,
            height=100,
            data={"nodes": NODES, "style": "dotted"},
        )
        path = message["object"]
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            (path["kind"], path["layer"], path["x"], path["width"]),
            ("path", "objects", 10, 200),
        )
        self.assertEqual(path["data"]["style"], "dotted")
        self.assertEqual(path["data"]["nodes"], NODES)
        # Any layer, like other objects.
        message = await self.create(gm, layer="map", data={"nodes": NODES})
        self.assertEqual(message["object"]["layer"], "map")

    async def test_invalid_paths_are_refused(self):
        gm = await self.join(self.gm)
        for fields, error in (
            ({}, "a path needs nodes"),
            ({"data": {"nodes": NODES, "style": "lasers"}}, "unknown style"),
            ({"data": {"nodes": NODES, "text": "hi"}}, "unknown path data text"),
        ):
            with self.subTest(fields=fields):
                message = await self.create(gm, **fields)
                self.assertEqual(message, {"type": "error", "message": error})
        self.assertFalse(await database_sync_to_async(TableObject.objects.exists)())

    async def test_players_create_no_paths(self):
        player = await self.join(self.player)
        message = await self.create(player, data={"nodes": NODES})
        self.assertEqual(
            message, {"type": "error", "message": "only the game master may do this"}
        )

    async def test_controllers_edit_their_paths(self):
        def setup():
            mine = self.make(name="Route")
            mine.controlled_by.add(self.player)
            locked = self.make(locked=True)
            locked.controlled_by.add(self.player)
            theirs = self.make()
            return mine, locked, theirs

        mine, locked, theirs = await database_sync_to_async(setup)()
        player = await self.join(self.player)
        moved = [{**NODES[0], "x": 10}, NODES[1], {"x": 300, "y": 0}]
        message = await self.update(
            player,
            mine,
            {
                "name": "Shortcut",
                "x": 5,
                "width": 300,
                "data": {"nodes": moved, "style": "dashed", "end": "arrow"},
            },
        )
        self.assertEqual(message["type"], "object.upserted")
        data = message["object"]["data"]
        self.assertEqual(
            (data["style"], data["end"], len(data["nodes"])), ("dashed", "arrow", 3)
        )
        self.assertEqual(message["object"]["name"], "Shortcut")
        for obj, patch, error in (
            (mine, {"hidden": True}, "not allowed to change hidden"),
            (mine, {"locked": True}, "not allowed to change locked"),
            (mine, {"data": {"nodes": []}}, "a path has 2 to 200 nodes"),
            (locked, {"data": {"style": "dotted"}}, "not allowed to move this object"),
            (theirs, {"x": 1}, "not allowed to move this object"),
        ):
            with self.subTest(patch=patch):
                message = await self.update(player, obj, patch)
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )

    async def test_gm_changes_any_path(self):
        path = await database_sync_to_async(self.make)()
        gm = await self.join(self.gm)
        message = await self.update(
            gm, path, {"locked": True, "data": {"width": 20, "opacity": 0.5}}
        )
        self.assertEqual(
            (message["object"]["locked"], message["object"]["data"]["width"]),
            (True, 20.0),
        )
        self.assertEqual(message["object"]["data"]["nodes"], NODES)

    async def test_hidden_paths_never_reach_players(self):
        hidden = await database_sync_to_async(self.make)(hidden=True)
        shown = await database_sync_to_async(self.make)()
        player = await self.join(self.player)
        self.assertEqual(
            [obj["id"] for obj in player.state["objects"]], [str(shown.pk)]
        )
        gm = await self.join(self.gm)
        await self.update(gm, hidden, {"data": {"style": "dotted"}})
        self.assertTrue(await player.receive_nothing(timeout=0.2))

    async def test_previews_carry_a_paths_nodes(self):
        def setup():
            path = self.make()
            path.controlled_by.add(self.player)
            note = TableObject.objects.create(
                table=self.table, kind="note", width=50, height=50
            )
            note.controlled_by.add(self.player)
            return path, note

        path, note = await database_sync_to_async(setup)()
        gm = await self.join(self.gm)
        player = await self.join(self.player)
        moved = [{**NODES[0], "x": 12.345}, NODES[1]]
        await player.send_json_to(
            {
                "type": "object.preview",
                "id": str(path.pk),
                "patch": {"x": 3, "data": {"nodes": moved}},
            }
        )
        message = await gm.receive_json_from()
        self.assertEqual(message["type"], "object.preview")
        self.assertEqual(message["patch"]["x"], 3)
        self.assertEqual(message["patch"]["data"]["nodes"][0]["x"], 12.35)
        # Previews show, they never store.
        stored = await database_sync_to_async(TableObject.objects.get)(pk=path.pk)
        self.assertEqual(stored.data["nodes"], NODES)

        # Refusals answer every time (the throttle only thins out allowed previews).
        throttle = mock.patch.object(consumers, "PREVIEW_MIN_INTERVAL", 0)
        throttle.start()
        self.addCleanup(throttle.stop)
        for obj, patch, error in (
            (
                path,
                {"data": {"style": "dotted"}},
                "previews may only change a path's nodes",
            ),
            (path, {"data": {"nodes": [NODES[0]]}}, "a path has 2 to 200 nodes"),
            (note, {"data": {"nodes": NODES}}, "not allowed to change data"),
        ):
            with self.subTest(patch=patch):
                await player.send_json_to(
                    {"type": "object.preview", "id": str(obj.pk), "patch": patch}
                )
                message = await player.receive_json_from()
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )
        self.assertTrue(await gm.receive_nothing(timeout=0.2))
