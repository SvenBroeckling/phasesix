"""Creators of the table objects drawn or placed by hand: notes, GM info,
paths and dice.

A note is sized for its text like the notes the adventure picker adds
(``plot_items.note_height``); a text label (``style`` label) gets a box
around its text (``protocol.label_size``). GM info is a pin of a fixed size; the server
keeps it hidden (``operations.gminfo_patch``). A path's ``nodes`` give its
shape in cells of the table grid or in px; the shape keeps its proportions
and its box's top-left corner goes to ``position`` like any object's. A die
is a square of ``protocol.DIE_SIZE``. All are made with
``operations.create_object``, which checks their data like the websocket.
"""

import math

from django.core.exceptions import ValidationError

from apps.knowledge.kinds.table_creators import Creator, centred, register
from apps.knowledge.kinds.tables import (
    DATA_KEYS,
    DICE_RULE,
    DIE_BASICS,
    DIE_SET_AND_ROLL,
    DIE_SIDES_TEXT,
    choices,
    die_sides,
    die_value,
)
from apps.table import operations, protocol
from apps.table.dice import SKINS as DICE_SKINS
from apps.table.models import TableObject
from apps.table.path_styles import PATH_MARKERS, PATH_STYLES
from apps.table.plot_items import MAX_NOTE_CHARACTERS, NOTE_WIDTH, note_height
from apps.table.protocol import MAX_COORDINATE
from apps.table.table_settings import COLOR_RE, grid_defaults


def _choice(fields, name, values):
    value = fields[name]
    if value not in values:
        raise ValidationError(f"{name}: one of {choices(values)}")
    return value


def _color(fields):
    value = fields["color"]
    if not isinstance(value, str) or not COLOR_RE.fullmatch(value):
        raise ValidationError("color: expected a colour like #1a2b3c")
    return value


@register
class NoteCreator(Creator):
    kind = TableObject.KIND_NOTE
    description = (
        "A note with a Markdown text, sized to fit it. Its look is optional; "
        "without one it is a sticky note."
    )
    fields = {
        "text": f"The Markdown text, up to {MAX_NOTE_CHARACTERS} characters.",
        **{
            name: f"{hint[0].upper()}{hint[1:]}."
            for name, hint in DATA_KEYS[TableObject.KIND_NOTE].items()
            if name != "text"
        },
    }

    def text(self, fields):
        text = fields.get("text", "")
        if not isinstance(text, str):
            raise ValidationError("text: expected a string")
        if len(text) > MAX_NOTE_CHARACTERS:
            raise ValidationError(f"text: at most {MAX_NOTE_CHARACTERS} characters")
        return text.strip()

    def size(self, table, fields, position):
        if fields.get("style") == protocol.NOTE_LABEL:
            size = (
                _choice(fields, "size", protocol.NOTE_SIZES)
                if "size" in fields
                else None
            )
            return protocol.label_size(self.text(fields), size)
        return NOTE_WIDTH, note_height(self.text(fields))

    def create(self, table, user, fields, values):
        data = {"text": self.text(fields)}
        for name, options in (
            ("style", protocol.NOTE_STYLES),
            ("font", protocol.NOTE_FONTS),
            ("size", protocol.NOTE_SIZES),
            ("align", protocol.NOTE_ALIGNS),
            ("ink", protocol.NOTE_INKS),
        ):
            if name in fields:
                data[name] = _choice(fields, name, options)
        if "color" in fields:
            data["color"] = _color(fields)
        return operations.create_object(
            table, user, self.kind, {**values, "data": data}
        )


@register
class GmInfoCreator(Creator):
    kind = TableObject.KIND_GMINFO
    description = (
        "GM info: text only the game master sees, such as secrets, background, "
        "scene notes or reminders, as a pin with its name as the heading; a "
        "click opens its text. Leave out hidden: it is always hidden from the "
        "players, and its document doesn't take hidden either. It lies on the "
        "objects layer and marks the centre of its box."
    )
    fields = {
        "text": f"The Markdown text, up to {protocol.GMINFO_MAX_TEXT} characters.",
        "icon": f"Its sigil: {choices(protocol.GMINFO_ICONS)} (default info).",
        "section": "true makes it the heading of a part of the table, such as a "
        "chapter or a map, that stays readable zoomed out (default false).",
    }

    def size(self, table, fields, position):
        return protocol.GMINFO_SIZE, protocol.GMINFO_SIZE

    def create(self, table, user, fields, values):
        text = fields.get("text", "")
        if not isinstance(text, str):
            raise ValidationError("text: expected a string")
        if len(text) > protocol.GMINFO_MAX_TEXT:
            raise ValidationError(
                f"text: at most {protocol.GMINFO_MAX_TEXT} characters"
            )
        data = {"text": text.strip()}
        if "icon" in fields:
            data["icon"] = _choice(fields, "icon", protocol.GMINFO_ICONS)
        if "section" in fields:
            if not isinstance(fields["section"], bool):
                raise ValidationError("section: expected true or false")
            data["section"] = fields["section"]
        # The operation takes the anchor (the box's centre), like for tokens.
        return operations.create_object(
            table, user, self.kind, {**centred(values), "data": data}
        )


def _coordinate(name, value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{name}: expected a number")
    if not math.isfinite(value) or abs(value) > MAX_COORDINATE:
        raise ValidationError(
            f"{name}: must be from {-MAX_COORDINATE} to {MAX_COORDINATE}"
        )
    return float(value)


def auto_handles(points, index, closed):
    """The ``in``/``out`` handles the client's pen tool gives a smooth node.

    The tangent runs from the previous to the next node, a third of the way
    to each (``autoHandles`` in ``objects/pathGeometry.js``).
    """
    count = len(points)
    x, y = points[index]
    prev = points[index - 1] if index > 0 or (closed and count > 2) else None
    after = (
        points[(index + 1) % count]
        if index < count - 1 or (closed and count > 2)
        else None
    )
    start, end = prev or (x, y), after or (x, y)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy) or 1
    dx, dy = dx / length, dy / length

    def reach(other):
        return math.hypot(other[0] - x, other[1] - y) / 3 if other else 0

    back, ahead = reach(prev), reach(after)
    return (
        [-dx * back, -dy * back] if back else None,
        [dx * ahead, dy * ahead] if ahead else None,
    )


@register
class PathCreator(Creator):
    kind = TableObject.KIND_PATH
    description = (
        "A line or curve: a route, a river, a connection. Give its shape as "
        "nodes; position places the top-left corner of the box around them."
    )
    fields = {
        "nodes": f"{protocol.PATH_MIN_NODES} to {protocol.PATH_MAX_NODES} points, "
        'each {"col": c, "row": r} (cells of the table grid, fractions allowed) '
        'or {"x": px, "y": px}; only their distances count, so [{"col": 0, '
        '"row": 0}, {"col": 4, "row": 2}] is a line 4 cells right and 2 down.',
        "smooth": "true curves the line through the nodes (like the pen tool), "
        "false (default) draws straight segments.",
        "closed": "true joins the last node to the first (default false).",
        "style": f"{choices(PATH_STYLES)} (default solid).",
        "color": "A colour like #1a2b3c (default: the style's).",
        "width": "The line width in px, 1 to 80 (default: the style's).",
        "start": f"The start marker: {choices(PATH_MARKERS)} (default none).",
        "end": f"The end marker: {choices(PATH_MARKERS)} (default none).",
        "label": f"A text along the path, up to {protocol.PATH_MAX_LABEL} characters.",
        "label_side": f"{choices(protocol.PATH_LABEL_SIDES)} (default above).",
    }
    required = ("nodes",)

    def points(self, table, fields):
        """The nodes as ``(x, y)`` px, before they are moved into the box."""
        nodes = fields["nodes"]
        if not isinstance(nodes, list) or not (
            protocol.PATH_MIN_NODES <= len(nodes) <= protocol.PATH_MAX_NODES
        ):
            raise ValidationError(
                f"nodes: a list of {protocol.PATH_MIN_NODES} to "
                f"{protocol.PATH_MAX_NODES} points"
            )
        size = grid_defaults(table)["size"]
        points = []
        for number, node in enumerate(nodes):
            name = f"nodes[{number}]"
            if isinstance(node, dict) and set(node) == {"col", "row"}:
                point = (
                    _coordinate(f"{name}.col", node["col"]) * size,
                    _coordinate(f"{name}.row", node["row"]) * size,
                )
            elif isinstance(node, dict) and set(node) == {"x", "y"}:
                point = (
                    _coordinate(f"{name}.x", node["x"]),
                    _coordinate(f"{name}.y", node["y"]),
                )
            else:
                raise ValidationError(
                    f'{name}: expected {{"col": c, "row": r}} or {{"x": px, "y": px}}'
                )
            points.append(point)
        return points

    def flag(self, fields, name):
        value = fields.get(name, False)
        if not isinstance(value, bool):
            raise ValidationError(f"{name}: expected true or false")
        return value

    def shape(self, table, fields):
        """``(nodes, width, height)``: the nodes in px from the box's corner."""
        points = self.points(table, fields)
        closed = self.flag(fields, "closed")
        nodes = []
        for index, (x, y) in enumerate(points):
            handles = (
                auto_handles(points, index, closed)
                if self.flag(fields, "smooth")
                else (None, None)
            )
            nodes.append((x, y, *handles))
        # The curve stays inside its nodes and handles, so their box holds it.
        xs, ys = [], []
        for x, y, handle_in, handle_out in nodes:
            xs.append(x)
            ys.append(y)
            for handle in (handle_in, handle_out):
                if handle:
                    xs.append(x + handle[0])
                    ys.append(y + handle[1])
        left, top = min(xs), min(ys)
        smooth = self.flag(fields, "smooth")
        local = [
            {
                "x": round(x - left, 2),
                "y": round(y - top, 2),
                "in": [round(v, 2) for v in handle_in] if handle_in else None,
                "out": [round(v, 2) for v in handle_out] if handle_out else None,
                "type": "smooth" if smooth else "corner",
            }
            for x, y, handle_in, handle_out in nodes
        ]
        return local, max(max(xs) - left, 1), max(max(ys) - top, 1)

    def size(self, table, fields, position):
        _nodes, width, height = self.shape(table, fields)
        return width, height

    def create(self, table, user, fields, values):
        nodes, _width, _height = self.shape(table, fields)
        data = {"nodes": nodes, "closed": self.flag(fields, "closed")}
        for name, options in (
            ("style", PATH_STYLES),
            ("start", PATH_MARKERS),
            ("end", PATH_MARKERS),
            ("label_side", protocol.PATH_LABEL_SIDES),
        ):
            if name in fields:
                data[name] = _choice(fields, name, options)
        if "color" in fields:
            data["color"] = _color(fields)
        if "width" in fields:
            data["width"] = fields["width"]
        if "label" in fields:
            if not isinstance(fields["label"], str):
                raise ValidationError("label: expected a string")
            if len(fields["label"]) > protocol.PATH_MAX_LABEL:
                raise ValidationError(
                    f"label: at most {protocol.PATH_MAX_LABEL} characters"
                )
            data["label"] = fields["label"]
        return operations.create_object(
            table, user, self.kind, {**values, "data": data}
        )


@register
class DieCreator(Creator):
    kind = TableObject.KIND_DIE
    description = (
        f"{DIE_BASICS} It is a square of {protocol.DIE_SIZE} px whose top-left "
        f"corner goes to position. {DIE_SET_AND_ROLL} {DICE_RULE}"
    )
    fields = {
        "sides": f"The number of sides: {DIE_SIDES_TEXT} (default "
        f"{protocol.DIE_DEFAULT_SIDES}).",
        "value": "The value it shows, a whole number from 1 to its sides "
        "(default: its highest).",
        "skin": f"Its dice skin (default: your own dice skin): {choices(DICE_SKINS)}.",
    }

    def size(self, table, fields, position):
        return protocol.DIE_SIZE, protocol.DIE_SIZE

    def create(self, table, user, fields, values):
        data = {}
        sides = protocol.DIE_DEFAULT_SIDES
        if "sides" in fields:
            sides = data["sides"] = die_sides("sides", fields["sides"])
        if "value" in fields:
            data["value"] = die_value("value", fields["value"], sides)
        if "skin" in fields:
            data["skin"] = _choice(fields, "skin", DICE_SKINS)
        # The operation takes the centre, like for tokens.
        return operations.create_object(
            table, user, self.kind, {**centred(values), "data": data}
        )
