"""Fog of war on image battlemaps: the explored mask and what reveals it.

A battlemap's ``data.fog`` ``{enabled, range, style}`` holds its settings
(checked by ``protocol.clean_fog``): fog is on only with ``enabled: true``,
``range`` is the reveal range in the grid's unit (missing: 6 cells), and
``style`` the look of the unexplored fog (missing: ``plain``). Fog applies
where the map is the battlemap at a point (``protocol.battlemap_at``).

The explored part is ``TableObject.fog_explored``, which only the server
writes: a ``Mask`` of ``cols × rows`` samples over the map's local,
unrotated frame, the long side ``SAMPLES`` samples. Sample (c, r) covers
local ``[c * width / cols, (c + 1) * width / cols)`` and likewise down, so a
resized map stretches its mask and stays aligned. It is stored as a header
(cols, rows) followed by the zlib-compressed bitmask, so ``wire`` turns it
into the clients' format without unpacking it.

Player character tokens reveal (``reveals``): the capsule they swept, with
the reveal range plus half their width as radius. ``operations`` calls the
reveals when such a token is placed or moved, when fog is switched on or its
range grows (``newly_revealing``), and on a reset.
"""

import base64
import math
import struct
import zlib

from django.db.models import Q

from apps.table import protocol
from apps.table.models import TableObject

# Samples along the long side of a map's mask.
SAMPLES = 256
# The reveal range without ``data.fog.range``, in cells of the map's grid.
DEFAULT_RANGE_CELLS = 6
# ``fog_explored`` starts with the mask's cols and rows.
HEADER = struct.Struct(">HH")
# The tokens that reveal: tokens of player characters (NPCs have no campaign).
PC_TOKENS = Q(kind=TableObject.KIND_TOKEN, character__campaign__isnull=False)


def wire(stored):
    """``fog_explored`` as clients get it: ``{cols, rows, explored}`` or None.

    ``explored`` is the bitmask (row-major, bit i in byte i >> 3 at position
    i & 7, 1 = explored), zlib-compressed and base64-encoded. None while
    nothing is explored.
    """
    stored = bytes(stored or b"")
    if not stored:
        return None
    cols, rows = HEADER.unpack_from(stored)
    explored = base64.b64encode(stored[HEADER.size :]).decode("ascii")
    return {"cols": cols, "rows": rows, "explored": explored}


class Mask:
    """The explored samples of a map: bit ``row * cols + col`` of ``bits``."""

    def __init__(self, cols, rows, bits=0):
        self.cols, self.rows, self.bits = cols, rows, bits

    @classmethod
    def for_box(cls, width, height):
        """An empty mask for a map of ``width`` × ``height``, the long side ``SAMPLES``."""
        long_side = max(width, height)

        def samples(side):
            # Rounded first, so the long side is exactly SAMPLES.
            return max(1, math.ceil(round(SAMPLES * side / long_side, 6)))

        return cls(samples(width), samples(height))

    @classmethod
    def of(cls, battlemap):
        """The mask of ``battlemap``; an empty one for its box if nothing is explored."""
        stored = bytes(battlemap.fog_explored or b"")
        if not stored:
            return cls.for_box(battlemap.width, battlemap.height)
        cols, rows = HEADER.unpack_from(stored)
        bits = int.from_bytes(zlib.decompress(stored[HEADER.size :]), "little")
        return cls(cols, rows, bits)

    def encode(self):
        """The stored form (see the module docstring); empty while nothing is explored."""
        if not self.bits:
            return b""
        data = self.bits.to_bytes((self.cols * self.rows + 7) // 8, "little")
        return HEADER.pack(self.cols, self.rows) + zlib.compress(data)

    def explored_at(self, battlemap, x, y):
        """Whether the sample of ``battlemap`` under world point x/y is explored.

        A point off the map is unexplored.
        """
        local_x, local_y = protocol._to_local(battlemap, x, y)
        if not (0 <= local_x <= battlemap.width and 0 <= local_y <= battlemap.height):
            return False
        col = min(self.cols - 1, int(local_x * self.cols / battlemap.width))
        row = min(self.rows - 1, int(local_y * self.rows / battlemap.height))
        return bool(self.bits >> (row * self.cols + col) & 1)

    def reveal(self, battlemap, start, end, radius):
        """Explore the samples within ``radius`` of the segment ``start``–``end``.

        ``start`` and ``end`` are world points, ``radius`` is in world px; a
        sample counts by its centre. Returns whether anything new was
        explored.
        """
        ax, ay = protocol._to_local(battlemap, *start)
        bx, by = protocol._to_local(battlemap, *end)
        # Local px per sample.
        step_x = battlemap.width / self.cols
        step_y = battlemap.height / self.rows
        top = max(0, math.ceil((min(ay, by) - radius) / step_y - 0.5))
        bottom = min(self.rows - 1, math.floor((max(ay, by) + radius) / step_y - 0.5))
        bits = self.bits
        for row in range(top, bottom + 1):
            span = _capsule_span(ax, ay, bx, by, radius, (row + 0.5) * step_y)
            if span is None:
                continue
            first = max(0, math.ceil(span[0] / step_x - 0.5))
            last = min(self.cols - 1, math.floor(span[1] / step_x - 0.5))
            if first <= last:
                run = (1 << (last - first + 1)) - 1
                bits |= run << (row * self.cols + first)
        changed = bits != self.bits
        self.bits = bits
        return changed


def _capsule_span(ax, ay, bx, by, radius, y):
    """The x range where the line at height ``y`` crosses the capsule, or None.

    The capsule is the segment a–b widened by ``radius``: its end discs and
    the rectangle between them. It is convex, so the line crosses it in one
    range, the union of the ranges of its parts.
    """
    lows, highs = [], []
    for px, py in ((ax, ay), (bx, by)):
        dy = y - py
        if abs(dy) <= radius:
            half = math.sqrt(radius * radius - dy * dy)
            lows.append(px - half)
            highs.append(px + half)
    length = math.hypot(bx - ax, by - ay)
    if length > 0:
        nx, ny = -(by - ay) / length * radius, (bx - ax) / length * radius
        corners = [
            (ax + nx, ay + ny),
            (bx + nx, by + ny),
            (bx - nx, by - ny),
            (ax - nx, ay - ny),
        ]
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1], strict=True):
            if not min(y1, y2) <= y <= max(y1, y2):
                continue
            if y1 == y2:
                lows.append(min(x1, x2))
                highs.append(max(x1, x2))
            else:
                x = x1 + (y - y1) / (y2 - y1) * (x2 - x1)
                lows.append(x)
                highs.append(x)
    if not lows:
        return None
    return min(lows), max(highs)


def fog_settings(battlemap):
    """``{enabled, range, style}`` of ``data.fog`` read leniently.

    ``range`` is None without a usable one (the default of 6 cells).
    """
    data = battlemap.data if isinstance(battlemap.data, dict) else {}
    fog = data.get("fog") if isinstance(data.get("fog"), dict) else {}
    value = fog.get("range")
    usable = (
        not isinstance(value, bool)
        and isinstance(value, int | float)
        and math.isfinite(value)
        and value > 0
    )
    style = fog.get("style")
    return {
        "enabled": fog.get("enabled") is True,
        "range": float(value) if usable else None,
        "style": style if style in protocol.FOG_STYLES else protocol.FOG_STYLES[0],
    }


def _grid_amount(battlemap):
    grid = battlemap.data.get("grid") if isinstance(battlemap.data, dict) else None
    try:
        return protocol.clean_amount((grid or {}).get("amount", 1))
    except protocol.ProtocolError:
        return 1


def range_cells(battlemap):
    """The reveal range in cells of the map's grid: ``range / grid.amount``."""
    value = fog_settings(battlemap)["range"]
    return DEFAULT_RANGE_CELLS if value is None else value / _grid_amount(battlemap)


def range_px(battlemap):
    """The reveal range in world px, or None without an enabled grid."""
    size = protocol._grid_size(battlemap)
    return None if size is None else range_cells(battlemap) * size


def is_active(battlemap):
    """Whether ``battlemap`` fogs: on the map layer, its grid on, fog on."""
    return (
        battlemap.layer == TableObject.LAYER_MAP
        and protocol._grid_size(battlemap) is not None
        and fog_settings(battlemap)["enabled"]
    )


def newly_revealing(before, after):
    """Whether a map changed from ``before`` (None: new) to ``after`` reveals around its tokens.

    That is when its fog became active (switched on, or its grid or the map
    layer made it a battlemap) or its range grew in cells. A move or resize
    alone reveals nothing.
    """
    if not is_active(after):
        return False
    if before is None or not is_active(before):
        return True
    return range_cells(after) > range_cells(before)


def reveals(token):
    """Whether ``token`` reveals fog: a visible token of a player character."""
    return (
        token.kind == TableObject.KIND_TOKEN
        and token.character_id is not None
        and not token.hidden
        and token.character.campaign_id is not None
    )


def centre(obj):
    return obj.x + obj.width / 2, obj.y + obj.height / 2


def fog_map_at(maps, x, y, exclude=None):
    """The battlemap at x/y when its fog is on, else None (``maps`` as for ``battlemap_at``)."""
    battlemap = protocol.battlemap_at(maps, x, y, exclude=exclude)
    if battlemap is None or not fog_settings(battlemap)["enabled"]:
        return None
    return battlemap


def reveal_present(battlemap):
    """Reveal around every visible PC token on ``battlemap``; whether it changed.

    A token is on the map when the map is the battlemap at its centre. The
    new mask goes into ``battlemap.fog_explored``; the caller saves it.
    """
    radius = range_px(battlemap)
    if radius is None:
        return False
    table = battlemap.table
    maps = [
        battlemap if obj.pk == battlemap.pk else obj
        for obj in protocol._battlemaps(table)
    ]
    mask = Mask.of(battlemap)
    changed = False
    tokens = table.tableobject_set.filter(PC_TOKENS, hidden=False)
    for token in tokens.only("x", "y", "width", "height"):
        point = centre(token)
        if protocol.battlemap_at(maps, *point) is battlemap:
            changed |= mask.reveal(battlemap, point, point, radius + token.width / 2)
    if changed:
        battlemap.fog_explored = mask.encode()
    return changed
