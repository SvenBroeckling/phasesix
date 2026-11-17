"""The user's table preferences: the frame of their tokens, their ping style,
their colour, their cursor style and their movement trail.

Unlike the dice preferences, which travel in every roll, other members see
these on tokens: a player's frame shows on the tokens of their characters and
pets, the GM's on every other token (foes, NPCs, unowned tokens). A user's
colour marks their pings, rulers and the like for everyone; blank means the
automatic colour the client derives from the user id. A user's trail is what
the tokens they move leave behind, on everyone's screen. The state of
a table carries them as ``looks`` (see ``table_looks``), and saving sends a
``looks`` message to the open tables of the user's campaigns.
"""

import re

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
    "stainedglass",
    "rope",
    "feathers",
    "scales",
    "hexshield",
    "tentacles",
    "chains",
    "lightning",
    "radiant",
    "web",
    "helm",
    "porthole",
    "lifebuoy",
    "compassrose",
    "waves",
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
    "compass",
    "portal",
    "bell",
    "eye",
    "feather",
    "anchor",
    "cannonball",
    "spyglass",
)
# The client's ghost cursor styles (cursorStyles.js CURSOR_STYLES).
CURSOR_STYLES = (
    "arrow",
    "hand",
    "crosshair",
    "orb",
    "quill",
    "wand",
    "comet",
    "rune",
    "compass",
    "pixel",
    "sword",
    "magnifier",
    "lantern",
    "wisp",
    "eye",
    "cutlass",
    "spyglass",
    "hook",
)
# The client's movement trails (userTrails.js TOKEN_TRAIL_STYLES).
TRAIL_STYLES = (
    "none",
    "steps",
    "stars",
    "sparks",
    "rainbow",
    "wake",
    "paws",
    "hooves",
    "hearts",
    "petals",
    "blood",
    "ghosts",
)
DEFAULT_TOKEN_FRAME = "classic"
DEFAULT_PING_STYLE = "ripple"
DEFAULT_CURSOR_STYLE = "arrow"
DEFAULT_TRAIL_STYLE = "steps"
FIELDS = ("token_frame", "ping_style", "color", "cursor_style", "trail_style")
# A change of these shows on other members' screens through ``looks``.
LOOKS_FIELDS = {"token_frame", "color", "trail_style"}
# Always used with fullmatch: "$" in a match would let a trailing newline through.
COLOR_RE = re.compile(r"#[0-9a-f]{6}")


class PreferencesError(ValueError):
    pass


def _values(prefs):
    """Stored values, with defaults for missing or retired names."""
    token_frame = DEFAULT_TOKEN_FRAME
    ping_style = DEFAULT_PING_STYLE
    color = ""
    cursor_style = DEFAULT_CURSOR_STYLE
    trail_style = DEFAULT_TRAIL_STYLE
    if prefs is not None:
        if prefs.token_frame in TOKEN_FRAMES:
            token_frame = prefs.token_frame
        if prefs.ping_style in PING_STYLES:
            ping_style = prefs.ping_style
        if COLOR_RE.fullmatch(prefs.color or ""):
            color = prefs.color
        if prefs.cursor_style in CURSOR_STYLES:
            cursor_style = prefs.cursor_style
        if prefs.trail_style in TRAIL_STYLES:
            trail_style = prefs.trail_style
    return {
        "token_frame": token_frame,
        "ping_style": ping_style,
        "color": color,
        "cursor_style": cursor_style,
        "trail_style": trail_style,
    }


def ping_style(user):
    """The style the user's pings show in, for everyone (``ping`` messages)."""
    return preferences(user)["ping_style"]


def cursor_style(user):
    """The style the user's ghost cursor shows in, for everyone (``cursor`` messages)."""
    return preferences(user)["cursor_style"]


def preferences(user):
    """The user's preferences (``FIELDS``), defaults filling the gaps."""
    prefs = None
    if user is not None and user.is_authenticated:
        prefs = TablePreferences.objects.filter(user=user).first()
    return _values(prefs)


def clean_preferences(data):
    """Validate a (partial) update of some of ``FIELDS``.

    ``color`` is ``#rrggbb`` (stored in lower case) or blank for the automatic one.
    """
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
    if "cursor_style" in data and data["cursor_style"] not in CURSOR_STYLES:
        raise PreferencesError(_("Unknown cursor style."))
    if "trail_style" in data and data["trail_style"] not in TRAIL_STYLES:
        raise PreferencesError(_("Unknown trail style."))
    cleaned = dict(data)
    if "color" in data:
        color = data["color"].lower() if isinstance(data["color"], str) else None
        if color != "" and (color is None or not COLOR_RE.fullmatch(color)):
            raise PreferencesError(_("A colour is #rrggbb or blank."))
        cleaned["color"] = color
    return cleaned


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
        if LOOKS_FIELDS & set(changed):
            transaction.on_commit(lambda: broadcast_looks(user))
    return _values(prefs)


def _gm_id(table):
    """Whose frame the GM's tokens wear: the campaign's creator, on a master
    plot's table the plot's. There every staff member is a GM (``Table.is_gm``),
    but the tokens can wear only one frame."""
    if table.campaign_id:
        return table.campaign.created_by_id
    return table.plot.created_by_id if table.plot_id else None


def table_looks(table, staff=True):
    """The token frames, colours and trails of a table's members, as its clients
    resolve them.

    ``gm`` is the frame of the GM's tokens and ``gm_id`` whose it is (see
    ``_gm_id``); ``characters`` maps the id of every player character of the
    campaign to its player's frame (a pet uses its owner's). Tokens of other
    characters (the plot's NPCs) and of foes use ``gm``.
    ``colors`` maps the id of every member who chose a colour to it; the
    others keep their automatic colour. ``trails`` maps the id of every member
    (the GM included) who chose another trail than the default to it: what the
    tokens that member moves leave behind, for everyone.

    The members are everyone ``Table.role_for`` lets act: the GM, everyone
    with a character in the campaign (``Campaign.is_player``, whatever the
    character) and, on a master plot's table, all staff. ``staff=False``
    leaves the staff out, for a snapshot nobody acts on (the preview).
    """
    gm_id = _gm_id(table)
    # Player characters wear their player's frame; any other character of
    # the campaign still makes its creator a player at the table.
    owners = {}
    user_ids = {gm_id} if gm_id else set()
    if table.campaign_id:
        characters = table.campaign.character_set.exclude(created_by=None)
        for pk, user_id, plot_id in characters.values_list(
            "pk", "created_by_id", "plot_id"
        ):
            user_ids.add(user_id)
            if plot_id is None:
                owners[pk] = user_id
    members = Q(user_id__in=user_ids)
    if staff and table.is_master:
        members |= Q(user__is_staff=True, user__is_active=True)
    values = {
        prefs.user_id: _values(prefs)
        for prefs in TablePreferences.objects.filter(members)
    }
    frames = {user_id: value["token_frame"] for user_id, value in values.items()}
    return {
        "colors": {
            str(user_id): value["color"]
            for user_id, value in values.items()
            if value["color"]
        },
        "trails": {
            str(user_id): value["trail_style"]
            for user_id, value in values.items()
            if value["trail_style"] != DEFAULT_TRAIL_STYLE
        },
        "gm": frames.get(gm_id, DEFAULT_TOKEN_FRAME),
        "gm_id": gm_id,
        "characters": {
            str(pk): frames.get(user_id, DEFAULT_TOKEN_FRAME)
            for pk, user_id in owners.items()
        },
    }


def broadcast_looks(user):
    """Send the new ``looks`` to every open table where ``user`` takes part.

    Staff are GMs of every master plot's table; of those only the ones with
    somebody at them are told (one cache read), the others get the looks when
    they are opened.
    """
    # Imported here: ``presence`` reads a viewer's colour from this module.
    from apps.table import presence

    tables = (
        Q(campaign__created_by=user)
        | Q(campaign__character__created_by=user)
        | Q(campaign=None, plot__created_by=user)
    )
    if user.is_staff:
        # ``plot__isnull=False``: without it the join is an outer one, and
        # every campaign table (which has no plot) would count as a master.
        masters = Table.objects.filter(
            plot__isnull=False,
            plot__campaign__isnull=True,
            plot__cloned_from__isnull=True,
        ).values_list("pk", flat=True)
        tables |= Q(pk__in=presence.tables_with_people(masters))
    _send_looks(Table.objects.filter(tables))


def broadcast_campaign_looks(campaign_ids):
    """Send fresh ``looks`` to the open tables of these campaigns: a player
    character joined, left or became an NPC (see ``signals``)."""
    _send_looks(Table.objects.filter(campaign_id__in=campaign_ids))


def _send_looks(tables):
    for table in tables.distinct().select_related("campaign", "plot"):
        message = {"type": "looks", "looks": table_looks(table)}
        protocol.group_send(table.gm_group, message)
        protocol.group_send(table.players_group, message)
