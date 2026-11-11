"""Settings of a whole table: name, table cloth (colour, image, pattern),
defaults for new battlemaps, the start view, the animated effect, what
players may create and change (``permissions``) and whether everyone's ghost
cursors are shared (``cursors``).

The GM changes them with the websocket message ``table.update`` (the cloth
image through ``table:cloth``); everyone gets ``table.updated`` with the
table dict. ``grid_defaults`` fill a battlemap's grid when it is switched on
for the first time, and the grid of the seeded campaign map. ``start_view``
is where the camera starts: the world point in the middle of the screen and
the zoom, so it suits any screen size.
"""

import math
import re

from django.utils.translation import gettext as _

from apps.table.permissions import clean_permissions
from apps.table.protocol import (
    ProtocolError,
    clean_amount,
    clean_unit,
    group_send,
)

COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
MIN_GRID_SIZE = 8
MAX_GRID_SIZE = 1000
GRID_DEFAULTS = {
    "size": 64,
    "color": "#000000",
    "opacity": 0.4,
    "unit": "m",
    "amount": 1,
}
TABLE_FIELDS = (
    "name",
    "background_color",
    "pattern",
    "grid_defaults",
    "start_view",
    "effect",
    "player_permissions",
    "cursors",
)
# The cloth's patterns: the bundled ones (``static/table/patterns/<key>.svg``,
# the client's ``clothPatterns.js`` lists the same keys) and ``image``, the
# uploaded cloth image repeated on the table.
PATTERN_IMAGE = "image"
PATTERNS = (
    "grain",
    "linen",
    "marble",
    "planks",
    "flagstones",
    "cobbles",
    "hex",
    "argyle",
    "scales",
    "damask",
    "stars",
    "topo",
    "circuit",
    PATTERN_IMAGE,
)
# ``color`` None: derived from the background colour on the client.
PATTERN_DEFAULTS = {
    "enabled": False,
    "key": "linen",
    "color": None,
    "opacity": 0.3,
    "scale": 1.0,
}
MIN_PATTERN_SCALE = 0.25
MAX_PATTERN_SCALE = 4
# The camera's zoom limits (``Camera.js`` MIN_SCALE, MAX_SCALE).
MIN_VIEW_SCALE = 0.1
MAX_VIEW_SCALE = 6
MAX_VIEW_COORD = 1e6


def _number(field, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(_("%(field)s must be a number") % {"field": field})
    if not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError(_("%(field)s is out of range") % {"field": field})
    return value


def _color(field, value):
    if not isinstance(value, str) or not COLOR_RE.fullmatch(value):
        raise ProtocolError(
            _("%(field)s must be a colour like #1a2b3c") % {"field": field}
        )
    return value.lower()


def grid_defaults(table):
    """The table's defaults for new grids, complete and valid."""
    stored = (table.settings or {}).get("grid_defaults")
    defaults = dict(GRID_DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            try:
                defaults[key] = clean_grid_default(key, value)
            except ProtocolError:
                pass
    return defaults


def clean_grid_default(key, value):
    if key == "size":
        return _number("size", value, MIN_GRID_SIZE, MAX_GRID_SIZE)
    if key == "color":
        return _color("color", value)
    if key == "opacity":
        return _number("opacity", value, 0, 1)
    if key == "unit":
        return clean_unit(value)
    if key == "amount":
        return clean_amount(value)
    raise ProtocolError(_("unknown field %(field)s") % {"field": key})


def clean_pattern_value(key, value):
    if key == "enabled":
        if not isinstance(value, bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": "enabled"})
        return value
    if key == "key":
        if value not in PATTERNS:
            raise ProtocolError(_("unknown pattern"))
        return value
    if key == "color":
        return None if value is None else _color("color", value)
    if key == "opacity":
        return round(_number("opacity", value, 0, 1), 2)
    if key == "scale":
        return round(_number("scale", value, MIN_PATTERN_SCALE, MAX_PATTERN_SCALE), 2)
    raise ProtocolError(_("unknown field %(field)s") % {"field": key})


def pattern(table):
    """The cloth's pattern, complete and valid (``PATTERN_DEFAULTS`` fill in)."""
    stored = (table.settings or {}).get("pattern")
    result = dict(PATTERN_DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            try:
                result[key] = clean_pattern_value(key, value)
            except ProtocolError:
                pass
    return result


def clean_pattern(table, value):
    """A (partial) pattern change merged over the table's current pattern."""
    if not isinstance(value, dict):
        raise ProtocolError(_("pattern must be an object"))
    merged = pattern(table)
    for key, item in value.items():
        merged[key] = clean_pattern_value(key, item)
    return merged


def clean_start_view(value):
    """A start view ``{x, y, scale}``, rounded; ``None`` clears it."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"x", "y", "scale"}:
        raise ProtocolError(_("start_view must be an object with x, y and scale"))
    return {
        "x": round(_number("x", value["x"], -MAX_VIEW_COORD, MAX_VIEW_COORD), 2),
        "y": round(_number("y", value["y"], -MAX_VIEW_COORD, MAX_VIEW_COORD), 2),
        "scale": round(
            _number("scale", value["scale"], MIN_VIEW_SCALE, MAX_VIEW_SCALE), 4
        ),
    }


def start_view(table):
    """The table's start view, or ``None`` if it has none or it is broken."""
    try:
        return clean_start_view(table.start_view)
    except ProtocolError:
        return None


# ---- Animated table effect (B2) -------------------------------------------------
# ``settings["effect"]``: which animated effect plays over the table, on which
# layer and how strongly; see ``static/table/js/TableEffects.js``.
EFFECT_KINDS = (
    "none",
    "rain",
    "thunderstorm",
    "snow",
    "fog",
    "glow",
    "embers",
    "leaves",
    "fireflies",
    "sandstorm",
    "starfield",
    "ocean",
    "ocean_storm",
    "aurora",
    "blossoms",
    "underwater",
    "seagulls",
    "bioluminescence",
    "shallows",
    "tradewinds",
    "arcane",
    "hologram",
)
EFFECT_LAYERS = ("below", "above")
EFFECT_DEFAULTS = {"kind": "none", "layer": "below", "intensity": 0.6}
MIN_EFFECT_INTENSITY = 0.1


def clean_effect_value(key, value):
    if key == "kind":
        if value not in EFFECT_KINDS:
            raise ProtocolError(_("unknown effect"))
        return value
    if key == "layer":
        if value not in EFFECT_LAYERS:
            raise ProtocolError(_("layer must be below or above"))
        return value
    if key == "intensity":
        return round(_number("intensity", value, MIN_EFFECT_INTENSITY, 1), 2)
    raise ProtocolError(_("unknown field %(field)s") % {"field": key})


def table_effect(table):
    """The table's animated effect, complete and valid."""
    stored = (table.settings or {}).get("effect")
    effect = dict(EFFECT_DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            try:
                effect[key] = clean_effect_value(key, value)
            except ProtocolError:
                pass
    return effect


def clean_effect(table, value):
    """The table's effect after the partial ``value``."""
    if not isinstance(value, dict):
        raise ProtocolError(_("effect must be an object"))
    effect = table_effect(table)
    for key, part in value.items():
        effect[key] = clean_effect_value(key, part)
    return effect


# ---- Ghost cursors (GC2) ------------------------------------------------------------
# ``settings["cursors"]``: whether the players' and the GM's mouse pointers are
# shown to everyone at the table (``consumers.TableConsumer.cursor``).
CURSORS_DEFAULT = True


def cursors_enabled(table):
    """Whether the table shares ghost cursors (on unless the GM switched them off)."""
    stored = (table.settings or {}).get("cursors")
    return stored if isinstance(stored, bool) else CURSORS_DEFAULT


# ----------------------------------------------------------------------------------


def clean_table_patch(table, patch):
    """Validate a ``table.update`` patch; returns the cleaned values."""
    if not isinstance(patch, dict) or not patch:
        raise ProtocolError(_("patch must be a non-empty object"))
    cleaned = {}
    for field, value in patch.items():
        if field not in TABLE_FIELDS:
            raise ProtocolError(_("unknown field %(field)s") % {"field": field})
        if field == "name":
            if not isinstance(value, str) or not value.strip():
                raise ProtocolError(_("name must not be empty"))
            max_length = table._meta.get_field("name").max_length
            cleaned["name"] = value.strip()[:max_length]
        elif field == "background_color":
            cleaned["background_color"] = _color("background_color", value)
        elif field == "pattern":
            cleaned["pattern"] = clean_pattern(table, value)
        elif field == "start_view":
            cleaned["start_view"] = clean_start_view(value)
        elif field == "effect":
            cleaned["effect"] = clean_effect(table, value)
        elif field == "player_permissions":
            cleaned["player_permissions"] = clean_permissions(table, value)
        elif field == "cursors":
            if not isinstance(value, bool):
                raise ProtocolError(
                    _("%(field)s must be a boolean") % {"field": "cursors"}
                )
            cleaned["cursors"] = value
        else:
            if not isinstance(value, dict):
                raise ProtocolError(_("grid_defaults must be an object"))
            merged = grid_defaults(table)
            for key, default in value.items():
                merged[key] = clean_grid_default(key, default)
            cleaned["grid_defaults"] = merged
    return cleaned


def apply_table_patch(table, cleaned):
    """Save cleaned ``table.update`` values."""
    fields = []
    for field in ("name", "background_color", "start_view"):
        if field in cleaned:
            setattr(table, field, cleaned[field])
            fields.append(field)
    stored = {
        key: cleaned[key]
        for key in (
            "grid_defaults",
            "pattern",
            "effect",
            "player_permissions",
            "cursors",
        )
        if key in cleaned
    }
    if stored:
        table.settings = {**(table.settings or {}), **stored}
        fields.append("settings")
    table.save(update_fields=[*fields, "modified_at"])


def broadcast_table(table):
    """Send the table dict to everyone at the table."""
    message = {"type": "table.updated", "table": table.as_dict()}
    group_send(table.gm_group, message)
    group_send(table.players_group, message)
