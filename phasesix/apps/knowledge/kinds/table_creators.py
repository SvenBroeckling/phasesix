"""Creating table objects through the object list: one creator per ``kind``.

Writing ``/tables/<id>/objects/index.md`` creates an object. The ``kind``
field picks a creator from ``CREATORS``; the object list's intro shows each
creator with its fields, so a creator documents itself. A module that adds
creators decorates them with ``@register`` and is imported in ``paths.py``.

Every kind takes the ``COMMON_FIELDS``. ``create_object`` checks them,
asks the creator for the object's size, turns ``position`` into a box
(``table_placement``) and hands the creator its own fields and the
``values`` every object gets: the box plus ``name``, ``hidden``,
``locked`` and ``layer``. The creator makes the object the way the table's
websocket does (same cleaning, broadcast to open tables) and returns it.
"""

from django.core.exceptions import ValidationError

from apps.knowledge.kinds.table_placement import POSITION_HINT, parse_position, place
from apps.table.models import TableObject

CREATORS = {}
LAYERS = tuple(layer for layer, _label in TableObject.LAYER_CHOICES)
MAX_NAME = TableObject._meta.get_field("name").max_length
COMMON_FIELDS = {
    "kind": "What to create; one of the kinds below.",
    "name": f"The object's name, up to {MAX_NAME} characters (optional).",
    "position": POSITION_HINT,
    "hidden": "true hides the object from the players until the game master "
    "reveals it (default false).",
    "locked": "true keeps players and accidental drags from moving it (default false).",
    "layer": "map, objects or tokens, bottom to top (default: the kind's layer).",
}


class Creator:
    """Creates the table objects of one ``kind``.

    ``fields`` are the creator's own ``{name: hint}`` besides the
    ``COMMON_FIELDS``; ``required`` names those that must be given.
    """

    kind = None
    description = ""
    fields = {}
    required = ()
    layer = TableObject.LAYER_OBJECTS

    def size(self, table, fields):
        """``(width, height)`` in px of the new object, before it is placed."""
        raise NotImplementedError

    def create(self, table, user, fields, values):
        """Create, save and broadcast the object; return it.

        ``fields`` are the creator's own fields as given, ``values`` the box
        (``x, y, width, height, rotation``) and the common ``name``,
        ``hidden``, ``locked`` and ``layer``.
        """
        raise NotImplementedError


def register(creator_class):
    """Register a ``Creator`` subclass under its ``kind``; usable as a decorator."""
    CREATORS[creator_class.kind] = creator_class()
    return creator_class


def creators():
    """The registered creators, by kind."""
    return [CREATORS[kind] for kind in sorted(CREATORS)]


def _common(fields, creator):
    name = fields.get("name", "")
    if not isinstance(name, str):
        raise ValidationError("name: expected a string")
    if len(name.strip()) > MAX_NAME:
        raise ValidationError(f"name: at most {MAX_NAME} characters")
    values = {"name": name.strip()}
    for flag in ("hidden", "locked"):
        value = fields.get(flag, False)
        if not isinstance(value, bool):
            raise ValidationError(f"{flag}: expected true or false")
        values[flag] = value
    layer = fields.get("layer", creator.layer)
    if layer not in LAYERS:
        raise ValidationError(f"layer: one of {', '.join(LAYERS)}")
    values["layer"] = layer
    return values


def create_object(table, user, fields):
    """Create an object on ``table`` from the written ``fields``; return it."""
    if not CREATORS:
        raise ValidationError("No kind of object can be created here yet.")
    kind = fields.get("kind")
    creator = CREATORS.get(kind) if isinstance(kind, str) else None
    if creator is None:
        raise ValidationError(f"kind: one of {', '.join(sorted(CREATORS))}")
    own = {name: value for name, value in fields.items() if name not in COMMON_FIELDS}
    unknown = sorted(set(own) - set(creator.fields))
    if unknown:
        writable = [*COMMON_FIELDS, *creator.fields]
        raise ValidationError(
            f"unknown field '{unknown[0]}' for a {kind}; writable: {', '.join(writable)}"
        )
    missing = [name for name in creator.required if name not in own]
    if missing:
        raise ValidationError(f"{missing[0]}: required for a {kind}")
    values = _common(fields, creator)
    position = parse_position(fields.get("position"))
    width, height = creator.size(table, own)
    values.update(place(table, position, width, height))
    return creator.create(table, user, own, values)


def creator_help():
    """The object list's intro: the common fields and every creator's own."""
    if not CREATORS:
        return "No kind of object can be created here yet."
    common = "\n".join(f"* `{name}`: {hint}" for name, hint in COMMON_FIELDS.items())
    parts = [
        "Write to this list to create an object. Every kind takes:\n\n" + common,
    ]
    for creator in creators():
        lines = [f"### {creator.kind}", creator.description.strip()]
        own = [
            f"* `{name}`{' (required)' if name in creator.required else ''}: {hint}"
            for name, hint in creator.fields.items()
        ]
        lines.append("\n".join(own) or "No fields of its own.")
        parts.append("\n\n".join(line for line in lines if line))
    return "\n\n".join(parts)
