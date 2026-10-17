"""Ids of the path styles and markers the table client draws.

The server's whitelist for ``data.style`` and ``data.start``/``data.end`` of a
``path`` object (``protocol.path_data``). The client's registries are
``PATH_STYLES`` in ``static/table/js/objects/pathStyles.js`` and
``PATH_MARKERS`` in ``static/table/js/objects/pathExtras.js``;
``tests/test_paths.py`` keeps both in sync. A new style or marker goes into
both files.
"""

PATH_STYLES = (
    "solid",
    "dashed",
    "dotted",
    "double",
    "footprints",
    "boots",
    "barefoot",
    "paws",
    "hooves",
    "claws",
    "leaves",
    "petals",
    "pebbles",
    "river",
    "vines",
    "blood",
    "embers",
    "sparkles",
    "runes",
    "chevrons",
    "string",
    "rope",
    "chain",
    "route",
)

PATH_MARKERS = (
    "none",
    "arrow",
    "dot",
    "cross",
    "flag",
)
