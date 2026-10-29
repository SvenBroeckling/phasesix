"""Where a new table object goes: the ``position`` an LLM gives, as a box.

Positions are top-left corners. The LLM gives one of:

- ``"auto"`` (the default): the nearest free spot (``placement.place_free``)
  around the start view's centre, else around the middle of the table's
  objects, else around 0, 0;
- ``{"x": px, "y": px}``: the top-left corner in world px;
- ``{"col": c, "row": r}``: the top-left corner at a cell of the table grid,
  whose cells are ``grid_defaults.size`` px with cell 0, 0 at x 0, y 0;
- ``{"near": "<object id>"}``: the nearest free spot right of that object
  (or around it, when the right is taken);
- ``{"on": "<map id>", "col": c, "row": r}``: the top-left corner at a cell
  of that battlemap's own grid, turned with the map.

``parse_position`` checks the value without the database; ``table_box``,
``cell_box`` and ``map_cell_box`` turn a parsed position into a box
``{x, y, width, height, rotation}`` (px, rounded to 2 decimals like the
client), and ``place`` does that for a table. ``auto`` and ``near`` lock the
table row (``place_free``), so ``place`` runs inside the write's transaction.
``grid_under`` tells a token or prop creator the grid it lands on.
"""

import math
import uuid

from django.core.exceptions import ValidationError

from apps.table import placement, protocol
from apps.table.models import TableObject
from apps.table.protocol import MAX_COORDINATE
from apps.table.table_settings import grid_defaults, start_view

AUTO = "auto"
POSITION_HINT = (
    'Where the object goes, by its top-left corner: "auto" (default, a free '
    'spot near the start view), {"x": px, "y": px}, {"col": c, "row": r} (a '
    'cell of the table grid), {"near": "<object id>"} (a free spot next to '
    'that object) or {"on": "<map id>", "col": c, "row": r} (a cell of that '
    "battlemap's grid)."
)
SHAPES = (
    frozenset({"x", "y"}),
    frozenset({"col", "row"}),
    frozenset({"near"}),
    frozenset({"on", "col", "row"}),
)


def _number(name, value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"position.{name}: expected a number")
    if not math.isfinite(value) or abs(value) > MAX_COORDINATE:
        raise ValidationError(
            f"position.{name}: must be from {-MAX_COORDINATE} to {MAX_COORDINATE}"
        )
    return float(value)


def _cell(name, value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"position.{name}: expected an integer cell number")
    if abs(value) > MAX_COORDINATE:
        raise ValidationError(f"position.{name}: too far away")
    return value


def object_id(name, value):
    """``value`` as a table object's UUID; raise a ``ValidationError`` naming ``name``."""
    if isinstance(value, str):
        try:
            return uuid.UUID(value)
        except ValueError:
            pass
    raise ValidationError(f"{name}: expected an object id")


def parse_position(value):
    """The checked ``position``: ``"auto"`` or a dict of one of the shapes above."""
    if value is None or value == AUTO:
        return AUTO
    if not isinstance(value, dict) or frozenset(value) not in SHAPES:
        raise ValidationError(f"position: {POSITION_HINT}")
    parsed = {}
    for name, item in value.items():
        if name in ("x", "y"):
            parsed[name] = _number(name, item)
        elif name in ("col", "row"):
            parsed[name] = _cell(name, item)
        else:
            parsed[name] = object_id(f"position.{name}", item)
    return parsed


def _box(x, y, width, height, rotation=0.0):
    if not (
        -MAX_COORDINATE <= x <= MAX_COORDINATE - width
        and -MAX_COORDINATE <= y <= MAX_COORDINATE - height
    ):
        raise ValidationError(
            f"position: the object must lie within ±{MAX_COORDINATE} px"
        )
    return {
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "rotation": round(rotation, 2),
    }


def cell_box(grid_size, col, row, width, height):
    """The box with its top-left corner at cell ``col``, ``row`` of the table grid."""
    return _box(col * grid_size, row * grid_size, width, height)


def map_cell_box(battlemap, col, row, width, height):
    """The box with its top-left corner at a cell of ``battlemap``'s grid.

    The cell is counted in the map's own frame (unrotated, origin top left,
    after the grid's offset) like the table's grid rule; the box is turned
    with the map. The cell must lie on the map and the map needs a grid.
    """
    size = protocol._grid_size(battlemap)
    if size is None:
        raise ValidationError("position.on: that map has no grid")
    offset_x, offset_y = protocol._grid_offsets(battlemap, size)
    left, top = offset_x + col * size, offset_y + row * size
    if not (
        col >= 0 and row >= 0 and left < battlemap.width and top < battlemap.height
    ):
        columns = max(0, math.ceil((battlemap.width - offset_x) / size))
        rows = max(0, math.ceil((battlemap.height - offset_y) / size))
        raise ValidationError(
            f"position: the map has cells col 0..{columns - 1}, row 0..{rows - 1}"
        )
    cx, cy = protocol._to_world(battlemap, left + width / 2, top + height / 2)
    return _box(cx - width / 2, cy - height / 2, width, height, battlemap.rotation)


def content_centre(boxes):
    """The middle of the bounds of ``boxes`` (min_x, min_y, max_x, max_y), or None."""
    if not boxes:
        return None
    return (
        (min(b[0] for b in boxes) + max(b[2] for b in boxes)) / 2,
        (min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2,
    )


def table_box(position, width, height, *, grid_size, view=None, boxes=(), near=None):
    """The box of a parsed ``position`` without the database, or a wish for ``auto``.

    ``view`` is the table's start view, ``boxes`` the bounds of its objects
    and ``near`` the object named by ``near``. Returns ``(box, free)``:
    ``free`` says the box is only the preferred spot, to be moved to the
    nearest free one (``placement.free_position``). ``on`` positions are
    not handled here (``map_cell_box``).
    """
    if position == AUTO:
        centre = (view["x"], view["y"]) if view else content_centre(boxes)
        cx, cy = centre or (0.0, 0.0)
        return _box(cx - width / 2, cy - height / 2, width, height), True
    if "near" in position:
        left, top, right, _bottom = placement.bounds(
            near.x, near.y, near.width, near.height, near.rotation
        )
        x = min(right + placement.MARGIN, MAX_COORDINATE - width)
        return _box(x, top, width, height), True
    if "x" in position:
        return _box(position["x"], position["y"], width, height), False
    return cell_box(grid_size, position["col"], position["row"], width, height), False


def _table_object(table, pk, name):
    obj = table.tableobject_set.filter(pk=pk).first()
    if obj is None:
        raise ValidationError(f"position.{name}: no object {pk} on this table")
    return obj


def grid_under(table, position):
    """The cell size (px) of the battlemap a parsed ``position`` lands on, or ``None``.

    For ``on`` it is that map's grid; for ``x``/``y`` and ``col``/``row``
    the grid of the topmost gridded map under the corner
    (``protocol.grid_cell_at``, the table's drop rule). ``auto`` and
    ``near`` find their spot only when placed, so they have none.
    """
    if position == AUTO or "near" in position:
        return None
    if "on" in position:
        return protocol._grid_size(_table_object(table, position["on"], "on"))
    if "x" in position:
        x, y = position["x"], position["y"]
    else:
        size = grid_defaults(table)["size"]
        x, y = position["col"] * size, position["row"] * size
    return protocol.grid_cell_at(table, x, y)


def place(table, position, width, height):
    """The box for a new ``width`` × ``height`` object at a parsed ``position``."""
    if isinstance(position, dict) and "on" in position:
        battlemap = _table_object(table, position["on"], "on")
        if battlemap.layer != TableObject.LAYER_MAP:
            raise ValidationError("position.on: that object is not on the map layer")
        return map_cell_box(battlemap, position["col"], position["row"], width, height)
    near = None
    if isinstance(position, dict) and "near" in position:
        near = _table_object(table, position["near"], "near")
    view = start_view(table)
    boxes = ()
    if position == AUTO and view is None:
        boxes = [
            placement.bounds(*values)
            for values in table.tableobject_set.values_list(
                "x", "y", "width", "height", "rotation"
            )
        ]
    box, free = table_box(
        position,
        width,
        height,
        grid_size=grid_defaults(table)["size"],
        view=view,
        boxes=boxes,
        near=near,
    )
    if free:
        x, y = placement.place_free(table, box["x"], box["y"], width, height)
        box = _box(x, y, width, height)
    return box
