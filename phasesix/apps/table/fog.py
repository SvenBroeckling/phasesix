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

An object whose centre lies in unexplored fog is ``fogged`` (``is_fogged``)
and never reaches players, like a hidden one, unless players already know
it: map-layer objects, player characters' and pets' tokens and everything a
player controls stay in sight. The fog hides only what the GM controls alone.

``fogged`` depends on other rows (the maps and their masks), so every
transaction that changes a fog input or works ``fogged`` out takes the
table's fog lock (``lock``) first, before any row lock: they happen one
after the other per table, and none computes from a state another is
changing. ``operations``
keeps the flag up to date with ``refresh_fogged``, for the objects in the
area a change touched.
"""

import base64
import math
import struct
import zlib

from django.db import connection
from django.db.models import Exists, F, OuterRef, Q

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
# The first key of a table's fog lock (``lock``); the second is the table's pk.
LOCK_NAMESPACE = 0x464F47


def lock(table):
    """Hold the fog lock of ``table`` until the transaction ends.

    A PostgreSQL advisory lock: it conflicts only with itself, so it blocks
    neither row locks nor the inserts of other objects. Take it first in
    every transaction that changes what is fogged (objects created, moved
    or deleted, a map's box, layer, ``z``, grid, fog or mask) or that works
    ``fogged`` out, before any row lock, so the order is always fog lock →
    object or map → the tokens a map carries. It may be taken again in the
    same transaction. Call it inside ``transaction.atomic()``: outside a
    transaction it would end with the statement.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s::integer, %s::integer)",
            [LOCK_NAMESPACE, table.pk],
        )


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
        # The bits as bytes, for lookups; made on the first one.
        self._bytes = None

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
        if self._bytes is None:
            self._bytes = self.bits.to_bytes((self.cols * self.rows + 7) // 8, "little")
        index = row * self.cols + col
        return bool(self._bytes[index >> 3] >> (index & 7) & 1)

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
        if changed:
            self.bits, self._bytes = bits, None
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


def is_pc_token(obj):
    """Whether ``obj`` is a player character's token: it is never fogged."""
    return (
        obj.kind == TableObject.KIND_TOKEN
        and obj.character_id is not None
        and obj.character.campaign_id is not None
    )


def reveals(token):
    """Whether ``token`` reveals fog: a visible token of a player character."""
    return not token.hidden and is_pc_token(token)


def centre(obj):
    return obj.x + obj.width / 2, obj.y + obj.height / 2


def area_of(*objects):
    """The world rectangle ``(left, top, right, bottom)`` around ``objects``' boxes."""
    xs, ys = zip(
        *(corner for obj in objects for corner in protocol._corners(obj)), strict=True
    )
    return min(xs), min(ys), max(xs), max(ys)


def carried_point(before, after, point):
    """World ``point`` on a map that changed from ``before`` to ``after``, kept
    at its relative place on the map (as the map carries its tokens)."""
    local_x, local_y = protocol._to_local(before, *point)
    return protocol._to_world(
        after,
        local_x * after.width / before.width,
        local_y * after.height / before.height,
    )


def changes_fog(before, after):
    """Whether a change of an object (on the map layer before or after) can
    change which objects are fogged: its layer, box, ``z`` (which map is on
    top), grid, fog settings or explored mask changed."""
    if TableObject.LAYER_MAP not in (before.layer, after.layer):
        return False

    def data(obj, key):
        return obj.data.get(key) if isinstance(obj.data, dict) else None

    return (
        before.layer != after.layer
        or before.z != after.z
        or protocol._box(before) != protocol._box(after)
        or any(data(before, key) != data(after, key) for key in ("grid", "fog"))
        or bytes(before.fog_explored or b"") != bytes(after.fog_explored or b"")
    )


class FogMaps:
    """A table's battlemaps with their fog, for many lookups in one operation.

    Each fog map's mask is decoded once, on its first lookup.
    """

    def __init__(self, table):
        self.maps = protocol._battlemaps(table)
        self.fog_ids = {obj.pk for obj in self.maps if fog_settings(obj)["enabled"]}
        self._masks = {}

    def fogged_at(self, x, y):
        """Whether world point x/y lies in unexplored fog of the battlemap there."""
        if not self.fog_ids:
            return False
        battlemap = protocol.battlemap_at(self.maps, x, y)
        if battlemap is None or battlemap.pk not in self.fog_ids:
            return False
        mask = self._masks.get(battlemap.pk)
        if mask is None:
            mask = self._masks[battlemap.pk] = Mask.of(battlemap)
        return not mask.explored_at(battlemap, x, y)


def is_fogged(table, obj, fog_maps=None):
    """Whether the fog hides ``obj``: its centre lies in unexplored fog of the
    battlemap there, and players don't know it already (no map-layer object,
    no PC, pet or PC vehicle token, no controllers). GM info is never fogged."""
    if (
        obj.layer == TableObject.LAYER_MAP
        or obj.kind == TableObject.KIND_GMINFO
        or obj.character_foe_id is not None
        or is_pc_token(obj)
        or (
            obj.character_vehicle_id is not None
            and obj.character_vehicle.character.campaign_id is not None
        )
    ):
        return False
    if not (fog_maps or FogMaps(table)).fogged_at(*centre(obj)):
        return False
    return not obj.controlled_by.exists()


def refresh_fogged(table, area=None):
    """Bring ``fogged`` up to date for the objects whose centre lies in ``area``.

    ``area`` is a world rectangle ``(left, top, right, bottom)`` (``area_of``),
    None for the whole table. Saves the changes; returns ``{pk: fogged}`` of
    the objects that changed. Map-layer objects and GM info (players never see
    it anyway) are left alone.
    """
    objects = table.tableobject_set.exclude(layer=TableObject.LAYER_MAP).exclude(
        kind=TableObject.KIND_GMINFO
    )
    if area is not None:
        left, top, right, bottom = area
        objects = objects.alias(
            cx=F("x") + F("width") / 2, cy=F("y") + F("height") / 2
        ).filter(cx__gte=left, cx__lte=right, cy__gte=top, cy__lte=bottom)
    fog_maps = FogMaps(table)
    if not fog_maps.fog_ids:
        # Without fog nothing is fogged: only stale flags change.
        objects = objects.filter(fogged=True)
    controllers = TableObject.controlled_by.through.objects.filter(
        tableobject_id=OuterRef("pk")
    )
    rows = objects.annotate(controlled=Exists(controllers)).values_list(
        "pk",
        "x",
        "y",
        "width",
        "height",
        "kind",
        "fogged",
        "character__campaign_id",
        "character_foe_id",
        "character_vehicle__character__campaign_id",
        "controlled",
    )
    changes = {}
    for (
        pk,
        x,
        y,
        width,
        height,
        kind,
        fogged,
        campaign_id,
        pet,
        vehicle_campaign_id,
        controlled,
    ) in rows:
        known = (
            controlled
            or pet is not None
            or vehicle_campaign_id is not None
            or (kind == TableObject.KIND_TOKEN and campaign_id is not None)
        )
        now = not known and fog_maps.fogged_at(x + width / 2, y + height / 2)
        if now != fogged:
            changes[pk] = now
    for value in (True, False):
        pks = [pk for pk, now in changes.items() if now is value]
        if pks:
            TableObject.objects.filter(pk__in=pks).update(fogged=value)
    return changes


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
