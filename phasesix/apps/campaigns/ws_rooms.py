"""Unguessable websocket room names.

Rooms stay open to anonymous users, so the room name itself is the secret:
campaign and character rooms carry an HMAC token derived from SECRET_KEY.
"""

import hmac

from django.utils.crypto import salted_hmac

from phasesix.utils import websocket_url

ROOM_KINDS = ("campaign", "character")
_SALT = "campaigns.ws_rooms"  # HMAC salt; not a module path. Changing it invalidates live room names.


def room_name(kind, pk):
    # sha1 is the algorithm the live room names were made with.
    token = salted_hmac(_SALT, f"{kind}-{pk}", algorithm="sha1").hexdigest()[:24]
    return f"{kind}-{pk}-{token}"


def is_valid_room_name(name):
    kind, _, rest = name.partition("-")
    if kind not in ROOM_KINDS:
        return False
    pk = rest.partition("-")[0]
    return pk.isdigit() and hmac.compare_digest(name, room_name(kind, pk))


def room_url(request, name):
    """The socket URL of the campaign or character room ``name``."""
    return websocket_url(request, f"/ws/campaign/{name}/")
