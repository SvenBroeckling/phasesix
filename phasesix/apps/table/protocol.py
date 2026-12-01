"""Validation of table object changes and the broadcasts that follow them.

The websocket consumer and the upload view share this module, so both send
exactly the same messages and filter hidden objects the same way. "Hidden"
for players means hidden by the GM or in unexplored fog of war
(``TableObject.hidden_from_players``).
"""

import json
import math
import re
import time
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.table.models import Table, TableObject
from apps.table.path_styles import PATH_MARKERS, PATH_MOTIONS, PATH_STYLES
from apps.table.sources import (
    campaign_foes,
    campaign_pets,
    npcs,
    player_characters,
    table_vehicles,
)

# What this consumer and the table's JavaScript speak (``protocolVersion.js``
# holds the same number; a test keeps them equal). Raise both in every change
# after which old table JavaScript and the new consumer, or the reverse, no
# longer work together: a client with another version is not served, it
# reloads the page and so gets the matching JavaScript (see the README,
# "Protocol version").
PROTOCOL_VERSION = 1
# Close code for a client that speaks another version; it reloads instead of
# reconnecting.
CLOSE_PROTOCOL = 4426

TRANSFORM_FIELDS = ("x", "y", "width", "height", "rotation")
UPDATE_FIELDS = (*TRANSFORM_FIELDS, "z", "name", "data")
GM_ONLY_FIELDS = ("hidden", "locked", "layer", "controlled_by")
GM_FIELDS = (*UPDATE_FIELDS, *GM_ONLY_FIELDS)
PLAYER_FIELDS = TRANSFORM_FIELDS
# ``foe_id`` names a foe of the campaign plot; the token links it and keeps
# its own health.
SOURCE_LINKS = ("character_id", "character_foe_id", "foe_id", "character_vehicle_id")
CREATE_FIELDS = (*GM_FIELDS, *SOURCE_LINKS)
CREATE_KINDS = (
    TableObject.KIND_NOTE,
    TableObject.KIND_TOKEN,
    TableObject.KIND_MAP,
    TableObject.KIND_MEASURE,
    TableObject.KIND_PROP,
    TableObject.KIND_PATH,
    TableObject.KIND_MARKER,
    TableObject.KIND_GMINFO,
    TableObject.KIND_DIE,
)
# Players create measures, notes, paths and dice as the table's ``permissions``
# allow, and may change the content of those they control; hidden, locked,
# layer and controllers stay with the GM.
PLAYER_CREATE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
PLAYER_MEASURE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
MEASURE_SHAPES = ("line", "circle", "cone", "rect")
MEASURE_DEFAULTS = {"shape": "line", "color": "#e8b04a"}
MEASURE_CONE_ANGLE = 60
# Players may reshape and restyle the paths they control, and change the notes
# they control, as far as the table's ``permissions`` allow.
PLAYER_PATH_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
PLAYER_NOTE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
PLAYER_MARKER_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
# Players may change the dice they control as far as the table's
# ``permissions`` allow; setting and rolling are messages of their own.
PLAYER_DIE_FIELDS = (*TRANSFORM_FIELDS, "name", "data")
# While the GM lets players edit everything (``permissions.edits_all``) they
# change and create any object like the GM, but for the GM's fields and the
# campaign sources a new token links (which would reveal hidden NPCs and foes).
PLAYER_EDIT_FIELDS = UPDATE_FIELDS
# Keys of ``data`` only the server writes: a foe token's or pet token's spent
# protection (``rules.protection``), kept by the protection endpoints and,
# for a pet, mirrored from its companion (``signals``), and a character
# token's civic score and status effects (``sources.character_civic``,
# ``sources.character_status_effects``, mirrored from the character). A client's patch never sets or changes them;
# ``apply_patch`` keeps the stored values.
SERVER_DATA_KEYS = ("protection_used", "civic", "status_effects")
# Keys of a token's ``data`` only the game master writes: whether players see
# its status effect icons and its civic stars (``TableObject.player_data``).
# A player's patch or new object never sets them (``strip_gm_data``), not even
# while they edit everything.
GM_DATA_KEYS = ("hide_status", "hide_civic")


def strip_gm_data(patch):
    """Drop ``GM_DATA_KEYS`` from a player's cleaned patch, in place."""
    data = patch.get("data")
    if isinstance(data, dict) and any(key in data for key in GM_DATA_KEYS):
        patch["data"] = {
            key: value for key, value in data.items() if key not in GM_DATA_KEYS
        }


PATH_DATA_KEYS = (
    "nodes",
    "closed",
    "style",
    "color",
    "width",
    "spacing",
    "opacity",
    "start",
    "end",
    "label",
    "label_side",
    "motion",
    "motion_speed",
    # Before motions: ``animate: true`` played the style's own animation.
    "animate",
)
PATH_NODE_KEYS = ("x", "y", "in", "out", "type")
PATH_NODE_TYPES = ("smooth", "corner")
PATH_LABEL_SIDES = ("above", "below")
# color, width and spacing default to the style's own values on the client.
PATH_DEFAULTS = {
    "closed": False,
    "style": "solid",
    "opacity": 1.0,
    "start": "none",
    "end": "none",
    "label": "",
    "label_side": "above",
    "motion": "none",
    "motion_speed": 1.0,
}
PATH_MIN_NODES = 2
PATH_MAX_NODES = 200
PATH_RANGES = {
    "width": (1, 80),
    "spacing": (0.25, 4),
    "opacity": (0.1, 1),
    "motion_speed": (0.25, 4),
}
PATH_MAX_LABEL = 120
# A note's paper, font, text size, alignment and a text label's ink; see
# static/table/js/objects/noteStyles.js. "label" is no paper: the text alone, outlined, to
# name what lies on a map; its colour is the ink.
NOTE_STYLES = (
    "sticky",
    "parchment",
    "tablet",
    "slate",
    "index",
    "letter",
    "typewriter",
    "hologram",
    "wanted",
    "logbook",
    "label",
)
NOTE_FONTS = (
    "default",
    "hand",
    "serif",
    "fantasy",
    "typewriter",
    "chalk",
    "sans",
    "tech",
    "pirate",
    "oldprint",
)
NOTE_LABEL = "label"
# Text sizes in world px (s to xl for papers, 2xl to 4xl headings to name a room or a
# region on a map); the client's NOTE_SIZES, and "m" for a note without one.
NOTE_SIZE_PX = {
    "s": 14,
    "m": 18,
    "l": 24,
    "xl": 32,
    "2xl": 48,
    "3xl": 72,
    "4xl": 112,
}
NOTE_SIZES = tuple(NOTE_SIZE_PX)
NOTE_ALIGNS = ("left", "center", "right", "justify")
NOTE_INKS = ("light", "parchment", "red", "blue", "green", "black")
# What a text label without its own font, size or alignment shows (noteStyles.js): a player
# who may set only a note's style still makes a label that looks like one.
LABEL_DEFAULTS = {"font": "oldprint", "size": "xl", "align": "center"}
# The letters a line of a text label's box holds at least and at most (``label_size``).
LABEL_MIN_LETTERS = 4
LABEL_MAX_LETTERS = 40
MARKER_STYLES = {
    "position": (
        "pin",
        "bone",
        "ground-arrow",
        "banner",
        "footprint",
        "target",
        "exclamation",
        "treasure",
        "waypoint",
        "warning",
        "anchor",
        "jollyroger",
    ),
    "effect": (
        "fire",
        "light",
        "smoke",
        "sparks",
        "magic-circle",
        "mist",
        "poison",
        "frost",
        "lightning",
        "portal",
        "clouds",
        "whirlpool",
        "seaspray",
    ),
}

CREATE_DEFAULTS = {
    TableObject.KIND_NOTE: {
        "width": 240,
        "height": 180,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_TOKEN: {
        "width": 100,
        "height": 100,
        "layer": TableObject.LAYER_TOKENS,
    },
    TableObject.KIND_MAP: {
        "width": 1024,
        "height": 1024,
        "layer": TableObject.LAYER_MAP,
    },
    TableObject.KIND_MEASURE: {
        "width": 320,
        "height": 8,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_PROP: {
        "width": 64,
        "height": 64,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_PATH: {
        "width": 200,
        "height": 100,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_MARKER: {
        "width": 64,
        "height": 64,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_GMINFO: {
        "width": 32,
        "height": 32,
        "layer": TableObject.LAYER_OBJECTS,
    },
    TableObject.KIND_DIE: {
        "width": 64,
        "height": 64,
        "layer": TableObject.LAYER_OBJECTS,
    },
}
# A position marker has this fixed size; an effect marker covers an area its
# creator or the GM resizes within these bounds (``marker_box``).
MARKER_SIZE = 64
MARKER_EFFECT_MIN = 32
MARKER_EFFECT_MAX = 4000
# Carried like measures: they keep their size in metres, never cells.
# Paths too, but a map carries a path only when it lies completely on the map
# (``battlemap_under_box``).
METRIC_KINDS = (TableObject.KIND_MEASURE, TableObject.KIND_PROP, TableObject.KIND_PATH)

MAX_COORDINATE = 1_000_000
MIN_GRID_CELL = 8.0
GRID_UNITS = ("m", "ft")
MAX_GRID_AMOUNT = 1000
MAX_Z = 1_000_000_000
MAX_DATA_BYTES = 64 * 1024
MAX_DATA_DEPTH = 16
MAX_ID = 2_147_483_647
# GM info (``gminfo_data``, ``gminfo_patch``): a fixed box around its anchor
# (the box's centre), always hidden, on the objects layer, without
# controllers. ``icon`` picks its sigil, ``section`` makes it a heading for a
# part of the table that stays readable zoomed out.
GMINFO_SIZE = 32
GMINFO_ICONS = ("info", "clue", "person", "secret", "creature", "danger")
GMINFO_DEFAULTS = {"text": "", "icon": "info", "section": False}
# Four bytes per character at most, like a note from the adventure picker.
GMINFO_MAX_TEXT = MAX_DATA_BYTES // 4 - 256
# A placed die (``die_data``): its number of sides, the value it shows (1 to
# sides) and its skin (``dice.SKINS``). A new die shows its highest value in
# its creator's skin; ``DIE_SIZE`` is its box's side unless the message names
# a size. ``die.set`` and ``die.roll`` change the value (``DIE_ACTIONS``).
DIE_SIDES = (4, 6, 8, 10, 12, 20)
DIE_DEFAULT_SIDES = 6
DIE_KEYS = ("sides", "value", "skin")
DIE_SIZE = 64
DIE_SET = "set"
DIE_ROLL = "roll"
# A toss (``object.update`` with ``fling: {ms, roll?}``, see ``clean_fling``):
# a die or 3D object flung over the table. The patch moves and turns it only;
# ``ms`` is how long the clients let it fly (0 to ``FLING_MAX_MS``) and
# ``roll`` rolls a die on the way, as ``die.roll`` does.
FLING_KINDS = (TableObject.KIND_DIE, TableObject.KIND_PROP)
FLING_FIELDS = ("x", "y", "rotation")
FLING_KEYS = ("ms", "roll")
FLING_MAX_MS = 1500

MAX_MEDIA_SECONDS = 1_000_000
PLAYBACK_FLAGS = ("playing", "loop")
LAYERS = {layer for layer, _label in TableObject.LAYER_CHOICES}
# At most this many objects are copied by one ``object.duplicate``.
MAX_DUPLICATE = 50
MAX_REQUEST_ID = 64


def client_protocol_version(query_string):
    """The version a connecting client names in its socket URL (``?v=1``).

    None when it names none: a page loaded before versions existed. A value
    that is no small number reads as 0, which is never a version.
    """
    values = parse_qs(
        (query_string or b"").decode("latin-1"), keep_blank_values=True
    ).get("v")
    if not values:
        return None
    value = values[-1]
    if value.isascii() and value.isdigit() and len(value) <= 6:
        return int(value)
    return 0


class ProtocolError(Exception):
    pass


def clean_object_ids(value, limit):
    """A list of 1..``limit`` distinct object ids (UUIDs), in the given order."""
    if not isinstance(value, list) or not value:
        raise ProtocolError(_("ids must be a list of object ids"))
    if len(value) > limit:
        raise ProtocolError(_("at most %(limit)s objects at once") % {"limit": limit})
    try:
        ids = [uuid.UUID(item) for item in value if isinstance(item, str)]
    except ValueError:
        raise ProtocolError(_("unknown object")) from None
    if len(ids) != len(value):
        raise ProtocolError(_("unknown object"))
    if len(set(ids)) != len(ids):
        raise ProtocolError(_("ids must not repeat"))
    return ids


def clean_request_id(value):
    """The client's opaque request tag, echoed in the reply."""
    if not isinstance(value, str) or len(value) > MAX_REQUEST_ID:
        raise ProtocolError(_("request must be a short text"))
    return value


def _number(field, value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": field})
    try:
        value = float(value)
    except OverflowError:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field}) from None
    if not math.isfinite(value) or abs(value) > MAX_COORDINATE:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    if field in ("width", "height") and value <= 0:
        raise ProtocolError(_("%(field)s must be positive") % {"field": field})
    return value


def clean_unit(value):
    if value not in GRID_UNITS:
        raise ProtocolError(_("unit must be m or ft"))
    return value


def clean_amount(value):
    """A grid cell's distance: a number above 0 and up to 1000, 2 decimals."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": "amount"})
    if not math.isfinite(value) or not 0 < round(value, 2) <= MAX_GRID_AMOUNT:
        raise ProtocolError(_("%(field)s is out of range") % {"field": "amount"})
    return round(value, 2)


def clean_grid_measure(grid):
    """Check a grid's ``unit``, ``amount`` and ``snap`` if given.

    ``unit`` and ``amount`` are the distance of one cell, ``snap`` whether
    objects moved onto the map snap to its cells. The other grid keys are the
    client's business. Missing ones read as ``1 m`` and snapping on.
    """
    grid = dict(grid)
    if "unit" in grid:
        grid["unit"] = clean_unit(grid["unit"])
    if "amount" in grid:
        grid["amount"] = clean_amount(grid["amount"])
    if "snap" in grid and not isinstance(grid["snap"], bool):
        raise ProtocolError(_("%(field)s must be a boolean") % {"field": "snap"})
    return grid


def clean_object_effect(value):
    """Validate an image's ``data.effect`` ``{kind, intensity}``; None removes it.

    The kinds are the table effects'; missing keys read as no effect at 0.6.
    """
    # table_settings imports this module.
    from apps.table.table_settings import (
        EFFECT_DEFAULTS,
        EFFECT_KINDS,
        MIN_EFFECT_INTENSITY,
    )

    if value is None:
        return None
    if not isinstance(value, dict):
        raise ProtocolError(_("effect must be an object"))
    unknown = set(value) - {"kind", "intensity"}
    if unknown:
        raise ProtocolError(
            _("unknown field %(field)s") % {"field": sorted(unknown)[0]}
        )
    kind = value.get("kind", EFFECT_DEFAULTS["kind"])
    if kind not in EFFECT_KINDS:
        raise ProtocolError(_("unknown effect"))
    intensity = value.get("intensity", EFFECT_DEFAULTS["intensity"])
    intensity = _in_range("intensity", intensity, MIN_EFFECT_INTENSITY, 1)
    return {"kind": kind, "intensity": round(intensity, 2)}


# The frames the GM may put around an image or battlemap (``data.imageFrame``), in
# picker order; the client draws them (``objects/imageFrames.js``).
IMAGE_FRAMES = (
    "wood",
    "gilded",
    "iron",
    "neon",
    "polaroid",
    "parchment",
    "stone",
    "vines",
    "frost",
    "hud",
    "arcane",
    "flames",
    "shadow",
    "lightning",
    "stainedglass",
    "ambilight",
    "crackedglass",
    "vignette",
    "passepartout",
    "floating",
    "oldfilm",
    "candlelight",
    "mist",
    "crt",
    "tape",
    "porthole",
    "wanted",
    "netrope",
    "hull",
    "treasuremap",
)


def clean_image_frame(value):
    """Validate an image's ``data.imageFrame``: a known frame name; None removes it."""
    if value is None:
        return None
    if not isinstance(value, str) or value not in IMAGE_FRAMES:
        raise ProtocolError(_("unknown image frame"))
    return value


# The looks of a battlemap's unexplored fog (``data.fog.style``), in picker
# order; the client draws them. ``plain`` is the default.
FOG_STYLES = (
    "plain",
    "fog",
    "clouds",
    "darkness",
    "stars",
    "parchment",
    "ink",
    "frost",
    "arcane",
    "static",
    "seachart",
    "deepwater",
)
# The largest reveal range (``data.fog.range``), in the map grid's unit.
MAX_FOG_RANGE = 1000


def clean_fog(value):
    """Validate a battlemap's ``data.fog`` ``{enabled, range, style}``.

    Each key is optional (see ``fog.py`` for what missing ones mean):
    ``enabled`` a bool, ``range`` the reveal range in the grid's unit (above
    0, up to ``MAX_FOG_RANGE``, 2 decimals), ``style`` one of ``FOG_STYLES``.
    """
    if not isinstance(value, dict):
        raise ProtocolError(_("%(field)s must be an object") % {"field": "fog"})
    unknown = set(value) - {"enabled", "range", "style"}
    if unknown:
        raise ProtocolError(
            _("unknown field %(field)s") % {"field": sorted(unknown)[0]}
        )
    fog = {}
    if "enabled" in value:
        if not isinstance(value["enabled"], bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": "enabled"})
        fog["enabled"] = value["enabled"]
    if "range" in value:
        fog["range"] = round(_in_range("range", value["range"], 0, MAX_FOG_RANGE), 2)
        if fog["range"] <= 0:
            raise ProtocolError(_("%(field)s is out of range") % {"field": "range"})
    if "style" in value:
        fog["style"] = _choice("fog style", value["style"], FOG_STYLES)
    return fog


def measure_data(current, patch):
    """A measure's whole ``data`` after ``patch``, checked and completed.

    Only ``shape`` (line, circle, cone, rect), ``color`` (#rrggbb) and, for
    cones, ``angle`` (degrees, 1..180) are allowed. Missing ones get the
    defaults: a yellow line, cones 60 degrees wide.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = sorted(set(patch) - {"shape", "color", "angle"})
    if unknown:
        raise ProtocolError(
            _("unknown measure data %(keys)s") % {"keys": ", ".join(unknown)}
        )
    data = {**MEASURE_DEFAULTS, **(current or {}), **patch}
    if data["shape"] not in MEASURE_SHAPES:
        raise ProtocolError(_("shape must be line, circle, cone or rect"))
    color = data["color"]
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ProtocolError(_("color must be a colour like #1a2b3c"))
    if "angle" in data:
        angle = data["angle"]
        if isinstance(angle, bool) or not isinstance(angle, int | float):
            raise ProtocolError(_("%(field)s must be a number") % {"field": "angle"})
        if not math.isfinite(angle) or not 1 <= angle <= 180:
            raise ProtocolError(_("%(field)s is out of range") % {"field": "angle"})
    elif data["shape"] == "cone":
        data["angle"] = MEASURE_CONE_ANGLE
    return data


def _in_range(field, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": field})
    if not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    return float(value)


def _choice(field, value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ProtocolError(_("unknown %(field)s") % {"field": field})
    return value


def path_nodes(nodes):
    """A path's checked nodes: 2..200 points in box-local px with handles.

    Each node is ``{x, y, in, out, type}``; ``in``/``out`` are ``[dx, dy]``
    offsets from the node or null (missing ones read as null), ``type`` is
    smooth or corner (default corner). Numbers are rounded to 2 decimals.
    """
    if not isinstance(nodes, list):
        raise ProtocolError(_("nodes must be a list"))
    if not PATH_MIN_NODES <= len(nodes) <= PATH_MAX_NODES:
        raise ProtocolError(
            _("a path has %(min)s to %(max)s nodes")
            % {"min": PATH_MIN_NODES, "max": PATH_MAX_NODES}
        )
    cleaned = []
    for node in nodes:
        if not isinstance(node, dict) or set(node) - set(PATH_NODE_KEYS):
            raise ProtocolError(_("invalid path node"))
        point = {axis: round(_number(axis, node.get(axis)), 2) for axis in ("x", "y")}
        for side in ("in", "out"):
            handle = node.get(side)
            if handle is not None:
                if not isinstance(handle, list) or len(handle) != 2:
                    raise ProtocolError(_("invalid path node"))
                handle = [round(_number(side, value), 2) for value in handle]
            point[side] = handle
        point["type"] = _choice("type", node.get("type", "corner"), PATH_NODE_TYPES)
        cleaned.append(point)
    return cleaned


def path_data(current, patch):
    """A path's whole ``data`` after ``patch``, checked and completed.

    See the data contract in ``static/table/js/objects/pathData.js``. Unknown
    keys, styles and markers are refused; ``color``, ``width`` and
    ``spacing`` are optional (the client takes the style's defaults).
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = sorted(set(patch) - set(PATH_DATA_KEYS))
    if unknown:
        raise ProtocolError(
            _("unknown path data %(keys)s") % {"keys": ", ".join(unknown)}
        )
    data = {**PATH_DEFAULTS, **(current or {}), **patch}
    if "nodes" not in data:
        raise ProtocolError(_("a path needs nodes"))
    data["nodes"] = path_nodes(data["nodes"])
    for flag in ("closed", "animate"):
        if flag in data and not isinstance(data[flag], bool):
            raise ProtocolError(_("%(field)s must be true or false") % {"field": flag})
    # The old flag becomes the style's own motion.
    if data.pop("animate", False) and data["motion"] == "none":
        data["motion"] = "own"
    data["motion"] = _choice("motion", data["motion"], PATH_MOTIONS)
    data["style"] = _choice("style", data["style"], PATH_STYLES)
    data["start"] = _choice("start", data["start"], PATH_MARKERS)
    data["end"] = _choice("end", data["end"], PATH_MARKERS)
    data["label_side"] = _choice("label_side", data["label_side"], PATH_LABEL_SIDES)
    if "color" in data:
        color = data["color"]
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ProtocolError(_("color must be a colour like #1a2b3c"))
    for field, (low, high) in PATH_RANGES.items():
        if field in data:
            data[field] = _in_range(field, data[field], low, high)
    if not isinstance(data["label"], str):
        raise ProtocolError(_("label must be text"))
    data["label"] = data["label"][:PATH_MAX_LABEL]
    return data


def note_data(patch):
    """A note's ``data`` patch with its look checked.

    ``style``, ``font``, ``size``, ``align`` and ``ink`` must be known ids when present; a
    note without them keeps the original sticky look. ``color`` (a paper's colour) is a
    colour like #1a2b3c or null; it is checked on write only, so notes stored before keep
    theirs (the client draws only a valid one). The text stays as it is.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    for field, choices in (
        ("style", NOTE_STYLES),
        ("font", NOTE_FONTS),
        ("size", NOTE_SIZES),
        ("align", NOTE_ALIGNS),
        ("ink", NOTE_INKS),
    ):
        if field in patch:
            _choice(field, patch[field], choices)
    color = patch.get("color")
    if color is not None and not (
        isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
    ):
        raise ProtocolError(_("color must be a colour like #1a2b3c"))
    return patch


def label_size(text, size=None):
    """A box ``(width, height)`` around a text label's ``text`` in ``size`` (a checked id;
    without one, the label's default).

    An estimate from the text's length (a letter is about 0.6 em wide, a line 1.25 em
    high, as table.css sets it): the label wraps at most 40 letters a line. The client
    fits the height to the drawn text after each change (``NoteObject.labelFit``).
    """
    px = NOTE_SIZE_PX[size or LABEL_DEFAULTS["size"]]
    lines = text.splitlines() or [""]
    letters = min(LABEL_MAX_LETTERS, max(LABEL_MIN_LETTERS, *map(len, lines)))
    rows = sum(max(1, -(-len(line) // letters)) for line in lines)
    return round(letters * px * 0.6 + px), round(rows * px * 1.25)


def marker_color(user):
    """The colour a new marker of ``user`` keeps: their chosen one (#rrggbb),
    else None, and every client derives their automatic hue from the
    marker's ``created_by_id`` (userColors.js), like the dice tint."""
    from apps.table.preferences import preferences

    return preferences(user)["color"] or None


def marker_data(current, patch):
    """A marker's group and style, validated, and ``navigation`` if the patch
    sets it: whether the saved views menu lists the marker (a boolean, off
    when missing; the same for everyone). The client never sends its colour
    (``marker_color``)."""
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = set(patch) - {"group", "style", "navigation"}
    if unknown:
        raise ProtocolError(
            _("unknown marker field %(field)s") % {"field": sorted(unknown)[0]}
        )
    group = patch.get("group", current.get("group", "position"))
    if not isinstance(group, str) or group not in MARKER_STYLES:
        raise ProtocolError(_("unknown marker group"))
    default_style = current.get("style") if group == current.get("group") else None
    style = patch.get("style", default_style or MARKER_STYLES[group][0])
    if not isinstance(style, str) or style not in MARKER_STYLES[group]:
        raise ProtocolError(_("unknown marker style"))
    data = {"group": group, "style": style}
    if "navigation" in patch:
        if not isinstance(patch["navigation"], bool):
            raise ProtocolError(
                _("%(field)s must be a boolean") % {"field": "navigation"}
            )
        data["navigation"] = patch["navigation"]
    return data


def marker_group(current, patch):
    """The group a marker has after ``patch`` (its data already checked)."""
    data = patch.get("data") if isinstance(patch.get("data"), dict) else {}
    return data.get("group") or current.get("group") or "position"


def marker_box(box, patch, group):
    """``patch`` with a marker's box fields made valid for its ``group``.

    ``box`` holds the marker's x, y, width, height and rotation before the
    patch. A position marker keeps ``MARKER_SIZE`` and no rotation: a patch
    that would change that is put back to it, centred where the marker would
    have been. An effect's width and height are clamped to
    ``MARKER_EFFECT_MIN``..``MARKER_EFFECT_MAX``.
    """
    if group == "position":
        return fixed_box(box, patch, MARKER_SIZE)
    for key in ("width", "height"):
        if key in patch:
            patch[key] = effect_extent(patch[key])
    return patch


def fixed_box(box, patch, size):
    """``patch`` with the box kept ``size`` square and unrotated.

    ``box`` holds the object's x, y, width, height and rotation before the
    patch. A patch that would change the size or rotation is put back to
    them, centred where the object would have been.
    """
    after = {key: patch.get(key, box[key]) for key in TRANSFORM_FIELDS}
    if (after["width"], after["height"], after["rotation"]) != (size, size, 0):
        cx = after["x"] + after["width"] / 2
        cy = after["y"] + after["height"] / 2
        patch.update(
            x=clamp(round(cx - size / 2, 2)),
            y=clamp(round(cy - size / 2, 2)),
            width=size,
            height=size,
            rotation=0,
        )
    return patch


def gminfo_data(current, patch):
    """GM info's ``data`` patch, checked: ``text`` (Markdown, at most
    ``GMINFO_MAX_TEXT`` characters), ``icon`` (one of ``GMINFO_ICONS``) and
    ``section`` (a boolean). Unknown keys are refused. With ``current`` None
    (a new one) the missing keys get ``GMINFO_DEFAULTS``.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = set(patch) - set(GMINFO_DEFAULTS)
    if unknown:
        raise ProtocolError(
            _("unknown GM info field %(field)s") % {"field": sorted(unknown)[0]}
        )
    if "text" in patch:
        if not isinstance(patch["text"], str):
            raise ProtocolError(_("%(field)s must be a string") % {"field": "text"})
        if len(patch["text"]) > GMINFO_MAX_TEXT:
            raise ProtocolError(
                _("the text may have at most %(count)s characters")
                % {"count": GMINFO_MAX_TEXT}
            )
    if "icon" in patch:
        _choice("icon", patch["icon"], GMINFO_ICONS)
    if "section" in patch and not isinstance(patch["section"], bool):
        raise ProtocolError(_("%(field)s must be a boolean") % {"field": "section"})
    if current is None:
        return {**GMINFO_DEFAULTS, **patch}
    return dict(patch)


def die_value(value, sides):
    """``value`` if it is a whole number a die of ``sides`` can show."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= sides:
        raise ProtocolError(
            _("a d%(sides)s shows a whole number from 1 to %(sides)s")
            % {"sides": sides}
        )
    return value


def die_data(current, patch, default_skin=None):
    """A die's complete ``data`` after ``patch``: ``sides`` (one of
    ``DIE_SIDES``), ``value`` (1 to sides) and ``skin`` (one of
    ``dice.SKINS``). Unknown keys are refused.

    With ``current`` None (a new die) a missing ``sides`` is
    ``DIE_DEFAULT_SIDES``, a missing ``value`` the highest the die shows and a
    missing ``skin`` ``default_skin`` (the creator's) or the default one.
    A die that gets fewer sides keeps its value when it can still show it,
    else it shows its new highest.
    """
    from apps.table.dice import DEFAULT_SKIN, SKINS

    if not isinstance(patch, dict):
        raise ProtocolError(_("data must be an object"))
    unknown = set(patch) - set(DIE_KEYS)
    if unknown:
        raise ProtocolError(
            _("unknown die field %(field)s") % {"field": sorted(unknown)[0]}
        )
    current = current if isinstance(current, dict) else {}
    if "sides" in patch:
        sides = patch["sides"]
        if (
            isinstance(sides, bool)
            or not isinstance(sides, int)
            or sides not in DIE_SIDES
        ):
            raise ProtocolError(_("a die has 4, 6, 8, 10, 12 or 20 sides"))
    else:
        sides = die_sides(current)
    if "value" in patch:
        value = die_value(patch["value"], sides)
    else:
        value = current.get("value")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            value = sides
        value = min(value, sides)
    if "skin" in patch:
        skin = patch["skin"]
        if not isinstance(skin, str) or skin not in SKINS:
            raise ProtocolError(_("unknown dice skin"))
    else:
        # A stored skin the server no longer knows falls back like a missing one.
        skin = current.get("skin")
        if skin not in SKINS:
            skin = default_skin if default_skin in SKINS else DEFAULT_SKIN
    return {"sides": sides, "value": value, "skin": skin}


def clean_fling(fling):
    """The ``fling`` hint of an ``object.update``: ``{ms, roll}`` with ``ms`` a
    whole number from 0 to ``FLING_MAX_MS`` and ``roll`` true or left out
    (read as False). Anything else is refused."""
    if not isinstance(fling, dict) or not fling or set(fling) - set(FLING_KEYS):
        raise ProtocolError(_("fling must be an object with ms and optionally roll"))
    ms = fling.get("ms")
    if isinstance(ms, bool) or not isinstance(ms, int) or not 0 <= ms <= FLING_MAX_MS:
        raise ProtocolError(
            _("fling ms must be a whole number from 0 to %(max)s")
            % {"max": FLING_MAX_MS}
        )
    if "roll" in fling and fling["roll"] is not True:
        raise ProtocolError(_("fling roll may only be true"))
    return {"ms": ms, "roll": "roll" in fling}


def check_fling(obj, patch, fling):
    """Refuse a toss of ``obj`` that is no plain flight: only dice and 3D
    objects fly, the patch (not cleaned yet) moves and turns them only, and
    only a die rolls on the way."""
    if obj.kind not in FLING_KINDS:
        raise ProtocolError(_("only dice and 3D objects can be tossed"))
    if not isinstance(patch, dict) or not patch or set(patch) - set(FLING_FIELDS):
        raise ProtocolError(_("a toss changes only x, y and rotation"))
    if fling["roll"] and obj.kind != TableObject.KIND_DIE:
        raise ProtocolError(_("only dice can be set or rolled"))


def die_sides(data):
    """The sides of a stored die, ``DIE_DEFAULT_SIDES`` if its data is broken."""
    sides = data.get("sides") if isinstance(data, dict) else None
    if isinstance(sides, bool) or not isinstance(sides, int) or sides not in DIE_SIDES:
        return DIE_DEFAULT_SIDES
    return sides


def effect_extent(value):
    """An effect's width or height within ``MARKER_EFFECT_MIN``..``MARKER_EFFECT_MAX``."""
    return min(MARKER_EFFECT_MAX, max(MARKER_EFFECT_MIN, value))


def _database_id(field, value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(_("%(field)s must be an integer") % {"field": field})
    if not 0 < value <= MAX_ID:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    return value


def _too_deep(value, depth=0):
    if depth > MAX_DATA_DEPTH:
        return True
    if isinstance(value, dict):
        return any(_too_deep(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return any(_too_deep(item, depth + 1) for item in value)
    return False


def server_time():
    """Server clock in ms since the epoch, the time base of playback."""
    return int(time.time() * 1000)


def default_playback():
    return {
        "playing": False,
        "loop": False,
        "volume": 0.8,
        "position": 0,
        "updated_at": server_time(),
    }


def clean_playback(value):
    """Validate ``data.playback`` and stamp it with the server time.

    Clients compute the current position from ``position`` and the time
    passed since ``updated_at``, so the stamp must come from one clock.
    """
    if not isinstance(value, dict):
        raise ProtocolError(_("playback must be an object"))
    unknown = set(value) - {*PLAYBACK_FLAGS, "volume", "position", "updated_at"}
    if unknown:
        raise ProtocolError(
            _("unknown playback field %(field)s") % {"field": sorted(unknown)[0]}
        )
    for flag in PLAYBACK_FLAGS:
        if flag in value and not isinstance(value[flag], bool):
            raise ProtocolError(
                _("playback %(field)s must be a boolean") % {"field": flag}
            )
    for field, upper in (("volume", 1), ("position", MAX_MEDIA_SECONDS)):
        if field not in value:
            continue
        number = value[field]
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise ProtocolError(
                _("playback %(field)s must be a number") % {"field": field}
            )
        if not 0 <= number <= upper:
            raise ProtocolError(
                _("playback %(field)s is out of range") % {"field": field}
            )
    return {**value, "updated_at": server_time()}


# What a token's border held before the frames replaced its line style.
LEGACY_BORDER_KEYS = ("style", "glow")


def clean_token_frame(value):
    """A token's own frame (``data.frame``): a known frame name, else None
    (the token follows its player's or the GM's frame)."""
    from apps.table.preferences import TOKEN_FRAMES

    return value if isinstance(value, str) and value in TOKEN_FRAMES else None


def clean_border(border):
    """A token's border without the retired line style and glow."""
    return {key: item for key, item in border.items() if key not in LEGACY_BORDER_KEYS}


def _clean_value(table, field, value):
    if field in TRANSFORM_FIELDS:
        return _number(field, value)
    if field == "z":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProtocolError(_("z must be an integer"))
        if abs(value) > MAX_Z:
            raise ProtocolError(_("z is out of range"))
        return value
    if field == "name":
        if not isinstance(value, str):
            raise ProtocolError(_("name must be a string"))
        return value[: TableObject._meta.get_field("name").max_length]
    if field == "data":
        if not isinstance(value, dict):
            raise ProtocolError(_("data must be an object"))
        if _too_deep(value):
            raise ProtocolError(_("data is nested too deeply"))
        value = {
            key: item for key, item in value.items() if key not in SERVER_DATA_KEYS
        }
        for key in GM_DATA_KEYS:
            if key in value and not isinstance(value[key], bool):
                raise ProtocolError(
                    _("%(field)s must be true or false") % {"field": key}
                )
        if "playback" in value:
            value = {**value, "playback": clean_playback(value["playback"])}
        if isinstance(value.get("grid"), dict):
            value = {**value, "grid": clean_grid_measure(value["grid"])}
        if "fog" in value:
            value = {**value, "fog": clean_fog(value["fog"])}
        if "effect" in value:
            value = {**value, "effect": clean_object_effect(value["effect"])}
        if "imageFrame" in value:
            value = {**value, "imageFrame": clean_image_frame(value["imageFrame"])}
        if "frame" in value:
            value = {**value, "frame": clean_token_frame(value["frame"])}
        if isinstance(value.get("border"), dict):
            value = {**value, "border": clean_border(value["border"])}
        return value
    if field in ("hidden", "locked"):
        if not isinstance(value, bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": field})
        return value
    if field == "layer":
        if not isinstance(value, str) or value not in LAYERS:
            raise ProtocolError(_("unknown layer"))
        return value
    if field == "controlled_by":
        if not isinstance(value, list) or not all(
            isinstance(user_id, int) and not isinstance(user_id, bool)
            for user_id in value
        ):
            raise ProtocolError(_("controlled_by must be a list of user ids"))
        if not set(value) <= participant_ids(table):
            raise ProtocolError(_("controlled_by may only name campaign members"))
        return sorted(set(value))
    if field == "character_id":
        if value is None:
            return None
        value = _database_id(field, value)
        if table.campaign_id:
            characters = table.campaign.characters()
        else:
            # A master plot's NPCs and its pregens (VH5).
            characters = npcs(table.scope) | player_characters(table.scope)
        if not characters.filter(pk=value).exists():
            raise ProtocolError(_("unknown character"))
        return value
    if field == "character_foe_id":
        if value is None:
            return None
        value = _database_id(field, value)
        if not campaign_pets(table.scope).filter(pk=value).exists():
            raise ProtocolError(_("unknown pet"))
        return value
    if field == "character_vehicle_id":
        if value is None:
            return None
        value = _database_id(field, value)
        if not table_vehicles(table.scope).filter(pk=value).exists():
            raise ProtocolError(_("unknown vehicle"))
        return value
    if field == "foe_id":
        if value is None:
            return None
        value = _database_id(field, value)
        if not campaign_foes(table.scope).filter(pk=value).exists():
            raise ProtocolError(_("unknown foe"))
        return value
    raise ProtocolError(_("unknown field %(field)s") % {"field": field})


def clean_patch(table, patch, allowed_fields):
    """Validate a patch and return its cleaned values.

    Raises ``ProtocolError`` if the patch is not an object, names a field
    outside ``allowed_fields`` or carries an invalid value. Nothing is applied
    partially.
    """
    if not isinstance(patch, dict):
        raise ProtocolError(_("patch must be an object"))
    forbidden = sorted(set(patch) - set(allowed_fields))
    if forbidden:
        raise ProtocolError(
            _("not allowed to change %(fields)s") % {"fields": ", ".join(forbidden)}
        )
    return {field: _clean_value(table, field, value) for field, value in patch.items()}


def _grid_size(obj):
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None
    if not isinstance(grid, dict) or grid.get("enabled") is False:
        return None
    size = grid.get("size")
    if isinstance(size, bool) or not isinstance(size, int | float):
        return None
    if not 0 < size <= MAX_COORDINATE:
        return None
    # The client draws no grid finer than this (grid.js MIN_CELL).
    return max(MIN_GRID_CELL, float(size))


def _contains(obj, x, y):
    """Whether world point x/y lies on ``obj``, taking its rotation into account."""
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(-obj.rotation)
    dx, dy = x - cx, y - cy
    local_x = dx * math.cos(angle) - dy * math.sin(angle)
    local_y = dx * math.sin(angle) + dy * math.cos(angle)
    return abs(local_x) <= obj.width / 2 and abs(local_y) <= obj.height / 2


def _battlemaps(table):
    """The table's map-layer objects, topmost first, as the battlemap rule visits them."""
    return list(
        table.tableobject_set.filter(layer=TableObject.LAYER_MAP).order_by(
            "-z", "-created_at"
        )
    )


def battlemap_at(maps, x, y, exclude=None, grid_sizes=None):
    """The topmost object of ``maps`` with an enabled grid under x/y, or None.

    ``maps`` come from ``_battlemaps`` (topmost first); ``exclude`` is the pk
    of an object to skip (the token itself). ``grid_sizes`` maps a pk to the
    grid size to assume for that object instead of its own.
    """
    for obj in maps:
        if exclude is not None and obj.pk == exclude:
            continue
        size = (grid_sizes or {}).get(obj.pk) or _grid_size(obj)
        if size and _contains(obj, x, y):
            return obj
    return None


def _corners(obj):
    """The world corners of ``obj``'s rotated box."""
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    angle = math.radians(obj.rotation)
    cos, sin = math.cos(angle), math.sin(angle)
    return [
        (cx + dx * cos - dy * sin, cy + dx * sin + dy * cos)
        for dx in (-obj.width / 2, obj.width / 2)
        for dy in (-obj.height / 2, obj.height / 2)
    ]


def battlemap_under_box(maps, obj, exclude=None, grid_sizes=None):
    """The topmost gridded object of ``maps`` that holds ``obj``'s whole box, or None.

    The rule for paths: unlike tokens (judged by their centre), a path rides
    along with a map only when it lies completely on it. Its box is fitted to
    the curve. Arguments as for ``battlemap_at``.
    """
    corners = _corners(obj)
    for candidate in maps:
        if exclude is not None and candidate.pk == exclude:
            continue
        size = (grid_sizes or {}).get(candidate.pk) or _grid_size(candidate)
        if size and all(_contains(candidate, x, y) for x, y in corners):
            return candidate
    return None


def scaled_path_nodes(nodes, sx, sy):
    """A path's nodes and handles scaled with its box, rounded to 2 decimals."""

    def handle(value):
        return (
            None
            if value is None
            else [round(value[0] * sx, 2), round(value[1] * sy, 2)]
        )

    return [
        {
            **node,
            "x": round(node["x"] * sx, 2),
            "y": round(node["y"] * sy, 2),
            "in": handle(node.get("in")),
            "out": handle(node.get("out")),
        }
        for node in nodes
    ]


def snap_drop(table, x, y, width, height=None):
    """Top left of a new ``width`` × ``height`` token (square without a
    height) dropped at x/y, snapped to the grid of the battlemap there if it
    snaps; None otherwise."""
    battlemap = battlemap_at(_battlemaps(table), x, y)
    if battlemap is None or not _grid_snaps(battlemap):
        return None
    return snap_position(battlemap, _grid_size(battlemap), x, y, width, height or width)


def grid_cell_at(table, x, y):
    """Cell size of the topmost gridded map-layer object under x/y, or None."""
    obj = battlemap_at(_battlemaps(table), x, y)
    return None if obj is None else _grid_size(obj)


def _round_half_up(value):
    """``Math.round`` of JavaScript, so server and client count cells alike."""
    return math.floor(value + 0.5)


def scaled_token_box(obj, old_size, new_size):
    """``(x, y, width, height)`` of a token moved from a grid of ``old_size`` to ``new_size``.

    A token covers ``n = max(1, round(width / old_size))`` cells, one without
    an old grid (``old_size`` None). It becomes ``n`` new cells wide, keeps
    its aspect and its centre. Values are rounded to 2 decimals like the
    client's.
    """
    cells = max(1, _round_half_up(obj.width / old_size)) if old_size else 1
    width = cells * new_size
    height = obj.height * width / obj.width
    cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
    return (
        round(cx - width / 2, 2),
        round(cy - height / 2, 2),
        round(width, 2),
        round(height, 2),
    )


def _grid_offsets(obj, size):
    """The grid's offsets, folded into one cell like the client's ``readGrid``."""
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None

    def offset(key):
        value = grid.get(key) if isinstance(grid, dict) else None
        if isinstance(value, bool) or not isinstance(value, int | float):
            return 0.0
        return float(value) % size if math.isfinite(value) else 0.0

    return offset("offsetX"), offset("offsetY")


def _to_local(obj, x, y):
    """World point → ``obj``'s local frame (unrotated, origin top left); grid.js ``toLocal``."""
    angle = math.radians(-obj.rotation)
    dx, dy = x - (obj.x + obj.width / 2), y - (obj.y + obj.height / 2)
    return (
        dx * math.cos(angle) - dy * math.sin(angle) + obj.width / 2,
        dx * math.sin(angle) + dy * math.cos(angle) + obj.height / 2,
    )


def _to_world(obj, x, y):
    """``obj``'s local frame → world point; grid.js ``toWorld``."""
    angle = math.radians(obj.rotation)
    dx, dy = x - obj.width / 2, y - obj.height / 2
    return (
        obj.x + obj.width / 2 + dx * math.cos(angle) - dy * math.sin(angle),
        obj.y + obj.height / 2 + dx * math.sin(angle) + dy * math.cos(angle),
    )


def clamp(value):
    return max(-MAX_COORDINATE, min(MAX_COORDINATE, value))


def _clamp_inside(centre, extent, size):
    """``centre`` moved so an ``extent`` wide token stays within ``0..size`` if it fits."""
    half = min(extent, size) / 2
    return max(half, min(centre, size - half))


def _box(obj):
    return (obj.x, obj.y, obj.width, obj.height, obj.rotation)


def carried_token_box(token, before, after, locked=False, measure=False, turn=True):
    """``(x, y, width, height, rotation)`` of a token on a battlemap that changed.

    ``before`` and ``after`` are the map before and after the change. The
    token keeps its position in cells of the map's grid, measured in the
    map's local frame: ``cellpos = (centre - offset) / size`` on the old
    grid, then ``centre' = offset' + cellpos * size'`` on the new one, with
    the old and the new box. Without an old grid (switched off) the centre
    keeps its relative place on the map instead. So a move translates the
    token, a resize carries it proportionally and a rotation turns it around
    the map, adding the map's rotation delta to its own.

    When the grid size changed, an unlocked token keeps its cell count (see
    ``scaled_token_box``), and one whose cell no longer lies on the map (the
    grid grew) is kept inside the map's box. Otherwise, and always for
    ``locked`` tokens, the size stays. A ``measure`` is never rounded to
    cells: when the grid size changed with the box (a map resize), it scales
    by ``size' / size`` so it keeps measuring the same distance. Without
    ``turn`` the object keeps its own rotation (a position marker stands
    upright). Values are rounded to 2 decimals like the client's; positions
    stay within the coordinate range.
    """
    old_size, new_size = _grid_size(before), _grid_size(after)
    local_x, local_y = _to_local(
        before, token.x + token.width / 2, token.y + token.height / 2
    )
    new_x, new_y = _grid_offsets(after, new_size)
    if old_size:
        old_x, old_y = _grid_offsets(before, old_size)
        local_x = new_x + (local_x - old_x) / old_size * new_size
        local_y = new_y + (local_y - old_y) / old_size * new_size
    else:
        local_x *= after.width / before.width
        local_y *= after.height / before.height
    width, height = token.width, token.height
    if measure:
        if old_size and old_size != new_size and not locked:
            width = round(width * new_size / old_size, 2)
            height = round(height * new_size / old_size, 2)
    elif old_size != new_size and not locked:
        _x, _y, width, height = scaled_token_box(token, old_size, new_size)
        # A bigger grid has fewer cells: tokens beyond them stay on the map's edge.
        local_x = _clamp_inside(local_x, width, after.width)
        local_y = _clamp_inside(local_y, height, after.height)
    cx, cy = _to_world(after, local_x, local_y)
    turned = after.rotation - before.rotation if turn else 0
    rotation = round((token.rotation + turned) % 360, 2)
    return (
        clamp(round(cx - width / 2, 2)),
        clamp(round(cy - height / 2, 2)),
        width,
        height,
        0.0 if rotation == 360 else rotation,
    )


def is_effect_marker(obj):
    """Whether a marker is an area effect (else a position marker)."""
    return isinstance(obj.data, dict) and obj.data.get("group") == "effect"


def _grid_snaps(obj):
    """Whether objects moved onto this battlemap snap to its cells (``grid.snap``)."""
    grid = obj.data.get("grid") if isinstance(obj.data, dict) else None
    return not isinstance(grid, dict) or grid.get("snap") is not False


def snap_position(battlemap, size, x, y, width, height):
    """Top left of a ``width`` × ``height`` box centred on x/y, snapped to the
    battlemap's cells like the client's ``snapPosition``: about one cell or
    larger aligns its edges with grid lines, smaller ones sit in a cell's
    centre."""
    offset_x, offset_y = _grid_offsets(battlemap, size)
    local_x, local_y = _to_local(battlemap, x, y)

    def snap(centre, extent, offset):
        if extent >= size * 0.75:
            return (
                _round_half_up((centre - extent / 2 - offset) / size) * size
                + offset
                + extent / 2
            )
        return math.floor((centre - offset) / size) * size + offset + size / 2

    cx, cy = _to_world(
        battlemap, snap(local_x, width, offset_x), snap(local_y, height, offset_y)
    )
    return round(cx - width / 2, 2), round(cy - height / 2, 2)


def battlemap_changed(before, after):
    """Whether an update of ``before`` to ``after`` carries the tokens on it.

    That is when ``after`` is a map-layer object with an enabled grid and
    its box changed (move, resize, rotation) or its grid size changed,
    including the grid being switched on. Offset, colour and opacity alone
    don't count, nor does switching the grid off.
    """
    if after.layer != TableObject.LAYER_MAP:
        return False
    new = _grid_size(after)
    if new is None:
        return False
    return _box(before) != _box(after) or _grid_size(before) != new


def carry_tokens_on(battlemap, before, include_hidden=True):
    """Carry the tokens on ``battlemap`` along with its change; return them.

    ``before`` is an unsaved copy of the map before the change: a token
    belongs to it when, by the battlemap rule, it is the topmost gridded
    map-layer object under the token's centre, counting the map as gridded
    even if its old grid was off. Each token gets ``carried_token_box``.
    Locked tokens are carried only when the map's box changed, and keep
    their size; hidden ones only with ``include_hidden`` (the GM's
    updates), so a player never shifts what they can't see. Measures, props
    and paths are carried like locked tokens, scaling with a map resize (see
    ``carried_token_box``); a path only when it lies completely on the map
    (``battlemap_under_box``), and its nodes scale with its box. Call inside the
    transaction that saves the map; the tokens are locked in ``pk`` order.
    """
    table = battlemap.table
    box_changed = _box(before) != _box(battlemap)
    maps = [before if obj.pk == battlemap.pk else obj for obj in _battlemaps(table)]
    sizes = {battlemap.pk: _grid_size(before) or _grid_size(battlemap)}
    tokens = (
        TableObject.objects.select_for_update(of=("self",))
        .filter(table=table)
        .filter(
            # A grid-only change rescales unlocked tokens; a box change
            # carries every token, measure and prop on the map.
            kind__in=(TableObject.KIND_TOKEN, TableObject.KIND_MARKER, *METRIC_KINDS)
            if box_changed
            else (TableObject.KIND_TOKEN,)
        )
        .filter(**({} if include_hidden else {"hidden": False}))
        .filter(**({} if box_changed else {"locked": False}))
        .select_related(
            "table",
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
            "character_vehicle__vehicle",
            "character_vehicle__character",
        )
        .prefetch_related("controlled_by")
        # A stable lock order, so concurrent carries can't deadlock.
        .order_by("pk")
    )
    changed = []
    now = timezone.now()
    fields = ("x", "y", "width", "height", "rotation")
    reshaped = False
    for token in tokens:
        if token.kind == TableObject.KIND_PATH:
            on = battlemap_under_box(maps, token, exclude=token.pk, grid_sizes=sizes)
        else:
            cx, cy = token.x + token.width / 2, token.y + token.height / 2
            on = battlemap_at(maps, cx, cy, exclude=token.pk, grid_sizes=sizes)
        if on is not before:
            continue
        # An effect marker scales with the map like a measure; a position
        # marker only moves, at its size and upright.
        effect = token.kind == TableObject.KIND_MARKER and is_effect_marker(token)
        position = token.kind == TableObject.KIND_MARKER and not effect
        box = carried_token_box(
            token,
            before,
            battlemap,
            locked=token.locked or position,
            measure=token.kind in METRIC_KINDS or token.kind == TableObject.KIND_MARKER,
            turn=not position,
        )
        if effect and (box[2], box[3]) != (
            effect_extent(box[2]),
            effect_extent(box[3]),
        ):
            # A map scaled a lot keeps its effects within their bounds, centred.
            width, height = effect_extent(box[2]), effect_extent(box[3])
            box = (
                round(box[0] + (box[2] - width) / 2, 2),
                round(box[1] + (box[3] - height) / 2, 2),
                width,
                height,
                box[4],
            )
        if box == _box(token):
            continue
        if token.kind == TableObject.KIND_PATH and box[2:4] != (
            token.width,
            token.height,
        ):
            # A path's nodes are box-local px: they scale with its box.
            token.data = {
                **token.data,
                "nodes": scaled_path_nodes(
                    token.data.get("nodes", []),
                    box[2] / token.width,
                    box[3] / token.height,
                ),
            }
            reshaped = True
        for field, value in zip(fields, box, strict=True):
            setattr(token, field, value)
        token.modified_at = now
        changed.append(token)
    TableObject.objects.bulk_update(
        changed, [*fields, "modified_at", *(("data",) if reshaped else ())]
    )
    return changed


def participant_ids(table):
    """The GM and the players; a master plot's table has neither to name."""
    if not table.campaign_id:
        return set()
    campaign = table.campaign
    ids = set(
        campaign.character_set.exclude(created_by=None).values_list(
            "created_by_id", flat=True
        )
    )
    if campaign.created_by_id:
        ids.add(campaign.created_by_id)
    return ids


def apply_patch(obj, patch):
    """Apply a cleaned patch to ``obj`` and save it."""
    controlled_by = patch.pop("controlled_by", None)
    for field, value in patch.items():
        if field == "data":
            merged = {**obj.data, **value}
            if len(json.dumps(merged)) > MAX_DATA_BYTES:
                raise ProtocolError(_("data is too large"))
            obj.data = merged
        else:
            setattr(obj, field, value)
    obj.save()
    if controlled_by is not None:
        obj.controlled_by.set(controlled_by)


def group_send(group, message, exclude=None):
    async_to_sync(get_channel_layer().group_send)(
        group, {"type": "table.message", "message": message, "exclude": exclude}
    )


def broadcast_upserted(obj, was_hidden=False, by=None, die=None, fling=None):
    """Send ``obj`` to the GM, and to the players only while they may see it.

    ``was_hidden``: whether it was hidden from players before the change
    (hidden or fogged). Players get ``object.deleted`` when it has just become
    hidden from them, so a hidden object never stays on (or reaches) a
    player's screen. ``by``: the id of the user whose ``object.update`` this
    is, like a preview's; the clients draw a moved token's trail in that
    user's colour and style. ``die``: ``{action, value}`` after ``die.set``
    or ``die.roll`` (and a toss that rolls), so clients turn or tumble the
    die. ``fling``: ``{ms}`` after a toss, so clients let it fly to its box.
    The GM's message carries ``as_dict(for_gm=True)`` (the object's plot
    item), the players' (viewers included) ``as_dict()``.
    """
    table = obj.table
    extra = {}
    if by is not None:
        extra["by"] = by
    if die is not None:
        extra["die"] = die
    if fling is not None:
        extra["fling"] = fling
    broadcast_gm_upserted(obj, **extra)
    if not obj.hidden_from_players:
        group_send(
            table.players_group,
            {"type": "object.upserted", "object": obj.as_dict(), **extra},
        )
    elif not was_hidden:
        group_send(table.players_group, {"type": "object.deleted", "id": str(obj.pk)})


def broadcast_gm_upserted(obj, **extra):
    """Send ``obj`` in the GM's shape to the GM group alone, e.g. after its
    plot item changed, which players never learn of."""
    group_send(
        obj.table.gm_group,
        {"type": "object.upserted", "object": obj.as_dict(for_gm=True), **extra},
    )


def broadcast_deleted(table, object_id, was_hidden):
    """Tell everyone ``object_id`` is gone; players only if they could see it."""
    message = {"type": "object.deleted", "id": str(object_id)}
    group_send(table.gm_group, message)
    if not was_hidden:
        group_send(table.players_group, message)


# A forgotten showcase expires after a long session; reconnects within it see it.
SHOWCASE_SECONDS = 12 * 60 * 60


def _showcase_key(table):
    return f"table:{table.pk}:showcase"


def get_showcase(table):
    """The image the GM currently shows everyone, or None.

    It lives in the shared cache for ``SHOWCASE_SECONDS``, so every web
    process and every reconnect sees it; it doesn't need to survive a cache
    flush.
    """
    return cache.get(_showcase_key(table))


def set_showcase(table, showcase):
    """Show ``showcase`` (from ``sources.showcase``) to everyone, or hide it."""
    if showcase is None:
        cache.delete(_showcase_key(table))
    else:
        cache.set(_showcase_key(table), showcase, timeout=SHOWCASE_SECONDS)
    message = {"type": "showcase", "showcase": showcase}
    group_send(table.gm_group, message)
    group_send(table.players_group, message)


def show_on_campaign_tables(campaign, showcase):
    """Show ``showcase`` on every table of ``campaign``, e.g. from the campaign page."""
    for table in Table.objects.filter(campaign=campaign):
        set_showcase(table, showcase)


def broadcast_preview(table, object_id, hidden, patch, user_id, exclude):
    message = {
        "type": "object.preview",
        "id": str(object_id),
        "patch": patch,
        "by": user_id,
    }
    group_send(table.gm_group, message, exclude=exclude)
    if not hidden:
        group_send(table.players_group, message, exclude=exclude)


def clean_point(content):
    """The world position of a ping."""
    return {"x": _number("x", content.get("x")), "y": _number("y", content.get("y"))}


def clean_rect(value):
    """A world rectangle ``{x, y, width, height}``; width and height are > 0."""
    if not isinstance(value, dict):
        raise ProtocolError(_("rect must be an object"))
    return {
        field: _number(field, value.get(field))
        for field in ("x", "y", "width", "height")
    }


def centre_rect(rect, x, y):
    """``rect`` moved so its centre lies on x/y, kept inside the coordinate range."""
    x, y = _number("x", x), _number("y", y)
    width, height = rect["width"], rect["height"]
    return {
        "x": max(-MAX_COORDINATE, min(x - width / 2, MAX_COORDINATE - width)),
        "y": max(-MAX_COORDINATE, min(y - height / 2, MAX_COORDINATE - height)),
        "width": width,
        "height": height,
    }


def gather_token_positions(tokens, point, locked=(), gap=24):
    """Free-form rings for PC/pet tokens, clear of each other and locked tokens.

    A token's half-diagonal encloses even a rotated box. Ring spacing uses the
    largest such radius on each ring, so no grid or pairwise placement search
    is needed. Larger tokens take the inner rings. The formation's bounding
    centre is the requested point unless a locked token blocks that space.
    """
    if not tokens:
        return {}

    def radius(token):
        return math.hypot(token.width, token.height) / 2

    ordered = sorted(tokens, key=lambda token: (-radius(token), str(token.pk)))
    fixed = [
        (token.x + token.width / 2, token.y + token.height / 2, radius(token))
        for token in locked
    ]
    placed = []
    previous_radius = previous_token_radius = 0
    offset = 0
    ring_number = 1
    while offset < len(ordered):
        count = min(6 * ring_number, len(ordered) - offset)
        ring = ordered[offset : offset + count]
        largest = max(radius(token) for token in ring)
        spacing = 2 * largest + gap
        own_radius = spacing / (2 * math.sin(math.pi / count)) if count > 1 else 0
        ring_radius = max(
            own_radius,
            previous_radius + previous_token_radius + largest + gap if offset else 0,
        )
        while True:
            positions = [
                (
                    point["x"]
                    + ring_radius
                    * math.cos(-math.pi / 2 + 2 * math.pi * index / count),
                    point["y"]
                    + ring_radius
                    * math.sin(-math.pi / 2 + 2 * math.pi * index / count),
                )
                for index in range(count)
            ]
            blocked = [
                math.hypot(fx - point["x"], fy - point["y"]) + fr + largest + gap
                for (cx, cy), token in zip(positions, ring, strict=True)
                for fx, fy, fr in fixed
                if math.hypot(cx - fx, cy - fy) < radius(token) + fr + gap
            ]
            if not blocked:
                break
            ring_radius = max(ring_radius + gap, *blocked)
            if ring_radius > 2 * MAX_COORDINATE:
                raise ProtocolError(_("formation is too large"))
        placed.extend(zip(ring, positions, strict=True))
        previous_radius, previous_token_radius = ring_radius, largest
        offset += count
        ring_number += 1

    if fixed:
        shift_x = shift_y = 0
    else:
        left = min(cx - radius(token) for token, (cx, _cy) in placed)
        right = max(cx + radius(token) for token, (cx, _cy) in placed)
        top = min(cy - radius(token) for token, (_cx, cy) in placed)
        bottom = max(cy + radius(token) for token, (_cx, cy) in placed)
        shift_x = point["x"] - (left + right) / 2
        shift_y = point["y"] - (top + bottom) / 2
    boxes = {
        token.pk: {
            "x": cx + shift_x - token.width / 2,
            "y": cy + shift_y - token.height / 2,
        }
        for token, (cx, cy) in placed
    }
    for axis in ("x", "y"):
        low = -MAX_COORDINATE - min(box[axis] for box in boxes.values())
        dimension = "width" if axis == "x" else "height"
        high = MAX_COORDINATE - max(
            boxes[token.pk][axis] + getattr(token, dimension) for token in tokens
        )
        if low > high:
            raise ProtocolError(_("formation is too large"))
        shift = max(low, min(0, high))
        for box in boxes.values():
            box[axis] += shift
    if fixed and any(
        math.hypot(
            boxes[token.pk]["x"] + token.width / 2 - fx,
            boxes[token.pk]["y"] + token.height / 2 - fy,
        )
        < radius(token) + fr + gap
        for token in tokens
        for fx, fy, fr in fixed
    ):
        raise ProtocolError(_("formation is too large"))
    return boxes


def gather_boxes(table, tokens, point, locked=()):
    """Where the GM's gather puts ``tokens``: ``{pk: patch}``.

    Free-form rings around ``point`` (``gather_token_positions``). When
    ``point`` lies on a battlemap that snaps, the tokens belong to it: each
    takes its grid like a token dragged onto it (``scaled_token_box``, its
    size unchanged if it is on that map already) and lands on its cells
    (``snap_position``), so the map carries them from then on.
    """
    maps = _battlemaps(table)
    target = battlemap_at(maps, point["x"], point["y"])
    size = _grid_size(target) if target is not None else None
    if target is None or not _grid_snaps(target):
        return gather_token_positions(tokens, point, locked)
    sized = []
    for token in tokens:
        cx, cy = token.x + token.width / 2, token.y + token.height / 2
        here = battlemap_at(maps, cx, cy, exclude=token.pk)
        if here is not None and here.pk == target.pk:
            width, height = token.width, token.height
        else:
            from_size = _grid_size(here) if here is not None else None
            _x, _y, width, height = scaled_token_box(token, from_size, size)
        sized.append(
            SimpleNamespace(
                pk=token.pk,
                x=cx - width / 2,
                y=cy - height / 2,
                width=width,
                height=height,
            )
        )
    positions = gather_token_positions(sized, point, locked)
    boxes = {}
    for token in sized:
        x, y = positions[token.pk]["x"], positions[token.pk]["y"]
        x, y = snap_position(
            target,
            size,
            x + token.width / 2,
            y + token.height / 2,
            token.width,
            token.height,
        )
        boxes[token.pk] = {
            "x": clamp(x),
            "y": clamp(y),
            "width": token.width,
            "height": token.height,
        }
    return boxes


def broadcast_ping(table, ping, exclude):
    """Send a ping to everyone at the table except the pinging socket.

    A ping only carries a position, who sent it and the sender's ping style
    (``preferences.PING_STYLES``), so players may get the GM's pings and
    each other's.
    """
    message = {"type": "ping", **ping}
    group_send(table.gm_group, message, exclude=exclude)
    group_send(table.players_group, message, exclude=exclude)


def broadcast_ruler(table, ruler, exclude):
    """Send a measurement in progress to everyone at the table but its sender.

    Like a ping it carries only points and who measures, so players may get
    the GM's and each other's.
    """
    message = {"type": "ruler", **ruler}
    group_send(table.gm_group, message, exclude=exclude)
    group_send(table.players_group, message, exclude=exclude)


def broadcast_cursor(table, cursor, exclude):
    """Send a ghost cursor (``cursor``) or its end (``cursor.leave``) to
    everyone at the table but its sender; nothing is stored."""
    group_send(table.gm_group, cursor, exclude=exclude)
    group_send(table.players_group, cursor, exclude=exclude)


def broadcast_view_pull(table, rect, user_id):
    """Move every player's camera to the world rectangle the GM sees."""
    group_send(table.players_group, {"type": "view.pull", "rect": rect, "by": user_id})
