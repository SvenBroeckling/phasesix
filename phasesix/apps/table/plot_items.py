"""Images, texts and foes from the campaign plot, added to the table.

``plot_listing`` feeds the GM's "From adventure" picker with the plot's
elements, their texts, those of their locations and handouts that have
an image or a description, and their foes with how many of each the scene
has (``PlotElementFoe.count``). ``get_plot_addition`` resolves what the
picker asked for; ``create_image``, ``create_note`` and ``create_gminfo``
add it as a plain image object, a note or GM info (an element's GM notes),
placed where it covers nothing. ``place_scene_foe`` places a scene's foe as
``count`` tokens at once, each with its own health, next to each other.

The other way round, ``create_plot_item`` keeps an image of the table as a
handout or location of the table's plot, not in any scene.
"""

import copy
import posixpath
import re
import uuid
from collections import defaultdict

from django.core.files.base import ContentFile, File
from django.db import IntegrityError, transaction
from django.db.models import Max, Prefetch
from django.utils.translation import gettext as _
from sorl.thumbnail import get_thumbnail
from transmeta import get_real_fieldname

from apps.plots.models import (
    Handout,
    Location,
    Plot,
    PlotElement,
    PlotElementFoe,
    PlotElementHandout,
    PlotElementLocation,
)
from apps.table import operations, placement, protocol, sources
from apps.table.models import TableObject
from apps.table.protocol import (
    GMINFO_DEFAULTS,
    GMINFO_MAX_TEXT,
    GMINFO_SIZE,
    MAX_DATA_BYTES,
    ProtocolError,
    grid_cell_at,
)
from apps.table.uploads import prepare_image, remove_files_on_error, save_file

# Longest side of a new image object, like an uploaded image.
MAX_IMAGE_SIDE = 1024
THUMBNAIL_GEOMETRY = "160x100"
NOTE_WIDTH = 360
NOTE_HEIGHTS = (200, 600)
# Roughly what fits in one line and the height of a line of a note, in px.
NOTE_LINE_CHARACTERS = 45
NOTE_LINE_HEIGHT = 22
# Four bytes per character at most, so a note stays below the data limit.
MAX_NOTE_CHARACTERS = MAX_DATA_BYTES // 4 - 256
# The plot items the picker offers, by their ``what``.
ITEM_MODELS = {"location": Location, "handout": Handout}
# The listing's last entry, after the elements: the plot's locations and
# handouts that no element links (``Plot.unassigned_locations``, ...).
UNASSIGNED_ELEMENT_ID = 0
WHATS = (
    "location",
    "handout",
    "location_text",
    "handout_text",
    "gm_notes",
    "player_summary",
)


def campaign_plot(campaign):
    """The campaign's plot; a master plot (``Table.scope``) is its own plot."""
    if isinstance(campaign, Plot):
        return campaign
    return Plot.objects.filter(campaign=campaign).first()


def thumbnail_url(item):
    if not item.image:
        return None
    return get_thumbnail(
        item.image, THUMBNAIL_GEOMETRY, crop=item.get_image_crop(), quality=85
    ).url


def _items(items):
    """The items with an image or a description, for the listing."""
    listed = []
    for item in items:
        has_text = _has_text(item.description)
        if item.image or has_text:
            listed.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "image_url": thumbnail_url(item),
                    "has_text": has_text,
                }
            )
    return listed


def _has_text(text):
    return bool(text and text.strip())


def _foe(foe, count, is_visible):
    """A scene's foe for the listing: ``sources.foe_entry`` with ``count``
    (how many the scene has, the number ``place_scene_foe`` places) and
    ``is_visible`` (whether the scene shows it to players)."""
    return {**sources.foe_entry(foe), "count": count, "is_visible": is_visible}


def plot_listing(campaign):
    """The campaign plot's elements in tree order with what they offer, or None.

    Every element is listed, so the tree stays whole; locations and
    handouts only when they have an image or a description, foes always
    (``_foe``), each in the order they were linked, as the campaign plot's
    chips show them. Those no element links follow as a last top-level entry,
    "Not in any scene" (``UNASSIGNED_ELEMENT_ID``), when there are any to
    offer; its foes (the plot's pool foes in no scene) count 1 and have
    ``is_visible`` false, as no scene shows them.
    """
    plot = campaign_plot(campaign)
    if plot is None:
        return None
    elements = list(
        plot.plotelement_set.prefetch_related(
            # Links in the order they were made, as the campaign plot's chips
            # show them (plots.visibility.prepare_campaign_plot_elements).
            Prefetch(
                "plotelementlocation_set",
                PlotElementLocation.objects.select_related("location").order_by("pk"),
            ),
            Prefetch(
                "plotelementhandout_set",
                PlotElementHandout.objects.select_related("handout").order_by("pk"),
            ),
            Prefetch(
                "plotelementfoe_set",
                PlotElementFoe.objects.select_related("foe__type").order_by("pk"),
            ),
        ).order_by("ordering", "pk")
    )
    children = defaultdict(list)
    for element in elements:
        children[element.parent_id].append(element)
    listing = []

    def walk(parent_id, depth):
        for element in children[parent_id]:
            listing.append(
                {
                    "id": element.id,
                    "name": element.name,
                    "depth": depth,
                    "has_gm_notes": _has_text(element.gm_notes),
                    "has_player_summary": _has_text(element.player_summary),
                    "locations": _items(
                        link.location for link in element.plotelementlocation_set.all()
                    ),
                    "handouts": _items(
                        link.handout for link in element.plotelementhandout_set.all()
                    ),
                    "foes": [
                        _foe(link.foe, link.count, link.is_visible)
                        for link in element.plotelementfoe_set.all()
                    ],
                }
            )
            walk(element.id, depth + 1)

    walk(None, 0)
    unassigned = {
        "locations": _items(plot.unassigned_locations().order_by("pk")),
        "handouts": _items(plot.unassigned_handouts().order_by("pk")),
        "foes": [
            _foe(foe, 1, False)
            for foe in plot.unassigned_foes()
            .select_related("type")
            .order_by(get_real_fieldname("name"), "pk")
        ],
    }
    if unassigned["locations"] or unassigned["handouts"] or unassigned["foes"]:
        listing.append(
            {
                "id": UNASSIGNED_ELEMENT_ID,
                "name": str(_("Not in any scene")),
                "depth": 0,
                "has_gm_notes": False,
                "has_player_summary": False,
                **unassigned,
            }
        )
    return {"name": plot.name, "elements": listing}


def get_plot_addition(campaign, element_id, what, item_id=None):
    """What the picker asked for: ``("image", item)``, ``("note", name, text,
    hidden)`` or, for an element's GM notes, ``("gminfo", name, text, True)``.

    Raises ``LookupError`` for an unknown ``what``, malformed ids, elements
    or items outside the campaign's plot and for an image or text that is
    missing.
    """
    if what not in WHATS:
        raise LookupError("Unknown addition.")
    plot = campaign_plot(campaign)
    if plot is None:
        raise LookupError("The campaign has no plot.")
    try:
        element_id = int(element_id)
        element = (
            None
            if element_id == UNASSIGNED_ELEMENT_ID
            else plot.plotelement_set.get(pk=element_id)
        )
    except (TypeError, ValueError, PlotElement.DoesNotExist) as e:
        raise LookupError("Unknown plot element.") from e
    if element is None and what in ("gm_notes", "player_summary"):
        raise LookupError("Unknown plot element.")
    if what == "gm_notes":
        if not _has_text(element.gm_notes):
            raise LookupError("The element has no GM notes.")
        return "gminfo", element.name, element.gm_notes, True
    if what == "player_summary":
        if not _has_text(element.player_summary):
            raise LookupError("The element has no player summary.")
        return "note", element.name, element.player_summary, False
    field = what.removesuffix("_text")
    items = (
        getattr(plot, f"unassigned_{field}s")()
        if element is None
        else getattr(element, f"{field}s")
    )
    try:
        item = items.get(pk=int(item_id))
    except (TypeError, ValueError, ITEM_MODELS[field].DoesNotExist) as e:
        raise LookupError(f"Unknown {field}.") from e
    if what == field:
        if not item.image:
            raise LookupError(f"The {field} has no image.")
        return "image", item
    if not _has_text(item.description):
        raise LookupError(f"The {field} has no description.")
    return "note", item.name, item.description, False


#: Gap between the tokens ``place_scene_foe`` places and other tokens: none,
#: so tokens of one grid cell stay on neighbouring cells.
SCENE_FOE_MARGIN = 0
#: A numbered token name: the name, a space and a number ("Skelett 3").
NUMBERED_NAME = re.compile(r"(.+) ([0-9]+)")


def scene_foe_names(name, count, taken):
    """The names of ``count`` new tokens of a foe named ``name``, next to
    the names ``taken`` by that foe's tokens already on the table.

    The new tokens go on from the highest number among ``taken``: with
    "Skelett 1" to "Skelett 3" on the table, three more are "Skelett 4" to
    "Skelett 6". One token alone keeps the plain name, unless a token of the
    foe has it or a number already: a plain "Skelett" and one more makes
    "Skelett" and "Skelett 1", and a plain "Skelett" and three more
    "Skelett 1" to "Skelett 3". Existing tokens keep their names, so none
    of the new names is taken. A name too long for a number is cut to make
    room for it (``TableObject.name``'s length).
    """
    max_length = TableObject._meta.get_field("name").max_length
    highest, plain = 0, False
    for other in taken:
        if other == name:
            plain = True
            continue
        match = NUMBERED_NAME.fullmatch(other)
        # A name cut for its number is the start of ``name``, as long as
        # a name can be.
        if match and (
            match[1] == name or (len(other) == max_length and name.startswith(match[1]))
        ):
            highest = max(highest, int(match[2]))
    if count == 1 and not plain and not highest:
        return [name]
    return [
        f"{name[: max_length - len(suffix)]}{suffix}"
        for suffix in (
            f" {number}" for number in range(highest + 1, highest + count + 1)
        )
    ]


def scene_foe(campaign, element_id, foe_id):
    """``(foe, count)`` of a foe of a scene of the campaign plot: the linked
    foe and how many the scene has. ``UNASSIGNED_ELEMENT_ID`` names the
    plot's pool foes in no scene, which count 1.

    Raises ``LookupError`` for malformed ids and for an element or foe that
    is not in the campaign's plot (or not in that scene).
    """
    plot = campaign_plot(campaign)
    if plot is None:
        raise LookupError("The campaign has no plot.")
    try:
        element_id, foe_id = int(element_id), int(foe_id)
    except (TypeError, ValueError) as e:
        raise LookupError("Unknown foe.") from e
    if element_id == UNASSIGNED_ELEMENT_ID:
        foe = plot.unassigned_foes().filter(pk=foe_id).first()
        if foe is None:
            raise LookupError("Unknown foe.")
        return foe, 1
    link = (
        PlotElementFoe.objects.filter(
            plotelement__plot=plot, plotelement_id=element_id, foe_id=foe_id
        )
        .select_related("foe")
        .first()
    )
    if link is None:
        raise LookupError("Unknown foe.")
    return link.foe, link.count


def place_scene_foe(
    table, user, foe, count, x, y, hidden=False, name="", locked=False, clear_all=False
):
    """Place ``count`` tokens of ``foe`` around x/y; return them, in order.

    Each token is what the token picker makes of the foe
    (``sources.token_defaults``): its image, name and full health, its own
    health from then on, one grid cell of the map under x/y in size. The
    first goes on x/y or the nearest spot where it covers no token, each
    further one on the nearest spot left free (``placement.place_free_many``
    over the tokens layer, so maps and images under them don't push them
    away; with ``clear_all`` over every layer, maps included). With more
    than one, the tokens are numbered ("Legionary 1", "Legionary 2", ...),
    after ``name`` if given instead of the foe's name, on from the numbers
    of the foe's tokens already on the table (``scene_foe_names``), so no
    two tokens of the foe share a name through this; ``hidden`` and
    ``locked`` apply to each. Tokens already on the table are never touched.

    One transaction, all or none, and a few queries whatever the count: the
    spots are found in one pass, the tokens saved in one insert and settled
    in the fog together, and once it commits each is broadcast
    (``object.upserted``, to the GM alone while hidden). Raises
    ``ProtocolError`` for a foe outside the table's scope.

    The tokens are built here, not through ``operations.token_patch``,
    ``protocol.apply_patch`` and ``operations.create_object`` as a single
    dropped token is: a change to how those make a token has to be made
    here too.
    """
    try:
        source_kind, source = sources.resolve_source(table.scope, foe_id=foe.pk)
    except LookupError:
        raise ProtocolError(_("unknown token source")) from None
    defaults = sources.token_defaults(source_kind, source)
    for key in ("kind", "url", "controlled_by"):
        defaults.pop(key)
    data = defaults.pop("data")
    size = grid_cell_at(table, x, y) or sources.TOKEN_SIZE
    with transaction.atomic():
        positions = placement.place_free_many(
            table,
            count,
            x - size / 2,
            y - size / 2,
            size,
            size,
            layers=None if clear_all else (TableObject.LAYER_TOKENS,),
            margin=SCENE_FOE_MARGIN,
        )
        z = operations.next_z(table)
        # Under the table lock ``place_free_many`` took, so two placements
        # at once do not hand out the same numbers.
        names = scene_foe_names(
            name or foe.name,
            count,
            TableObject.objects.filter(
                table=table, kind=TableObject.KIND_TOKEN, foe=foe
            ).values_list("name", flat=True),
        )
        tokens = [
            TableObject(
                table=table,
                kind=TableObject.KIND_TOKEN,
                created_by=user,
                **{
                    **defaults,
                    "name": names[number - 1],
                    "x": left,
                    "y": top,
                    "width": size,
                    "height": size,
                    "z": z + number - 1,
                    "hidden": hidden,
                    "locked": locked,
                    "data": copy.deepcopy(data),
                },
            )
            for number, (left, top) in enumerate(positions, start=1)
        ]
        TableObject.objects.bulk_create(tokens)
        operations.settle_new_objects(table, tokens)
        # Once more with what ``as_dict`` reads, and the table the broadcasts
        # read, so neither the answer nor the broadcasts query per token.
        by_pk = {
            token.pk: token
            for token in TableObject.objects.filter(
                pk__in=[token.pk for token in tokens]
            ).for_state(for_gm=True)
        }
        tokens = [by_pk[token.pk] for token in tokens]
        for token in tokens:
            token.table = table
        operations.after_commit(_broadcast_new, tokens)
    return tokens


def _broadcast_new(objects):
    for obj in objects:
        protocol.broadcast_upserted(obj, was_hidden=True)


def item_image(item):
    """The item's image through the upload pipeline, as ``prepare_image`` returns it.

    Raises ``OSError`` or ``UploadError`` for a missing or unusable file.
    """
    with item.image.open("rb") as source:
        extension, width, height, content = prepare_image(source)
        # The content may be the source itself, which closes here.
        content.seek(0)
        return extension, width, height, ContentFile(content.read())


def _placed(table, user, kind, name, x, y, width, height, **fields):
    """A new object centred on x/y or the nearest free spot, on top; unsaved."""
    left, top = placement.place_free(
        table, x - width / 2, y - height / 2, width, height
    )
    z = table.tableobject_set.aggregate(top=Max("z"))["top"]
    return TableObject(
        table=table,
        kind=kind,
        name=name[: TableObject._meta.get_field("name").max_length],
        x=left,
        y=top,
        width=width,
        height=height,
        z=0 if z is None else z + 1,
        created_by=user,
        **fields,
    )


def create_image(table, user, name, x, y, image, hidden=False):
    """Create an image object from ``prepare_image``'s result.

    Call inside ``remove_files_on_error()`` and ``transaction.atomic()``.
    """
    extension, image_width, image_height, content = image
    scale = min(1, MAX_IMAGE_SIDE / max(image_width, image_height, 1))
    obj = _placed(
        table,
        user,
        TableObject.KIND_IMAGE,
        name,
        x,
        y,
        image_width * scale,
        image_height * scale,
        hidden=hidden,
    )
    save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content)
    operations.settle_new_objects(table, [obj])
    return obj


def note_height(text):
    """A height that shows short texts whole and lets long ones scroll."""
    lines = sum(
        max(1, -(-len(line) // NOTE_LINE_CHARACTERS)) for line in text.splitlines()
    )
    low, high = NOTE_HEIGHTS
    return max(low, min(high, 60 + lines * NOTE_LINE_HEIGHT))


def create_note(table, user, name, text, x, y, hidden=False):
    """Create a note with ``text``; call inside ``transaction.atomic()``."""
    text = text.strip()[:MAX_NOTE_CHARACTERS]
    obj = _placed(
        table,
        user,
        TableObject.KIND_NOTE,
        name,
        x,
        y,
        NOTE_WIDTH,
        note_height(text),
        hidden=hidden,
        data={"text": text},
    )
    obj.save()
    operations.settle_new_objects(table, [obj])
    return obj


def create_gminfo(table, user, name, text, x, y):
    """Create GM info with ``text`` (always hidden); call inside
    ``transaction.atomic()``."""
    obj = _placed(
        table,
        user,
        TableObject.KIND_GMINFO,
        name,
        x,
        y,
        GMINFO_SIZE,
        GMINFO_SIZE,
        hidden=True,
        data={**GMINFO_DEFAULTS, "text": text.strip()[:GMINFO_MAX_TEXT]},
    )
    obj.save()
    operations.settle_new_objects(table, [obj])
    return obj


# What ``create_plot_item`` keeps a table image as, by the ``keep_as``
# choice of the upload, the "keep as" endpoint and the MCP (not the MCP's
# ``plot_item`` token sources, which are something else).
KEEP_AS = {"handout": Handout, "location": Location}
# The ``keep_as`` values that keep nothing.
KEEP_NOTHING = ("", "none")
# A name fits the table object and the handout or location alike.
MAX_PLOT_ITEM_NAME = min(
    model._meta.get_field("name").max_length
    for model in (TableObject, Handout, Location)
)


class PlotItemError(Exception):
    """Why ``create_plot_item`` refused; ``str()`` is a message for the GM and
    ``code`` a short id for clients."""

    code = "plot_item"


class UnknownPlotItemKind(PlotItemError):
    code = "keep_as"


class InvalidPlotItemName(PlotItemError):
    code = "name"


class NotAnImage(PlotItemError):
    """Only images and maps with an uploaded file become handouts or locations."""

    code = "not_image"


class UnknownTableObject(PlotItemError):
    """The object is gone (deleted meanwhile)."""

    code = "unknown_object"


class NoPlotScope(PlotItemError):
    """The table belongs to neither a campaign nor a master plot."""

    code = "no_plot"


class UnreadableImage(PlotItemError):
    """The object's file could not be read; nothing was created."""

    code = "unreadable"


class AlreadyPlotItem(PlotItemError):
    """The object was made into a handout or location before: ``item``."""

    code = "already"

    def __init__(self, item):
        self.item = item
        if isinstance(item, Handout):
            message = _("This image is already the handout “%(name)s”.")
        else:
            message = _("This image is already the location “%(name)s”.")
        super().__init__(message % {"name": item.name})


def clean_keep_as(value):
    """The ``KEEP_AS`` kind ``value`` asks for, or None for "keep nothing".

    Raises ``UnknownPlotItemKind`` for anything else.
    """
    value = value.strip().lower() if isinstance(value, str) else value
    if value is None or value in KEEP_NOTHING:
        return None
    if value not in KEEP_AS:
        raise UnknownPlotItemKind(_("Choose a handout or a location."))
    return value


def clean_plot_item_name(name):
    """``name`` trimmed; raises ``InvalidPlotItemName`` when it is empty, no
    string or longer than ``MAX_PLOT_ITEM_NAME``. The table object's name
    from an upload is checked the same way."""
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        raise InvalidPlotItemName(_("Give it a name."))
    if len(name) > MAX_PLOT_ITEM_NAME:
        raise InvalidPlotItemName(
            _("The name may have at most %(count)d characters.")
            % {"count": MAX_PLOT_ITEM_NAME}
        )
    return name


def table_plot(table):
    """The plot a table's handouts and locations go to: a master table's
    plot, or its campaign's (``Campaign.get_or_create_plot`` makes a stub
    plot for a campaign without one; a stub made at the same moment by
    another request is taken instead). Raises ``NoPlotScope``."""
    if table.plot_id:
        return table.plot
    if table.campaign_id:
        try:
            with transaction.atomic():
                return table.campaign.get_or_create_plot()
        except IntegrityError:
            plot = Plot.objects.filter(campaign_id=table.campaign_id).first()
            if plot is None:
                raise
            return plot
    raise NoPlotScope(_("This table belongs to no campaign or plot."))


def is_keepable(obj):
    """Whether ``obj`` can become a handout or location: an image or map with
    a file."""
    return obj.kind in (TableObject.KIND_IMAGE, TableObject.KIND_MAP) and bool(obj.file)


def create_plot_item(obj, kind, name):
    """Keep the table image ``obj`` as a handout or location (``kind``) named
    ``name``; return the new item.

    The item belongs to the table's plot (``table_plot``) and no element
    links it ("Not in any scene"), so players don't see it. Its description
    is empty and its image is a copy of the object's file: deleting either
    side leaves the other and its file alone, and renaming one does not
    rename the other. The object links the item (``TableObject.handout`` or
    ``location``) and keeps its own name; the caller broadcasts the changed
    object (``protocol.broadcast_upserted``) after the commit.

    Refuses with a ``PlotItemError``: ``UnknownPlotItemKind``,
    ``InvalidPlotItemName`` (``clean_plot_item_name``), ``NotAnImage`` (not
    an image or map with a file: audio, video, tokens, notes, ...),
    ``UnknownTableObject`` (deleted meanwhile), ``AlreadyPlotItem`` (it
    links an item already; ``error.item`` is that one), ``NoPlotScope`` and
    ``UnreadableImage``. Kind and file are checked on the locked row. One
    transaction: a refusal or failure leaves no row, no stub plot and no
    file behind; a caller with a transaction of its own wraps it in
    ``remove_files_on_error()`` too, so its rollback removes the copy.
    """
    model = KEEP_AS.get(kind)
    if model is None:
        raise UnknownPlotItemKind(_("Choose a handout or a location."))
    name = clean_plot_item_name(name)
    with remove_files_on_error(), transaction.atomic():
        # No outer joins: a request that waited for this lock re-reads only
        # the locked row, so joined items would still read as none.
        locked = (
            TableObject.objects.select_for_update(of=("self",))
            .select_related("table")
            .filter(pk=obj.pk)
            .first()
        )
        if locked is None:
            raise UnknownTableObject(_("The object is gone."))
        if not is_keepable(locked):
            raise NotAnImage(_("Only images can be kept as a handout or location."))
        existing = locked.plot_item
        if existing is not None:
            raise AlreadyPlotItem(existing)
        plot = table_plot(locked.table)
        item = model(plot=plot, name=name, description="")
        extension = posixpath.splitext(locked.file.name)[1].lower()
        try:
            with locked.file.open("rb") as source:
                save_file(
                    item.image,
                    f"{uuid.uuid4().hex}{extension}",
                    File(source),
                    save=False,
                )
        except OSError as error:
            raise UnreadableImage(_("The image file could not be read.")) from error
        item.save()
        setattr(locked, kind, item)
        try:
            with transaction.atomic():
                locked.save(update_fields=[kind, "modified_at"])
        except IntegrityError:
            # Linked meanwhile past the lock (``table_object_one_plot_item``).
            existing = TableObject.objects.get(pk=obj.pk).plot_item
            if existing is None:
                raise
            raise AlreadyPlotItem(existing) from None
    setattr(obj, kind, item)
    return item
