"""Validation of table object changes and the broadcasts that follow them.

The websocket consumer and the upload view share this module, so both send
exactly the same messages and filter hidden objects the same way.
"""

import json
import math

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from apps.table.models import TableObject

TRANSFORM_FIELDS = ("x", "y", "width", "height", "rotation")
UPDATE_FIELDS = (*TRANSFORM_FIELDS, "z", "name", "data")
GM_ONLY_FIELDS = ("hidden", "locked", "layer", "controlled_by")
GM_FIELDS = (*UPDATE_FIELDS, *GM_ONLY_FIELDS)
PLAYER_FIELDS = TRANSFORM_FIELDS
CREATE_FIELDS = (*GM_FIELDS, "character_id", "campaign_foe_id")
CREATE_KINDS = (TableObject.KIND_NOTE, TableObject.KIND_TOKEN, TableObject.KIND_MAP)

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
}

MAX_COORDINATE = 1_000_000
MAX_Z = 1_000_000_000
MAX_DATA_BYTES = 64 * 1024
LAYERS = {layer for layer, _label in TableObject.LAYER_CHOICES}


class ProtocolError(Exception):
    pass


def _number(field, value):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProtocolError(f"{field} must be a number")
    value = float(value)
    if not math.isfinite(value) or abs(value) > MAX_COORDINATE:
        raise ProtocolError(f"{field} is out of range")
    if field in ("width", "height") and value <= 0:
        raise ProtocolError(f"{field} must be positive")
    return value


def _clean_value(table, field, value):
    if field in TRANSFORM_FIELDS:
        return _number(field, value)
    if field == "z":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProtocolError("z must be an integer")
        if abs(value) > MAX_Z:
            raise ProtocolError("z is out of range")
        return value
    if field == "name":
        if not isinstance(value, str):
            raise ProtocolError("name must be a string")
        return value[: TableObject._meta.get_field("name").max_length]
    if field == "data":
        if not isinstance(value, dict):
            raise ProtocolError("data must be an object")
        return value
    if field in ("hidden", "locked"):
        if not isinstance(value, bool):
            raise ProtocolError(f"{field} must be a boolean")
        return value
    if field == "layer":
        if value not in LAYERS:
            raise ProtocolError("unknown layer")
        return value
    if field == "controlled_by":
        if not isinstance(value, list) or not all(
            isinstance(user_id, int) and not isinstance(user_id, bool)
            for user_id in value
        ):
            raise ProtocolError("controlled_by must be a list of user ids")
        if not set(value) <= participant_ids(table):
            raise ProtocolError("controlled_by may only name campaign members")
        return sorted(set(value))
    if field == "character_id":
        if value is None:
            return None
        if not table.campaign.characters().filter(pk=value).exists():
            raise ProtocolError("unknown character")
        return value
    if field == "campaign_foe_id":
        if value is None:
            return None
        if not table.campaign.campaignfoe_set.filter(pk=value).exists():
            raise ProtocolError("unknown campaign foe")
        return value
    raise ProtocolError(f"unknown field {field}")


def clean_patch(table, patch, allowed_fields):
    """Validate a patch and return its cleaned values.

    Raises ``ProtocolError`` if the patch is not an object, names a field
    outside ``allowed_fields`` or carries an invalid value. Nothing is applied
    partially.
    """
    if not isinstance(patch, dict):
        raise ProtocolError("patch must be an object")
    forbidden = sorted(set(patch) - set(allowed_fields))
    if forbidden:
        raise ProtocolError(f"not allowed to change {', '.join(forbidden)}")
    return {field: _clean_value(table, field, value) for field, value in patch.items()}


def participant_ids(table):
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
                raise ProtocolError("data is too large")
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


def broadcast_upserted(obj, was_hidden=False):
    """Send ``obj`` to the GM, and to the players only while it is visible.

    Players get ``object.deleted`` when the object has just been hidden, so a
    hidden object never stays on (or reaches) a player's screen.
    """
    table = obj.table
    message = {"type": "object.upserted", "object": obj.as_dict()}
    group_send(table.gm_group, message)
    if not obj.hidden:
        group_send(table.players_group, message)
    elif not was_hidden:
        group_send(table.players_group, {"type": "object.deleted", "id": str(obj.pk)})


def broadcast_deleted(table, object_id, was_hidden):
    message = {"type": "object.deleted", "id": str(object_id)}
    group_send(table.gm_group, message)
    if not was_hidden:
        group_send(table.players_group, message)


def broadcast_preview(obj, patch, user_id, exclude):
    table = obj.table
    message = {
        "type": "object.preview",
        "id": str(obj.pk),
        "patch": patch,
        "by": user_id,
    }
    group_send(table.gm_group, message, exclude=exclude)
    if not obj.hidden:
        group_send(table.players_group, message, exclude=exclude)
