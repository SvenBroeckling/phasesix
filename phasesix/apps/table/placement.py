"""Free placement of new objects.

An image added from the adventure must not cover objects that are already
on the table. ``free_position`` keeps the requested position when it is
free, else it picks the nearest position right of, left of, below or above
an existing object (with a margin) where the new object overlaps nothing.
"""

import heapq
import math
from collections import defaultdict

from apps.table import fog
from apps.table.models import Table
from apps.table.protocol import MAX_COORDINATE

# Gap kept between a placed object and the objects next to it, in world px.
MARGIN = 80
# Cell size of the spatial index; objects spanning more cells than
# ``MAX_CELLS`` (huge maps) are kept in a list that every query checks.
CELL = 256
MAX_CELLS = 64


def bounds(x, y, width, height, rotation=0.0):
    """Axis-aligned (min_x, min_y, max_x, max_y) of a rotated rectangle."""
    angle = math.radians(rotation)
    half_w = (abs(math.cos(angle)) * width + abs(math.sin(angle)) * height) / 2
    half_h = (abs(math.sin(angle)) * width + abs(math.cos(angle)) * height) / 2
    cx, cy = x + width / 2, y + height / 2
    return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def _overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _cells(box):
    return (
        range(math.floor(box[0] / CELL), math.floor(box[2] / CELL) + 1),
        range(math.floor(box[1] / CELL), math.floor(box[3] / CELL) + 1),
    )


class _Index:
    """Uniform grid over the boxes, so an overlap test only looks nearby."""

    def __init__(self, boxes):
        self.cells = defaultdict(list)
        self.large = []
        for box in boxes:
            self.add(box)

    def add(self, box):
        columns, rows = _cells(box)
        if len(columns) * len(rows) > MAX_CELLS:
            self.large.append(box)
            return
        for column in columns:
            for row in rows:
                self.cells[column, row].append(box)

    def free(self, rect):
        if any(_overlaps(rect, box) for box in self.large):
            return False
        columns, rows = _cells(rect)
        cells = self.cells
        for column in columns:
            for row in rows:
                for box in cells.get((column, row), ()):
                    if _overlaps(rect, box):
                        return False
        return True


def _gap(rect, box):
    """Distance between two rectangles, 0 when they touch or overlap."""
    dx = max(box[0] - rect[2], rect[0] - box[2], 0)
    dy = max(box[1] - rect[3], rect[1] - box[3], 0)
    return math.hypot(dx, dy)


def free_position(boxes, x, y, width, height, margin=MARGIN):
    """Top-left corner for a ``width`` × ``height`` rect near x/y, overlapping
    none of ``boxes`` (each grown by ``margin``).

    The candidates are the positions touching the margin of a box on one side,
    aligned with the request or with the box's edge, plus the four positions
    beyond all content, which are always free. The nearest free one wins.

    A candidate next to a box is at least as far from the request as the gap
    between the requested rect and that box, so boxes are visited by gap
    (nearest first) and the search stops once the gap exceeds the best
    distance found. Overlap tests use a grid index: about O(n log n) overall.
    """
    grown = [
        (b[0] - margin, b[1] - margin, b[2] + margin, b[3] + margin) for b in boxes
    ]
    index = _Index(grown)

    def free(cx, cy):
        return index.free((cx, cy, cx + width, cy + height))

    if free(x, y):
        return _clamp(x, y, width, height)

    def distance(cx, cy):
        return math.hypot(cx - x, cy - y)

    # Beyond all content in each direction: always free, an upper bound.
    best = min(
        (
            (max(b[2] for b in grown), y),
            (min(b[0] for b in grown) - width, y),
            (x, max(b[3] for b in grown)),
            (x, min(b[1] for b in grown) - height),
        ),
        key=lambda c: distance(*c),
    )
    best_distance = distance(*best)

    request = (x, y, x + width, y + height)
    by_gap = [(_gap(request, box), i, box) for i, box in enumerate(grown)]
    heapq.heapify(by_gap)
    while by_gap:
        gap, _i, (left, top, right, bottom) = heapq.heappop(by_gap)
        if gap >= best_distance:
            break
        for cx, cy in (
            (right, y),
            (right, top),
            (right, bottom - height),
            (left - width, y),
            (left - width, top),
            (left - width, bottom - height),
            (x, bottom),
            (left, bottom),
            (right - width, bottom),
            (x, top - height),
            (left, top - height),
            (right - width, top - height),
        ):
            d = distance(cx, cy)
            if d < best_distance and free(cx, cy):
                best, best_distance = (cx, cy), d
    return _clamp(*best, width, height)


def _clamp(x, y, width, height):
    """Keep the rect inside the coordinate range every position must respect."""
    x = max(-MAX_COORDINATE, min(x, MAX_COORDINATE - width))
    y = max(-MAX_COORDINATE, min(y, MAX_COORDINATE - height))
    return x, y


def _lock_and_boxes(table, layers):
    """Take the fog lock and the table row lock, then the boxes of the
    table's objects on ``layers`` (all layers for None)."""
    fog.lock(table)
    Table.objects.select_for_update().filter(pk=table.pk).first()
    objects = table.tableobject_set.all()
    if layers is not None:
        objects = objects.filter(layer__in=layers)
    return [
        bounds(*values)
        for values in objects.values_list("x", "y", "width", "height", "rotation")
    ]


def place_free(table, x, y, width, height, layers=None, margin=MARGIN):
    """Free position for a new object on ``table``; call inside a transaction.

    The table row is locked, so concurrent placements happen one
    after the other and never on top of each other. The table's fog lock
    comes first (the new object's ``fogged`` is worked out in the same
    transaction; see ``fog.lock``). ``layers`` limits the objects to keep
    clear of to those layers (tokens avoid tokens, not the map under them);
    ``margin`` is the gap kept to them.
    """
    boxes = _lock_and_boxes(table, layers)
    return free_position(boxes, x, y, width, height, margin=margin)


def place_free_many(table, count, x, y, width, height, layers=None, margin=MARGIN):
    """``count`` free positions near x/y for objects of one size, each clear
    of the others and of the table's objects (on ``layers``); call inside a
    transaction, as ``place_free``.

    The locks are taken and the boxes loaded once. The first position is
    ``free_position``'s; the others lie on a lattice through it, one object
    plus ``margin`` apart (so tokens of one grid cell take neighbouring
    cells), nearest to x/y first, skipping lattice points something covers.
    Should the lattice around it be full, ``free_position`` finds the rest.
    """
    boxes = _lock_and_boxes(table, layers)
    return free_positions(boxes, count, x, y, width, height, margin=margin)


def _grown(box, margin):
    return (box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin)


def free_positions(boxes, count, x, y, width, height, margin=MARGIN):
    """``count`` top-left corners as ``place_free_many`` finds them among
    ``boxes``; about O(n + count) once the first is placed."""
    if count < 1:
        return []
    first = free_position(boxes, x, y, width, height, margin=margin)
    positions = [first]
    placed = [(first[0], first[1], first[0] + width, first[1] + height)]
    index = _Index([_grown(box, margin) for box in [*boxes, *placed]])
    step_x, step_y = width + margin, height + margin
    reach = 2 * math.ceil(math.sqrt(count)) + 2
    lattice = sorted(
        (
            (first[0] + column * step_x, first[1] + row * step_y)
            for column in range(-reach, reach + 1)
            for row in range(-reach, reach + 1)
            if column or row
        ),
        key=lambda c: (math.hypot(c[0] - x, c[1] - y), c[1], c[0]),
    )
    candidates = iter(lattice)
    while len(positions) < count:
        spot = next(
            (
                (cx, cy)
                for cx, cy in candidates
                if _clamp(cx, cy, width, height) == (cx, cy)
                and index.free((cx, cy, cx + width, cy + height))
            ),
            None,
        )
        if spot is None:
            # The lattice around the first is full: search among everything.
            spot = free_position([*boxes, *placed], x, y, width, height, margin)
        positions.append(spot)
        box = (spot[0], spot[1], spot[0] + width, spot[1] + height)
        placed.append(box)
        index.add(_grown(box, margin))
    return positions


def covers_any(table, box, layers=None):
    """Whether the rect ``box`` (min_x, min_y, max_x, max_y) overlaps an
    object of ``table`` on ``layers`` (all for None)."""
    objects = table.tableobject_set.all()
    if layers is not None:
        objects = objects.filter(layer__in=layers)
    return any(
        _overlaps(box, bounds(*values))
        for values in objects.values_list("x", "y", "width", "height", "rotation")
    )
