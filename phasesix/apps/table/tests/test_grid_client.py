"""The client's snapping rules in ``objects/grid.js``, run with plain node.

The module has no DOM dependencies, so node imports it directly; without node these tests
are skipped.
"""

import json
import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

JS = Path(__file__).resolve().parents[1] / "static/table/js"
NODE = shutil.which("node")

# Table 18's second battlemap: an image on the map layer at a fractional position.
IMAGE_MAP = {
    "id": "image",
    "kind": "image",
    "layer": "map",
    "x": -623.15,
    "y": 1201.03,
    "width": 2242.6,
    "height": 1674.48,
    "rotation": 0,
    "z": 33,
    "data": {"grid": {"size": 64, "offsetX": 0, "offsetY": 0, "snap": True}},
}
# The scene below it, without a grid.
SCENE = {
    "id": "scene",
    "kind": "map",
    "layer": "map",
    "x": -1024,
    "y": -683,
    "width": 2048,
    "height": 1365,
    "rotation": 0,
    "z": 0,
    "data": {"grid": {"size": 64, "enabled": False}},
}
TOKEN = {
    "id": "token",
    "kind": "token",
    "layer": "tokens",
    "x": -183.04,
    "y": 1309.13,
    "width": 64,
    "height": 64,
    "rotation": 0,
    "z": 26,
    "data": {},
}


def with_grid(map_object, **grid):
    return {
        **map_object,
        "data": {"grid": {**map_object["data"]["grid"], **grid}},
    }


@skipUnless(NODE, "node is not installed, so the client's grid.js can't run")
class ClientSnapTestCase(SimpleTestCase):
    def run_grid(self, expression, **values):
        """The JSON value of ``expression``, with grid.js imported as ``grid`` and the
        keyword arguments as ``values``."""
        script = (
            f"import * as grid from {json.dumps((JS / 'objects/grid.js').as_uri())};\n"
            f"const values = {json.dumps(values)};\n"
            f"process.stdout.write(JSON.stringify({expression}));\n"
        )
        result = subprocess.run(
            [NODE, "--input-type=module", "--eval", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return json.loads(result.stdout)

    def local(self, map_object, point):
        """``point`` in the map's own frame."""
        return self.run_grid(
            "grid.toLocal(values.map, values.point.x, values.point.y)",
            map=map_object,
            point=point,
        )

    def assertInCell(self, map_object, centre, column, row):
        local = self.local(map_object, centre)
        grid = map_object["data"]["grid"]
        size = grid["size"]
        self.assertAlmostEqual(
            local["x"], grid.get("offsetX", 0) + (column + 0.5) * size, places=6
        )
        self.assertAlmostEqual(
            local["y"], grid.get("offsetY", 0) + (row + 0.5) * size, places=6
        )


class SnapMoveTests(ClientSnapTestCase):
    def snap_move(self, objects, box, moved=TOKEN):
        return self.run_grid(
            "grid.snapMove(values.objects, values.moved, values.box)",
            objects=objects,
            moved=moved,
            box=box,
        )

    def test_a_token_moved_on_a_snapping_map_snaps_for_everyone(self):
        box = {**TOKEN, "x": -183.04, "y": 1309.13}
        snapped = self.snap_move([SCENE, IMAGE_MAP, TOKEN], box)

        # No personal preference is asked: the map alone decides.
        self.assertInCell(
            IMAGE_MAP, {"x": snapped["x"] + 32, "y": snapped["y"] + 32}, 7, 2
        )

    def test_a_map_that_does_not_snap_lets_nothing_snap(self):
        image = with_grid(IMAGE_MAP, snap=False)
        box = {**TOKEN, "x": -183.04, "y": 1309.13}

        self.assertIsNone(self.snap_move([SCENE, image, TOKEN], box))

    def test_the_topmost_battlemap_decides(self):
        above = {**with_grid(IMAGE_MAP, snap=False), "id": "above", "z": 40}
        box = {**TOKEN, "x": -183.04, "y": 1309.13}

        self.assertIsNone(self.snap_move([IMAGE_MAP, above, TOKEN], box))

    def test_off_every_gridded_map_nothing_snaps(self):
        box = {**TOKEN, "x": 100.3, "y": 50.7}

        self.assertIsNone(self.snap_move([SCENE, IMAGE_MAP, TOKEN], box))

    def test_battlemaps_themselves_never_snap(self):
        box = {**IMAGE_MAP, "x": -600.5}

        self.assertIsNone(self.snap_move([IMAGE_MAP], box, moved=IMAGE_MAP))


class SnapDropTests(ClientSnapTestCase):
    def snap_drop(self, objects, at):
        return self.run_grid(
            "grid.snapDrop(values.objects, values.at)", objects=objects, at=at
        )

    def test_a_dropped_token_lands_in_the_cell_under_the_drop_point(self):
        # Local (472.65, 149.17): column 7, row 2.
        centre = self.snap_drop([SCENE, IMAGE_MAP], {"x": -150.5, "y": 1350.2})

        self.assertInCell(IMAGE_MAP, centre, 7, 2)

    def test_offsets_and_rotation_are_followed(self):
        turned = {
            **with_grid(IMAGE_MAP, offsetX=10, offsetY=20),
            "x": 0,
            "y": 0,
            "width": 640,
            "height": 320,
            "rotation": 90,
        }
        # The local point (150, 100) in world coordinates.
        at = self.run_grid("grid.toWorld(values.map, 150, 100)", map=turned)

        centre = self.snap_drop([turned], at)

        self.assertInCell(turned, centre, 2, 1)

    def test_nothing_snaps_where_the_map_does_not_snap(self):
        image = with_grid(IMAGE_MAP, snap=False)

        self.assertIsNone(self.snap_drop([image], {"x": -150.5, "y": 1350.2}))

    def test_nothing_snaps_off_every_gridded_map(self):
        self.assertIsNone(self.snap_drop([SCENE, IMAGE_MAP], {"x": 0, "y": 0}))

    def test_a_cell_whose_centre_lies_off_the_map_is_left_alone(self):
        # 2242.6 px wide: the 36th column (from 2240) is cut off after 2.6 px.
        at = {"x": IMAGE_MAP["x"] + 2241, "y": IMAGE_MAP["y"] + 100}

        self.assertIsNone(self.snap_drop([IMAGE_MAP], at))


class NoPersonalSnapSwitchTests(SimpleTestCase):
    """Snapping has no per-user switch any more: the battlemap decides for everyone."""

    def test_the_client_keeps_no_snap_preference(self):
        for name in ("Table.js", "Hud.js", "Transformer.js", "StepArrows.js"):
            with self.subTest(name):
                source = (JS / name).read_text()
                self.assertNotIn("table.snap", source)
                self.assertNotIn("snapEnabled", source)
                self.assertNotIn("table-hud__snap", source)
