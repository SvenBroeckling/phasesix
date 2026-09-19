"""Unguessable websocket room names.

Rooms stay open to anonymous users, so the room name itself is the secret:
campaign and character rooms carry an HMAC token derived from SECRET_KEY,
and party pad rooms use the pad's random UUID.
"""

import hmac
import uuid

from django.utils.crypto import salted_hmac

ROOM_KINDS = ("campaign", "character")
_SALT = "campaigns.ws_rooms"


def room_name(kind, pk):
    token = salted_hmac(_SALT, f"{kind}-{pk}").hexdigest()[:24]
    return f"{kind}-{pk}-{token}"


def is_valid_room_name(name):
    kind, _, rest = name.partition("-")
    if kind in ROOM_KINDS:
        pk = rest.partition("-")[0]
        return pk.isdigit() and hmac.compare_digest(name, room_name(kind, pk))
    try:
        uuid.UUID(name)
    except ValueError:
        return False
    return True
