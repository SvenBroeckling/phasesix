"""Maps, images, audio and video on a table: objects made from an uploaded file.

The size of such an object is known only once its file arrives, so writing
the object list does not create one. The ``table_upload_url`` tool takes the
object list's path and the same fields instead: ``check_upload`` checks the
game master and the fields, and the tool signs them into a single-use URL.
Uploading the file there (``mcp.TableUploadUrlView``) runs ``upload``, which
checks both again and places the object again, as the table may have
changed since, then makes it with ``operations.create_file_object`` (the
upload view's checks of the file, broadcast to open tables) as its last step.

An image is also kept as a handout of the table's plot, a map as a location
(``keep_as``, as the table's upload dialog offers it; ``"none"`` keeps
nothing): named like the object, not in any scene, with a copy of the file
(``plot_items.create_plot_item``). If that fails, the object isn't made
either.

The kinds are registered as creators, so the object list documents their
fields; writing one there answers with how to upload it instead.
"""

import math
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.knowledge.docs import link
from apps.knowledge.kinds.table_creators import (
    COMMON_FIELDS,
    CREATORS,
    MAX_NAME,
    Creator,
    _common,
    operation_errors,
    register,
)
from apps.knowledge.kinds.table_placement import parse_position, place
from apps.knowledge.kinds.tables import ObjectsIndex, gm_table
from apps.table import operations, protocol
from apps.table.defaults import default_grid
from apps.table.models import TableObject
from apps.table.plot_items import KEEP_AS, KEEP_NOTHING
from apps.table.protocol import ProtocolError
from apps.table.table_settings import (
    MAX_GRID_SIZE,
    clean_grid_default,
    grid_defaults,
)
from apps.table.uploads import (
    MEDIA_EXTENSIONS,
    media_matches_type,
    prepare_image,
)

MAX_WIDTH = 50_000
MAX_COLUMNS = 1000
GRID_KEYS = (
    "enabled",
    "size",
    "offset",
    "unit",
    "amount",
    "color",
    "opacity",
    "snap",
)
FORMATS = {
    TableObject.KIND_IMAGE: "JPEG, PNG, WebP or GIF",
    TableObject.KIND_AUDIO: "MP3, Ogg, WAV, WebM, M4A, AAC or FLAC",
    TableObject.KIND_VIDEO: "MP4, WebM or Ogg",
}
FORMATS[TableObject.KIND_MAP] = FORMATS[TableObject.KIND_IMAGE]


def _number(name, value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{name}: expected a number")
    if not (math.isfinite(value) and minimum <= value <= maximum):
        raise ValidationError(f"{name}: must be from {minimum} to {maximum}")
    return float(value)


def _flag(name, value):
    if not isinstance(value, bool):
        raise ValidationError(f"{name}: expected true or false")
    return value


class FileCreator(Creator):
    """A kind made from a file; ``upload`` uses the methods below."""

    def size(self, table, fields, position):
        raise ValidationError(
            f"A {self.kind} is made from a file: call the table_upload_url tool "
            "with this list's path and these fields, then upload the file to "
            "the URL it returns."
        )

    def create(self, table, user, fields, values):
        return self.size(table, fields, None)

    def clean(self, own):
        """The creator's own fields, checked; raises a ``ValidationError``."""
        return own

    def prepare(self, file):
        """``(content, content_type, width, height)`` of the uploaded ``file``."""
        raise NotImplementedError

    def box_size(self, table, own, width, height):
        """The object's size for the file's ``width`` × ``height``."""
        return width, height

    def data(self, table, own):
        """The object's ``data`` besides what the kind always gets."""
        return {}


KEEP_AS_CHOICES = (*KEEP_AS, "none")


@register
class ImageCreator(FileCreator):
    kind = TableObject.KIND_IMAGE
    description = (
        f"A picture ({FORMATS[TableObject.KIND_IMAGE]}) uploaded with "
        "table_upload_url: a handout, portrait or scenery on the table."
    )
    # What the upload keeps the picture as in the table's plot by default.
    keep_as = "handout"
    fields = {
        "width": f"Width in px, up to {MAX_WIDTH}; the height follows the "
        "picture. Default: its own size, at most "
        f"{operations.MAX_IMAGE_SIDE} px on its longest side.",
        "keep_as": "Also keep the picture in the table's plot, not in any scene "
        "and hidden from the players: handout, location or none (default: "
        "handout for an image, location for a map). The item gets the "
        "object's name (give a name when you set this; without the name field "
        "or a file name nothing is kept) and a copy of the file; the upload's "
        "answer (kept_as) and the object document say what it was kept as.",
    }

    def clean(self, own):
        if "width" in own:
            own = {**own, "width": _number("width", own["width"], 8, MAX_WIDTH)}
        if "keep_as" in own and own["keep_as"] not in KEEP_AS_CHOICES:
            raise ValidationError(f"keep_as: one of {', '.join(KEEP_AS_CHOICES)}")
        return own

    def keep(self, own):
        """The ``plot_items.KEEP_AS`` kind to keep the picture as, or None."""
        keep_as = own.get("keep_as", self.keep_as)
        return None if keep_as in KEEP_NOTHING else keep_as

    def prepare(self, file):
        extension, width, height, content = prepare_image(file)
        scale = min(1, operations.MAX_IMAGE_SIDE / max(width, height, 1))
        return content, f"image/{extension}", width * scale, height * scale

    def box_size(self, table, own, width, height):
        if "width" in own:
            return own["width"], height * own["width"] / width
        return width, height


@register
class MapCreator(ImageCreator):
    kind = TableObject.KIND_MAP
    layer = TableObject.LAYER_MAP
    keep_as = "location"
    description = (
        f"A battlemap ({FORMATS[TableObject.KIND_MAP]}) uploaded with "
        "table_upload_url, on the map layer. Tokens on a map with a grid take "
        "its cell size; locking it keeps it from being dragged in play, and its "
        "fog of war can hide what the party hasn't explored yet."
    )
    fields = {
        **ImageCreator.fields,
        "columns": "How many cells of the table grid the map is wide, e.g. the "
        "squares drawn across the picture: the map becomes that wide and its "
        "grid is on, with the table grid's cell size, so tokens fit the "
        f"squares. Up to {MAX_COLUMNS}; instead of width.",
        "grid": "The map's grid, over the table's defaults for new maps: "
        '{"enabled": true/false, "size": px per cell, "offset": [x, y] px, '
        '"unit": "m" or "ft", "amount": distance per cell, "color": "#rrggbb", '
        '"opacity": 0 to 1, "snap": true/false (default true: tokens moved '
        "onto the map in play snap to its cells)}, each optional. Giving it "
        '(or columns) turns the grid on unless "enabled" is false; without '
        "either the map has none.",
        "fog": "The map's fog of war (it needs the grid): "
        '{"enabled": true/false, "range": how far a player character\'s token '
        'reveals, in the grid\'s unit (default 6 cells), "style": '
        f"{' | '.join(protocol.FOG_STYLES)}}}, each optional. While it is on, "
        "players see only what their characters' tokens explored; tokens of "
        "player characters on the map reveal around them at once.",
    }

    def clean(self, own):
        own = super().clean(own)
        if "columns" in own:
            columns = own["columns"]
            if isinstance(columns, bool) or not isinstance(columns, int):
                raise ValidationError("columns: expected an integer")
            if not 1 <= columns <= MAX_COLUMNS:
                raise ValidationError(f"columns: must be from 1 to {MAX_COLUMNS}")
            if "width" in own:
                raise ValidationError("columns: give columns or width, not both")
        if "fog" in own:
            try:
                own = {**own, "fog": protocol.clean_fog(own["fog"])}
            except ProtocolError as error:
                raise ValidationError(f"fog: {error}") from error
        if "grid" in own:
            own = {**own, "grid": self.clean_grid(own["grid"])}
            if "columns" in own and "size" in own["grid"]:
                raise ValidationError(
                    "grid.size: columns sets the cell size; give one of them"
                )
        return own

    @staticmethod
    def clean_grid(grid):
        """``grid`` checked, in the keys of a map's ``data.grid``."""
        if not isinstance(grid, dict):
            raise ValidationError("grid: expected an object")
        unknown = sorted(set(grid) - set(GRID_KEYS))
        if unknown:
            raise ValidationError(
                f"grid: unknown key '{unknown[0]}'; keys: {', '.join(GRID_KEYS)}"
            )
        cleaned = {}
        for key, value in grid.items():
            if key in ("enabled", "snap"):
                cleaned[key] = _flag(f"grid.{key}", value)
            elif key == "offset":
                if not isinstance(value, list) or len(value) != 2:
                    raise ValidationError("grid.offset: expected [x, y]")
                cleaned["offsetX"], cleaned["offsetY"] = (
                    _number("grid.offset", item, -MAX_GRID_SIZE, MAX_GRID_SIZE)
                    for item in value
                )
            else:
                try:
                    cleaned[key] = clean_grid_default(key, value)
                except ProtocolError as error:
                    raise ValidationError(f"grid.{key}: {error}") from error
        return cleaned

    def box_size(self, table, own, width, height):
        if "columns" in own:
            own = {**own, "width": own["columns"] * grid_defaults(table)["size"]}
        return super().box_size(table, own, width, height)

    def data(self, table, own):
        data = {}
        if "columns" in own or "grid" in own:
            grid = {**default_grid(table), "enabled": True, **own.get("grid", {})}
            data["grid"] = grid
        if "fog" in own:
            data["fog"] = own["fog"]
        return data


class MediaCreator(FileCreator):
    fields = {
        "loop": "true plays it in a loop (default false).",
        "volume": "Volume from 0 to 1 (default 0.8).",
    }

    def clean(self, own):
        if "loop" in own:
            _flag("loop", own["loop"])
        if "volume" in own:
            own = {**own, "volume": _number("volume", own["volume"], 0, 1)}
        return own

    def prepare(self, file):
        """The file with the first media type of this kind its first bytes match."""
        for content_type in MEDIA_EXTENSIONS:
            if content_type.startswith(f"{self.kind}/") and media_matches_type(
                file, content_type
            ):
                return file, content_type, *operations.DEFAULT_SIZES[self.kind]
        raise ValidationError(
            f"The file is not {self.kind} in a supported format ({FORMATS[self.kind]})."
        )

    def data(self, table, own):
        playback = {key: own[key] for key in ("loop", "volume") if key in own}
        if not playback:
            return {}
        return {"playback": {**protocol.default_playback(), **playback}}


@register
class AudioCreator(MediaCreator):
    kind = TableObject.KIND_AUDIO
    description = (
        f"A sound or music ({FORMATS[TableObject.KIND_AUDIO]}) uploaded with "
        "table_upload_url, as a player the game master starts."
    )


@register
class VideoCreator(MediaCreator):
    kind = TableObject.KIND_VIDEO
    description = (
        f"A video ({FORMATS[TableObject.KIND_VIDEO]}) uploaded with "
        "table_upload_url, as a player the game master starts."
    )


FILE_KINDS = tuple(
    kind
    for kind in (
        TableObject.KIND_MAP,
        TableObject.KIND_IMAGE,
        TableObject.KIND_AUDIO,
        TableObject.KIND_VIDEO,
    )
    if isinstance(CREATORS.get(kind), FileCreator)
)


def check_fields(fields):
    """``(creator, own fields, common values, parsed position)`` of ``fields``.

    The same checks as writing the object list, without the database.
    """
    if not isinstance(fields, dict):
        raise ValidationError("'fields' must be an object of field values.")
    kind = fields.get("kind")
    if kind not in FILE_KINDS:
        raise ValidationError(f"kind: one of {', '.join(FILE_KINDS)}")
    creator = CREATORS[kind]
    own = {name: value for name, value in fields.items() if name not in COMMON_FIELDS}
    unknown = sorted(set(own) - set(creator.fields))
    if unknown:
        writable = [*COMMON_FIELDS, *creator.fields]
        raise ValidationError(
            f"unknown field '{unknown[0]}' for a {kind}; writable: {', '.join(writable)}"
        )
    if own.get("keep_as") in KEEP_AS and not fields.get("name"):
        raise ValidationError(
            "name: required to keep the picture as a handout or location"
        )
    # The common fields are checked as the object list checks them.
    values = _common(fields, creator)
    position = parse_position(fields.get("position"))
    return creator, creator.clean(own), values, position


def upload_table(doc):
    """The table of the object list ``doc``, if its reader is the game master."""
    if not isinstance(doc, ObjectsIndex):
        raise ValidationError(
            "path: the object list of a table, /tables/<id>/objects/index.md"
        )
    return gm_table(doc.user, doc.table)


def check_upload(doc, fields):
    """Check an upload of ``fields`` to the object list ``doc`` before signing it.

    Places a stand-in box, so an unknown ``near`` or ``on`` object or a cell
    off the map is refused now rather than at the upload.
    """
    table = upload_table(doc)
    _creator, _own, _values, position = check_fields(fields)
    with transaction.atomic(), operation_errors():
        place(table, position, 1, 1)
    return table


def upload(doc, fields, file, filename=""):
    """Create the object of signed ``fields`` from ``file`` on ``doc``'s table.

    Runs inside the caller's transaction (``place`` locks the table row),
    which wraps it in ``remove_files_on_error``. The name defaults to the
    file name without its suffix, as on the table; an image or map kept in
    the plot (``ImageCreator.keep``) gives its item that name too.
    """
    table = upload_table(doc)
    creator, own, values, position = check_fields(fields)
    with operation_errors():
        content, content_type, width, height = creator.prepare(file)
        width, height = creator.box_size(table, own, width, height)
        box = place(table, position, width, height)
        name = values["name"] or PurePosixPath(filename).stem[:MAX_NAME]
        keep_as = creator.keep(own) if isinstance(creator, ImageCreator) else None
        if not name.strip():
            # Nothing to name the item by (a raw body without a file name).
            keep_as = None
        return operations.create_file_object(
            table,
            doc.user,
            content,
            content_type,
            box["x"] + box["width"] / 2,
            box["y"] + box["height"] / 2,
            name=name,
            kind=creator.kind if isinstance(creator, ImageCreator) else None,
            hidden=values["hidden"],
            keep_as=keep_as,
            fields={
                "width": box["width"],
                "height": box["height"],
                "rotation": box["rotation"],
                "layer": values["layer"],
                "locked": values["locked"],
                "data": creator.data(table, own),
            },
        )


def kept_answer(obj, fields):
    """What the upload answer says about keeping the picture in the plot.

    ``{"kept_as": {kind, name, path}}`` for an image or map kept as a
    handout or location; ``{"kept_as": None, "not_kept": why}`` for one
    kept as nothing; nothing for audio and video.
    """
    if obj.kind not in (TableObject.KIND_IMAGE, TableObject.KIND_MAP):
        return {}
    item = obj.plot_item
    if item is not None:
        kind = "handout" if obj.handout_id else "location"
        return {
            "kept_as": {
                "kind": kind,
                "name": item.name,
                "path": link(kind, plot=item.plot_id, id=item.pk),
            }
        }
    if fields.get("keep_as") == "none":
        why = 'keep_as is "none"'
    else:
        why = "no name: give the name field (or upload the file with its name)"
    return {"kept_as": None, "not_kept": why}
