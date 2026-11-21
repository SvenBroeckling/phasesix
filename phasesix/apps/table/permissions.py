"""What players may create and change on a table (``settings["player_permissions"]``).

The GM sets it in the settings dialog (``table.update``); the table dict
carries it complete as ``player_permissions``. Per configurable kind there is
a ``create`` switch and one switch per property; a property guards some data
keys (and, for ``label``/``text``, the object's name). The defaults are what
players could always do: create and change measures and their own markers,
change the paths they control, nothing on notes, and ping; and place dice,
set and roll the dice they control and change their skin. Marker ownership
is fixed regardless of ``edit_all``.

A die's ``value`` switch also guards ``die.set`` and ``die.roll``; its
``sides`` and its name are the GM's (unguarded) once it is placed. A new
die's defaults depend on what is placed (it shows its highest value in its
creator's skin), so ``check_create`` takes them from the caller.

A property switch applies to objects the player controls; moving, resizing
and rotating them is always allowed. On create, a guarded value must be the
kind's default (the shape is free: drawing it is creating it); on update it
must stay as it is. See ``check_create`` and ``check_update``.

``edit_all`` (off by default) lets players move, change, copy and delete every
object they see and create every kind, past the switches above. Hidden,
locked, layer and controllers stay the GM's, locked objects stay locked,
uploads and adding plot or world material too. Like every switch it is read
afresh for each message, except that a drag preview may still be refused (or
allowed) for up to ``consumers.PREVIEW_CACHE_SECONDS`` after the GM changed it.
"""

from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import pgettext_lazy

from apps.table.models import TableObject
from apps.table.protocol import MEASURE_DEFAULTS, PATH_DEFAULTS, ProtocolError

MEASURE = TableObject.KIND_MEASURE
NOTE = TableObject.KIND_NOTE
PATH = TableObject.KIND_PATH
MARKER = TableObject.KIND_MARKER
DIE = TableObject.KIND_DIE
KINDS = (MEASURE, NOTE, PATH, DIE)
NAME = "name"

# Per kind: property -> the data keys it guards (``NAME``: the object's name).
PROPERTIES = {
    MEASURE: {
        "shape": ("shape", "angle"),
        "color": ("color",),
        "label": (NAME,),
    },
    NOTE: {
        "text": ("text", NAME),
        "style": ("style",),
        "font": ("font",),
        "size": ("size",),
        # A paper's colour and a text label's ink.
        "color": ("color", "ink"),
        "align": ("align",),
    },
    PATH: {
        "shape": ("nodes", "closed"),
        "style": ("style",),
        "color": ("color",),
        "width": ("width",),
        "spacing": ("spacing",),
        "opacity": ("opacity",),
        "markers": ("start", "end"),
        "label": ("label", "label_side", NAME),
        "motion": ("motion", "motion_speed", "animate"),
    },
    DIE: {
        "value": ("value",),
        "skin": ("skin",),
    },
}
DEFAULTS = {
    MEASURE: {"create": True, **dict.fromkeys(PROPERTIES[MEASURE], True)},
    NOTE: {"create": False, **dict.fromkeys(PROPERTIES[NOTE], False)},
    PATH: {"create": False, **dict.fromkeys(PROPERTIES[PATH], True)},
    DIE: {"create": True, **dict.fromkeys(PROPERTIES[DIE], True)},
    "ping": True,
    "edit_all": False,
}
# Table-wide switches beside the kinds.
SWITCHES = ("ping", "edit_all")
# What a new object of the kind has without the player choosing anything; a
# die's are the caller's (``check_create``).
CREATE_DEFAULTS = {
    MEASURE: MEASURE_DEFAULTS,
    NOTE: {"text": ""},
    PATH: PATH_DEFAULTS,
    DIE: {},
}
# Drawing a measure or path is choosing its shape.
FREE_ON_CREATE = "shape"


# Why a player's change is refused, per kind and property; ``None``: a key no
# switch guards (the GM's alone). One sentence each, so that translations can
# inflect the property and the kind together. The property names are those of
# the ``perm.prop.*`` labels.
REFUSALS = {
    (MEASURE, "shape"): pgettext_lazy(
        "table permissions", "Players may not change the shape of a measure."
    ),
    (MEASURE, "color"): pgettext_lazy(
        "table permissions", "Players may not change the colour of a measure."
    ),
    (MEASURE, "label"): pgettext_lazy(
        "table permissions", "Players may not change the label of a measure."
    ),
    (MEASURE, None): pgettext_lazy(
        "table permissions", "Players may not change this on a measure."
    ),
    (NOTE, "text"): pgettext_lazy(
        "table permissions", "Players may not change the text of a note."
    ),
    (NOTE, "style"): pgettext_lazy(
        "table permissions", "Players may not change the style of a note."
    ),
    (NOTE, "font"): pgettext_lazy(
        "table permissions", "Players may not change the font of a note."
    ),
    (NOTE, "size"): pgettext_lazy(
        "table permissions", "Players may not change the text size of a note."
    ),
    (NOTE, "color"): pgettext_lazy(
        "table permissions", "Players may not change the colour of a note."
    ),
    (NOTE, "align"): pgettext_lazy(
        "table permissions", "Players may not change the alignment of a note."
    ),
    (NOTE, None): pgettext_lazy(
        "table permissions", "Players may not change this on a note."
    ),
    (PATH, "shape"): pgettext_lazy(
        "table permissions", "Players may not change the shape of a path."
    ),
    (PATH, "style"): pgettext_lazy(
        "table permissions", "Players may not change the style of a path."
    ),
    (PATH, "color"): pgettext_lazy(
        "table permissions", "Players may not change the colour of a path."
    ),
    (PATH, "width"): pgettext_lazy(
        "table permissions", "Players may not change the width of a path."
    ),
    (PATH, "spacing"): pgettext_lazy(
        "table permissions", "Players may not change the spacing of a path."
    ),
    (PATH, "opacity"): pgettext_lazy(
        "table permissions", "Players may not change the opacity of a path."
    ),
    (PATH, "markers"): pgettext_lazy(
        "table permissions",
        "Players may not change the start and end markers of a path.",
    ),
    (PATH, "label"): pgettext_lazy(
        "table permissions", "Players may not change the label of a path."
    ),
    (PATH, "motion"): pgettext_lazy(
        "table permissions", "Players may not change the motion of a path."
    ),
    (PATH, None): pgettext_lazy(
        "table permissions", "Players may not change this on a path."
    ),
    (DIE, "value"): pgettext_lazy(
        "table permissions", "Players may not set or roll a die."
    ),
    (DIE, "skin"): pgettext_lazy(
        "table permissions", "Players may not change the skin of a die."
    ),
    (DIE, None): pgettext_lazy(
        "table permissions", "Players may not change this on a die."
    ),
}


def _clean_switches(kind, value, current):
    if not isinstance(value, dict):
        raise ProtocolError(_("%(field)s must be an object") % {"field": kind})
    merged = dict(current)
    for key, switch in value.items():
        if key not in DEFAULTS[kind]:
            raise ProtocolError(_("unknown field %(field)s") % {"field": key})
        if not isinstance(switch, bool):
            raise ProtocolError(_("%(field)s must be a boolean") % {"field": key})
        merged[key] = switch
    return merged


def player_permissions(table):
    """The table's player permissions, complete; broken stored parts fall back."""
    return permissions_from_settings(table.settings)


def current_permissions(table):
    """Like ``player_permissions``, read from the database: a player's socket
    holds the table since it connected, and the GM may have changed them."""
    settings = (
        type(table).objects.filter(pk=table.pk).values_list("settings", flat=True)
    )
    return permissions_from_settings(settings.first())


def permissions_from_settings(settings):
    stored = (settings or {}).get("player_permissions")
    result = {kind: dict(DEFAULTS[kind]) for kind in KINDS}
    result.update({key: DEFAULTS[key] for key in SWITCHES})
    if not isinstance(stored, dict):
        return result
    for kind in KINDS:
        if isinstance(stored.get(kind), dict):
            for key, switch in stored[kind].items():
                if key in DEFAULTS[kind] and isinstance(switch, bool):
                    result[kind][key] = switch
    for key in SWITCHES:
        if isinstance(stored.get(key), bool):
            result[key] = stored[key]
    return result


def clean_permissions(table, value):
    """The table's permissions after the partial ``value``."""
    if not isinstance(value, dict):
        raise ProtocolError(_("player_permissions must be an object"))
    result = player_permissions(table)
    for key, part in value.items():
        if key in KINDS:
            result[key] = _clean_switches(key, part, result[key])
        elif key in SWITCHES:
            if not isinstance(part, bool):
                raise ProtocolError(_("%(field)s must be a boolean") % {"field": key})
            result[key] = part
        else:
            raise ProtocolError(_("unknown field %(field)s") % {"field": key})
    return result


def _guarded(kind):
    """data key (or ``NAME``) -> property, for one kind."""
    return {key: prop for prop, keys in PROPERTIES[kind].items() for key in keys}


def _check(permissions, kind, before, after, free=()):
    """Refuse a change of a guarded value whose switch is off.

    ``before``/``after`` are ``(name, data)``. Keys a kind does not guard are
    the GM's alone (a note's only data are its guarded keys).
    """
    guarded = _guarded(kind)
    (name_before, data_before), (name_after, data_after) = before, after
    changed = {
        key
        for key in {*data_before, *data_after}
        if data_before.get(key) != data_after.get(key)
    }
    if name_before != name_after:
        changed.add(NAME)
    for key in sorted(changed):
        prop = guarded.get(key)
        if prop in free:
            continue
        if prop is None or not permissions[kind][prop]:
            raise ProtocolError(str(REFUSALS[kind, prop]))


def edits_all(permissions):
    """Whether players may change everything but the GM's fields (``edit_all``)."""
    return permissions["edit_all"]


def may_create(permissions, kind):
    return kind == MARKER or (kind in KINDS and permissions[kind]["create"])


def check_die_change(permissions):
    """Refuse a player's ``die.set`` or ``die.roll`` while the dice's
    ``value`` switch is off (``edit_all`` passes it, like every switch). Who
    may move the die is checked apart (``TableConsumer.check_player_may_move``).
    """
    if not edits_all(permissions) and not permissions[DIE]["value"]:
        raise ProtocolError(str(REFUSALS[DIE, "value"]))


def may_edit_marker(obj, user, is_gm):
    """Players may change their own unlocked markers, regardless of edit_all."""
    return is_gm or (
        user is not None
        and user.is_authenticated
        and not obj.locked
        and obj.created_by_id == user.pk
    )


def gatherable_character_tokens(table):
    """Existing PC and pet tokens of this campaign; exclude plot NPCs and foes."""
    if table.campaign_id is None:
        return TableObject.objects.none()
    return table.tableobject_set.filter(
        kind=TableObject.KIND_TOKEN, foe__isnull=True
    ).filter(
        Q(character__campaign_id=table.campaign_id)
        | Q(character_foe__character__campaign_id=table.campaign_id)
    )


def check_create(permissions, kind, name, data, defaults=None):
    """Refuse a player's new object of a kind or with a value they may not choose.

    ``defaults`` replace the kind's ``CREATE_DEFAULTS``: a die's, which
    depend on its sides and its creator (``protocol.die_data``).
    """
    if not may_create(permissions, kind):
        raise ProtocolError(_("only the game master may do this"))
    defaults = CREATE_DEFAULTS[kind] if defaults is None else defaults
    before = ("", dict(defaults))
    after = (name, {**defaults, **data})
    _check(permissions, kind, before, after, free=(FREE_ON_CREATE,))


def check_update(permissions, obj, name, data):
    """Refuse a player's change of a guarded value of ``obj`` whose switch is off.

    ``name`` and ``data`` are the object's values after the change.
    """
    if obj.kind not in KINDS:
        if name != obj.name or data != obj.data:
            raise ProtocolError(_("only the game master may do this"))
        return
    _check(
        permissions,
        obj.kind,
        (obj.name, obj.data or {}),
        (name, data),
    )
