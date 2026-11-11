"""Ids of the path styles, markers and motions the table client draws.

The server's whitelist for ``data.style``, ``data.start``/``data.end`` and
``data.motion`` of a ``path`` object (``protocol.path_data``). The client's
registries are ``PATH_STYLES`` in ``static/table/js/objects/pathStyles.js``,
``PATH_MARKERS`` in ``static/table/js/objects/pathExtras.js`` and
``PATH_MOTIONS`` in ``static/table/js/objects/pathMotions.js``;
``tests/test_paths.py`` keeps them in sync. A new id goes into both files.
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
    "stitches",
    "barbed",
    "wagon",
    "lava",
    "ice",
    "lightning",
    "constellation",
    "tentacles",
    "railway",
    "torches",
    "wake",
    "pegleg",
    "rhumbline",
    "current",
    "kelp",
    "net",
    "shipsroute",
)

PATH_MARKERS = (
    "none",
    "arrow",
    "dot",
    "cross",
    "flag",
    "anchor",
)

PATH_MOTIONS = (
    "none",
    "own",
    "trail",
    "draw",
    "glint",
    "float",
    "wave",
    "sway",
    "pulse",
    "flicker",
    "spin",
    "turbulence",
    "march",
    "heartbeat",
    "sparkle",
    "ripple",
    "rise",
    "bob",
    "tide",
    "gust",
)
