"""Settings of a whole table: name, table cloth and defaults for new battlemaps.

The GM changes them with the websocket message ``table.update`` (the cloth
image through ``table:cloth``); everyone gets ``table.updated`` with the
table dict. ``grid_defaults`` fill a battlemap's grid when it is switched on
for the first time, and the grid of the seeded campaign map.
"""

import math
import re

from django.utils.translation import gettext as _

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
TABLE_FIELDS = ("name", "background_color", "cloth_mode", "grid_defaults")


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
        elif field == "cloth_mode":
            modes = [mode for mode, _label in table.CLOTH_MODE_CHOICES]
            if value not in modes:
                raise ProtocolError(_("cloth_mode must be tile or cover"))
            cleaned["cloth_mode"] = value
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
    for field in ("name", "background_color", "cloth_mode"):
        if field in cleaned:
            setattr(table, field, cleaned[field])
            fields.append(field)
    if "grid_defaults" in cleaned:
        table.settings = {
            **(table.settings or {}),
            "grid_defaults": cleaned["grid_defaults"],
        }
        fields.append("settings")
    table.save(update_fields=[*fields, "modified_at"])


def broadcast_table(table):
    """Send the table dict to everyone at the table."""
    message = {"type": "table.updated", "table": table.as_dict()}
    group_send(table.gm_group, message)
    group_send(table.players_group, message)
