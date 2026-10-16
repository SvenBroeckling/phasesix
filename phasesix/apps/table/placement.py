"""Free placement of new scenes.

A new scene must never cover objects that are already on the table: moving
it would carry them away from wherever they belong. ``free_position`` keeps
the requested position when it is free, else it picks the nearest position
right of, left of, below or above an existing object (with a margin) where
the scene overlaps nothing.
"""

import math

from apps.table.models import Table

# Gap kept between a placed scene and the objects next to it, in world px.
MARGIN = 80


def bounds(x, y, width, height, rotation=0.0):
    """Axis-aligned (min_x, min_y, max_x, max_y) of a rotated rectangle."""
    angle = math.radians(rotation)
    half_w = (abs(math.cos(angle)) * width + abs(math.sin(angle)) * height) / 2
    half_h = (abs(math.sin(angle)) * width + abs(math.cos(angle)) * height) / 2
    cx, cy = x + width / 2, y + height / 2
    return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def _overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def free_position(boxes, x, y, width, height, margin=MARGIN):
    """Top-left corner for a ``width`` × ``height`` rect near x/y, overlapping
    none of ``boxes`` (each grown by ``margin``).

    The candidates are the requested position and the positions touching the
    margin of every box on each side, both aligned with the request and with
    the box's edge. The nearest free one wins; right of all content is always
    free, so there is always an answer.
    """
    grown = [
        (b[0] - margin, b[1] - margin, b[2] + margin, b[3] + margin) for b in boxes
    ]

    def free(cx, cy):
        rect = (cx, cy, cx + width, cy + height)
        return not any(_overlaps(rect, box) for box in grown)

    if free(x, y):
        return x, y
    candidates = []
    for left, top, right, bottom in grown:
        for cy in (y, top, bottom - height):
            candidates.append((right, cy))
            candidates.append((left - width, cy))
        for cx in (x, left, right - width):
            candidates.append((cx, bottom))
            candidates.append((cx, top - height))
    candidates.sort(key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)
    for cx, cy in candidates:
        if free(cx, cy):
            return cx, cy
    return max(box[2] for box in grown), y


def place_scene(table, x, y, width, height):
    """Free position for a new scene on ``table``; call inside a transaction.

    The table row is locked, so concurrent scene creations are placed one
    after the other and never on top of each other.
    """
    Table.objects.select_for_update().filter(pk=table.pk).first()
    boxes = [
        bounds(*values)
        for values in table.tableobject_set.values_list(
            "x", "y", "width", "height", "rotation"
        )
    ]
    return free_position(boxes, x, y, width, height)
