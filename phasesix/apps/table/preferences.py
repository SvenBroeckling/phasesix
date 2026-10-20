"""The user's table preferences: the frame of their tokens and their ping style.

Unlike the dice preferences, which travel in every roll, other members see
these on tokens: a player's frame shows on the tokens of their characters and
pets, the GM's on every other token (foes, NPCs, unowned tokens). The state of
a table carries them as ``looks`` (see ``table_looks``), and saving sends a
``looks`` message to the open tables of the user's campaigns.
"""

from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from apps.table import protocol
from apps.table.models import Table, TablePreferences

# The client keeps the matching registries (``tokenFrames.js``, ``Ping.js``);
# a name that is not listed here is never stored or sent.
TOKEN_FRAMES = (
    "classic",
    "vine",
    "wood",
    "circuit",
    "runestone",
    "filigree",
    "rivets",
    "crystal",
    "ember",
    "arcane",
    "bone",
    "coral",
    "celestial",
    "thorns",
    "gears",
    "neon",
)
PING_STYLES = (
    "ripple",
    "beacon",
    "starburst",
    "crosshair",
    "heart",
    "runes",
    "splash",
    "lightning",
    "arrow",
    "flame",
)
DEFAULT_TOKEN_FRAME = "classic"
DEFAULT_PING_STYLE = "ripple"
FIELDS = {"token_frame": TOKEN_FRAMES, "ping_style": PING_STYLES}


class PreferencesError(ValueError):
    pass


def _values(prefs):
    """Stored values, with defaults for missing or retired names."""
    token_frame = DEFAULT_TOKEN_FRAME
    ping_style = DEFAULT_PING_STYLE
    if prefs is not None:
        if prefs.token_frame in TOKEN_FRAMES:
            token_frame = prefs.token_frame
        if prefs.ping_style in PING_STYLES:
            ping_style = prefs.ping_style
    return {"token_frame": token_frame, "ping_style": ping_style}


def ping_style(user):
    """The style the user's pings show in, for everyone (``ping`` messages)."""
    return preferences(user)["ping_style"]


def preferences(user):
    """The user's token frame and ping style, defaults filling the gaps."""
    prefs = None
    if user is not None and user.is_authenticated:
        prefs = TablePreferences.objects.filter(user=user).first()
    return _values(prefs)


def clean_preferences(data):
    """Validate a (partial) update ``{token_frame?, ping_style?}``."""
    if not isinstance(data, dict):
        raise PreferencesError(_("Expected a JSON object."))
    unknown = set(data) - set(FIELDS)
    if unknown:
        raise PreferencesError(
            _("Unknown field: %(field)s") % {"field": sorted(unknown)[0]}
        )
    if "token_frame" in data and data["token_frame"] not in TOKEN_FRAMES:
        raise PreferencesError(_("Unknown token frame."))
    if "ping_style" in data and data["ping_style"] not in PING_STYLES:
        raise PreferencesError(_("Unknown ping style."))
    return dict(data)


def save_preferences(user, data):
    """Apply a validated update, tell the user's open tables and return the result."""
    cleaned = clean_preferences(data)
    with transaction.atomic():
        prefs, _created = TablePreferences.objects.select_for_update().get_or_create(
            user=user
        )
        changed = [
            field for field, value in cleaned.items() if getattr(prefs, field) != value
        ]
        for field in changed:
            setattr(prefs, field, cleaned[field])
        if changed:
            prefs.save()
        if "token_frame" in changed:
            transaction.on_commit(lambda: broadcast_looks(user))
    return _values(prefs)


def _gm_id(table):
    if table.campaign_id:
        return table.campaign.created_by_id
    return table.plot.created_by_id if table.plot_id else None


def table_looks(table):
    """The token frames of a table's members, as its clients resolve them.

    ``gm`` is the GM's frame; ``characters`` maps the id of every player
    character of the campaign to its player's frame (a pet uses its owner's).
    Tokens of other characters (the plot's NPCs) and of foes use ``gm``.
    """
    gm_id = _gm_id(table)
    owners = {}
    if table.campaign_id:
        owners = dict(
            table.campaign.player_characters()
            .exclude(created_by=None)
            .values_list("pk", "created_by_id")
        )
    user_ids = {*owners.values(), *([gm_id] if gm_id else [])}
    frames = {
        prefs.user_id: _values(prefs)["token_frame"]
        for prefs in TablePreferences.objects.filter(user_id__in=user_ids)
    }
    return {
        "gm": frames.get(gm_id, DEFAULT_TOKEN_FRAME),
        "characters": {
            str(pk): frames.get(user_id, DEFAULT_TOKEN_FRAME)
            for pk, user_id in owners.items()
        },
    }


def broadcast_looks(user):
    """Send the new ``looks`` to every open table where ``user`` takes part."""
    _send_looks(
        Table.objects.filter(
            Q(campaign__created_by=user)
            | Q(campaign__character__created_by=user)
            | Q(campaign=None, plot__created_by=user)
        )
    )


def broadcast_campaign_looks(campaign_ids):
    """Send fresh ``looks`` to the open tables of these campaigns: a player
    character joined, left or became an NPC (see ``signals``)."""
    _send_looks(Table.objects.filter(campaign_id__in=campaign_ids))


def _send_looks(tables):
    for table in tables.distinct().select_related("campaign", "plot"):
        message = {"type": "looks", "looks": table_looks(table)}
        protocol.group_send(table.gm_group, message)
        protocol.group_send(table.players_group, message)
